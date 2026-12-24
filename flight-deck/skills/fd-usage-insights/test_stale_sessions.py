#!/usr/bin/env python3
"""Tests for which sessions work from an old copy of a changed file. Run: `python3 <this file>`."""

import unittest
from datetime import datetime, timedelta, timezone

import stale_sessions
from transcripts import SkillLoad, loads_in

START = datetime(2026, 12, 24, 9, tzinfo=timezone.utc)
LATER = START + timedelta(hours=1)
CHANGED = {name: LATER for name in ("fd-refs/ledger.md", "fd-refs/harness.md", "fd-deliver/checkout.py")}


def called(tool: str, **tool_input: str) -> list[SkillLoad]:
    """@returns the loads a transcript shows for one tool call."""
    return loads_in({"type": "assistant", "timestamp": START.isoformat(),
                     "message": {"content": [{"type": "tool_use", "name": tool, "input": tool_input}]}})


class StaleFilesTest(unittest.TestCase):
    def test_a_shared_file_is_stale_only_in_a_session_that_read_it(self) -> None:
        # Arrange
        loads = [SkillLoad("fd-refs", "ledger.md", START, "file"),
                 SkillLoad("fd-deliver", "SKILL.md", START, "tool")]

        # Act
        stale = stale_sessions.stale_files(loads, CHANGED, START)

        # Assert
        self.assertEqual(stale, ["fd-deliver/checkout.py", "fd-refs/ledger.md"])

    def test_a_shared_file_read_by_its_path_from_a_skill_counts_as_read(self) -> None:
        # Arrange
        path = "/h/.claude/skills/fd-own/../fd-refs/ledger.md"
        reads = [called("Read", file_path=path), called("Bash", command=f"cat {path}")]

        # Act
        stale = [stale_sessions.stale_files(loads, CHANGED, START) for loads in reads]

        # Assert
        self.assertEqual(stale, [["fd-refs/ledger.md"]] * 2)

    def test_a_command_naming_the_shared_folder_may_have_read_any_file_in_it(self) -> None:
        # Arrange
        loads = called("Bash", command="cat ~/.claude/skills/fd-refs/*.md")

        # Act
        stale = stale_sessions.stale_files(loads, CHANGED, START)

        # Assert
        self.assertEqual(stale, ["fd-refs/harness.md", "fd-refs/ledger.md"])


if __name__ == "__main__":
    unittest.main()
