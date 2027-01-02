"""Keep the Air Boss in the harness the user works in, as `flight-deck start` does once they've picked one:
move it there from the one it runs in, or open it where it runs already.

One session holds the role at a time: two would run its duties twice and write over each other's
notes. So a move asks a copy of the old session for what its notes lack, leaves that in the role's
inbox, stops the old session, and only then starts the new one, which works from the notes. When the
new one doesn't come up, the old one goes on where it was.

Where it runs is `flight_deck.air_boss.harness` in local config, which a move changes. A harness that
runs sessions in the background gets it there; in another it runs in the terminal, in front of the
user, and its duties with it, for as long as it's open. What a harness can do of this is in its
`tools/<harness>/sessions.py`; nothing here names one.
"""

import json
import shlex
import subprocess
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from pick_up import LATELY, log_with, one_line, run_in_front
from session_ops import (DONE, ROLES_RUN_IN, UNKNOWN, WORKING, Outcome, Session, Sessions, Strip,
                         runs)

ASK = ("The user is moving your role to {harness}, where a new session takes it over from your notes, {notes}, and "
       "your inbox. Reply with what you know that they lack and it needs: what you were in the middle of, what you're "
       "waiting on and from whom, what the user asked for or decided, and any duty that ran since the notes say it "
       "did. Change nothing and run nothing. Reply with that alone, or with \"Nothing.\" when the notes have it all.")
"""What a copy of the old session is asked for."""

DAY = 24 * 60 * 60
"""In seconds: more than a session's files lie apart, one of them written after the others."""

STAYS = ("The user was moving your role to {harness}, and that session didn't come up, so the role stays yours. You were "
         "stopped for it: arm your duties again from your notes, run what came due, and go on.")
"""What the old session goes on with when the new one didn't come up."""


class CantTell(Exception):
    """Whether the Air Boss is running somewhere can't be told, and why."""


@dataclass(frozen=True)
class Choice:
    """What the user can do with the Air Boss in the harness they picked."""

    name: str
    """What it's called."""
    does: str
    """What picking it does, as said beside its name."""
    act: Callable[[], Optional[bool]]
    """Does it. @returns whether that's all: False for the harness's own view to open; None when nothing
    was done, and why was said."""
    first: bool
    """Whether it's what Enter picks: it runs in this harness, and isn't open."""


