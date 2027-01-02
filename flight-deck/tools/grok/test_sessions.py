#!/usr/bin/env python3
"""Tests for Grok Build's session operations. Run: `python3 <this file>`. The `grok` command is a fake."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))
import session_ops  # noqa: E402

grok_sessions = session_ops.load(Path(__file__).with_name("sessions.py"))


class HarnessTest(unittest.TestCase):

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(mock.patch.stopall)
        self.home = Path(tmp.name)
        mock.patch.dict(os.environ).start()
        os.environ.pop("GROK_HOME", None)
        self.harness = grok_sessions.Harness(self.home)
        self.harness.key = "grok"

    def session(self, id: str, at: float = 1000, **extra) -> Path:
        """Write a session's folder, last changed at a time. @returns it."""
        folder = self.home / ".grok" / "sessions" / "%2Fwork%2Fapp" / id
        folder.mkdir(parents=True)
        summary = {"info": {"id": id, "cwd": "/work/app"}, "generated_title": f"Title of {id}", **extra}
        (folder / "summary.json").write_text(json.dumps(summary))
        os.utime(folder / "summary.json", (at, at))
        return folder

    def test_every_session_the_user_opened_can_be_carried_on(self) -> None:
        # Arrange
        folder = self.session("newest", at=3000)
        self.session("older", at=2000, generated_title=None, session_summary="Fix the login")
        self.session("script", session_kind="headless")
        self.session("child", session_kind="subagent")
        self.session("unseen", hidden=True)
        self.session("empty", generated_title="")
        self.session("before", at=10)
        (self.session("broken") / "summary.json").write_text("{")

        # Act
        found = list(self.harness.recent(100))

        # Assert
        self.assertEqual([(strip.id, strip.name, strip.status, strip.updated, strip.workplace) for strip in found],
                         [("newest", "Title of newest", "unknown", 3000, Path("/work/app")),
                          ("older", "Fix the login", "unknown", 2000, Path("/work/app"))])
        self.assertEqual(found[0].log, folder / "chat_history.jsonl")

    def test_a_session_open_in_a_window_is_told_from_one_whose_window_was_killed(self) -> None:
        # Arrange: the last one's process is another program by now
        for id in ("open", "closed", "killed"):
            self.session(id)
        (self.home / ".grok" / "active_sessions.json").write_text(json.dumps(
            [{"session_id": "open", "pid": 11}, {"session_id": "killed", "pid": 12}]))
        programs = {"11": "/opt/bin/grok\n", "12": "bash\n"}
        ran = mock.Mock(side_effect=lambda command, **_: subprocess.CompletedProcess(command, 0, programs[command[-1]], ""))

        # Act
        with mock.patch.object(subprocess, "run", ran):
            live, asked = list(self.harness.recent(100)), ran.call_count
            self.harness.last_used(100)

        # Assert
        self.assertEqual({strip.id: (strip.openable, strip.status) for strip in live},
                         {"open": (False, "unknown"), "closed": (True, "done"), "killed": (True, "done")})
        self.assertEqual((asked, ran.call_count), (2, 2))

    def test_what_says_which_are_open_can_be_missing_or_broken(self) -> None:
        self.session("one")
        file = self.home / ".grok" / "active_sessions.json"
        for text in (None, "{", "[1]", '[{"session_id": "one"}]'):
            with self.subTest(text=text):
                # Arrange
                if text is not None:
                    file.write_text(text)

                # Act
                found = [(strip.openable, strip.status) for strip in self.harness.recent(100)]

                # Assert
                self.assertEqual(found, [(True, "unknown")])

    def test_when_a_process_cant_be_looked_up_none_is_taken_for_closed(self) -> None:
        # Arrange
        self.session("one")
        (self.home / ".grok" / "active_sessions.json").write_text('[{"session_id": "one", "pid": 11}]')

        # Act
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("ps", 10)):
            found = [(strip.openable, strip.status) for strip in self.harness.recent(100)]

        # Assert
        self.assertEqual(found, [(True, "unknown")])

    def test_a_skill_runs_as_its_command(self) -> None:
        # Act
        prompt = self.harness.skill_prompt("fd-own", "flight-deck")

        # Assert
        self.assertEqual(prompt, "/fd-own flight-deck")

    def test_the_copy_that_writes_a_brief_is_deleted_and_nothing_else(self) -> None:
        for code, done in ((0, True), (1, False)):
            with self.subTest(code=code):
                # Arrange
                strip = session_ops.Strip("grok", "the-session", "x", "unknown", cwd=self.home)
                ran = mock.Mock(side_effect=lambda command, **_: subprocess.CompletedProcess(command, code, "Brief\n", ""))

                # Act
                with mock.patch.object(session_ops.write_handoff, "__defaults__", (ran,)), \
                        mock.patch.object(subprocess, "run", ran):
                    brief = self.harness.write_brief(strip, "Write it")

                # Assert
                (asked,), (deleted,) = (call.args for call in ran.call_args_list)
                copy = asked[asked.index("--session-id") + 1]
                self.assertEqual(asked[:6], ["grok", "-p", "Write it", "--resume", "the-session", "--fork-session"])
                self.assertEqual(deleted, ["grok", "sessions", "delete", copy])
                self.assertNotEqual(copy, "the-session")
                self.assertEqual(brief.done, done)

    def test_the_board_doesnt_show_it(self) -> None:
        # Act / Assert
        self.assertFalse(self.harness.on_board)


if __name__ == "__main__":
    unittest.main()
