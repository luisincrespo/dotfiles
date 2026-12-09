#!/usr/bin/env python3
"""Keep this machine's merge freezes, and say whether one holds a PR.

A freeze stops merges into the branches it names, in the repos it names, until it's lifted. Every
merge path reads the same record at the moment it merges, so a session started or resumed during
a freeze needs no message to respect it.

A repo is named `<platform>/<path>`, as in `github/acme-org/web` or `gitlab/group/sub/project`.
In `--repos` and `--branches`, `*` matches any run of characters, `/` included, so
`github/acme-org/*` covers every repo in that org. Repos match whatever their case, as the forges
treat them; branches match exactly.

Usage:
    freeze.py set --repos <glob> --reason <text> [--branches <glob>,...] [--link <url>]
                  [--since <iso time>] [--except <text>]
    freeze.py lift [--repos <glob>]
    freeze.py allow <pr url>
    freeze.py auto-merge-off <pr url>
    freeze.py list
    freeze.py check <pr url> <target branch>

`check` prints nothing and exits 0 when no freeze holds the PR. Any other exit means don't merge:
1 when a freeze holds it, printing which, and 2 when it couldn't tell, printing why. `set` with a `--repos` already
frozen replaces that freeze, keeping the PRs it cleared and those whose auto-merge it turned off.
`lift` prints the freezes it removed as JSON, those PRs included.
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

FREEZE_FILE = Path.home() / ".agents" / "local" / "state" / "merge-freeze.json"
_GITHUB_PR = re.compile(r"^/([^/]+)/([^/]+)/pull/(\d+)")
_GITLAB_MR = re.compile(r"^/(.+?)/-/merge_requests/(\d+)")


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


def holding_freeze(freezes: list[dict], url: str, branch: str) -> Optional[dict]:
    """Find the freeze, if any, that holds a PR from merging into a branch.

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
        if branches and not any(fnmatchcase(branch, glob) for glob in branches):
            continue
        if canonical in freeze.get("allow", []):
            continue
        return freeze
    return None


def describe(freeze: dict) -> str:
    """Say in one line what a freeze covers and why.

    @param freeze: a freeze record.
    @returns its scope, reason, start and link.
    """
    branches = ", ".join(freeze.get("branches") or ["every branch"])
    since = f"since {freeze['since']}"
    link = f", {freeze['link']}" if freeze.get("link") else ""
    allowed = f"; it lets through {freeze['except']}" if freeze.get("except") else ""
    return f"{freeze['repos']} into {branches}: {freeze['reason']} ({since}{link}{allowed})"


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
    @returns whether its repos and reason are text and its branches and PR lists are lists of text.
    """
    def texts(value: object) -> bool:
        return isinstance(value, list) and all(isinstance(item, str) for item in value)

    return (
        isinstance(freeze, dict)
        and isinstance(freeze.get("repos"), str)
        and isinstance(freeze.get("reason"), str)
        and isinstance(freeze.get("since"), str)
        and (freeze.get("branches") is None or texts(freeze["branches"]))
        and all(texts(freeze[k]) for k in ("allow", "auto_merge_disabled") if k in freeze)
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
    fields = {
        "repos": args.repos,
        "branches": [b.strip() for b in args.branches.split(",") if b.strip()]
        if args.branches
        else None,
        "reason": args.reason,
        "link": args.link,
        "since": since,
        "except": args.except_,
    }
    freeze = {k: v for k, v in fields.items() if v is not None}
    index = next((i for i, f in enumerate(freezes) if same_repos(f, args.repos)), None)
    if index is None:
        freezes.append(freeze)
    else:
        kept = ("allow", "auto_merge_disabled")
        freeze.update({k: freezes[index][k] for k in kept if k in freezes[index]})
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


def run_list(path: Path) -> int:
    print(json.dumps(load(path), indent=2))
    return 0


def run_check(args: argparse.Namespace, path: Path) -> int:
    freeze = holding_freeze(load(path), args.url, args.branch)
    if freeze is None:
        return 0
    print(f"held by the merge freeze on {describe(freeze)}")
    return 1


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
    lift = commands.add_parser("lift")
    lift.add_argument("--repos")
    for name in ("allow", "auto-merge-off"):
        commands.add_parser(name).add_argument("url")
    commands.add_parser("list")
    check = commands.add_parser("check")
    check.add_argument("url")
    check.add_argument("branch")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse(argv)
    try:
        if args.command in {"set", "lift", "allow", "auto-merge-off"}:
            with locked(FREEZE_FILE):
                if args.command == "set":
                    return run_set(args, FREEZE_FILE)
                if args.command == "lift":
                    return run_lift(args, FREEZE_FILE)
                field = "allow" if args.command == "allow" else "auto_merge_disabled"
                return run_add_pr(args, FREEZE_FILE, field)
        if args.command == "list":
            return run_list(FREEZE_FILE)
        return run_check(args, FREEZE_FILE)
    except (FreezeError, ValueError) as error:
        if args.command == "check":
            print(f"held: {error}")
            return 2
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
