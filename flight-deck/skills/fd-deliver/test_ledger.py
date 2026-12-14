#!/usr/bin/env python3
"""Tests for ledger.py, fd-deliver's task ledgers. Run: `python3 <this file>`."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ledger  # noqa: E402


class LedgerTestCase(unittest.TestCase):
    """A ledger folder of its own, with no shared state backend."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.local = Path(self.tmp.name) / "local"
        self.env = mock.patch.dict(os.environ, {"AGENTS_LOCAL": str(self.local), "AGENTS_STATE": "none",
                                                "HOME": str(Path(self.tmp.name) / "home")})
        self.env.start()
        ledger.folder().mkdir(parents=True)

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def seed(self, name: str, **fields: object) -> Path:
        path = ledger.folder() / f"{name}.json"
        path.write_text(json.dumps({"phase": "execute", "session": None, "units": [], **fields}))
        return path

    def session(self, path: Path) -> dict:
        return json.loads(path.read_text())["session"]


def ago(**delta: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat(timespec="seconds")


class HoldTest(LedgerTestCase):

    def test_a_task_nobody_holds_is_taken(self) -> None:
        # Arrange
        path = self.seed("acme-web-abc-1")

        # Act
        code, said, wrote = ledger.hold(path, "s1", "claude-code", "web-abc", take=False)

        # Assert
        self.assertEqual((code, wrote), (0, True))
        self.assertIn("took it", said)
        held = self.session(path)
        self.assertEqual((held["id"], held["harness"], held["name"], held["machine"]),
                         ("s1", "claude-code", "web-abc", ledger.machine()))

    def test_its_holder_checking_again_soon_writes_nothing(self) -> None:
        # Arrange
        path = self.seed("acme-web-abc-1", session={"id": "s1", "machine": ledger.machine(),
                                                    "machine_id": ledger.machine_id(),
                                                    "seen": ago(minutes=10)})
        before = path.read_text()

        # Act
        code, said, wrote = ledger.hold(path, "s1", None, None, take=False)

        # Assert
        self.assertEqual((code, said, wrote), (0, "held by this session", False))
        self.assertEqual(path.read_text(), before)

    def test_its_holder_refreshes_seen_once_a_beat_has_passed(self) -> None:
        # Arrange
        path = self.seed("acme-web-abc-1", session={"id": "s1", "machine": ledger.machine(),
                                                    "seen": ago(hours=2)})

        # Act
        code, _, wrote = ledger.hold(path, "s1", None, None, take=False)

        # Assert
        self.assertEqual((code, wrote), (0, True))
        seen = ledger.parse_time(self.session(path)["seen"])
        self.assertLess(datetime.now(timezone.utc) - seen, timedelta(minutes=1))

    def test_another_session_is_told_who_holds_it_and_changes_nothing(self) -> None:
        # Arrange
        path = self.seed("acme-web-abc-1", session={"id": "s1", "name": "web-abc",
                                                    "machine": "mac-mini", "seen": ago(minutes=20)})
        before = path.read_text()

        # Act
        code, said, wrote = ledger.hold(path, "s2", None, None, take=False)

        # Assert
        self.assertEqual((code, wrote), (ledger.HELD_ELSEWHERE, False))
        self.assertIn("web-abc", said)
        self.assertIn("mac-mini", said)
        self.assertNotIn("gone quiet", said)
        self.assertEqual(path.read_text(), before)

    def test_a_holder_unseen_past_the_quiet_window_is_called_gone_quiet(self) -> None:
        # Arrange
        path = self.seed("acme-web-abc-1", session={"id": "s1", "seen": ago(hours=5)})

        # Act
        _, said, _ = ledger.hold(path, "s2", None, None, take=False)

        # Assert
        self.assertIn("gone quiet", said)

    def test_take_moves_the_task_to_this_session(self) -> None:
        # Arrange
        path = self.seed("acme-web-abc-1", session={"id": "s1", "name": "web-abc",
                                                    "seen": ago(hours=5)})

        # Act
        code, said, wrote = ledger.hold(path, "s2", "claude-code", "web-abc-2", take=True)

        # Assert
        self.assertEqual((code, wrote), (0, True))
        self.assertIn("took it over from web-abc", said)
        self.assertEqual(self.session(path)["id"], "s2")

    def test_a_holder_recorded_before_holds_were_checked_is_free(self) -> None:
        # Arrange: the old prose wrote `session` with whatever id it had, never `since` nor `seen`
        path = self.seed("acme-web-abc-1", session={"harness": "claude-code", "id": "job-7",
                                                    "name": "web-abc"})

        # Act
        code, said, wrote = ledger.hold(path, "s1", "claude-code", None, take=False)

        # Assert
        self.assertEqual((code, wrote), (0, True))
        self.assertIn("nobody held it", said)
        self.assertEqual((self.session(path)["id"], self.session(path)["name"]), ("s1", "web-abc"))

    def test_a_holder_on_another_machine_of_the_same_name_isnt_called_this_one(self) -> None:
        # Arrange: cloud containers share a hostname, so the name alone can't tell them apart
        path = self.seed("acme-web-abc-1", session={"id": "s1", "machine": ledger.machine(),
                                                    "machine_id": "elsewhere", "since": ago(hours=1),
                                                    "seen": ago(minutes=5)})

        # Act
        _, said, _ = ledger.hold(path, "s2", None, None, take=False)
        listed = ledger.summary(path, json.loads(path.read_text()), datetime.now(timezone.utc))

        # Assert
        self.assertNotIn("this machine", said)
        self.assertFalse(listed["here"])

    def test_a_missing_ledger_is_an_error(self) -> None:
        # Arrange
        path = ledger.folder() / "nothing.json"

        # Act, Assert
        with self.assertRaises(ValueError):
            ledger.hold(path, "s1", None, None, take=False)

    def test_a_missing_ledger_exits_apart_from_a_no(self) -> None:
        # Arrange
        out = io.StringIO()

        # Act
        with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
            codes = [ledger.main([command, "nothing"]) for command in ("landed", "close")]
            codes.append(ledger.main(["unit", "nothing", "1", "merged", "--pr", "3"]))

        # Assert
        self.assertEqual(codes, [ledger.CANT_RUN] * 3)


class ListTest(LedgerTestCase):

    def test_finished_tasks_are_left_out_unless_asked_for(self) -> None:
        # Arrange
        self.seed("acme-web-abc-1", repo="acme/web")
        self.seed("acme-web-abc-2", repo="acme/web", phase="done")

        # Act
        open_only, _ = ledger.tasks()
        every, _ = ledger.tasks(include_done=True)

        # Assert
        self.assertEqual([t["ledger"] for t in open_only], ["acme-web-abc-1"])
        self.assertEqual(sorted(t["ledger"] for t in every), ["acme-web-abc-1", "acme-web-abc-2"])

    def test_a_project_narrows_the_list_to_its_tasks(self) -> None:
        # Arrange
        self.seed("acme-web-abc-1", project_ref={"url": "https://notes/p1"})
        self.seed("acme-web-abc-2", project_ref={"url": "https://notes/p2"})

        # Act
        found, _ = ledger.tasks(project="https://notes/p1")

        # Assert
        self.assertEqual([t["ledger"] for t in found], ["acme-web-abc-1"])

    def test_each_task_says_who_holds_it_and_how_to_resume_it(self) -> None:
        # Arrange
        self.seed("acme-web-abc-1", repo="acme/web", phase="babysit",
                  units=[{"id": 1, "status": "open", "pr_number": 12}],
                  session={"id": "s1", "name": "web-abc", "seen": ago(hours=6)})

        # Act
        found, _ = ledger.tasks()
        shown = ledger.show(found)

        # Assert
        self.assertTrue(found[0]["quiet"])
        self.assertIn("units 1 (open #12)", shown)
        self.assertIn("web-abc", shown)
        self.assertIn("resume: /fd-deliver acme-web-abc-1 --resume, in a checkout of acme/web", shown)

    def test_a_task_marked_done_that_still_waits_is_open_not_done(self) -> None:
        # Arrange
        self.seed("acme-web-abc-1", phase="done", units=[
            {"id": 1, "status": "merged", "pr_number": 12, "needs_staging_verification": True}])
        self.seed("acme-web-abc-2", phase="done", units=[{"id": 1, "status": "open", "pr_number": 13}])
        self.seed("acme-web-abc-3", phase="done", units=[
            {"id": 1, "status": "merged", "pr_number": 14, "prod_checks": [{"check": "logs"}]}])
        self.seed("acme-web-abc-4", phase="done", carried_over=[{"from": "x", "item": "y"}])
        self.seed("acme-web-abc-5", phase="done", units=[
            {"id": 1, "status": "merged", "pr_number": 15, "needs_staging_verification": True,
             "staging_verified": {"result": "pass"}}, {"id": 2, "status": "dropped"}])
        self.seed("acme-web-abc-6", phase="done", units=[
            {"id": 1, "status": "merged", "pr_number": 16}, {"id": 2, "status": "closed", "pr_number": 17}])

        # Act
        open_only, _ = ledger.tasks()
        every, _ = ledger.tasks(include_done=True)

        # Assert
        self.assertEqual([t["ledger"] for t in open_only],
                         ["acme-web-abc-1", "acme-web-abc-2", "acme-web-abc-3", "acme-web-abc-4",
                          "acme-web-abc-6"])
        self.assertEqual([t["ledger"] for t in every if t["done"]], ["acme-web-abc-5"])
        self.assertEqual(ledger.waiting(ledger.read(ledger.folder() / "acme-web-abc-6.json")),
                         ["a decision on unit 2's closed PR"])

    def test_the_list_has_an_open_group_saying_what_is_left_and_a_done_one(self) -> None:
        # Arrange
        self.seed("acme-web-abc-1", repo="acme/web", phase="babysit")
        self.seed("acme-web-abc-2", repo="acme/web", phase="done",
                  units=[{"id": 1, "status": "merged", "pr_number": 12}])
        self.seed("acme-web-abc-3", repo="acme/web", phase="done",
                  units=[{"id": 1, "status": "merged", "pr_number": 13, "needs_staging_verification": True},
                         {"id": 2, "status": "open", "pr_number": 14}])
        found, _ = ledger.tasks(include_done=True)

        # Act
        shown = ledger.show(found).splitlines()

        # Assert
        self.assertEqual(shown[0], f"Open tasks (2), in {ledger.folder()}:")
        self.assertEqual(shown[1], "  acme-web-abc-1 (babysit)")
        self.assertIn("    still to do: unit 2's merge; unit 1's staging verification", shown)
        self.assertEqual(shown[-2:], ["Done tasks (1):", "  acme-web-abc-2 (done), units 1 (merged #12)"])

    def test_a_path_under_the_home_folder_is_shown_from_tilde(self) -> None:
        # Arrange
        paths = [Path.home() / ".agents" / "local" / "state" / "tasks", Path("/srv/tasks")]

        # Act
        shown = [ledger.shown(path) for path in paths]

        # Assert
        self.assertEqual(shown, ["~/.agents/local/state/tasks", "/srv/tasks"])

    def test_the_holder_line_shortens_a_uuid_and_says_just_now_under_a_minute(self) -> None:
        # Arrange
        self.seed("acme-web-abc-1", session={
            "id": "0f3a9c2e-1b2c-4d5e-8f90-123456789abc", "name": "web-abc-5", "harness": "claude-code",
            "machine": "laptop", "machine_id": "elsewhere", "seen": ago(seconds=20)})
        self.seed("acme-web-abc-2", session={"id": "0f3a9c2e-1b2c-4d5e-8f90-123456789abc",
                                             "machine": "laptop", "seen": ago(minutes=5)})

        # Act
        found, _ = ledger.tasks()

        # Assert
        self.assertEqual([t["holder"] for t in found], [
            "web-abc-5 (claude-code, session 0f3a9c2e) on laptop, seen just now",
            "session 0f3a9c2e on laptop, last seen 5m ago"])

    def test_an_unreadable_ledger_is_noted_and_the_rest_listed(self) -> None:
        # Arrange
        self.seed("acme-web-abc-1")
        (ledger.folder() / "broken.json").write_text("{")

        # Act
        found, notes = ledger.tasks()

        # Assert
        self.assertEqual([t["ledger"] for t in found], ["acme-web-abc-1"])
        self.assertEqual(len(notes), 1)


def unit(id: int, status: str, **fields: object) -> dict:
    return {"id": id, "branch": f"unit-{id}", "status": status, "pr_number": None, **fields}


class UnitTest(LedgerTestCase):

    def test_a_unit_moves_along_its_way_found_by_id_or_branch(self) -> None:
        # Arrange
        path = self.seed("t", units=[unit(1, "executing")])

        # Act
        opened = ledger.move_unit(path, "1", "open", 12)
        merged = ledger.move_unit(path, "unit-1", "merged", None)

        # Assert
        self.assertEqual((opened[0], merged[0]), (0, 0))
        self.assertEqual(json.loads(path.read_text())["units"][0],
                         unit(1, "merged", pr_number=12))

    def test_a_move_it_cant_make_changes_nothing(self) -> None:
        # Arrange
        path = self.seed("t", units=[unit(1, "merged", pr_number=12), unit(2, "pending")])
        before = path.read_text()

        # Act
        reopened = ledger.move_unit(path, "1", "open", None)
        no_pr = ledger.move_unit(path, "2", "open", None)
        other_pr = ledger.move_unit(path, "1", "merged", 13)

        # Assert
        self.assertEqual([code for code, _ in (reopened, no_pr, other_pr)], [1, 1, 1])
        self.assertIn("can't go from merged to open", reopened[1])
        self.assertEqual(path.read_text(), before)

    def test_moving_to_where_it_is_already_writes_nothing(self) -> None:
        # Arrange
        path = self.seed("t", units=[unit(1, "open", pr_number=12)])
        before = path.stat().st_mtime_ns

        # Act
        code, said = ledger.move_unit(path, "1", "open", 12)

        # Assert
        self.assertEqual(code, 0)
        self.assertIn("already", said)
        self.assertEqual(path.stat().st_mtime_ns, before)

    def test_only_a_merged_units_branch_is_left_for_the_last_cleanup(self) -> None:
        # Arrange
        path = self.seed("t", units=[unit(1, "merged", pr_number=12), unit(2, "open", pr_number=13)])

        # Act
        left = ledger.move_unit(path, "1", "merged", None, branch_left=True)
        again = ledger.move_unit(path, "1", "merged", None, branch_left=True)
        unmerged = ledger.move_unit(path, "2", "open", None, branch_left=True)

        # Assert
        self.assertEqual([code for code, _ in (left, again, unmerged)], [0, 0, 1])
        self.assertIn("already", again[1])
        self.assertEqual(json.loads(path.read_text())["units"],
                         [unit(1, "merged", pr_number=12, branch_left=True),
                          unit(2, "open", pr_number=13)])

    def test_a_new_units_branch_is_recorded_then_finds_it(self) -> None:
        # Arrange
        path = self.seed("t", units=[{"id": 1, "branch": None, "status": "pending"}])

        # Act
        started = ledger.move_unit(path, "1", "executing", None, branch="feat/x")
        opened = ledger.move_unit(path, "feat/x", "open", 12)
        renamed = ledger.move_unit(path, "1", "open", None, branch="feat/y")

        # Assert
        self.assertEqual((started[0], opened[0], renamed[0]), (0, 0, 1))
        self.assertEqual(json.loads(path.read_text())["units"][0],
                         {"id": 1, "branch": "feat/x", "status": "open", "pr_number": 12})

    def test_a_unit_from_before_branches_were_recorded_is_found_by_its_pr(self) -> None:
        # Arrange
        path = self.seed("t", units=[{"id": 1, "branch": None, "status": "open", "pr_number": 12}])

        # Act
        code, said = ledger.move_unit(path, "feat/x", "merged", 12)

        # Assert
        self.assertEqual(code, 0, said)
        self.assertEqual(json.loads(path.read_text())["units"][0]["status"], "merged")


    def test_a_merge_is_recorded_from_wherever_the_unit_was_left(self) -> None:
        # Arrange: its PR merged before anyone recorded it open
        path = self.seed("t", units=[unit(1, "executing", branch="feat/x")])

        # Act
        code, said = ledger.move_unit(path, "feat/x", "merged", 12)

        # Assert
        self.assertEqual(code, 0, said)
        self.assertEqual(json.loads(path.read_text())["units"][0]["status"], "merged")


    def test_a_status_from_an_older_ledger_can_still_be_settled(self) -> None:
        # Arrange
        path = self.seed("t", units=[unit(4, "parked")])

        # Act
        reopened = ledger.move_unit(path, "4", "open", 12)
        settled = ledger.move_unit(path, "4", "dropped", None)

        # Assert
        self.assertEqual(reopened, (1, "unit 4 can't go from parked to open"))
        self.assertEqual(settled[0], 0)
        self.assertEqual(json.loads(path.read_text())["units"][0]["status"], "dropped")

    def test_a_closed_unit_waits_for_the_users_call_and_a_dropped_one_is_final(self) -> None:
        # Arrange
        path = self.seed("t", units=[unit(1, "merged", pr_number=12), unit(2, "closed", pr_number=13)])

        # Act
        before = ledger.landed(ledger.read(path))
        refused = ledger.close(path)
        dropped = ledger.move_unit(path, "2", "dropped", None)
        after = ledger.landed(ledger.read(path))
        reopened = ledger.move_unit(path, "2", "open", 13)

        # Assert
        self.assertEqual(before, (1, "still in flight: unit 2 (closed)"))
        self.assertEqual(refused, (1, "not finished, still in flight: unit 2 (closed)"))
        self.assertEqual(dropped[0], 0, dropped[1])
        self.assertEqual(after, (0, "every unit merged or dropped"))
        self.assertEqual(reopened, (1, "unit 2 can't go from dropped to open"))


class LandedTest(LedgerTestCase):

    def test_it_lands_once_no_unit_is_in_flight_and_one_merged(self) -> None:
        # Arrange
        cases = {
            "merged and dropped": [unit(1, "merged"), unit(2, "dropped")],
            "one closed, not yet dropped": [unit(1, "merged"), unit(2, "closed")],
            "one still open": [unit(1, "merged"), unit(2, "open")],
            "none merged": [unit(1, "dropped")],
            "no units": [],
        }

        # Act
        codes = {name: ledger.landed({"units": units})[0] for name, units in cases.items()}

        # Assert
        self.assertEqual(codes, {"merged and dropped": 0, "one closed, not yet dropped": 1,
                                 "one still open": 1, "none merged": 1, "no units": 1})


class CloseTest(LedgerTestCase):

    def test_a_finished_task_with_nothing_pending_is_deleted(self) -> None:
        # Arrange
        path = self.seed("t", units=[unit(1, "merged", needs_staging_verification=True,
                                          staging_verified={"result": "pass"},
                                          prod_checks=[{"check": "c", "result": "ok"}])])

        # Act
        code, said = ledger.close(path)

        # Assert
        self.assertEqual(code, 0)
        self.assertIn("deleted", said)
        self.assertFalse(path.exists())

    def test_a_pending_verification_keeps_it_done_but_kept(self) -> None:
        # Arrange
        path = self.seed("t", units=[unit(1, "merged", needs_staging_verification=True,
                                          staging_verified={"result": "fail"}),
                                     unit(2, "merged", prod_checks=["alerts quiet"])],
                         carried_over=[{"item": "x"}])

        # Act
        code, said = ledger.close(path)

        # Assert
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(path.read_text())["phase"], "done")
        for reason in ("unit 1's staging verification", "unit 2's production check",
                       "an item carried over from another task"):
            self.assertIn(reason, said)

    def test_an_item_carried_over_keeps_it_until_it_names_the_ticket_it_went_to(self) -> None:
        # Arrange
        waiting = {"units": [unit(1, "merged")], "carried_over": [{"item": "x"}]}
        routed = {"units": [unit(1, "merged")], "carried_over": [{"item": "x", "tracked_in": "ABC-9"}]}

        # Act
        reasons = (ledger.keeping_open(waiting), ledger.keeping_open(routed))

        # Assert
        self.assertEqual(reasons, (["an item carried over from another task"], []))

    def test_follow_ups_dont_keep_it_open(self) -> None:
        # Arrange: Step 6 routes each one out, filed or not
        path = self.seed("t", units=[unit(1, "merged")], deferred_items=["a"], e2e_friction=["b"])

        # Act
        code, said = ledger.close(path)

        # Assert
        self.assertEqual(code, 0)
        self.assertFalse(path.exists(), said)

    def test_a_unit_in_flight_leaves_it_alone(self) -> None:
        # Arrange
        path = self.seed("t", units=[unit(1, "merged"), unit(2, "open")])
        before = path.read_text()

        # Act
        code, said = ledger.close(path)

        # Assert
        self.assertEqual(code, 1)
        self.assertIn("unit 2 (open)", said)
        self.assertEqual(path.read_text(), before)


