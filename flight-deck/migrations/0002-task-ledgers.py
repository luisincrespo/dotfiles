"""Task ledgers moved to ~/.agents/local/state/tasks/, so a task can be resumed from any session.

fd-deliver kept each task's ledger in ~/.claude/cache/deliver/, a cache folder that shared state
never carried, so a task could only be picked up on the machine that started it. Ledgers now live
in ~/.agents/local/state/tasks/, named without the `task-` prefix, and travel with the rest of the
shared state when you chose a backend (the fd-shared-state skill). One session at a time holds a
task, and a session another took it from stands down at its next check.

On this machine it:
- moves each ledger from ~/.claude/cache/deliver/task-<name>.json to
  ~/.agents/local/state/tasks/<name>.json; the PR watch files and the checkout locks stay put;
- points your project skills, and the resume notes of sessions paused for the day, at the new place.

What it can't do: a session already running an fd-deliver task keeps writing its ledger to the old
place until it's told, so it names each one. With a backend, your next push shares the ledgers:
they hold your tasks' requirements, plans and links, so share them only with a store you'd trust
with the work itself.
"""

import json
import os
import re
import shutil
from pathlib import Path

OLD = re.compile(r"~/\.claude/cache/deliver/task-")
NEW = "~/.agents/local/state/tasks/"


def point_at_new_place(text: str) -> str:
    """@returns the text with every ledger path under the old folder moved to the new one."""
    return OLD.sub(NEW, text)


def plan(ctx) -> list:
    """@returns the steps that move this machine's ledgers where shared state can carry them."""
    old_folder = ctx.home / ".claude" / "cache" / "deliver"
    new_folder = ctx.local / "state" / "tasks"
    ledgers = sorted(old_folder.glob("task-*.json")) if old_folder.is_dir() else []
    steps = []
    for old in ledgers:
        new = new_folder / old.name[len("task-"):]
        if new.exists() and new.read_bytes() != old.read_bytes():
            return [ctx.ask(f"{ctx.shown(old)} and {ctx.shown(new)} are both there and differ: keep "
                            "the one that's current, delete the other, then run `flight-deck migrate`")]
        steps.append(ctx.auto(f"moved {ctx.shown(old)} to {ctx.shown(new)}",
                              lambda o=old, n=new: move(o, n)))
    project_skills = ctx.local / "skills"
    if project_skills.is_dir():
        for path in sorted(project_skills.rglob("*.md")):
            steps += ctx.rewrite(path, point_at_new_place, "the ledger folder it names")
    if not steps:
        return []
    for note in ctx.paused_sessions().values():
        steps += ctx.rewrite(note, point_at_new_place, "a paused session's resume note")
    return steps + told(ctx, ledgers)


def move(old: Path, new: Path) -> None:
    new.parent.mkdir(parents=True, exist_ok=True)
    if new.exists():  # the same bytes, as `plan` checked: an earlier run copied it
        old.unlink()
    else:
        shutil.move(old, new)


def told(ctx, ledgers: list[Path]) -> list:
    """Say which running sessions still write to the old place, and what now travels."""
    steps = []
    holders = set()
    for path in ledgers:
        try:
            session = json.loads(path.read_text(encoding="utf-8")).get("session") or {}
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(session, dict) and session.get("name"):
            holders.add(session["name"])
    running = holders & ctx.running_sessions()
    if running:
        steps.append(ctx.tell(
            f"these sessions run fd-deliver tasks and still write their ledgers to "
            f"~/.claude/cache/deliver/: {', '.join(sorted(running))}. Tell each its ledger is now "
            f"in {NEW}, named without `task-`; or stop them and resume each task with "
            "`/fd-deliver <ledger name> --resume` (`flight-deck tasks` lists them)"))
    if ctx.private is not None:
        mentions = [p.relative_to(ctx.private).as_posix() for p in sorted(ctx.private.rglob("*.md"))
                    if ".git" not in p.relative_to(ctx.private).parts and _names_old(p)]
        if mentions:
            steps.append(ctx.tell(f"your companion names the old ledger folder in "
                                  f"{', '.join(mentions)}: point it at {NEW}"))
    if _backend(ctx) != "none":
        steps.append(ctx.tell("your shared state carries task ledgers from your next push on: "
                              "they hold your tasks' requirements, plans and links, so check your "
                              "backend is one you'd trust with the work itself"))
    return steps


def _names_old(path: Path) -> bool:
    try:
        return bool(OLD.search(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError):
        return False


def _backend(ctx) -> str:
    """@returns the shared state backend's spec as the user named it, or `none`: read the way
    fd-shared-state's `state.py` reads it."""
    spec = os.environ.get("AGENTS_STATE", "").strip()
    if not spec:
        try:
            spec = (ctx.local.parent / "state-backend").read_text(encoding="utf-8").strip().splitlines()[0]
        except (OSError, IndexError):
            spec = ""
    return spec or "none"
