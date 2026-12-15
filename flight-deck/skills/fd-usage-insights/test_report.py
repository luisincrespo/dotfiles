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


if __name__ == "__main__":
    unittest.main()
