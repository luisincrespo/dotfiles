#!/usr/bin/env python3
"""Tests for carrying a session on in another harness. Run: `python3 <this file>`.

The harnesses are fakes, and a new session is a small Python program in place of one.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pick_up  # noqa: E402
from session_ops import DONE, IDLE, NEEDS_YOU, UNKNOWN, WORKING, Outcome, Sessions, Strip  # noqa: E402


class FakeHarness(Sessions):
    """A harness that keeps the sessions it's given."""

    def __init__(self, key: str, name: str, *strips: Strip) -> None:
        self.key, self.harness = key, name
        self.found = list(strips)
        self.brief = Outcome(True, "The brief.")
        self.asked: list[str] = []

    def recent(self, since: float):
        return iter([strip for strip in self.found if strip.updated >= since])

    def write_brief(self, strip: Strip, request: str) -> Outcome:
        self.asked.append(request)
        return self.brief

    def carry_on_command(self, name: str, prompt: str) -> list[str]:
        return [self.key, name, prompt]

    def reopen_command(self, strip: Strip) -> str:
        return f"{self.key} open {strip.session_id}"


class Background(FakeHarness):
    """One that lists its sessions as they run, and can stop them."""

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.stopped: list[str] = []
        self.listed = self.found

    def strips(self) -> list[Strip]:
        return self.listed

    def stop(self, session, dry: bool = False) -> Outcome:
        self.stopped.append(session.job)
        return Outcome(True, "stopped")


