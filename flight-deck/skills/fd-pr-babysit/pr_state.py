#!/usr/bin/env python3
"""Keep a PR's babysitting state: what a cycle has already handled, the work waiting for the PR's
branch to be checked out, and a fingerprint of the description the skills wrote.

A PR is named `<platform>:<repo path>#<number>` (e.g. `github:acme/web#12`, `gitlab:group/app#7`:
the repo's path, not GitLab's numeric project id; `!` for `#` works too), and its state lives in one
file per PR on this machine.

Usage:
    pr_state.py path <pr>            print the state file's path
    pr_state.py init <pr>            create the state file, or add the fields an older one lacks
    pr_state.py remove <pr>          delete it, once the PR merged or closed
    pr_state.py queue <pr> <what>    queue work that needs the checkout, written at once; says
                                     `queued` the first time and `already queued` after
    pr_state.py done <pr> <what>     take it off the queue, once it ran or no longer applies
    pr_state.py set <pr>             write the fields of the JSON object on stdin, each replacing
                                     the file's value, and leaving the rest as they are now
    pr_state.py body-ours <pr>       whether the description on stdin is still the one the
                                     skills last wrote, so they may rewrite it
    pr_state.py body-mark <pr>       record the description on stdin as the one they wrote

The description is compared by a fingerprint that leaves out its screenshots block, line endings
and trailing spaces, which change without anyone editing the prose.

Exit codes: 0 done (body-ours: still the skills'); 1 (body-ours only) someone edited the prose
since; 2 it couldn't run: a PR not named that way, a state file it can't read, no description on
stdin, or fields `set` doesn't take (nothing recorded).
"""

import argparse
import copy
import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

sys.dont_write_bytecode = True

DEFAULTS = {
    "addressed_thread_ids": [],
    "seen_human_note_ids": [],
    "shown_but_unaddressed_thread_ids": [],
    "last_pipeline_id": None,
    "failed_fix_counts": {},
    "e2e_retry_counts": {},
    "metadata_synced_head_sha": None,
    "managed_title": None,
    "managed_body_hash": None,
    "screenshot_nudged": False,
    "head_seen_at": None,
    "re_reviewed_head": None,
    "needs_checkout": [],
}
"""Every field of a new state file, and the value an older file that lacks one gets."""

OWN_COMMANDS = {"needs_checkout": "queue and done", "managed_body_hash": "body-ours and body-mark"}
"""The fields `set` refuses, each with the commands that write it."""

SCREENSHOTS = re.compile(r"<!-- pr:screenshots:start -->.*?<!-- pr:screenshots:end -->", re.S)
"""The skill-owned screenshots block in a description, which the skills replace on their own."""

_PR = re.compile(r"^(github|gitlab):(.+)[#!](\d+)$")


def folder() -> Path:
    """@returns the folder PR state files live in on this machine."""
    return Path.home() / ".claude" / "cache" / "deliver"


def state_path(pr: str) -> Path:
    """@returns the state file of a PR named `<platform>:<repo path>#<number>`.
    @raises ValueError: when it isn't named that way."""
    found = _PR.match(pr)
    if not found:
        raise ValueError(f"name the PR as <platform>:<repo path>#<number>, e.g. github:acme/web#12, not {pr!r}")
    platform, repo, number = found.groups()
    return folder() / f"pr-{platform}-{repo.replace('/', '-')}-{number}.json"


def load(path: Path) -> dict:
    """@returns the state, with any field it lacks set to its default; a missing file reads as new.
    A description fingerprint from before this script (any form but `sha256:`) can't be compared,
    so it reads as none.
    @raises ValueError: when the file isn't a JSON object."""
    try:
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as error:
        raise ValueError(f"can't read {path}: {error}") from error
    if not isinstance(state, dict):
        raise ValueError(f"{path} isn't a state file: not a JSON object")
    state = {**copy.deepcopy(DEFAULTS), **state}
    if not str(state["managed_body_hash"]).startswith("sha256:"):
        state["managed_body_hash"] = None
    return state


def save(path: Path, state: dict) -> None:
    """Replace the file in one step, so a reader never sees half of it, from a draft of its own."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, spare = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(json.dumps(state, indent=2) + "\n")
    os.chmod(spare, 0o644)
    os.replace(spare, path)


@contextmanager
def changing() -> Iterator[None]:
    """Hold this machine's lock on PR state while a file is read, changed and written, so two
    writers changing one PR's state at once don't lose either change."""
    folder().mkdir(parents=True, exist_ok=True)
    with open(folder() / ".pr-state.lock", "a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)  # closing the file lets the next writer in
        yield


def described(body: str) -> str:
    """@returns the description read from stdin.
    @raises ValueError: when there's none, as when reading it from the platform failed."""
    if not body.strip():
        raise ValueError("no description on stdin, so nothing was compared or recorded: read it "
                         "from the platform again")
    return body


