"""Tests for pinning a session with `pin.py pin`. Run: `python3 <this file>`.

Carrying a pin is tested with the session operations, in `tools/claude/test_sessions.py`.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PIN = Path(__file__).parent / "pin.py"


class PinTest(unittest.TestCase):
    """`pin.py pin <job>` on a pins file of the test's own."""

    def setUp(self) -> None:
        self.config = Path(tempfile.mkdtemp())
        self.file = self.config / "jobs" / "pins.json"

    def pins(self, *jobs: str) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(list(jobs), indent=2))

    def run_pin(self, *args: str) -> subprocess.CompletedProcess:
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.config))
        return subprocess.run([sys.executable, "-I", str(PIN), *args],
                              capture_output=True, text=True, env=env)

    def test_a_job_is_pinned_after_the_ones_already_pinned(self) -> None:
        self.pins("aaaa1111", "bbbb2222")
        run = self.run_pin("pin", "cccc3333")
        self.assertEqual((run.returncode, run.stdout.strip()), (0, "PIN: pinned cccc3333"))
        self.assertEqual(json.loads(self.file.read_text()), ["aaaa1111", "bbbb2222", "cccc3333"])

    def test_a_pinned_job_keeps_its_place(self) -> None:
        self.pins("aaaa1111", "bbbb2222")
        run = self.run_pin("pin", "aaaa1111")
        self.assertEqual((run.returncode, run.stdout.strip()),
                         (0, "PIN: aaaa1111 is pinned already"))
        self.assertEqual(json.loads(self.file.read_text()), ["aaaa1111", "bbbb2222"])

    def test_the_first_pin_makes_the_file(self) -> None:
        run = self.run_pin("pin", "aaaa1111")
        self.assertEqual(run.returncode, 0)
        self.assertEqual(json.loads(self.file.read_text()), ["aaaa1111"])

    def test_a_file_in_another_format_is_left_alone(self) -> None:
        self.file.parent.mkdir(parents=True)
        self.file.write_text('{"aaaa1111": true}')
        run = self.run_pin("pin", "bbbb2222")
        self.assertEqual(run.returncode, 1)
        self.assertTrue(run.stdout.startswith("PIN: couldn't pin it:"), run.stdout)
        self.assertEqual(self.file.read_text(), '{"aaaa1111": true}')


if __name__ == "__main__":
    unittest.main()
