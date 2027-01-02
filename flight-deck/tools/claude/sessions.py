"""Claude Code's session operations: all those `tools/session_ops.py` describes.

Its sessions are the rows of `claude agents --json --all` with `kind` "background"; a stopped or
finished one has `state` "done". Each has a job folder, `~/.claude/jobs/<id>/`, whose `state.json`
records the folder it was launched in (`cwd`). The listing's `cwd` follows an `EnterWorktree`, so a
resume runs from the job's. Paused for the day means the job folder holds `fd-eod`'s note,
`tmp/eod-resume.md`. A session starts or resumes in the background only in a folder the user
trusted, as `~/.claude.json` records it, keyed on a repo's top for a folder inside one. The
version a session runs is its process's binary, `…/claude/versions/<version>`, which `lsof` names:
the job's `state.json` keeps the one it started on (`cliVersion`), which a respawn doesn't rewrite.

The records Claude Code doesn't document are each written by one script, which this runs: the
session's name by `fd-session-name`'s `name.py`, the pins by its `pin.py`. Seen on 2.1.346.

What a session is doing comes from its job's `state.json` too, as `fd-respawn`'s `status.py` reads
it: `state` "blocked" when its turn ended on a question, which is in `needsAsk`; "done" or
"stopped" once it's finished; else "working", with `tempo` "active" while a turn runs, and "blocked"
while the turn waits for an approval, which `needs` names and the listing's `status` "waiting" says
too. `updatedAt` stays as it is between turns (seen on 2.1.358). The listing also has the
interactive sessions, each open in a terminal of its own, which `claude attach` can't reach.

A session's conversation is its transcript, `~/.claude/projects/<folder>/<session id>.jsonl`, whose
folder is named for the one it started in, where `claude --resume` belongs. Each record
says the folder it was written in (`cwd`) and how the session was run (`entrypoint`: "cli", or
"sdk-cli" for `claude -p`). The name the user gave it is a `custom-title` record, the one Claude
Code made up an `ai-title`, and its last prompt a `last-prompt`. What happens in a turn has a
`timestamp`; what Claude Code adds as the session closes doesn't. Seen on 2.1.358.
"""

import json
import os
import re
import subprocess
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Optional

_TOOLS = Path(__file__).resolve().parent.parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))
from session_ops import (DONE, IDLE, NEEDS_YOU, UNKNOWN, WORKING, Outcome, Session, Sessions,  # noqa: E402
                         Strip, changed_since, log_ends, moved_to, runs)

COMMAND = "claude"
"""The command that says Claude Code is installed."""

SCRIPTS = Path(__file__).resolve().parent / "skills" / "fd-session-name"
"""Where the scripts that write Claude Code's undocumented records live."""

_STARTED = re.compile(r"backgrounded\W+([0-9a-f]{6,})\b")
"""What `claude --bg` prints as it starts or resumes a session: `backgrounded · <id> · <name>`."""

_VERSION = re.compile(r"/claude/versions/([^/\s]+)")
"""Where a Claude Code binary's path says its version."""

Runner = Callable[[list[str], Optional[Path]], subprocess.CompletedProcess]
"""Runs `claude` with the arguments, in the folder when one's given."""

ProgramFiles = Callable[[list[str]], str]
"""Says which program files the processes with these ids run, as `lsof -Fn` does: a `p<id>` line
for each, then an `n<path>` line per file."""


def run_claude(args: list[str], cwd: Optional[Path]) -> subprocess.CompletedProcess:
    """Run the `claude` command: the `Runner` outside tests."""
    return subprocess.run(["claude", *args], cwd=cwd, capture_output=True, text=True,
                          timeout=120)


