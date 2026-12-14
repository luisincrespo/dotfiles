#!/usr/bin/env python3
"""Find, hold and list the tasks fd-deliver runs, each kept in one ledger file.

A task's ledger lives in `~/.agents/local/state/tasks/`, which the shared state carries to the
user's other machines and cloud sessions when they chose a backend (the `fd-shared-state` skill),
so any session that reaches it can resume the task. One session at a time holds it, named in the
ledger's `session`; every turn of the task starts by checking that it still does, so a session
that another took the task from stands down instead of driving it too.

Usage:
    ledger.py where                     print the ledger folder
    ledger.py hold <ledger> [--take] [--session <id>] [--harness <name>] [--name <name>]
                                        check this session holds the task, taking it when nobody
                                        does, or from whoever does with --take
    ledger.py push <ledger> [-m <text>] push the shared state, the ledger's change with it
    ledger.py list [--all] [--project <url>] [--json]
                                        the open tasks (--all: finished ones too), each with who
                                        holds it and how to resume it
    ledger.py unit <ledger> <unit> <status> [--pr <number>] [--branch <branch>] [--branch-left]
                                        move a unit, named by its id or branch, to a status,
                                        recording its PR and branch; --branch-left marks a merged
                                        unit's branch as left for the last unit's cleanup to delete
    ledger.py landed <ledger>           whether this is the end of the task's merges: no unit in
                                        flight, and at least one merged
    ledger.py close <ledger>            finish the task: `phase` done, and the ledger deleted
                                        unless something still keeps it open

`<ledger>` names a file in the ledger folder, with or without `.json` (a path to it works too, and
nothing outside it does). A task begun before ledgers moved there has its ledger moved in from
`~/.claude/cache/deliver/` the first time it's asked for.
`--session` defaults to `CLAUDE_CODE_SESSION_ID` and `--harness` then to `claude-code`; any other
harness passes its own session id, or the session's name where it has none.

Every command but `where` and `push` pulls the shared state first. `hold` and `close` push what
they changed, since a session may end before its turn's `push` (a closed ledger left in the shared
copy would come back as an open task); `unit` leaves that to the turn's `push`. A backend that
can't be reached stops none but `push`: they say so and go on with this machine's copy, and `list`
does that on a conflict too.

Exit codes: 4 when a command can't run (the ledger can't be read, or a name or argument is wrong),
2 when the shared state conflicts, and else
    hold    0 this session holds the task, 3 another does (who, where, and when it was last seen)
    push    0 shared, or there's no backend; 1 the backend couldn't be reached (this machine only)
    unit    0 moved, or already there; 1 a move a unit can't make (why printed)
    landed  0 yes; 1 no (the units in flight printed, or that none merged)
    close   0 done (deleted, or kept and for what); 1 a unit is still in flight, nothing changed
"""

import argparse
import fcntl
import functools
import json
import os
import re
import secrets
import shutil
import socket
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

sys.dont_write_bytecode = True

BEAT = timedelta(hours=1)
"""How often a holder refreshes `seen`: on its first check of the task after this long."""

QUIET = timedelta(hours=3)
"""How long since a holder was last seen before it counts as gone quiet, which a live holder
refreshing every BEAT never reaches."""

HELD_ELSEWHERE = 3
"""`hold`'s exit code when another session holds the task."""

CANT_RUN = 4
"""The exit code of a command that can't run: the ledger can't be read, or a name is wrong."""

MOVES = {
    "pending": {"executing", "open", "merged", "closed", "dropped"},
    "executing": {"open", "merged", "closed", "dropped"},
    "open": {"merged", "closed", "dropped"},
    "closed": {"executing", "open", "merged", "dropped"},
    "merged": set(),
    "dropped": set(),
}
"""Where a unit's status can go from each one: built, opened as a PR, then merged or closed. A
merge is the platform's fact, so it's recorded from wherever the unit was left. A closed PR is still
in flight until the user says what becomes of its work: reworked or reopened, or `dropped`, which is
their call alone. Merged and dropped are final. A status this doesn't know (an older ledger's) can
still be settled: merged or dropped."""

SETTLED = {"merged", "dropped"}
"""The statuses of a unit no longer in flight. A closed unit isn't one: it waits on the user."""

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
"""A session id in UUID form, which a report shortens."""


def local_dir() -> Path:
    """@returns the folder the skills keep state in: `AGENTS_LOCAL`, else `~/.agents/local`."""
    return Path(os.environ.get("AGENTS_LOCAL") or Path.home() / ".agents" / "local")


