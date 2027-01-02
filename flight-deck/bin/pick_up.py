"""Carry on a session from one harness in another, from a brief, as `flight-deck start` offers once the
user has picked where to work.

It lists the sessions of the other harnesses that changed lately. A copy of the one picked writes a
brief, which opens a new session in the harness picked, in the same folder; when it can't, out of
quota for one, the new session reads the old conversation from its log instead. Once the new one
has the brief, the old one stops if it runs in the background, so that two sessions never change
the same files. What each harness can do of this is in its `tools/<harness>/sessions.py`; nothing
here names one.

It keeps its own state in `~/.agents/local/state/pick-ups/`: the briefs, and which sessions were
carried on, which aren't offered again unless they went on since.
"""

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import termios
import threading
import time
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

if TYPE_CHECKING:
    from air_boss import Choice

TOOLS = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from session_ops import (DONE, WORKING, Outcome, Sessions, Strip, as_listed_now,  # noqa: E402
                         stop_unless_changed)

LATELY = 7 * 86400
"""How far back, in seconds, a session may have last changed to be offered."""
SHOWN = 9
"""How many sessions are offered, the last changed first: one key picks any."""
HEAD = 1024 * 1024
"""How much of a new session's log is searched for its first message, in bytes."""
SETTLES = 5
"""How long, in seconds, a harness may go on writing to the log of a session it stopped."""

BRIEF = ("Write a brief for a new session in {harness}, which will carry on this work in the same folder in your "
         "place. It knows nothing but your brief and the files. Say what the task is, what the user asked for and "
         "decided and why, what's done, what's left, what you were about to do next, and anything to watch out for. "
         "Name the files that matter, and the task ledger, pull request or notes the work follows, if any. Reply "
         "with the brief alone.")
"""What a copy of a session is asked for."""

GO_ON = ("Say in a line or two what the task is and where it stands, then go on from there. If it follows an "
         "`fd-deliver` task, resume that one with the `fd-deliver` skill and take it over.")
"""How a new session's first message ends."""


def pick_up(into: Sessions, others: "list[Sessions]", local: Path, standing: "set[str]",
            ask: Callable[[str], str] = input, boss: "Optional[Choice]" = None,
            bosses: Callable[[Strip], bool] = lambda strip: False) -> bool:
    """Offer to carry on a session from another harness, and do. What the user can do with the Air Boss
    there is on the same list.

    @param into: the harness the user picked.
    @param others: the other harnesses installed here.
    @param local: the machine-local folder, `~/.agents/local`.
    @param standing: the names of the standing roles' sessions, which `start` runs where config says.
    @param ask: asks the user a question and returns the line they typed.
    @param boss: what the user can do with the Air Boss there, an `air_boss.Choice`, if anything.
    @param bosses: says whether a session is the Air Boss's, now or before: none of those is offered.
    @returns whether that's all: False for the harness's own view to open, the user having picked
        none, or there being none.
    """
    folder = local / "state" / "pick-ups"
    try:
        found, kept, failed = offered(others, standing, carried_on(folder), bosses) \
            if into.carry_on_command("", "") is not None else ([], [], [])
        for harness, why in failed:
            print(f"Couldn't read {harness.harness}'s sessions, so none is offered: {why}")
        if not found and not boss:
            return False
        rows = [(row(harness, strip), (harness, strip)) for harness, strip in found]
        if boss:
            rows.insert(0 if boss.first else len(rows), (fitted(f"{boss.name:<36}  {boss.does}"), None))
        print(f"\n{question(into, bool(found), boss)}")
        for number, (text, _) in enumerate(rows, 1):
            print(f"  {number}  {text}")
        for harness, strip in kept:
            print(f"     {one_line(strip.name, 36)} stays in {harness.harness}: it's a standing role's")
        numbers = f"1 to {len(rows)}" if len(rows) > 1 else "1"
        enter, view = ("Enter for 1, or 0", "0") if boss and boss.first else ("or Enter", "")
        while True:
            typed = ask(f"{numbers}, {enter} for {into.harness}'s own sessions: ").strip()
            if typed == view:
                return False
            typed = typed or "1"
            if not (typed.isascii() and typed.isdigit() and 0 < int(typed) <= len(rows)):
                print(f"Type a number from 1 to {len(rows)}, or just Enter.")
                continue
            picked = rows[int(typed) - 1][1]
            if not picked:
                went = boss.act()
                if went is None:
                    continue
                return went
            source, strip = picked
            listed = listed_now(source, strip)  # not as it was before the question, which can wait for hours
            if (listed or strip).status == WORKING:
                print(f"{one_line(strip.name, 60)} is in the middle of a turn: carry it on once that's done.")
                continue
            carry_on(source, strip, listed, into, folder)
            return True
    except (EOFError, KeyboardInterrupt):
        print()
        return True


