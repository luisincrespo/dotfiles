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
                                copy, or the shared one (a git backend; an exec one settles its own)

Nothing is sent to a backend until the user has agreed to it, after the warning
`fd-shared-state` puts to them: `push`, `init --from-local` and `resolve` exit 3 until then, and
send nothing. Their yes is kept in the shared set (`AGREED`), so it travels to the machines that
pull from that backend, and a new backend, or a wider shared set, asks again.

`pull` and `push` exit 0 when done or when there's no backend, 1 when the backend refused or
couldn't be reached (the reason printed), 2 when both sides changed one file, which is left for the
user, and 3 when the user hasn't agreed to the backend yet. A git backend never rewrites the
branch's history: both sides' changes are merged. Sessions on one machine take turns: each command
waits for the one before it to finish.
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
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
        self.local.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "--quiet", "--bare", str(self.git_dir)], check=True)
        self.git("config", "core.bare", "false")
        # The leak guard blocks employer terms, which this branch holds by design.
        self.git("config", "core.hooksPath", "/dev/null")
        self.git("remote", "add", "origin", self.url)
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

    def merge_remote(self) -> None:
        """Merge the fetched branch into this side, both sides' changes kept.

        @raises Conflict: when both sides changed one file; this side's commit stays, unmerged.
        """
        if not self.has_commits():
            self.git("reset", "--quiet", "--hard", "FETCH_HEAD")
            return
        run = self.git(*IDENTITY, "merge", "--no-edit", "--quiet", "FETCH_HEAD", check=False)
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
        run = self.git(*IDENTITY, "merge", "--no-edit", "--quiet", "FETCH_HEAD", check=False)
        if run.returncode == 0:
            self.send()
            return "nothing conflicts any more; shared"
        conflicted = set(self.git("diff", "--name-only", "--diff-filter=U", check=False).stdout.split())
        if not conflicted or set(files) != conflicted:
            self.git("merge", "--abort", check=False)
            raise StateError("nothing was changed: the files in conflict are "
                             + (", ".join(sorted(conflicted)) or "none"))
        side, ref = ("--ours", "HEAD") if keep == "here" else ("--theirs", "FETCH_HEAD")
        for file in files:
            there = self.git("cat-file", "-e", f"{ref}:{file}", check=False).returncode == 0
            if there:
                self.git("checkout", side, "--", file)
                self.git("add", "--", file)
            else:
                self.git("rm", "--quiet", "--force", "--ignore-unmatch", "--", file)
        self.git(*IDENTITY, "commit", "--quiet", "--no-edit")
        self.send()
        side_name = "this machine's" if keep == "here" else "the shared"
        return f"kept {side_name} copy of {', '.join(files)}, and shared it"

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
            ahead, behind = self.git("rev-list", "--left-right", "--count", "HEAD...FETCH_HEAD").stdout.split()
        elif remote:
            behind = self.git("rev-list", "--count", "FETCH_HEAD").stdout.strip()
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
        backup = self.local / ".state-backup" / stamp()
        for path in SHARED:
            source = self.local / path
            if source.exists():
                target = backup / path
                target.parent.mkdir(parents=True, exist_ok=True)
                source.rename(target)
        self.git("reset", "--quiet", "--hard", "FETCH_HEAD")
        return f"took the shared copy from {self.branch}" + (
            f"; this folder's earlier files are in {backup}" if backup.exists() else "")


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
        return run.stdout.rstrip()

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
    raise StateError(f"unknown backend `{spec}`: expected none, git:<url>#<branch> or exec:<path>")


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
    args = parser.parse_args(argv)
    try:
        if args.command == "where":
            print(backend_spec())
            return 0
        chosen = backend()
        if chosen is None:
            print("no backend: this machine only")
            return 0
        if args.command == "agree":
            print(agree())
            return 0
        with taking_turns():
            if args.command == "pull":
                print(chosen.pull())
            elif args.command == "push":
                print(chosen.push(args.message))
            elif args.command == "status":
                print(chosen.status())
            elif args.command == "resolve":
                print(chosen.resolve(args.files, args.keep))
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