class PickUpTest(unittest.TestCase):

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.local = self.root / "local"
        self.work = self.root / "app"
        self.work.mkdir()
        self.now = time.time()
        self.said: list[str] = []
        mock.patch("builtins.print", lambda *text, **_: self.said.append(" ".join(map(str, text)))).start()
        self.ran: list[tuple] = []
        self.comes_up = True
        mock.patch.object(pick_up, "run_in_front", self.run_in_front).start()
        self.addCleanup(mock.patch.stopall)

    def run_in_front(self, command, folder, up, once_up, every=2):
        self.ran.append((command, folder))
        return once_up() if self.comes_up else None

    def strip(self, name: str, ago: float = 60, status: str = IDLE, **extra) -> Strip:
        log = self.root / f"{name}.jsonl"
        log.write_text("{}\n")
        return Strip("old", f"id-{name}", name, status, **{
            "cwd": self.work, "updated": self.now - ago, "session_id": f"id-{name}", "log": log, **extra})

    def pick(self, *others, typed=("1",), standing=(), into=None) -> bool:
        answers = iter(typed)
        self.into = into or FakeHarness("new", "New")
        return pick_up.pick_up(self.into, list(others), self.local, set(standing), ask=lambda _: next(answers))

    def text(self) -> str:
        return "\n".join(self.said)

    def briefs(self) -> list[Path]:
        return sorted((self.local / "state" / "pick-ups").glob("*.md"))

    def test_the_new_session_opens_in_the_same_folder_with_the_brief_and_the_old_one_stops(self) -> None:
        # Arrange
        old = Background("old", "Old", self.strip("fix-login"))

        # Act
        done = self.pick(old)

        # Assert
        [(command, folder)] = self.ran
        [brief] = self.briefs()
        self.assertTrue(done)
        self.assertEqual((command[:2], folder), (["new", "fix-login"], self.work))
        self.assertTrue(command[2].startswith("Carry on fix-login, a session from Old in this folder"))
        self.assertIn(f"{brief}:\n\nThe brief.\n\n", command[2])
        self.assertIn("a new session in New", old.asked[0])
        self.assertEqual((brief.read_text(), brief.stat().st_mode & 0o777), ("The brief.\n", 0o600))
        self.assertEqual(old.stopped, ["id-fix-login"])
        self.assertIn("fix-login went on in New, and stopped in Old: `old open id-fix-login` opens it again", self.text())

    def test_it_lists_the_last_changed_first_whatever_the_harness_and_only_lately(self) -> None:
        # Arrange
        one = FakeHarness("one", "One", self.strip("newest", 5), self.strip("older", 7200))
        two = FakeHarness("two", "Two", self.strip("middle", 600), self.strip("old", 8 * 86400))

        # Act
        done = self.pick(one, two, typed=("",))

        # Assert
        rows = [line.split()[:5] for line in self.said if line.startswith("  ")]
        self.assertFalse(done)
        self.assertEqual(rows, [["1", "newest", "One", "just", "now"], ["2", "middle", "Two", "10m", "ago"],
                                ["3", "older", "One", "2h", "ago"]])
        self.assertEqual(self.ran, [])

    def test_nothing_to_carry_on_asks_nothing(self) -> None:
        # Arrange
        gone = self.strip("gone", cwd=self.root / "removed")
        cant = FakeHarness("cant", "Can't")
        cant.carry_on_command = lambda name, prompt: None

        # Act
        found = [self.pick(FakeHarness("old", "Old"), typed=()), self.pick(FakeHarness("old", "Old", gone), typed=()),
                 self.pick(FakeHarness("old", "Old", self.strip("one")), typed=(), into=cant)]

        # Assert
        self.assertEqual((found, self.said), ([False] * 3, []))

    def test_a_standing_roles_session_stays_where_start_runs_it(self) -> None:
        # Arrange
        old = FakeHarness("old", "Old", self.strip("air-boss", 1), self.strip("fix-login"))

        # Act
        self.pick(old, standing=("air-boss",))

        # Assert
        self.assertEqual(self.ran[0][0][1], "fix-login")
        self.assertIn("air-boss stays in Old", self.text())

    def test_one_that_cant_write_a_brief_has_its_conversation_read(self) -> None:
        # Arrange
        strip = self.strip("fix-login")
        old = FakeHarness("old", "Old", strip)
        old.brief = Outcome(False, "limit reached")

        # Act
        self.pick(old)

        # Assert
        [(command, _)] = self.ran
        self.assertIn(f"read its conversation, in {strip.log},", command[2])
        self.assertIn("It couldn't: limit reached. New reads the conversation itself instead.", self.text())
        self.assertEqual(self.briefs(), [])

    def test_with_neither_a_brief_nor_a_conversation_nothing_opens(self) -> None:
        # Arrange
        olds = [FakeHarness("old", "Old", self.strip("fix-login", log=log)) for log in (None, self.root / "deleted")]
        for old in olds:
            old.brief = Outcome(False, "limit reached")

        # Act
        done = [self.pick(old) for old in olds]

        # Assert
        self.assertEqual((done, self.ran), ([True, True], []))

    def test_one_in_the_middle_of_a_turn_or_a_wrong_answer_is_asked_again(self) -> None:
        # Arrange
        old = FakeHarness("old", "Old", self.strip("busy", 1, WORKING, mid_turn=True), self.strip("fix-login"))

        # Act
        self.pick(old, typed=("x", "3", "0", "²", "1", "2"))

        # Assert
        self.assertEqual([command[1] for command, _ in self.ran], ["fix-login"])
        self.assertEqual(self.text().count("Type a number from 1 to 2"), 4)
        self.assertIn("busy is in the middle of a turn", self.text())

    def test_leaving_the_question_or_the_brief_opens_nothing(self) -> None:
        # Arrange
        old = FakeHarness("old", "Old", self.strip("fix-login"))

        def leave(*_):
            raise KeyboardInterrupt

        # Act
        at_the_question = pick_up.pick_up(FakeHarness("new", "New"), [old], self.local, set(), ask=leave)
        old.write_brief = leave
        at_the_brief = self.pick(old)

        # Assert
        self.assertEqual((at_the_question, at_the_brief, self.ran), (True, True, []))

    def test_a_session_that_never_came_up_leaves_the_old_one_and_is_offered_again(self) -> None:
        # Arrange
        old = Background("old", "Old", self.strip("fix-login"))
        self.comes_up = False

        # Act
        self.pick(old)
        again = self.pick(old, typed=("",))

        # Assert
        [brief] = self.briefs()
        self.assertEqual(old.stopped, [])
        self.assertIn(f"New didn't start on fix-login, which is as it was in Old. Its brief is in {brief}", self.text())
        self.assertFalse(again)
        self.assertEqual(sum("  1  fix-login" in line for line in self.said), 2)

    def test_one_carried_on_is_offered_again_only_once_it_goes_on(self) -> None:
        # Arrange
        old = FakeHarness("old", "Old", self.strip("fix-login"))
        self.pick(old)

        # Act
        before = pick_up.offered([old], set(), pick_up.carried_on(self.local / "state" / "pick-ups"))
        old.found = [self.strip("fix-login", ago=-5)]
        after = pick_up.offered([old], set(), pick_up.carried_on(self.local / "state" / "pick-ups"))

        # Assert
        self.assertEqual((before[0], [strip.name for _, strip in after[0]]), ([], ["fix-login"]))

    def test_one_that_went_on_after_its_brief_isnt_stopped(self) -> None:
        # Arrange
        old = Background("old", "Old", self.strip("fix-login"))
        write = old.write_brief

        def and_goes_on(strip, request):
            old.listed = [self.strip("fix-login", ago=0)]
            return write(strip, request)
        old.write_brief = and_goes_on

        # Act
        self.pick(old)

        # Assert
        self.assertEqual(old.stopped, [])
        self.assertIn("fix-login went on in New, but didn't stop in Old: it went on working after its handoff", self.text())

    def test_one_waiting_for_the_user_in_its_turn_stops_and_one_working_doesnt(self) -> None:
        for status, stopped in ((NEEDS_YOU, ["id-fix-login"]), (WORKING, [])):
            with self.subTest(status):
                # Arrange
                old = Background("old", "Old", self.strip("fix-login"))
                old.listed = [self.strip("fix-login", status=status, mid_turn=True)]

                # Act
                self.pick(old)

                # Assert
                self.assertEqual(old.stopped, stopped)
                (self.local / "state" / "pick-ups" / "carried-on.json").unlink()

    def test_one_open_in_another_terminal_isnt_stopped_and_the_user_is_told_to_close_it(self) -> None:
        # Arrange
        open_elsewhere = Background("old", "Old", self.strip("fix-login", openable=False))
        maybe = FakeHarness("old", "Old", self.strip("tidy-up", status=UNKNOWN))
        closed = FakeHarness("old", "Old", self.strip("closed", status=DONE))

        # Act
        for old in (open_elsewhere, maybe, closed):
            self.pick(old)

        # Assert
        self.assertEqual(open_elsewhere.stopped, [])
        self.assertIn("fix-login is open in another terminal: close it there", self.text())
        self.assertIn("If tidy-up is still open in Old, close it there", self.text())
        self.assertNotIn("closed is open", self.text())
        self.assertIn("It's still in Old as you left it: `old open id-fix-login` opens it again", self.text())

    def test_a_row_shows_nothing_a_terminal_would_act_on_and_fits_its_width(self) -> None:
        # Arrange
        strip = self.strip("x", cwd=self.work / ("deep/" * 40))
        strip = Strip(**{**strip.__dict__, "name": "a\x1b[31mred\nname " + "long " * 20})

        # Act
        shown = pick_up.row(FakeHarness("old", "Old"), strip)

        # Assert
        self.assertTrue(shown.isprintable())
        self.assertLessEqual(len(shown), 80)


