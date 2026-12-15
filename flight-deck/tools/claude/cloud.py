"""Claude Code's cloud sessions, for Flight Control: the ones the board started or was given a link to.

Claude Code has no supported way to list a user's cloud sessions or read what they're doing: they
show in the sidebar at claude.ai/code. So the board keeps its own record of the ones it starts,
and of any it's given a link to, and shows them without a status. Starting one is interactive
only (`claude --cloud "<request>"`): the board runs it in front of the user and catches the
session's link as it goes by on the screen, or asks for it when it doesn't. What it then does with
one uses documented commands only:

- open its page in the browser, where it stays a cloud session;
- queue a message into it, `claude -p "<message>" --cloud <id>`, which returns at once;
- teleport it, `claude --teleport <id>`, into a checkout of its repo: one way, so its work goes on
  here and no longer in the cloud.

Seen on 2.1.347: a new cloud session refuses `--print`, and takes `-n` for its name.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

_TOOLS = Path(__file__).resolve().parent.parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))
from session_ops import UNKNOWN, Outcome, Sessions, Strip  # noqa: E402

COMMAND = "claude"
"""The command that says Claude Code is installed."""

PAGE = "https://claude.ai/code/"
"""Where a cloud session's page is, by its id."""

LINK = re.compile(r"(?<![\w-])((?:session|cse)_[A-Za-z0-9]{6,})(?![\w-])")
"""A cloud session's id, alone or at the end of its claude.ai/code link."""

Runner = Callable[[list[str], Optional[Path]], subprocess.CompletedProcess]
"""Runs `claude` with the arguments, in the folder when one's given."""


def run_claude(args: list[str], cwd: Optional[Path]) -> subprocess.CompletedProcess:
    """Run the `claude` command: the `Runner` outside tests."""
    return subprocess.run(["claude", *args], cwd=cwd, capture_output=True, text=True, timeout=60)


class Cloud(Sessions):
    """The cloud sessions the board keeps a record of, in a file of its own."""

    harness = "Claude Code's cloud"
    where = "cloud"

    def __init__(self, record: Path, claude: Runner = run_claude) -> None:
        self.record = record
        self.claude = claude

    def entries(self) -> "list[dict]":
        """@returns the sessions on record, oldest first; none when the record can't be read."""
        try:
            data = json.loads(self.record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        sessions = data.get("sessions") if isinstance(data, dict) else None
        return [entry for entry in sessions or [] if isinstance(entry, dict) and entry.get("id")]

    def save(self, entries: "list[dict]") -> None:
        self.record.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=self.record.parent, delete=False,
                                         encoding="utf-8") as out:
            json.dump({"sessions": entries}, out, indent=2)
        os.replace(out.name, self.record)

    def add(self, id: str, name: str, folder: Optional[Path], when: Optional[float] = None) -> None:
        """Put a session on record, in place of one with the same id."""
        entry = {"id": id, "name": name, "folder": str(folder) if folder else None,
                 "started": when if when is not None else time.time()}
        self.save([e for e in self.entries() if e["id"] != id] + [entry])

    def forget(self, id: str) -> None:
        """Take a session off the record. It goes on in the cloud."""
        self.save([entry for entry in self.entries() if entry["id"] != id])

    def strips(self) -> "list[Strip]":
        return [Strip(self.key, entry["id"], entry.get("name") or entry["id"], UNKNOWN,
                      cwd=Path(entry["folder"]) if entry.get("folder") else None,
                      updated=entry.get("started"), where=self.where)
                for entry in self.entries()]

    def session_id(self, text: str) -> str:
        """@returns the cloud session id in a link, an id or a screen's worth of output; "" when it
        holds none. On a screen, the last one shown, which is the session's own."""
        found = LINK.findall(text)
        return found[-1] if found else ""

    def page(self, strip: Strip) -> str:
        """@returns the session's page at claude.ai/code."""
        return PAGE + strip.id

    def start_command(self, name: str, prompt: str) -> "list[str]":
        """@returns the command that starts a cloud session, in front of the user: Claude Code
        starts one only interactively."""
        return ["claude", "-n", name, "--cloud", prompt]

    def teleport_command(self, strip: Strip) -> "list[str]":
        """@returns the command that pulls a session into this terminal, run in a checkout of its
        repo."""
        return ["claude", "--teleport", strip.id]

    def message(self, strip: Strip, text: str) -> Outcome:
        """Queue a message into a session, without waiting for its answer."""
        run = self.claude(["-p", text, "--cloud", strip.id], strip.cwd if strip.cwd and strip.cwd.is_dir()
                          else None)
        if run.returncode != 0:
            said = (run.stderr or run.stdout).strip().splitlines()
            return Outcome(False, f"couldn't send it to {strip.name}: "
                                  f"{said[-1] if said else f'exit code {run.returncode}'}")
        return Outcome(True, f"sent to {strip.name}: it answers on its page")
