"""The board as lines of text, each with a style the screen paints: no terminal needed to test it."""

import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from session_ops import NEEDS_YOU, UNKNOWN, CloudSetup

from .deck import Board, Row, Tab

ROW_KEYS = "enter open"
CLOUD_ROW_KEYS = "enter its page · m message · t teleport · x forget"
"""The keys on a session in the cloud."""
BOARD_KEYS = "n new · ctrl+t pin · r refresh · ←/→ project · ↑/↓ move · q quit"
ADD_KEY = "a add by link"
MOVE_KEY = "t move to the cloud"
"""The key that puts a cloud session on the board, when a harness here has them."""
FORM_KEYS = "enter start · tab next field · ←/→ change · esc cancel"
ASK_KEYS = "enter ok · esc cancel"
SETUP_KEYS = "o open settings · c copy the script · p pick with {picker} · s skip: a chat this time · esc back"
START_KEY = "enter start it · "

Line = tuple[str, str]
"""A line's text, and its style: "title", "tab", "tab-on", "head", "row", "row-on", "alert",
"dim"."""


@dataclass
class Ask:
    """One line the user types at the foot of the board, such as a message for a session."""

    label: str
    text: str = ""


@dataclass
class Form:
    """A new session, as the user fills it in."""

    project: Optional[str]
    """The tab it's started from, which it belongs to; None from All or Other."""
    harnesses: list[str]
    """Each harness it can start on, as `Sessions.label` names it."""
    folders: list[Path]
    chat_only: frozenset[str] = frozenset()
    """The harnesses whose sessions can't run Flight Deck's skills, in a cloud that doesn't install
    them: a session on one is a chat."""
    kinds: list[str] = field(default_factory=lambda: ["task", "chat"])
    text: str = ""
    field_at: int = 0
    """Which field has the cursor: the request, kind, harness or folder."""
    kind_at: int = 0
    harness_at: int = 0
    folder_at: int = 0

    FIELDS = ("request", "kind", "harness", "folder")

    @property
    def kind(self) -> str:
        return "chat" if self.harness in self.chat_only else self.kinds[self.kind_at]

    @property
    def harness(self) -> str:
        return self.harnesses[self.harness_at] if self.harnesses else ""

    @property
    def folder(self) -> Optional[Path]:
        return self.folders[self.folder_at] if self.folders else None

    def move(self, step: int) -> None:
        """Change the value of the field with the cursor, `step` choices on."""
        name = self.FIELDS[self.field_at]
        if name == "request" or name == "kind" and self.harness in self.chat_only:
            return
        choices = {"kind": self.kinds, "harness": self.harnesses, "folder": self.folders}[name]
        if choices:
            attr = f"{name}_at"
            setattr(self, attr, (getattr(self, attr) + step) % len(choices))


def age(updated: Optional[float], now: float) -> str:
    if updated is None:
        return ""
    seconds = max(0, int(now - updated))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def row_text(row: Row, now: float, width: int) -> str:
    """@returns one session's line: its name, harness, status, age, and what it asks or does."""
    strip, owner = row.strip, row.owner
    if strip:
        where = f"{strip.harness} · {strip.where}"
        status = strip.status.upper() if strip.status == NEEDS_YOU else "" if strip.status == UNKNOWN \
            else strip.status
        said = strip.asks or ("status on its page" if strip.status == UNKNOWN and strip.where != "local"
                              else "" if strip.openable else "in a terminal of its own")
        line = f"{strip.name[:28]:<28} {where:<16} {status:<11} {age(strip.updated, now):>4}  {said}"
    else:
        said = "enter starts it" if owner.folder else "set its launch_dir in config to start it here"
        line = f"{owner.name[:28]:<28} {owner.harness + ' · local':<16} {'not running':<11} {'':>4}  {said}"
    return fit(line, width)


def fit(text: str, width: int) -> str:
    """@returns text cut to the width, with room left for the terminal's last column."""
    text = " ".join(text.split("\n"))
    return text if len(text) < width else text[:max(0, width - 2)] + "…"


def tabs_line(tabs: tuple[Tab, ...], at: int) -> list[tuple[str, bool]]:
    """@returns each tab's label, and whether it's the one shown."""
    return [(f" {tab.name}" + (f" ●{tab.waiting}" if tab.waiting else "") + " ", i == at)
            for i, tab in enumerate(tabs)]


