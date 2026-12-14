"""What Flight Deck does with a harness's sessions, whatever the harness.

`flight-deck catch-up` brings sessions started before a breaking change up to date: it lists them,
and stops, starts, resumes, renames and carries the pin of the ones it catches up. `flight-deck
status` names the ones running an older version of the harness than the one installed. Those are
the operations here. Each harness that has sessions outliving a turn implements them in
`tools/<harness>/sessions.py`, as a `Harness` class with the `COMMAND` that tells it's installed.
It implements what the harness has; an operation it lacks keeps the version below, which does
nothing and says so, so a procedure built on them still runs and reports what it couldn't do.
"""

import shutil
import sys
from dataclasses import dataclass
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Callable, Optional

TOOLS = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Session:
    """One session, as a harness lists it."""

    name: str
    job: str
    """The harness's id for it, which its operations take."""
    session_id: str
    """The conversation it continues, which a resume names."""
    cwd: Path
    """The folder it was launched in, where a resume runs."""
    running: bool
    """Whether a process runs it now."""
    busy: bool
    """Whether it isn't idle: in the middle of a turn, or busy by its harness's own account."""
    pinned: bool
    """Whether the user pinned it in the harness's list of sessions."""
    note: Optional[Path] = None
    """Its end-of-day note (`fd-eod`), while it's paused for the day."""
    version: Optional[str] = None
    """The version of the harness its process runs; None when no process runs it, or the harness
    can't tell."""

    @property
    def paused(self) -> bool:
        """Whether it's paused for the day: it waits for the user to say they're back."""
        return self.note is not None


@dataclass(frozen=True)
class Outcome:
    """What an operation did, or why it didn't."""

    done: bool
    says: str
    job: str = ""
    """For a start, the new session's id, when the harness says it."""


class Sessions:
    """The operations, for a harness that has none of them."""

    harness = "this machine's harness"

    def list(self) -> Optional[list[Session]]:
        """@returns the sessions that aren't stopped or finished, running or paused; None when the
        harness can't list them.

        @raises RuntimeError: when it can, but the listing failed.
        """
        return None

    def this_session(self) -> str:
        """@returns the id of the session running this code; "" outside one."""
        return ""

    def installed_version(self) -> Optional[str]:
        """@returns the version of the harness installed here, which a session started now runs;
        None when the harness can't tell.

        @raises RuntimeError: when it can, but asking failed.
        """
        return None

    def stop(self, session: Session, dry: bool = False) -> Outcome:
        """Stop a session, keeping what it needs to be resumed."""
        return self.lacks("stop a session")

    def start(self, name: str, folder: Path, prompt: str, dry: bool = False) -> Outcome:
        """Start a new session named `name` in `folder`, with `prompt` as its first message. A dry
        run checks the folder is one it can start in."""
        return self.lacks("start a session")

    def resume(self, session: Session, message: str, dry: bool = False) -> Outcome:
        """Resume a session in the background with `message`, under the same id. A dry run checks
        the folder is one it can resume in."""
        return self.lacks("resume a session")

    def rename(self, session: Session, name: str, dry: bool = False) -> Outcome:
        """Give a session a new name, over a name the user gave it too."""
        return self.lacks("rename a session")

    def carry_pin(self, old: Session, job: str, dry: bool = False) -> Outcome:
        """Move the pin `old` had when it was listed to the session `job`, which replaces it."""
        return self.lacks("carry a session's pin")

    def lacks(self, what: str) -> Outcome:
        """@returns an outcome saying the harness can't do `what`."""
        return Outcome(False, f"{self.harness} can't {what}")


def on_this_machine(which: Optional[Callable[[str], Optional[str]]] = None) -> Sessions:
    """@returns the operations of the first harness installed here that implements any, by its
    folder under `tools/`; else ones that do nothing.

    @param which: finds a command on the PATH; `shutil.which` when None.
    """
    for path in sorted(TOOLS.glob("*/sessions.py")):
        module = load(path)
        if (which or shutil.which)(module.COMMAND):
            return module.Harness()
    return Sessions()


def load(path: Path):
    """@returns a harness's `sessions.py`, loaded as a module of its own."""
    name = f"fd_sessions_{path.parent.name}"
    if name not in sys.modules:
        spec = spec_from_file_location(name, path)
        module = module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]