class RunInFrontTest(unittest.TestCase):
    """A session run in front of the user, by a stand-in for its harness."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.up = self.folder / "up"

    def run_it(self, code: str, once_up=lambda: Outcome(True, "stopped")):
        return pick_up.run_in_front([sys.executable, "-c", code], self.folder, self.up.exists, once_up, every=0.02)

    def test_the_old_one_is_let_go_while_the_new_one_runs(self) -> None:
        # Arrange: the session ends only once the old one was let go
        let_go = self.folder / "let-go"

        # Act
        went = self.run_it("import pathlib, time; pathlib.Path('up').touch()\n"
                           "while not pathlib.Path('let-go').exists(): time.sleep(.01)",
                           lambda: let_go.touch() or Outcome(True, "stopped"))

        # Assert
        self.assertEqual(went, Outcome(True, "stopped"))

    def test_one_that_ends_before_its_up_lets_nothing_go(self) -> None:
        # Act
        went = [self.run_it("pass"), pick_up.run_in_front(["/no/such/harness"], self.folder, self.up.exists, self.fail)]

        # Assert
        self.assertEqual(went, [None, None])

    def test_what_fails_in_letting_go_is_said(self) -> None:
        # Arrange
        self.up.touch()

        # Act
        went = self.run_it("pass", lambda: (_ for _ in ()).throw(RuntimeError("no listing")))

        # Assert
        self.assertEqual(went, Outcome(False, "no listing"))

    def test_ctrl_c_is_the_sessions_and_reaches_it(self) -> None:
        # Arrange: a session that ends on Ctrl+C, sent to both as a terminal does
        code = ("import os, signal, sys, time\nsignal.signal(signal.SIGUSR1, lambda *_: None)\n"
                "assert signal.getsignal(signal.SIGINT) is signal.default_int_handler\n"
                "try:\n os.kill(os.getppid(), signal.SIGINT); os.kill(os.getpid(), signal.SIGINT); time.sleep(5)\n"
                "except KeyboardInterrupt: open('up', 'w')")
        before = signal.getsignal(signal.SIGINT)

        # Act
        went = self.run_it(code)

        # Assert
        self.assertEqual(went, Outcome(True, "stopped"))
        self.assertIs(signal.getsignal(signal.SIGINT), before)

    def test_suspending_the_session_suspends_this_too_and_both_go_on(self) -> None:
        # Arrange: this, in a process of its own, as a shell runs it
        child = "import os, signal; os.kill(os.getpid(), signal.SIGSTOP); open('up', 'w')"
        code = (f"import sys; sys.path[:0] = [{str(Path(pick_up.__file__).parent)!r}]\nimport pick_up\n"
                "from pathlib import Path\n"
                f"print(pick_up.run_in_front([sys.executable, '-c', {child!r}], Path('.'), Path('up').exists, "
                "lambda: pick_up.Outcome(True, 'stopped'), every=.02))")
        job = subprocess.Popen([sys.executable, "-c", code], cwd=self.folder, stdout=subprocess.PIPE, text=True)

        # Act
        _, status = os.waitpid(job.pid, os.WUNTRACED)
        job.send_signal(signal.SIGCONT)
        said = job.communicate(timeout=20)[0]

        # Assert
        self.assertTrue(os.WIFSTOPPED(status))
        self.assertIn("done=True", said)

    def test_a_new_session_is_up_once_its_log_has_its_message(self) -> None:
        # Arrange
        log = self.folder / "log.jsonl"
        brief = '/a folder/with "quotes" and é/brief.md'
        new = FakeHarness("new", "New", Strip("new", "1", "x", IDLE, updated=time.time(), log=log),
                          Strip("new", "2", "y", IDLE, updated=time.time()))
        seen = []

        # Act
        for text in ("another", f"Carry on, from {brief}:"):
            log.write_text(json.dumps({"content": text}, ensure_ascii=False), encoding="utf-8")
            seen.append(pick_up.has_message(new, time.time(), brief))

        # Assert
        self.assertEqual(seen, [False, True])


if __name__ == "__main__":
    unittest.main()
