"""What the board does with a session: open it, start a role's, start a new one; and what it keeps
between runs, its pins and the tab last shown."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from session_ops import CloudSessions, CloudSetup, Outcome, Session, Sessions, Strip, locked

from .deck import Deck, Owner, Project, Row, session_name
from .terminal import Watched
from .view import Form


class Feed:
    """Every harness's sessions, listed again in the background every few seconds."""

    def __init__(self, harnesses: list[Sessions], every: float = 5) -> None:
        self.harnesses = harnesses
        self.every = every
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.paused = threading.Event()
        """Set while a session is open in the terminal, when nothing needs the listing."""
        self.strips: list[Strip] = []
        self.last: dict[tuple[str, str], list[Strip]] = {}
        """What each harness listed last, by its key and where it runs: shown while it can't be
        listed, or its sessions would seem to have ended."""
        self.notes: list[str] = []
        self.listed = threading.Event()
        """Set once every harness has been asked."""
        self.version = 0
        """Goes up with each listing, so the screen knows when to draw again."""

    def start(self) -> None:
        threading.Thread(target=self.run, daemon=True).start()

    def run(self) -> None:
        while True:
            if not self.paused.is_set():
                self.list_now()
            self.wake.wait(self.every)
            self.wake.clear()

    def list_now(self) -> None:
        strips, notes = [], []
        for harness in self.harnesses:
            which = (harness.key, harness.where)
            try:
                self.last[which] = list(harness.strips() or [])
            except Exception as error:  # noqa: BLE001: one harness failing mustn't stop the board
                notes.append(f"{harness.label}: {error}")
            strips += self.last.get(which, [])
        with self.lock:
            self.strips, self.notes = strips, notes
            self.version += 1
        self.listed.set()

    def snapshot(self) -> tuple[list[Strip], list[str], int]:
        with self.lock:
            return list(self.strips), list(self.notes), self.version


class State:
    """What the board keeps between runs, in a file of its own: the pins, the tab last shown, and
    the harnesses whose cloud the user set up here."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.pins: set[str] = set()
        self.tab = ""
        self.cloud_set_up: set[str] = set()
        self.read()

    def read(self) -> None:
        """Take what the file holds; when it can't be read, keep what this board has."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        self.pins = names_in(data.get("pins"))
        self.tab = data["tab"] if isinstance(data.get("tab"), str) else ""
        self.cloud_set_up = names_in(data.get("cloud_set_up"))

    def change(self, edit: Callable[[], object]) -> None:
        """Make one change to what the file holds now, not to what it held when this board opened:
        another board may have changed it since."""
        with locked(self.path):
            self.read()
            edit()
            with tempfile.NamedTemporaryFile("w", dir=self.path.parent, delete=False, encoding="utf-8") as out:
                json.dump({"pins": sorted(self.pins), "tab": self.tab, "cloud_set_up": sorted(self.cloud_set_up)},
                          out, indent=2)
            os.replace(out.name, self.path)

    def show_tab(self, name: str) -> None:
        """Remember the tab last shown."""
        self.change(lambda: setattr(self, "tab", name))

    def set_up(self, harness: str) -> None:
        """Remember that the user set a harness's cloud up here."""
        self.change(lambda: self.cloud_set_up.add(harness))

    def toggle_pin(self, key: str) -> bool:
        """Pin a session this board shows unpinned, or unpin one it shows pinned.

        @returns whether it's pinned now.
        """
        pinned = key not in self.pins
        self.change(lambda: self.pins.add(key) if pinned else self.pins.discard(key))
        return pinned


def names_in(value: object) -> set[str]:
    """@returns the names in a list read from a file, leaving out what isn't one."""
    return {name for name in value if isinstance(name, str)} if isinstance(value, list) else set()


def harness_of(strip: Strip, harnesses: list[Sessions]) -> Optional[Sessions]:
    """@returns the harness that runs a session, where it runs."""
    return by_key(harnesses, strip.where).get(strip.harness)


def by_key(harnesses: list[Sessions], where: str = "local") -> dict[str, Sessions]:
    """@returns the harnesses whose sessions run `where`, by their key."""
    return {harness.key: harness for harness in harnesses if harness.where == where}