def render(board: Board, at: int, selected: int, now: float, width: int, height: int,
           message: str = "", form: Optional[Form] = None, ask: Optional[Ask] = None,
           clouds: bool = False, setup: "Optional[tuple[str, CloudSetup]]" = None,
           movable: "frozenset[str]" = frozenset()) -> list[Line]:
    """@returns the screen's lines, at most `height`, each fitted to `width`: the keys last.

    @param at: the tab shown.
    @param selected: the selected row: 0 is the Air Boss when there is one, then the tab's rows.
    @param ask: the line the user is typing at the foot, if any.
    @param clouds: whether a harness here has cloud sessions, which `a` adds.
    @param setup: the harness whose cloud the user is setting up, by its name, and how; it shows in
        place of the form.
    @param movable: the harnesses whose local sessions move to their cloud, as `keys_for` takes them.
    """
    tab = board.tabs[at]
    lines: list[Line] = []
    if board.air_boss:
        mark = "▸" if selected == 0 and not form else " "
        lines.append((fit(f"{mark}✈ " + row_text(board.air_boss, now, width - 3), width),
                      "row-on" if selected == 0 and not form else "title"))
    lines.append(("─" * (width - 1), "dim"))
    lines.append((fit(" │".join(label for label, _ in tabs_line(board.tabs, at)), width), "tab"))
    lines.append(("─" * (width - 1), "dim"))
    footer = [(fit(message, width), "alert")] if message else []
    if ask:
        footer.append((ask_line(ask, width), "row-on"))
    footer.append((fit(ASK_KEYS if ask else setup_keys(setup[1]) if setup else FORM_KEYS if form else
                       keys_for(board, at, selected, clouds, movable), width), "dim"))
    room = height - len(lines) - len(footer)
    if setup:
        body = setup_lines(*setup, width)
    elif form:
        body = form_lines(form, width)
    else:
        body, at_line = [], 0
        index = 1 if board.air_boss else 0
        for section in tab.sections:
            body.append((fit(section.title.upper(), width), "head"))
            for row in section.rows:
                if index == selected:
                    at_line = len(body)
                mark = "▸ " if index == selected else "  "
                style = "row-on" if index == selected else (
                    "alert" if row.strip and row.strip.status == NEEDS_YOU else "row")
                body.append((fit(mark + row_text(row, now, width - 2), width), style))
                index += 1
        if not tab.sections:
            body.append((fit("  Nothing here. n starts a session.", width), "dim"))
        top = max(0, at_line - room + 1) if room > 0 else 0
        body = body[top:]
    lines += body[:max(0, room)]
    lines += [("", "row")] * max(0, height - len(lines) - len(footer))
    return (lines + footer)[:height]


def keys_for(board: Board, at: int, selected: int, clouds: bool = False,
             movable: "frozenset[str]" = frozenset()) -> str:
    """@returns the keys line: the selected row's own first, a cloud session's being its own, then
    the board's, `a` among them when a harness here has cloud sessions. A narrow terminal cuts the
    end.

    @param movable: the harnesses whose local sessions move to their cloud, one in the background.
    """
    rows = selectable(board, at)
    row = rows[selected] if 0 <= selected < len(rows) else None
    own = CLOUD_ROW_KEYS if row and row.strip and row.strip.where != "local" else ROW_KEYS
    if row and row.strip and row.strip.where == "local" and row.strip.openable and row.strip.harness in movable:
        own = f"{ROW_KEYS} · {MOVE_KEY}"
    board_keys = BOARD_KEYS.replace("n new · ", f"n new · {ADD_KEY} · ") if clouds else BOARD_KEYS
    return f"{own} · {board_keys}"


def ask_line(ask: Ask, width: int) -> str:
    """@returns the line being typed, after its label: its end, where the cursor is, when it's too
    long to show whole."""
    line = f"{ask.label}: {ask.text}_"
    if len(line) < width:
        return line
    typed = ask.text + "_"
    room = max(width // 3, min(len(typed), width - len(ask.label) - 4), 1)
    label = ask.label if len(ask.label) <= width - room - 4 else ask.label[:max(0, width - room - 5)] + "…"
    shown = typed if len(typed) <= room else "…" + typed[-(room - 1):]
    return fit(f"{label}: {shown}", width)


def selectable(board: Board, at: int) -> list[Row]:
    """@returns the rows the selection moves over: the Air Boss, then the tab's."""
    return ([board.air_boss] if board.air_boss else []) + board.tabs[at].rows


def setup_lines(harness: str, setup: CloudSetup, width: int) -> list[Line]:
    """@returns the steps that set a harness's cloud up, the setup script among them as it is."""
    def wrapped(text: str, first: str, rest: str) -> list[Line]:
        return [(fit(line, width), "row") for line in
                textwrap.wrap(text, max(20, width - 1), initial_indent=first, subsequent_indent=rest)]
    step = f"picked: {setup.picked}; p picks another" if setup.picked else f"p runs {setup.pick}"
    return ([(fit(f"{harness}, set up once for Flight Deck", width), "head")]
            + wrapped(setup.why, "  ", "  ")
            + wrapped(f"o opens {setup.add}", "  1. ", "     ")
            + [(fit("       " + line, width), "dim") for line in setup.script.splitlines()]
            + wrapped(step, "  2. ", "     "))


def setup_keys(setup: CloudSetup) -> str:
    """@returns the setup's keys line: Enter starts the session once an environment is picked."""
    return (START_KEY if setup.picked else "") + SETUP_KEYS.format(picker=setup.picker)


def form_lines(form: Form, width: int) -> list[Line]:
    where = f"in {form.project}" if form.project else "outside any project"
    values = {"request": form.text + "_" if form.field_at == 0 else form.text,
              "kind": "task (fd-deliver)" if form.kind == "task" else
                      "chat: Flight Deck's skills aren't in the cloud" if form.harness in form.chat_only else "chat",
              "harness": form.harness or "none installed here",
              "folder": str(form.folder) if form.folder else "no folder: set one in config"}
    lines: list[Line] = [(fit(f"New session {where}", width), "head")]
    for i, name in enumerate(Form.FIELDS):
        label = ">" if name == "request" else name
        arrows = "  ← →" if name != "request" and not (name == "kind" and form.harness in form.chat_only) else ""
        lines.append((fit(f"  {label:<8} {values[name]}{arrows}", width),
                      "row-on" if i == form.field_at else "row"))
    return lines