class SharedTest(unittest.TestCase):
    """Two machines sharing their ledgers through a git backend: a bare repo standing in for the remote."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        remote = root / "remote.git"
        subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
        self.spec = f"git:{remote}#agents-state"
        self.a, self.b = root / "a" / "local", root / "b" / "local"
        (self.a / "config.json").parent.mkdir(parents=True)
        (self.a / "config.json").write_text("{}")
        self.run_on(self.a, ledger.shared_state().main, ["agree"])
        self.run_on(self.a, ledger.shared_state().main, ["init", "--from-local"])
        self.run_on(self.b, ledger.shared_state().main, ["pull"])

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_on(self, machine: Path, main, argv: list[str]) -> tuple[int, str]:
        env = {"AGENTS_STATE": self.spec, "AGENTS_LOCAL": str(machine), "CLAUDE_CODE_SESSION_ID": ""}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = main(argv)
        return code, out.getvalue()

    def test_a_task_taken_on_one_machine_is_held_on_the_other(self) -> None:
        # Arrange
        tasks = self.a / "state" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "acme-web-abc-1.json").write_text('{"phase": "babysit", "session": null}')
        self.run_on(self.a, ledger.main, ["push", "acme-web-abc-1", "-m", "seeded"])

        # Act
        took, _ = self.run_on(self.a, ledger.main, ["hold", "acme-web-abc-1", "--session", "s1",
                                                   "--name", "web-abc"])
        held, said = self.run_on(self.b, ledger.main, ["hold", "acme-web-abc-1", "--session", "s2"])

        # Assert
        self.assertEqual(took, 0)
        self.assertEqual(held, ledger.HELD_ELSEWHERE, said)
        self.assertIn("held by web-abc", said)

    def test_a_task_closed_on_one_machine_is_gone_from_the_other(self) -> None:
        # Arrange
        tasks = self.a / "state" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "acme-web-abc-1.json").write_text(json.dumps({"phase": "babysit", "units": [
            {"id": 1, "status": "merged", "pr_number": 12}]}))
        self.run_on(self.a, ledger.main, ["push", "acme-web-abc-1", "-m", "seeded"])
        self.run_on(self.b, ledger.main, ["list"])

        # Act
        closed, said = self.run_on(self.a, ledger.main, ["close", "acme-web-abc-1"])
        _, listed = self.run_on(self.b, ledger.main, ["list"])

        # Assert
        self.assertEqual(closed, 0, said)
        self.assertFalse((self.b / "state" / "tasks" / "acme-web-abc-1.json").exists())
        self.assertIn("No open tasks", listed)


class ResolveTest(LedgerTestCase):

    def test_a_bare_name_is_found_in_the_ledger_folder(self) -> None:
        # Arrange
        names = ["acme-web-abc-1", "acme-web-abc-1.json", str(ledger.folder() / "acme-web-abc-1.json")]

        # Act
        paths = [ledger.resolve(name) for name in names]

        # Assert
        self.assertEqual(paths, [ledger.folder() / "acme-web-abc-1.json"] * 3)

    def test_no_name_reaches_a_file_outside_the_ledger_folder(self) -> None:
        # Arrange
        outside = Path(self.tmp.name) / "app.json"
        outside.write_text("{}")
        names = [str(outside), "../app", "~/app.json", ".acme.json.tmp"]

        # Act, Assert
        for name in names:
            with self.subTest(name=name), self.assertRaises(ValueError):
                ledger.resolve(name)
        self.assertTrue(outside.exists())

    def test_a_file_of_that_name_in_the_current_folder_is_ignored(self) -> None:
        # Arrange
        planted = Path(self.tmp.name) / "acme-web-abc-1.json"
        planted.write_text("{}")

        # Act
        before = os.getcwd()
        os.chdir(self.tmp.name)
        try:
            path = ledger.resolve("acme-web-abc-1.json")
        finally:
            os.chdir(before)

        # Assert
        self.assertEqual(path, ledger.folder() / "acme-web-abc-1.json")

    def test_a_ledger_left_in_the_old_folder_is_moved_in_when_asked_for(self) -> None:
        # Arrange
        old = ledger.old_folder() / "task-acme-web-abc-1.json"
        old.parent.mkdir(parents=True)
        old.write_text(json.dumps({"phase": "babysit", "units": []}))

        # Act
        path = ledger.resolve("acme-web-abc-1")

        # Assert
        self.assertEqual(json.loads(path.read_text())["phase"], "babysit")
        self.assertFalse(old.exists())


class ShapeTest(LedgerTestCase):

    def test_a_ledger_of_the_wrong_shape_is_noted_not_fatal(self) -> None:
        # Arrange
        self.seed("acme-web-abc-1", units=5, carried_over=3)
        self.seed("acme-web-abc-2")

        # Act
        found, notes = ledger.tasks()
        code = ledger.landed(json.loads((ledger.folder() / "acme-web-abc-1.json").read_text()))[0]

        # Assert
        self.assertEqual([t["ledger"] for t in found], ["acme-web-abc-1", "acme-web-abc-2"])
        self.assertEqual((notes, code), ([], 1))


if __name__ == "__main__":
    unittest.main()