def open_command(row: Row, harnesses: list[Sessions]) -> tuple[Optional[list[str]], str]:
    """@returns the command that opens a row's session here, or None and why it can't."""
    strip = row.strip
    harness = harness_of(strip, harnesses) if strip else None
    command = harness.open_command(strip) if harness else None
    if command:
        return command, ""
    if strip and not strip.openable:
        return None, f"{strip.name} runs in a terminal of its own: switch to it there"
    return None, f"{strip.harness if strip else 'its harness'} can't open a session here"


def start_owner(owner: Owner, harnesses: list[Sessions], projects: "tuple[Project, ...]" = ()) -> Outcome:
    """Start a role's session, on its harness, in its folder.

    @param projects: the deck's, whose roles a session can be told apart by only while their names
        differ.
    """
    harness = by_key(harnesses, "local").get(owner.harness)
    if not harness:
        return Outcome(False, f"{owner.name} runs on {owner.harness}, which isn't installed here")
    if not owner.folder:
        return Outcome(False, f"{owner.name} has no launch_dir in config to start in")
    try:  # listed again: what the board shows can be old, or missing what a failed listing left out
        listed = harness.strips() or []
    except Exception as error:  # noqa: BLE001: whatever failed, starting could make a second one
        return Outcome(False, f"couldn't tell whether {owner.name} is running already: {error}")
    if any(strip.name == owner.name for strip in listed):
        sharing = [project.short for project in projects for o in project.owners if o.name == owner.name]
        return Outcome(False, f"{' and '.join(sharing)} each have a role named {owner.name}: give each a name of its "
                              "own in config" if len(sharing) > 1 else
                       f"{owner.name} has a session already: Enter opens it")
    return harness.start(owner.name, owner.folder, harness.skill_prompt("fd-own", owner.request))


def new_form(deck: Deck, project: Optional[Project], harnesses: list[Sessions], here: Path) -> Form:
    """@returns the form for a new session from a tab: its project's harness and folders first, or
    outside a project, the default harness and the folder the board started in; the cloud last, as a
    chat where its sessions can't run Flight Deck's skills."""
    here_first = by_key(harnesses, "local").get(project.harness if project else deck.harness)
    local = [harness for harness in harnesses if harness.where == "local"]
    order = [here_first] + [h for h in local if h is not here_first] if here_first else local
    clouds = [harness for harness in harnesses if harness.where != "local"]
    skilled = [h for h in clouds if isinstance(h, CloudSessions) and h.runs_skills]
    return Form(project.short if project else None, [h.label for h in order + clouds],
                folders_for(deck, project, here),
                chat_only=frozenset(h.label for h in clouds if h not in skilled))


def folders_for(deck: Deck, project: Optional[Project], here: Path) -> "list[Path]":
    """@returns the folders a session from a tab can start in, the likeliest first: its project's,
    then its owners', then the board's; outside a project, the board's, then every project's."""
    folders = []
    sources = [project] if project else list(deck.projects)
    candidates = [p.folder for p in sources] + [o.folder for p in sources for o in p.owners]
    for candidate in (candidates + [here]) if project else ([here] + candidates):
        if candidate and candidate.is_dir() and candidate not in folders:
            folders.append(candidate)
    return folders


@dataclass(frozen=True)
class NewSession:
    """A session the form describes, ready to start."""

    harness: Sessions
    name: str
    folder: Path
    prompt: str
    home: Optional[Path] = None
    """The checkout it teleports into later, when that isn't where it starts: a worktree can be gone
    by then."""


def new_session(form: Form, project: Optional[Project],
                harnesses: list[Sessions]) -> "tuple[Optional[NewSession], str]":
    """@returns the session the form describes, a task running `fd-deliver` on the request, or None
    and why it can't start."""
    request = " ".join(form.text.split())
    if not request:
        return None, "type what the session is for first"
    if not form.harnesses:
        return None, "no harness that can start sessions is installed here"
    if not form.folder:
        return None, "no folder to start in: set the project's folder in config"
    harness = {harness.label: harness for harness in harnesses}[form.harness]
    prompt = harness.skill_prompt("fd-deliver", request) if form.kind == "task" else request
    return NewSession(harness, session_name(project, request), form.folder, prompt), ""


def start_new(form: Form, project: Optional[Project], harnesses: list[Sessions]) -> Outcome:
    """Start the session the form describes on this machine. One in the cloud starts in front of
    the user, as the screen runs it: see `after_cloud_start`."""
    new, why = new_session(form, project, harnesses)
    if not new:
        return Outcome(False, why)
    return new.harness.start(new.name, new.folder, new.prompt)