def folder() -> Path:
    """@returns the ledger folder, the part of the shared state that holds tasks."""
    return local_dir() / "state" / "tasks"


def old_folder() -> Path:
    """@returns where ledgers lived before they moved into the shared state (migration 0002)."""
    return Path.home() / ".claude" / "cache" / "deliver"


def resolve(name: str) -> Path:
    """@returns the ledger `name` names, always in the ledger folder: a name never reaches a file
    elsewhere, nor one in the current folder. A ledger still in the old folder (a machine that
    hasn't run migration 0002, or a session that wrote it there since) is moved in first.

    @raises ValueError: when `name` names no file in the ledger folder.
    """
    given = Path(name).expanduser()
    if given.parent != Path(".") and given.resolve().parent != folder().resolve():
        raise ValueError(f"{name} isn't in the ledger folder {folder()}: pass the ledger's name")
    file = given.name if given.name.endswith(".json") else f"{given.name}.json"
    if file.startswith("."):
        raise ValueError(f"{name} isn't a ledger's name")
    path = folder() / file
    old = old_folder() / f"task-{file}"
    if not path.exists() and old.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old), str(path))
    return path


def machine() -> str:
    """@returns this machine's name, as a holder's `machine` records it for people to read."""
    return socket.gethostname().split(".")[0]


def machine_id() -> str:
    """@returns this machine's id, made up the first time and kept in the local folder, outside the
    shared state: unlike its name, which cloud containers share, no other machine or container has it."""
    return machine_id_in(local_dir())


@functools.lru_cache(maxsize=None)
def machine_id_in(local: Path) -> str:
    """@returns the machine id kept in a local folder, read once a process."""
    path = local / "machine-id"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        made = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        for _ in range(20):  # another process made it a moment ago and may not have written it yet
            known = path.read_text(encoding="utf-8").strip()
            if known:
                return known
            time.sleep(0.05)
        raise ValueError(f"{path} is empty: delete it, and the next command makes it again")
    known = secrets.token_hex(8)
    with os.fdopen(made, "w", encoding="utf-8") as file:
        file.write(known + "\n")
    return known


def here(session: dict) -> bool:
    """@returns whether a holder's session runs on this machine."""
    return bool(session.get("machine_id")) and session.get("machine_id") == machine_id()


def now() -> datetime:
    """@returns the time now, in UTC."""
    return datetime.now(timezone.utc)


def stamp(at: datetime) -> str:
    """@returns a time as the ledger records it: ISO 8601, to the second."""
    return at.isoformat(timespec="seconds")


