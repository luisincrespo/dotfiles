"""The board in the terminal: draws what `view` renders, and turns keys into actions."""

import curses
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Optional

from session_ops import Sessions

from . import actions
from .deck import Deck, build_board
from .view import KEYS, Form, render, selectable

CTRL_T = "\x14"
REFRESH = 0.5
"""How often, in seconds, the screen checks for a new listing while waiting for a key."""


class Screen:
    """One run of the board: the tab and row selected, the form being filled in, and the last
    message."""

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
        self.message = ""
        self.board = None

    def run(self, stdscr) -> None:
        try:
            curses.curs_set(0)
        except curses.error:
            pass  # a terminal that can't hide its cursor shows it
        stdscr.timeout(int(REFRESH * 1000))
        styles = self.styles()
        self.feed.listed.wait(10)
        names = [tab.name for tab in self.current_board().tabs]
        self.at = names.index(self.state.tab) if self.state.tab in names else (1 if self.deck.projects else 0)
        while True:
            self.draw(stdscr, styles)
            try:
                key = stdscr.get_wch()
            except curses.error:
                continue  # no key before the timeout: draw again, with the latest listing
            if self.form:
                self.form_key(key)
            elif self.key(key, stdscr) is False:
                return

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
        lines = render(board, self.at, self.selected, time.time(), width, height, self.message, self.form)
        for y, (text, style) in enumerate(lines):
            stdscr.addstr(y, 0, text, styles[style])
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
                stdscr.addstr(y, x, label, styles["tab-on"])
            x += len(label) + 2

    def key(self, key, stdscr) -> Optional[bool]:
        """Act on a key on the board. @returns False to quit."""
        rows = selectable(self.board, self.at)
        if key in ("q", "Q"):
            return False
        self.message = ""
        if key in (curses.KEY_RIGHT, curses.KEY_LEFT):
            self.at = (self.at + (1 if key == curses.KEY_RIGHT else -1)) % len(self.board.tabs)
            self.state.tab = self.board.tabs[self.at].name
            self.state.save()
            self.selected, self.selected_key = (1 if self.board.air_boss else 0), ""
        elif key in (curses.KEY_DOWN, curses.KEY_UP) and rows:
            self.selected = (self.selected + (1 if key == curses.KEY_DOWN else -1)) % len(rows)
            self.selected_key = rows[self.selected].key
        elif key in ("\n", "\r", curses.KEY_ENTER) and rows:
            self.enter(rows[self.selected], stdscr)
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
            outcome = actions.start_owner(row.owner, self.harnesses)
            self.message = outcome.says
            self.feed.wake.set()
            return
        command, why = actions.open_command(row, self.harnesses)
        if not command:
            self.message = why
            return
        curses.def_prog_mode()
        curses.endwin()
        print(f"\nOpening {row.strip.name}. Leaving it brings you back to the board.\n", flush=True)
        cwd = row.strip.cwd if row.strip.cwd and row.strip.cwd.is_dir() else None
        # Ctrl+C is the session's while it's open: the board only waits it out. A handler, unlike
        # ignoring the signal, isn't passed on to the session.
        interrupt = signal.signal(signal.SIGINT, lambda *_: None)
        try:
            run = subprocess.run(command, cwd=cwd)
            self.message = "" if run.returncode == 0 else \
                f"{' '.join(command)} ended with exit code {run.returncode}"
        except OSError as error:
            self.message = f"couldn't run {command[0]}: {error}"
        finally:
            signal.signal(signal.SIGINT, interrupt)
        curses.reset_prog_mode()
        stdscr.clear()
        self.feed.wake.set()

    def form_key(self, key) -> None:
        form = self.form
        if key == "\x1b":
            self.form = None
        elif key in ("\t", curses.KEY_BTAB):
            form.field_at = (form.field_at + (1 if key == "\t" else -1)) % len(Form.FIELDS)
        elif key in (curses.KEY_LEFT, curses.KEY_RIGHT):
            form.move(1 if key == curses.KEY_RIGHT else -1)
        elif key in ("\n", "\r", curses.KEY_ENTER):
            project = self.board.tabs[self.at].project
            outcome = actions.start_new(form, project, self.harnesses)
            self.message = outcome.says
            if outcome.done:
                self.form = None
                self.feed.wake.set()
        elif form.field_at == 0 and key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            form.text = form.text[:-1]
        elif form.field_at == 0 and isinstance(key, str) and key.isprintable():
            form.text += key


def run(deck: Deck, harnesses: list[Sessions], state: actions.State, here: Path) -> int:
    feed = actions.Feed(harnesses)
    feed.start()
    screen = Screen(deck, harnesses, state, here, feed)
    os.environ.setdefault("ESCDELAY", "25")  # Esc closes the form at once, not after a second
    try:
        curses.wrapper(screen.run)
    except KeyboardInterrupt:
        pass  # Ctrl+C on the board quits it, like q
    return 0


def print_board(deck: Deck, harnesses: list[Sessions], state: actions.State, width: int = 110) -> int:
    """Print every tab once, as the screen would show it, and stop."""
    feed = actions.Feed(harnesses)
    feed.list_now()
    strips, notes, _ = feed.snapshot()
    board = build_board(deck, strips, state.pins, time.time())
    for at, tab in enumerate(board.tabs):
        print(f"── {tab.name} " + "─" * (width - len(tab.name) - 5))
        lines = render(board, at, -1, time.time(), width, 1000, "; ".join(notes))
        print("\n".join(text.rstrip() for text, _ in lines if text.strip() and text != KEYS))
        print()
    return 0