def after_cloud_start(new: NewSession, watched: Watched) -> "tuple[str, bool]":
    """Put a cloud session just started on the board, by the link the screen showed.

    @returns what to tell the user, and whether to ask for the link: when the screen didn't show
        one, and the start didn't fail.
    """
    if watched.found:
        new.harness.add(watched.found, new.name, new.home or new.folder)
        return f"{new.name} is on the board, as {watched.found}", False
    if watched.failed:
        return f"{watched.says}: {watched.last}" if watched.last else watched.says, False
    return "", True


def needs_setup(state: State, cloud: CloudSessions, setup: Optional[CloudSetup]) -> bool:
    """@returns whether to walk the user through setting a cloud up before a session starts there:
    the first time, and whenever nothing is picked for it."""
    return bool(setup) and (cloud.key not in state.cloud_set_up or not setup.picked)


def copy_text(text: str, which: Callable[[str], Optional[str]] = shutil.which, run: Callable = subprocess.run,
              platform: str = sys.platform, environ: "dict[str, str]" = os.environ,
              terminal: Optional[Callable[[bytes], object]] = None) -> bool:
    """Put text on the user's clipboard, with the desktop's own command, else through the terminal
    (OSC 52), which reaches the clipboard of the machine the user sits at, over SSH too, if the
    terminal lets it.

    @param terminal: writes to the user's terminal; standard output when None.
    @returns whether a desktop command put it there: a terminal doesn't say whether it did.
    """
    commands = [["pbcopy"]] if platform == "darwin" else (
        ([["wl-copy"]] if environ.get("WAYLAND_DISPLAY") else [])
        + ([["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]] if environ.get("DISPLAY") else []))
    for command in commands:
        if which(command[0]):
            try:
                # Not captured: xclip and wl-copy leave a child holding the clipboard, and their output.
                if run(command, input=text, text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=5).returncode == 0:
                    return True
            except (OSError, subprocess.SubprocessError):
                pass
    write = terminal or (lambda data: os.write(sys.stdout.fileno(), data))
    try:
        write(b"\x1b]52;c;" + base64.b64encode(text.encode()) + b"\x07")
    except OSError:
        pass
    return False


HANDOFF = ("Write a handoff note for a new session that will carry on this work in the cloud, from a fresh clone of "
           "branch {branch} as pushed. Say what the task is, what's done, the decisions made and why, what's left, "
           "and anything to watch out for. Reply with the note alone.")
"""What a copy of a local session is asked for, before the session moves to the cloud."""


def run_git(args: list[str], folder: Path) -> Optional[str]:
    """@returns what `git` prints in a folder, stripped; None when it fails."""
    try:
        run = subprocess.run(["git", "-C", str(folder), *args], stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return run.stdout.strip() if run.returncode == 0 else None


def move_problem(strip: Strip, local: Sessions, cloud: CloudSessions,
                 git: Callable[[list[str], Path], Optional[str]] = run_git) -> "tuple[str, str]":
    """@returns the branch a local session's checkout is on, and why it can't move to the cloud yet:
    "" when it can. The cloud starts from the branch as pushed, so all of it has to be, and moving
    stops the session here, so it can't be in the middle of a turn."""
    name, folder = strip.name, strip.workplace
    if not strip.openable:
        return "", f"{name} runs in a terminal of its own: only a background session moves to the cloud"
    if strip.mid_turn:
        return "", f"{name} is in the middle of a turn: move it once that's done"
    if not local.handoff_command(strip, ""):
        return "", local.lacks("write a session's handoff").says
    cant = cloud.cant_start_in(folder)
    if cant:
        return "", cant
    if not folder or git(["rev-parse", "--is-inside-work-tree"], folder) != "true":
        return "", f"{name} isn't in a git checkout: the cloud starts from its branch as pushed"
    if git(["status", "--porcelain"], folder):
        return "", f"{name} has changes not committed in {folder}: commit and push them first"
    branch = git(["symbolic-ref", "--short", "-q", "HEAD"], folder)
    if not branch:
        return "", f"{name}'s checkout is on no branch: check one out and push it first"
    # The cloud clones the branch by its name, so only a remote branch of the same name counts.
    upstream = git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], folder) or ""
    remote = upstream if upstream.partition("/")[2] == branch else (
        f"origin/{branch}" if git(["rev-parse", "--verify", "-q", f"refs/remotes/origin/{branch}"], folder) else "")
    if not remote:
        return branch, f"{name}'s branch {branch} isn't on its remote yet: push it first"
    ahead = int(git(["rev-list", "--count", f"{remote}..HEAD"], folder) or 0)
    if ahead:
        commits, them = ("commits", "them") if ahead > 1 else ("commit", "it")
        return branch, f"{name}'s branch {branch} has {ahead} {commits} not pushed: push {them} first"
    return branch, ""


def as_listed_now(strip: Strip, local: Sessions) -> Optional[Strip]:
    """@returns a session as its harness lists it now, not as the board last saw it; None when it's
    no longer listed."""
    return next((s for s in local.strips() or [] if s.id == strip.id), None)


def main_checkout(folder: Optional[Path]) -> Optional[Path]:
    """@returns the checkout a worktree was made from, which outlives it; the folder itself when it
    isn't in one."""
    listed = run_git(["worktree", "list", "--porcelain"], folder) if folder else None
    first = (listed or "").partition("\n")[0]
    if not first.startswith("worktree "):
        return folder
    # A bare repo, and a submodule's, name a folder of git's own, with no files checked out in it.
    main = Path(first.removeprefix("worktree "))
    return main if run_git(["rev-parse", "--is-inside-work-tree"], main) == "true" else folder


def write_handoff(command: list[str], folder: Optional[Path], run: Callable = subprocess.run) -> Outcome:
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


def moved_prompt(name: str, branch: str, note: str) -> str:
    """@returns the first message of the cloud session that carries a local one on."""
    return (f"This carries on {name}, a session moved here from a local machine, on branch {branch}. "
            f"Its handoff note:\n\n{note}\n\nCarry on from there.")


def stop_moved(local: Sessions, strip: Strip, id: str) -> str:
    """Stop a local session the cloud has taken over, unless it went on since: that part isn't there.

    @param strip: the session as it was when its handoff was checked.
    @returns what to tell the user.
    """
    try:
        now = as_listed_now(strip, local)
        if not now:
            outcome = Outcome(False, "it's no longer listed")
        elif now.mid_turn:
            outcome = Outcome(False, "it's in the middle of a turn")
        elif now.updated != strip.updated:
            outcome = Outcome(False, "it went on working after its handoff")
        else:
            outcome = local.stop(Session(now.name, now.id, now.session_id, now.cwd or Path.home(), running=True,
                                         busy=False, pinned=False))
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        outcome = Outcome(False, str(error))
    if outcome.done:
        return f"{strip.name} moved to the cloud, as {id}, and stopped here: claude --resume opens it again"
    return f"{strip.name} is in the cloud, as {id}, but didn't stop here: {outcome.says.split(': ', 1)[-1]}"


def after_teleport(cloud: CloudSessions, strip: Strip) -> str:
    """Take a session that teleported here off the cloud list: it goes on in this terminal, and run
    in the background (`/bg`), with the local sessions.

    @returns what to tell the user, its page included, should it not have got as far.
    """
    cloud.forget(strip.id)
    return f"teleported {strip.name}, so it's off the cloud list: {cloud.page(strip) or strip.id}"


def add_cloud(text: str, project: Optional[Project], clouds: "list[CloudSessions]",
              folder: Optional[Path]) -> Outcome:
    """Put a cloud session on the board by its link or id, then a name if the user gave one: in the
    project, with the folder a teleport runs in.

    @param text: what the user typed.
    """
    link, _, name = text.strip().partition(" ")
    for cloud in clouds:
        found = cloud.session_id(link)
        if found:
            name = session_name(project, " ".join(name.split()) or f"cloud {found[-8:]}")
            cloud.add(found, name, folder)
            return Outcome(True, f"{name} is on the board")
    return Outcome(False, f"that isn't a cloud session's link: {link or 'nothing typed'}")


def open_page(url: str, which: Callable[[str], Optional[str]] = shutil.which,
              popen: Callable = subprocess.Popen, platform: str = sys.platform,
              environ: "dict[str, str]" = os.environ) -> Outcome:
    """Open a page in the user's browser, as the desktop opens a link; on a machine with no
    desktop to show it, as over SSH, say its address."""
    opener = "open" if platform == "darwin" else "xdg-open"
    desktop = platform == "darwin" or environ.get("DISPLAY") or environ.get("WAYLAND_DISPLAY")
    if not desktop or not which(opener):
        return Outcome(False, f"no browser to open it in here: {url}")
    popen([opener, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL, start_new_session=True)
    return Outcome(True, f"opening {url} in the browser")