def queue(path: Path, what: str) -> str:
    """Queue work for when the PR's branch is checked out, once per kind of work.

    @returns what to say: `queued`, or `already queued`."""
    state = load(path)
    if any(isinstance(item, dict) and item.get("what") == what for item in state["needs_checkout"]):
        return f"already queued: {what}"
    since = datetime.now(timezone.utc).isoformat(timespec="seconds")
    state["needs_checkout"].append({"what": what, "since": since})
    save(path, state)
    return f"queued: {what}"


def done(path: Path, what: str) -> str:
    """Take work off the queue.

    @returns what to say: `done`, or `not queued`."""
    state = load(path)
    left = [i for i in state["needs_checkout"] if not (isinstance(i, dict) and i.get("what") == what)]
    if len(left) == len(state["needs_checkout"]):
        return f"not queued: {what}"
    state["needs_checkout"] = left
    save(path, state)
    return f"done: {what}"


def fields(text: str) -> dict:
    """@returns the fields `set` was given, read from a JSON object.
    @raises ValueError: when it isn't one, or names a field that isn't in the state file or that
        another command writes."""
    try:
        given = json.loads(text)
    except ValueError as error:
        raise ValueError(f"set reads a JSON object on stdin: {error}") from error
    if not isinstance(given, dict) or not given:
        raise ValueError("set reads a JSON object on stdin, naming at least one field")
    for name in given:
        if name in OWN_COMMANDS:
            raise ValueError(f"{name} is written by `{OWN_COMMANDS[name]}`, not set: nothing was written")
        if name not in DEFAULTS:
            raise ValueError(f"the state file has no field {name}: nothing was written")
    return given


def set_fields(path: Path, given: dict) -> str:
    """Write each given field into the state file as it is now, the rest left as they are.

    @returns what to say."""
    state = load(path)
    state.update(given)
    save(path, state)
    return "set " + ", ".join(sorted(given))


def body_hash(body: str) -> str:
    """@returns a fingerprint of a description that ignores its screenshots block, line endings and
    trailing whitespace, which a platform's editor can change without anyone editing the prose."""
    text = SCREENSHOTS.sub("", body.replace("\r\n", "\n").replace("\r", "\n"))
    text = "\n".join(line.rstrip() for line in text.split("\n")).strip()
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def body_ours(path: Path, body: str) -> tuple[int, str]:
    """Whether a description is still the one the skills last wrote.

    With no fingerprint to compare, the description is taken as the skills' own and recorded:
    reading it as a person's edit would stop the description following the code for every PR open
    when this script arrived.

    @returns 0 and why when it's still the skills', else 1 and why not.
    """
    state = load(path)
    stored, current = state.get("managed_body_hash"), body_hash(body)
    if stored == current:
        return 0, "the description is the one the skills last wrote"
    if stored is not None:
        return 1, "someone edited the description since the skills last wrote it"
    state["managed_body_hash"] = current
    save(path, state)
    return 0, "no fingerprint to compare yet: took the current description as the skills' own"


def body_mark(path: Path, body: str) -> str:
    """Record a description as the one the skills wrote.

    @returns what to say."""
    state = load(path)
    state["managed_body_hash"] = body_hash(body)
    save(path, state)
    return "recorded the description as the skills' own"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("path", "init", "remove", "body-ours", "body-mark", "set"):
        commands.add_parser(name).add_argument("pr")
    for name in ("queue", "done"):
        command = commands.add_parser(name)
        command.add_argument("pr")
        command.add_argument("what")
    args = parser.parse_args(argv)
    code = 0
    try:
        path = state_path(args.pr)
        if args.command == "path":
            print(path)
            return 0
        if args.command in ("body-ours", "body-mark"):
            body = described(sys.stdin.read())
        elif args.command == "set":
            given = fields(sys.stdin.read())
        with changing():
            if args.command == "body-ours":
                code, said = body_ours(path, body)
            elif args.command == "body-mark":
                said = body_mark(path, body)
            elif args.command == "init":
                save(path, load(path))
                said = str(path)
            elif args.command == "remove":
                existed = path.exists()
                path.unlink(missing_ok=True)
                said = "removed" if existed else "there was none"
            elif args.command == "set":
                said = set_fields(path, given)
            elif args.command == "queue":
                said = queue(path, args.what)
            else:
                said = done(path, args.what)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    print(said)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
