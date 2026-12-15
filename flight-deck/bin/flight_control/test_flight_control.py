#!/usr/bin/env python3
"""Tests for Flight Control's board: what config and the harnesses' listings put on it, how it reads
as text, and what its actions start. Run: `python3 <this file>`.

The harnesses are fakes; nothing here needs a terminal.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from flight_control import actions, deck, view  # noqa: E402
from session_ops import DONE, IDLE, NEEDS_YOU, WORKING, Outcome, Sessions, Strip  # noqa: E402

NOW = 1797242400.0
DAY = 86400


def strip(name: str, status: str = WORKING, harness: str = "claude", ago: float = 60, **extra) -> Strip:
    return Strip(harness, f"id-{name}", name, status, updated=NOW - ago, **extra)


class FakeHarness(Sessions):
    """Stands in for a harness: lists the strips it holds, and records what it's asked to start."""

    def __init__(self, key: str, strips: list[Strip] = ()) -> None:
        self.key = key
        self.harness = key
        self.listed = list(strips)
        self.started: list[tuple[str, Path, str]] = []

    def strips(self):
        return self.listed

    def start(self, name, folder, prompt, dry=False):
        self.started.append((name, folder, prompt))
        return Outcome(True, f"started {name}", "new")

    def open_command(self, strip):
        return [self.key, "open", strip.id]


def config(**extra) -> dict:
    return {"flight_deck": {"air_boss": {"name": "air-boss"}},
            "session_name_prefixes": {"linear:web": "web", "linear:ops": "ops"},
            "project_roles": {"linear:web": {"tracking": {"name": "web-tracking", "harness": "codex"},
                                             "lead": {"name": "web-lead", "launch_dir": "~/code/web"}}},
            **extra}