def question(into: Sessions, found: bool, boss: "Optional[Choice]") -> str:
    """@returns what the list asks.

    @param found: whether there are sessions to carry on.
    """
    carry_on = "arry on a session from another harness" if found else ""
    if not boss:
        return f"C{carry_on} in {into.harness}?"
    if boss.first:
        return f"Open the Air Boss in {into.harness}" + (f", or c{carry_on} there?" if found else "?")
    return f"C{carry_on} in {into.harness}, or move the Air Boss there?" if found else \
        f"Move the Air Boss to {into.harness}?"


def offered(others: "list[Sessions]", standing: "set[str]", taken: "dict[str, float]",
            bosses: Callable[[Strip], bool] = lambda strip: False) -> \
        "tuple[list[tuple[Sessions, Strip]], list[tuple[Sessions, Strip]], list[tuple[Sessions, Exception]]]":
    """@returns the sessions to offer, the last changed first; the standing roles' among them, which
    aren't; and the harnesses whose sessions couldn't be read, each with why."""
    found, kept, failed = [], [], []
    for harness in others:
        mine = []
        try:
            for strip in harness.recent(time.time() - LATELY):
                if len(mine) == SHOWN:
                    break
                if (strip.updated or 0) <= taken.get(f"{harness.key}/{strip.session_id}", 0) or not (
                        strip.workplace and strip.workplace.is_dir()) or bosses(strip):
                    continue
                (kept if strip.name in standing else mine).append((harness, strip))
        except Exception as error:  # noqa: BLE001: one harness's files don't keep the others' from being offered
            failed.append((harness, error))
            continue
        found += mine
    found.sort(key=lambda each: each[1].updated or 0, reverse=True)
    return list(islice(found, SHOWN)), kept, failed


def listed_now(source: Sessions, strip: Strip) -> Optional[Strip]:
    """@returns a session as its harness lists it now; None when it doesn't list it, or can't."""
    try:
        return as_listed_now(strip, source)
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None


def row(harness: Sessions, strip: Strip) -> str:
    """@returns a session's line in the list: its name, harness, age and folder, in one line of the
    terminal."""
    folder = str(strip.workplace).replace(str(Path.home()), "~", 1)
    return fitted(f"{one_line(strip.name, 36):<36}  {harness.harness:<12}  {ago(strip.updated):>8}  {folder}")


def fitted(line: str) -> str:
    """@returns a line of the list, cut to the terminal's width."""
    return one_line(line, max(40, shutil.get_terminal_size().columns - 6), squeeze=False)


def one_line(text: str, most: int, squeeze: bool = True) -> str:
    """@returns a text on one line, without what a terminal would act on, cut to `most` characters."""
    text = "".join(c if c.isprintable() else " " for c in text)
    text = " ".join(text.split()) if squeeze else text
    return text if len(text) <= most else text[:most - 1].rstrip() + "…"


def ago(updated: Optional[float]) -> str:
    """@returns how long ago a session last changed."""
    seconds = max(0, int(time.time() - (updated or 0)))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit} ago"
    return "just now"


def carry_on(source: Sessions, strip: Strip, listed: Optional[Strip], into: Sessions, folder: Path) -> None:
    """Carry a session on in another harness: get its brief, open the new session in front of the
    user, and stop the old one once the new one has the brief. It says how that went once the user
    has left the new session.

    @param listed: the session as its harness lists it before the brief, if it does: the brief says
        nothing of what it does after.
    @param folder: where the brief is kept.
    """
    name = one_line(strip.name, 60)
    if not (listed or strip).openable:
        print(f"{name} is open in another terminal: close it there, so that only one of them changes the files.")
    elif not stoppable(source, listed) and strip.status != DONE:
        print(f"If {name} is still open in {source.harness}, close it there, so that only one of them changes "
              "the files.")
    print(f"{source.harness} is writing its brief. This can take a minute; Ctrl+C leaves it.", flush=True)
    asked = time.time()
    brief = source.write_brief(strip, BRIEF.format(harness=into.harness))
    # This attempt's own, so the new session isn't taken for one from before.
    mark = f"{datetime.now(timezone.utc):%Y-%m-%d-%H%M%S}-{source.key}-{strip.session_id[:8]}"
    opening = f"Carry on {name}, a session from {source.harness} in this folder: you take over from it (pick-up {mark})."
    kept = None
    if brief.done:
        kept = keep(folder, mark, brief.says)
        also = f", which is also in {kept}" if kept else ""
        prompt = f"{opening} Its brief{also}:\n\n{brief.says}\n\nCheck it against the files as they are now. {GO_ON}"
    elif strip.log and strip.log.is_file():
        print(f"It couldn't: {brief.says}. {into.harness} reads the conversation itself instead.")
        prompt = f"{opening} It couldn't write a brief, so read its conversation, in {strip.log}, {source.log_format}: " \
                 f"its end first, then as much of the rest as you need. {GO_ON}"
    else:
        print(f"It couldn't: {brief.says}. Nothing else has its conversation, so it stays in {source.harness}.")
        return

    def took_over() -> Outcome:
        went = let_go(source, listed)
        remember(folder, f"{source.key}/{strip.session_id}", into.key,
                 time.time() + SETTLES if went.done else asked)
        return went

    began = time.time()
    went = run_in_front(into.carry_on_command(name, prompt), strip.workplace,
                        up=lambda: log_with(into, began, mark) is not None, once_up=took_over)
    if went is None:
        print(f"\nNothing shows that {into.harness} took {name} over, so it's as it was in {source.harness}. If it did, "
              "end one of the two, so that only one changes the files."
              + (f" Its brief is in {kept}" if kept else ""))
        return
    again = source.reopen_command(strip)
    if again and strip.cwd:
        again = f"cd {shlex.quote(str(strip.cwd))} && {again}"
    again = f": `{again}` opens it again" if again else ""
    if went.done:
        print(f"\n{name} went on in {into.harness}, and stopped in {source.harness}{again}")
    elif went.says:
        print(f"\n{name} went on in {into.harness}, but didn't stop in {source.harness}: {went.says}")
    else:
        print(f"\n{name} went on in {into.harness}. It's still in {source.harness} as you left it{again}")


