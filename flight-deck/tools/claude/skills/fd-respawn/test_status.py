"""Tests for listing sessions by what they're doing with `status.py`. Run: `python3 <this file>`."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

STATUS = Path(__file__).parent / "status.py"


class StatusTest(unittest.TestCase):
    """`status.py` on job folders of the test's own, with a stand-in for `claude`."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.rows: list[dict] = []

    def session(self, name: str, status: str = "", **state: object) -> None:
        """Add a background session, with what the listing and its job folder say of it."""
        job = self.root / "jobs" / name
        job.mkdir(parents=True)
        (job / "state.json").write_text(json.dumps(state))
        self.rows.append({"id": name, "name": name, "kind": "background", "status": status})

    def listed(self) -> dict[str, dict[str, str]]:
        """@returns what's said of each session, by heading and name."""
        claude = self.root / "bin" / "claude"
        claude.parent.mkdir()
        claude.write_text(f"#!/bin/sh\ncat <<'EOF'\n{json.dumps(self.rows)}\nEOF\n")
        claude.chmod(0o755)
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.root),
               "PATH": f"{claude.parent}{os.pathsep}{os.environ['PATH']}"}
        out = subprocess.run([sys.executable, "-I", str(STATUS)], env=env, capture_output=True,
                             text=True, check=True).stdout
        found: dict[str, dict[str, str]] = {}
        for line in out.splitlines():
            if line.startswith("    "):
                found[heading][name] = line.strip()
            elif line.startswith("  "):
                name = line.split()[0]
                found[heading][name] = ""
            elif line:
                heading = line.rpartition(" (")[0]
                found[heading] = {}
        return found

    def test_a_session_waiting_for_an_approval_is_waiting_on_you(self) -> None:
        # Arrange
        self.session("by-record", state="working", tempo="blocked", needs="Bash: rm -r build")
        self.session("by-listing", status="waiting", state="working", tempo="active",
                     needs="Edit: README.md")
        self.session("by-question", state="blocked", needsAsk={"text": "Which one?"})

        # Act
        listed = self.listed()

        # Assert
        self.assertEqual(listed, {"Waiting on you": {
            "by-record": "Bash: rm -r build", "by-listing": "Edit: README.md",
            "by-question": "Which one?"}})

    def test_the_rest_are_working_or_done(self) -> None:
        # Arrange
        self.session("in-a-turn", status="busy", state="working", tempo="active", detail="Testing")
        self.session("between-turns", state="working", tempo="idle", inFlight={"tasks": 2})
        self.session("finished", state="done", tempo="blocked")

        # Act
        listed = self.listed()

        # Assert
        self.assertEqual(listed, {
            "Working": {"in-a-turn": "running a turn: Testing",
                        "between-turns": "between turns, woken by 2 background tasks"},
            "Done": {"finished": ""}})


if __name__ == "__main__":
    unittest.main()
