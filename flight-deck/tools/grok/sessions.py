"""Grok Build's session operations, for `flight-deck start`, which opens its view and carries a session
on into it or out of it.

A session is a folder, `$GROK_HOME/sessions/<folder it started in>/<id>/` (`GROK_HOME` is `~/.grok`
unless set): `summary.json` has its folder, its titles and its `session_kind`, which one the user
opened lacks and one `grok -p` ran has as "headless"; `chat_history.jsonl` has the conversation as
the model last got it. `$GROK_HOME/active_sessions.json` has the sessions open in a window, each with
the process that runs it, and keeps those of a window that was killed. Seen on 1.0.122.

It implements no `strips`, so Flight Control's board doesn't show its sessions, and nothing that
stops one.
"""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Iterator, Optional

_TOOLS = Path(__file__).resolve().parent.parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))
from session_ops import DONE, UNKNOWN, Outcome, Sessions, Strip, changed_since, write_handoff  # noqa: E402

COMMAND = "grok"
"""The command that says Grok Build is installed."""


class Harness(Sessions):
    """Grok Build's sessions, as its terminal keeps them."""

    harness = "Grok Build"
    # Cursor until its rename, and its app still keeps its files in ~/.cursor.
    other_commands = ("cursor-agent",)
    folders = (".grok", ".cursor")
    view_command = ("grok", "dashboard")

    def __init__(self, home: Optional[Path] = None) -> None:
        self.home = Path(os.environ.get("GROK_HOME") or (home or Path.home()) / ".grok")

    def recent(self, since: float, live: bool = True) -> Iterator[Strip]:
        opened = self.open_now() if live else None
        for at, file in changed_since(self.home / "sessions", "*/*/summary.json", since):
            try:
                summary = json.loads(file.read_text(encoding="utf-8"))
                id, folder = summary["info"]["id"], Path(summary["info"]["cwd"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
            kind = str(summary.get("session_kind") or "")
            name = str(summary.get("generated_title") or summary.get("session_summary") or "")
            if not name or summary.get("hidden") or kind == "headless" or "subagent" in kind:
                continue
            closed = opened is not None and id not in opened
            yield Strip(self.key, id, name, DONE if closed else UNKNOWN, cwd=folder, updated=at, session_id=id,
                        log=file.with_name("chat_history.jsonl"), openable=id not in (opened or ()))

    def open_now(self) -> Optional[set[str]]:
        """@returns the ids of the sessions open in a window, those its dashboard started among them;
        None when that can't be told."""
        try:
            found = {str(each["session_id"]): int(each["pid"]) for each in
                     json.loads((self.home / "active_sessions.json").read_text(encoding="utf-8"))}
        except (OSError, ValueError, KeyError, TypeError):
            return None
        runs = {id: runs_grok(pid) for id, pid in found.items()}
        return None if None in runs.values() else {id for id, still in runs.items() if still}

    def logs(self, since: float) -> Iterator[Path]:
        return (log for _, log in changed_since(self.home / "sessions", "*/*/chat_history.jsonl", since))

    def write_brief(self, strip: Strip, request: str) -> Outcome:
        """Grok keeps every copy, so this one gets an id of its own to be deleted by."""
        copy = str(uuid.uuid4())
        try:
            return write_handoff(["grok", "-p", request, "--resume", strip.id, "--fork-session",
                                  "--session-id", copy, "--output-format", "plain"], strip.cwd)
        finally:
            try:
                subprocess.run(["grok", "sessions", "delete", copy], stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                pass  # it stays in Grok's own list, and nothing else

    def carry_on_command(self, name: str, prompt: str) -> Optional[list[str]]:
        return ["grok", prompt]

    def reopen_command(self, strip: Strip) -> str:
        return f"grok --resume {strip.id}"

    def skill_prompt(self, skill: str, request: str) -> str:
        return f"/{skill} {request}".strip()


def runs_grok(pid: int) -> Optional[bool]:
    """@returns whether a process is still Grok's: its id can have gone to another since; None when
    that can't be told."""
    try:
        run = subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return "grok" in run.stdout.lower()