def lsof_program_files(pids: list[str]) -> str:
    """Ask `lsof` which program files the processes run: the `ProgramFiles` outside tests. "" when
    it isn't installed or doesn't answer, so no session's version is known."""
    try:
        return subprocess.run(["lsof", "-p", ",".join(pids), "-a", "-d", "txt", "-Fn"],
                              capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


class Harness(Sessions):
    """Claude Code's background sessions."""

    harness = "Claude Code"
    folders = (".claude",)
    view_command = ("claude", "agents")

    def __init__(self, home: Optional[Path] = None, claude: Runner = run_claude,
                 program_files: ProgramFiles = lsof_program_files) -> None:
        self.home = home or Path.home()
        self.config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or self.home / ".claude")
        self.jobs = self.config / "jobs"
        self.claude = claude
        self.program_files = program_files

    def list(self) -> Optional[list[Session]]:
        run = self.claude(["agents", "--json", "--all"], None)
        try:
            rows = json.loads(run.stdout) if run.returncode == 0 else None
        except ValueError:
            rows = None
        if not isinstance(rows, list):
            raise RuntimeError(f"`claude agents` failed: {said(run)}")
        pins = self.pinned()
        rows = [row for row in rows if row.get("kind") == "background"
                and (row.get("state") or row.get("status")) != "done"
                and re.fullmatch(r"[\w-]+", row.get("id") or "")]
        versions = self.versions([str(row["pid"]) for row in rows if row.get("pid")])
        found = []
        for row in rows:
            job = row["id"]
            try:
                state = json.loads((self.jobs / job / "state.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}
            note = self.eod_note(job)
            found.append(Session(
                name=row.get("name") or state.get("name") or job, job=job,
                session_id=row.get("sessionId") or state.get("sessionId") or "",
                cwd=Path(state.get("cwd") or row.get("cwd") or self.home),
                running=bool(row.get("pid")),
                busy=row.get("state") == "working" or row.get("status") == "busy",
                pinned=job in pins, note=note if note.is_file() else None,
                version=versions.get(str(row.get("pid")))))
        return found

    def strips(self) -> Optional["list[Strip]"]:
        found = []
        for row in self.rows():
            if row.get("kind") == "interactive":
                found.append(Strip(self.key, row.get("sessionId") or "", row.get("name") or "",
                                   {"busy": WORKING, "waiting": NEEDS_YOU}.get(row.get("status"), IDLE),
                                   cwd=Path(row["cwd"]) if row.get("cwd") else None,
                                   updated=started(row), openable=False))
                continue
            job = row.get("id") or ""
            if row.get("kind") != "background" or not re.fullmatch(r"[\w-]+", job):
                continue
            try:
                state = json.loads((self.jobs / job / "state.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}
            recorded = state.get("state") or row.get("state") or ""
            question = str((state.get("needsAsk") or {}).get("text") or state.get("needs") or "")
            waits = row.get("status") == "waiting" or (recorded == "working" and state.get("tempo") == "blocked")
            if row.get("status") == "busy":
                status = WORKING  # the listing says so before its job's record does
            elif recorded == "blocked" or waits:
                status = NEEDS_YOU
            elif recorded in ("done", "stopped"):
                status = DONE
            elif state.get("tempo") == "active":
                status = WORKING
            else:
                status = IDLE
            cwd, now = state.get("cwd") or row.get("cwd"), row.get("cwd")
            found.append(Strip(self.key, job, row.get("name") or state.get("name") or job, status,
                               cwd=Path(cwd) if cwd else None,
                               asks=question if status == NEEDS_YOU else str(state.get("detail") or ""),
                               updated=parse_time(state.get("updatedAt")) or started(row),
                               session_id=str(row.get("sessionId") or state.get("sessionId") or ""),
                               mid_turn=waits or state.get("tempo") == "active" or row.get("status") == "busy",
                               paused=recorded != "done" and self.eod_note(job).is_file(),
                               moved_to=Path(now) if now and now != cwd else None))
        return found

    def eod_note(self, job: str) -> Path:
        """@returns where a session's end-of-day note is, while it's paused for the day."""
        return self.jobs / job / "tmp" / "eod-resume.md"

    def rows(self) -> "list[dict]":
        """@returns `claude agents --json --all`'s rows.

        @raises RuntimeError: when it fails, or prints something else.
        """
        run = self.claude(["agents", "--json", "--all"], None)
        try:
            rows = json.loads(run.stdout) if run.returncode == 0 else None
        except ValueError:
            rows = None
        if not isinstance(rows, list):
            raise RuntimeError(f"`claude agents` failed: {said(run)}")
        return [row for row in rows if isinstance(row, dict)]

    def open_command(self, strip: Strip) -> Optional["list[str]"]:
        return ["claude", "attach", strip.id] if strip.openable else None

    def skill_prompt(self, skill: str, request: str) -> str:
        return f"/{skill} {request}".strip()

    def handoff_command(self, strip: Strip, request: str) -> Optional["list[str]"]:
        """A copy, `--fork-session`, so the session itself is neither interrupted nor changed, and one
        that isn't kept."""
        if not strip.session_id:
            return None
        return ["claude", "-p", "--resume", strip.session_id, "--fork-session", "--no-session-persistence", request]

    def recent(self, since: float, live: bool = True) -> "Iterator[Strip]":
        listed, unlisted = {}, DONE
        try:
            for strip in (self.strips() if live else None) or []:  # one in a terminal of its own is listed by its session id
                conversation = strip.session_id or strip.id
                if conversation not in listed or runs(strip) > runs(listed[conversation]):
                    listed[conversation] = strip
        except (RuntimeError, OSError, subprocess.SubprocessError):
            unlisted = UNKNOWN  # the transcripts say the rest
        for at, log in changed_since(self.config / "projects", "*/*.jsonl", since):
            head, tail = log_ends(log)
            start = next((record["cwd"] for record in head if record.get("cwd")), None)
            if not start or not any(record.get("type") in ("user", "last-prompt") for record in head + tail):
                continue
            run_by = next((str(record["entrypoint"]) for record in [*reversed(tail), *reversed(head)]
                           if record.get("entrypoint")), "")
            if run_by.startswith("sdk") or any(record.get("isSidechain") for record in head):
                continue
            strip = listed.get(log.stem) or Strip(self.key, log.stem, "", unlisted)
            # Closing it writes to its transcript too, in records without a time.
            at = next((parse_time(record["timestamp"]) for record in reversed(tail) if record.get("timestamp")), None) or at
            if at < since:
                continue
            last = strip.workplace or next((Path(record["cwd"]) for record in reversed(tail) if record.get("cwd")), None)
            yield replace(strip, name=strip.name or titled(head, tail) or log.stem[:8], cwd=Path(start),
                          updated=at, session_id=log.stem, moved_to=moved_to(Path(start), last), log=log)

    def logs(self, since: float) -> "Iterator[Path]":
        return (log for _, log in changed_since(self.config / "projects", "*/*.jsonl", since))

    def carry_on_command(self, name: str, prompt: str) -> Optional["list[str]"]:
        return ["claude", "-n", name, prompt]

    def reopen_command(self, strip: Strip) -> str:
        return f"claude --resume {strip.session_id}"

    # Quoted: in this class, `list` is the method above, and Python before 3.14 reads an
    # annotation when it defines the method.
    def versions(self, pids: "list[str]") -> dict[str, str]:
        """@returns the Claude Code version each process runs, by its id, from its binary's path;
        one whose binary isn't a Claude Code version is left out."""
        if not pids:
            return {}
        found: dict[str, str] = {}
        pid = ""
        for line in self.program_files(pids).splitlines():
            if line.startswith("p"):
                pid = line[1:]
                continue
            version = _VERSION.search(line) if line.startswith("n") else None
            if version:
                found.setdefault(pid, version[1])
        return found

    def this_session(self) -> str:
        job_dir = os.environ.get("CLAUDE_JOB_DIR")
        return Path(job_dir).name if job_dir else ""

    def installed_version(self) -> Optional[str]:
        run = self.claude(["--version"], None)
        words = run.stdout.split() if run.returncode == 0 else []
        if not words:
            raise RuntimeError(f"`claude --version` failed: {said(run)}")
        return words[0]

    def stop(self, session: Session, dry: bool = False) -> Outcome:
        what = f"{session.name} ({session.job})"
        if dry:
            return Outcome(True, f"would stop {what}")
        run = self.claude(["stop", session.job], None)
        return Outcome(True, f"stopped {what}") if run.returncode == 0 else \
            Outcome(False, f"couldn't stop {what}: {said(run)}")

    def start(self, name: str, folder: Path, prompt: str, dry: bool = False) -> Outcome:
        why = self.cant_launch(folder)
        if why:
            return Outcome(False, f"can't start {name} in {folder}: {why}")
        if dry:
            return Outcome(True, f"would start {name} in {folder}")
        run = self.claude(["--bg", "-n", name, prompt], folder)
        if run.returncode != 0:
            return Outcome(False, f"couldn't start {name} in {folder}: {said(run)}")
        found = _STARTED.search(run.stdout + run.stderr)
        job = found[1] if found else self.job_named(name)
        return Outcome(True, f"started {name} ({job or 'its id not shown'}) in {folder}", job)

    def resume(self, session: Session, message: str, dry: bool = False) -> Outcome:
        what = f"{session.name} ({session.job})"
        why = "its session id isn't known" if not session.session_id \
            else self.cant_launch(session.cwd)
        if why:
            return Outcome(False, f"can't resume {what} in {session.cwd}: {why}")
        if dry:
            return Outcome(True, f"would resume {what} in {session.cwd}, with a message")
        # The message goes as an argument, never through a shell, which would read its quotes.
        run = self.claude(["--bg", "--resume", session.session_id, message], session.cwd)
        return Outcome(True, f"resumed {what} with a message") if run.returncode == 0 else \
            Outcome(False, f"couldn't resume {what}: {said(run)}")

    def rename(self, session: Session, name: str, dry: bool = False) -> Outcome:
        if dry:
            return Outcome(True, f"would rename {session.name} ({session.job}) to {name}")
        run = self.script("name.py", name, "--force",
                          CLAUDE_JOB_DIR=str(self.jobs / session.job))
        return Outcome(run.returncode == 0, said(run))

    def carry_pin(self, old: Session, job: str, dry: bool = False) -> Outcome:
        if not old.pinned:
            return Outcome(True, f"{old.name} wasn't pinned")
        if not job:
            return Outcome(False, f"{old.name} was pinned, and its new session's id isn't known")
        if dry:
            return Outcome(True, f"would carry {old.name}'s pin from {old.job} to {job}")
        run = self.script("pin.py", "carry", old.job, job, "--was-pinned")
        return Outcome(run.returncode == 0, said(run))

    def pinned(self) -> set[str]:
        """@returns the pinned job ids.

        @raises RuntimeError: when they can't be read, such as after a change to their format.
        """
        run = self.script("pin.py", "pinned")
        if run.returncode != 0:
            raise RuntimeError(said(run))
        return set(run.stdout.split())

    def job_named(self, name: str) -> str:
        """@returns the id of the one session with that name; "" when there isn't exactly one."""
        try:
            jobs = [s.job for s in self.list() or [] if s.name == name]
        except RuntimeError:
            return ""
        return jobs[0] if len(jobs) == 1 else ""

    def cant_launch(self, folder: Path) -> str:
        """@returns why a session can't start or resume in the background in `folder`; "" when it
        can. The user trusts a folder once, in an interactive session there; never their home."""
        if not folder.is_dir():
            return "the folder isn't there"
        try:
            config = json.loads((self.home / ".claude.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            config = {}
        projects = config.get("projects") if isinstance(config, dict) else None
        top = subprocess.run(["git", "-C", str(folder), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True).stdout.strip()
        keys = {str(folder), str(folder.resolve())} | ({top} if top else set())
        accepted = {key for key, project in (projects or {}).items()
                    if isinstance(project, dict) and project.get("hasTrustDialogAccepted")}
        trusted = folder.resolve() != self.home.resolve() and bool(keys & accepted)
        return "" if trusted else "Claude Code doesn't trust it yet"

    def script(self, name: str, *args: str, **env: str) -> subprocess.CompletedProcess:
        """Run one of the scripts that write Claude Code's records, on this harness's folder."""
        return subprocess.run([sys.executable, "-I", str(SCRIPTS / name), *args],
                              capture_output=True, text=True,
                              env={**os.environ, "CLAUDE_CONFIG_DIR": str(self.config), **env})


def titled(head: list[dict], tail: list[dict]) -> str:
    """@returns what a transcript calls its session: the name the user gave it, else the one Claude
    Code did, else its last prompt; "" when it has none of them.

    @param head: the records at its start.
    @param tail: those at its end, where Claude Code writes the titles again as the session goes on.
    """
    records = [*reversed(tail), *reversed(head)]
    for field in ("customTitle", "aiTitle", "lastPrompt"):
        for record in records:
            if record.get(field):
                return str(record[field])
    return ""


def parse_time(value: object) -> Optional[float]:
    """@returns an ISO 8601 time as seconds since the epoch; None when it isn't one."""
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def started(row: dict) -> Optional[float]:
    """@returns when a listed session started, in seconds since the epoch, when the row says."""
    at = row.get("startedAt")
    return at / 1000 if isinstance(at, (int, float)) else None


def said(run: subprocess.CompletedProcess) -> str:
    """@returns the last line a command printed, which says how it went."""
    lines = (run.stdout + "\n" + run.stderr).strip().splitlines()
    return lines[-1].strip() if lines else f"exit code {run.returncode}"
