#!/usr/bin/env python3
"""Pin a Claude Code background session, or carry its pin to the session that replaces it.

The user pins a session in the agents dashboard (Ctrl+T), which keeps the pins in
`~/.claude/jobs/pins.json`: a JSON list of job ids, each a job folder's name (seen on 2.1.346).
A session restarted fresh gets a new job id, so its pin stays behind unless something rewrites
the list. That record isn't a documented interface, so this is the one place that writes it, and
the place to fix when its format changes.

Usage:
    pin.py pinned                            print the pinned job ids, one per line
    pin.py pin <job>                         pin <job>, at the end of the list
    pin.py carry <from> <to> [--was-pinned]  <to> takes <from>'s pin, at its place in the list;
                                             with --was-pinned, also when <from> has left the list
                                             since the caller read it pinned
"""

import json
import os
import sys
import tempfile
from pathlib import Path


def pins_file() -> Path:
    """Returns the file that holds the pins, under `CLAUDE_CONFIG_DIR` when that's set."""
    config = os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    return Path(config) / "jobs" / "pins.json"


def read(path: Path) -> list[str]:
    """Reads the pinned job ids.

    Args:
        path: the pins file.

    Returns:
        The ids in the file's order; none when it's missing.

    Raises:
        ValueError: when the file isn't a JSON list of ids, so its format changed.
    """
    try:
        pins = json.loads(path.read_text())
    except FileNotFoundError:
        return []
    if not isinstance(pins, list) or not all(isinstance(pin, str) for pin in pins):
        raise ValueError(f"{path} isn't a list of job ids any more: fix pin.py")
    return pins


def carry(pins: list[str], old: str, new: str, was_pinned: bool) -> list[str]:
    """Moves a pin from one job to the job that replaces it.

    Args:
        pins: the pinned job ids, in order.
        old: the job the pin is on, or was.
        new: the job that replaces it.
        was_pinned: whether `old` was pinned when the caller read it, so `new` takes a pin even
            when `old` has left the list since.

    Returns:
        The new list, unchanged when `old` has no pin to carry.
    """
    if old == new:
        return pins
    if old in pins:
        return [new if pin == old else pin for pin in pins if pin != new]
    return pins + [new] if was_pinned and new not in pins else pins


def pin(pins: list[str], job: str) -> list[str]:
    """Pins a job.

    Args:
        pins: the pinned job ids, in order.
        job: the job to pin.

    Returns:
        The new list, with `job` last; unchanged when it's pinned already.
    """
    return pins if job in pins else pins + [job]


def write(path: Path, pins: list[str]) -> None:
    """Writes the pins the way Claude Code does, replacing the file in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(pins, indent=2))
    os.replace(tmp, path)


def main(argv: list[str]) -> int:
    """Prints the pins, pins a job or carries a pin, saying what it did in one `PIN:` line.

    Args:
        argv: the arguments after the script name.

    Returns:
        The exit code: 0 when it did what was asked, or found nothing to do; 1 otherwise.
    """
    args = [a for a in argv if a != "--was-pinned"]
    path = pins_file()
    try:
        pins = read(path)
        if args == ["pinned"]:
            print("\n".join(pins))
            return 0
        if len(args) == 2 and args[0] == "pin":
            job = args[1]
            pinned = pin(pins, job)
            if pinned == pins:
                print(f"PIN: {job} is pinned already")
                return 0
            write(path, pinned)
            print(f"PIN: pinned {job}")
            return 0
        if len(args) != 3 or args[0] != "carry":
            print(__doc__.strip().split("\n\n")[-1])
            return 1
        _, old, new = args
        moved = carry(pins, old, new, "--was-pinned" in argv)
        if moved == pins:
            print(f"PIN: {new} is pinned already" if new in pins
                  else f"PIN: {old} isn't pinned, so there was nothing to carry")
            return 0
        write(path, moved)
    except (OSError, ValueError) as err:
        doing = {"pin": "pin it", "carry": "carry it"}.get(args[0] if args else "", "read the pins")
        print(f"PIN: couldn't {doing}: {err}")
        return 1
    print(f"PIN: carried from {old} to {new}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
