"""Read what Claude Code session transcripts record about skills and models: when each skill's text
entered a session, the tokens each model response used, and what each subagent was started for.

A skill's file is loaded whole when the `Skill` tool or a slash command loads its `SKILL.md`, or
the session reads or writes the file with a file tool. A partial read, or a shell command naming the
skill's folder, shows the session holds some of the skill, but not which text.

A transcript is a session's JSONL log, `~/.claude/projects/<folder>/<session id>.jsonl`, one record
per line; a subagent's sits in a `subagents/` folder beside it. The format is the harness's own and
undocumented, so everything here reads it defensively and skips what it doesn't recognise.
"""

import json
import os
import posixpath
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional

PROJECTS_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")) / "projects"

LOAD_MARKERS = ('"Skill"', "<command-name>", "skills/")
"""Substrings a line must contain to hold a skill load, so a scan can skip parsing the rest."""

USAGE_MARKERS = ('"usage"',)
"""Substrings a line must contain to hold a model response's token use."""

_COMMAND = re.compile(r"<command-name>/([\w:.-]+)</command-name>")
_SKILL_FILE = re.compile(r"/skills/([^/]+)/(.+)$")
_FILE_TOOLS = {"Read", "Edit", "Write", "MultiEdit"}
_SKILL_MENTION = re.compile(r"skills/([\w.-]+)(?:/([\w./-]*\w))?")
_PASS_FILE = r"(?:[`\"'][^`\"'\n]*|\S*)self-review/passes/(?:stack/)?([\w-]+)\.md\S*"
_PASS_BRIEF = re.compile(
    rf"\bapply(?:\s+\w+:?){{0,4}}\s+({_PASS_FILE}(?:\s+(?:and\s+)?{_PASS_FILE})*)", re.IGNORECASE)
"""How a prompt hands over review passes: "Read and apply <its file>", as `fd-self-review` words it,
or several files in a row. A file named anywhere else is one the prompt is about, not one it
runs."""
WHOLE = ("tool", "command", "file", "write")
"""The ways of loading that put a whole file in the session."""


@dataclass(frozen=True)
class Harness:
    """A harness whose sessions can be read."""

    folder: str
    """Its folder in Flight Deck's `tools/`, which local config, the prices and the pass log call it
    by."""
    name: str
    """What a report calls it."""


CLAUDE_CODE = Harness("claude", "Claude Code")


@dataclass(frozen=True)
class SkillLoad:
    """One moment a skill's text entered a session."""

    skill: str
    """The skill's name, as the `Skill` tool and its folder name it."""
    file: str
    """The file loaded, relative to the skill's folder (`SKILL.md`, `refs/style.md`), or "" when a
    shell command named only the skill's folder."""
    at: datetime
    """When it happened, timezone-aware."""
    how: str
    """"tool" (the `Skill` tool), "command" (a slash command), "file" (a file read whole), "write"
    (a file written or edited), "partial" (part of a file read) or "mention" (a shell command
    naming the folder)."""


@dataclass(frozen=True)
class Usage:
    """The tokens one model response used."""

    response_id: Optional[str]
    """The response's id: its blocks can each be a record, all repeating the same usage."""
    model: str
    """The model that wrote it, with " (fast)" after its id when it ran in fast mode, which is
    priced apart."""
    skill: str
    """The skill the harness attributed the response to, or "" when none."""
    at: datetime
    """When the response was recorded, timezone-aware."""
    output_tokens: int
    """Tokens the model wrote, thinking included."""
    input_tokens: int = 0
    """Tokens of context it read that no cache was involved in."""
    cache_read_tokens: int = 0
    """Tokens of context it read from the prompt cache."""
    cache_write_5m_tokens: int = 0
    """Tokens of context it wrote to the prompt cache for five minutes."""
    cache_write_1h_tokens: int = 0
    """Tokens of context it wrote to the prompt cache for an hour."""

    @property
    def context_tokens(self) -> int:
        """All the context it read, whatever the cache did with it."""
        return (self.input_tokens + self.cache_read_tokens + self.cache_write_5m_tokens
                + self.cache_write_1h_tokens)


@dataclass(frozen=True)
class Subagent:
    """What a subagent was started for."""

    kind: str
    """Its type, as the harness names it."""
    description: str
    """The few words the session gave it, else the name the harness did, or "" when it kept neither."""
    passes: tuple[str, ...]
    """The files of `fd-self-review`'s `passes/` its prompt says to apply, or its name does, without
    the extension."""


def transcript_of(session_id: str) -> Optional[Path]:
    """Find a session's own transcript.

    @param session_id: the session's full id.
    @returns the transcript's path, or None when this machine has none.
    """
    return next(PROJECTS_DIR.glob(f"*/{session_id}.jsonl"), None)


def transcripts_written_since(since: datetime) -> Iterator[Path]:
    """Yield every transcript, subagents' included, written to at or after a moment.

    @param since: the earliest last-write time to include, timezone-aware.
    @returns an iterator over transcript paths.
    """
    cutoff = since.timestamp()
    for path in PROJECTS_DIR.rglob("*.jsonl"):
        if path.stat().st_mtime >= cutoff:
            yield path


