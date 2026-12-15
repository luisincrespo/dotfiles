"""Claude Code's cloud sessions, for Flight Control: the ones the board started or was given a link to.

Claude Code has no supported way to list a user's cloud sessions or read what they're doing: they
show in the sidebar at claude.ai/code. So the board keeps its own record of the ones it starts, and
of any it's given a link to (`CloudSessions`), and shows them without a status. Starting one is
interactive only (`claude --cloud "<request>"`): the board runs it in front of the user and catches
the session's link as it goes by on the screen, or asks for it when it doesn't. What it then does
with one uses documented commands only:

- open its page in the browser, where it stays a cloud session;
- queue a message into it, `claude -p "<message>" --cloud <id>`, which returns at once;
- teleport it, `claude --teleport <id>`, into a checkout of its repo: one way, so its work goes on
  here and no longer in the cloud.

Its sessions run Flight Deck's skills in an environment whose setup script installs them, so the
board starts tasks there as on this machine.

Seen on 2.1.347: a new cloud session refuses `--print`, and takes `-n` for its name.
"""

import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

_TOOLS = Path(__file__).resolve().parent.parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))
from session_ops import CloudSessions, Outcome, Strip  # noqa: E402

COMMAND = "claude"
"""The command that says Claude Code is installed."""

PAGE = "https://claude.ai/code/"
"""Where a cloud session's page is, by its id."""

TYPED = re.compile(r"(?<![\w-])((?:session|cse)_[A-Za-z0-9]{6,})(?![\w-])")
"""A cloud session's id, alone or at the end of its link, as the user types or pastes it."""

SHOWN = re.compile(r"(?:claude\.ai/code/|(?i:cloud session):?\s+)((?:session|cse)_[A-Za-z0-9]{16,})(?![\w-])")
"""A cloud session's id as Claude Code shows it on starting one: in its link, or right after
"cloud session". Only there: what else the screen shows, the user's request included, can hold
words that look like one, such as `session_handler`."""

Runner = Callable[[list[str], Optional[Path]], subprocess.CompletedProcess]
"""Runs `claude` with the arguments, in the folder when one's given."""


def run_claude(args: list[str], cwd: Optional[Path]) -> subprocess.CompletedProcess:
    """Run the `claude` command: the `Runner` outside tests."""
    return subprocess.run(["claude", *args], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=60)


class Cloud(CloudSessions):
    """Claude Code's cloud sessions, on the board's record."""

    harness = "Claude Code's cloud"
    runs_skills = True
    """In an environment whose setup script installs Flight Deck: see Cloud sessions in
    `tools/claude/README.md`. In another, a task's session won't find `fd-deliver`."""

    def __init__(self, record: Path, claude: Runner = run_claude) -> None:
        super().__init__(record)
        self.claude = claude

    def session_id(self, text: str) -> str:
        found = TYPED.search(text)
        return found.group(1) if found else ""

    def link_in(self, shown: str, besides: str = "") -> str:
        mentioned = set(TYPED.findall(besides))
        return next((found for found in SHOWN.findall(shown) if found not in mentioned), "")

    def page(self, strip: Strip) -> str:
        return PAGE + strip.id

    def start_command(self, name: str, prompt: str) -> "list[str]":
        return ["claude", "-n", name, "--cloud", prompt]

    def teleport_command(self, strip: Strip) -> "list[str]":
        return ["claude", "--teleport", strip.id]

    def message(self, strip: Strip, text: str) -> Outcome:
        try:
            run = self.claude(["-p", text, "--cloud", strip.id],
                              strip.cwd if strip.cwd and strip.cwd.is_dir() else None)
        except (OSError, subprocess.SubprocessError) as error:
            return Outcome(False, f"couldn't send it to {strip.name}: {error}")
        if run.returncode != 0:
            said = (run.stderr or run.stdout).strip().splitlines()
            return Outcome(False, f"couldn't send it to {strip.name}: "
                                  f"{said[-1] if said else f'exit code {run.returncode}'}")
        return Outcome(True, f"sent to {strip.name}: it answers on its page")
