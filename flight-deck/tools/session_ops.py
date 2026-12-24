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
harness runs in the cloud, as `CloudSessions`. The rest use `on_this_machine`.
"""

import fcntl
import json
import math
import os
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Callable, Iterator, Optional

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
    session_id: str = ""
    """The conversation it continues, which a copy of it resumes; "" when the harness doesn't say."""
    mid_turn: bool = False
    """Whether it's in the middle of a turn: working, or waiting for an approval before it goes on."""
    moved_to: Optional[Path] = None
    """The folder it works in now, when that isn't where it started: a worktree it entered."""

    @property
    def workplace(self) -> Optional[Path]:
        """@returns the folder its work is in, whose branch and changes are its own."""
        return self.moved_to or self.cwd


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

    def handoff_command(self, strip: Strip, request: str) -> Optional["list[str]"]:
        """@returns the command that asks a copy of a session for `request` and prints its answer,
        leaving the session as it was, as Flight Control asks for a handoff note before it moves one
        to the cloud; None when the harness can't."""
        return None

    def skill_prompt(self, skill: str, request: str) -> str:
        """@returns a first message that runs `skill` on `request`."""
        return f"Use the {skill} skill: {request}" if request else f"Use the {skill} skill."

    def lacks(self, what: str) -> Outcome:
        """@returns an outcome saying the harness can't do `what`."""
        return Outcome(False, f"{self.harness} can't {what}")


@contextmanager
def locked(path: Path) -> "Iterator[None]":
    """Hold a file for reading it, changing it and writing it back, so another board doing the same
    at once doesn't undo the change. The lock is a file beside it, since writing replaces the file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


class CloudSessions(Sessions):
    """A harness's sessions in the cloud, as Flight Control keeps them: no harness here lists them,
    so the board keeps a record, in a file of its own, of the ones it started or was given a link
    to. A harness implements what its cloud has in `tools/<harness>/cloud.py`, as a `Cloud` class;
    what it lacks keeps the version below, which does nothing and says so."""

    where = "cloud"

    runs_skills = False
    """Whether a session in this cloud can run Flight Deck's skills, its environment having installed
    them as the harness's README says. One that can't starts as a chat."""

    def __init__(self, record: Path) -> None:
        self.record = record

    def entries(self) -> "list[dict]":
        """@returns the sessions on record, oldest first, each with its id, name, folder and when it
        started; none when the record can't be read, and only what reads right from one edited by
        hand."""
        try:
            data = json.loads(self.record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        sessions = data.get("sessions") if isinstance(data, dict) else None
        found = []
        for entry in sessions if isinstance(sessions, list) else []:
            id = entry.get("id") if isinstance(entry, dict) else None
            if not isinstance(id, str) or not id:
                continue
            name, folder, started = entry.get("name"), entry.get("folder"), entry.get("started")
            found.append({"id": id, "name": name if isinstance(name, str) and name else id,
                          "folder": folder if isinstance(folder, str) and folder else None,
                          "started": started if a_time(started) else None})
        return found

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
        with locked(self.record):
            self.save([e for e in self.entries() if e["id"] != id] + [entry])

    def forget(self, id: str) -> None:
        """Take a session off the record. It goes on in the cloud."""
        with locked(self.record):
            self.save([entry for entry in self.entries() if entry["id"] != id])

    def strips(self) -> "list[Strip]":
        return [Strip(self.key, entry["id"], entry["name"], UNKNOWN,
                      cwd=Path(entry["folder"]) if entry["folder"] else None,
                      updated=entry["started"], where=self.where)
                for entry in self.entries()]

    def session_id(self, text: str) -> str:
        """@returns the id of the cloud session a link or an id the user typed names; "" when it
        names none."""
        return ""

    def link_in(self, shown: str, besides: str = "") -> str:
        """@returns the id of the cloud session whose link a screen shows, the first one but those in
        `besides`, such as the request it was started with, which the screen can show too; "" when
        it shows none."""
        return ""

    def page(self, strip: Strip) -> str:
        """@returns the address of a session's page, where it opens in a browser; "" when it has
        none."""
        return ""

    def start_command(self, name: str, prompt: str) -> Optional["list[str]"]:
        """@returns the command that starts a cloud session in front of the user, whose link it
        shows; None when the harness can't."""
        return None

    def teleport_command(self, strip: Strip) -> Optional["list[str]"]:
        """@returns the command that pulls a session into this terminal, run in a checkout of its
        repo; None when the harness can't."""
        return None

    def message(self, strip: Strip, text: str) -> Outcome:
        """Queue a message into a session, without waiting for its answer."""
        return self.lacks("send a cloud session a message")

    def cant_start_in(self, folder: Optional[Path]) -> str:
        """@returns why no session in this cloud can start from `folder`'s repo, as said to the user;
        "" when one can."""
        return ""

    def setup(self, folder: Optional[Path]) -> Optional["CloudSetup"]:
        """@returns how to set this cloud up to run Flight Deck's skills, for a session started in
        `folder`, as the board walks the user through it; None when there's nothing to set up."""
        return None


@dataclass(frozen=True)
class CloudSetup:
    """How a harness's cloud gets Flight Deck's skills: an environment that installs them, made
    where only the harness's site can make one, then picked for the sessions started here. The
    board walks the user through it the first time it starts a session there, and whenever nothing
    is picked."""

    why: str
    """Why it's needed, ending in a colon before the steps."""
    add: str
    """The first step, after "o opens": where to make the environment, and how."""
    page: str
    """Where the first step makes it."""
    script: str
    """The setup script that installs Flight Deck there, which the board puts on the clipboard."""
    pick: str
    """The second step, after "p runs": how to pick the environment made."""
    picker: str
    """What picks it, as the keys name it."""
    pick_command: "list[str]"
    """The command that picks it, run in front of the user."""
    picking: str
    """What to tell the user as that command starts."""
    picked: str
    """The environment picked for sessions started there; "" when there's none."""


def a_time(value: object) -> bool:
    """@returns whether a value read from a file is a time in seconds since the epoch, which the
    board can show the age of: a number, not a flag, between 1970 and the year 10000."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and 0 <= value < 253402300800
    except OverflowError:  # an integer too large to be a float
        return False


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


def every_cloud(records: Path, which: Optional[Callable[[str], Optional[str]]] = None) -> list[CloudSessions]:
    """@returns the cloud sessions of every harness installed here that has them, by its folder
    under `tools/`, each with its `key`: a `CloudSessions` in `tools/<harness>/cloud.py`, as its
    `Cloud` class, which keeps its record in `records`.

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
