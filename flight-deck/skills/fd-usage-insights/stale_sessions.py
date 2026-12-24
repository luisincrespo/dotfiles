#!/usr/bin/env python3
"""List the live Claude Code sessions working from an outdated copy of a skill's files.

A session reads a skill's files when it loads it, and works from those copies until it ends. Given
the files a change touched, this names each running session that touched the skill before a file
changed and hasn't loaded that file whole since (invoking the skill again reloads only its
`SKILL.md`), unless a shell command of its named the file in the minute before it changed, which
is that session writing it; and, for the
`AGENTS.md` that `~/.claude/CLAUDE.md` links to, each one started before it changed. A shell read
can't show which text a session holds, so a doubtful case is reported: a redundant note costs less
than a missed one. This session is left out.

Usage:
    stale_sessions.py <changed file>...

Prints one line per session, `<name>\t<skill>/<file>,...`, and nothing when every session is
current. A file that's gone counts as changed now.
"""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

from transcripts import (
    LOAD_MARKERS,
    PROJECTS_DIR,
    WHOLE,
    SkillLoad,
    loads_in,
    read_records,
    transcript_of,
)

RULES_FILE = "AGENTS.md"
RULES_LINK = PROJECTS_DIR.parent / "CLAUDE.md"
LIVE_STATES = {"working", "blocked"}
SAME_EDIT = timedelta(seconds=60)
"""How long after a session's own write a file's change time can land: the transcript records the
call just before the file is written."""
SHARED_FOLDER = "fd-refs"
"""The files the skills share. It's no skill, so a session has an old copy only of one it read."""
_SKILL_FILE = re.compile(r"(?:^|/)skills/([^/]+)/(.+)$")


def changed_files(
    paths: Iterable[Path], now: datetime, rules: Optional[Path]
) -> dict[str, datetime]:
    """Key each changed skill file by `<skill>/<file>`, with when it last changed.

    @param paths: the changed files; ones in no skill folder are left out, except the rules file.
    @param now: the time to use for a file that no longer exists.
    @param rules: the rules file sessions load at start, or None when there's none.
    @returns `<skill>/<file>` keys, plus `AGENTS.md` when the rules file changed, each with when.
    """
    changed: dict[str, datetime] = {}
    for path in paths:
        if rules is not None and path.resolve() == rules:
            key = RULES_FILE
        else:
            found = _SKILL_FILE.search(path.as_posix())
            if not found:
                continue
            key = f"{found.group(1)}/{found.group(2)}"
        at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) if path.exists() else now
        changed[key] = max(at, changed.get(key, at))
    return changed


def stale_files(
    loads: Iterable[SkillLoad], changed: dict[str, datetime], started_at: datetime
) -> list[str]:
    """Name the changed files a session holds an older copy of.

    @param loads: the session's skill loads.
    @param changed: each changed file with when it changed, as `changed_files` keys them.
    @param started_at: when the session started, which is when it read the rules file.
    @returns the changed files of skills it touched before the change and hasn't refreshed since,
        and the shared files it read then, sorted; plus `AGENTS.md` when it started before that changed.
    """
    first_touch: dict[str, datetime] = {}
    current_until: dict[str, datetime] = {}
    shell_named: dict[str, list[datetime]] = {}
    for load in loads:
        key = f"{load.skill}/{load.file}"
        # A command that names the folder, or a pattern in it, may have read any file there.
        touched = key if load.skill == SHARED_FOLDER and load.file.endswith(".md") else load.skill
        first_touch[touched] = min(load.at, first_touch.get(touched, load.at))
        if load.how in WHOLE:
            until = load.at + (SAME_EDIT if load.how == "write" else timedelta(0))
            current_until[key] = max(until, current_until.get(key, until))
        elif load.how == "mention" and load.file:
            shell_named.setdefault(key, []).append(load.at)
    stale = []
    for key, at in changed.items():
        skill = key.split("/", 1)[0]
        touches = [first_touch[name] for name in ((skill, key) if skill == SHARED_FOLDER else (skill,))
                   if name in first_touch]
        if key == RULES_FILE or not touches or min(touches) >= at:
            continue
        if key in current_until and current_until[key] >= at:
            continue
        if any(at - SAME_EDIT <= named <= at for named in shell_named.get(key, [])):
            continue
        stale.append(key)
    if RULES_FILE in changed and started_at < changed[RULES_FILE]:
        stale.append(RULES_FILE)
    return sorted(stale)


def live_sessions() -> list[dict]:
    """List the background sessions working or waiting on the user, but this one.

    @returns their rows as `claude agents --json --all` gives them.
    """
    listing = subprocess.run(
        ["claude", "agents", "--json", "--all"], capture_output=True, text=True, check=True
    ).stdout
    own = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    return [
        row
        for row in json.loads(listing)
        if row.get("state") in LIVE_STATES and row.get("sessionId") != own
    ]


def main(argv: list[str]) -> int:
    """Print the sessions holding an old copy of a changed file.

    @param argv: the changed files.
    @returns the exit status.
    """
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    rules = RULES_LINK.resolve() if RULES_LINK.exists() else None
    changed = changed_files((Path(arg) for arg in argv), datetime.now(timezone.utc), rules)
    if not changed:
        return 0
    for session in live_sessions():
        transcript = transcript_of(session["sessionId"])
        loads = (
            load
            for record in (read_records(transcript, LOAD_MARKERS) if transcript else [])
            for load in loads_in(record)
        )
        started_at = datetime.fromtimestamp(session["startedAt"] / 1000, timezone.utc)
        stale = stale_files(loads, changed, started_at)
        if stale:
            print(f"{session.get('name') or session['id']}\t{','.join(stale)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