def stoppable(source: Sessions, listed: Optional[Strip]) -> bool:
    """@returns whether a session can be stopped from here: it runs in the background of a harness
    that can stop one."""
    return bool(listed and listed.openable) and type(source).stop is not Sessions.stop


def let_go(source: Sessions, listed: Optional[Strip]) -> Outcome:
    """Stop a session the new one has taken over, when it runs in the background of a harness that
    can stop one.

    @param listed: the session as its harness listed it before its brief; None when it didn't.
    @returns how that went: not done and saying nothing, when there's nothing to stop.
    """
    if not stoppable(source, listed):
        return Outcome(False, "")
    return stop_unless_changed(source, listed, waiting=True)


def log_with(into: Sessions, began: float, part: str) -> Optional[Path]:
    """@returns the log of the harness that changed since `began` and has `part` near its start, which
    says the session it was the first message of is up; None when none does."""
    for path in into.logs(began - 1):
        try:
            with open(path, "rb") as log:
                if part.encode() in log.read(HEAD):
                    return path
        except OSError:
            continue
    return None


def run_in_front(command: "list[str]", folder: Path, up: Callable[[], bool], once_up: Callable[[], Outcome],
                 every: float = 2) -> Optional[Outcome]:
    """Run a harness in this terminal, in front of the user, until they leave it.

    @param up: says whether the new session is up, asked every few seconds.
    @param once_up: what to do then, once.
    @returns what `once_up` did; None when the session never came up.
    """
    went: list[Outcome] = []
    left = threading.Event()

    def watch() -> None:
        last = False
        while not went and not last:
            last = left.wait(every)
            try:
                if not up():
                    continue
            except Exception:  # noqa: BLE001: it can't be told yet, and nothing is written over the session
                continue
            try:
                went.append(once_up())
            except Exception as error:  # noqa: BLE001: said once the user is back
                went.append(Outcome(False, str(error)))

    watcher = threading.Thread(target=watch, daemon=True)
    # Ctrl+C and Ctrl+Z are the harness's while it's in front. A handler, unlike ignoring the signal, isn't passed
    # on to it.
    before = {each: signal.signal(each, lambda *_: None) for each in (signal.SIGINT, signal.SIGTSTP)}
    try:
        sys.stdout.flush()
        if sys.stdin and sys.stdin.isatty():  # what was typed during the brief would answer its first question unread
            termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
        child = subprocess.Popen(command, cwd=folder)
        watcher.start()
        while True:
            _, status = os.waitpid(child.pid, os.WUNTRACED)
            if not os.WIFSTOPPED(status):
                child.returncode = os.waitstatus_to_exitcode(status)
                break
            os.kill(os.getpid(), signal.SIGSTOP)  # suspended with Ctrl+Z: so is this, until the shell's `fg`
            os.kill(child.pid, signal.SIGCONT)
    except OSError as error:
        print(error)
        return None
    finally:
        for each, handler in before.items():
            signal.signal(each, handler)
    left.set()
    watcher.join()
    return went[0] if went else None


def keep(folder: Path, name: str, brief: str) -> Optional[Path]:
    """Keep a brief in a file of its own that only the user reads. @returns the file; None when it
    can't be written, which keeps nothing from going on."""
    file = folder / f"{name}.md"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
            out.write(brief + "\n")
    except OSError:
        return None
    return file


def carried_on(folder: Path) -> "dict[str, float]":
    """@returns up to when each session carried on in another harness went with it, by its harness
    and id."""
    try:
        taken = json.loads((folder / "carried-on.json").read_text(encoding="utf-8"))
        return {key: float(entry["at"]) for key, entry in taken.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def remember(folder: Path, key: str, into: str, until: float) -> None:
    """Record that a session was carried on, so it isn't offered again until it goes on; one that
    can't be recorded is.

    @param until: when it last changed before it was, or later: what it does after is new.
    """
    file = folder / "carried-on.json"
    try:
        taken = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        taken = {}
    taken = taken if isinstance(taken, dict) else {}
    taken[key] = {"at": until, "in": into}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        written = file.with_name(f"{file.name}.{os.getpid()}")
        written.write_text(json.dumps(taken, indent=2) + "\n", encoding="utf-8")
        written.replace(file)
    except OSError:
        pass
