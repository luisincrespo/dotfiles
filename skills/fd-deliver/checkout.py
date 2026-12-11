#!/usr/bin/env python3
"""Share a task worktree's checkout between the skills that change it, and keep a branch current
without one.

An `fd-deliver` task keeps every unit's branch in one worktree, so several PRs are babysat while one
branch is checked out (`refs/shared-checkout.md` says why). Whoever changes the checkout takes its
lock first; work that needs a PR's files runs only while that PR's branch is checked out and clean;
and a branch is merged forward with its base without touching the checkout at all.

Usage:
    checkout.py lock <worktree> --for <skill>:<pr or task> [--pr <number>]
        take the lock, printing the token to pass on with --lock-token
    checkout.py holds <worktree> --token <token>
        whether that token holds the lock
    checkout.py release <worktree> --token <token>
        release the lock, only while that token holds it
    checkout.py status <worktree>
        who holds the lock, and since when
    checkout.py checked-out <worktree> <branch> [--token <token>] [--sync]
        whether the branch is checked out there, the tree clean (untracked files included) and no
        merge in progress, with the lock held when --token names it; --sync, which needs the
        token, then brings the branch to origin's head, merging when local commits diverge,
        never rebasing
    checkout.py sync-branch <source> <target> [--repo <dir>] [--max-behind <n>]
        merge origin/<target> into origin/<source> and push it, with no checkout; more than n
        commits behind, leave it for the checkout. Never pushes to origin's default branch.

Exit codes:
    lock         0 taken, 3 held by another (who, for how long, and how to free it printed)
    holds        0 yes, 1 no
    release      0 released, or nobody held it; 3 held by another, left alone
    status       0
    checked-out  0 yes (with --sync, at origin's head too), 1 no (why printed),
                 2 couldn't tell or couldn't sync, for the user: the worktree isn't a checkout
                 here, a fetch or merge failed, or local and remote commits conflict (merge aborted)
    sync-branch  0 merged and pushed, or already current; 1 it needs the checkout (conflicts, or
                 too far behind); 2 an error, the remote refusing the push included; 3 the
                 branch moved since the fetch, so the push lost a race
"""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

sys.dont_write_bytecode = True

LONG_HELD = timedelta(minutes=30)
"""Held this long, a lock is worth naming to the user: its session may have died."""

HELD_ELSEWHERE = 3


def locks() -> Path:
    """@returns the folder of checkout locks on this machine, shared by every harness."""
    return Path.home() / ".claude" / "cache" / "deliver" / "locks"


def lock_dir(worktree: str) -> Path:
    """@returns the lock for a worktree: its absolute path with slashes as dashes. Symlinks aren't
    followed, as the skills named the lock before this script did, so both find the same one."""
    return locks() / os.path.abspath(os.path.expanduser(worktree)).replace("/", "-")


def now() -> datetime:
    """@returns the time now, in UTC."""
    return datetime.now(timezone.utc)


def holder(folder: Path) -> Optional[dict]:
    """@returns who holds the lock, or None when nobody does. A lock whose taker never recorded
    itself (it died between the two steps) reads as held by `unknown` since the folder was made."""
    if not folder.is_dir():
        return None
    try:
        owner = json.loads((folder / "owner.json").read_text(encoding="utf-8"))
        if isinstance(owner, dict) and owner.get("owner"):
            return owner
    except (OSError, ValueError):
        pass
    made = datetime.fromtimestamp(folder.stat().st_mtime, timezone.utc)
    return {"owner": "unknown", "pr": None, "at": made.isoformat(timespec="seconds")}


