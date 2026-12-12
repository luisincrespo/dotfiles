#!/usr/bin/env python3
"""Share the flight deck's state between machines and cloud sessions, through a backend the user chose.

The skills keep what they remember in `~/.agents/local/`, which only sessions on one machine see. A
backend carries a fixed set of it (`SHARED`) to wherever else sessions run: local config, the merge
freeze record, the roles' notes and inboxes, the task ledgers, project skills, and the leak guard's
lists. Nothing outside that set is ever sent, whatever else the folder holds.

The backend is named by `AGENTS_STATE`, or else by the one line of `~/.agents/state-backend`:

    none                    the default: this machine only
    git:<url>#<branch>      a branch of a private git repo, reached with git's own credentials
    exec:<path>             a program of the user's, run as `<path> pull|push|status|init <local dir>`,
                            with the shared set in `AGENTS_STATE_SHARED`, one path a line
    mcp:<server>:<where>    one document in a store only the session reaches, through the MCP
                            server it names (a Notion page, a Drive file): scripts keep this
                            machine's history, and the session carries the document both ways

Usage:
    state.py where              print the backend, or `none`
    state.py agree              record the user's yes to sending the shared set to this backend
    state.py pull               bring the shared copy here (cloning it the first time)
    state.py push [-m <text>]   send this machine's changes to the shared set
    state.py status             say what's changed on either side
    state.py init --from-local|--from-remote
                                start sharing a folder that already has state in it
    state.py resolve <file>... --keep here|there
                                settle files both sides changed, as the user chose: this machine's
                                copy, or the shared one (a git or mcp backend; an exec one settles
                                its own)
    state.py measure            how many files the shared set holds here, and the size of its
                                page for an mcp backend; exit 1 when one write can't carry it
    state.py seen <version>     mcp: record that the store still holds this machine's version
    state.py import [--file <path>]
                                mcp: merge in the store's document, read from the file or stdin
    state.py export             mcp: print the page to write to the store, if it needs one
    state.py sent <version>     mcp: record that the store now holds the version `export` printed

With an mcp backend, `pull` sends no request: it says whether the copy here was brought in within
`FRESH`, and fails like an unreachable backend when it wasn't, so a merge check holds until the
session brings it in again. `push` records the change here and exits 1 until the session sends it.

Nothing is sent to a backend until the user has agreed to it, after the warning
`fd-shared-state` puts to them: `push`, `init --from-local`, a git backend's `resolve` and an mcp
backend's `export` exit 3 until then, and send nothing. Their yes is kept in the shared set (`AGREED`), so it travels to the machines that
pull from that backend, and a new backend, or a wider shared set, asks again.

`pull` and `push` exit 0 when done or when there's no backend, 1 when the backend refused or
couldn't be reached (the reason printed), 2 when both sides changed one file, which is left for the
user, and 3 when the user hasn't agreed to the backend yet. A git backend never rewrites the
branch's history: both sides' changes are merged. Sessions on one machine take turns: each command
waits for the one before it to finish.
"""

import argparse
import base64
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

sys.dont_write_bytecode = True

SHARED = (
    "config.json",
    "commit-denylist.txt",
    "placeholder-roster.txt",
    "skills/",
    "state/merge-freeze.json",
    "state/roles/",
    "state/sharing/",
    "state/tasks/",
)
"""What a backend carries, relative to the local folder. Logs, caches and locks stay per machine."""

AGREED = "state/sharing/"
"""Where the user's yes to each backend is kept, one file a backend: the backend and the paths they
agreed to send it."""

NETWORK_TIMEOUT = 30
"""Seconds a fetch or push may take before the backend counts as unreachable."""

_CREDENTIAL = re.compile(
    r"(ghp|gho|ghs|ghu)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{15,}"
    r"|sk-ant-[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}"
    r"|BEGIN [A-Z ]*PRIVATE KEY|Authorization: *Bearer +[A-Za-z0-9._-]{20,}",
    re.IGNORECASE,
)
"""The leak guard's credential patterns (`.githooks/leak-checks.sh`): shared state holds no secrets."""


IDENTITY = ("-c", "user.name=agents-state", "-c", "user.email=agents-state@localhost")
"""Who the shared state's own commits are by: never the user, whose name it has no need of."""


class StateError(Exception):
    """The backend refused, couldn't be reached, or isn't set up as named."""


class Conflict(StateError):
    """Both sides changed the same file; the user decides which wins."""


class NotAgreed(StateError):
    """The user hasn't agreed to send the shared set to this backend yet."""


def local_dir() -> Path:
    """@returns the folder the skills read state from: `AGENTS_LOCAL`, else `~/.agents/local`."""
    return Path(os.environ.get("AGENTS_LOCAL") or Path.home() / ".agents" / "local")


@contextmanager
def taking_turns() -> Iterator[None]:
    """Hold this machine's lock on the shared state for one command, so two sessions pulling at
    once don't trip over each other's git locks, which would read as a conflict or an outage."""
    lock = local_dir().parent / "state.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)  # closing the file lets the next command in
        yield


