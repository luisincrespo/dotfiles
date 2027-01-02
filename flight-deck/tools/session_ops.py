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

`flight-deck start` ends by asking where to work: in Flight Control, or in any installed harness with
a view of its sessions (`view_command`), where it offers to carry on a session from another one
(`recent`, `write_brief`, `carry_on_command`). Nothing outside `tools/<harness>/` names a harness for
that, so supporting one more takes only its folder: a `sessions.py` with what it has of these.
"""

import fcntl
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Callable, Iterator, Optional

TOOLS = Path(__file__).resolve().parent

ROLES_RUN_IN = "claude"
"""The harness, by its folder here, whose background sessions `start` runs the standing roles in and
`catch-up` brings up to date: the only one that implements what those take."""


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
    paused: bool = False
    """Whether it's paused for the day (`fd-eod`), its duties in a note until the user is back."""
    log: Optional[Path] = None
    """The file its conversation is kept in, for one `recent` found."""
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
    """Its folder under `tools/`, set by `known_harnesses`."""
    command = ""
    """The command that says it's installed, its module's `COMMAND`, set there too."""
    where = "local"
    """Where its sessions run: "local", on this machine, or "cloud"."""
    other_commands: "tuple[str, ...]" = ()
    """Its other commands, each of which says it's used on this machine too."""
    folders: "tuple[str, ...]" = ()
    """The folders in the home folder that say so, as with a harness that has an app and no command."""
    view_command: "tuple[str, ...]" = ()
    """The command that opens its own view of its sessions, with which `start` offers it as a place
    to work; empty when it has none."""
    rules_file = ""
    """Where it reads rules for every project, from the home folder, such as ".codex/AGENTS.md":
    `tools/agents/install.sh` reads this line, and links the rules there. "" when it reads none, or
    its own installer does that."""
    log_format = "with a JSON record on each line"
    """How the `log` of a session `recent` found reads, as said to the session that has to read it."""

    @property
    def on_board(self) -> bool:
        """@returns whether Flight Control's board can show its sessions."""
        return type(self).strips is not Sessions.strips

    def has_view(self) -> bool:
        """@returns whether the version installed has `view_command`, whose `--help` then says how
        to use it, as `Usage: <the command>`: an older one can read the view's name as a prompt, and
        would start a session on it. A harness that says it another way has its own version of this."""
        if not self.view_command:
            return False
        try:
            usage = subprocess.run([*self.view_command, "--help"], capture_output=True, text=True, timeout=20,
                                   stdin=subprocess.DEVNULL).stdout
        except (OSError, subprocess.TimeoutExpired):
            return False
        return bool(re.search(r"usage:\s+" + re.escape(" ".join(self.view_command)) + r"(?!\S)", usage, re.I))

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
        leaving the session as it was and no copy behind, as Flight Control asks for a handoff note
        before it moves one to the cloud; None when the harness can't."""
        return None

    def recent(self, since: float, live: bool = True) -> "Iterator[Strip]":
        """Read the sessions another harness could carry on from the files the harness keeps them in,
        so a closed one counts too: not a script's run, nor a subagent.

        @param since: leave out those that haven't changed since then, in seconds since the epoch.
        @param live: whether to ask the harness what each is doing now, which can take a while;
            without it, their status can be wrong.
        @returns them, each with its `log`, and `cwd` where it started, the last changed log first.
        """
        return iter(())

    def last_used(self, since: float) -> Optional[float]:
        """@returns when the session worked in last changed, without asking the harness; None when
        none did since then."""
        last = None
        for strip in self.recent(since, live=False):
            # A log can change after its session did, as it's closed: one further down can be the last.
            if last and strip.log and strip.log.is_file() and strip.log.stat().st_mtime <= last:
                break
            last = max(last or 0, strip.updated or 0) or None
        return last

    def logs(self, since: float) -> "Iterator[Path]":
        """@returns the logs of its sessions that changed since then, which say whether one started
        here has its first message. For a harness whose `recent` is slow, or leaves a new one out."""
        return (strip.log for strip in self.recent(since) if strip.log)

    def write_brief(self, strip: Strip, request: str) -> Outcome:
        """Ask a copy of a session `recent` found for `request`. @returns what it wrote, or why it
        couldn't."""
        command = self.handoff_command(strip, request)
        return write_handoff(command, strip.cwd) if command else self.lacks("write a session's brief")

    def carry_on_command(self, name: str, prompt: str) -> Optional["list[str]"]:
        """@returns the command that opens a new session in this terminal, called `name` where it
        can be, with `prompt` as its first message; None when the harness can't."""
        return None

    def reopen_command(self, strip: Strip) -> str:
        """@returns the command the user types, in the folder it started in, to open a session
        `recent` found again; "" when there's none."""
        return ""

    def skill_prompt(self, skill: str, request: str) -> str:
        """@returns a first message that runs `skill` on `request`."""
        return f"Use the {skill} skill: {request}" if request else f"Use the {skill} skill."

    def lacks(self, what: str) -> Outcome:
        """@returns an outcome saying the harness can't do `what`."""
        return Outcome(False, f"{self.harness} can't {what}")


