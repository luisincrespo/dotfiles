#!/usr/bin/env python3
"""Keep this machine's merge freezes, and say whether one holds a PR or another action.

A freeze stops merges into the branches it names, in the repos it names, until it's lifted. It can
also hold more (`--holds`): `push`, any push or merge to those repos; `ci`, rerunning or
dispatching their CI; and `rollout`, ramp-ups, experiments, migrations and LaunchDarkly changes,
which no repo scopes. The CI hold covers every branch, or only those `--hold-branches` names
(`main,prod` holds them there and lets PRs' CI through). Every merge path reads the same record at
the moment it acts, so a session started or resumed during a freeze needs no message to respect it.

A repo is named `<platform>/<path>`, as in `github/acme-org/web` or `gitlab/group/sub/project`.
In `--repos` and `--branches`, `*` matches any run of characters, `/` included, so
`github/acme-org/*` covers every repo in that org. Repos match whatever their case, as the forges
treat them; branches match exactly.

Usage:
    freeze.py set --repos <glob> --reason <text> [--branches <glob>,...] [--link <url>]
                  [--since <iso time>] [--except <text>] [--holds push,ci,rollout]
                  [--hold-branches <glob>,...]
    freeze.py lift [--repos <glob>]
    freeze.py allow <pr url>
    freeze.py allow-push <repo or pr url> <branch>
    freeze.py auto-merge-off <pr url>
    freeze.py list
    freeze.py check <pr url> <target branch>
    freeze.py holds <pr url> <head branch>

`check` prints nothing and exits 0 when no freeze holds the PR. Any other exit means don't merge:
1 when a freeze holds it, printing which, 2 when it couldn't tell, printing why, and 3 when the
shared state conflicts, which no wait settles: it prints the file and the command the user settles
it with. `holds` says
the same of the PR's own branch, printing one line per hold that covers it, each starting `push:` or
`ci:`. `allow-push` clears a branch for pushes only. `set` with a `--repos` already frozen replaces
that freeze, keeping the PRs and branches it cleared and the PRs whose auto-merge it turned off.
`lift` prints the freezes it removed as JSON, those PRs included.

Where the user chose a shared state backend (the `fd-shared-state` skill), every command brings the
shared record here first and every change is sent back, so a freeze set on one machine holds in
every session that can reach the backend. `check` and `holds` that can't reach it hold, as they do
for an unreadable record. A change the backend refused still holds here, and says so on a line
starting `NOT SHARED`.
"""

import argparse
import fcntl
import json
import os
import re
import sys
from contextlib import contextmanager
from datetime import datetime
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import urlsplit

FREEZE_FILE = (Path(os.environ.get("AGENTS_LOCAL") or Path.home() / ".agents" / "local")
               / "state" / "merge-freeze.json")
_GITHUB_PR = re.compile(r"^/([^/]+)/([^/]+)/pull/(\d+)")
_GITLAB_MR = re.compile(r"^/(.+?)/-/merge_requests/(\d+)")
_SCP_REMOTE = re.compile(r"^(?:[^@/]+@)?([^:/]+):(.+)$")
HOLDS = {
    "push": "pushes to any branch",
    "ci": "CI reruns",
    "rollout": "ramp-ups, experiments, migrations and LaunchDarkly changes, whatever the repo",
}
"""What a freeze can hold besides merges, and how its description names each."""
_KEPT = ("allow", "allow_pushes", "auto_merge_disabled")
"""What a freeze set again over the same repos keeps from the one it replaces."""


class FreezeError(Exception):
    """A freeze record, or a PR URL, that this can't make sense of."""


def pr_identity(url: str) -> tuple[str, str]:
    """Read a PR's repo and canonical URL from any URL that points at it.

    @param url: a GitHub pull request or GitLab merge request URL, a subpage (`/files`) included.
    @returns the repo, as `<platform>/<path>`, and the PR's URL without subpage, query or fragment,
        both in lowercase.
    @raises FreezeError: when the URL is neither.
    """
    parts = urlsplit(url.strip().lower())
    github = _GITHUB_PR.match(parts.path)
    if github and "github" in parts.netloc:
        owner, repo, number = github.groups()
        return f"github/{owner}/{repo}", f"https://{parts.netloc}/{owner}/{repo}/pull/{number}"
    gitlab = _GITLAB_MR.match(parts.path)
    if gitlab:
        path, number = gitlab.groups()
        return f"gitlab/{path}", f"https://{parts.netloc}/{path}/-/merge_requests/{number}"
    raise FreezeError(f"couldn't read a repo from {url!r}")


