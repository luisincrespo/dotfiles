"""Read what Codex's session logs record about models: the tokens each response used, and what each
subagent was started for.

A log is a session's JSONL file, `~/.codex/sessions/<year>/<month>/<day>/rollout-<time>-<id>.jsonl`,
one record per line, moved to `archived_sessions/` when the session is archived; a subagent has one
of its own. The format is Codex's own and undocumented. It was checked on logs that 0.136 to 0.180
wrote, which differ:

- A response's tokens are in a `token_usage_record` with the model's name, in one without it, or
  only in a `token_count` event, the oldest form. The newer ones write that event too.
- A session forked from another, as a subagent that starts with its parent's history is, can open
  with a copy of the parent's records, its header and `token_count` events included. A turn's id
  sorts by when it began, so the copied turns are the ones from before the session's own id.
- Codex encrypts the task a session on one of its newer models hands a subagent, so there a review
  pass is known by the name the subagent was given (`_TASK_NAME`), not by its prompt.
- The speed a session ran at is only in `thread_settings_applied`, which 0.136 never writes and
  0.151 writes only once a session is resumed or forked: before that, a fast one looks standard.
"""

import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

from transcripts import Harness, Subagent, Usage, parse_time, passes_in, read_records

CODEX = Harness("codex", "Codex")
CODEX_DIR = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
FOLDERS = ("sessions", "archived_sessions")
COMPRESSED = ".jsonl.zst"
"""How a log ends once Codex has compressed it, which nothing here can open."""
_MARKERS = ('"session_meta"', '"turn_context"', '"task_started"', '"task_complete"',
            '"turn_aborted"', '"thread_settings_applied"', '"token_usage_record"',
            '"token_count"', '"user"', '"assistant"', '_call"', '_call_output"')
"""Substrings a line must contain to be worth parsing."""
_TASK_NAME = re.compile(r"(?:^|/)pass_([a-z0-9_]+?)(?:_\d+)?$")
"""What `fd-self-review` names a subagent that runs a pass: `pass_customer_data`, with a number
after it when the session has started that pass before."""
_STILL_GOING = timedelta(hours=1)
"""How long after a log was last written to its last turn can still be going."""
_STANDARD_SPEEDS = {None, "", "auto", "default"}


@dataclass(frozen=True)
class Log:
    """What one session's log, or one subagent's, says it used."""

    session: str
    """The session's id; for a subagent's log, the id of the session that started it."""
    subagent: Optional[Subagent] = None
    """What it was started for, or None for a session's own log."""
    responses: list[Usage] = field(default_factory=list)
    """What each response used, in order."""
    unread: str = ""
    """Why some of what it used can't be told, or "" when all of it can."""


def logs_written_since(since: datetime) -> Iterator[Path]:
    """Yield every log, subagents' included, written to at or after a moment.

    @param since: the earliest last-write time to include, timezone-aware.
    @returns an iterator over log paths, those Codex has compressed among them, and any it moves
        meanwhile.
    """
    cutoff = since.timestamp()
    for folder in FOLDERS:
        for path in (CODEX_DIR / folder).rglob("*.jsonl*"):
            if not path.name.endswith((".jsonl", COMPRESSED)):
                continue
            try:
                recent = path.stat().st_mtime >= cutoff
            except OSError:
                recent = True  # moved meanwhile, for one: `read_log` says so
            if recent:
                yield path


def read_log(path: Path) -> Log:
    """Read what a log says was used.

    @param path: the log.
    @returns what it says, with whatever of it can't be read left out and named in `unread`.
    """
    if path.name.endswith(COMPRESSED):
        return Log(path.stem, unread="compressed")
    reader = _Reader()
    try:
        for record in read_records(path, _MARKERS):
            try:
                reader.take(record)
            except (AttributeError, KeyError, TypeError, ValueError):
                reader.lost = True  # a form this doesn't know
        if time.time() - path.stat().st_mtime > _STILL_GOING.total_seconds():
            reader.end_turn()  # cut off, or ended in a form this doesn't know
        lost = reader.lost or (not reader.own and path.stat().st_size > 0)
    except OSError:
        return Log(path.stem, unread="that couldn't be opened")
    own, started = reader.own, reader.started
    parent = started and (own.get("parent_thread_id") or own.get("forked_from_id")
                          or started["thread_spawn"].get("parent_thread_id"))
    return Log(
        session=str(own.get("session_id") or parent or own.get("id") or path.stem),
        subagent=_subagent(started, reader.asked) if started else None,
        responses=reader.responses,
        unread=f"begun on {_version(own)}" if lost else "",
    )


