#!/usr/bin/env python3
"""Tests for the relay that runs a session's command on a terminal of its own and watches what it
shows. Run: `python3 <this file>`.

The commands are short Python scripts; the user's keys come from a pipe, not a terminal.
"""

import fcntl
import os
import re
import signal
import struct
import sys
import tempfile
import termios
import threading
import time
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

    def watch(self, script: str, keys: bytes = b"") -> terminal.Watched:
        os.write(self.typing, keys)
        os.close(self.typing)
        self.typing = None  # the user has stopped typing
        return terminal.run_watching([sys.executable, "-c", script], Path(self.tmp.name), "web-fix",
                                     find, keys=self.keys, out=self.out)

    def press_once_shown(self, script: str, shown: bytes, key: bytes) -> terminal.Watched:
        """Run the script, and press a key once it has shown something."""
        def press() -> None:
            deadline = time.monotonic() + 10
            while shown not in self.shown.read_bytes() and time.monotonic() < deadline:
                time.sleep(0.02)
            os.write(self.typing, key)
        threading.Thread(target=press, daemon=True).start()
        return terminal.run_watching([sys.executable, "-c", script], None, "web-fix", find, keys=self.keys,
                                     out=self.out)

    def test_what_the_command_shows_is_relayed_and_watched_through_its_colours(self) -> None:
        # Arrange
        script = r'print("Created: \x1b[1mhttps://claude.ai/code/session_\x1b[0mAbC123\x1b[2K done")'

        # Act
        watched = self.watch(script)

        # Assert
        self.assertEqual(watched, ("", "session_AbC123", False, "Created: https://claude.ai/code/session_AbC123 done"))
        self.assertIn(b"session_\x1b[0mAbC123", self.shown.read_bytes())

    def test_the_first_thing_found_stands_whatever_comes_after(self) -> None:
        # Arrange
        script = "import time; print('session_First', flush=True); time.sleep(0.3); print('session_Later')"

        # Act
        watched = self.watch(script)

        # Assert
        self.assertEqual(watched.found, "session_First")

    def test_it_runs_in_the_folder_given_and_hands_the_command_the_keys_typed(self) -> None:
        # Arrange
        script = "import os; print('session_' + input() + os.path.basename(os.getcwd()))"

        # Act
        watched = self.watch(script, b"typed\r")

        # Assert
        self.assertEqual(watched.found, "session_typed" + Path(self.tmp.name).name)

    def test_a_command_that_fails_says_its_exit_code(self) -> None:
        # Arrange
        script = "import sys; print('Error: not logged in'); print(); sys.exit(3)"

        # Act
        watched = self.watch(script)

        # Assert
        self.assertEqual(watched, ("web-fix ended with exit code 3", "", True, "Error: not logged in"))

    def test_ctrl_z_ends_the_command_shows_what_it_says_as_it_goes_and_resets_the_terminal(self) -> None:
        # Arrange
        script = ("import signal, sys, time\n"
                  "def bye(*_):\n    print('\\x1b[?2004lcleaned up', flush=True); sys.exit(0)\n"
                  "signal.signal(signal.SIGHUP, bye)\n"
                  "print('\\x1b[?2004hready', flush=True); time.sleep(30)")

        # Act
        watched = self.press_once_shown(script, b"ready", b"\x1b[122;5u")
        shown = self.shown.read_bytes()

        # Assert
        self.assertEqual((watched.says, watched.failed), ("left web-fix", False))
        self.assertIn(b"cleaned up", shown)
        self.assertTrue(shown.endswith(terminal.RESET), shown[-80:])

    def test_a_long_paste_while_the_command_fills_its_screen_doesnt_hang_the_board(self) -> None:
        # Arrange
        script = ("import os, sys, tty; tty.setraw(0); os.write(1, b'raw\\r\\n' + b'x' * 2_000_000); got = 0\n"
                  "while got < 300_000:\n    got += len(os.read(0, 65536))\n"
                  "os.write(1, b'\\r\\nsession_AllTyped\\r\\n')")
        previous = signal.signal(signal.SIGALRM, lambda *_: self.fail("the relay hung"))
        signal.alarm(30)

        # Act
        try:
            watched = self.press_once_shown(script, b"raw", b"k" * 300_000)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)

        # Assert
        self.assertEqual((watched.says, watched.found), ("", "session_AllTyped"))

    def test_what_the_command_says_as_ctrl_z_ends_it_is_shown_however_long(self) -> None:
        # Arrange
        script = ("import signal, sys, time\n"
                  "def bye(*_):\n    sys.stdout.write('y' * 200_000 + 'cleaned up'); sys.stdout.flush(); sys.exit(0)\n"
                  "signal.signal(signal.SIGHUP, bye)\n"
                  "print('ready', flush=True); time.sleep(30)")
        started = time.monotonic()

        # Act
        watched = self.press_once_shown(script, b"ready", b"\x1a")

        # Assert
        self.assertEqual(watched.says, "left web-fix")
        self.assertIn(b"cleaned up", self.shown.read_bytes())
        self.assertLess(time.monotonic() - started, terminal.LEAVE_WAIT)

    def test_a_command_that_stops_is_ended_and_comes_back_with_what_it_showed(self) -> None:
        # Arrange
        script = ("import os, signal, time; print('session_Stopped1', flush=True); time.sleep(0.3); "
                  "os.kill(os.getpid(), signal.SIGSTOP)")

        # Act
        watched = self.watch(script)

        # Assert
        self.assertEqual(watched[:3], ("left web-fix", "session_Stopped1", False))

    def test_a_resize_is_passed_on_once(self) -> None:
        # Arrange
        source, source_side = os.openpty()
        target, target_side = os.openpty()
        fcntl.ioctl(source_side, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 100, 0, 0))

        # Act
        size = terminal.copy_size(source_side, target, None)
        fcntl.ioctl(target, termios.TIOCSWINSZ, struct.pack("HHHH", 10, 10, 0, 0))
        terminal.copy_size(source_side, target, size)
        after = struct.unpack("HHHH", fcntl.ioctl(target_side, termios.TIOCGWINSZ, b"\0" * 8))[:2]
        for fd in (source, source_side, target, target_side):
            os.close(fd)

        # Assert
        self.assertEqual(struct.unpack("HHHH", size)[:2], (40, 100))
        self.assertEqual(after, (10, 10))

    def test_plain_text_drops_titles_character_sets_and_saved_cursors(self) -> None:
        # Arrange
        shown = "\x1b]0;claude: fix\x07one\x1b(B-wo\x1b]2;title\x1b\\rd\x1b7 and\x1b8 end\x1b(0qqx\x1b(B"

        # Act
        text = terminal.plain(shown)

        # Assert
        self.assertEqual(text.split(), ["one-word", "and", "end", "qqx"])

    def test_plain_text_drops_colours_inside_a_word_and_keeps_a_links_address(self) -> None:
        # Arrange
        shown = "\x1b[1mses\x1b[0msion_1\x1b[3Cx \x1b]8;;https://claude.ai/code/session_2\x1b\\open\x1b]8;;\x1b\\"

        # Act
        text = terminal.plain(shown)

        # Assert
        self.assertEqual(text.split(), ["session_1", "x", "https://claude.ai/code/session_2", "open"])


if __name__ == "__main__":
    unittest.main()
