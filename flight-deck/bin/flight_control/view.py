"""The board as lines of text, each with a style the screen paints: no terminal needed to test it."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from session_ops import NEEDS_YOU

from .deck import Board, Row, Tab

KEYS = "←/→ project · ↑/↓ move · enter open · n new · ctrl+t pin · r refresh · q quit"
FORM_KEYS = "enter start · tab next field · ←/→ change · esc cancel"

Line = tuple[str, str]
"""A line's text, and its style: "title", "tab", "tab-on", "head", "row", "row-on", "alert",
"dim"."""


@dataclass
class Form:
    """A new session, as the user fills it in."""

    project: Optional[str]
    """The tab it's started from, which it belongs to; None from All or Other."""
    harnesses: list[str]
    folders: list[Path]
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
        return self.kinds[self.kind_at]

    @property
    def harness(self) -> str:
        return self.harnesses[self.harness_at] if self.harnesses else ""

    @property
    def folder(self) -> Optional[Path]:
        return self.folders[self.folder_at] if self.folders else None

    def move(self, step: int) -> None:
        """Change the value of the field with the cursor, `step` choices on."""
        name = self.FIELDS[self.field_at]
        if name == "request":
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
        where = f"{strip.harness} · local"
        status = strip.status.upper() if strip.status == NEEDS_YOU else strip.status
        said = strip.asks or ("" if strip.openable else "in a terminal of its own")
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
           message: str = "", form: Optional[Form] = None) -> list[Line]:
    """@returns the screen's lines, at most `height`, each fitted to `width`.

    @param at: the tab shown.
    @param selected: the selected row: 0 is the Air Boss when there is one, then the tab's rows.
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
    footer.append((fit(FORM_KEYS if form else KEYS, width), "dim"))
    room = height - len(lines) - len(footer)
    if form:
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


def selectable(board: Board, at: int) -> list[Row]:
    """@returns the rows the selection moves over: the Air Boss, then the tab's."""
    return ([board.air_boss] if board.air_boss else []) + board.tabs[at].rows


def form_lines(form: Form, width: int) -> list[Line]:
    where = f"in {form.project}" if form.project else "outside any project"
    values = {"request": form.text + "_" if form.field_at == 0 else form.text,
              "kind": "task (fd-deliver)" if form.kind == "task" else "chat",
              "harness": f"{form.harness} · local" if form.harness else "none installed here",
              "folder": str(form.folder) if form.folder else "no folder: set one in config"}
    lines: list[Line] = [(fit(f"New session {where}", width), "head")]
    for i, name in enumerate(Form.FIELDS):
        label = ">" if name == "request" else name
        arrows = "  ← →" if name != "request" else ""
        lines.append((fit(f"  {label:<8} {values[name]}{arrows}", width),
                      "row-on" if i == form.field_at else "row"))
    return lines