class DeckTest(unittest.TestCase):

    def test_config_gives_each_project_its_owners_lead_first_and_the_air_boss_its_folder(self) -> None:
        # Arrange
        settings = config()

        # Act
        found = deck.read_deck(settings, Path("/fd"))

        # Assert
        self.assertEqual((found.air_boss.name, found.air_boss.request, found.air_boss.folder),
                         ("air-boss", "flight-deck", Path("/fd")))
        self.assertEqual([p.short for p in found.projects], ["web", "ops"])
        self.assertEqual([(o.name, o.request, o.folder) for o in found.projects[0].owners],
                         [("web-lead", "web", Path("~/code/web").expanduser()),
                          ("web-tracking", "web tracking", None)])

    def test_a_role_runs_on_its_own_harness_else_its_projects_else_the_default(self) -> None:
        # Arrange
        settings = config(flight_control={"harness": "codex",
                                          "projects": {"linear:web": {"harness": "claude"}}})

        # Act
        found = deck.read_deck(settings, Path("/fd"))

        # Assert
        self.assertEqual({o.name: o.harness for p in found.projects for o in p.owners},
                         {"web-lead": "claude", "web-tracking": "codex"})
        self.assertEqual((found.air_boss.harness, found.projects[1].harness), ("codex", "codex"))

    def test_with_no_harness_configured_sessions_start_on_claude_code(self) -> None:
        # Arrange
        settings = config()

        # Act
        found = deck.read_deck(settings, Path("/fd"))

        # Assert
        self.assertEqual((found.harness, found.air_boss.harness, found.projects[1].harness),
                         ("claude", "claude", "claude"))

    def test_a_session_belongs_to_the_project_whose_role_it_holds_or_whose_name_it_starts_with(self) -> None:
        # Arrange
        found = deck.read_deck(config(), Path("/fd"))

        # Act
        places = {name: deck.place(strip(name), found) for name in
                  ("web-tracking", "web-fix-retry", "ops-deploy", "webapp-x", "chat")}

        # Assert
        self.assertEqual({name: (p.short if p else None, o.name if o else None)
                          for name, (p, o) in places.items()},
                         {"web-tracking": ("web", "web-tracking"), "web-fix-retry": ("web", None),
                          "ops-deploy": ("ops", None), "webapp-x": (None, None), "chat": (None, None)})

    def test_a_projects_tab_has_its_owners_then_pins_then_sessions_by_what_theyre_doing(self) -> None:
        # Arrange
        found = deck.read_deck(config(), Path("/fd"))
        strips = [strip("web-tracking", IDLE, "codex"), strip("web-a", WORKING, ago=300),
                  strip("web-b", NEEDS_YOU), strip("web-c", DONE), strip("web-d", WORKING, ago=10),
                  strip("web-e", IDLE)]

        # Act
        board = deck.build_board(found, strips, {"claude:id-web-e"}, NOW)

        # Assert
        web = board.tabs[1]
        self.assertEqual([(s.title, [r.strip.name if r.strip else f"({r.owner.name})" for r in s.rows])
                          for s in web.sections],
                         [("Owners", ["(web-lead)", "web-tracking"]), ("Pinned", ["web-e"]),
                          ("Needs you", ["web-b"]), ("Working", ["web-d", "web-a"]), ("Done", ["web-c"])])
        self.assertEqual(web.waiting, 1)

    def test_the_air_boss_sits_above_every_tab_and_goes_by_its_current_session(self) -> None:
        # Arrange
        found = deck.read_deck(config(), Path("/fd"))
        strips = [strip("air-boss", DONE, ago=10), strip("air-boss", IDLE, ago=DAY), strip("chat", NEEDS_YOU)]

        # Act
        board = deck.build_board(found, strips, set(), NOW)

        # Assert
        self.assertEqual((board.air_boss.strip.status, [t.name for t in board.tabs]),
                         (IDLE, ["All", "web", "ops", "Other"]))
        self.assertEqual([[r.strip.name for r in t.rows if r.strip] for t in board.tabs],
                         [["chat"], [], [], ["chat"]])
        self.assertEqual([t.waiting for t in board.tabs], [1, 0, 0, 1])

    def test_a_finished_session_leaves_the_board_after_two_days_unless_pinned(self) -> None:
        # Arrange
        found = deck.read_deck({}, Path("/fd"))
        strips = [strip("old", DONE, ago=3 * DAY), strip("kept", DONE, ago=3 * DAY),
                  strip("recent", DONE, ago=DAY), strip("slow", WORKING, ago=3 * DAY)]

        # Act
        board = deck.build_board(found, strips, {"claude:id-kept"}, NOW)

        # Assert
        self.assertEqual([r.strip.name for r in board.tabs[0].rows], ["kept", "slow", "recent"])

    def test_a_second_live_session_under_an_owners_name_stays_on_the_board(self) -> None:
        # Arrange
        found = deck.read_deck(config(), Path("/fd"))
        strips = [strip("web-lead", WORKING, ago=10), strip("web-lead", NEEDS_YOU, ago=60)]

        # Act
        board = deck.build_board(found, strips, set(), NOW)

        # Assert
        web = board.tabs[1]
        self.assertEqual([(s.title, [r.strip.status for r in s.rows if r.strip]) for s in web.sections],
                         [("Owners", [WORKING]), ("Needs you", [NEEDS_YOU])])

    def test_a_new_sessions_name_is_its_projects_then_its_requests_first_words(self) -> None:
        # Arrange
        web = deck.read_deck(config(), Path("/fd")).projects[0]

        # Act
        names = [deck.session_name(web, "Fix the retry on webhook timeouts"),
                 deck.session_name(None, "¿Qué pasó?"), deck.session_name(None, "¿?"),
                 deck.session_name(web, "a" * 40)]

        # Assert
        self.assertEqual(names, ["web-fix-the-retry-on", "que-paso", "session", "web-" + "a" * 24])


