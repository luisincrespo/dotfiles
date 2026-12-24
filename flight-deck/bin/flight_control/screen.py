"""The board in the terminal: draws what `view` renders, and turns keys into actions."""

import curses
import dataclasses
import os
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from session_ops import CloudSessions, CloudSetup, Outcome, Sessions, Strip

from . import actions
from .deck import Deck, Row, build_board
from .terminal import Watched, run_in_front, run_watching
from .view import Ask, Form, render, selectable

CTRL_T = "\x14"
REFRESH = 0.5
"""How often, in seconds, the screen checks for a new listing while waiting for a key."""

PASTE_ON, PASTE_OFF = "\x1b[?2004h", "\x1b[?2004l"
"""Asks the terminal to mark what's pasted, so the board can tell it from keys, and stops it."""
PASTE_START, PASTE_END = "\x1b[200~", "\x1b[201~"
"""How the terminal marks it."""
PASTE_WAIT = 1000
"""How long, in milliseconds, the rest of a paste may take to come before the board goes on without it."""


class Paste(str):
    """What the user pasted, on one line: its line breaks aren't Enter, nor its letters keys."""


def read_key(stdscr) -> "str | int | Paste":
    """@returns the next key, as `get_wch` does, or a whole paste.

    @raises curses.error: when none comes in time.
    """
    key = stdscr.get_wch()
    if key != "\x1b":
        return key
    read = key
    try:
        stdscr.timeout(25)  # the rest of a marker comes with its Esc; a pressed Esc comes alone
        while read != PASTE_START and PASTE_START.startswith(read):
            more = stdscr.get_wch()
            if not isinstance(more, str):
                curses.ungetch(more)
                break
            read += more
    except curses.error:
        pass
    try:
        if read != PASTE_START:
            for more in reversed(read[1:]):
                curses.unget_wch(more)
            return key
        stdscr.timeout(PASTE_WAIT)
        text = ""
        while not text.endswith(PASTE_END):
            more = stdscr.get_wch()
            text += more if isinstance(more, str) else ""
    except curses.error:
        pass
    finally:
        stdscr.timeout(int(REFRESH * 1000))
    line = " ".join(text.removesuffix(PASTE_END).split())
    return Paste("".join(letter for letter in line if letter.isprintable()))


def fit_terminal(stdscr) -> None:
    """Take the terminal's size as it is now: while a session has the terminal, the board isn't told
    that it changed."""
    try:
        columns, lines = os.get_terminal_size(sys.stdout.fileno())
        if (lines, columns) != stdscr.getmaxyx():
            curses.resizeterm(lines, columns)
    except (OSError, curses.error):
        pass  # a terminal that won't say keeps the size it had


def put(stdscr, y: int, x: int, text: str, style: int) -> None:
    """Draw text, or nothing where the terminal is too small to have the place."""
    try:
        stdscr.addstr(y, x, text, style)
    except curses.error:
        pass


def mark_pastes(on: bool) -> None:
    sys.stdout.write(PASTE_ON if on else PASTE_OFF)
    sys.stdout.flush()


@dataclasses.dataclass
class Walk:
    """Setting a harness's cloud up, which a session waits on before it starts there."""

    cloud: CloudSessions
    setup: CloudSetup
    folder: Optional[Path]
    """Where the session starts, whose settings can pick the cloud environment."""
    start: Callable[[], None]
    """Starts the session, once the cloud is set up."""
    skip: Callable[[], None]
    """Starts it without that: `s`."""


