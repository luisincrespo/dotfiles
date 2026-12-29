#!/usr/bin/env python3
"""Append one skill run to the run log, `~/.agents/local/state/run-log.jsonl`.

What counts as a hit or a miss is in `../fd-refs/run-log.md`. This only writes the line, so every skill
writes the same format.

Usage:
    log_run.py --skill <name> [--repo <host>/<owner>/<name>] [--target <PR or branch>]
               [--hit <file> <rule> <what it changed>]...
               [--miss <user|reviewer|ci|self> <what> <should-have file, or ""> <yes|no>]...

A miss names the file whose rule or check should have caught it, and ends with whether this run
captured it as an edit.
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

RUN_LOG = Path.home() / ".agents" / "local" / "state" / "run-log.jsonl"
CATCHERS = ("user", "reviewer", "ci", "self")


SESSION_IDS = {"codex": ("CODEX_SESSION_ID", "CODEX_THREAD_ID"),
               "claude": ("CLAUDE_CODE_SESSION_ID",)}
"""What each harness calls the session's id in the environment of the commands it runs, by its
folder in Flight Deck's `tools/`."""


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse and check the command line.

    @param argv: the arguments, without the program name.
    @returns the parsed arguments; exits with a usage error when they don't parse.
    """
    parser = argparse.ArgumentParser(description="Append one skill run to the run log.")
    parser.add_argument("--skill", required=True)
    parser.add_argument("--repo", default="")
    parser.add_argument("--target", default="")
    parser.add_argument(
        "--hit", nargs=3, action="append", default=[], metavar=("FILE", "RULE", "CHANGED")
    )
    parser.add_argument(
        "--miss",
        nargs=4,
        action="append",
        default=[],
        metavar=("BY", "WHAT", "SHOULD_HAVE", "CAPTURED"),
    )
    args = parser.parse_args(argv)
    for by, _, _, captured in args.miss:
        if by not in CATCHERS:
            parser.error(f"a miss's BY is one of {', '.join(CATCHERS)}, not {by!r}")
        if captured not in ("yes", "no"):
            parser.error(f"a miss's CAPTURED is yes or no, not {captured!r}")
    return args


def running_in(env: Mapping[str, str]) -> tuple[str, str]:
    """Say what the run is in.

    @param env: the environment.
    @returns the harness, by its folder in Flight Deck's `tools/`, and the session's id; both ""
        in a harness that doesn't say, or in one started from another, whose id it passes on.
    """
    ids = {harness: next(filter(None, map(env.get, names)), "")
           for harness, names in SESSION_IDS.items()}
    found = [(harness, id) for harness, id in ids.items() if id]
    return found[0] if len(found) == 1 else ("", "")


def run_line(args: argparse.Namespace, at: datetime, harness: str, session: str) -> dict:
    """Build the log line for one run.

    @param args: the parsed command line.
    @param at: when the run ended.
    @param harness: the harness it's in, or "" when that can't be told.
    @param session: the session's id, or "" when that can't be told.
    @returns the line, ready to serialise.
    """
    return {
        "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "skill": args.skill,
        "harness": harness,
        "session": session,
        "repo": args.repo,
        "target": args.target,
        "hits": [{"file": f, "rule": rule, "changed": changed} for f, rule, changed in args.hit],
        "misses": [
            {"by": by, "what": what, "should_have": should_have, "captured": captured == "yes"}
            for by, what, should_have, captured in args.miss
        ],
    }


def main(argv: list[str]) -> int:
    """Append the run described by the command line.

    @param argv: the arguments, without the program name.
    @returns the exit status.
    """
    line = run_line(parse_args(argv), datetime.now(timezone.utc), *running_in(os.environ))
    RUN_LOG.parent.mkdir(parents=True, exist_ok=True)
    with RUN_LOG.open("a", encoding="utf-8") as log:
        log.write(json.dumps(line, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