class AirBoss:
    """The Air Boss, which has run on this machine before."""

    def __init__(self, role, home: Optional[Sessions], local: Path, set_home: Callable[[str], Callable[[], None]]) -> None:
        """
        @param role: its `Role`, which says what it's called, its command and its folders.
        @param home: the harness it runs in; None when that isn't installed here.
        @param local: the machine-local folder, `~/.agents/local`.
        @param set_home: writes where it runs to local config, by the harness's folder in `tools/`, and
            returns what undoes that. It raises OSError or ValueError when it can't.
        """
        self.role, self.home, self.set_home = role, home, set_home
        self.name = one_line(role.name, 36)
        self.opened = local / "state" / "pick-ups" / "air-boss.json"
        """The logs of the sessions opened for it, each after its harness's folder in `tools/`, which
        say which one it is where a session can't be given a name."""

    @property
    def source(self) -> str:
        """@returns what the harness it runs in is called."""
        return self.home.harness if self.home else self.role.harness

    def choice(self, into: Sessions) -> Optional[Choice]:
        """@returns what the user can do with it in the harness they picked; None when there's nothing
        to, or it can't run there. One that runs there in the background is started first, when it
        isn't running."""
        if self.role.harness != into.key:
            if not in_background(into) and into.carry_on_command("", "") is None:
                return None
            return Choice(self.name, f"{self.source:<12}  moves here for good", lambda: self.move(into), first=False)
        if into.key == ROLES_RUN_IN or self.ready(into):  # there, `start` resumed it with the other roles
            return None
        return Choice(self.name, "opens here, from its notes", lambda: self.open(into), first=True)

    def ready(self, into: Sessions) -> bool:
        """Have it run in the harness it runs in, where that takes no terminal.

        @returns whether there's nothing left to open for it: it runs, or why it can't was said.
        """
        try:
            running = self.find(into)
        except CantTell as error:
            print(f"\nCouldn't tell whether {self.name} is running: {error}")
            return True
        if running and not running.openable:
            print(f"\n{self.name} is open in {into.harness} already, in another window.")
            return True
        if not in_background(into):
            return False
        if is_up(running):
            return True
        print()
        self.ask_to_close(running, into)
        self.begin(into, self.prompt(into), once_up=lambda: retire(into, running, self.role.name) if running else "")
        return True

    def find(self, harness: Sessions) -> Optional[Strip]:
        """@returns its session in a harness, the one that runs if one does, with its log when it
        changed lately; None when there's none to be found.

        @raises CantTell: when the harness's sessions can't be listed.
        """
        try:
            named = [strip for strip in harness.strips() or [] if strip.name == self.role.name]
            listed = max(named, key=runs, default=None)
            opened = self.logs(harness.key)
            for strip in harness.recent(self.lately(opened)):
                if listed and strip.session_id in (listed.id, listed.session_id):
                    # Its log can say less of one that isn't running there: it may be in a window of its own.
                    status = strip.status if listed.status == DONE else listed.status
                    return replace(listed, session_id=strip.session_id, log=strip.log, cwd=strip.cwd,
                                   moved_to=strip.moved_to, status=status)
                if not listed and (strip.name == self.role.name or str(strip.log) in opened):
                    return strip
            return listed
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            raise CantTell(str(error)) from error

    @staticmethod
    def lately(opened: "list[str]") -> float:
        """@returns how far back to look for its session in a harness: a while, and to the last one
        opened for it there, however long ago that changed, since nothing but its log says which one
        that is."""
        since = time.time() - LATELY
        try:
            return min(since, Path(opened[-1]).stat().st_mtime - DAY) if opened else since
        except OSError:
            return since

    def held_by(self, strip: Strip) -> bool:
        """@returns whether a session holds the role, or did."""
        return strip.name in (self.role.name, retired(self.role.name)) or str(strip.log) in self.logs()

    def move(self, into: Sessions) -> Optional[bool]:
        """Move it to another harness, for good. @returns as `Choice.act` does."""
        home, folder = self.home, self.role.launch_dir
        if not folder.is_dir():
            print(f"It stays where it is: the folder it starts in, {folder}, isn't there.")
            return None
        try:
            old = self.find(home) if home else None
            if self.busy(old):
                return None
            if is_up(self.find(into)):
                print(f"It stays where it is: a session called {self.name} runs in {into.harness} already. End that one, "
                      "then pick this again.")
                return None
        except CantTell as error:
            print(f"Couldn't tell whether {self.name} is running, so it stays in {self.source}: {error}")
            return None
        self.ask_to_close(old, home)
        prompt = f"{self.prompt(into)}\n\nYou take the role over from its session in {self.source}."
        if in_background(into):
            can = into.start(self.role.name, folder, prompt, dry=True)
            if not can.done:
                print(f"It stays where it is: {can.says}.")
                return None
        handoff = self.handoff(old, into)
        undo: list[Callable[[], None]] = []
        up = False
        try:
            try:
                note = self.leave(handoff, into)
                undo.append(lambda: note.unlink(missing_ok=True))
                undo.append(self.set_home(into.key))  # before it starts: a role's session checks it's in the right one
            except (OSError, ValueError) as error:
                print(f"It stays where it is, since its inbox and local config can't both be changed: {error}")
                return None
            if old and not self.let_go(old, into, undo):
                return None
            up = self.begin(into, prompt, once_up=lambda: retire(home, old, self.role.name) if old else "")
            if not up:
                print(f"Nothing shows that {self.name} came up in {into.harness}, so it stays in {self.source}. If it "
                      "did, end it there, so that only one runs.")
                return None if in_background(into) else True
        finally:
            for step in [] if up else undo:
                try:
                    step()
                except OSError as error:  # the rest is still to be undone
                    print(error)
        print(f"{self.name} moved to {into.harness}" + (
            ", where `flight-deck start` brings it up from now on." if in_background(into) else
            ". Its duties run while it's open there, and `flight-deck start` opens it."))
        return not in_background(into)

    def busy(self, old: Optional[Strip]) -> bool:
        """@returns whether its session can't be stopped now, having said why."""
        if not old:
            return False
        if not old.openable:
            print(f"{self.name} is open in {self.source}, in another window: close it there, then pick this again.")
        elif old.status == WORKING:
            print(f"{self.name} is in the middle of a turn: move it once that's done.")
        elif old.mid_turn and not can_stop(self.home):
            print(f"{self.name} waits for your answer in {self.source}, in the middle of a turn: answer it there, and "
                  "move it once that's done.")
        elif old.paused:
            print(f"{self.name} is paused for the day: tell it you're back, in {self.source}, and move it once it has "
                  "picked its duties up.")
        else:
            return False
        return True

    def ask_to_close(self, old: Optional[Strip], harness: Optional[Sessions]) -> None:
        """Say that its session may be open in a window, when its harness can't tell."""
        if old and old.status == UNKNOWN:
            print(f"If {self.name} is still open in a {harness.harness} window, close it: only one may hold the role.")

    def let_go(self, old: Strip, into: Sessions, undo: "list[Callable[[], None]]") -> bool:
        """Stop its session, where the harness can. In one that can't, it's idle, and only the user
        sets it going again.

        @param undo: gets what has it go on.
        @returns whether the new one can start: False when the old one still runs, having said why.
        """
        home = self.home
        try:
            now = self.find(home)
            if self.busy(now):  # it went on while the copy wrote
                return False
            if now and now.updated != old.updated:
                print(f"It stays where it is: {self.name} did something while its copy wrote, so that lacks it. Pick this "
                      "again.")
                return False
            if not now or now.status == DONE or not can_stop(home):
                return True
            try:
                stopped = home.stop(as_session(now))
            except (OSError, subprocess.SubprocessError) as error:  # it took too long, and can have stopped
                after = self.find(home)
                if after and after.status != DONE:  # and still can
                    raise CantTell(str(error)) from error
                stopped = Outcome(True, "")
        except CantTell as error:
            print(f"It stays where it is, and `flight-deck start` brings it up again if it stopped: {error}")
            return False
        if not stopped.done:
            print(f"It stays where it is: {stopped.says}")
            return False
        undo.append(lambda: self.go_on(now, into))
        return True

    def go_on(self, old: Strip, into: Sessions) -> None:
        """Have the session stopped for a move go on, its conversation as it was."""
        went = tried(lambda: self.home.resume(as_session(old), STAYS.format(harness=into.harness)))
        again = self.home.reopen_command(old)
        print(went.says if went.done or not again else
              f"{went.says}. To have it go on: `cd {shlex.quote(str(old.cwd or Path.home()))} && {again}`")

    def handoff(self, old: Optional[Strip], into: Sessions) -> str:
        """@returns what the notes lack, as a copy of the old session says it, or where to read it."""
        if not old:
            return "No session of it was found, so the notes are all there is."
        print(f"{self.source} is writing down what its notes lack. This can take a minute; Ctrl+C leaves it where "
              "it is.", flush=True)
        said = self.home.write_brief(old, ASK.format(harness=into.harness, notes=self.role.folder / "notes.md"))
        log = f"Its conversation is in {old.log}, {self.home.log_format}" if old.log and old.log.is_file() else ""
        if said.done:
            return f"What it says the notes lack:\n\n{said.says}" + (f"\n\n{log}, should you need more." if log else "")
        print(f"It couldn't: {said.says}." + (f" {into.harness} can read the conversation itself." if log else ""))
        return f"It couldn't write down what the notes lack ({said.says})." + (
            f" {log}: read its end for that." if log else "")

    def leave(self, handoff: str, into: Sessions) -> Path:
        """@returns the note left in the role's inbox for the session that takes over."""
        inbox = self.role.folder / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        path = inbox / f"{now:%Y%m%dT%H%M%S%fZ}-moved-to-{into.key}.md"
        path.write_text(
            f"# This role moved from {self.source} to {into.harness}\n\nFrom `flight-deck start`, {now:%Y-%m-%d}: the user "
            f"moved it, so this session takes over from the one in {self.source}. The notes say how each duty was "
            f"armed there: arm it again the way {into.harness} can (fd-refs/harness.md), and say so in the notes. Fold in "
            f"what's below that the notes lack, then delete this file.\n\n{handoff}\n", encoding="utf-8")
        path.chmod(0o600)
        return path

    def open(self, into: Sessions) -> bool:
        """Open it in front of the user, in the harness it runs in. @returns as `Choice.act` does."""
        if not self.role.launch_dir.is_dir():
            print(f"{self.name} can't open: the folder it starts in, {self.role.launch_dir}, isn't there.")
            return False
        if not self.begin(into, self.prompt(into)):
            print(f"Nothing shows that {self.name} came up in {into.harness}.")
        else:
            print(f"{self.name}'s duties run while it's open. `flight-deck start` opens it again.")
        return True

    def begin(self, into: Sessions, prompt: str, once_up: Callable[[], str] = lambda: "") -> bool:
        """Start its new session, in the background where the harness can, else in front of the user
        until they leave it.

        @param once_up: what to do once it's up, which returns what to say of it, or "".
        @returns whether it came up.
        """
        if in_background(into):
            try:
                went = into.start(self.role.name, self.role.launch_dir, prompt)
            except (OSError, subprocess.SubprocessError, KeyboardInterrupt) as error:  # it can have started
                went = Outcome(self.came_up(into), str(error) or "interrupted")
            print(went.says)
            self.say(once_up() if went.done else "")
            return went.done
        mark = f"opened by `flight-deck start`, {datetime.now(timezone.utc):%Y-%m-%d-%H%M%S%f}"
        began, found = time.time(), []

        def up() -> bool:
            log = log_with(into, began, mark)
            if log:
                found.append(log)
            return bool(log)

        def now_up() -> Outcome:
            self.remember(into.key, found[-1])
            return Outcome(True, once_up())

        went = run_in_front(into.carry_on_command(self.role.name, f"{prompt}\n\n({mark})"), self.role.launch_dir, up,
                            now_up)
        print()
        self.say(went.says if went else "")
        return went is not None

    def came_up(self, into: Sessions) -> bool:
        """@returns whether its session runs in a harness, as far as that can be told."""
        try:
            return is_up(self.find(into))
        except CantTell:
            return False

    @staticmethod
    def say(text: str) -> None:
        if text:
            print(text)

    def prompt(self, harness: Sessions) -> str:
        """@returns the first message of its session in a harness."""
        return harness.skill_prompt("fd-own", self.role.command.partition(" ")[2])

    def logs(self, key: str = "") -> "list[str]":
        """@returns the logs of the sessions opened for it in front of the user, the last one last.

        @param key: the harness they were opened in, by its folder in `tools/`; "" for every one.
        """
        return [log for harness, log in self.recorded() if key in ("", harness)]

    def recorded(self) -> "list[list[str]]":
        """@returns the record of those: each log, after its harness."""
        try:
            return [[str(harness), str(log)] for harness, log in json.loads(self.opened.read_text(encoding="utf-8"))]
        except (OSError, ValueError, TypeError):
            return []

    def remember(self, key: str, log: Path) -> None:
        """Record the session opened for it in a harness. One that can't be recorded isn't known as its own."""
        try:
            self.opened.parent.mkdir(parents=True, exist_ok=True)
            self.opened.write_text(json.dumps([*self.recorded(), [key, str(log)]][-50:], indent=2) + "\n",
                                   encoding="utf-8")
        except OSError:
            pass