def repo_identity(remote: str) -> str:
    """Read the repo a git remote URL points at, in any of the forms git takes.

    @param remote: an `https://`, `ssh://` or scp-like (`git@host:owner/repo.git`) URL.
    @returns the repo, as `<platform>/<path>`, in lowercase.
    @raises FreezeError: when it's a local path, or its host is neither GitHub's nor GitLab's.
    """
    text = remote.strip().lower()
    scp = None if "://" in text else _SCP_REMOTE.match(text)
    host, path = scp.groups() if scp else (urlsplit(text).hostname or "", urlsplit(text).path)
    path = path.strip("/").removesuffix(".git")
    if "github" in host and path.count("/") >= 1:
        return "github/" + "/".join(path.split("/")[:2])
    if "gitlab" in host and path:
        return "gitlab/" + path.split("/-/")[0]
    raise FreezeError(f"couldn't read a GitHub or GitLab repo from {remote!r}")


def holding_freeze(freezes: list[dict], url: str, branch: str) -> Optional[dict]:
    """Find the freeze, if any, that holds a PR from merging into a branch.

    A freeze holding pushes holds a merge into any branch of its repos, since a merge writes the
    branch it merges into.

    @param freezes: the freezes in force.
    @param url: the PR's URL.
    @param branch: the branch the PR merges into.
    @returns the first freeze covering the PR's repo and branch that hasn't cleared it, else None.
    @raises FreezeError: when the URL isn't a PR's.
    """
    repo, canonical = pr_identity(url)
    for freeze in freezes:
        if not fnmatchcase(repo, freeze["repos"].lower()):
            continue
        branches = freeze.get("branches")
        frozen = not branches or any(fnmatchcase(branch, glob) for glob in branches)
        if not frozen and "push" not in freeze.get("holds", []):
            continue
        if canonical in freeze.get("allow", []):
            continue
        return freeze
    return None


def holding(freezes: list[dict], kind: str, repo: Optional[str] = None,
            branches: Optional[list[str]] = None) -> Optional[dict]:
    """Find the freeze, if any, that holds an action other than a merge.

    @param freezes: the freezes in force.
    @param kind: what the action is, one of HOLDS.
    @param repo: the repo it acts on, as `<platform>/<path>`. None for an action that no repo scopes
        or whose repo can't be told, which every freeze holding that kind covers.
    @param branches: for a push, the branches it writes; for a CI run, the branch it runs on. None
        when they can't be told, which no cleared branch and no `hold_branches` scope lets through.
    @returns the first freeze holding it, else None.
    """
    for freeze in freezes:
        if kind not in freeze.get("holds", []):
            continue
        if repo is not None and not fnmatchcase(repo.lower(), freeze["repos"].lower()):
            continue
        if kind == "ci" and branches and not any(in_hold_scope(freeze, b) for b in branches):
            continue
        cleared = freeze.get("allow_pushes", [])
        if kind == "push" and repo and branches and all(
                f"{repo.lower()}:{branch}" in cleared for branch in branches):
            continue
        return freeze
    return None


def in_hold_scope(freeze: dict, branch: str) -> bool:
    """Tell whether a freeze's CI hold covers a branch.

    @param freeze: a freeze record.
    @param branch: the branch.
    @returns whether `hold_branches` names it, or names none, which covers every branch.
    """
    scope = freeze.get("hold_branches")
    return not scope or any(fnmatchcase(branch, glob) for glob in scope)