def read_records(path: Path, markers: tuple[str, ...]) -> Iterator[dict]:
    """Yield a transcript's records whose line holds any of the markers, parsed.

    @param path: the transcript.
    @param markers: substrings that pick the lines worth parsing.
    @returns an iterator over the parsed records.
    """
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if not any(marker in line for marker in markers):
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue  # the last line of a session still writing it


def subagent_of(path: Path) -> Optional[Subagent]:
    """Say what a subagent's transcript was started for.

    @param path: a transcript.
    @returns the subagent, or None when the transcript is a session's own.
    """
    if "subagents" not in path.parts:
        return None
    try:
        started = json.loads(path.with_name(f"{path.stem}.meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        started = {}  # not kept, or cut short as it was written
    if not isinstance(started, dict):
        started = {}
    prompt = next((record.get("message") or {} for record in read_records(path, ('"user"',))
                   if record.get("type") == "user"), {})
    return Subagent(
        kind=started.get("agentType") or "subagent",
        description=started.get("description") or "",
        passes=tuple(dict.fromkeys(name for text in _texts(prompt.get("content"))
                                   for name in passes_in(text))),
    )


def passes_in(prompt: str) -> list[str]:
    """@returns the files of `fd-self-review`'s `passes/` a prompt says to apply, without the
    extension."""
    return [name for brief in _PASS_BRIEF.finditer(prompt)
            for name in re.findall(_PASS_FILE, brief[1])]


def loads_in(record: dict) -> list[SkillLoad]:
    """List the skill loads one record holds.

    A subagent's records are left out: its context isn't the session's.

    @param record: a parsed transcript record.
    @returns the loads, empty for most records.
    """
    if record.get("isSidechain") or "timestamp" not in record:
        return []
    at = parse_time(record["timestamp"])
    content = (record.get("message") or {}).get("content")
    if record.get("type") == "user":
        return [SkillLoad(name, "SKILL.md", at, "command") for name in _commands(content)]
    if record.get("type") != "assistant" or not isinstance(content, list):
        return []
    loads = []
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        tool_input = block.get("input") or {}
        if block.get("name") == "Skill" and tool_input.get("skill"):
            loads.append(SkillLoad(tool_input["skill"], "SKILL.md", at, "tool"))
        elif block.get("name") in _FILE_TOOLS:
            # A skill names a sibling's file as `../<sibling>/…`, and the path can keep the `..`.
            path = posixpath.normpath(str(tool_input.get("file_path", "")))
            found = _SKILL_FILE.search(path)
            if found:
                if block["name"] != "Read":
                    how = "write"
                else:
                    how = "partial" if _partial(tool_input) else "file"
                loads.append(SkillLoad(found.group(1), found.group(2), at, how))
        elif block.get("name") == "Bash":
            for name, file in set(_SKILL_MENTION.findall(str(tool_input.get("command", "")))):
                name, _, file = posixpath.normpath(f"{name}/{file}").partition("/")
                if name != "..":
                    loads.append(SkillLoad(name, file, at, "mention"))
    return loads


def usage_in(record: dict) -> Optional[Usage]:
    """Read the token use one record holds.

    @param record: a parsed transcript record.
    @returns its usage, or None when it isn't a model response that records one.
    """
    message = record.get("message") or {}
    usage = message.get("usage")
    if record.get("type") != "assistant" or "timestamp" not in record:
        return None
    if not isinstance(usage, dict):
        return None
    written = usage.get("cache_creation_input_tokens") or 0
    # A record that doesn't say how long a write is kept counts as the default, five minutes.
    for_an_hour = (usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0
    return Usage(
        response_id=message.get("id") or record.get("requestId"),
        model=(message.get("model") or "") + (" (fast)" if usage.get("speed") == "fast" else ""),
        skill=record.get("attributionSkill") or "",
        at=parse_time(record["timestamp"]),
        output_tokens=usage.get("output_tokens") or 0,
        input_tokens=usage.get("input_tokens") or 0,
        cache_read_tokens=usage.get("cache_read_input_tokens") or 0,
        cache_write_5m_tokens=max(written - for_an_hour, 0),
        cache_write_1h_tokens=for_an_hour,
    )


def parse_time(value: str) -> datetime:
    """Parse a transcript timestamp.

    @param value: an ISO 8601 time, as transcripts write it (`2026-12-07T23:06:29.153Z`).
    @returns the time, timezone-aware.
    """
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _partial(tool_input: dict) -> bool:
    """Say whether a file tool call read only part of its file."""
    return tool_input.get("offset") is not None or tool_input.get("limit") is not None


def _texts(content: object) -> list[str]:
    """List the texts in a message's content, tool results left out."""
    return [content] if isinstance(content, str) else [
        block.get("text", "")
        for block in content or []
        if isinstance(block, dict) and block.get("type") == "text"
    ]


def _commands(content: object) -> list[str]:
    """Name the slash commands a typed prompt ran. A tool result quoting the tag doesn't count."""
    return [
        name
        for text in _texts(content)
        if text.lstrip().startswith("<command-")
        for name in _COMMAND.findall(text)
    ]