def in_background(harness: Sessions) -> bool:
    """@returns whether a harness can start a session that runs without a terminal."""
    return type(harness).start is not Sessions.start


def can_stop(harness: Sessions) -> bool:
    """@returns whether a harness can stop a session."""
    return type(harness).stop is not Sessions.stop


def is_up(strip: Optional[Strip]) -> bool:
    """@returns whether a session is known to run. One its harness can't tell about isn't: it runs in
    the background of none."""
    return strip is not None and (not strip.openable or strip.status not in (DONE, UNKNOWN))


def tried(operation: Callable[[], Outcome]) -> Outcome:
    """@returns how an operation on a session went; not done, when its harness's command can't run or
    takes too long."""
    try:
        return operation()
    except (OSError, subprocess.SubprocessError) as error:
        return Outcome(False, str(error))


def retire(harness: Sessions, strip: Strip, name: str) -> str:
    """Take the role's name off a session that no longer holds it, where it has it and the harness can
    rename one. @returns what to say when that failed."""
    if strip.name != name or type(harness).rename is Sessions.rename:
        return ""
    went = tried(lambda: harness.rename(as_session(strip), retired(name)))
    return "" if went.done else \
        f"Rename the old {one_line(name, 36)} in {harness.harness} yourself, since it no longer holds the role: {went.says}"


def retired(name: str) -> str:
    """@returns what a role's session is called once it no longer holds the role."""
    return f"{name}-retired"


def as_session(strip: Strip) -> Session:
    """@returns a listed session as the operations on one take it."""
    return Session(strip.name, strip.id, strip.session_id, strip.cwd or Path.home(), running=True, busy=False, pinned=False)