def hold_phrase(freeze: dict, kind: str) -> str:
    """Name one of a freeze's holds, with the branches it covers.

    @param freeze: a freeze record.
    @param kind: one of its holds.
    @returns how its description names that hold.
    """
    scope = ", ".join(freeze.get("hold_branches") or [])
    if kind == "ci" and scope:
        return f"CI reruns on {scope}"
    return HOLDS.get(kind, kind)


def describe(freeze: dict) -> str:
    """Say in one line what a freeze covers and why.

    @param freeze: a freeze record.
    @returns its scope, what else it holds, its reason, start and link.
    """
    branches = ", ".join(freeze.get("branches") or ["every branch"])
    held = "".join(f"; also {hold_phrase(freeze, kind)}" for kind in freeze.get("holds", []))
    since = f"since {freeze['since']}"
    link = f", {freeze['link']}" if freeze.get("link") else ""
    allowed = f"; it lets through {freeze['except']}" if freeze.get("except") else ""
    return (f"{freeze['repos']} into {branches}{held}: {freeze['reason']} "
            f"({since}{link}{allowed})")


def load(path: Path) -> list[dict]:
    """Read the freezes in force.

    @param path: the freeze record.
    @returns its freezes; none when the file doesn't exist.
    @raises FreezeError: when the file exists but isn't a freeze record.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:
        raise FreezeError(f"couldn't read {path}: {error}") from error
    freezes = data.get("freezes") if isinstance(data, dict) else None
    if not isinstance(freezes, list) or not all(map(well_formed, freezes)):
        raise FreezeError(f"{path} isn't a freeze record")
    return freezes


def well_formed(freeze: object) -> bool:
    """Tell whether one entry of the record has the shape every reader relies on.

    @param freeze: the entry.
    @returns whether its repos, reason and start are text, and its branches, holds and lists of
        what it cleared are lists of text.
    """
    def texts(value: object) -> bool:
        return isinstance(value, list) and all(isinstance(item, str) for item in value)

    return (
        isinstance(freeze, dict)
        and isinstance(freeze.get("repos"), str)
        and isinstance(freeze.get("reason"), str)
        and isinstance(freeze.get("since"), str)
        and (freeze.get("branches") is None or texts(freeze["branches"]))
        and all(texts(freeze[k]) for k in ("holds", "hold_branches", *_KEPT) if k in freeze)
    )


@contextmanager
def locked(path: Path) -> Iterator[None]:
    """Hold the record's lock, so two sessions changing it at once don't lose a change.

    @param path: the freeze record.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(f"{path.name}.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save(path: Path, freezes: list[dict]) -> None:
    """Write the freezes in force, replacing the file at once; with none left, remove it.

    @param path: the freeze record.
    @param freezes: the freezes to keep.
    """
    if not freezes:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}")
    tmp.write_text(json.dumps({"freezes": freezes}, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def covering_repo(freezes: list[dict], url: str) -> list[dict]:
    """List the freezes whose repos include a PR's, whatever its branch.

    @param freezes: the freezes in force.
    @param url: the PR's URL.
    @returns those freezes, in order.
    @raises FreezeError: when the URL isn't a PR's.
    """
    repo, _ = pr_identity(url)
    return [f for f in freezes if fnmatchcase(repo, f["repos"].lower())]


def add_pr(freezes: list[dict], url: str, field: str) -> list[dict]:
    """Add a PR to a list kept on each freeze covering its repo.

    @param freezes: the freezes in force; changed in place.
    @param url: the PR's URL.
    @param field: the list to add it to, `allow` or `auto_merge_disabled`.
    @returns the freezes it was added to.
    @raises FreezeError: when no freeze covers the PR's repo.
    """
    _, canonical = pr_identity(url)
    matched = covering_repo(freezes, url)
    if not matched:
        raise FreezeError(f"no freeze covers {canonical}")
    for freeze in matched:
        entries = freeze.setdefault(field, [])
        if canonical not in entries:
            entries.append(canonical)
    return matched


def allow_push(freezes: list[dict], target: str, branch: str) -> list[dict]:
    """Clear a branch for pushes on each freeze that holds pushes to its repo.

    @param freezes: the freezes in force; changed in place.
    @param target: the repo, as `<platform>/<path>`, or a PR's URL in it.
    @param branch: the branch to clear.
    @returns the freezes it was cleared on.
    @raises FreezeError: when no freeze holds pushes to that repo.
    """
    repo = repo_identity(target) if "://" in target else target.strip().lower()
    matched = [f for f in freezes
               if "push" in f.get("holds", []) and fnmatchcase(repo, f["repos"].lower())]
    if not matched:
        raise FreezeError(f"no freeze holds pushes to {repo}")
    for freeze in matched:
        entries = freeze.setdefault("allow_pushes", [])
        if f"{repo}:{branch}" not in entries:
            entries.append(f"{repo}:{branch}")
    return matched


def same_repos(freeze: dict, repos: str) -> bool:
    """Tell whether a freeze is the one on these repos, whatever their case.

    @param freeze: a freeze record.
    @param repos: a `--repos` glob.
    @returns whether they name the same repos.
    """
    return freeze["repos"].lower() == repos.lower()


def run_set(args: argparse.Namespace, path: Path) -> int:
    freezes = load(path)
    since = args.since or datetime.now().astimezone().isoformat(timespec="seconds")
    datetime.fromisoformat(since)
    holds = [h.strip() for h in (args.holds or "").split(",") if h.strip()]
    unknown = sorted(set(holds) - HOLDS.keys())
    if unknown:
        raise FreezeError(f"--holds takes {', '.join(HOLDS)}, not {', '.join(unknown)}")
    scope = [b.strip() for b in (args.hold_branches or "").split(",") if b.strip()]
    if scope and "ci" not in holds:
        raise FreezeError("--hold-branches scopes the ci hold: give it in --holds")
    fields = {
        "repos": args.repos,
        "branches": [b.strip() for b in args.branches.split(",") if b.strip()]
        if args.branches
        else None,
        "reason": " ".join(args.reason.split()),  # one line, so `holds` prints one per hold
        "link": " ".join(args.link.split()) if args.link else None,
        "since": since,
        "except": " ".join(args.except_.split()) if args.except_ else None,
        "holds": [kind for kind in HOLDS if kind in holds] or None,
        "hold_branches": scope or None,
    }
    freeze = {k: v for k, v in fields.items() if v is not None}
    index = next((i for i, f in enumerate(freezes) if same_repos(f, args.repos)), None)
    if index is None:
        freezes.append(freeze)
    else:
        freeze.update({k: freezes[index][k] for k in _KEPT if k in freezes[index]})
        freezes[index] = freeze
    save(path, freezes)
    print(describe(freeze))
    return 0


def run_lift(args: argparse.Namespace, path: Path) -> int:
    freezes = load(path)
    if args.repos:
        lifted = [f for f in freezes if same_repos(f, args.repos)]
    elif len(freezes) == 1:
        lifted = freezes
    else:
        lifted = []
    if not lifted:
        listed = "; ".join(f["repos"] for f in freezes) or "none in force"
        raise FreezeError(f"name the freeze to lift with --repos ({listed})")
    save(path, [f for f in freezes if f not in lifted])
    print(json.dumps(lifted, indent=2))
    return 0


def run_add_pr(args: argparse.Namespace, path: Path, field: str) -> int:
    freezes = load(path)
    for freeze in add_pr(freezes, args.url, field):
        print(describe(freeze))
    save(path, freezes)
    return 0


def run_allow_push(args: argparse.Namespace, path: Path) -> int:
    freezes = load(path)
    for freeze in allow_push(freezes, args.target, args.branch):
        print(describe(freeze))
    save(path, freezes)
    return 0


def run_list(path: Path) -> int:
    print(json.dumps(load(path), indent=2))
    return 0


def run_check(args: argparse.Namespace, path: Path) -> int:
    freeze = holding_freeze(load(path), args.url, args.branch)
    if freeze is None:
        return 0
    print(f"held by the merge freeze on {describe(freeze)}")
    return 1


def run_holds(args: argparse.Namespace, path: Path) -> int:
    freezes = load(path)
    repo, _ = pr_identity(args.url)
    held = [(kind, holding(freezes, kind, repo, [args.branch])) for kind in ("push", "ci")]
    for kind, freeze in held:
        if freeze:
            print(f"{kind}: held by the merge freeze on {describe(freeze)}")
    return 1 if any(freeze for _, freeze in held) else 0


def shared_state():
    """@returns the `fd-shared-state` skill's module, beside this skill's folder; None where it's absent."""
    folder = Path(__file__).resolve().parent.parent / "fd-shared-state"
    if not (folder / "state.py").is_file():
        return None
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
    import state
    return state


class SharedConflict(Exception):
    """Both sides of the shared state changed one file: only the user can settle it."""


CONFLICT = 3
"""`check` and `holds`'s exit code when the shared state conflicts."""


def sync(verb: str, message: Optional[str] = None) -> Optional[str]:
    """Bring the shared record here, or send this one's change, when a backend is chosen.

    Only the record the backend carries is synced: one a caller points elsewhere is left alone.

    @param verb: `pull` or `push`.
    @param message: what changed, for the backend's history.
    @returns None when done or not needed, else why the backend couldn't be reached.
    @raises SharedConflict: when both sides changed one file.
    """
    state = shared_state()
    if state is None or not state.configured():
        return None
    if FREEZE_FILE != state.local_dir() / "state" / "merge-freeze.json":
        return None
    try:
        state.pull() if verb == "pull" else state.push(message)
    except state.Conflict as error:
        raise SharedConflict(str(error)) from error
    except state.StateError as error:
        return str(error)
    return None


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    set_ = commands.add_parser("set")
    set_.add_argument("--repos", required=True)
    set_.add_argument("--reason", required=True)
    set_.add_argument("--branches")
    set_.add_argument("--link")
    set_.add_argument("--since")
    set_.add_argument("--except", dest="except_")
    set_.add_argument("--holds")
    set_.add_argument("--hold-branches")
    lift = commands.add_parser("lift")
    lift.add_argument("--repos")
    for name in ("allow", "auto-merge-off"):
        commands.add_parser(name).add_argument("url")
    allow_push_ = commands.add_parser("allow-push")
    allow_push_.add_argument("target")
    allow_push_.add_argument("branch")
    commands.add_parser("list")
    for name in ("check", "holds"):
        check = commands.add_parser(name)
        check.add_argument("url")
        check.add_argument("branch")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse(argv)
    try:
        unshared = sync("pull")
    except SharedConflict as error:
        if args.command in {"check", "holds"}:
            print(f"held: the shared state conflicts, and only the user can settle it: {error}")
            return CONFLICT
        unshared = str(error)
    if unshared and args.command in {"check", "holds"}:
        print(f"held: couldn't read the shared freeze record: {unshared}")
        return 2
    try:
        if args.command in {"set", "lift", "allow", "allow-push", "auto-merge-off"}:
            with locked(FREEZE_FILE):
                result = change(args)
            if not unshared:
                try:
                    unshared = sync("push", f"fd-merge-freeze: {args.command}")
                except SharedConflict as error:
                    unshared = str(error)
            if unshared:
                print(f"NOT SHARED, this machine only: {unshared}")
            return result
        if unshared:
            print(f"couldn't read the shared freeze record: {unshared}", file=sys.stderr)
            return 1
        if args.command == "list":
            return run_list(FREEZE_FILE)
        if args.command == "holds":
            return run_holds(args, FREEZE_FILE)
        return run_check(args, FREEZE_FILE)
    except (FreezeError, ValueError) as error:
        if args.command in {"check", "holds"}:
            print(f"held: {error}")
            return 2
        print(error, file=sys.stderr)
        return 1


def change(args: argparse.Namespace) -> int:
    """Run a command that changes the record, holding its lock."""
    if args.command == "set":
        return run_set(args, FREEZE_FILE)
    if args.command == "lift":
        return run_lift(args, FREEZE_FILE)
    if args.command == "allow-push":
        return run_allow_push(args, FREEZE_FILE)
    field = "allow" if args.command == "allow" else "auto_merge_disabled"
    return run_add_pr(args, FREEZE_FILE, field)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