class ViewTest(unittest.TestCase):

    def board(self, strips: list[Strip]) -> deck.Board:
        return deck.build_board(deck.read_deck(config(), Path("/fd")), strips, set(), NOW)

    def test_the_selected_row_is_marked_and_one_that_needs_you_stands_out(self) -> None:
        # Arrange
        board = self.board([strip("chat", NEEDS_YOU, asks="Merge it?"), strip("other")])

        # Act
        lines = view.render(board, 0, 2, NOW, 100, 20)

        # Assert
        rows = [(text, style) for text, style in lines if "chat" in text or "other" in text]
        self.assertEqual([style for _, style in rows], ["alert", "row-on"])
        self.assertIn("NEEDS YOU", rows[0][0])
        self.assertTrue(rows[0][0].rstrip().endswith("Merge it?"))
        self.assertTrue(rows[1][0].startswith("▸ other"))

    def test_an_owner_without_a_session_says_how_to_start_it(self) -> None:
        # Arrange
        board = self.board([])

        # Act
        lines = [text for text, _ in view.render(board, 1, -1, NOW, 120, 20)]

        # Assert
        self.assertTrue(any("web-lead" in line and "not running" in line and "enter starts it" in line
                            for line in lines))
        self.assertTrue(any("web-tracking" in line and "set its launch_dir" in line for line in lines))

    def test_a_long_tab_scrolls_to_keep_the_selected_row_in_view(self) -> None:
        # Arrange
        board = self.board([strip(f"s{n:02}", ago=n) for n in range(30)])

        # Act
        lines = [text for text, _ in view.render(board, 0, 30, NOW, 100, 15)]

        # Assert
        self.assertEqual(len(lines), 15)
        self.assertTrue(any(line.startswith("▸ s29") for line in lines))
        self.assertTrue(lines[-1].startswith("←/→ project"))

    def test_every_line_fits_the_terminal(self) -> None:
        # Arrange
        board = self.board([strip("x" * 50, asks="y" * 200)])

        # Act
        lines = view.render(board, 0, 1, NOW, 40, 10, message="z" * 100)

        # Assert
        self.assertTrue(all(len(text) < 40 for text, _ in lines))

    def test_ages_read_in_the_largest_whole_unit(self) -> None:
        # Arrange
        ages = [5, 125, 3 * 3600 + 5, 2 * DAY]

        # Act
        shown = [view.age(NOW - seconds, NOW) for seconds in ages] + [view.age(None, NOW)]

        # Assert
        self.assertEqual(shown, ["5s", "2m", "3h", "2d", ""])

    def test_the_form_shows_each_field_and_moves_through_a_fields_choices(self) -> None:
        # Arrange
        form = view.Form("web", ["codex", "claude"], [Path("/a"), Path("/b")], text="fix it")
        form.field_at = 2

        # Act
        form.move(1)
        form.move(1)
        form.move(-1)
        lines = [text for text, _ in view.form_lines(form, 80)]

        # Assert
        self.assertEqual(form.harness, "claude")
        self.assertEqual(lines[0], "New session in web")
        self.assertIn("fix it", lines[1])
        self.assertIn("task (fd-deliver)", lines[2])
        self.assertIn("claude · local", lines[3])


class ActionsTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "web").mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def deck(self, **extra) -> deck.Deck:
        settings = config(**extra)
        settings["project_roles"]["linear:web"]["lead"]["launch_dir"] = str(self.root / "web")
        return deck.read_deck(settings, self.root)

    def test_a_task_starts_fd_deliver_on_the_request_in_the_projects_name(self) -> None:
        # Arrange
        harnesses = [FakeHarness("claude"), FakeHarness("codex")]
        found = self.deck()
        form = actions.new_form(found, found.projects[0], harnesses, self.root)
        form.text = "Fix the  retry"

        # Act
        outcome = actions.start_new(form, found.projects[0], harnesses)

        # Assert
        self.assertTrue(outcome.done)
        self.assertEqual(harnesses[0].started,
                         [("web-fix-the-retry", self.root / "web", "Use the fd-deliver skill: Fix the retry")])

    def test_a_chat_outside_a_project_starts_where_the_board_did_on_the_harness_chosen(self) -> None:
        # Arrange
        harnesses = [FakeHarness("claude"), FakeHarness("codex")]
        found = self.deck()
        form = actions.new_form(found, None, harnesses, self.root)
        form.text, form.kind_at, form.harness_at = "what broke?", 1, 1

        # Act
        actions.start_new(form, None, harnesses)

        # Assert
        self.assertEqual(harnesses[1].started, [("what-broke", self.root, "what broke?")])

    def test_the_form_offers_the_projects_harness_first_and_only_folders_that_exist(self) -> None:
        # Arrange
        harnesses = [FakeHarness("claude"), FakeHarness("codex")]
        found = self.deck(flight_control={"projects": {"linear:web": {
            "harness": "codex", "folder": str(self.root / "gone")}}})

        # Act
        form = actions.new_form(found, found.projects[0], harnesses, self.root)

        # Assert
        self.assertEqual((form.harnesses, form.folders), (["codex", "claude"], [self.root / "web", self.root]))

    def test_a_harness_that_isnt_installed_isnt_offered(self) -> None:
        # Arrange
        harnesses = [FakeHarness("claude")]
        found = self.deck(flight_control={"harness": "codex"})

        # Act
        form = actions.new_form(found, None, harnesses, self.root)

        # Assert
        self.assertEqual(form.harnesses, ["claude"])

    def test_an_empty_request_starts_nothing(self) -> None:
        # Arrange
        harnesses = [FakeHarness("claude")]
        found = self.deck()
        form = actions.new_form(found, None, harnesses, self.root)
        form.text = "   "

        # Act
        outcome = actions.start_new(form, None, harnesses)

        # Assert
        self.assertFalse(outcome.done)
        self.assertEqual(harnesses[0].started, [])

    def test_an_owner_starts_fd_own_on_its_harness_in_its_folder(self) -> None:
        # Arrange
        harnesses = [FakeHarness("claude"), FakeHarness("codex")]
        found = self.deck()

        # Act
        lead = actions.start_owner(found.projects[0].owners[0], harnesses)
        tracking = actions.start_owner(found.projects[0].owners[1], harnesses)
        boss = actions.start_owner(found.air_boss, [harnesses[1]])

        # Assert
        self.assertTrue(lead.done)
        self.assertEqual(harnesses[0].started, [("web-lead", self.root / "web", "Use the fd-own skill: web")])
        self.assertEqual((tracking.done, tracking.says),
                         (False, "web-tracking has no launch_dir in config to start in"))
        self.assertEqual((boss.done, boss.says),
                         (False, "air-boss runs on claude, which isn't installed here"))

    def test_a_session_in_a_terminal_of_its_own_says_where_to_find_it(self) -> None:
        # Arrange
        row = deck.Row("claude:x", strip("tab", openable=False))
        opened = deck.Row("codex:y", strip("thread", harness="codex"))
        harnesses = [FakeHarness("codex")]

        # Act
        refused = actions.open_command(row, harnesses)
        command = actions.open_command(opened, harnesses)

        # Assert
        self.assertEqual(refused, (None, "tab runs in a terminal of its own: switch to it there"))
        self.assertEqual(command, (["codex", "open", "id-thread"], ""))

    def test_pins_and_the_last_tab_outlive_the_board(self) -> None:
        # Arrange
        path = self.root / "state" / "board.json"
        state = actions.State(path)

        # Act
        state.toggle_pin("claude:a")
        state.toggle_pin("codex:b")
        state.toggle_pin("claude:a")
        state.tab = "web"
        state.save()
        again = actions.State(path)

        # Assert
        self.assertEqual((again.pins, again.tab), ({"codex:b"}, "web"))

    def test_a_state_file_it_cant_read_starts_the_board_empty(self) -> None:
        # Arrange
        path = self.root / "board.json"
        path.write_text("{not json")

        # Act
        state = actions.State(path)

        # Assert
        self.assertEqual((state.pins, state.tab), (set(), ""))

    def test_a_harness_whose_listing_fails_is_named_and_the_rest_still_show(self) -> None:
        # Arrange
        broken = FakeHarness("codex")
        broken.strips = lambda: (_ for _ in ()).throw(RuntimeError("Codex's daemon didn't answer"))
        unexpected = FakeHarness("other")
        unexpected.strips = lambda: {}["missing"]
        feed = actions.Feed([FakeHarness("claude", [strip("a")]), broken, unexpected])

        # Act
        feed.list_now()
        strips, notes, version = feed.snapshot()

        # Assert
        self.assertEqual(([s.name for s in strips], notes, version),
                         (["a"], ["codex: Codex's daemon didn't answer", "other: 'missing'"], 1))


if __name__ == "__main__":
    unittest.main()
