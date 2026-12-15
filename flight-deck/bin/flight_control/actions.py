"""What the board does with a session: open it, start a role's, start a new one; and what it keeps
between runs, its pins and the tab last shown."""

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Optional

from session_ops import Outcome, Sessions, Strip

from .deck import Deck, Owner, Project, Row, session_name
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
            try:
                strips += harness.strips() or []
            except Exception as error:  # noqa: BLE001: one harness failing mustn't stop the board
                notes.append(f"{harness.key}: {error}")
        with self.lock:
            self.strips, self.notes = strips, notes
            self.version += 1
        self.listed.set()

    def snapshot(self) -> tuple[list[Strip], list[str], int]:
        with self.lock:
            return list(self.strips), list(self.notes), self.version


class State:
    """What the board keeps between runs, in a file of its own: the pins and the tab last shown."""

    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.pins: set[str] = set(data.get("pins") or [])
        self.tab: str = data.get("tab") or ""

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=self.path.parent, delete=False, encoding="utf-8") as out:
            json.dump({"pins": sorted(self.pins), "tab": self.tab}, out, indent=2)
        os.replace(out.name, self.path)

    def toggle_pin(self, key: str) -> bool:
        """@returns whether the session is pinned now."""
        self.pins ^= {key}
        self.save()
        return key in self.pins


def by_key(harnesses: list[Sessions]) -> dict[str, Sessions]:
    return {harness.key: harness for harness in harnesses}


def open_command(row: Row, harnesses: list[Sessions]) -> tuple[Optional[list[str]], str]:
    """@returns the command that opens a row's session here, or None and why it can't."""
    strip = row.strip
    harness = by_key(harnesses).get(strip.harness) if strip else None
    command = harness.open_command(strip) if harness else None
    if command:
        return command, ""
    if strip and not strip.openable:
        return None, f"{strip.name} runs in a terminal of its own: switch to it there"
    return None, f"{strip.harness if strip else 'its harness'} can't open a session here"


def start_owner(owner: Owner, harnesses: list[Sessions]) -> Outcome:
    """Start a role's session, on its harness, in its folder."""
    harness = by_key(harnesses).get(owner.harness)
    if not harness:
        return Outcome(False, f"{owner.name} runs on {owner.harness}, which isn't installed here")
    if not owner.folder:
        return Outcome(False, f"{owner.name} has no launch_dir in config to start in")
    return harness.start(owner.name, owner.folder, harness.skill_prompt("fd-own", owner.request))


def new_form(deck: Deck, project: Optional[Project], harnesses: list[Sessions], here: Path) -> Form:
    """@returns the form for a new session from a tab: its project's harness and folders first, or
    outside a project, the default harness and the folder the board started in."""
    installed = [harness.key for harness in harnesses]
    wanted = project.harness if project else deck.harness
    order = [wanted] + [key for key in installed if key != wanted] if wanted in installed else installed
    folders = []
    sources = [project] if project else list(deck.projects)
    candidates = [p.folder for p in sources] + [o.folder for p in sources for o in p.owners]
    for candidate in (candidates + [here]) if project else ([here] + candidates):
        if candidate and candidate.is_dir() and candidate not in folders:
            folders.append(candidate)
    return Form(project.short if project else None, order, folders)


def start_new(form: Form, project: Optional[Project], harnesses: list[Sessions]) -> Outcome:
    """Start the session the form describes: a task runs `fd-deliver` on the request."""
    request = " ".join(form.text.split())
    if not request:
        return Outcome(False, "type what the session is for first")
    if not form.harnesses:
        return Outcome(False, "no harness that can start sessions is installed here")
    if not form.folder:
        return Outcome(False, "no folder to start in: set the project's folder in config")
    harness = by_key(harnesses)[form.harness]
    prompt = harness.skill_prompt("fd-deliver", request) if form.kind == "task" else request
    return harness.start(session_name(project, request), form.folder, prompt)
