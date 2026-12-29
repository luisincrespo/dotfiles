"""What the board shows: the deck as config describes it, and every session placed on it.

A session belongs to a project when it holds one of the project's roles, or its name starts with
the project's short name (`session_name_prefixes`), as `fd-deliver` names its sessions; else to
Other. The Air Boss belongs to no project: the board shows it above them all.
"""

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from session_ops import DONE, IDLE, NEEDS_YOU, WORKING, Strip

DEFAULT_HARNESS = "claude"
"""Where a session starts when config names no harness for it."""

DONE_SHOWN_FOR = 2 * 24 * 3600
"""How long a finished session stays on the board, in seconds, unless it's pinned."""

CLOUD_SHOWN_FOR = 7 * 24 * 3600
"""How long a cloud session stays on the board after it started, in seconds, unless it's pinned:
the board can't tell when one finishes."""

GROUPS = ((NEEDS_YOU, "Needs you"), (WORKING, "Working"), (IDLE, "Idle"), (DONE, "Done"))

CLOUD = "In the cloud"
"""The section for sessions running in the cloud, after the groups: the board can't tell what
they're doing."""

ALL, OTHER = "All", "Other"

NAME_WORDS, NAME_LENGTH = 4, 24
"""How much of its request a new session's name takes: at most these words, and characters."""


@dataclass(frozen=True)
class Owner:
    """A standing role, which `fd-own` runs in a session of its own."""

    name: str
    """Its session's name."""
    request: str
    """What `fd-own` takes to run it: the project's short name and the role, or "flight-deck"."""
    folder: Optional[Path]
    """Where its session starts (`launch_dir`)."""
    harness: str
    """Where its session starts: its own `harness`, else its project's, else the default."""


@dataclass(frozen=True)
class Project:
    key: str
    """As config keys it: '<tracker>:<project id>'."""
    short: str
    """Its short name, which names its tab and starts its sessions' names."""
    owners: tuple[Owner, ...]
    harness: str
    folder: Optional[Path]
    """Where its new sessions start, from `flight_control.projects`."""


@dataclass(frozen=True)
class Deck:
    air_boss: Optional[Owner]
    projects: tuple[Project, ...]
    harness: str
    """The default harness, `flight_control.harness`."""


@dataclass(frozen=True)
class Row:
    key: str
    """What a pin and the selection hold on to: "<harness>:<id>", "<harness>-cloud:<id>" for one in
    the cloud, or "owner:<name>" for an owner
    with no session."""
    strip: Optional[Strip]
    owner: Optional[Owner] = None
    project: Optional[Project] = None


@dataclass(frozen=True)
class Section:
    title: str
    rows: tuple[Row, ...]


@dataclass(frozen=True)
class Tab:
    name: str
    project: Optional[Project]
    sections: tuple[Section, ...]
    waiting: int
    """How many of its sessions need the user."""

    @property
    def rows(self) -> list[Row]:
        return [row for section in self.sections for row in section.rows]


@dataclass(frozen=True)
class Board:
    air_boss: Optional[Row]
    tabs: tuple[Tab, ...]


def read_deck(config: dict, air_boss_folder: Path) -> Deck:
    """@returns the deck local config describes.

    @param air_boss_folder: where the Air Boss starts when config names no `launch_dir`.
    """
    control = table(config.get("flight_control"))
    default = control.get("harness") or DEFAULT_HARNESS
    boss = table(config.get("flight_deck")).get("air_boss")
    air_boss = Owner(boss.get("name") or "air-boss", "flight-deck",
                     folder_of(boss.get("launch_dir")) or air_boss_folder,
                     boss.get("harness") or default) if isinstance(boss, dict) else None
    settings = table(control.get("projects"))
    projects = []
    for key, short in table(config.get("session_name_prefixes")).items():
        if not isinstance(short, str) or not short:
            continue
        own = table(settings.get(key))
        harness = own.get("harness") or default
        roles = table(table(config.get("project_roles")).get(key))
        owners = sorted(((role, entry) for role, entry in roles.items() if isinstance(entry, dict)),
                        key=lambda pair: pair[0] != "lead")
        projects.append(Project(key, short, tuple(
            # `flight-deck start` names a role without a name by its key: the same here, or neither
            # would see the session the other started.
            Owner(entry.get("name") or role, short if role == "lead" else f"{short} {role}",
                  folder_of(entry.get("launch_dir")), entry.get("harness") or harness)
            for role, entry in owners), harness, folder_of(own.get("folder"))))
    return Deck(air_boss, tuple(projects), default)


def table(value: object) -> dict:
    """@returns a config value that should be an object, or {} when it isn't one."""
    return value if isinstance(value, dict) else {}


