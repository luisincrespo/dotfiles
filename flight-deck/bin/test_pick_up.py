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
import termios
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pick_up  # noqa: E402
from air_boss import Choice  # noqa: E402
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
        self.meanwhile()
        return self.brief

    def meanwhile(self) -> None:
        """What happens while the brief is written."""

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
        self.up = up
        return once_up() if self.comes_up else None

    def strip(self, name: str, ago: float = 60, status: str = IDLE, **extra) -> Strip:
        log = self.root / f"{name}.jsonl"
        log.write_text("{}\n")
        return Strip("old", f"id-{name}", name, status, **{
            "cwd": self.work, "updated": self.now - ago, "session_id": f"id-{name}", "log": log, **extra})

    def pick(self, *others, typed=("1",), standing=(), into=None, **boss) -> bool:
        answers = iter(typed)
        self.into = into or FakeHarness("new", "New")
        return pick_up.pick_up(self.into, list(others), self.local, set(standing), ask=lambda _: next(answers), **boss)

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
        self.assertTrue(command[2].startswith("Carry on fix-login, a session from Old in this folder: you take over "
                                              f"from it (pick-up {brief.stem})."))
        self.assertIn(f"{brief}:\n\nThe brief.\n\n", command[2])
        self.assertIn("a new session in New", old.asked[0])
        self.assertEqual((brief.read_text(), brief.stat().st_mode & 0o777), ("The brief.\n", 0o600))
        self.assertEqual(old.stopped, ["id-fix-login"])
        self.assertIn(f"fix-login went on in New, and stopped in Old: `cd {self.work} && old open id-fix-login` opens "
                      "it again", self.text())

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

    def boss(self, first: bool, *went) -> "tuple[Choice, mock.Mock]":
        """@returns what the user can do with the Air Boss, and what does it, which returns each of these."""
        act = mock.Mock(side_effect=went)
        return Choice("air-boss", "opens here" if first else "moves here", act, first), act

    def test_the_air_boss_is_last_on_the_list_to_move_and_first_with_enter_where_it_runs(self) -> None:
        for first, typed, rows in ((False, "2", ["1  fix-login", "2  air-boss"]), (True, "", ["1  air-boss", "2  fix-login"])):
            with self.subTest(first=first):
                # Arrange
                self.said.clear()
                choice, act = self.boss(first, True)
                old = FakeHarness("old", "Old", self.strip("fix-login"))

                # Act
                done = self.pick(old, typed=(typed,), boss=choice)

                # Assert
                self.assertTrue(done)
                act.assert_called_once_with()
                self.assertEqual([" ".join(line.split()[:2]) for line in self.said if line.startswith("  ")],
                                 [" ".join(row.split()) for row in rows])
                self.assertEqual(self.ran, [])

    def test_the_question_says_what_can_be_done(self) -> None:
        sessions = [FakeHarness("old", "Old", self.strip("fix-login"))]
        for others, first, asks in ((sessions, False, "Carry on a session from another harness in New, or move the Air Boss there?"),
                                    ([], False, "Move the Air Boss to New?"),
                                    (sessions, True, "Open the Air Boss in New, or carry on a session from another harness there?"),
                                    ([], True, "Open the Air Boss in New?")):
            with self.subTest(asks=asks):
                # Arrange
                self.said.clear()
                choice, act = self.boss(first)

                # Act
                done = self.pick(*others, typed=("0" if first else "",), boss=choice)

                # Assert
                self.assertFalse(done)
                act.assert_not_called()
                self.assertEqual(self.said[0], f"\n{asks}")

    def test_when_the_air_boss_cant_move_now_its_asked_again_and_the_view_opens_where_it_runs_behind_it(self) -> None:
        # Arrange
        choice, act = self.boss(False, None, False)

        # Act
        done = self.pick(typed=("1", "1"), boss=choice)

        # Assert
        self.assertIs(done, False)
        self.assertEqual(act.call_count, 2)

    def test_the_air_bosss_own_sessions_arent_offered(self) -> None:
        # Arrange
        old = FakeHarness("old", "Old", self.strip("air-boss"), self.strip("fix-login"))

        # Act
        self.pick(old, typed=("",), bosses=lambda strip: strip.name == "air-boss")

        # Assert
        self.assertNotIn("air-boss", self.text())
        self.assertIn("fix-login", self.text())

    def test_one_harness_that_cant_be_read_keeps_no_others_sessions_from_being_offered(self) -> None:
        # Arrange
        broken = FakeHarness("broken", "Broken", self.strip("half-read"))
        broken.recent = lambda since: (strip if strip else {}["title"] for strip in (broken.found[0], None))

        # Act
        self.pick(broken, FakeHarness("old", "Old", self.strip("fix-login")))

        # Assert
        self.assertEqual(self.ran[0][0][1], "fix-login")
        self.assertIn("Couldn't read Broken's sessions, so none is offered: 'title'", self.text())

    def test_one_that_cant_write_a_brief_has_its_conversation_read(self) -> None:
        # Arrange
        strip = self.strip("fix-login")
        old = FakeHarness("old", "Old", strip)
        old.brief = Outcome(False, "limit reached")

        # Act
        self.pick(old)

        # Assert
        [(command, _)] = self.ran
        self.assertIn(f"read its conversation, in {strip.log}, with a JSON record on each line: its end", command[2])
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

    def test_one_that_began_a_turn_while_the_question_was_on_screen_isnt_carried_on(self) -> None:
        # Arrange
        old = Background("old", "Old", self.strip("fix-login"))
        old.listed = [self.strip("fix-login", status=WORKING, mid_turn=True)]

        # Act
        done = self.pick(old, typed=("1", ""))

        # Assert
        self.assertEqual((done, self.ran, old.asked), (False, [], []))
        self.assertIn("fix-login is in the middle of a turn", self.text())

    def test_one_resumed_elsewhere_while_the_question_was_on_screen_is_the_one_looked_at(self) -> None:
        # Arrange: a stopped session, whose conversation goes on in another background session, or in a terminal
        stopped = self.strip("fix-login", status=DONE)
        working = Strip(**{**stopped.__dict__, "id": "again", "status": WORKING})
        in_a_tab = Strip(**{**stopped.__dict__, "id": stopped.session_id, "status": IDLE, "openable": False})
        for running, before, asked, says in ((working, True, 0, "fix-login is in the middle of a turn"),
                                             (in_a_tab, True, 1, "fix-login is open in another terminal: close it"),
                                             (in_a_tab, False, 1, "didn't stop in Old: it's open in another terminal")):
            with self.subTest(says):
                old = Background("old", "Old", Strip(**{**stopped.__dict__, "id": "first"}))
                both = [old.found[0], running]
                old.listed = both if before else old.found
                old.meanwhile = lambda: setattr(old, "listed", both)
                self.said.clear()

                # Act
                self.pick(old, typed=("1", ""))

                # Assert
                self.assertEqual((len(old.asked), old.stopped), (asked, []))
                self.assertIn(says, self.text())
                (self.local / "state" / "pick-ups" / "carried-on.json").unlink(missing_ok=True)

    def test_only_this_attempts_own_session_says_the_new_one_is_up(self) -> None:
        # Arrange: an earlier attempt's, which read the same conversation and is still at work
        old = FakeHarness("old", "Old", self.strip("fix-login"))
        old.brief = Outcome(False, "limit reached")
        self.pick(old)
        [(earlier, _)] = self.ran
        (self.local / "state" / "pick-ups" / "carried-on.json").unlink()
        another, this = self.strip("another", ago=-60), self.strip("this", ago=-60)
        another.log.write_text(json.dumps({"content": earlier[2]}))

        # Act
        with mock.patch.object(pick_up, "datetime", mock.Mock(now=lambda _: datetime(2030, 1, 1))):
            self.pick(old)
        self.into.found = [another, this]
        before = self.up()
        this.log.write_text(json.dumps({"content": self.ran[1][0][2]}))

        # Assert
        self.assertEqual((before, self.up()), (False, True))

    def test_what_cant_be_kept_on_disk_stops_nothing(self) -> None:
        # Arrange
        self.local.mkdir()
        (self.local / "state").write_text("a file where the folder should be")
        old = Background("old", "Old", self.strip("fix-login"))

        # Act
        self.pick(old)

        # Assert
        self.assertIn("Its brief:\n\nThe brief.\n\n", self.ran[0][0][2])
        self.assertIn("fix-login went on in New, and stopped in Old", self.text())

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
        self.assertIn("Nothing shows that New took fix-login over, so it's as it was in Old. If it did, end one of the "
                      f"two, so that only one changes the files. Its brief is in {brief}", self.text())
        self.assertFalse(again)
        self.assertEqual(sum("  1  fix-login" in line for line in self.said), 2)

    def test_one_carried_on_is_offered_again_only_once_it_goes_on(self) -> None:
        # Arrange: one that goes on after its brief, and one whose log its harness writes to as it stops
        for old, wrote, went_on in ((FakeHarness("old", "Old", self.strip("fix-login")), None, -1),
                                    (Background("old", "Old", self.strip("fix-login")), -1, -60)):
            with self.subTest(type(old).__name__):
                self.pick(old)
                taken = pick_up.carried_on(self.local / "state" / "pick-ups")

                # Act
                before = pick_up.offered([old], set(), taken)[0]
                old.found = [self.strip("fix-login", ago=wrote)] if wrote else []
                stopped = pick_up.offered([old], set(), taken)[0]
                old.found = [self.strip("fix-login", ago=went_on)]
                after = pick_up.offered([old], set(), taken)[0]

                # Assert
                self.assertEqual((before, stopped, [strip.name for _, strip in after]), ([], [], ["fix-login"]))
                (self.local / "state" / "pick-ups" / "carried-on.json").unlink()

    def test_one_that_went_on_after_its_brief_isnt_stopped(self) -> None:
        # Arrange
        old = Background("old", "Old", self.strip("fix-login"))
        old.meanwhile = lambda: setattr(old, "listed", [self.strip("fix-login", ago=0)])

        # Act
        self.pick(old)

        # Assert
        self.assertEqual(old.stopped, [])
        self.assertIn("fix-login went on in New, but didn't stop in Old: it went on working after its handoff", self.text())

    def test_one_waiting_for_the_user_in_its_turn_stops_and_one_working_doesnt(self) -> None:
        for status, stopped in ((NEEDS_YOU, ["id-fix-login"]), (WORKING, [])):
            with self.subTest(status):
                # Arrange: both wait for the user as they're picked
                old = Background("old", "Old", self.strip("fix-login"))
                old.listed = [self.strip("fix-login", status=NEEDS_YOU, mid_turn=True)]
                old.meanwhile = lambda: setattr(old, "listed", [self.strip("fix-login", status=status, mid_turn=True)])

                # Act
                self.pick(old)

                # Assert
                self.assertEqual(old.stopped, stopped)
                (self.local / "state" / "pick-ups" / "carried-on.json").unlink()

    def test_one_open_in_another_terminal_isnt_stopped_and_the_user_is_told_to_close_it(self) -> None:
        # Arrange
        open_elsewhere = Background("old", "Old", self.strip("fix-login", openable=False))
        maybe = FakeHarness("old", "Old", self.strip("tidy-up", status=UNKNOWN))
        idle = FakeHarness("old", "Old", self.strip("idle-one"))  # one its harness lists, and can't stop
        idle.strips = lambda: idle.found
        closed = FakeHarness("old", "Old", self.strip("closed", status=DONE))

        # Act
        for old in (open_elsewhere, maybe, idle, closed):
            self.pick(old)

        # Assert
        self.assertEqual(open_elsewhere.stopped, [])
        self.assertIn("fix-login is open in another terminal: close it there", self.text())
        self.assertIn("If tidy-up is still open in Old, close it there", self.text())
        self.assertIn("If idle-one is still open in Old, close it there", self.text())
        self.assertNotRegex(self.text(), "closed is (still )?open")
        self.assertIn(f"It's still in Old as you left it: `cd {self.work} && old open id-fix-login` opens it again",
                      self.text())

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
        for what, suspend in (("itself", "os.kill(os.getpid(), signal.SIGSTOP)"), ("all", "os.kill(0, signal.SIGTSTP)")):
            with self.subTest(what):
                self.suspend(suspend)
                self.up.unlink()

    def test_ctrl_z_suspends_this_only_once_the_session_is(self) -> None:
        # Arrange: a Ctrl+Z the session doesn't stop on
        child = ("import os, signal, time; os.kill(os.getppid(), signal.SIGTSTP); time.sleep(.1); open('up', 'w')")

        # Act
        with mock.patch.object(os, "kill") as sent:
            went = self.run_it(child)

        # Assert
        self.assertEqual((went, sent.call_count), (Outcome(True, "stopped"), 0))

    def suspend(self, suspend: str) -> None:
        child = f"import os, signal; {suspend}; open('up', 'w')"
        code = (f"import sys; sys.path[:0] = [{str(Path(pick_up.__file__).parent)!r}]\nimport pick_up\n"
                "from pathlib import Path\n"
                f"print(pick_up.run_in_front([sys.executable, '-c', {child!r}], Path('.'), Path('up').exists, "
                "lambda: pick_up.Outcome(True, 'stopped'), every=.02))")
        job = subprocess.Popen([sys.executable, "-c", code], cwd=self.folder, stdout=subprocess.PIPE, text=True,
                               preexec_fn=os.setpgrp)

        # Act
        _, stopped = os.waitpid(job.pid, os.WUNTRACED)
        os.killpg(job.pid, signal.SIGCONT)
        _, ended = os.waitpid(job.pid, os.WUNTRACED)
        job.returncode = 0 if os.WIFEXITED(ended) else 1

        # Assert
        self.assertEqual((os.WIFSTOPPED(stopped), os.WIFEXITED(ended)), (True, True))
        with job.stdout:
            self.assertIn("done=True", job.stdout.read())

    def test_what_was_typed_during_the_brief_doesnt_reach_the_new_session(self) -> None:
        # Arrange
        with mock.patch.object(pick_up.sys, "stdin", mock.Mock(**{"isatty.return_value": True})) as stdin, \
                mock.patch.object(pick_up.termios, "tcflush") as dropped:

            # Act
            self.run_it("pass")

        # Assert
        dropped.assert_called_once_with(stdin.fileno(), termios.TCIFLUSH)

    def test_failing_to_tell_whether_its_up_isnt_the_end_of_it(self) -> None:
        # Arrange
        up = mock.Mock(side_effect=[RuntimeError("half a log"), True, True])

        # Act
        went = pick_up.run_in_front([sys.executable, "-c", "import time; time.sleep(.3)"], self.folder, up,
                                    lambda: Outcome(True, "stopped"), every=0.02)

        # Assert
        self.assertEqual(went, Outcome(True, "stopped"))

    def test_a_new_session_is_up_once_its_log_has_its_message(self) -> None:
        # Arrange
        log = self.folder / "log.jsonl"
        new = FakeHarness("new", "New", Strip("new", "1", "x", IDLE, updated=time.time(), log=log),
                          Strip("new", "2", "y", IDLE, updated=time.time()))
        seen = []

        # Act
        for text in ("another", "Carry on (pick-up 2027-old-1)"):
            log.write_text(json.dumps({"content": text}), encoding="utf-8")
            seen.append(bool(pick_up.log_with(new, time.time(), "2027-old-1")))

        # Assert
        self.assertEqual(seen, [False, True])


if __name__ == "__main__":
    unittest.main()
