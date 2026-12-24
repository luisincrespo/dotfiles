#!/usr/bin/env python3
"""Tests for the usage report. Run: `python3 <this file>`."""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import report  # noqa: E402


class ReviewPassesTest(unittest.TestCase):
    def test_a_renamed_pass_counts_its_runs_from_before_under_its_new_name(self) -> None:
        # Arrange
        until = datetime(2026, 12, 15, tzinfo=timezone.utc)
        passes = [{"passes": {"design": {"applied": True, "raised": 2, "kept": 1}}},
                  {"passes": {"architecture": {"applied": True, "raised": 1, "kept": 0},
                              "docs": {"applied": True, "raised": 0, "kept": 0}}}]

        # Act
        text = report.render(since=until - timedelta(days=7), until=until, only="", activity={},
                             runs=[], passes=passes, edits={}, ours={})

        # Assert
        self.assertIn("| architecture | 2 | 3 | 1 |", text)
        self.assertIn("| written-docs | 1 | 0 | 0 |", text)
        self.assertNotIn("| design |", text)
        self.assertNotIn("| docs |", text)


class RunLogTest(unittest.TestCase):
    def test_misses_of_a_renamed_pass_count_together_across_the_rename(self) -> None:
        # Arrange
        until = datetime(2026, 12, 15, tzinfo=timezone.utc)
        at = until - timedelta(days=1)
        runs = [{"_at": at, "skill": "fd-self-review",
                 "misses": [{"by": "user", "should_have": f"fd-self-review/passes/{name}.md"}]}
                for name in ("design", "architecture")]

        # Act
        text = report.render(since=until - timedelta(days=7), until=until, only="", activity={},
                             runs=runs, passes=[], edits={}, ours={})

        # Assert
        self.assertIn("`fd-self-review/passes/architecture.md` missed 2 times", text)

    def test_misses_of_a_shared_file_count_together_across_its_move(self) -> None:
        # Arrange
        until = datetime(2026, 12, 25, tzinfo=timezone.utc)
        at = until - timedelta(days=1)
        runs = [{"_at": at, "skill": "fd-deliver", "misses": [{"by": "user", "should_have": name}]}
                for name in ("fd-deliver/refs/ledger.md", "fd-refs/ledger.md")]

        # Act
        text = report.render(since=until - timedelta(days=7), until=until, only="", activity={},
                             runs=runs, passes=[], edits={}, ours={})

        # Assert
        self.assertIn("`fd-refs/ledger.md` missed 2 times", text)


if __name__ == "__main__":
    unittest.main()
