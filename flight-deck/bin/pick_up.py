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
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from typing import Callable, Optional

TOOLS = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from session_ops import (UNKNOWN, Outcome, Sessions, Strip, as_listed_now,  # noqa: E402
                         stop_unless_changed)

LATELY = 7 * 86400
"""How far back, in seconds, a session may have last changed to be offered."""
SHOWN = 9
"""How many sessions are offered, the last changed first: one key picks any."""
HEAD = 1024 * 1024
"""How much of a new session's log is searched for its first message, in bytes."""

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
            ask: Callable[[str], str] = input) -> bool:
    """Offer to carry on a session from another harness, and do.

    @param into: the harness the user picked.
    @param others: the other harnesses installed here.
    @param local: the machine-local folder, `~/.agents/local`.
    @param standing: the names of the standing roles' sessions, which `start` runs where config says.
    @param ask: asks the user a question and returns the line they typed.
    @returns whether that's all: False for the harness's own view to open, the user having picked
        none, or there being none.
    """
    if into.carry_on_command("", "") is None:
        return False
    folder = local / "state" / "pick-ups"
    try:
        found, kept = offered(others, standing, carried_on(folder))
        if not found:
            return False
        print(f"\nCarry on a session from another harness in {into.harness}?")
        for number, (harness, strip) in enumerate(found, 1):
            print(f"  {number}  {row(harness, strip)}")
        for harness, strip in kept:
            print(f"     {strip.name} stays in {harness.harness}, where `start` runs it")
        while True:
            typed = ask(f"1 to {len(found)}, or Enter for {into.harness}'s own sessions: ").strip()
            if not typed:
                return False
            if not (typed.isascii() and typed.isdigit() and 0 < int(typed) <= len(found)):
                print(f"Type a number from 1 to {len(found)}, or just Enter.")
                continue
            source, strip = found[int(typed) - 1]
            if strip.mid_turn:
                print(f"{strip.name} is in the middle of a turn: carry it on once that's done.")
                continue
            carry_on(source, strip, into, folder)
            return True
    except (EOFError, KeyboardInterrupt):
        print()
        return True


def offered(others: "list[Sessions]", standing: "set[str]",
            taken: "dict[str, float]") -> "tuple[list[tuple[Sessions, Strip]], list[tuple[Sessions, Strip]]]":
    """@returns the sessions to offer, the last changed first, and the standing roles' among them,
    which aren't."""
    found, kept = [], []
    for harness in others:
        mine = 0
        for strip in harness.recent(time.time() - LATELY):
            if mine == SHOWN:
                break
            if (strip.updated or 0) <= taken.get(f"{harness.key}/{strip.session_id}", 0) or not (
                    strip.workplace and strip.workplace.is_dir()):
                continue
            if strip.name in standing:
                kept.append((harness, strip))
                continue
            found.append((harness, strip))
            mine += 1
    found.sort(key=lambda each: each[1].updated or 0, reverse=True)
    return list(islice(found, SHOWN)), kept


def row(harness: Sessions, strip: Strip) -> str:
    """@returns a session's line in the list: its name, harness, age and folder, in one line of the
    terminal."""
    folder = str(strip.workplace).replace(str(Path.home()), "~", 1)
    line = f"{one_line(strip.name, 36):<36}  {harness.harness:<12}  {ago(strip.updated):>8}  {folder}"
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


