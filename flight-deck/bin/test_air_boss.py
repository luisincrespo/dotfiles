#!/usr/bin/env python3
"""Tests for moving the Air Boss to another harness. Run: `python3 <this file>`.

The harnesses are fakes that keep one list of what happened, in order, and a session opened in front
of the user is stood in for.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import air_boss  # noqa: E402
from session_ops import DONE, IDLE, NEEDS_YOU, UNKNOWN, WORKING, Outcome, Sessions, Strip  # noqa: E402


class Front(Sessions):
    """A harness whose sessions run only in the terminal, in front of the user."""

    def __init__(self, key: str, name: str, did: list, *strips: Strip) -> None:
        self.key, self.harness, self.did = key, name, did
        self.found = list(strips)
        self.brief = Outcome(True, "Waiting on the security team.")

    def recent(self, since: float, live: bool = True):
        return (strip for strip in self.found if strip.updated >= since)

    def write_brief(self, strip: Strip, request: str) -> Outcome:
        self.did.append(f"{self.key} wrote for {strip.id}")
        self.request = request
        self.meanwhile()
        return self.brief

    def meanwhile(self) -> None:
        """What happens while the copy writes."""

    def carry_on_command(self, name: str, prompt: str) -> Optional[list]:
        return [self.key, prompt]

    def reopen_command(self, strip: Strip) -> str:
        return f"{self.key} open {strip.id}"

    def skill_prompt(self, skill: str, request: str) -> str:
        return f"/{skill} {request}"


class Idle(Front):
    """One that starts sessions in the background and can rename them, but not stop one."""

    starts = Outcome(True, "started it")
    can = Outcome(True, "would")
    fails = False

    def strips(self) -> list:
        if self.fails:
            raise RuntimeError("no answer")
        return self.found

    def start(self, name: str, folder: Path, prompt: str, dry: bool = False) -> Outcome:
        if dry:
            return self.can
        self.did.append(f"{self.key} started {name} in {folder.name}: {prompt}")
        return self.starts

    def rename(self, session, name: str, dry: bool = False) -> Outcome:
        self.did.append(f"{self.key} renamed {session.job} {name}")
        return self.renames

    renames = Outcome(True, "renamed")


class Background(Idle):
    """One that can stop and resume them too."""

    stops = Outcome(True, "stopped")
    resumes = Outcome(True, "resumed it")

    def stop(self, session, dry: bool = False) -> Outcome:
        self.did.append(f"{self.key} stopped {session.job}")
        return self.stops

    def resume(self, session, message: str, dry: bool = False) -> Outcome:
        self.did.append(f"{self.key} resumed {session.session_id}: {message[:40]}")
        return self.resumes


class AirBossTest(unittest.TestCase):

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(mock.patch.stopall)
        self.root = Path(tmp.name)
        self.folder, self.work = self.root / "air-boss", self.root / "deck"
        for folder in (self.folder, self.work):
            folder.mkdir()
        self.did: list[str] = []
        self.said: list[str] = []
        mock.patch("builtins.print", lambda *text, **_: self.said.append(" ".join(map(str, text)))).start()
        mock.patch.object(air_boss, "run_in_front", self.run_in_front).start()
        mock.patch.object(air_boss, "log_with", lambda into, began, mark: self.root / "new.jsonl").start()
        self.comes_up = True
        self.where = "bg"

    def run_in_front(self, command, folder, up, once_up):
        self.did.append(f"opened {' '.join(command).splitlines()[0]} in {folder.name}")
        self.opened = command
        return once_up() if self.comes_up and up() else None

    def set_home(self, key: str):
        before, self.where = self.where, key
        self.did.append(f"config says {key}")

        def undo() -> None:
            self.where = before
            self.did.append(f"config says {before} again")
        return undo

    def strip(self, status: str = IDLE, name: str = "air-boss", **extra) -> Strip:
        log = self.root / "old.jsonl"
        log.write_text("{}\n")
        return Strip(**{"harness": "", "id": "1", "name": name, "status": status, "cwd": self.work, "updated": time.time(),
                        "session_id": "s1", "log": log, **extra})

    def boss(self, home: Optional[Sessions], key: str = "") -> air_boss.AirBoss:
        role = SimpleNamespace(name="air-boss", command="/fd-own flight-deck", folder=self.folder, launch_dir=self.work,
                               harness=key or home.key)
        return air_boss.AirBoss(role, home, self.root / "local", self.set_home)

    def move(self, home: Optional[Sessions], into: Sessions, key: str = ""):
        return self.boss(home, key).choice(into).act()

    def notes_left(self) -> "list[Path]":
        return list((self.folder / "inbox").glob("*"))

    def text(self) -> str:
        return "\n".join(self.said)

    def test_the_old_one_stops_before_the_new_one_opens_with_what_the_notes_lack_in_the_inbox(self) -> None:
        # Arrange
        old, new = Background("bg", "Back", self.did, self.strip()), Front("tty", "Front", self.did)
        choice = self.boss(old).choice(new)

        # Act
        done = choice.act()

        # Assert
        [note] = self.notes_left()
        self.assertEqual((choice.name, choice.does, choice.first), ("air-boss", "Back          moves here for good", False))
        self.assertEqual((done, self.where), (True, "tty"))
        self.assertEqual(self.did, ["bg wrote for 1", "config says tty", "bg stopped 1", "opened tty /fd-own flight-deck in deck",
                                    "bg renamed 1 air-boss-retired"])
        self.assertIn(f"{self.folder / 'notes.md'}", old.request)
        self.assertIn("You take the role over from its session in Back.", self.opened[1])
        self.assertIn("This role moved from Back to Front", note.read_text())
        self.assertIn("Waiting on the security team.\n\nIts conversation is in ", note.read_text())
        self.assertEqual(note.stat().st_mode & 0o777, 0o600)
        self.assertIn("air-boss moved to Front. Its duties run while it's open there, and `flight-deck start` opens it.",
                      self.text())

    def test_into_a_harness_with_background_sessions_its_own_view_opens_after(self) -> None:
        # Arrange: opened in front before, so known by its log alone
        old = Front("tty", "Front", self.did, self.strip(name="a title of its own"))
        boss = self.boss(old)
        boss.remember(boss.home.key, self.root / "old.jsonl")

        # Act
        done = boss.choice(Background("bg", "Back", self.did)).act()

        # Assert
        self.assertIs(done, False)
        self.assertEqual(self.did, ["tty wrote for 1", "config says bg", "bg started air-boss in deck: /fd-own flight-deck\n\n"
                                    "You take the role over from its session in Front."])
        self.assertIn("air-boss moved to Back, where `flight-deck start` brings it up from now on.", self.text())

    def test_one_that_cant_be_stopped_from_outside_gives_up_the_name_only(self) -> None:
        # Arrange
        old = Idle("bg", "Back", self.did, self.strip())

        # Act
        done = self.move(old, Front("tty", "Front", self.did))

        # Assert
        self.assertTrue(done)
        self.assertEqual(self.did[2:], ["opened tty /fd-own flight-deck in deck", "bg renamed 1 air-boss-retired"])

    def test_with_no_session_or_harness_left_the_notes_are_enough(self) -> None:
        for home in (Background("bg", "Back", self.did), None):
            with self.subTest(home=home):
                # Arrange
                self.did.clear()

                # Act
                done = self.move(home, Front("tty", "Front", self.did), key="bg")

                # Assert
                self.assertTrue(done)
                self.assertEqual(self.did, ["config says tty", "opened tty /fd-own flight-deck in deck"])
                self.assertTrue(any("the notes are all there is" in note.read_text() for note in self.notes_left()))

    def test_one_that_waits_for_an_approval_is_stopped_where_it_can_be(self) -> None:
        # Arrange
        old = Background("bg", "Back", self.did, self.strip(NEEDS_YOU, mid_turn=True))

        # Act
        done = self.move(old, Front("tty", "Front", self.did))

        # Assert
        self.assertTrue(done)
        self.assertIn("bg stopped 1", self.did)

    def test_an_old_one_that_cant_be_renamed_is_named_for_the_user_to(self) -> None:
        # Arrange
        slow = mock.Mock(side_effect=subprocess.TimeoutExpired("bg rename", 60))

        # Act
        with mock.patch.object(Background, "rename", slow):
            done = self.move(Background("bg", "Back", self.did, self.strip()), Background("new", "New", self.did))

        # Assert
        self.assertIs(done, False)
        self.assertEqual(self.where, "new")
        self.assertIn("Rename the old air-boss in Back yourself, since it no longer holds the role", self.text())

    def test_one_that_ended_isnt_stopped_and_one_with_a_name_of_its_own_keeps_it(self) -> None:
        # Arrange
        old = Background("bg", "Back", self.did, self.strip(DONE, name="a title of its own"))
        boss = self.boss(old)
        boss.remember(boss.home.key, self.root / "old.jsonl")

        # Act
        done = boss.choice(Front("tty", "Front", self.did)).act()

        # Assert
        self.assertTrue(done)
        self.assertEqual(self.did, ["bg wrote for 1", "config says tty", "opened tty /fd-own flight-deck in deck"])

    def test_one_that_cant_write_has_its_conversation_read(self) -> None:
        # Arrange
        old = Background("bg", "Back", self.did, self.strip())
        old.brief = Outcome(False, "out of quota")

        # Act
        self.move(old, Front("tty", "Front", self.did))

        # Assert
        [note] = self.notes_left()
        self.assertIn(f"(out of quota). Its conversation is in {self.root / 'old.jsonl'}, with a JSON record on each line: "
                      "read its end for that.", note.read_text())

    def test_when_the_new_one_doesnt_come_up_the_old_one_goes_on_and_nothing_else_changed(self) -> None:
        # Arrange
        self.comes_up = False
        failing = Background("new", "New", self.did)
        failing.starts = Outcome(False, "no quota")

        for into, done in ((Front("tty", "Front", self.did), True), (failing, None)):
            with self.subTest(into=into.key):
                self.did.clear()

                # Act
                went = self.move(Background("bg", "Back", self.did, self.strip()), into)

                # Assert: config says so before it goes on, since it checks
                self.assertIs(went, done)
                self.assertEqual(self.did[-2], "config says bg again")
                self.assertTrue(self.did[-1].startswith("bg resumed s1: The user was moving your role"))
                self.assertFalse([each for each in self.did if "renamed" in each])
                self.assertEqual((self.where, self.notes_left()), ("bg", []))
                self.assertIn(f"Nothing shows that air-boss came up in {into.harness}, so it stays in Back.", self.text())

    def test_when_the_old_one_cant_go_on_either_how_to_open_it_is_said(self) -> None:
        # Arrange
        self.comes_up = False
        old = Background("bg", "Back", self.did, self.strip())
        old.resumes = Outcome(False, "not trusted")

        # Act
        self.move(old, Front("tty", "Front", self.did))

        # Assert
        self.assertIn(f"not trusted. To have it go on: `cd {self.work} && bg open 1`", self.text())

    def test_it_stays_while_it_cant_be_let_go_and_the_question_is_asked_again(self) -> None:
        for old, why in ((Background("bg", "Back", self.did, self.strip(WORKING)), "in the middle of a turn"),
                         (Background("bg", "Back", self.did, self.strip(openable=False)),
                          "open in Back, in another window: close it there"),
                         (Idle("bg", "Back", self.did, self.strip(NEEDS_YOU, mid_turn=True)), "waits for your answer in Back"),
                         (Background("bg", "Back", self.did, self.strip(paused=True)), "paused for the day")):
            with self.subTest(why=why):
                # Act
                went = self.move(old, Front("tty", "Front", self.did))

                # Assert
                self.assertIsNone(went)
                self.assertEqual(self.did, [])
                self.assertIn(why, self.said[-1])

    def test_it_stays_when_it_did_something_while_its_copy_wrote(self) -> None:
        for kind, since in ((Background, {"status": WORKING}), (Background, {"updated": time.time() + 9}),
                            (Front, {"openable": False})):
            with self.subTest(kind=kind, since=since):
                # Arrange
                self.did.clear()
                old = kind("bg", "Back", self.did, self.strip(NEEDS_YOU))
                old.meanwhile = lambda: old.found.__setitem__(0, replace(old.found[0], **since))

                # Act
                went = self.move(old, Front("tty", "Front", self.did))

                # Assert
                self.assertIsNone(went)
                self.assertEqual(self.did, ["bg wrote for 1", "config says tty", "config says bg again"])
                self.assertEqual(self.notes_left(), [])

    def test_it_stays_when_a_session_has_its_name_where_it_would_go(self) -> None:
        # Arrange
        there = Background("new", "New", self.did, self.strip(id="2", session_id="s2"))

        # Act
        went = self.move(Background("bg", "Back", self.did, self.strip()), there)

        # Assert
        self.assertIsNone(went)
        self.assertEqual(self.did, [])
        self.assertIn("a session called air-boss runs in New already", self.said[-1])

    def test_one_that_may_be_open_unseen_is_for_the_user_to_close(self) -> None:
        # Act
        went = self.move(Idle("bg", "Back", self.did, self.strip(UNKNOWN)), Front("tty", "Front", self.did))

        # Assert
        self.assertTrue(went)
        self.assertEqual(self.said[0], "If air-boss is still open in a Back window, close it: only one may hold the role.")

    def test_one_opened_in_front_is_found_however_long_ago_it_changed(self) -> None:
        # Arrange
        long_ago = time.time() - 60 * 24 * 60 * 60
        old = Front("tty", "Front", self.did, self.strip(DONE, name="a title", updated=long_ago))
        os.utime(self.root / "old.jsonl", (long_ago + 60, long_ago + 60))
        boss = self.boss(old)
        boss.remember(boss.home.key, self.root / "old.jsonl")

        into = Background("bg", "Back", self.did)
        asked = mock.patch.object(into, "recent", wraps=into.recent).start()

        # Act
        boss.choice(into).act()

        # Assert: and the other harness isn't searched that far back
        self.assertEqual(self.did[0], "tty wrote for 1")
        self.assertGreater(asked.call_args.args[0], long_ago + 60)

    def test_one_its_harness_lists_as_ended_may_still_be_open_unseen(self) -> None:
        # Arrange
        old = Idle("bg", "Back", self.did, self.strip(DONE))
        unseen = [replace(old.found[0], status=UNKNOWN)]

        # Act
        with mock.patch.object(old, "recent", lambda since: iter(unseen)):
            self.move(old, Front("tty", "Front", self.did))

        # Assert
        self.assertIn("If air-boss is still open in a Back window, close it", self.said[0])

    def test_a_stop_that_takes_too_long_goes_by_whether_it_stopped(self) -> None:
        for after, went, did in ((DONE, True, ["opened tty /fd-own flight-deck in deck", "bg renamed 1 air-boss-retired"]),
                                 (IDLE, None, ["config says bg again"])):
            with self.subTest(after=after):
                # Arrange
                self.did.clear()
                self.where = "bg"
                old = Background("bg", "Back", self.did, self.strip())

                def stop(session):
                    old.found[0] = replace(old.found[0], status=after)
                    raise subprocess.TimeoutExpired("bg stop", 120)

                # Act
                with mock.patch.object(Background, "stop", lambda _, session: stop(session)):
                    done = self.move(old, Front("tty", "Front", self.did))

                # Assert
                self.assertEqual((done, self.did[2:]), (went, did))
                self.assertEqual("`flight-deck start` brings it up again if it stopped" in self.said[-1], not went)

    def test_a_start_that_takes_too_long_goes_by_whether_it_runs(self) -> None:
        for runs, went, last in ((True, False, "bg renamed 1 air-boss-retired"), (False, None, "bg resumed s1")):
            with self.subTest(runs=runs):
                # Arrange
                self.did.clear()
                into = Background("new", "New", self.did)

                def start(*_, dry=False):
                    if dry:
                        return Outcome(True, "would")
                    into.found = [self.strip(id="2", session_id="s2")] if runs else []
                    raise subprocess.TimeoutExpired("new --bg", 120)

                # Act
                with mock.patch.object(into, "start", start):
                    done = self.move(Background("bg", "Back", self.did, self.strip()), into)

                # Assert
                self.assertEqual(done, went)
                self.assertTrue(self.did[-1].startswith(last))

    def test_what_fails_on_the_way_back_keeps_nothing_else_from_being_put_back(self) -> None:
        # Arrange
        self.comes_up = False
        slow = mock.Mock(side_effect=subprocess.TimeoutExpired("bg resume", 120))

        # Act
        with mock.patch.object(Path, "unlink", side_effect=OSError("read-only")), \
                mock.patch.object(Background, "resume", slow):
            self.move(Background("bg", "Back", self.did, self.strip()), Front("tty", "Front", self.did))

        # Assert
        self.assertEqual(self.where, "bg")
        slow.assert_called_once()
        self.assertIn("read-only", self.text())
        self.assertIn(f"To have it go on: `cd {self.work} && bg open 1`", self.text())

    def test_what_cant_be_done_leaves_it_where_it_is(self) -> None:
        def untrusted(old, into): into.can = Outcome(False, "the folder isn't trusted")
        def unlisted(old, into): old.fails = True
        def unstopped(old, into): old.stops = Outcome(False, "couldn't stop it")
        def unwritable(old, into): self.set_home = mock.Mock(side_effect=OSError("read-only"))
        def no_folder(old, into): self.work.rmdir()
        for broken, why in ((untrusted, "the folder isn't trusted"), (unlisted, "no answer"), (unstopped, "couldn't stop it"),
                            (unwritable, "read-only"), (no_folder, "isn't there")):
            with self.subTest(why=why):
                # Arrange
                self.did.clear()
                old, into = Background("bg", "Back", self.did, self.strip()), Background("new", "New", self.did)
                broken(old, into)

                # Act
                went = self.move(old, into)

                # Assert
                self.assertIsNone(went)
                self.assertFalse([each for each in self.did if "started" in each or "renamed" in each or "resumed" in each])
                self.assertEqual((self.where, self.notes_left()), ("bg", []))
                self.assertIn(why, self.said[-1])

    def test_leaving_it_with_ctrl_c_once_the_old_one_stopped_has_that_one_go_on(self) -> None:
        # Arrange
        old = Background("bg", "Back", self.did, self.strip())

        # Act
        with mock.patch.object(air_boss, "run_in_front", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.move(old, Front("tty", "Front", self.did))

        # Assert
        self.assertEqual(self.where, "bg")
        self.assertTrue(self.did[-1].startswith("bg resumed s1"))

    def test_where_it_runs_in_the_terminal_picking_that_opens_it_unless_its_open(self) -> None:
        # Arrange
        front = Front("tty", "Front", self.did)
        boss = self.boss(front)

        # Act
        choice = boss.choice(front)
        done = choice.act()
        front.found = [self.strip(name="a title", log=self.root / "new.jsonl", openable=False)]
        again = boss.choice(front)

        # Assert
        self.assertEqual((choice.does, choice.first, done), ("opens here, from its notes", True, True))
        self.assertEqual(self.did, ["opened tty /fd-own flight-deck in deck"])
        self.assertIsNone(again)
        self.assertIn("air-boss is open in Front already, in another window.", self.text())
        self.assertTrue(boss.held_by(front.found[0]))

    def test_where_its_folder_is_gone_it_cant_open_and_the_harnesss_own_view_does(self) -> None:
        # Arrange
        front = Front("tty", "Front", self.did)
        self.work.rmdir()

        # Act
        done = self.boss(front).choice(front).act()

        # Assert
        self.assertIs(done, False)
        self.assertEqual(self.did, [])
        self.assertIn(f"the folder it starts in, {self.work}, isn't there", self.said[-1])

    def test_where_it_runs_in_the_background_it_starts_when_it_isnt_running(self) -> None:
        for strips, did in (([], ["bg started air-boss in deck: /fd-own flight-deck"]),
                            ([self.strip(UNKNOWN)], ["bg started air-boss in deck: /fd-own flight-deck",
                                                     "bg renamed 1 air-boss-retired"]),
                            ([self.strip(DONE)], ["bg started air-boss in deck: /fd-own flight-deck",
                                                  "bg renamed 1 air-boss-retired"]),
                            ([self.strip(DONE), replace(self.strip(IDLE), id="2")], [])):
            with self.subTest(strips=strips):
                # Arrange
                self.did.clear()
                harness = Idle("bg", "Back", self.did, *strips)

                # Act
                choice = self.boss(harness).choice(harness)

                # Assert
                self.assertIsNone(choice)
                self.assertEqual(self.did, did)

    def test_start_already_resumed_it_in_the_harness_whose_roles_it_resumes(self) -> None:
        # Arrange
        harness = Background(air_boss.ROLES_RUN_IN, "Back", self.did)

        # Act
        choice = self.boss(harness).choice(harness)

        # Assert
        self.assertEqual((choice, self.did), (None, []))

    def test_it_isnt_offered_where_it_cant_run(self) -> None:
        # Arrange
        class Bare(Sessions):
            key = "bare"

        # Act
        choice = self.boss(Background("bg", "Back", self.did)).choice(Bare())

        # Assert
        self.assertIsNone(choice)

    def test_what_cant_be_recorded_keeps_it_from_nothing(self) -> None:
        # Arrange
        boss = self.boss(Front("tty", "Front", self.did))
        (self.root / "local").write_text("a file where the folder goes")

        # Act
        boss.remember("tty", self.root / "new.jsonl")

        # Assert
        self.assertEqual(boss.logs(), [])


if __name__ == "__main__":
    unittest.main()