def parse_time(text: object) -> Optional[datetime]:
    """@returns a recorded time, read as UTC when it names no zone; None when it isn't one."""
    try:
        at = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def ago(delta: timedelta) -> str:
    """@returns a duration the way a report shows it: `12m`, `5h`, `2d`."""
    minutes = max(int(delta.total_seconds() // 60), 0)
    if minutes < 60:
        return f"{minutes}m"
    if minutes < 48 * 60:
        return f"{minutes // 60}h"
    return f"{minutes // (24 * 60)}d"


def read(path: Path) -> dict:
    """@raises ValueError: when the ledger is missing or isn't a JSON object."""
    try:
        ledger = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"can't read the ledger {path}: {error}") from error
    if not isinstance(ledger, dict):
        raise ValueError(f"{path} isn't a ledger: not a JSON object")
    return ledger


def write(path: Path, ledger: dict) -> None:
    """Replace the ledger in one step, so a reader never sees half of it. The draft is written
    outside the ledger folder, so the shared state never picks it up, under a name of its own, so
    two writers never share one."""
    spare_dir = local_dir() / "state"
    spare_dir.mkdir(parents=True, exist_ok=True)
    handle, spare = tempfile.mkstemp(prefix=".ledger-", suffix=".tmp", dir=spare_dir)
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(json.dumps(ledger, indent=2) + "\n")
    os.chmod(spare, 0o644)
    os.replace(spare, path)


@contextmanager
def changing() -> Iterator[None]:
    """Hold this machine's lock on its shared state while a ledger is read, changed and written:
    two sessions here checking a task at once can't both take it, and a pull can't merge another
    machine's change into the ledger halfway through. It's the lock `fd-shared-state` takes around
    each pull and push; closing the file releases it."""
    lock = local_dir().parent / "state.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


def holder(ledger: dict) -> Optional[dict]:
    """@returns the session holding the task, or None when nobody has taken it."""
    session = ledger.get("session")
    return session if isinstance(session, dict) and session.get("id") else None


def last_seen(ledger: dict, path: Path) -> datetime:
    """@returns when the holder last checked the task; for a ledger from before `seen`, its file's
    last change."""
    session = holder(ledger) or {}
    return parse_time(session.get("seen")) or datetime.fromtimestamp(path.stat().st_mtime,
                                                                     timezone.utc)


def short_id(session_id: object) -> str:
    """@returns a session id as a report shows it: a UUID's first eight characters, else whole."""
    text = str(session_id)
    return text[:8] if _UUID.fullmatch(text) else text


def describe(session: dict, seen: datetime, at: datetime) -> str:
    """@returns who holds a task, where, and when it was last seen, in a line."""
    name, sid = session.get("name"), short_id(session.get("id"))
    details = [d for d in (session.get("harness"), f"session {sid}" if name else None) if d]
    who = (name or f"session {sid}") + (f" ({', '.join(details)})" if details else "")
    place = "this machine" if here(session) else (session.get("machine") or "a machine it didn't name")
    when = "seen just now" if at - seen < timedelta(minutes=1) else f"last seen {ago(at - seen)} ago"
    quiet = ": gone quiet" if at - seen > QUIET else ""
    return f"{who} on {place}, {when}{quiet}"


def shared_state():
    """@returns the `fd-shared-state` skill's module, beside this skill's folder; None where it's absent."""
    beside = Path(__file__).resolve().parent.parent / "fd-shared-state"
    if not (beside / "state.py").is_file():
        return None
    if str(beside) not in sys.path:
        sys.path.insert(0, str(beside))
    import state
    return state


class Conflict(Exception):
    """Both sides of the shared state changed one file; the user decides which wins."""


def sync(verb: str, message: Optional[str] = None) -> Optional[str]:
    """Pull the shared state, or push it, when the user chose a backend and the ledgers are in it.

    @param verb: `pull` or `push`.
    @param message: what changed, for the backend's history.
    @returns None when done or not needed, else why the backend couldn't be reached.
    @raises Conflict: when both sides changed one file.
    """
    state = shared_state()
    if state is None or not state.configured():
        return None
    try:
        state.pull() if verb == "pull" else state.push(message)
    except state.Conflict as error:
        raise Conflict(str(error)) from error
    except state.StateError as error:
        return str(error)
    return None


@changing()
def hold(path: Path, session_id: str, harness: Optional[str], name: Optional[str],
         take: bool) -> tuple[int, str, bool]:
    """Check this session holds the task, taking it when free, or from its holder with `take`.

    A holder refreshes `seen` at most every BEAT, so a session checking each turn doesn't write the
    ledger, and push it, each time. A `session` from before holds were checked (no `since` nor
    `seen`) is free: whatever id it recorded, it may be the very session now checking.

    @returns the exit code, what to say, and whether the ledger was written.
    """
    at = now()
    ledger = read(path)
    current = holder(ledger)
    if current and not (current.get("since") or current.get("seen")):
        name, current = name or current.get("name"), None
    mine = bool(current) and current.get("id") == session_id
    before = last_seen(ledger, path) if current else None
    if current and not mine and not take:
        return HELD_ELSEWHERE, "held by " + describe(current, before, at), False
    session = dict(current) if mine else {"id": session_id, "since": stamp(at)}
    session.update({key: value for key, value in (("harness", harness), ("name", name),
                                                  ("machine", machine()),
                                                  ("machine_id", machine_id())) if value})
    seen = parse_time(session.get("seen"))
    if mine and session == current and seen and at - seen < BEAT:
        return 0, "held by this session", False
    session["seen"] = stamp(at)
    ledger["session"] = session
    write(path, ledger)
    if mine:
        return 0, "held by this session", True
    if current:
        return 0, "took it over from " + describe(current, before, at), True
    return 0, "took it: nobody held it", True


def units(ledger: dict) -> list[dict]:
    """@returns a ledger's units, skipping any entry that isn't one."""
    found = ledger.get("units")
    return [u for u in found if isinstance(u, dict)] if isinstance(found, list) else []


def find_unit(ledger: dict, name: str, pr: Optional[int]) -> Optional[dict]:
    """@returns the unit `name` names, by its id or its branch, else the one whose PR is `pr`: a unit
    of a task from before units recorded their branch has only its PR to go by."""
    found = next((u for u in units(ledger) if name in (str(u.get("id")), u.get("branch"))), None)
    if found is None and pr is not None:
        found = next((u for u in units(ledger) if u.get("pr_number") == pr), None)
    return found


@changing()
def move_unit(path: Path, name: str, status: str, pr: Optional[int],
              branch: Optional[str] = None, branch_left: bool = False) -> tuple[int, str]:
    """Move a unit to `status`, as `MOVES` allows, recording its PR and branch when given.

    @param name: the unit's id, or its branch.
    @param branch_left: mark the unit `branch_left`, its merged branch still checked out in a kept
        worktree, for the last unit's cleanup to delete. Only a merged unit takes it, since that
        cleanup deletes the branch without checking it again.
    @returns the exit code, and what to say.
    """
    ledger = read(path)
    unit = find_unit(ledger, name, pr)
    if unit is None:
        return 1, f"{path.stem} has no unit {name}" + (f" nor one for PR {pr}" if pr is not None else "")
    label, was = f"unit {unit.get('id')}", unit.get("status") or "pending"
    if branch is not None and unit.get("branch") not in (None, branch):
        return 1, f"{label}'s branch is {unit['branch']}, not {branch}"
    number = unit.get("pr_number")
    if pr is not None and number not in (None, pr) and was not in ("pending", "executing", "closed"):
        return 1, f"{label} is PR {number}, not {pr}"
    if status in ("open", "merged") and pr is None and number is None:
        return 1, f"{label} has no PR to be {status}: pass --pr"
    if branch_left and status != "merged":
        return 1, f"{label} would be {status}: only a merged unit's branch is left for the last cleanup"
    if status == was and (pr is None or pr == number) and branch in (None, unit.get("branch")) \
            and (not branch_left or unit.get("branch_left")):
        return 0, f"{label} is already {status}"
    if status != was and status not in MOVES.get(was, SETTLED):
        return 1, f"{label} can't go from {was} to {status}"
    unit["status"] = status
    if pr is not None:
        unit["pr_number"] = pr
    if branch is not None:
        unit["branch"] = branch
    if branch_left:
        unit["branch_left"] = True
    write(path, ledger)
    return 0, (f"{label}: {was} -> {status}" + (f" (PR {pr})" if pr is not None and pr != number else "")
               + ("; its branch is left for the last unit's cleanup" if branch_left else ""))


def in_flight(ledger: dict) -> list[str]:
    """@returns each unit not yet merged or dropped, as `unit <id> (<status>)`."""
    return [f"unit {u.get('id')} ({u.get('status') or 'pending'})" for u in units(ledger)
            if u.get("status") not in SETTLED]


def landed(ledger: dict) -> tuple[int, str]:
    """Whether the task's merges are over: the moment its last-unit steps run (moving the ticket to
    Done, raising follow-ups, removing the worktree).

    @returns 0 and why when no unit is in flight and at least one merged, else 1 and why not.
    """
    if not units(ledger):
        return 1, "it has no units"
    left = in_flight(ledger)
    if left:
        return 1, "still in flight: " + ", ".join(left)
    if not any(u.get("status") == "merged" for u in units(ledger)):
        return 1, "every unit dropped and none merged: ask the user what becomes of the task"
    return 0, "every unit merged or dropped"


def waiting(ledger: dict) -> list[str]:
    """@returns what a task marked done still has to do, each as `unit 2's merge`: a unit not yet
    merged or dropped (`a decision on unit 3's closed PR`, for one whose PR closed), or what
    `keeping_open` names. Empty for one not marked done, which is under way."""
    if ledger.get("phase") != "done":
        return []
    left = [f"a decision on unit {u.get('id')}'s closed PR" if u.get("status") == "closed"
            else f"unit {u.get('id')}'s merge" for u in units(ledger) if u.get("status") not in SETTLED]
    return left + keeping_open(ledger)


def finished(ledger: dict) -> bool:
    """@returns whether a task is over: marked done, with nothing it still `waiting` for. A task
    marked done that still waits for something counts as open."""
    return ledger.get("phase") == "done" and not waiting(ledger)


def keeping_open(ledger: dict) -> list[str]:
    """@returns what still needs the ledger once its units are settled, each as what's left to do
    (`unit 1's staging verification`): a staging verification without a pass, a production check
    without a result, or an item carried over from another task, unless it names the ticket it went
    to (`tracked_in`). Follow-ups never keep it: `fd-post-merge-cleanup` Step 6 routes each one
    out."""
    reasons = []
    for unit in units(ledger):
        label = f"unit {unit.get('id')}"
        verified = unit.get("staging_verified")
        if unit.get("needs_staging_verification") and not (
                isinstance(verified, dict) and verified.get("result") == "pass"):
            reasons.append(f"{label}'s staging verification")
        checks = unit.get("prod_checks")
        unrecorded = [c for c in checks if not (isinstance(c, dict) and c.get("result"))] \
            if isinstance(checks, list) else []
        if unrecorded:
            reasons.append(f"{label}'s production check" if len(unrecorded) == 1
                           else f"{label}'s {len(unrecorded)} production checks")
    carried = ledger.get("carried_over")
    if isinstance(carried, list):
        carried = [item for item in carried if not (isinstance(item, dict) and item.get("tracked_in"))]
    if isinstance(carried, list) and carried:
        reasons.append("an item carried over from another task" if len(carried) == 1
                       else f"{len(carried)} items carried over from other tasks")
    return reasons


@changing()
def close(path: Path) -> tuple[int, str]:
    """Finish the task: set `phase` to `done`, then delete the ledger unless `keeping_open` names
    something. Run again once that's done, and it deletes it then.

    @returns the exit code, and what to say.
    """
    ledger = read(path)
    left = in_flight(ledger)
    if left:
        return 1, "not finished, still in flight: " + ", ".join(left)
    reasons = keeping_open(ledger)
    if reasons:
        if ledger.get("phase") != "done":
            ledger["phase"] = "done"
            write(path, ledger)
        return 0, "done, and kept for: " + "; ".join(reasons)
    path.unlink()
    return 0, "done, and deleted: nothing keeps it open"


def resume_command(path: Path) -> str:
    """@returns the command that resumes a task, as a listing shows it."""
    return f"/fd-deliver {path.stem} --resume"


def project_url(ledger: dict) -> Optional[str]:
    """@returns the task's project page, when it has one."""
    project = ledger.get("project_ref")
    return project.get("url") if isinstance(project, dict) else None


def summary(path: Path, ledger: dict, at: datetime) -> dict:
    """@returns what a listing shows of one task."""
    session = holder(ledger)
    seen = last_seen(ledger, path) if session else None
    return {
        "ledger": path.stem,
        "repo": ledger.get("repo"),
        "phase": ledger.get("phase"),
        "done": finished(ledger),
        "waiting": waiting(ledger),
        "project": project_url(ledger),
        "paused": ledger.get("paused"),
        "units": [f"{u.get('id')} ({u.get('status')}" + (f" #{u['pr_number']}" if u.get("pr_number") else "")
                  + ")" for u in units(ledger)],
        "session": session,
        "holder": describe(session, seen, at) if session else None,
        "here": bool(session) and here(session),
        "quiet": seen is None or at - seen > QUIET,  # nobody holds it, or its holder went quiet
        "resume": resume_command(path),
    }


def tasks(include_done: bool = False, project: Optional[str] = None) -> tuple[list[dict], list[str]]:
    """Read every ledger in the folder.

    @param include_done: whether finished tasks (`finished`) are listed too.
    @param project: only tasks for this project page, matched on `project_ref.url`.
    @returns each task's summary, oldest change first, and a note for each file that couldn't be read.
    """
    at, found, notes = now(), [], []
    if not folder().is_dir():
        return found, notes
    dated = []
    for path in folder().glob("*.json"):
        try:
            dated.append((path.stat().st_mtime, path))
        except OSError:
            continue  # closed since the folder was read
    for _, path in sorted(dated):
        try:
            ledger = read(path)
            if not include_done and finished(ledger):
                continue
            if project and project_url(ledger) != project:
                continue
            found.append(summary(path, ledger, at))
        except (ValueError, OSError) as error:
            notes.append(str(error))
        except (TypeError, AttributeError) as error:  # a ledger of the wrong shape
            notes.append(f"{path} isn't a ledger it can read: {error}")
    return found, notes


def shown(path: Path) -> str:
    """@returns a path as a report shows it: from `~` when it's under the home folder."""
    try:
        return f"~/{path.relative_to(Path.home())}"
    except ValueError:
        return str(path)


def headline(task: dict) -> str:
    """@returns a task's first line in a listing: its name, phase and units."""
    return (f"{task['ledger']} ({task['phase'] or 'no phase yet'})"
            + (f", units {', '.join(task['units'])}" if task["units"] else ""))


def show(found: list[dict]) -> str:
    """@returns the tasks as `flight-deck tasks` prints them: the open ones with who holds each and
    how to resume it, then any finished ones on a line each."""
    where = shown(folder())
    open_tasks = [task for task in found if not task["done"]]
    done = [task for task in found if task["done"]]
    lines = [f"Open tasks ({len(open_tasks)}), in {where}:" if open_tasks else f"No open tasks in {where}."]
    for task in open_tasks:
        lines.append(f"  {headline(task)}")
        if task["waiting"]:
            lines.append(f"    still to do: {'; '.join(task['waiting'])}")
        if task["paused"]:
            lines.append(f"    paused: {task['paused']}")
        lines.append(f"    held by {task['holder'] or 'nobody'}")
        lines.append(f"    resume: {task['resume']}" + (f", in a checkout of {task['repo']}"
                                                         if task["repo"] else ""))
    if done:
        lines.append(f"Done tasks ({len(done)}):")
        lines += [f"  {headline(task)}" for task in done]
    return "\n".join(lines)


class Parser(argparse.ArgumentParser):
    """Arguments it can't parse exit CANT_RUN, not argparse's 2, which here means a conflict."""

    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)
        self.exit(CANT_RUN, f"{self.prog}: error: {message}\n")


