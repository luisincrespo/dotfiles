#!/usr/bin/env python3
"""Tests for the relay that runs a session's command on a terminal of its own and watches what it
shows. Run: `python3 <this file>`.

The commands are short Python scripts; the user's keys come from a pipe, not a terminal.
"""

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from flight_control import terminal  # noqa: E402

ID = re.compile(r"session_\w+")


def find(text: str) -> str:
    found = ID.findall(text)
    return found[-1] if found else ""


class RelayTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.shown = Path(self.tmp.name) / "shown"
        self.out = os.open(self.shown, os.O_WRONLY | os.O_CREAT)
        self.keys, self.typing = os.pipe()

    def tearDown(self) -> None:
        for fd in (self.out, self.keys, self.typing):
            if fd is not None:
                os.close(fd)
        self.tmp.cleanup()

    def watch(self, script: str, keys: bytes = b"") -> "tuple[str, str]":
        os.write(self.typing, keys)
        os.close(self.typing)
        self.typing = None  # the user has stopped typing
        return terminal.run_watching([sys.executable, "-c", script], Path(self.tmp.name), "web-fix",
                                     find, keys=self.keys, out=self.out)

    def test_what_the_command_shows_is_relayed_and_watched_through_its_colours(self) -> None:
        # Arrange
        script = r'print("Created: \x1b[1mhttps://claude.ai/code/session_\x1b[0mAbC123\x1b[2K done")'

        # Act
        said, found = self.watch(script)

        # Assert
        self.assertEqual((said, found), ("", "session_AbC123"))
        self.assertIn(b"session_\x1b[0mAbC123", self.shown.read_bytes())

    def test_it_runs_in_the_folder_given_and_hands_the_command_the_keys_typed(self) -> None:
        # Arrange
        script = "import os; print('session_' + input() + os.path.basename(os.getcwd()))"

        # Act
        _, found = self.watch(script, b"typed\r")

        # Assert
        self.assertEqual(found, "session_typed" + Path(self.tmp.name).name)

    def test_a_command_that_fails_says_its_exit_code(self) -> None:
        # Arrange
        script = "import sys; sys.exit(3)"

        # Act
        said, found = self.watch(script)

        # Assert
        self.assertTrue(said.endswith("ended with exit code 3"), said)
        self.assertEqual(found, "")

    def test_ctrl_z_ends_the_command_and_comes_back(self) -> None:
        # Arrange
        script = "import time; time.sleep(30)"

        # Act
        said, _ = self.watch(script, b"\x1b[122;5u")

        # Assert
        self.assertEqual(said, "left web-fix")

    def test_a_command_that_stops_is_ended_and_comes_back_with_what_it_showed(self) -> None:
        # Arrange
        script = ("import os, signal, time; print('session_Stopped1', flush=True); time.sleep(0.3); "
                  "os.kill(os.getpid(), signal.SIGSTOP)")

        # Act
        said, found = self.watch(script)

        # Assert
        self.assertEqual((said, found), ("left web-fix", "session_Stopped1"))

    def test_plain_text_drops_colours_inside_a_word_and_keeps_a_links_address(self) -> None:
        # Arrange
        shown = "\x1b[1mses\x1b[0msion_1\x1b[3Cx \x1b]8;;https://claude.ai/code/session_2\x1b\\open\x1b]8;;\x1b\\"

        # Act
        text = terminal.plain(shown)

        # Assert
        self.assertEqual(text.split(), ["session_1", "x", "https://claude.ai/code/session_2", "open"])


if __name__ == "__main__":
    unittest.main()