def folder_of(value: object) -> Optional[Path]:
    """@returns the folder a config value names, or None when it names none. A `~name` for nobody
    here stays as it is, a folder that isn't there."""
    return Path(os.path.expanduser(value)) if isinstance(value, str) and value else None


def place(strip: Strip, deck: Deck) -> tuple[Optional[Project], Optional[Owner]]:
    """@returns the project a session belongs to, and the role it holds there, if any: roles run
    on this machine."""
    for project in deck.projects:
        for owner in project.owners:
            if strip.name == owner.name and strip.where == "local":
                return project, owner
    named = [project for project in deck.projects if strip.name.startswith(f"{project.short}-")]
    # One short name can start another's, as "web" does "web-admin": the longest is the session's.
    return max(named, key=lambda project: len(project.short), default=None), None


def build_board(deck: Deck, strips: list[Strip], pins: set[str], now: float) -> Board:
    """@returns the board: the Air Boss, then a tab for all sessions, one per project, and Other.

    In a project's tab its owners come first, each with its most current session or none, then the
    pinned sessions, then the rest by what they're doing, the most recently changed first, then
    those in the cloud. A finished session leaves the board after `DONE_SHOWN_FOR`, and one in the
    cloud `CLOUD_SHOWN_FOR` after it started, unless it's pinned.
    """
    boss = deck.air_boss
    boss_strips = [strip for strip in strips if boss and strip.name == boss.name and strip.where == "local"]
    rest = [strip for strip in strips if strip not in boss_strips]
    air_boss = row_for(boss, current(boss_strips)) if boss else None
    placed = {strip: place(strip, deck) for strip in rest}
    tabs = [tab(ALL, None, (), [Row(key_of(s), s, placed[s][1], placed[s][0]) for s in rest], pins, now)]
    for project in deck.projects:
        mine = [strip for strip in rest if placed[strip][0] == project]
        owners = []
        for owner in project.owners:
            held = current([strip for strip in mine if strip.name == owner.name and strip.where == "local"])
            owners.append(row_for(owner, held, project))
            mine = [strip for strip in mine if strip is not held]
        tabs.append(tab(project.short, project, tuple(owners),
                        [Row(key_of(s), s, placed[s][1], project) for s in mine], pins, now))
    tabs.append(tab(OTHER, None, (), [Row(key_of(s), s) for s in rest if placed[s][0] is None], pins, now))
    return Board(air_boss, tuple(tabs))


def tab(name: str, project: Optional[Project], owners: tuple[Row, ...], rows: list[Row],
        pins: set[str], now: float) -> Tab:
    rows = sorted(rows, key=lambda row: -(row.strip.updated or now))
    shown = [row for row in rows if row.key in pins or now - (row.strip.updated or now) < (
        CLOUD_SHOWN_FOR if row.strip.where != "local" else DONE_SHOWN_FOR if row.strip.status == DONE
        else float("inf"))]
    sections = [Section("Owners", owners)] if owners else []
    sections.append(Section("Pinned", tuple(row for row in shown if row.key in pins)))
    unpinned = [row for row in shown if row.key not in pins]
    for status, title in GROUPS:
        sections.append(Section(title, tuple(row for row in unpinned
                                             if row.strip.where == "local" and row.strip.status == status)))
    sections.append(Section(CLOUD, tuple(row for row in unpinned if row.strip.where != "local")))
    waiting = sum(1 for row in list(owners) + shown if row.strip and row.strip.status == NEEDS_YOU)
    return Tab(name, project, tuple(section for section in sections if section.rows), waiting)


def row_for(owner: Owner, strip: Optional[Strip], project: Optional[Project] = None) -> Row:
    return Row(key_of(strip) if strip else f"owner:{owner.name}", strip, owner, project)


def key_of(strip: Strip) -> str:
    return f"{strip.harness}:{strip.id}" if strip.where == "local" else f"{strip.harness}-{strip.where}:{strip.id}"


def current(strips: list[Strip]) -> Optional[Strip]:
    """@returns the session that best stands for a role: an unfinished one first, then the most
    recently changed."""
    return max(strips, key=lambda s: (s.status != DONE, s.updated or 0), default=None)


def session_name(project: Optional[Project], request: str) -> str:
    """@returns a new session's name: the project's short name, then the request's first words."""
    slug = ""
    plain = unicodedata.normalize("NFKD", request).encode("ascii", "ignore").decode().lower()
    for word in re.findall(r"[a-z0-9]+", plain)[:NAME_WORDS]:
        if slug and len(slug) + len(word) + 1 > NAME_LENGTH:
            break
        slug = f"{slug}-{word}" if slug else word[:NAME_LENGTH]
    slug = slug or "session"
    return f"{project.short}-{slug}" if project else slug