class Screen:
    """One run of the board: the tab and row selected, the form being filled in or the line being
    typed, and the last message."""

    def __init__(self, deck: Deck, harnesses: list[Sessions], state: actions.State, here: Path,
                 feed: actions.Feed) -> None:
        self.deck = deck
        self.harnesses = harnesses
        self.state = state
        self.here = here
        self.feed = feed
        self.at = 0
        self.selected = 0
        self.selected_key = ""
        self.form: Optional[Form] = None
        self.ask: Optional[Ask] = None
        self.answer: Callable[[str], str] = lambda text: ""
        """What the line being typed is for: takes what the user typed, and returns the message."""
        self.cancelled = ""
        """What to tell the user when they leave the line being typed with Esc."""
        self.clouds = [harness for harness in harnesses if isinstance(harness, CloudSessions)]
        self.confirming = ""
        """The row whose teleport waits for Enter."""
        self.walk: Optional[Walk] = None
        """A cloud session that waits on its harness's cloud being set up. A form stays behind it, for
        Esc to go back to."""
        self.ready: list[Callable[[], None]] = []
        """What a thread has readied to run here, such as a move whose handoff is written: run once
        no form, line or setup is open, since it may take the terminal."""
        self.moving: set[str] = set()
        """The local sessions whose move to the cloud is under way, by their row's key."""
        self.movable = frozenset(cloud.key for cloud in self.clouds
                                 if actions.by_key(harnesses, "local").get(cloud.key))
        """The harnesses whose local sessions `t` moves to their cloud."""
        self.message = ""
        self.board = None

    def run(self, stdscr) -> None:
        try:
            curses.curs_set(0)
        except curses.error:
            pass  # a terminal that can't hide its cursor shows it
        stdscr.timeout(int(REFRESH * 1000))
        mark_pastes(True)
        styles = self.styles()
        self.feed.listed.wait(10)
        names = [tab.name for tab in self.current_board().tabs]
        self.at = names.index(self.state.tab) if self.state.tab in names else (1 if self.deck.projects else 0)
        while True:
            if self.ready and not (self.ask or self.walk or self.form):
                self.attempt(self.ready.pop(0))
            self.draw(stdscr, styles)
            try:
                key = read_key(stdscr)
            except curses.error:
                continue  # no key before the timeout: draw again, with the latest listing
            if key == curses.KEY_RESIZE:
                continue  # not one the user pressed: draw again, at the new size
            if isinstance(key, Paste):
                self.paste(key)
            elif self.ask:
                self.ask_key(key)
            elif self.walk:
                self.walk_key(key, stdscr)
            elif self.form:
                self.form_key(key, stdscr)
            elif self.key(key, stdscr) is False:
                return

    def paste(self, text: Paste) -> None:
        """Put what the user pasted where they're typing; it does nothing anywhere else."""
        if self.ask:
            self.ask.text += text
        elif self.form and not self.walk and self.form.field_at == 0:
            self.form.text += text

    def styles(self) -> dict[str, int]:
        alert = head = 0
        if curses.has_colors():
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_YELLOW, -1)
            curses.init_pair(2, curses.COLOR_CYAN, -1)
            alert, head = curses.color_pair(1), curses.color_pair(2)
        return {"title": curses.A_BOLD, "tab": curses.A_NORMAL, "tab-on": curses.A_REVERSE,
                "head": head | curses.A_BOLD, "row": curses.A_NORMAL, "row-on": curses.A_REVERSE,
                "alert": alert | curses.A_BOLD, "dim": curses.A_DIM}

    def current_board(self):
        strips, notes, _ = self.feed.snapshot()
        self.board = build_board(self.deck, strips, self.state.pins, time.time())
        if notes and not self.message:
            self.message = "; ".join(notes)
        return self.board

    def draw(self, stdscr, styles: dict[str, int]) -> None:
        board = self.current_board()
        self.at = min(self.at, len(board.tabs) - 1)
        rows = selectable(board, self.at)
        keys = [row.key for row in rows]
        if self.selected_key in keys:
            self.selected = keys.index(self.selected_key)
        self.selected = max(0, min(self.selected, len(rows) - 1))
        self.selected_key = keys[self.selected] if keys else ""
        height, width = stdscr.getmaxyx()
        stdscr.erase()
        setup = (self.walk.cloud.harness, self.walk.setup) if self.walk else None
        lines = render(board, self.at, self.selected, time.time(), width, height, self.message, self.form,
                       self.ask, bool(self.clouds), setup, self.movable)
        for y, (text, style) in enumerate(lines):
            put(stdscr, y, 0, text, styles[style])
        self.paint_tabs(stdscr, board, styles, width)
        stdscr.refresh()

    def paint_tabs(self, stdscr, board, styles: dict[str, int], width: int) -> None:
        """Show the tab on screen in reverse, on the line `render` put the tabs on."""
        y = 2 if board.air_boss else 1
        x = 0
        for i, tab in enumerate(board.tabs):
            label = f" {tab.name}" + (f" ●{tab.waiting}" if tab.waiting else "") + " "
            if x + len(label) >= width:
                break
            if i == self.at:
                put(stdscr, y, x, label, styles["tab-on"])
            x += len(label) + 2

    def key(self, key, stdscr) -> Optional[bool]:
        """Act on a key on the board. @returns False to quit."""
        rows = selectable(self.board, self.at)
        if key in ("q", "Q"):
            return False
        self.message = ""
        row = rows[self.selected] if rows else None
        confirming, self.confirming = self.confirming, ""
        cloud = actions.harness_of(row.strip, self.harnesses) if row and row.strip and \
            row.strip.where != "local" else None
        movable = bool(row and row.strip and row.strip.where == "local" and row.strip.harness in self.movable)
        if key in (curses.KEY_RIGHT, curses.KEY_LEFT):
            self.at = (self.at + (1 if key == curses.KEY_RIGHT else -1)) % len(self.board.tabs)
            self.state.show_tab(self.board.tabs[self.at].name)
            self.selected, self.selected_key = (1 if self.board.air_boss else 0), ""
        elif key in (curses.KEY_DOWN, curses.KEY_UP) and rows:
            self.selected = (self.selected + (1 if key == curses.KEY_DOWN else -1)) % len(rows)
            self.selected_key = rows[self.selected].key
        elif key in ("\n", "\r", curses.KEY_ENTER) and cloud and confirming == row.key:
            self.attempt(lambda: self.teleport(cloud, row, stdscr))
        elif key in ("\n", "\r", curses.KEY_ENTER) and movable and confirming == row.key:
            self.attempt(lambda: self.move(row.key, row.strip, stdscr))
        elif key in ("\n", "\r", curses.KEY_ENTER) and cloud:
            self.attempt(lambda: self.open_page(cloud, row))
        elif key in ("\n", "\r", curses.KEY_ENTER) and rows:
            self.attempt(lambda: self.enter(rows[self.selected], stdscr))
        elif key == "m" and cloud:
            self.prompt(f"message for {row.strip.name}", lambda text: self.send(cloud, row, text))
        elif key == "t" and cloud and not cloud.teleport_command(row.strip):
            self.message = cloud.lacks("teleport a cloud session here").says
        elif key == "t" and cloud:
            self.confirming = row.key
            self.message = f"Enter teleports {row.strip.name} into {self.folder_of(row)}, one way: it leaves the cloud"
        elif key == "t" and movable and row.key in self.moving:
            self.message = f"writing {row.strip.name}'s handoff…"
        elif key == "t" and movable:
            branch, problem = actions.move_problem(row.strip, actions.harness_of(row.strip, self.harnesses),
                                                   actions.by_key(self.harnesses, "cloud")[row.strip.harness])
            self.confirming = "" if problem else row.key
            self.message = problem or (f"Enter moves {row.strip.name} to the cloud from {branch} as pushed: it stops "
                                       "here once the cloud has it")
        elif key == "x" and cloud:
            self.attempt(lambda: self.forget(cloud, row))
        elif key == "a":
            self.add_cloud()
        elif key == CTRL_T and rows:
            row = rows[self.selected]
            if row in self.owner_rows():
                self.message = "the Air Boss and each project's owners always stay at the top"
            else:
                pinned = self.state.toggle_pin(row.key)
                self.message = f"{'pinned' if pinned else 'unpinned'} {row.strip.name}"
        elif key == "n":
            tab = self.board.tabs[self.at]
            self.form = actions.new_form(self.deck, tab.project, self.harnesses, self.here)
        elif key == "r":
            self.feed.wake.set()
            self.message = "listing again"
        return None

    def owner_rows(self) -> list:
        tab = self.board.tabs[self.at]
        return [row for section in tab.sections if section.title == "Owners" for row in section.rows] + (
            [self.board.air_boss] if self.board.air_boss else [])

    def enter(self, row, stdscr) -> None:
        if row.strip is None:
            outcome = actions.start_owner(row.owner, self.harnesses, self.deck.projects)
            self.message = outcome.says
            self.feed.wake.set()
            return
        command, why = actions.open_command(row, self.harnesses)
        if not command:
            self.message = why
            return
        cwd = row.strip.cwd if row.strip.cwd and row.strip.cwd.is_dir() else None
        self.in_front(stdscr, f"Opening {row.strip.name}. Leaving it, or Ctrl+Z, brings you back to the board.",
                      lambda: run_in_front(command, cwd, row.strip.name), command)

    def in_front(self, stdscr, says: str, run: Callable[[], Watched], command: list[str]) -> Optional[Watched]:
        """Hand the terminal to a session's command, and take it back when it ends. When it fails and
        the board didn't see why, wait for Enter, so what it said stays on the screen to read.

        @returns how it went; None when it couldn't run.
        """
        curses.def_prog_mode()
        curses.endwin()
        print(f"\n{says}\n", flush=True)
        self.feed.paused.set()
        watched = None
        try:
            watched = run()
            self.message = watched.says
            if watched.failed and not watched.last:
                print(f"\n{watched.says}. Enter goes back to the board.", flush=True)
                sys.stdin.readline()
        except OSError as error:
            self.message = f"couldn't run {command[0]}: {error}"
        finally:
            self.feed.paused.clear()
            curses.reset_prog_mode()
            fit_terminal(stdscr)
            mark_pastes(True)  # the session's command turned it off, or the board did after it
            stdscr.clear()
            stdscr.refresh()  # back in curses mode, should something take the terminal before the next draw
            self.feed.wake.set()
        return watched

    def prompt(self, label: str, answer: Callable[[str], str], text: str = "", cancelled: str = "") -> None:
        """Ask the user to type a line at the foot of the board, for `answer` to act on. `answer`
        may ask again.

        @param cancelled: what to tell the user if they leave it with Esc.
        """
        self.ask, self.answer, self.cancelled = Ask(label, text), answer, cancelled

    def ask_key(self, key) -> None:
        ask = self.ask
        if key == "\x1b":
            self.ask = None
            self.message = self.cancelled
        elif key in ("\n", "\r", curses.KEY_ENTER):
            self.ask = None
            self.attempt(lambda: setattr(self, "message", self.answer(" ".join(ask.text.split()))))
            self.feed.wake.set()  # what was typed may have put a session on the board
        elif key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            ask.text = ask.text[:-1]
        elif isinstance(key, str) and key.isprintable():
            ask.text += key

    def send(self, cloud: Sessions, row: Row, text: str) -> str:
        """Queue a message into a cloud session, in the background: it can take a while."""
        if not text:
            return "nothing sent: the message was empty"

        def run() -> None:
            try:
                self.message = cloud.message(row.strip, text).says
            except Exception as error:  # noqa: BLE001: a thread's error would print over the board
                self.message = f"couldn't send it to {row.strip.name}: {error}"
        threading.Thread(target=run, daemon=True).start()
        return f"sending it to {row.strip.name}…"

    def open_page(self, cloud: CloudSessions, row: Row) -> None:
        page = cloud.page(row.strip)
        self.message = actions.open_page(page).says if page else cloud.lacks("open a cloud session's page").says

    def forget(self, cloud: CloudSessions, row: Row) -> None:
        cloud.forget(row.strip.id)
        self.message = f"took {row.strip.name} off the board: {cloud.page(row.strip) or row.strip.id}"
        self.feed.wake.set()

    def folder_of(self, row: Row) -> Path:
        """@returns where a cloud session teleports to: its folder on record, else the board's."""
        return row.strip.cwd if row.strip.cwd and row.strip.cwd.is_dir() else self.here

    def teleport(self, cloud: CloudSessions, row: Row, stdscr) -> None:
        """Pull a cloud session into this terminal, in its folder. Unless that fails, it leaves the
        cloud list: run in the background, it joins the local sessions."""
        command, cwd = cloud.teleport_command(row.strip), self.folder_of(row)
        watched = self.in_front(stdscr, f"Teleporting {row.strip.name} into {cwd}, which has to be a checkout "
                                        "of its repo. /bg there keeps it running, on the board with the local "
                                        "sessions; Ctrl+Z ends it.",
                                lambda: run_in_front(command, cwd, row.strip.name), command)
        if watched and not watched.failed:
            self.message = actions.after_teleport(cloud, row.strip)
            self.feed.wake.set()

    def add_cloud(self) -> None:
        if not self.clouds:
            self.message = "no harness here has cloud sessions"
            return
        project = self.board.tabs[self.at].project
        folders = actions.folders_for(self.deck, project, self.here) if project else []
        label = "a cloud session's link, then a name if you like"

        def answer(text: str) -> str:
            outcome = actions.add_cloud(text, project, self.clouds, folders[0] if folders else None)
            if not outcome.done:
                self.prompt(label, answer, text)
            return outcome.says
        self.prompt(label, answer)

    def attempt(self, action: Callable[[], None]) -> None:
        """Run an action, showing what went wrong rather than closing the board on it."""
        try:
            action()
        except Exception as error:  # noqa: BLE001: the board stays up; the message says what failed
            self.message = f"that failed: {error}"

    def form_key(self, key, stdscr) -> None:
        form = self.form
        if key == "\x1b":
            self.form = None
        elif key in ("\t", curses.KEY_BTAB):
            form.field_at = (form.field_at + (1 if key == "\t" else -1)) % len(Form.FIELDS)
        elif key in (curses.KEY_LEFT, curses.KEY_RIGHT):
            form.move(1 if key == curses.KEY_RIGHT else -1)
        elif key in ("\n", "\r", curses.KEY_ENTER):
            self.attempt(lambda: self.submit(stdscr))
        elif form.field_at == 0 and key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            form.text = form.text[:-1]
        elif form.field_at == 0 and isinstance(key, str) and key.isprintable():
            form.text += key

    def submit(self, stdscr) -> None:
        project = self.board.tabs[self.at].project
        new, why = actions.new_session(self.form, project, self.harnesses)
        if new and isinstance(new.harness, CloudSessions):
            cant = new.harness.cant_start_in(new.folder)
            if cant:
                self.message = cant
                return
            setup = new.harness.setup(new.folder)
            if actions.needs_setup(self.state, new.harness, setup):
                chat = dataclasses.replace(new, prompt=" ".join(self.form.text.split()))
                self.walk = Walk(new.harness, setup, new.folder, lambda: self.start_cloud(new, stdscr),
                                 lambda: self.start_cloud(chat, stdscr))
                self.copy_script()
                return
            self.form = None
            self.start_cloud(new, stdscr)
            return
        outcome = actions.start_new(self.form, project, self.harnesses) if new else None
        self.message = outcome.says if outcome else why
        if outcome and outcome.done:
            self.form = None
            self.feed.wake.set()

    def walk_key(self, key, stdscr) -> None:
        """Act on a key while the user sets a harness's cloud up: Esc goes back to the form."""
        walk = self.walk
        if key == "\x1b":
            self.walk = None
        elif key in ("\n", "\r", curses.KEY_ENTER) and walk.setup.picked:
            self.state.set_up(walk.cloud.key)
            self.walk = self.form = None
            self.attempt(walk.start)
        elif key == "o":
            self.message = actions.open_page(walk.setup.page).says
        elif key == "c":
            self.copy_script()
        elif key == "p":
            self.attempt(lambda: self.pick(stdscr))
        elif key == "s":
            self.walk = self.form = None
            self.attempt(walk.skip)

    def copy_script(self) -> None:
        self.message = ("the setup script is on your clipboard" if actions.copy_text(self.walk.setup.script) else
                        "couldn't reach the clipboard: copy the script from the screen")

    def pick(self, stdscr) -> None:
        """Run what picks the cloud environment, in front of the user, then read what they picked."""
        walk = self.walk
        command = walk.setup.pick_command
        if not self.in_front(stdscr, walk.setup.picking, lambda: run_in_front(command, walk.folder, walk.setup.picker),
                             command):
            return  # it couldn't run: the message says why
        walk.setup = walk.cloud.setup(walk.folder) or walk.setup
        self.message = "" if walk.setup.picked else f"nothing picked yet: p runs {walk.setup.picker} again"

    def move(self, key: str, strip: Strip, stdscr) -> None:
        """Move a local session to its harness's cloud, once all of its branch is pushed: a copy of
        it writes a handoff note, which starts a session in the cloud, and the local one stops."""
        local, cloud = actions.harness_of(strip, self.harnesses), actions.by_key(self.harnesses, "cloud")[strip.harness]
        branch, problem = actions.move_problem(strip, local, cloud)
        if problem:
            self.message = problem
            return
        setup = cloud.setup(strip.workplace)
        handoff = lambda: self.write_handoff(key, strip, local, cloud, branch, stdscr)  # noqa: E731
        if actions.needs_setup(self.state, cloud, setup):
            self.walk = Walk(cloud, setup, strip.workplace, handoff, handoff)
            self.copy_script()
            return
        handoff()

    def write_handoff(self, key: str, strip: Strip, local: Sessions, cloud: CloudSessions, branch: str,
                      stdscr) -> None:
        """Have a copy of the session write its handoff, away from the board, which carries on
        meanwhile: the move goes on once it's written."""
        if key in self.moving:
            self.message = f"writing {strip.name}'s handoff…"
            return
        command = local.handoff_command(strip, actions.HANDOFF.format(branch=branch))
        self.message = f"writing {strip.name}'s handoff…"
        self.moving.add(key)

        def write() -> None:
            before, commit = strip, None
            try:
                before = actions.as_listed_now(strip, local) or strip  # what the note will have in it
                commit = actions.run_git(["rev-parse", "HEAD"], before.workplace)
                outcome = actions.write_handoff(command, strip.cwd)
            except Exception as error:  # noqa: BLE001: said on the board, which stays up
                outcome = Outcome(False, str(error))
            self.ready.append(lambda: self.carry_on(key, before, local, cloud, branch, commit, outcome, stdscr))
            self.feed.wake.set()
        threading.Thread(target=write, daemon=True).start()

    def carry_on(self, key: str, strip: Strip, local: Sessions, cloud: CloudSessions, branch: str,
                 commit: Optional[str], outcome: Outcome, stdscr) -> None:
        """Start the session that carries a local one on in the cloud, from its handoff, and stop
        the local one once the cloud session is on the board. One that went on working while the
        handoff was written stays here: the note doesn't say what it did."""
        self.moving.discard(key)
        if not outcome.done:
            self.message = f"couldn't write {strip.name}'s handoff: {outcome.says}"
            return
        name, updated, strip = strip.name, strip.updated, actions.as_listed_now(strip, local)
        if not strip:
            self.message = f"{name} is no longer listed, so it didn't move to the cloud"
            return
        now, problem = actions.move_problem(strip, local, cloud)
        went_on = (now, actions.run_git(["rev-parse", "HEAD"], strip.workplace), strip.updated) != (
            branch, commit, updated)
        if problem or went_on:  # Enter writes the handoff again, from there
            self.confirming = "" if problem else key
            self.message = problem or f"Enter moves {strip.name} to the cloud from {now} as pushed: it stops here " \
                                      "once the cloud has it"
            return
        new = actions.NewSession(cloud, strip.name, strip.workplace,
                                 actions.moved_prompt(strip.name, branch, outcome.says),
                                 actions.main_checkout(strip.workplace) if strip.moved_to else None)
        self.start_cloud(new, stdscr, on_board=lambda id: actions.stop_moved(local, strip, id),
                         cancelled=f"{strip.name} isn't on the board, and still runs here: a adds the cloud one by "
                                   "its link")

    def start_cloud(self, new: actions.NewSession, stdscr, on_board: Optional[Callable[[str], str]] = None,
                    cancelled: str = "") -> None:
        """Start a cloud session in front of the user, the one way its harness starts one, and put
        it on the board by the link it shows; else ask for the link.

        @param on_board: what to do once it's on the board, given its id: returns what to say.
        @param cancelled: what to say when the user leaves without giving its link.
        """
        cloud = new.harness
        command = cloud.start_command(new.name, new.prompt)
        if not command:
            self.message = cloud.lacks("start a cloud session").says
            return
        watched = self.in_front(
            stdscr, f"Starting {new.name} in the cloud. Ctrl+Z brings you back to the board; it goes on in "
                    "the cloud.", lambda: run_watching(command, new.folder, new.name,
                                                       lambda shown: cloud.link_in(shown, new.prompt)), command)
        if not watched:
            return  # it couldn't run: the message says why
        self.message, ask = actions.after_cloud_start(new, watched)
        self.feed.wake.set()
        if watched.found and on_board:
            self.message = on_board(watched.found)
        if not ask:
            return
        self.message = f"the board didn't see the link to {new.name}"
        label = "its link, from claude.ai/code"

        def record(text: str) -> str:
            found = cloud.session_id(text)
            if not found:
                self.prompt(label, record, text, cancelled)
                return f"that isn't a cloud session's link: {text or 'nothing typed'}"
            cloud.add(found, new.name, new.home or new.folder)
            return on_board(found) if on_board else f"{new.name} is on the board, as {found}"
        cancelled = cancelled or f"{new.name} isn't on the board: a adds it by its link"
        self.prompt(label, record, cancelled=cancelled)


def run(deck: Deck, harnesses: list[Sessions], state: actions.State, here: Path) -> int:
    feed = actions.Feed(harnesses)
    feed.start()
    screen = Screen(deck, harnesses, state, here, feed)
    os.environ.setdefault("ESCDELAY", "25")  # Esc closes the form at once, not after a second
    try:
        curses.wrapper(screen.run)
    except KeyboardInterrupt:
        pass  # Ctrl+C on the board quits it, like q
    finally:
        mark_pastes(False)
    return 0


def print_board(deck: Deck, harnesses: list[Sessions], state: actions.State, width: int = 110) -> int:
    """Print every tab once, as the screen would show it, and stop."""
    feed = actions.Feed(harnesses)
    feed.list_now()
    strips, notes, _ = feed.snapshot()
    board = build_board(deck, strips, state.pins, time.time())
    for at, tab in enumerate(board.tabs):
        print(f"── {tab.name} " + "─" * (width - len(tab.name) - 5))
        lines = render(board, at, -1, time.time(), width, 1000, "; ".join(notes))[:-1]  # all but the keys
        print("\n".join(text.rstrip() for text, _ in lines if text.strip()))
        print()
    return 0
