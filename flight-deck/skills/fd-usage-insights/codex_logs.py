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
- Codex encrypts the task it hands a subagent on its newer models, so there a review pass is known
  by the name the subagent was given (`_TASK_NAME`), not by its prompt.
"""

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional

from transcripts import Harness, Subagent, Usage, parse_time, passes_in, read_records

CODEX = Harness("codex", "Codex")
CODEX_DIR = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
FOLDERS = ("sessions", "archived_sessions")
COMPRESSED = ".jsonl.zst"
"""How a log ends once Codex has compressed it, which nothing here can open."""
_MARKERS = ('"session_meta"', '"turn_context"', '"task_started"', '"thread_settings_applied"',
            '"token_usage_record"', '"token_count"', '"user"')
"""Substrings a line must contain to be worth parsing."""
_TASK_NAME = re.compile(r"(?:^|/)pass_([a-z0-9_]+?)(?:_\d+)?$")
"""What `fd-self-review` names a subagent that runs a pass: `pass_customer_data`, with a number
after it when the session has started that pass before."""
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
    @returns an iterator over log paths, those Codex has compressed among them.
    """
    cutoff = since.timestamp()
    for folder in FOLDERS:
        for path in (CODEX_DIR / folder).rglob("*.jsonl*"):
            if path.name.endswith((".jsonl", COMPRESSED)) and path.stat().st_mtime >= cutoff:
                yield path


def read_log(path: Path) -> Log:
    """Read what a log says was used.

    @param path: the log.
    @returns what it says.
    """
    if path.name.endswith(COMPRESSED):
        return Log(path.stem, unread="compressed")
    own: dict = {}
    turn, model, speed = "", "", ""
    recorded = unplaced = False
    total: object = None
    asked: list[str] = []
    responses: list[Usage] = []
    for record in read_records(path, _MARKERS):
        held = record.get("payload") if isinstance(record, dict) else None
        if not isinstance(held, dict):
            continue
        kind = held.get("type") if record.get("type") == "event_msg" else record.get("type")
        if kind == "session_meta":
            own = own or held  # a second one is the parent's, copied
        elif kind in ("task_started", "turn_context"):
            if held.get("turn_id") != turn:
                turn, recorded = str(held.get("turn_id") or ""), False
            model = held.get("model") or model
        elif kind == "thread_settings_applied":
            speed = _speed((held.get("thread_settings") or {}).get("service_tier"))
        elif kind == "response_item" and held.get("role") == "user" and not responses:
            asked += [] if _copied(turn, own) else _texts(held)
        elif kind in ("token_usage_record", "token_count"):
            if kind == "token_usage_record":
                recorded, used = True, held.get("usage")
            else:
                info = held.get("info") or {}
                used = info.get("last_token_usage")
                # Written again whenever the account's limits change, with nothing new used.
                before, total = total, info.get("total_token_usage")
                if recorded or total == before:
                    continue
            if not isinstance(used, dict) or _copied(turn, own):
                continue
            named, at = held.get("model") or model, record.get("timestamp")
            if named and at:
                responses.append(
                    _usage(held.get("response_id"), named + speed, parse_time(at), used))
            else:
                unplaced = True
    started = _start(own)
    parent = started and (own.get("parent_thread_id") or own.get("forked_from_id")
                          or (started.get("thread_spawn") or {}).get("parent_thread_id"))
    unread = unplaced or (not responses and _answered(path, own))
    return Log(
        session=str(own.get("session_id") or parent or own.get("id") or path.stem),
        subagent=_subagent(started, asked) if started else None,
        responses=responses,
        unread=f"from {_version(own)}" if unread else "",
    )


def _version(own: dict) -> str:
    """@returns the version of Codex a log's header names."""
    return f"version {own['cli_version']}" if own.get("cli_version") else "an unknown version"


def _usage(response_id: Optional[str], model: str, at: datetime, used: dict) -> Usage:
    """@returns a response's use. Codex counts what the cache was involved in as part of the input,
    and what the model thought as part of the output."""
    read, written = used.get("cached_input_tokens") or 0, used.get("cache_write_input_tokens") or 0
    return Usage(
        response_id=response_id,
        model=model,
        skill="",
        at=at,
        output_tokens=used.get("output_tokens") or 0,
        input_tokens=max((used.get("input_tokens") or 0) - read - written, 0),
        cache_read_tokens=read,
        cache_write_5m_tokens=written,
    )


def _copied(turn: str, own: dict) -> bool:
    """Say whether a turn is a parent's, copied into the log of a session forked from it."""
    made = str(own.get("id") or "")
    return bool(own.get("forked_from_id")) and len(turn) == len(made) and turn < made


def _speed(tier: Optional[str]) -> str:
    """@returns what a service tier adds to a model's name, since each has prices of its own."""
    if tier in _STANDARD_SPEEDS:
        return ""
    return " (fast)" if tier == "priority" else f" ({tier})"


def _start(own: dict) -> Optional[dict]:
    """@returns how a log's header says its subagent was started, or None for a session's own log:
    `{"thread_spawn": {...}}` by a session, `{"other": "<kind>"}` by Codex itself."""
    source = own.get("source")
    if not isinstance(source, dict) or "subagent" not in source:
        return None
    started = source["subagent"]
    return started if isinstance(started, dict) else {"other": started}


def _subagent(started: dict, asked: list[str]) -> Subagent:
    """Say what a subagent was started for.

    @param started: how it was started.
    @param asked: what it was asked, when that can be read.
    @returns the subagent.
    """
    spawned = started.get("thread_spawn") or {}
    task = str(spawned.get("agent_path") or "")
    named = _TASK_NAME.search(task)
    return Subagent(
        kind=str(spawned.get("agent_role") or started.get("other") or "subagent"),
        description=task.rpartition("/")[2] or str(spawned.get("agent_nickname") or ""),
        passes=(named[1].replace("_", "-"),) if named
        else tuple(dict.fromkeys(name for text in asked for name in passes_in(text))),
    )


def _answered(path: Path, own: dict) -> bool:
    """Say whether a log that gives no tokens holds a model's answer all the same: it's in a form
    this doesn't know. A session that only started a review of its own has the review's answer, in
    no turn on a model."""
    if not own:
        return path.stat().st_size > 0
    in_turn = False
    for record in read_records(path, ('"turn_context"', '"response_item"')):
        held = record.get("payload") if isinstance(record, dict) else None
        if not isinstance(held, dict):
            continue
        if record.get("type") == "turn_context":
            in_turn = not _copied(str(held.get("turn_id") or ""), own)
        elif in_turn and (held.get("role") == "assistant"
                          or str(held.get("type")).endswith("_call")):
            return True
    return False


def _texts(message: dict) -> list[str]:
    """@returns the texts in a message."""
    return [str(part.get("text") or "") for part in message.get("content") or []
            if isinstance(part, dict)]
