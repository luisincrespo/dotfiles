"""What Flight Deck does with a harness's sessions, whatever the harness.

`flight-deck catch-up` brings sessions started before a breaking change up to date: it lists them,
and stops, starts, resumes, renames and carries the pin of the ones it catches up. `flight-deck
status` names the ones running an older version of the harness than the one installed. Those are
the operations here. Each harness that has sessions outliving a turn implements them in
`tools/<harness>/sessions.py`, as a `Harness` class with the `COMMAND` that tells it's installed.
It implements what the harness has; an operation it lacks keeps the version below, which does
nothing and says so, so a procedure built on them still runs and reports what it couldn't do.

Flight Control (`flight-deck control`) shows every installed harness's sessions on one board, as
`Strip`s, and opens and starts them; it uses `every_harness`, and `every_cloud` for the sessions a
harness runs in the cloud. The rest use `on_this_machine`.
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


NEEDS_YOU, WORKING, IDLE, DONE = "needs you", "working", "idle", "done"
"""What a session is doing, the same on every harness: Flight Control groups its board by these.
Idle means between turns, neither finished nor asking anything."""
UNKNOWN = "unknown"
"""What a session is doing when its harness can't tell, as for a cloud session."""


@dataclass(frozen=True)
class Strip:
    """One session as Flight Control's board shows it, whatever harness runs it."""

    harness: str
    """The harness's folder under `tools/`, such as "claude"."""
    id: str
    """The harness's id for it, which opening it takes."""
    name: str
    status: str
    """One of NEEDS_YOU, WORKING, IDLE and DONE, or UNKNOWN."""
    cwd: Optional[Path] = None
    asks: str = ""
    """What it asks of the user when it needs them; else what it's doing, when it says."""
    updated: Optional[float] = None
    """When it last changed, in seconds since the epoch."""
    openable: bool = True
    """Whether the board can open it: not one running in a terminal of its own."""
    where: str = "local"
    """Where it runs: "local", on this machine, or "cloud"."""


class Sessions:
    """The operations, for a harness that has none of them."""

    harness = "this machine's harness"
    key = ""
    """Its folder under `tools/`, set by `every_harness`."""
    where = "local"
    """Where its sessions run: "local", on this machine, or "cloud"."""

    @property
    def label(self) -> str:
        """@returns how Flight Control names it: its key, and where its sessions run."""
        return f"{self.key} · {self.where}"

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

    # Quoted, like the ones below: in this class, `list` is the method above, and Python before
    # 3.14 reads an annotation when it defines the method.
    def strips(self) -> Optional["list[Strip]"]:
        """@returns every session Flight Control shows, finished ones included; None when the
        harness can't list them.

        @raises RuntimeError: when it can, but the listing failed.
        """
        return None

    def open_command(self, strip: Strip) -> Optional["list[str]"]:
        """@returns the command that opens a session in this terminal, and returns when the user
        leaves it; None when the harness can't."""
        return None

    def skill_prompt(self, skill: str, request: str) -> str:
        """@returns a first message that runs `skill` on `request`."""
        return f"Use the {skill} skill: {request}" if request else f"Use the {skill} skill."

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


def every_harness(which: Optional[Callable[[str], Optional[str]]] = None) -> list[Sessions]:
    """@returns the operations of every harness installed here that implements any, by its folder
    under `tools/`, each with its `key`.

    @param which: finds a command on the PATH; `shutil.which` when None.
    """
    found = []
    for path in sorted(TOOLS.glob("*/sessions.py")):
        module = load(path)
        if (which or shutil.which)(module.COMMAND):
            harness = module.Harness()
            harness.key = path.parent.name
            found.append(harness)
    return found


def every_cloud(records: Path, which: Optional[Callable[[str], Optional[str]]] = None) -> list[Sessions]:
    """@returns the cloud sessions of every harness installed here that has them, by its folder
    under `tools/`, each with its `key`: a `Cloud` class in `tools/<harness>/cloud.py`, which keeps
    its record in `records`.

    @param which: finds a command on the PATH; `shutil.which` when None.
    """
    found = []
    for path in sorted(TOOLS.glob("*/cloud.py")):
        module = load(path, "fd_cloud")
        if (which or shutil.which)(module.COMMAND):
            cloud = module.Cloud(records / f"{path.parent.name}-cloud.json")
            cloud.key = path.parent.name
            found.append(cloud)
    return found


def load(path: Path, prefix: str = "fd_sessions"):
    """@returns a harness's `sessions.py`, or another of its files, loaded as a module of its own."""
    name = f"{prefix}_{path.parent.name}"
    if name not in sys.modules:
        spec = spec_from_file_location(name, path)
        module = module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]