def backend_spec() -> str:
    """Read which backend the user chose.

    @returns `AGENTS_STATE` when set, else the first line of `~/.agents/state-backend`, else `none`.
    """
    spec = os.environ.get("AGENTS_STATE", "").strip()
    if not spec:
        pointer = local_dir().parent / "state-backend"
        try:
            spec = pointer.read_text(encoding="utf-8").strip().splitlines()[0].strip()
        except (FileNotFoundError, IndexError):
            spec = ""
    return spec or "none"


def configured() -> bool:
    """@returns whether a backend other than `none` is named."""
    return backend_spec() != "none"


def agreement(spec: str) -> Path:
    """@returns the file that keeps the user's yes to `spec`, named for it."""
    return local_dir() / AGREED / f"{hashlib.sha256(spec.encode()).hexdigest()[:16]}.json"


def agree() -> str:
    """Record the user's yes to sending the shared set to the backend they named. Two machines that
    both agree to one backend write the same file, so their copies merge cleanly.

    @returns what was recorded, in a line.
    """
    spec = backend_spec()
    file = agreement(spec)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({"backend": spec, "shares": sorted(SHARED)}, indent=2) + "\n",
                    encoding="utf-8")
    return f"recorded the user's yes to sharing {', '.join(SHARED)} with {spec}"


def require_agreement() -> None:
    """@raises NotAgreed: when the user hasn't agreed to send this backend every path in `SHARED`."""
    spec = backend_spec()
    try:
        record = json.loads(agreement(spec).read_text(encoding="utf-8"))
        agreed = record.get("backend") == spec and set(SHARED) <= set(record.get("shares") or [])
    except (OSError, ValueError, AttributeError, TypeError):
        agreed = False
    if not agreed:
        raise NotAgreed(f"nothing was sent: the user hasn't agreed to share state with {spec} yet. "
                        "Ask them with fd-shared-state's warning (*Before anything is sent*), and "
                        "run `state.py agree` on their yes")


def parse_git(spec: str) -> tuple[str, str]:
    """Split a `git:<url>#<branch>` spec.

    @param spec: the backend spec.
    @returns the repo URL and branch.
    @raises StateError: when either is missing.
    """
    url, _, branch = spec[len("git:"):].rpartition("#")
    if not url or not branch:
        raise StateError(f"`{spec}` isn't `git:<url>#<branch>`")
    return url, branch