def write_handoff(command: "list[str]", folder: Optional[Path], run: Callable = subprocess.run) -> Outcome:
    """Ask a copy of a session for its handoff note. @returns the note, or why there's none."""
    try:
        done = run(command, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return Outcome(False, "it took over 10 minutes")
    except (OSError, subprocess.SubprocessError) as error:
        return Outcome(False, str(error))
    note = (done.stdout or "").strip()
    if done.returncode == 0 and note:
        return Outcome(True, note)
    said = ((done.stderr or "").strip() or note).splitlines()
    return Outcome(False, said[-1] if said else "it wrote nothing" if done.returncode == 0 else
                   f"exit code {done.returncode}")


def as_listed_now(strip: Strip, local: Sessions) -> Optional[Strip]:
    """@returns a session as its harness lists it now, not as it was last seen; None when it's no
    longer listed. When its conversation was resumed elsewhere since, it's the one that runs."""
    return max((each for each in local.strips() or [] if each.id == strip.id
                or strip.session_id and strip.session_id in (each.id, each.session_id)), key=runs, default=None)


def runs(strip: Strip) -> "tuple[bool, bool, bool]":
    """@returns what orders the sessions of one conversation, listed once for each time it was
    resumed, by how surely each is the one that runs: open in a terminal, then working, then not done."""
    return not strip.openable, strip.status == WORKING, strip.status != DONE


def stop_unless_changed(local: Sessions, strip: Strip, waiting: bool = False) -> Outcome:
    """Stop a session another one has taken over, unless it went on since: that part isn't in the
    other one.

    @param strip: the session as it was listed when its handoff was asked for.
    @param waiting: whether to stop one whose turn waits for the user too.
    """
    try:
        now = as_listed_now(strip, local)
        if not now:
            return Outcome(False, "it's no longer listed")
        if not now.openable:
            return Outcome(False, "it's open in another terminal")
        if now.status == WORKING if waiting else now.mid_turn:
            return Outcome(False, "it's in the middle of a turn")
        if now.updated != strip.updated:
            return Outcome(False, "it went on working after its handoff")
        return local.stop(Session(now.name, now.id, now.session_id, now.cwd or Path.home(), running=True,
                                  busy=False, pinned=False))
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        return Outcome(False, str(error))


def changed_since(folder: Path, pattern: str, since: float) -> "list[tuple[float, Path]]":
    """@returns the files in a folder whose path matches the pattern and that changed since then,
    each after when it last did, the last changed first."""
    found = []
    for path in folder.glob(pattern):
        try:
            at = path.stat().st_mtime
        except OSError:
            continue  # moved or deleted meanwhile
        if at >= since:
            found.append((at, path))
    return sorted(found, reverse=True)


def log_ends(path: Path, size: int = 256 * 1024) -> "tuple[list[dict], list[dict]]":
    """Read both ends of a log that keeps a JSON record on each line: a long session's is too long
    to read whole for a listing.

    @param size: how much of each end to read, in bytes. The record this cuts at the start is read
        to its end: a first message with a picture in it is longer.
    @returns the records at its start, and those at its end: the same ones, for a short log. None of
        it, for a log that can't be read.
    """
    try:
        with open(path, "rb") as log:
            length = log.seek(0, os.SEEK_END)
            log.seek(0)
            start = log.read(size) + log.readline()
            log.seek(max(0, length - size))
            end = log.read(size)
    except OSError:
        return [], []

    def records(lines: "list[bytes]") -> "list[dict]":
        found = []
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                continue  # cut at the edge of what was read, or still being written
            if isinstance(record, dict):
                found.append(record)
        return found
    return records(start.splitlines()), records(end.splitlines())


def moved_to(start: Path, last: Optional[Path]) -> Optional[Path]:
    """@returns the checkout a session moved to, a worktree say, when where it last was is in
    another one than where it started: a `cd` inside its own is no move."""
    def checkout(folder: Path) -> Optional[Path]:
        return next((each for each in (folder, *folder.parents) if (each / ".git").exists()), None)
    top = checkout(last) if last and last.is_dir() else None
    return top if top and top != checkout(start) else None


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
    """@returns the operations of the harness installed here whose sessions `start` and `catch-up`
    look after: `ROLES_RUN_IN`; without it, the first by its folder under `tools/`; else ones that
    do nothing.

    @param which: finds a command on the PATH; `shutil.which` when None.
    """
    for path in sorted(TOOLS.glob("*/sessions.py"), key=lambda path: (path.parent.name != ROLES_RUN_IN, path)):
        module = load(path)
        if (which or shutil.which)(module.COMMAND):
            return module.Harness()
    return Sessions()


def known_harnesses() -> list[Sessions]:
    """@returns the operations of every harness with a `tools/<harness>/sessions.py`, installed here
    or not, by its folder, each with its `key` and `command`."""
    found = []
    for path in sorted(TOOLS.glob("*/sessions.py")):
        module = load(path)
        harness = module.Harness()
        harness.key, harness.command = path.parent.name, module.COMMAND
        found.append(harness)
    return found


def every_harness(which: Optional[Callable[[str], Optional[str]]] = None) -> list[Sessions]:
    """@returns the operations of every harness installed here that implements any, by its folder
    under `tools/`, each with its `key`.

    @param which: finds a command on the PATH; `shutil.which` when None.
    """
    return [harness for harness in known_harnesses() if (which or shutil.which)(harness.command)]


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