def main(argv: list[str]) -> int:
    parser = Parser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("where")
    hold_ = commands.add_parser("hold")
    hold_.add_argument("ledger")
    hold_.add_argument("--take", action="store_true")
    hold_.add_argument("--session")
    hold_.add_argument("--harness")
    hold_.add_argument("--name")
    push_ = commands.add_parser("push")
    push_.add_argument("ledger")
    push_.add_argument("-m", "--message")
    list_ = commands.add_parser("list")
    list_.add_argument("--all", action="store_true")
    list_.add_argument("--project")
    list_.add_argument("--json", action="store_true")
    unit_ = commands.add_parser("unit")
    unit_.add_argument("ledger")
    unit_.add_argument("unit")
    unit_.add_argument("status", choices=sorted(MOVES))
    unit_.add_argument("--pr", type=int)
    unit_.add_argument("--branch")
    unit_.add_argument("--branch-left", action="store_true")
    for name in ("landed", "close"):
        commands.add_parser(name).add_argument("ledger")
    args = parser.parse_args(argv)
    if args.command == "where":
        print(folder())
        return 0
    try:
        if args.command == "push":
            path = resolve(args.ledger)
            trouble = sync("push", f"task {path.stem}: {args.message or 'updated'}")
            if trouble:
                print(f"shared state: {trouble}; the change is on this machine only", file=sys.stderr)
                return 1
            state = shared_state()
            print("shared" if state and state.configured() else "no backend: this machine only")
            return 0
        try:
            trouble = sync("pull")
        except Conflict as error:
            if args.command != "list":
                raise
            trouble = str(error)
        if trouble:
            print(f"shared state: {trouble}; going on with this machine's copy", file=sys.stderr)
        if args.command == "list":
            found, notes = tasks(args.all, args.project)
            for note in notes:
                print(note, file=sys.stderr)
            print(json.dumps(found, indent=2) if args.json else show(found))
            return 0
        path = resolve(args.ledger)
        if args.command == "unit":
            code, said = move_unit(path, args.unit, args.status, args.pr, args.branch, args.branch_left)
            share = False
        elif args.command == "landed":
            (code, said), share = landed(read(path)), False
        elif args.command == "close":
            code, said = close(path)
            share = code == 0
        else:
            session, harness = args.session, args.harness
            if not session and os.environ.get("CLAUDE_CODE_SESSION_ID"):
                session, harness = os.environ["CLAUDE_CODE_SESSION_ID"], harness or "claude-code"
            if not session:
                print("name this session with --session: its id, or its name where the harness has "
                      "none", file=sys.stderr)
                return CANT_RUN
            code, said, share = hold(path, session, harness, args.name, args.take)
        print(said)
        trouble = sync("push", f"task {path.stem}: {said}") if share else None
        if trouble:
            print(f"shared state: {trouble}; other machines won't see this until a push works",
                  file=sys.stderr)
        return code
    except Conflict as error:
        print(error, file=sys.stderr)
        return 2
    except ValueError as error:
        print(error, file=sys.stderr)
        return CANT_RUN
    except (TypeError, AttributeError) as error:  # a ledger of the wrong shape
        print(f"the ledger isn't one this can read: {error}", file=sys.stderr)
        return CANT_RUN


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
