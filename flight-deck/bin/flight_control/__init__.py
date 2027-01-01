"""Flight Control: one board for every session, whatever harness runs it.

`flight-deck control` opens it in the terminal: the Air Boss on top, a tab for all sessions, one
per project with its owners first, and Other; in each, the sessions by what they're doing, then
those in the cloud. Enter opens a session in this terminal, and leaving it comes back here; one in
the cloud opens in the browser. `n` starts a new one: a task, which runs `fd-deliver`, or a chat,
on the project's harness unless changed, or a chat in the cloud. It reads what each harness lists
(`tools/<harness>/sessions.py`) and local config, and writes only its own state in
`~/.agents/local/state/flight-control/`: the pins, the tab last shown, and the cloud sessions it
started or was given a link to (`tools/<harness>/cloud.py`), since Claude Code doesn't list those.
"""

import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent.parent / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import session_ops  # noqa: E402

from .actions import State  # noqa: E402
from .deck import read_deck  # noqa: E402


def main(local: Path, air_boss_folder: Path, show: bool = False) -> int:
    """Open the board, or with `show`, print every tab once and stop.

    @param local: the machine-local folder, `~/.agents/local`.
    @param air_boss_folder: where the Air Boss starts when config names no `launch_dir`.
    """
    try:
        config = json.loads((local / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        config = {}
    deck = read_deck(config, air_boss_folder)
    folder = local / "state" / "flight-control"
    harnesses = [harness for harness in session_ops.every_harness() if harness.on_board] + \
        session_ops.every_cloud(folder)
    state = State(folder / "board.json")
    from . import screen
    if show:
        return screen.print_board(deck, harnesses, state)
    if not sys.stdout.isatty():
        print("flight-deck control: the board needs a terminal; --print shows it once", file=sys.stderr)
        return 2
    return screen.run(deck, harnesses, state, Path.cwd())