def carry_on(source: Sessions, strip: Strip, into: Sessions, folder: Path) -> None:
    """Carry a session on in another harness: get its brief, open the new session in front of the
    user, and stop the old one once the new one has the brief. It says how that went once the user
    has left the new session.

    @param folder: where the brief is kept.
    """
    name = one_line(strip.name, 60)
    try:
        listed = as_listed_now(strip, source)  # as it is before the brief, which says no more than that
    except (RuntimeError, OSError, subprocess.SubprocessError):
        listed = None
    if listed and not listed.openable:
        print(f"{name} is open in another terminal: close it there, so that only one of them changes the files.")
    elif strip.status == UNKNOWN:
        print(f"If {name} is still open in {source.harness}, close it there, so that only one of them changes "
              "the files.")
    print(f"{source.harness} is writing its brief. This can take a minute; Ctrl+C leaves it.", flush=True)
    brief = source.write_brief(strip, BRIEF.format(harness=into.harness))
    opening = f"Carry on {name}, a session from {source.harness} in this folder: you take over from it."
    if brief.done:
        where = keep(folder, f"{source.key}-{strip.session_id[:8]}", brief.says)
        prompt = f"{opening} Its brief, which is also in {where}:\n\n{brief.says}\n\nCheck it against the files as " \
                 f"they are now. {GO_ON}"
    elif strip.log and strip.log.is_file():
        where = strip.log
        print(f"It couldn't: {brief.says}. {into.harness} reads the conversation itself instead.")
        prompt = f"{opening} It couldn't write a brief, so read its conversation, in {where}, with a JSON record on " \
                 f"each line: its end first, then as much of the rest as you need. {GO_ON}"
    else:
        print(f"It couldn't: {brief.says}. Nothing else has its conversation, so it stays in {source.harness}.")
        return

    began = time.time()
    went = run_in_front(into.carry_on_command(name, prompt), strip.workplace,
                        up=lambda: has_message(into, began, str(where)),
                        once_up=lambda: let_go(source, listed))
    if went is None:
        print(f"\n{into.harness} didn't start on {name}, which is as it was in {source.harness}."
              + (f" Its brief is in {where}" if brief.done else ""))
        return
    remember(folder, f"{source.key}/{strip.session_id}", into.key)
    again = source.reopen_command(strip)
    again = f": `{again}` opens it again" if again else ""
    if went.done:
        print(f"\n{name} went on in {into.harness}, and stopped in {source.harness}{again}")
    elif went.says:
        print(f"\n{name} went on in {into.harness}, but didn't stop in {source.harness}: {went.says}")
    else:
        print(f"\n{name} went on in {into.harness}. It's still in {source.harness} as you left it{again}")


def let_go(source: Sessions, listed: Optional[Strip]) -> Outcome:
    """Stop a session the new one has taken over, when it runs in the background of a harness that
    can stop one.

    @param listed: the session as its harness listed it before its brief; None when it didn't.
    @returns how that went: not done and saying nothing, when there's nothing to stop.
    """
    if not listed or not listed.openable or type(source).stop is Sessions.stop:
        return Outcome(False, "")
    return stop_unless_changed(source, listed, waiting=True)


def has_message(into: Sessions, began: float, part: str) -> bool:
    """@returns whether a session of the harness that changed since `began` has a first message with
    `part` in it, which says the new one is up."""
    sought = json.dumps(part, ensure_ascii=False)[1:-1].encode()
    for strip in into.recent(began - 1):
        try:
            with open(strip.log, "rb") as log:
                if sought in log.read(HEAD):
                    return True
        except (OSError, TypeError):
            continue
    return False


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
                if up():
                    went.append(once_up())
            except Exception as error:  # noqa: BLE001: said once the user is back, not over the session
                went.append(Outcome(False, str(error)))

    watcher = threading.Thread(target=watch, daemon=True)
    # Ctrl+C is the harness's while it's in front. A handler, unlike ignoring the signal, isn't passed on to it.
    before = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        sys.stdout.flush()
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
        signal.signal(signal.SIGINT, before)
    left.set()
    watcher.join()
    return went[0] if went else None


def keep(folder: Path, name: str, brief: str) -> Path:
    """Keep a brief in a file of its own that only the user reads. @returns the file."""
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"{datetime.now(timezone.utc):%Y-%m-%d-%H%M%S}-{name}.md"
    with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
        out.write(brief + "\n")
    return file


def carried_on(folder: Path) -> "dict[str, float]":
    """@returns when each session carried on in another harness was, by its harness and id."""
    try:
        taken = json.loads((folder / "carried-on.json").read_text(encoding="utf-8"))
        return {key: float(entry["at"]) for key, entry in taken.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def remember(folder: Path, key: str, into: str) -> None:
    """Record that a session was carried on, so it isn't offered again until it goes on."""
    file = folder / "carried-on.json"
    try:
        taken = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        taken = {}
    taken = taken if isinstance(taken, dict) else {}
    taken[key] = {"at": time.time(), "in": into}
    folder.mkdir(parents=True, exist_ok=True)
    written = file.with_name(f"{file.name}.{os.getpid()}")
    written.write_text(json.dumps(taken, indent=2) + "\n", encoding="utf-8")
    written.replace(file)