class GitBackend:
    """A branch of a private repo, kept in a git dir beside the local folder rather than inside it.

    The local folder stays a plain folder: no session working there sees a repo, and only the
    `SHARED` paths are ever added.
    """

    def __init__(self, spec: str, local: Path) -> None:
        self.url, self.branch = parse_git(spec)
        self.local = local
        self.git_dir = local.parent / "state.git"

    def git(self, *args: str, network: bool = False, check: bool = True) -> subprocess.CompletedProcess:
        """Run git on the state repo.

        @param args: git's arguments.
        @param network: whether the command reaches the remote, which bounds it by NETWORK_TIMEOUT.
        @param check: whether a non-zero exit raises.
        @returns the finished process.
        @raises StateError: when it fails and `check` is set, or times out.
        """
        cmd = ["git", f"--git-dir={self.git_dir}", f"--work-tree={self.local}", *args]
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            run = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=self.local,
                                 timeout=NETWORK_TIMEOUT if network else None)
        except subprocess.TimeoutExpired as error:
            raise StateError(f"`git {args[0]}` took over {NETWORK_TIMEOUT}s") from error
        if check and run.returncode != 0:
            raise StateError(f"`git {' '.join(args)}` failed: {(run.stderr or run.stdout).strip()}")
        return run

    def ready(self) -> bool:
        """@returns whether this machine's state repo exists yet."""
        return (self.git_dir / "HEAD").exists()

    def create(self) -> None:
        """Make the git dir, point it at the remote, and limit what it can see to `SHARED`."""
        self.make_git_dir()
        self.git("remote", "add", "origin", self.url)

    def make_git_dir(self) -> None:
        """Make the git dir beside the local folder, seeing only `SHARED`."""
        self.local.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "--quiet", "--bare", str(self.git_dir)], check=True)
        self.git("config", "core.bare", "false")
        # The leak guard blocks employer terms, which this branch holds by design.
        self.git("config", "core.hooksPath", "/dev/null")
        self.write_exclude()

    def write_exclude(self) -> None:
        """Hide everything but `SHARED` from git, so a status or an add can't take more."""
        lines = ["/*", "!/state/", "/state/*", *(f"!/{path}" for path in SHARED), ".DS_Store", "*.tmp"]
        (self.git_dir / "info").mkdir(exist_ok=True)
        (self.git_dir / "info" / "exclude").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def fetch(self) -> bool:
        """@returns whether the remote has the branch yet, fetched into FETCH_HEAD."""
        run = self.git("ls-remote", "--heads", "origin", self.branch, network=True)
        if not run.stdout.strip():
            return False
        self.git("fetch", "--quiet", "origin", self.branch, network=True)
        return True

    def has_commits(self) -> bool:
        return self.git("rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode == 0

    def commit_local(self, message: str) -> bool:
        """Commit what changed in `SHARED` here.

        @param message: the commit message.
        @returns whether there was anything to commit.
        @raises StateError: when a changed file holds a credential.
        """
        self.write_exclude()  # a machine set up before `SHARED` grew would refuse the new paths
        present = [p for p in SHARED if (self.local / p).exists()]
        if present:
            self.git("add", "--all", "--", *present)
        gone = [f for f in self.git("ls-files", "--deleted", "-z").stdout.split("\0") if f]
        if gone:
            self.git("rm", "--quiet", "--cached", "--", *gone)
        if not self.git("diff", "--cached", "--name-only").stdout.strip():
            return False
        refuse_credentials(self.git("diff", "--cached", "--unified=0").stdout)
        self.git(*IDENTITY, "commit", "--quiet", "-m", message)
        return True

    def merge_remote(self, ref: str = "FETCH_HEAD", unrelated: bool = False) -> None:
        """Merge the shared copy into this side, both sides' changes kept.

        @param ref: the shared copy: the fetched branch, or the version brought in over MCP.
        @param unrelated: whether `ref` may share no history with this side, so that every file the
            two hold differently conflicts.
        @raises Conflict: when both sides changed one file; this side's commit stays, unmerged.
        """
        if not self.has_commits():
            self.git("reset", "--quiet", "--hard", ref)
            return
        run = self.git(*IDENTITY, "merge", "--no-edit", "--quiet",
                       *(["--allow-unrelated-histories"] if unrelated else []), ref, check=False)
        if run.returncode != 0:
            files = self.git("diff", "--name-only", "--diff-filter=U", check=False).stdout.split()
            self.git("merge", "--abort", check=False)
            if not files:
                raise StateError("the shared copy couldn't be merged: "
                                 + (run.stderr or run.stdout).strip())
            raise Conflict(f"both sides changed {', '.join(files)}: nothing was merged. Ask the user "
                           "which to keep, then run `state.py resolve <file> --keep here` (this "
                           "machine's copy) or `--keep there` (the shared one)")

    def resolve(self, files: list[str], keep: str) -> str:
        """Settle files both sides changed by keeping one side's copy, then share the result.

        @param files: the files, relative to the local folder, as the conflict named them.
        @param keep: `here` for this machine's copy, `there` for the shared one.
        @raises StateError: when a file isn't one in conflict, or others are too.
        """
        if not self.ready():
            raise StateError("not set up here yet: nothing to resolve")
        require_agreement()
        self.commit_local(f"state: changes from {stamp()}")
        if not self.fetch():
            return "nothing shared yet: nothing to resolve"
        kept = self.settle(files, keep, "FETCH_HEAD")
        self.send()
        return f"{kept}, and shared it" if kept else "nothing conflicts any more; shared"

    def settle(self, files: list[str], keep: str, ref: str, unrelated: bool = False) -> Optional[str]:
        """Merge the shared copy `ref` in again, keeping one side's copy of the files in conflict.

        @param unrelated: as for `merge_remote`.
        @returns what was kept, or None when nothing conflicts any more.
        @raises StateError: when a file isn't one in conflict, or others are too.
        """
        run = self.git(*IDENTITY, "merge", "--no-edit", "--quiet",
                       *(["--allow-unrelated-histories"] if unrelated else []), ref, check=False)
        if run.returncode == 0:
            return None
        conflicted = set(self.git("diff", "--name-only", "--diff-filter=U", check=False).stdout.split())
        if not conflicted or set(files) != conflicted:
            self.git("merge", "--abort", check=False)
            raise StateError("nothing was changed: the files in conflict are "
                             + (", ".join(sorted(conflicted)) or "none"))
        side, source = ("--ours", "HEAD") if keep == "here" else ("--theirs", ref)
        for file in files:
            there = self.git("cat-file", "-e", f"{source}:{file}", check=False).returncode == 0
            if there:
                self.git("checkout", side, "--", file)
                self.git("add", "--", file)
            else:
                self.git("rm", "--quiet", "--force", "--ignore-unmatch", "--", file)
        self.git(*IDENTITY, "commit", "--quiet", "--no-edit")
        side_name = "this machine's" if keep == "here" else "the shared"
        return f"kept {side_name} copy of {', '.join(files)}"

    def pull(self) -> str:
        if not self.ready():
            # A new machine or container takes the shared copy; what it had is kept in a backup.
            return self.init("remote")
        self.commit_local(f"state: changes from {stamp()}")
        if not self.fetch():
            return f"nothing shared yet on {self.branch}"
        self.merge_remote()
        return f"up to date with {self.branch}"

    def push(self, message: Optional[str]) -> str:
        if not self.ready():
            raise StateError("not set up here yet: run `state.py pull`, or `init --from-local` to "
                             "share this machine's state")
        require_agreement()
        self.commit_local(message or f"state: changes from {stamp()}")
        remote = self.fetch()
        if remote:
            self.merge_remote()
        if not self.has_commits() or (remote and self.rev("HEAD") == self.rev("FETCH_HEAD")):
            return "nothing to share"
        self.send()
        return f"shared on {self.branch}"

    def rev(self, ref: str) -> str:
        return self.git("rev-parse", ref).stdout.strip()

    def send(self) -> None:
        """@raises StateError: when the remote refuses, so the change stays on this machine only."""
        run = self.git("push", "--quiet", "origin", f"HEAD:refs/heads/{self.branch}",
                       network=True, check=False)
        if run.returncode != 0:
            raise StateError("the backend refused the push, so the change is on this machine only: "
                             + (run.stderr or run.stdout).strip())

    def status(self) -> str:
        if not self.ready():
            return f"{self.url}#{self.branch}: not set up here yet"
        self.write_exclude()
        changed = self.git("status", "--porcelain", "--", *SHARED).stdout.rstrip()
        remote = self.fetch()
        behind = ahead = "0"
        if remote and self.has_commits():
            counts = self.git("rev-list", "--left-right", "--count", "HEAD...FETCH_HEAD").stdout.split()
            ahead, behind = counts
        lines = [f"{self.url}#{self.branch}: {ahead} commit(s) to push, {behind} to pull"]
        lines += [f"  changed here: {line}" for line in changed.splitlines()]
        return "\n".join(lines)

    def init(self, side: str) -> str:
        """Start sharing a folder that may already hold state.

        @param side: `local` makes this folder's `SHARED` files the shared copy (on top of whatever
            the branch had, so its history stays); `remote` takes the branch's, backing up what
            this folder had first.
        """
        if self.ready():
            raise StateError(f"already set up ({self.git_dir}); use pull and push")
        if side == "local":
            require_agreement()
        self.create()
        remote = self.fetch()
        if side == "local":
            if remote:
                self.git("reset", "--quiet", "--mixed", "FETCH_HEAD")
            if not self.commit_local(f"state: this machine's copy as of {stamp()}") and not remote:
                return f"set up; nothing here to share yet on {self.branch}"
            self.send()
            return f"shared this machine's state on {self.branch}"
        if not remote:
            return f"nothing shared yet on {self.branch}; set up, empty"
        return f"took the shared copy from {self.branch}" + self.take("FETCH_HEAD")

    def take(self, ref: str) -> str:
        """Make the shared copy `ref` this folder's, moving what the folder had into a backup first.

        @returns where the backup is, as `; this folder's earlier files are in <folder>`, or nothing.
        """
        backup = self.local / ".state-backup" / stamp()
        for path in SHARED:
            source = self.local / path
            if source.exists():
                target = backup / path
                target.parent.mkdir(parents=True, exist_ok=True)
                source.rename(target)
        self.git("reset", "--quiet", "--hard", ref)
        return f"; this folder's earlier files are in {backup}" if backup.exists() else ""


class ExecBackend:
    """A program of the user's that implements pull, push and status for a store of their choice."""

    def __init__(self, spec: str, local: Path) -> None:
        self.program = os.path.expanduser(spec[len("exec:"):])
        self.local = local

    def run(self, verb: str, *extra: str) -> str:
        try:
            run = subprocess.run([self.program, verb, str(self.local), *extra], capture_output=True,
                                 text=True, timeout=NETWORK_TIMEOUT * 4,
                                 env={**os.environ, "AGENTS_STATE_SHARED": "\n".join(SHARED)})
        except (OSError, subprocess.TimeoutExpired) as error:
            raise StateError(f"`{self.program} {verb}` didn't run: {error}") from error
        if run.returncode == 2:
            raise Conflict((run.stdout + run.stderr).strip())
        if run.returncode != 0:
            raise StateError((run.stderr or run.stdout).strip() or f"`{verb}` exited {run.returncode}")
        return run.stdout.strip()

    def pull(self) -> str:
        return self.run("pull")

    def push(self, message: Optional[str]) -> str:
        require_agreement()
        for path in SHARED:
            for file in ([self.local / path] if not path.endswith("/")
                         else sorted((self.local / path).rglob("*"))):
                if file.is_file():
                    refuse_credentials("+" + file.read_text(encoding="utf-8", errors="replace")
                                       .replace("\n", "\n+"))
        return self.run("push", *([message] if message else []))

    def status(self) -> str:
        return self.run("status")

    def init(self, side: str) -> str:
        if side == "local":
            require_agreement()
        return self.run("init", side)

    def resolve(self, files: list[str], keep: str) -> str:
        """@raises StateError: always; the program's own store is where its conflicts get settled."""
        raise StateError(f"{self.program} keeps its own store: settle the conflict there, then pull")


class NotSent(StateError):
    """A change recorded here that only the session can send to the store, over MCP."""


FRESH = timedelta(minutes=15)
"""How long a copy brought in over MCP counts as current. An older one reads as a backend that
can't be reached, so a merge check holds until the session brings the store's copy in again."""

FORMAT = 1
"""The version of the document's layout, in its `agents_state` field."""

LINEAGE = 20
"""How many versions a document names as the ones it was built on, newest first, so a machine that
missed some still finds one it knows to merge on."""

LARGEST = 200_000
"""The most characters a page `export` prints may hold: what one Notion code block carries, and far
more than a session should write on every sync."""

_VERSION = re.compile(r"[0-9a-f]{40}")
"""A document version: the commit it was exported from."""


class McpBackend(GitBackend):
    """One document in a store only a session reaches, through an MCP server: a Notion page, a Drive
    file. Scripts can't call MCP, so this machine keeps the history in its git dir, as for a git
    backend, and the session carries the document both ways: it reads it with the server's tools
    and hands it to `import`, writes what `export` prints, then records it with `sent`
    (fd-shared-state *Syncing over MCP*).

    The document is a JSON object: `agents_state` (its layout, `FORMAT`), `version` (the commit it
    was exported from), `base` (the version it was built on) and `earlier` (the ones before that,
    newest first), `tree` (the git tree of its files) and `files`, each shared file's text by its
    path, or `{"base64": ...}` for one that isn't text, with `"executable": true` for a script.
    `base` and `earlier` let a machine merge a version written over ones it never saw without losing
    its own change: it merges on the newest it knows, and treats every difference as a conflict when
    it knows none. `tree` catches a document copied wrong or edited by hand: its files must hash to
    it.
    """

    STORE = "refs/store/latest"

    def __init__(self, spec: str, local: Path) -> None:
        server, _, where = spec[len("mcp:"):].partition(":")
        if not server or not where:
            raise StateError(f"`{spec}` isn't `mcp:<server>:<where>`")
        self.server, self.where, self.local = server, where, local
        self.git_dir = local.parent / "state.git"

    def create(self) -> None:
        self.make_git_dir()

    def setting(self, name: str) -> Optional[str]:
        return self.git("config", "--get", f"agents.{name}", check=False).stdout.strip() or None

    def commit_of(self, version: Optional[str]) -> Optional[str]:
        """@returns the commit this machine keeps for a store version, or None when it has none."""
        if not version:
            return None
        run = self.git("rev-parse", "--verify", "--quiet", f"refs/store/versions/{version}", check=False)
        return run.stdout.strip() or None

    def stored(self) -> Optional[str]:
        """@returns the commit of the store's latest version this machine knows, or None."""
        run = self.git("rev-parse", "--verify", "--quiet", self.STORE, check=False)
        return run.stdout.strip() or None

    def record_version(self, version: str, commit: str, built_on: list[str]) -> None:
        """Record `commit` as the store's latest version.

        @param built_on: the versions it was built on, newest first.
        """
        self.git("update-ref", f"refs/store/versions/{version}", commit)
        self.git("update-ref", self.STORE, commit)
        self.git("config", "agents.version", version)
        self.git("config", "agents.lineage", " ".join(built_on[:LINEAGE]))

    def mark_current(self) -> None:
        """Record this copy as holding the store's latest version as of now."""
        self.git("config", "agents.current", datetime.now(timezone.utc).isoformat(timespec="seconds"))

    def merged(self) -> bool:
        """@returns whether this machine's copy holds the store's latest version it knows."""
        store = self.stored()
        return store is None or not self.has_commits() or self.git(
            "merge-base", "--is-ancestor", store, "HEAD", check=False).returncode == 0

    def age(self) -> Optional[timedelta]:
        """@returns how long ago the store's copy was last brought in or sent, or None if never."""
        at = self.setting("current")
        return datetime.now(timezone.utc) - datetime.fromisoformat(at) if at else None

    def unsent(self) -> bool:
        """@returns whether this machine holds a change the store doesn't."""
        if not self.has_commits():
            return False
        store = self.stored()
        return store is None or self.rev("HEAD^{tree}") != self.rev(f"{store}^{{tree}}")

    def pull(self) -> str:
        """Scripts can't reach the store: they read this machine's copy, if it's current.

        @raises StateError: when it was never brought in, or not within `FRESH`; a Conflict while one
            an import met waits on the user.
        """
        if self.ready() and self.setting("conflict"):
            raise Conflict(self.setting("conflict"))
        age = self.age() if self.ready() else None
        if age is None:
            raise StateError(f"nothing brought in from {self.where} yet: only the session reaches "
                             "it, over MCP (fd-shared-state *Syncing over MCP*)")
        if age > FRESH:
            raise StateError(f"the copy here was brought in from {self.where} {ago(age)} ago: bring "
                             "it in again over MCP before relying on it (fd-shared-state *Syncing over MCP*)")
        return f"current: brought in from {self.where} {ago(age)} ago"

    def push(self, message: Optional[str]) -> str:
        """Record this machine's changes for the session to send.

        @raises NotSent: when there's a change only the session can send, over MCP.
        """
        if not self.ready():
            raise StateError("not set up here yet: `state.py init --from-local` to share this "
                             "machine's state, or bring the shared copy in with `state.py import`")
        require_agreement()
        self.commit_local(message or f"state: changes from {stamp()}")
        if self.unsent():
            raise NotSent(f"recorded here, not yet in {self.where}: only the session can send it, "
                          "over MCP (fd-shared-state *Syncing over MCP*)")
        return f"nothing to share: {self.where} has this machine's copy"

    def bring_in(self, text: str) -> str:
        """Merge the document read from the store into this machine's copy.

        @param text: what the server's read tool returned: the document alone, or a page holding it
            in a ```json block.
        @returns what happened, in a line.
        @raises StateError: when the text holds no document, or one naming a path outside `SHARED`;
            a Conflict when both sides changed one file.
        """
        document = read_document(text)
        if not self.ready():
            self.create()
        version, tree = document["version"], self.tree_of(document["files"])
        commit = self.commit_of(version)
        if tree != document["tree"] or commit and self.rev(f"{commit}^{{tree}}") != tree:
            raise StateError("the document's files don't match its `tree`: it was copied wrong or "
                             "edited by hand, so nothing was brought in. Read it again and pass it on "
                             "exactly as the tool returned it")
        built_on = [v for v in (document.get("base"), *document["earlier"]) if v]
        if commit is None:
            # On the newest version this machine knows; on none, every difference is a conflict.
            parent = next(filter(None, map(self.commit_of, built_on)), None)
            commit = self.git(*IDENTITY, "commit-tree", tree, *(["-p", parent] if parent else []),
                              "-m", f"state: {self.where} at {version}").stdout.strip()
        self.record_version(version, commit, built_on)
        if not self.has_commits():
            said = f"took the shared copy from {self.where}" + self.take(self.STORE)
        else:
            self.commit_local(f"state: changes from {stamp()}")
            try:
                self.merge_remote(self.STORE, unrelated=True)
            except Conflict as error:
                self.git("config", "agents.conflict", str(error))
                raise
            said = f"up to date with {self.where}" + (": send this machine's changes with `state.py "
                                                      "export`" if self.unsent() else "")
        self.git("config", "--unset", "agents.conflict", check=False)
        self.mark_current()
        return said

    def tree_of(self, files: dict) -> str:
        """@returns the git tree holding exactly `files`, each `{path: (bytes, git mode)}`."""
        index = self.git_dir / "agents-import-index"
        index.unlink(missing_ok=True)
        env = {**os.environ, "GIT_INDEX_FILE": str(index)}
        base = ["git", f"--git-dir={self.git_dir}"]
        try:
            for path, (data, mode) in files.items():
                blob = subprocess.run([*base, "hash-object", "-w", "--stdin"], input=data,
                                      capture_output=True, check=True).stdout.decode().strip()
                subprocess.run([*base, "update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}"],
                               env=env, capture_output=True, check=True)
            tree = subprocess.run([*base, "write-tree"], env=env, capture_output=True, text=True,
                                  check=True).stdout.strip()
        finally:
            index.unlink(missing_ok=True)
        return tree

    def export(self) -> Optional[tuple[str, str]]:
        """@returns the page to write to the store, the document in a ```json block fenced longer than
        any run of backticks in it, and its version; None when the store already holds this
        machine's copy.
        @raises StateError: when the store's last copy isn't merged here yet, or a changed file
            holds a credential.
        """
        if not self.ready():
            raise StateError("not set up here yet: `state.py init --from-local` to share this "
                             "machine's state, or bring the shared copy in with `state.py import`")
        require_agreement()
        self.commit_local(f"state: changes from {stamp()}")
        if not self.unsent():
            return None
        if not self.merged():
            raise StateError(f"the copy last brought in from {self.where} isn't merged here yet: "
                             "settle the conflict first (`state.py resolve`), or import it again")
        head = self.rev("HEAD")
        files = {}
        for line in self.git("ls-tree", "-r", "-z", "HEAD").stdout.split("\0"):
            if not line:
                continue
            meta, path = line.split("\t", 1)
            mode, _, blob = meta.split()
            data = subprocess.run(["git", f"--git-dir={self.git_dir}", "cat-file", "blob", blob],
                                  capture_output=True, check=True).stdout
            files[path] = file_entry(data, mode == "100755")
        page = page_of({"agents_state": FORMAT, "version": head, "base": self.setting("version"),
                        "earlier": self.lineage()[:LINEAGE - 1], "tree": self.rev("HEAD^{tree}"),
                        "files": files})
        if len(page) > LARGEST:
            raise StateError(f"the page comes to {len(page):,} characters, past the {LARGEST:,} one "
                             f"write can carry: nothing to send. An mcp backend suits a small shared "
                             "set (fd-shared-state *Choosing a backend*)")
        return page, head

    def lineage(self) -> list[str]:
        """@returns the versions the store's latest one was built on, newest first."""
        return (self.setting("lineage") or "").split()

    def seen(self, version: str) -> str:
        """Record that the store still holds the version this machine last brought in or sent.

        @raises StateError: when it holds another, which only `import` brings in.
        """
        if self.ready() and self.setting("conflict"):
            raise Conflict(self.setting("conflict"))
        if not self.ready() or self.setting("version") != version or not self.merged():
            raise StateError(f"{version} isn't the version this machine holds: pass what was read "
                             "to `state.py import`")
        self.mark_current()
        return f"current: {self.where} still holds this machine's version"

    def sent(self, version: str) -> str:
        """Record that the store now holds `version`, as `export` printed it.

        @raises StateError: when `version` isn't one this machine exported.
        """
        if not _VERSION.fullmatch(version) or self.git(
                "merge-base", "--is-ancestor", version, "HEAD", check=False).returncode:
            raise StateError(f"{version} isn't a version `state.py export` printed here")
        previous = self.setting("version")
        if previous != version:
            self.record_version(version, self.rev(version), [previous, *self.lineage()] if previous else [])
        self.mark_current()
        return f"recorded {self.where} as holding this machine's copy"

    def status(self) -> str:
        if not self.ready():
            return f"{self.server} {self.where}: not set up here yet"
        self.write_exclude()
        age = self.age()
        changed = self.git("status", "--porcelain", "--", *SHARED).stdout.rstrip()
        lines = [f"{self.server} {self.where}: " + (f"brought in {ago(age)} ago" if age is not None
                                                     else "never brought in here")
                 + ("; changes to send" if self.unsent() or changed else "")
                 + ("; a conflict waits on the user" if self.setting("conflict") else "")]
        lines += [f"  changed here: {line}" for line in changed.splitlines()]
        return "\n".join(lines)

    def init(self, side: str) -> str:
        if self.ready():
            raise StateError(f"already set up ({self.git_dir}): sync over MCP")
        if side == "local":
            require_agreement()
            self.create()
            if not self.commit_local(f"state: this machine's copy as of {stamp()}"):
                return "set up; nothing here to share yet"
            return f"set up: send this machine's state to {self.where} with `state.py export`"
        self.create()
        return (f"set up: bring {self.where}'s copy in with `state.py import`, which moves what this "
                "folder had into a backup")

    def resolve(self, files: list[str], keep: str) -> str:
        """Settle files both sides changed, keeping one side's copy; the session then sends it."""
        if not self.ready() or not self.stored():
            raise StateError("nothing brought in here yet: nothing to resolve")
        self.commit_local(f"state: changes from {stamp()}")
        kept = self.settle(files, keep, self.STORE, unrelated=True)
        self.git("config", "--unset", "agents.conflict", check=False)
        return (f"{kept}: " if kept else "nothing conflicts any more: ") + "sync over MCP to send it"


def read_document(text: str) -> dict:
    """Find and check the document in what a store's read tool returned.

    @returns the document, its `files` as `{path: (bytes, git mode)}`.
    @raises StateError: when there's none, or it names a path outside `SHARED`.
    """
    for document in documents_in(text):
        if isinstance(document, dict) and "agents_state" in document:
            break
    else:
        raise StateError("no shared-state document in what was read: nothing was brought in. "
                         "Expected the page `state.py export` printed, or the JSON in it")
    if document.get("agents_state") != FORMAT:
        raise StateError(f"the document's layout is {document.get('agents_state')!r}, and this "
                         f"reads {FORMAT}: update the flight deck here, then bring it in")
    version, base, tree = document.get("version"), document.get("base"), document.get("tree")
    earlier = document.setdefault("earlier", [])
    hashes = [version, tree, *([base] if base is not None else []),
              *(earlier if isinstance(earlier, list) else [None])]
    if not all(isinstance(hash_, str) and _VERSION.fullmatch(hash_) for hash_ in hashes):
        raise StateError("the document's versions or tree aren't ones `state.py export` writes: "
                         "nothing was brought in")
    files = {}
    for path, entry in (document.get("files") or {}).items():
        if not shareable(path):
            raise StateError(f"the document names {path!r}, outside the shared set: nothing was brought in")
        executable = isinstance(entry, dict) and entry.get("executable") is True
        if isinstance(entry, dict):
            entry = entry.get("text") if "text" in entry else (
                base64.b64decode(entry.get("base64") or "") if "base64" in entry else None)
        if isinstance(entry, str):
            entry = entry.encode("utf-8")
        if not isinstance(entry, bytes):
            raise StateError(f"the document's entry for {path} isn't a file: nothing was brought in")
        files[path] = (entry, "100755" if executable else "100644")
    document["files"] = files
    return document


def documents_in(text: str, depth: int = 0) -> Iterator[object]:
    """@returns each JSON value `text` might be the document in: itself, each fenced block in it,
    and, when it's a tool's JSON wrapper, the same for each string inside it."""
    try:
        whole = json.loads(text)
    except ValueError:
        whole = None
    else:
        yield whole
    for _, body in re.findall(r"^[ \t]*(`{3,})(?:json)?[ \t]*\n(.*?)\n[ \t]*\1(?!`)", text, re.S | re.M):
        try:
            yield json.loads(body)
        except ValueError:
            continue
    if depth < 3:
        for value in strings_in(whole):
            yield from documents_in(value, depth + 1)


def strings_in(value: object) -> Iterator[str]:
    """@returns every string in a JSON value, at any depth."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings_in(item)


def file_entry(data: bytes, executable: bool) -> object:
    """@returns a file as a document holds it: its text, or `{"base64": ...}` when it isn't text, with
    `"executable": true` for a script."""
    try:
        entry: dict = {"text": data.decode("utf-8")}
    except UnicodeDecodeError:
        entry = {"base64": base64.b64encode(data).decode()}
    if executable:
        entry["executable"] = True
    return entry if len(entry) > 1 or "text" not in entry else entry["text"]


def page_of(document: dict) -> str:
    """@returns the page holding `document`: a ```json block fenced longer than any run of backticks
    in it."""
    text = json.dumps(document, indent=1, sort_keys=True, ensure_ascii=False)
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    return f"{fence}json\n{text}\n{fence}"


def measure(local: Path) -> tuple[int, int]:
    """@returns how many files the shared set holds in `local`, and how many characters the page an
    mcp backend writes for it comes to."""
    files = {}
    for entry in SHARED:
        root = local / entry
        found = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file()) \
            if root.is_dir() else []
        for path in found:
            if path.name != ".DS_Store" and path.suffix != ".tmp":
                files[path.relative_to(local).as_posix()] = file_entry(path.read_bytes(),
                                                                       os.access(path, os.X_OK))
    hash_ = "0" * 40
    page = page_of({"agents_state": FORMAT, "version": hash_, "base": hash_,
                    "earlier": [hash_] * (LINEAGE - 1), "tree": hash_, "files": files})
    return len(files), len(page)


def shareable(path: object) -> bool:
    """@returns whether a path names a file in `SHARED`, and nothing outside it."""
    if not isinstance(path, str) or not path or path.startswith("/") or "\\" in path:
        return False
    parts = path.split("/")
    if any(part in ("", ".", "..", ".git") for part in parts):
        return False
    return any(path == entry or entry.endswith("/") and path.startswith(entry) for entry in SHARED)


def ago(delta: timedelta) -> str:
    """@returns a span of time the way a report says it: `5m`, `3h`, `2d`."""
    minutes = int(delta.total_seconds() // 60)
    return f"{minutes}m" if minutes < 120 else f"{minutes // 60}h" if minutes < 48 * 60 else f"{minutes // 1440}d"


def backend():
    """@returns the chosen backend, or None for `none`.
    @raises StateError: when the spec names a kind this doesn't know.
    """
    spec, local = backend_spec(), local_dir()
    if spec == "none":
        return None
    if spec.startswith("git:"):
        return GitBackend(spec, local)
    if spec.startswith("exec:"):
        return ExecBackend(spec, local)
    if spec.startswith("mcp:"):
        return McpBackend(spec, local)
    raise StateError(f"unknown backend `{spec}`: expected none, git:<url>#<branch>, exec:<path> or "
                     "mcp:<server>:<where>")


def refuse_credentials(diff: str) -> None:
    """@raises StateError: when an added line looks like a credential, naming its pattern only."""
    for line in diff.splitlines():
        if line.startswith("+") and not line.startswith("+++") and _CREDENTIAL.search(line):
            raise StateError("a changed file holds what looks like a credential; shared state "
                             "holds no secrets, so nothing was committed. Remove it and retry.")


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%MZ")


def pull() -> str:
    """Bring the shared copy here; a no-op without a backend.

    @returns what happened, in a line.
    @raises StateError: when the backend can't be read, a Conflict when both sides changed a file.
    """
    chosen = backend()
    if chosen is None:
        return "no backend: this machine only"
    with taking_turns():
        return chosen.pull()


def push(message: Optional[str] = None) -> str:
    """Send this machine's changes to the shared set; a no-op without a backend.

    @param message: what changed, for the backend's history.
    @returns what happened, in a line.
    @raises StateError: when the backend refused, a Conflict when both sides changed a file.
    """
    chosen = backend()
    if chosen is None:
        return "no backend: this machine only"
    with taking_turns():
        return chosen.push(message)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("where")
    commands.add_parser("agree")
    commands.add_parser("pull")
    push_ = commands.add_parser("push")
    push_.add_argument("-m", "--message")
    commands.add_parser("status")
    init = commands.add_parser("init")
    side = init.add_mutually_exclusive_group(required=True)
    side.add_argument("--from-local", dest="side", action="store_const", const="local")
    side.add_argument("--from-remote", dest="side", action="store_const", const="remote")
    settle = commands.add_parser("resolve")
    settle.add_argument("files", nargs="+")
    settle.add_argument("--keep", choices=("here", "there"), required=True)
    commands.add_parser("measure")
    commands.add_parser("seen").add_argument("version")
    commands.add_parser("import").add_argument("--file")
    commands.add_parser("export")
    commands.add_parser("sent").add_argument("version")
    args = parser.parse_args(argv)
    try:
        if args.command == "where":
            print(backend_spec())
            return 0
        if args.command == "measure":
            count, size = measure(local_dir())
            fits = size <= LARGEST
            print(f"{count} file{"" if count == 1 else "s"}, {size:,} characters on an mcp page: " + (
                "one write carries it" if fits else f"past the {LARGEST:,} one write can carry"))
            return 0 if fits else 1
        chosen = backend()
        if chosen is None:
            print("no backend: this machine only")
            return 0
        if args.command == "agree":
            print(agree())
            return 0
        if args.command in ("seen", "import", "export", "sent") and not isinstance(chosen, McpBackend):
            raise StateError(f"`{args.command}` is for an mcp: backend; this one is {backend_spec()}")
        if args.command == "import":
            text = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
        with taking_turns():
            if args.command == "pull":
                print(chosen.pull())
            elif args.command == "push":
                print(chosen.push(args.message))
            elif args.command == "status":
                print(chosen.status())
            elif args.command == "resolve":
                print(chosen.resolve(args.files, args.keep))
            elif args.command == "seen":
                print(chosen.seen(args.version))
            elif args.command == "import":
                print(chosen.bring_in(text))
            elif args.command == "export":
                found = chosen.export()
                if found is None:
                    print(f"nothing to send: {chosen.where} already has this machine's copy",
                          file=sys.stderr)
                else:
                    print(found[0])
                    print(f"write the page above to {chosen.where} as its whole content, then run "
                          f"`state.py sent {found[1]}`", file=sys.stderr)
            elif args.command == "sent":
                print(chosen.sent(args.version))
            else:
                print(chosen.init(args.side))
        return 0
    except Conflict as error:
        print(error, file=sys.stderr)
        return 2
    except NotAgreed as error:
        print(error, file=sys.stderr)
        return 3
    except StateError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