class _Reader:
    """Takes a log's records in order."""

    def __init__(self) -> None:
        self.own: dict = {}
        """The log's header."""
        self.started: Optional[dict] = None
        """How the header says its subagent was started, or None for a session's own log."""
        self.responses: list[Usage] = []
        """What each response used."""
        self.asked: list[str] = []
        """What the session was asked before its first response."""
        self.lost = False
        """Whether some of what it used can't be told."""
        self._turn = self._model = self._speed = ""
        self._total: object = None
        self._start_turn("")

    def _start_turn(self, turn: str) -> None:
        self._turn = turn
        self._on_model = self._answered = self._replied = False
        self._counted = self._recorded = False

    def end_turn(self) -> None:
        """Note when the turn that's over got an answer whose tokens nothing gave. One still going
        proves nothing: older versions write the tokens once the commands an answer runs end."""
        self.lost = self.lost or (self._answered and not self._counted)

    def take(self, record: dict) -> None:
        """Take one record.

        @param record: the record. One that isn't as expected raises whatever reading it does.
        """
        held = record["payload"]
        kind = held.get("type") if record["type"] == "event_msg" else record["type"]
        if kind == "session_meta":
            if not self.own:  # a second one is the parent's, copied
                self.own = dict(held)
                self.started = _start(self.own)
        elif kind in ("task_started", "turn_context"):
            if held.get("turn_id") != self._turn:
                self.end_turn()
                self._start_turn(held.get("turn_id"))
            if kind == "turn_context":
                self._on_model, self._model = True, held.get("model")
        elif kind == "task_complete":
            self.end_turn()
        elif kind == "turn_aborted":
            self._answered = False  # its last answer, cut off before Codex heard what it used
        elif kind == "thread_settings_applied":
            # A fork's own comes amid the turns copied from its parent, and says whose it is.
            if held.get("thread_id") in (None, self.own.get("id")):
                self._speed = _speed(held["thread_settings"].get("service_tier"))
        elif kind == "response_item":
            self._take_item(held)
        elif kind == "token_usage_record":
            self._recorded = True
            self._take_usage(held, held["usage"], record)
        elif kind == "token_count" and held.get("info"):
            before, self._total = self._total, held["info"]["total_token_usage"]
            # It can be written again with nothing new used.
            if not self._recorded and self._total != before:
                self._take_usage(held, held["info"]["last_token_usage"], record)

    def _take_item(self, item: dict) -> None:
        """Take a message or a call. The answer of a review the session started is in it too, in no
        turn on a model."""
        if _copied(self._turn, self.own):
            return
        if item.get("role") == "user" and not self.responses:
            self.asked += _texts(item)
        elif item["type"].endswith("_call_output"):
            self._replied = True
        elif item.get("role") == "assistant" or item["type"].endswith("_call"):
            if self._replied:
                self.end_turn()  # the answer that was replied to is over, if the turn isn't
            self._answered = self._on_model

    def _take_usage(self, held: dict, used: dict, record: dict) -> None:
        """Take what a response used."""
        if _copied(self._turn, self.own):
            return
        self._counted = True
        model = held.get("model") or self._model
        if model:
            self.responses.append(_usage(held.get("response_id"), model + self._speed,
                                         parse_time(record["timestamp"]), used))
        else:
            self.lost = True


def _version(own: dict) -> str:
    """@returns the version of Codex a log's header names."""
    return f"version {own['cli_version']}" if own.get("cli_version") else "an unknown version"


def _usage(response_id: Optional[str], model: str, at: datetime, used: dict) -> Usage:
    """@returns a response's use. Codex counts what the cache was involved in as part of the input,
    and what the model thought as part of the output."""
    read, written = used.get("cached_input_tokens") or 0, used.get("cache_write_input_tokens") or 0
    return Usage(
        response_id=response_id and str(response_id),
        model=model,
        skill="",
        at=at.astimezone(timezone.utc),
        output_tokens=int(used.get("output_tokens") or 0),
        input_tokens=max((used.get("input_tokens") or 0) - read - written, 0),
        cache_read_tokens=read,
        cache_write_5m_tokens=written,
    )


def _copied(turn: Optional[str], own: dict) -> bool:
    """Say whether a turn is a parent's, copied into the log of a session forked from it."""
    made = str(own.get("id") or "")
    return bool(own.get("forked_from_id") and turn) and len(turn) == len(made) and turn < made


def _speed(tier: Optional[str]) -> str:
    """@returns what a service tier adds to a model's name, since each has prices of its own."""
    if tier in _STANDARD_SPEEDS:
        return ""
    return " (fast)" if tier == "priority" else f" ({tier})"


def _start(own: dict) -> Optional[dict]:
    """@returns how a log's header says its subagent was started, or None for a session's own log:
    `{"thread_spawn": {...}}` by a session, `{"other": "<kind>"}` by Codex itself. Both hold a
    `thread_spawn` here."""
    source = own.get("source")
    if not isinstance(source, dict) or "subagent" not in source:
        return None
    started = source["subagent"]
    started = started if isinstance(started, dict) else {"other": started}
    return {**started, "thread_spawn": dict(started.get("thread_spawn") or {})}


def _subagent(started: dict, asked: list[str]) -> Subagent:
    """Say what a subagent was started for.

    @param started: how it was started.
    @param asked: what it was asked, when that can be read.
    @returns the subagent.
    """
    spawned = started["thread_spawn"]
    task = str(spawned.get("agent_path") or "")
    named = _TASK_NAME.search(task)
    return Subagent(
        kind=str(spawned.get("agent_role") or started.get("other") or "subagent"),
        description=task.rpartition("/")[2] or str(spawned.get("agent_nickname") or ""),
        passes=(named[1].replace("_", "-"),) if named
        else tuple(dict.fromkeys(name for text in asked for name in passes_in(text))),
    )


def _texts(message: dict) -> list[str]:
    """@returns the texts in a message."""
    return [str(part.get("text") or "") for part in message.get("content") or []
            if isinstance(part, dict)]
