#!/usr/bin/env python3
"""Tests for Claude Code's session operations and the pin they carry. Run: `python3 <this file>`.

The `claude` and `lsof` commands are fakes; `name.py` and `pin.py` run for real, on a home of the
test's own.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Optional
from unittest import mock

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))
import session_ops  # noqa: E402

claude_sessions = session_ops.load(Path(__file__).with_name("sessions.py"))
PIN = Path(__file__).parent / "skills" / "fd-session-name" / "pin.py"


class FakeClaude:
    """Stands in for the `claude` command: answers `agents` with the rows it holds, and `--bg`
    with the line Claude Code prints, and records every call."""

    def __init__(self, rows: list[dict], started: str = "c0ffee01",
                 version: str = "2.1.347") -> None:
        self.rows = rows
        self.started = started
        self.version = version
        self.calls: list[tuple[list[str], object]] = []
        self.fail = False

    def __call__(self, args: list[str], cwd: object) -> subprocess.CompletedProcess:
        self.calls.append((args, cwd))
        if self.fail:
            return subprocess.CompletedProcess(args, 1, "", "Error: not trusted")
        out = json.dumps(self.rows) if args[0] == "agents" else ""
        if args[0] == "--bg":
            out = f"backgrounded · {self.started} · {args[2] if args[1] == '-n' else 'x'}\n"
        if args[0] == "--version":
            out = f"{self.version} (Claude Code)\n"
        return subprocess.CompletedProcess(args, 0, out, "")


class FakeLsof:
    """Stands in for `lsof`: answers with the listing it holds, and records the process ids it was
    asked about."""

    def __init__(self, listing: str = "") -> None:
        self.listing = listing
        self.asked: list[list[str]] = []

    def __call__(self, pids: list[str]) -> str:
        self.asked.append(pids)
        return self.listing


def row(job: str, name: str, **extra) -> dict:
    """@returns a row as `claude agents --json --all` lists a background session."""
    return {"id": job, "name": name, "kind": "background", "sessionId": f"{job}-0000",
            "cwd": "/elsewhere", "state": "blocked", "status": "idle", "pid": 123, **extra}


class HarnessTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name).resolve()
        self.jobs = self.home / ".claude" / "jobs"
        self.env = mock.patch.dict(os.environ)
        self.env.start()
        for key in ("CLAUDE_CONFIG_DIR", "CLAUDE_JOB_DIR"):
            os.environ.pop(key, None)
        self.folder = self.home / "code" / "project"
        self.folder.mkdir(parents=True)

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def job(self, job: str, name: str, cwd: Path, paused: bool = False, **state) -> None:
        folder = self.jobs / job
        (folder / "tmp").mkdir(parents=True)
        (folder / "state.json").write_text(json.dumps(
            {"name": name, "nameSource": "user", "sessionId": f"{job}-0000", "cwd": str(cwd),
             **state}))
        if paused:
            (folder / "tmp" / "eod-resume.md").write_text("next: the watch\n")

    def pins(self, *jobs: str) -> None:
        self.jobs.mkdir(parents=True, exist_ok=True)
        (self.jobs / "pins.json").write_text(json.dumps(list(jobs), indent=2))

    def trust(self, folder: Path) -> None:
        (self.home / ".claude.json").write_text(json.dumps(
            {"projects": {str(folder): {"hasTrustDialogAccepted": True}}}))

    def harness(self, claude: FakeClaude, lsof: Optional[FakeLsof] = None):
        return claude_sessions.Harness(home=self.home, claude=claude,
                                       program_files=lsof or FakeLsof())

    def session(self, **fields):
        base = dict(name="area-lead", job="aaaa1111", session_id="aaaa1111-0000", cwd=self.folder,
                    running=True, busy=False, pinned=False, note=None)
        return session_ops.Session(**{**base, **fields})

    def test_the_listing_has_what_each_session_is_doing_and_where_it_started(self) -> None:
        # Arrange
        self.job("aaaa1111", "area-lead", self.folder, paused=True)
        self.job("bbbb2222", "task-b", self.folder)
        self.pins("aaaa1111")
        claude = FakeClaude([row("aaaa1111", "area-lead"),
                             row("bbbb2222", "task-b", state="working", status="busy"),
                             row("cccc3333", "old-task", state="done", status=None, pid=None),
                             {**row("dddd4444", "a-terminal"), "kind": "interactive"}])

        # Act
        found = self.harness(claude).list()

        # Assert
        self.assertEqual([(s.name, s.cwd, s.busy, s.paused, s.pinned) for s in found],
                         [("area-lead", self.folder, False, True, True),
                          ("task-b", self.folder, True, False, False)])
        self.assertEqual(found[0].note, self.jobs / "aaaa1111" / "tmp" / "eod-resume.md")

    def test_each_session_runs_the_version_its_binary_names_not_the_one_it_started_on(
            self) -> None:
        # Arrange
        self.job("aaaa1111", "area-lead", self.folder, cliVersion="2.1.300")
        self.job("bbbb2222", "task-b", self.folder)
        self.job("cccc3333", "task-c", self.folder, paused=True, cliVersion="2.1.300")
        self.pins()
        claude = FakeClaude([row("aaaa1111", "area-lead", pid=101),
                             row("bbbb2222", "task-b", pid=202),
                             row("cccc3333", "task-c", pid=None)])
        lsof = FakeLsof("p101\nftxt\nn/opt/claude/versions/2.1.347\nftxt\n"
                        "n/usr/lib/dyld\np202\nftxt\nn/usr/local/bin/node\n")

        # Act
        found = self.harness(claude, lsof).list()

        # Assert
        self.assertEqual([(s.name, s.version) for s in found],
                         [("area-lead", "2.1.347"), ("task-b", None), ("task-c", None)])
        self.assertEqual(lsof.asked, [["101", "202"]])

    def test_the_installed_version_is_the_first_word_claude_version_prints(self) -> None:
        # Arrange
        claude = FakeClaude([], version="2.1.347")

        # Act
        installed = self.harness(claude).installed_version()

        # Assert
        self.assertEqual(installed, "2.1.347")
        self.assertEqual(claude.calls, [(["--version"], None)])

    def test_a_version_check_that_fails_says_why_rather_than_naming_none(self) -> None:
        # Arrange
        claude = FakeClaude([])
        claude.fail = True

        # Act, Assert
        with self.assertRaisesRegex(RuntimeError, "not trusted"):
            self.harness(claude).installed_version()

    def test_a_listing_that_fails_says_why_rather_than_finding_nothing(self) -> None:
        # Arrange
        claude = FakeClaude([])
        claude.fail = True

        # Act, Assert
        with self.assertRaisesRegex(RuntimeError, "not trusted"):
            self.harness(claude).list()

    def test_a_start_names_the_session_and_says_its_new_id(self) -> None:
        # Arrange
        self.trust(self.folder)
        claude = FakeClaude([])

        # Act
        started = self.harness(claude).start("area-lead", self.folder, "/fd-own acme area")

        # Assert
        self.assertEqual((started.done, started.job), (True, "c0ffee01"))
        self.assertEqual(claude.calls, [(["--bg", "-n", "area-lead", "/fd-own acme area"],
                                         self.folder)])

    def test_a_folder_claude_code_doesnt_trust_is_refused_before_anything_starts(self) -> None:
        # Arrange
        claude = FakeClaude([])

        # Act
        started = self.harness(claude).start("area-lead", self.folder, "/fd-own acme area")
        home = self.harness(claude).start("area-lead", self.home, "/fd-own acme area")

        # Assert
        self.assertFalse(started.done or home.done)
        self.assertIn("doesn't trust it", started.says)
        self.assertEqual(claude.calls, [])

    def test_a_dry_run_checks_the_folder_and_changes_nothing(self) -> None:
        # Arrange
        self.trust(self.folder)
        claude = FakeClaude([])
        harness = self.harness(claude)
        session = self.session(pinned=True)

        # Act
        outcomes = [harness.start("area-lead", self.folder, "/fd-own acme area", dry=True),
                    harness.stop(session, dry=True), harness.resume(session, "hi", dry=True),
                    harness.rename(session, "area-lead-retired", dry=True),
                    harness.carry_pin(session, "c0ffee01", dry=True)]

        # Assert
        self.assertTrue(all(outcome.done for outcome in outcomes))
        self.assertEqual(claude.calls, [])

    def test_a_resume_runs_from_the_launch_folder_and_passes_the_message_whole(self) -> None:
        # Arrange
        self.trust(self.folder)
        claude = FakeClaude([])
        message = 'From the Air Boss: "stay paused", and don\'t run $(anything)\n- a change'

        # Act
        resumed = self.harness(claude).resume(self.session(), message)

        # Assert
        self.assertTrue(resumed.done)
        self.assertEqual(claude.calls, [(["--bg", "--resume", "aaaa1111-0000", message],
                                         self.folder)])

    def test_a_rename_goes_through_name_py_over_a_name_the_user_gave(self) -> None:
        # Arrange
        self.job("aaaa1111", "area-lead", self.folder)

        # Act
        renamed = self.harness(FakeClaude([])).rename(self.session(), "area-lead-retired")

        # Assert
        state = json.loads((self.jobs / "aaaa1111" / "state.json").read_text())
        self.assertTrue(renamed.done, renamed.says)
        self.assertEqual((state["name"], state["nameSource"]), ("area-lead-retired", "user"))

    def test_a_pin_moves_to_the_new_session_in_its_place(self) -> None:
        # Arrange
        self.pins("eeee5555", "aaaa1111", "ffff6666")

        # Act
        carried = self.harness(FakeClaude([])).carry_pin(self.session(pinned=True), "c0ffee01")

        # Assert
        self.assertTrue(carried.done, carried.says)
        self.assertEqual(json.loads((self.jobs / "pins.json").read_text()),
                         ["eeee5555", "c0ffee01", "ffff6666"])

    def test_a_pin_read_before_the_stop_is_carried_though_the_list_lost_it(self) -> None:
        # Arrange
        self.pins("eeee5555")

        # Act
        carried = self.harness(FakeClaude([])).carry_pin(self.session(pinned=True), "c0ffee01")

        # Assert
        self.assertTrue(carried.done, carried.says)
        self.assertEqual(json.loads((self.jobs / "pins.json").read_text()),
                         ["eeee5555", "c0ffee01"])

    def test_a_session_that_wasnt_pinned_leaves_the_pins_alone(self) -> None:
        # Arrange
        self.pins("eeee5555")

        # Act
        carried = self.harness(FakeClaude([])).carry_pin(self.session(), "c0ffee01")

        # Assert
        self.assertTrue(carried.done)
        self.assertEqual(json.loads((self.jobs / "pins.json").read_text()), ["eeee5555"])

    def test_this_session_is_the_job_folder_it_runs_from(self) -> None:
        # Arrange
        os.environ["CLAUDE_JOB_DIR"] = str(self.jobs / "aaaa1111")

        # Act
        mine = self.harness(FakeClaude([])).this_session()

        # Assert
        self.assertEqual(mine, "aaaa1111")


class StripsTest(HarnessTest):
    """What Flight Control's board shows of Claude Code's sessions."""

    def test_each_session_shows_what_its_job_records_it_doing(self) -> None:
        # Arrange
        self.job("aaaa1111", "asks", self.folder, state="blocked", needsAsk={"text": "Merge it?"},
                 updatedAt="2026-12-14T10:00:00Z")
        self.job("bbbb2222", "turning", self.folder, state="working", tempo="active", detail="testing")
        self.job("cccc3333", "waiting", self.folder, state="working", tempo="idle")
        self.job("dddd4444", "finished", self.folder, state="done")
        self.job("eeee5555", "stopped", self.folder, state="stopped")
        claude = FakeClaude([row(job, "x") for job in
                             ("aaaa1111", "bbbb2222", "cccc3333", "dddd4444", "eeee5555")])
        harness = self.harness(claude)
        harness.key = "claude"

        # Act
        found = harness.strips()

        # Assert
        self.assertEqual([(s.harness, s.id, s.status, s.asks, s.cwd) for s in found],
                         [("claude", "aaaa1111", "needs you", "Merge it?", self.folder),
                          ("claude", "bbbb2222", "working", "testing", self.folder),
                          ("claude", "cccc3333", "idle", "", self.folder),
                          ("claude", "dddd4444", "done", "", self.folder),
                          ("claude", "eeee5555", "done", "", self.folder)])
        self.assertEqual(found[0].updated, 1797242400.0)

    def test_a_session_waiting_for_an_approval_needs_you_in_the_middle_of_its_turn(self) -> None:
        # Arrange: as Claude Code records them, one paused in its turn and one whose turn ended on a question.
        self.job("aaaa1111", "approve", self.folder, state="working", tempo="blocked", needs="approve Bash: touch x")
        self.job("bbbb2222", "asks", self.folder, state="blocked", tempo="blocked", needsAsk={"text": "Red or blue?"})
        self.job("cccc3333", "turning", self.folder, state="working", tempo="active")
        self.job("dddd4444", "answered", self.folder, state="blocked", needsAsk={"text": "Red or blue?"})
        self.job("eeee5555", "approved", self.folder, state="working", tempo="blocked", needs="approve Bash: touch x")
        in_a_tab = {"kind": "interactive", "sessionId": "1234-abcd", "name": "in-a-tab", "status": "waiting"}
        claude = FakeClaude([row("aaaa1111", "approve", status="waiting"), row("bbbb2222", "asks"),
                             row("cccc3333", "turning", state="working"), in_a_tab,
                             row("dddd4444", "answered", status="busy"), row("eeee5555", "approved", status="busy")])

        # Act
        found = self.harness(claude).strips()

        # Assert
        self.assertEqual([(s.name, s.status, s.mid_turn) for s in found],
                         [("approve", "needs you", True), ("asks", "needs you", False), ("turning", "working", True),
                          ("in-a-tab", "needs you", False), ("answered", "working", True),
                          ("approved", "working", True)])
        self.assertEqual([s.asks for s in found[:2]], ["approve Bash: touch x", "Red or blue?"])

    def test_a_session_with_an_end_of_day_note_is_paused_until_its_done(self) -> None:
        # Arrange: a paused one's process can stop overnight
        self.job("aaaa1111", "paused", self.folder, paused=True, state="working", tempo="idle")
        self.job("bbbb2222", "stopped", self.folder, paused=True, state="stopped")
        self.job("cccc3333", "finished", self.folder, paused=True, state="done")
        self.job("dddd4444", "awake", self.folder, state="working", tempo="idle")
        claude = FakeClaude([row(job, "x") for job in ("aaaa1111", "bbbb2222", "cccc3333", "dddd4444")])

        # Act
        found = self.harness(claude).strips()

        # Assert
        self.assertEqual([s.paused for s in found], [True, True, False, False])

    def test_a_session_that_entered_a_worktree_works_there_and_started_elsewhere(self) -> None:
        # Arrange: its job records where it was launched, and the listing where it is now.
        tree = self.folder / "tree"
        self.job("aaaa1111", "moved", self.folder, state="working", tempo="idle")
        self.job("bbbb2222", "stayed", self.folder, state="working", tempo="idle")
        claude = FakeClaude([{**row("aaaa1111", "moved"), "cwd": str(tree)},
                             {**row("bbbb2222", "stayed"), "cwd": str(self.folder)}])

        # Act
        found = self.harness(claude).strips()

        # Assert
        self.assertEqual([(s.cwd, s.moved_to, s.workplace) for s in found],
                         [(self.folder, tree, tree), (self.folder, None, self.folder)])

    def test_a_session_open_in_a_terminal_is_shown_but_not_opened_from_here(self) -> None:
        # Arrange
        terminal = {"kind": "interactive", "sessionId": "1234-abcd", "name": "in-a-tab",
                    "cwd": str(self.folder), "status": "busy", "startedAt": 1797415200000}
        harness = self.harness(FakeClaude([terminal]))

        # Act
        found = harness.strips()

        # Assert
        self.assertEqual([(s.id, s.name, s.status, s.openable, s.updated) for s in found],
                         [("1234-abcd", "in-a-tab", "working", False, 1797415200.0)])
        self.assertIsNone(harness.open_command(found[0]))

    def test_a_background_session_opens_with_claude_attach(self) -> None:
        # Arrange
        self.job("aaaa1111", "area-lead", self.folder, state="working")
        harness = self.harness(FakeClaude([row("aaaa1111", "area-lead")]))

        # Act
        command = harness.open_command(harness.strips()[0])

        # Assert
        self.assertEqual(command, ["claude", "attach", "aaaa1111"])

    def test_a_copy_of_a_session_writes_its_handoff_and_isnt_kept(self) -> None:
        # Arrange
        self.job("aaaa1111", "area-lead", self.folder, state="working")
        harness = self.harness(FakeClaude([row("aaaa1111", "area-lead")]))
        [strip] = harness.strips()

        # Act
        command = harness.handoff_command(strip, "Write it")

        # Assert
        self.assertEqual(command, ["claude", "-p", "--resume", "aaaa1111-0000", "--fork-session",
                                   "--no-session-persistence", "Write it"])

    def transcript(self, session: str, *records: dict, folder: str = "-work-app", at: float = 1000) -> Path:
        """Write a session's transcript, last changed at a time. @returns it."""
        log = self.home / ".claude" / "projects" / folder / f"{session}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("".join(json.dumps(record) + "\n" for record in records))
        os.utime(log, (at, at))
        return log

    def asked(self, **extra) -> dict:
        return {"type": "user", "cwd": str(self.folder), "entrypoint": "cli", "isSidechain": False, **extra}

    def test_every_session_the_user_opened_can_be_carried_on_closed_ones_too(self) -> None:
        # Arrange
        self.job("aaaa1111", "area-lead", self.folder, state="blocked", tempo="blocked")
        tab = {"kind": "interactive", "sessionId": "in-a-tab", "name": "tidy-up", "cwd": str(self.folder),
               "status": "busy", "pid": 9}
        claude = FakeClaude([row("aaaa1111", "area-lead", cwd=str(self.folder)), tab])
        named = self.transcript("closed", {"type": "ai-title", "aiTitle": "Made up"}, self.asked(),
                                {"type": "custom-title", "customTitle": "first name"},
                                {"type": "custom-title", "customTitle": "fix-login"}, at=4000)
        self.transcript("aaaa1111-0000", self.asked(), at=3000)
        self.transcript("in-a-tab", self.asked(), at=2000)
        self.transcript("untitled", self.asked(), {"type": "last-prompt", "lastPrompt": "Fix it"}, at=1500)
        self.transcript("script", self.asked(entrypoint="sdk-cli"))
        self.transcript("never-asked", {"type": "mode", "cwd": str(self.folder)})
        self.transcript("subagent", self.asked(isSidechain=True))
        self.transcript("before", self.asked(), at=10)

        # Act
        found = list(self.harness(claude).recent(100))

        # Assert
        self.assertEqual([(strip.name, strip.id, strip.session_id, strip.updated, strip.status, strip.openable)
                          for strip in found],
                         [("fix-login", "closed", "closed", 4000, "done", True),
                          ("area-lead", "aaaa1111", "aaaa1111-0000", 3000, "needs you", True),
                          ("tidy-up", "in-a-tab", "in-a-tab", 2000, "working", False),
                          ("Fix it", "untitled", "untitled", 1500, "done", True)])
        self.assertEqual((found[0].log, found[0].cwd), (named, self.folder))

    def test_of_a_conversation_listed_twice_the_one_that_runs_counts(self) -> None:
        # Arrange: a stopped job, and the terminal or the job that resumed its conversation
        self.transcript("the-talk", self.asked())
        stopped = row("aaaa1111", "fix-login", sessionId="the-talk", state="stopped")
        tab = {"kind": "interactive", "sessionId": "the-talk", "name": "fix-login", "status": "idle", "pid": 9}
        again = row("bbbb2222", "fix-login", sessionId="the-talk", state="working", status="busy")

        for rows, id in (([tab, stopped], "the-talk"), ([stopped, tab], "the-talk"), ([again, stopped], "bbbb2222"),
                         ([stopped, again], "bbbb2222"), ([again, tab], "the-talk")):
            with self.subTest([each["kind"] for each in rows]):
                # Act
                [strip] = self.harness(FakeClaude(rows)).recent(100)

                # Assert
                self.assertEqual(strip.id, id)

    def test_a_session_whose_first_message_is_too_long_to_read_at_once_is_found(self) -> None:
        # Arrange
        picture = self.asked(message={"content": "x" * 600_000})
        self.transcript("pasted", {"type": "mode"}, picture, {"type": "last-prompt", "lastPrompt": "Fix this"})

        # Act
        [strip] = self.harness(FakeClaude([])).recent(100)

        # Assert
        self.assertEqual((strip.name, strip.cwd), ("Fix this", self.folder))

    def test_what_closing_a_session_writes_isnt_it_going_on(self) -> None:
        # Arrange
        turn = self.asked(timestamp="2026-12-15T10:00:00.000Z")
        self.transcript("closed", turn, {"type": "last-prompt", "lastPrompt": "Fix it"}, at=2_000_000_000)

        # Act
        [strip] = self.harness(FakeClaude([])).recent(100)
        later = list(self.harness(FakeClaude([])).recent(1_900_000_000))

        # Assert
        self.assertEqual((strip.updated, later), (1797328800.0, []))

    def test_the_session_used_last_is_found_without_asking_claude(self) -> None:
        # Arrange: the last to change was only closed, and its last turn was before another's
        def at(hour: int) -> dict:
            return self.asked(timestamp=f"2026-12-15T{hour}:00:00.000Z")
        claude = FakeClaude([])
        self.transcript("closed-today", at(10), {"type": "last-prompt"}, at=1_797_340_000)
        self.transcript("worked-in", at(12), at=1_797_336_000)
        self.transcript("before", at(11), at=1_797_332_400)

        # Act
        found = [self.harness(claude).last_used(since) for since in (100, 1_800_000_000)]

        # Assert
        self.assertEqual(found, [1_797_336_000, None])
        self.assertEqual(claude.calls, [])

    def test_a_scripts_run_that_ends_on_a_long_record_isnt_offered(self) -> None:
        # Arrange
        self.transcript("script", self.asked(entrypoint="sdk-cli"), {"type": "user", "message": "x" * 600_000})

        # Act / Assert
        self.assertEqual(list(self.harness(FakeClaude([])).recent(100)), [])

    def test_a_session_is_carried_on_in_the_worktree_it_moved_to(self) -> None:
        # Arrange
        worktree, inside = self.home / "trees" / "fix", self.folder / "src"
        for folder in (worktree / ".git", self.folder / ".git", inside, worktree / "src"):
            folder.mkdir(parents=True)
        self.transcript("moved", self.asked(), self.asked(cwd=str(worktree / "src")), at=2000)
        self.transcript("stayed", self.asked(cwd=str(inside)), self.asked())

        # Act
        found = list(self.harness(FakeClaude([])).recent(100))

        # Assert
        self.assertEqual([(strip.cwd, strip.workplace) for strip in found],
                         [(self.folder, worktree), (inside, inside)])

    def test_sessions_are_still_found_when_claude_lists_none_but_may_be_open(self) -> None:
        # Arrange
        claude = FakeClaude([])
        claude.fail = True
        self.transcript("closed", self.asked(), {"type": "last-prompt", "lastPrompt": "Fix it"})

        # Act
        found = list(self.harness(claude).recent(100))

        # Assert
        self.assertEqual([(strip.name, strip.status) for strip in found], [("Fix it", "unknown")])

    def test_a_session_listed_without_its_id_has_its_jobs(self) -> None:
        # Arrange
        self.job("aaaa1111", "area-lead", self.folder)
        listed = {field: value for field, value in row("aaaa1111", "area-lead").items() if field != "sessionId"}
        harness = self.harness(FakeClaude([listed]))
        [strip] = harness.strips()

        # Act
        command = harness.handoff_command(strip, "Write it")

        # Assert
        self.assertEqual(command[:4], ["claude", "-p", "--resume", "aaaa1111-0000"])

    def test_a_skill_runs_as_its_slash_command(self) -> None:
        # Arrange
        harness = self.harness(FakeClaude([]))

        # Act
        prompts = (harness.skill_prompt("fd-deliver", "fix the retry"),
                   harness.skill_prompt("fd-own", ""))

        # Assert
        self.assertEqual(prompts, ("/fd-deliver fix the retry", "/fd-own"))

    def test_a_listing_that_fails_says_why_rather_than_showing_nothing(self) -> None:
        # Arrange
        claude = FakeClaude([])
        claude.fail = True

        # Act / Assert
        with self.assertRaisesRegex(RuntimeError, "not trusted"):
            self.harness(claude).strips()