def ago(delta: timedelta) -> str:
    """@returns a duration the way a report shows it: `45m`, `5h`, `2d`."""
    minutes = max(int(delta.total_seconds() // 60), 0)
    if minutes < 120:
        return f"{minutes}m"
    if minutes < 48 * 60:
        return f"{minutes // 60}h"
    return f"{minutes // (24 * 60)}d"


def describe(owner: dict, worktree: str) -> str:
    """@returns who holds a lock and since when; a hold long enough that its session may have died
    also says how long, and how the user frees it once that session is gone."""
    since = owner.get("at") or "an unknown time"
    line = f"held by {owner.get('owner')}" + (f" (PR {owner['pr']})" if owner.get("pr") else "")
    line += f" since {since}"
    try:
        held = now() - datetime.fromisoformat(str(since).replace("Z", "+00:00"))
    except ValueError:
        return line
    if held > LONG_HELD:
        line += (f": held {ago(held)}, so its session may have died. Once it's gone, "
                 f"`checkout.py release {worktree} --token {owner.get('owner')}` frees it")
    return line


def take(worktree: str, purpose: str, pr: Optional[int]) -> tuple[int, str]:
    """Take the lock: `mkdir` fails when the folder exists, which is what makes it a lock."""
    folder = lock_dir(worktree)
    folder.parent.mkdir(parents=True, exist_ok=True)
    try:
        folder.mkdir()
    except FileExistsError:
        return HELD_ELSEWHERE, describe(holder(folder) or {"owner": "unknown"}, worktree)
    token = f"{purpose}:{secrets.token_hex(4)}"
    record = {"owner": token, "pr": pr, "at": now().isoformat(timespec="seconds")}
    (folder / "owner.json").write_text(json.dumps(record) + "\n", encoding="utf-8")
    return 0, token


def holds(worktree: str, token: str) -> bool:
    """@returns whether `token` holds the worktree's lock."""
    owner = holder(lock_dir(worktree))
    return bool(owner) and owner.get("owner") == token


def release(worktree: str, token: str) -> tuple[int, str]:
    """Release the worktree's lock when `token` holds it.

    @returns the exit code, and what to say."""
    folder = lock_dir(worktree)
    owner = holder(folder)
    if owner is None:
        return 0, "nobody held it"
    if owner.get("owner") != token:
        return HELD_ELSEWHERE, describe(owner, worktree) + "; left alone"
    (folder / "owner.json").unlink(missing_ok=True)
    folder.rmdir()
    return 0, "released"


def git(cwd: str, *args: str) -> subprocess.CompletedProcess:
    """Run git in `cwd`, never stopping to prompt for credentials."""
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def bad_branch(name: str) -> Optional[str]:
    """@returns why `name` can't be a branch this script hands git, or None when it can: a name
    starting with `-` would reach git as an option."""
    if name.startswith("-") or subprocess.run(["git", "check-ref-format", f"refs/heads/{name}"],
                                              capture_output=True).returncode != 0:
        return f"{name!r} isn't a branch name"
    return None


def fetch(repo: str, *branches: str) -> subprocess.CompletedProcess:
    """Fetch branches into their remote-tracking refs, named in full: a single-branch clone's
    configured refspec would leave those refs alone."""
    return git(repo, "fetch", "--quiet", "origin",
               *(f"+refs/heads/{b}:refs/remotes/origin/{b}" for b in branches))


def checked_out(worktree: str, branch: str, token: Optional[str], sync: bool) -> tuple[int, str]:
    """Whether a PR counts as checked out (`refs/shared-checkout.md`), and with `sync`, bring it to
    origin's head: fast-forward, else merge, never rebase.

    It counts when the branch is checked out there, the tree is clean (untracked files included,
    since `git add -A` would commit them and `worktree remove --force` would destroy them) and no
    merge is in progress. The sync is there because a pushed no-checkout merge or a teammate's push
    leaves the local branch behind otherwise."""
    if bad_branch(branch):
        return 2, bad_branch(branch)
    if token is not None and not holds(worktree, token):
        return 1, "this token doesn't hold the checkout lock: another session may have taken it"
    head = git(worktree, "symbolic-ref", "--quiet", "HEAD")
    if head.returncode not in (0, 1):
        return 2, f"{worktree} isn't a git checkout here: {head.stderr.strip()}"
    current = head.stdout.strip()
    if current != f"refs/heads/{branch}":
        shown = current.removeprefix("refs/heads/") if current else "a detached HEAD"
        return 1, f"{shown} is checked out, not {branch}"
    changed = git(worktree, "status", "--porcelain", "--untracked-files=normal").stdout.splitlines()
    if changed:
        return 1, f"the tree has {len(changed)} uncommitted or untracked change(s)"
    if git(worktree, "rev-parse", "--quiet", "--verify", "MERGE_HEAD").returncode == 0:
        return 1, "a merge is in progress"
    if not sync:
        return 0, f"{branch} is checked out, clean"
    before = git(worktree, "rev-parse", "HEAD").stdout.strip()
    fetched = fetch(worktree, branch)
    if fetched.returncode != 0:
        return 2, f"couldn't fetch origin/{branch}: {fetched.stderr.strip()}"
    remote = f"refs/remotes/origin/{branch}"
    if git(worktree, "merge", "--quiet", "--ff-only", remote).returncode != 0:
        merged = git(worktree, "merge", "--quiet", "--no-ff", "--no-edit", remote)
        if merged.returncode != 0:
            conflicted = git(worktree, "diff", "--name-only", "--diff-filter=U").stdout.split()
            merging = git(worktree, "rev-parse", "--quiet", "--verify", "MERGE_HEAD").returncode == 0
            aborted = git(worktree, "merge", "--abort").returncode == 0 if merging else True
            left = "" if aborted else " The merge couldn't be aborted: the tree is mid-merge."
            if not conflicted:
                return 2, f"couldn't merge origin/{branch}: {merged.stderr.strip()}.{left}"
            return 2, (f"{branch}'s local and remote commits conflict in {', '.join(conflicted)}: "
                       f"merge aborted, for the user. Change nothing in this PR until it's resolved.{left}")
    after = git(worktree, "rev-parse", "HEAD").stdout.strip()
    if after == before:
        return 0, f"{branch} is checked out, clean, at origin's head {after[:12]}"
    return 0, (f"{branch} is checked out, clean, and moved from {before[:12]} to {after[:12]}: "
               "read the PR again before going on")


def sync_branch(source: str, target: str, repo: str, max_behind: Optional[int] = None
                ) -> tuple[int, str]:
    """Merge origin/<target> into origin/<source> and push it, never touching a checkout.

    Both SHAs are read once and used for the merge and its parents: reading the source again could
    pair the old tree with a newer parent, and the push would drop the newer commit. The push is
    plain, never forced, and never sent without a commit (an empty one deletes the branch), nor to
    origin's default branch (arguments swapped by mistake would merge the PR into it). The merge
    commit is signed when the user signs their commits (`commit.gpgSign`), which `commit-tree`
    doesn't do on its own.
    """
    for name in (source, target):
        if bad_branch(name):
            return 2, bad_branch(name)
    default = git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD").stdout.strip()
    if source == target or default == f"refs/remotes/origin/{source}":
        return 2, f"won't push to {source}: it's origin's default branch, or the target itself"
    fetched = fetch(repo, target, source)
    if fetched.returncode != 0:
        return 2, f"couldn't fetch origin/{target} and origin/{source}: {fetched.stderr.strip()}"
    src = git(repo, "rev-parse", "--verify", f"refs/remotes/origin/{source}").stdout.strip()
    tgt = git(repo, "rev-parse", "--verify", f"refs/remotes/origin/{target}").stdout.strip()
    if not src or not tgt:
        return 2, f"origin/{source} or origin/{target} isn't there"
    if git(repo, "merge-base", "--is-ancestor", tgt, src).returncode == 0:
        return 0, f"{source} is already current with {target}"
    behind = git(repo, "rev-list", "--count", f"{src}..{tgt}").stdout.strip()
    if max_behind is not None and behind.isdigit() and int(behind) > max_behind:
        return 1, f"{source} is {behind} commits behind {target}: too stale to merge without the checkout"
    tree = git(repo, "merge-tree", "--write-tree", src, tgt)
    if tree.returncode == 1:
        return 1, f"{source} conflicts with {target}: it needs the checkout"
    if tree.returncode != 0:
        return 2, f"merge-tree failed: {tree.stderr.strip()}"
    signs = git(repo, "config", "--type=bool", "--get", "commit.gpgSign").stdout.strip() == "true"
    commit = git(repo, "commit-tree", *(["-S"] if signs else []), tree.stdout.splitlines()[0],
                 "-p", src, "-p", tgt, "-m", f"Merge origin/{target} into {source}")
    sha = commit.stdout.strip()
    if commit.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", sha):
        return 2, f"no commit to push: {commit.stderr.strip()}"
    pushed = git(repo, "push", "--porcelain", "origin", f"{sha}:refs/heads/{source}")
    if pushed.returncode != 0:
        said = f"{pushed.stdout.strip()} {pushed.stderr.strip()}".strip()
        if re.search(r"\[rejected\].*\((fetch first|non-fast-forward)\)", pushed.stdout):
            return 3, f"push rejected, so {source} moved since the fetch: {said}"
        return 2, f"the remote refused the push to {source}: {said}"
    return 0, f"merged origin/{target} into {source} and pushed {sha[:12]}"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    lock = commands.add_parser("lock")
    lock.add_argument("worktree")
    lock.add_argument("--for", dest="purpose", required=True)
    lock.add_argument("--pr", type=int)
    for name in ("holds", "release"):
        command = commands.add_parser(name)
        command.add_argument("worktree")
        command.add_argument("--token", required=True)
    commands.add_parser("status").add_argument("worktree")
    out = commands.add_parser("checked-out")
    out.add_argument("worktree")
    out.add_argument("branch")
    out.add_argument("--token")
    out.add_argument("--sync", action="store_true")
    sync = commands.add_parser("sync-branch")
    sync.add_argument("source")
    sync.add_argument("target")
    sync.add_argument("--repo", default=".")
    sync.add_argument("--max-behind", type=int)
    args = parser.parse_args(argv)
    if args.command == "checked-out" and args.sync and not args.token:
        parser.error("--sync changes the checkout, so it needs the lock: pass --token")
    if args.command == "lock":
        code, said = take(args.worktree, args.purpose, args.pr)
    elif args.command == "holds":
        code, said = (0, "yes") if holds(args.worktree, args.token) else (1, "no")
    elif args.command == "release":
        code, said = release(args.worktree, args.token)
    elif args.command == "status":
        owner = holder(lock_dir(args.worktree))
        code, said = 0, describe(owner, args.worktree) if owner else "free"
    elif args.command == "checked-out":
        code, said = checked_out(args.worktree, args.branch, args.token, args.sync)
    else:
        code, said = sync_branch(args.source, args.target, args.repo, args.max_behind)
    print(said)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
