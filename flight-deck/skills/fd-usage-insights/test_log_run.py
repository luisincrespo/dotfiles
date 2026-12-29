#!/usr/bin/env python3
"""Tests for logging a skill's run. Run: `python3 <this file>`."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import log_run  # noqa: E402


class LogRunTest(unittest.TestCase):
    def test_the_harness_is_told_by_what_it_calls_the_session(self) -> None:
        # Arrange
        claude = {"CLAUDE_CODE_SESSION_ID": "c"}
        older, newer = {"CODEX_THREAD_ID": "thread"}, {"CODEX_SESSION_ID": "session"}

        # Act
        told = [log_run.running_in(env) for env in (
            claude, older, {**older, **newer}, {**claude, **newer}, {}, {"CODEX_SESSION_ID": ""})]

        # Assert
        self.assertEqual(told, [("claude", "c"), ("codex", "thread"), ("codex", "session"),
                                ("codex", "session"), ("", ""), ("", "")])

    def test_a_run_is_added_to_the_log(self) -> None:
        # Arrange
        with tempfile.TemporaryDirectory() as home:
            env = {"PATH": os.environ["PATH"], "HOME": home, "CODEX_THREAD_ID": "thread"}
            command = [sys.executable, log_run.__file__, "--skill", "fd-self-review",
                       "--miss", "user", "a typo", "fd-self-review/passes/ux.md", "yes"]

            # Act
            for _ in range(2):
                subprocess.run(command, env=env, check=True)
            log = Path(home) / ".agents" / "local" / "state" / "run-log.jsonl"
            lines = [json.loads(line) for line in log.read_text().splitlines()]

        # Assert
        self.assertEqual([(line["skill"], line["harness"], line["session"]) for line in lines],
                         [("fd-self-review", "codex", "thread")] * 2)
        self.assertEqual(lines[0]["misses"], [{"by": "user", "what": "a typo", "captured": True,
                                               "should_have": "fd-self-review/passes/ux.md"}])


if __name__ == "__main__":
    unittest.main()