class PinScriptTest(unittest.TestCase):
    """`pin.py`, run as fd-own's fresh restart runs it, from inside the session it replaces."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.pins = Path(self.tmp.name) / "jobs" / "pins.json"
        self.pins.parent.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def pin(self, *args: str) -> subprocess.CompletedProcess:
        env = {**os.environ, "CLAUDE_CONFIG_DIR": self.tmp.name}
        return subprocess.run([sys.executable, "-I", str(PIN), *args], capture_output=True,
                              text=True, env=env)

    def test_a_session_without_a_pin_has_none_to_carry(self) -> None:
        # Arrange
        self.pins.write_text('["eeee5555"]')

        # Act
        run = self.pin("carry", "aaaa1111", "c0ffee01")

        # Assert
        self.assertEqual(run.returncode, 0)
        self.assertIn("isn't pinned", run.stdout)
        self.assertEqual(self.pins.read_text(), '["eeee5555"]')

    def test_a_list_in_a_new_shape_is_refused_untouched(self) -> None:
        # Arrange
        self.pins.write_text('{"pinned": ["aaaa1111"]}')

        # Act
        run = self.pin("carry", "aaaa1111", "c0ffee01")

        # Assert
        self.assertEqual(run.returncode, 1)
        self.assertIn("fix pin.py", run.stdout)
        self.assertEqual(self.pins.read_text(), '{"pinned": ["aaaa1111"]}')

    def test_the_pins_are_listed_one_per_line(self) -> None:
        # Arrange
        self.pins.write_text('["eeee5555", "aaaa1111"]')

        # Act
        run = self.pin("pinned")

        # Assert
        self.assertEqual(run.stdout.split(), ["eeee5555", "aaaa1111"])


if __name__ == "__main__":
    unittest.main()
