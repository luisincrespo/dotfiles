#!/usr/bin/env python3
"""Tests for Flight Control's board: what config and the harnesses' listings put on it, how it reads
as text, and what its actions start. Run: `python3 <this file>`.

The harnesses are fakes; nothing here needs a terminal.
"""

import curses
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from flight_control import actions, deck, screen, view  # noqa: E402
from flight_control.terminal import Watched  # noqa: E402
from session_ops import (DONE, IDLE, NEEDS_YOU, UNKNOWN, WORKING, CloudSessions, CloudSetup, Outcome,  # noqa: E402
                         Session, Sessions, Strip)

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

    def handoff_command(self, strip, request):
        return [self.key, "handoff", strip.id, request] if strip.openable else None

    def list(self):
        return [Session(s.name, s.id, s.session_id, s.cwd, True, s.status == WORKING, False) for s in self.listed]

    def stop(self, session, dry=False):
        self.stopped = getattr(self, "stopped", []) + [session.job]
        return Outcome(True, f"stopped {session.name} ({session.job})")


def in_cloud(name: str, ago: float = 60) -> Strip:
    return strip(name, UNKNOWN, ago=ago, where="cloud")


class FakeCloud(CloudSessions):
    """Stands in for a harness's cloud sessions: records what it's given, and finds an id the way
    the real one does, roughly."""

    def __init__(self, key: str = "claude", prefix: str = "session_", skills: bool = False) -> None:
        self.key, self.prefix, self.runs_skills = key, prefix, skills
        self.added: list[tuple[str, str, object]] = []
        self.forgotten: list[str] = []

    def session_id(self, text: str) -> str:
        found = [word.rsplit("/", 1)[-1] for word in text.split() if self.prefix in word]
        return found[0] if found else ""

    def add(self, id, name, folder, when=None) -> None:
        self.added.append((id, name, folder))

    def forget(self, id) -> None:
        self.forgotten.append(id)


def setup(picked: str) -> CloudSetup:
    return CloudSetup("Why it's needed:", "the settings: add one", "https://example.com/settings", "echo install\n",
                      "/pick here", "/pick", ["pick"], "Picking.", picked)


def config(**extra) -> dict:
    return {"flight_deck": {"air_boss": {"name": "air-boss"}},
            "session_name_prefixes": {"linear:web": "web", "linear:ops": "ops"},
            "project_roles": {"linear:web": {"tracking": {"name": "web-tracking", "harness": "codex"},
                                             "lead": {"name": "web-lead", "launch_dir": "~/code/web"}}},
            **extra}


IDENTITY = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}


def git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(folder), "-c", "commit.gpgsign=false", *args], capture_output=True,
                          text=True, check=True, env={**os.environ, **IDENTITY}).stdout.strip()


class Typed:
    """Stands in for a terminal: gives the keys typed one by one, then none in time."""

    def __init__(self, *keys) -> None:
        self.keys = [key for keys in keys for key in (keys if isinstance(keys, str) else [keys])]

    def timeout(self, wait: int) -> None:
        pass

    def get_wch(self):
        if not self.keys:
            raise curses.error("no input")
        return self.keys.pop(0)

    def read(self) -> list:
        """@returns every key the board reads from it."""
        with mock.patch.object(curses, "unget_wch", lambda key: self.keys.insert(0, key)), \
                mock.patch.object(curses, "ungetch", lambda key: self.keys.insert(0, key)):
            found = []
            while self.keys:
                found.append(screen.read_key(self))
            return found


class SmallScreen:
    """Stands in for a terminal of a given size, which refuses to draw past its last line or column."""

    def __init__(self, lines: int, columns: int) -> None:
        self.size = (lines, columns)
        self.drawn: list[int] = []

    def getmaxyx(self):
        return self.size

    def erase(self) -> None:
        self.drawn = []

    def addstr(self, y, x, text, style) -> None:
        if y >= self.size[0] or x + len(text) > self.size[1]:
            raise curses.error("addwstr() returned ERR")
        self.drawn.append(y)

    def refresh(self) -> None:
        pass


class SizeTest(unittest.TestCase):
    def test_the_board_draws_in_a_terminal_of_any_size(self) -> None:
        # Arrange
        here = Path("/")
        config = {"flight_deck": {"air_boss": {"name": "air-boss"}}, "session_name_prefixes": {"linear:p1": "web"}}
        board = screen.Screen(deck.read_deck(config, here), [], actions.State(here / "none.json"), here,
                              actions.Feed([]))
        styles = dict.fromkeys(("title", "tab", "tab-on", "head", "row", "row-on", "alert", "dim"), 0)
        sizes = [SmallScreen(lines, columns) for lines in (1, 2, 3, 24) for columns in (1, 2, 5, 80)]

        # Act
        for size in sizes:
            board.draw(size, styles)

        # Assert
        self.assertEqual([size.size for size in sizes if not size.drawn], [])

    def test_a_terminal_resized_while_a_session_had_it_is_taken_at_its_new_size(self) -> None:
        # Arrange
        resized = []
        now = {(30, 160): (90, 20), (20, 90): (90, 20)}

        # Act
        for before, terminal in now.items():
            with mock.patch.object(os, "get_terminal_size", lambda fd: terminal), \
                    mock.patch.object(sys, "stdout", mock.Mock(fileno=lambda: 1)), \
                    mock.patch.object(curses, "resizeterm", lambda *size: resized.append(size)):
                screen.fit_terminal(SmallScreen(*before))

        # Assert
        self.assertEqual(resized, [(20, 90)])


class KeysTest(unittest.TestCase):
    def test_a_paste_is_one_line_of_text_and_never_keys(self) -> None:
        # Arrange
        typed = Typed("n", "\x1b[200~fix the retry\r\nthen quit\tq\n\x1b[201~", "q")

        # Act
        read = typed.read()

        # Assert
        self.assertEqual(read, ["n", "fix the retry then quit q", "q"])
        self.assertEqual([isinstance(key, screen.Paste) for key in read], [False, True, False])

    def test_a_pressed_esc_and_whatever_follows_it_stay_keys(self) -> None:
        # Arrange
        runs = [Typed("\x1b"), Typed("\x1b", "[2", "q"), Typed("\x1b", curses.KEY_UP)]

        # Act
        read = [typed.read() for typed in runs]

        # Assert
        self.assertEqual(read, [["\x1b"], ["\x1b", "[", "2", "q"], ["\x1b", curses.KEY_UP]])

    def test_a_paste_goes_where_the_user_types_and_nowhere_else(self) -> None:
        # Arrange
        here = Path("/")
        board = screen.Screen(deck.read_deck({}, here), [], actions.State(here / "none.json"), here, actions.Feed([]))
        text = screen.Paste("fix the retry")

        # Act
        board.paste(text)
        board.form = view.Form(None, ["claude · local"], [here])
        board.paste(text)
        board.form.field_at = 1
        board.paste(text)
        board.ask = view.Ask("message", "please ")
        board.paste(text)

        # Assert
        self.assertEqual((board.form.text, board.ask.text), ("fix the retry", "please fix the retry"))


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

    def test_config_of_the_wrong_shape_is_read_as_missing(self) -> None:
        # Arrange
        config = {"session_name_prefixes": {"linear:p1": "billing", "linear:p2": 3},
                  "flight_control": {"projects": {"linear:p1": "~/code/app"}}, "project_roles": {"linear:p1": "lead"},
                  "flight_deck": "maintainer"}

        # Act
        read = [deck.read_deck(config, Path("/deck")), deck.read_deck({**config, "flight_control": "codex"}, Path("/deck"))]

        # Assert
        self.assertEqual([[p.short for p in found.projects] for found in read], [["billing"]] * 2)
        self.assertEqual([(found.air_boss, found.harness) for found in read], [(None, "claude")] * 2)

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

    def test_a_session_belongs_to_the_project_with_the_longest_short_name_it_starts_with(self) -> None:
        # Arrange
        read = deck.read_deck({"session_name_prefixes": {"linear:p1": "web", "linear:p2": "web-admin"}}, Path("/deck"))

        # Act
        placed = [deck.place(strip(name), read)[0] for name in ("web-admin-fix-login", "web-fix-login", "webby")]

        # Assert
        self.assertEqual([project and project.short for project in placed], ["web-admin", "web", None])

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

    def test_cloud_sessions_come_after_the_rest_without_a_status_or_a_role(self) -> None:
        # Arrange
        found = deck.read_deck(config(), Path("/fd"))
        strips = [strip("web-a", WORKING), in_cloud("web-lead", ago=10), in_cloud("web-b", ago=DAY),
                  in_cloud("web-kept", ago=8 * DAY), in_cloud("web-old", ago=8 * DAY), in_cloud("air-boss")]

        # Act
        board = deck.build_board(found, strips, {"claude-cloud:id-web-kept"}, NOW)
        role = deck.place(in_cloud("web-tracking"), found)

        # Assert
        web = board.tabs[1]
        self.assertEqual([(s.title, [r.strip.name if r.strip else f"({r.owner.name})" for r in s.rows])
                          for s in web.sections],
                         [("Owners", ["(web-lead)", "(web-tracking)"]), ("Pinned", ["web-kept"]),
                          ("Working", ["web-a"]), ("In the cloud", ["web-lead", "web-b"])])
        self.assertEqual((web.waiting, board.air_boss.strip, role[1]), (0, None, None))

    def test_a_cloud_session_and_one_here_with_the_same_id_are_kept_apart(self) -> None:
        # Arrange
        here, there = strip("a"), in_cloud("a")

        # Act
        keys = (deck.key_of(here), deck.key_of(there))

        # Assert
        self.assertEqual(keys, ("claude:id-a", "claude-cloud:id-a"))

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
        self.assertTrue(lines[-1].startswith("enter open"))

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
        form = view.Form("web", ["codex · local", "claude · local"], [Path("/a"), Path("/b")], text="fix it")
        form.field_at = 2

        # Act
        form.move(1)
        form.move(1)
        form.move(-1)
        lines = [text for text, _ in view.form_lines(form, 80)]

        # Assert
        self.assertEqual(form.harness, "claude · local")
        self.assertEqual(lines[0], "New session in web")
        self.assertIn("fix it", lines[1])
        self.assertIn("task (fd-deliver)", lines[2])
        self.assertIn("claude · local", lines[3])


    def test_a_cloud_row_has_no_status_and_keys_of_its_own(self) -> None:
        # Arrange
        board = deck.build_board(deck.read_deck({}, Path("/fd")), [strip("here"), in_cloud("there", ago=7200)],
                                 set(), NOW)

        # Act
        text = view.row_text(board.tabs[0].rows[1], NOW, 100)
        keys = [view.keys_for(board, 0, at, clouds=True) for at in (0, 1, 5)] + [view.keys_for(board, 0, 0)]

        # Assert
        self.assertEqual(text.split()[:5] + [" ".join(text.split()[5:])],
                         ["there", "claude", "·", "cloud", "2h", "status on its page"])
        self.assertEqual([line.split(" · n new")[0] for line in keys],
                         [view.ROW_KEYS, view.CLOUD_ROW_KEYS, view.ROW_KEYS, view.ROW_KEYS])
        self.assertEqual([view.ADD_KEY in line for line in keys], [True, True, True, False])

    def test_a_line_too_long_to_show_whole_shows_its_end_and_as_much_of_its_label_as_fits(self) -> None:
        # Arrange
        long_text = view.Ask("message for web-fix", "the start " + "x" * 80 + " the end")
        long_label = view.Ask("the link to fd-fix-the-login-page-bug, which the board didn't see",
                              "https://claude.ai/code/session_01Lqd1SDPe9LYEWWgELWKSgL")

        # Act
        lines = [view.ask_line(long_text, 60), view.ask_line(long_label, 80)]

        # Assert
        self.assertTrue(all(len(line) < width for line, width in zip(lines, (60, 80))), lines)
        self.assertTrue(lines[0].startswith("message for web-fix: …") and lines[0].endswith("the end_"), lines[0])
        self.assertTrue(lines[1].startswith("the link to fd-") and lines[1].endswith("LWKSgL_"), lines[1])
        self.assertIn("…: …", lines[1])

    def test_a_line_being_typed_shows_at_the_foot_above_its_keys(self) -> None:
        # Arrange
        board = deck.build_board(deck.read_deck({}, Path("/fd")), [strip("here")], set(), NOW)
        ask = view.Ask("message for here", "and the tests")

        # Act
        lines = view.render(board, 0, 0, NOW, 80, 12, "", None, ask)

        # Assert
        self.assertEqual(lines[-2:], [("message for here: and the tests_", "row-on"), (view.ASK_KEYS, "dim")])

    def test_the_setup_shows_its_steps_and_enter_starts_only_once_an_environment_is_picked(self) -> None:
        # Arrange
        board = self.board([])

        # Act
        before = view.render(board, 0, 0, NOW, 100, 20, setup=("Claude Code's cloud", setup("")))
        after = view.render(board, 0, 0, NOW, 100, 20, setup=("Claude Code's cloud", setup("env_01abc")))

        # Assert
        texts = [text.strip() for text, _ in before if text.strip()]
        start = texts.index("Claude Code's cloud, set up once for Flight Deck")
        self.assertEqual(texts[start:start + 5], ["Claude Code's cloud, set up once for Flight Deck", "Why it's needed:",
                                      "1. o opens the settings: add one", "echo install", "2. p runs /pick here"])
        self.assertEqual(before[-1][0].split(" · ")[0], "o open settings")
        self.assertIn("2. picked: env_01abc; p picks another", [text.strip() for text, _ in after])
        self.assertEqual(after[-1][0].split(" · ")[:2], ["enter start it", "o open settings"])

    def test_a_background_session_of_a_harness_with_a_cloud_offers_to_move_there(self) -> None:
        # Arrange
        board = self.board([strip("chat"), strip("in-a-tab", openable=False), strip("codex-one", harness="codex")])

        # Act
        keys = {row.strip.name: view.keys_for(board, 0, at, True, frozenset({"claude"})).split(" · ")[:2]
                for at, row in enumerate(view.selectable(board, 0)) if row.strip}

        # Assert
        self.assertEqual(keys, {"chat": ["enter open", "t move to the cloud"], "in-a-tab": ["enter open", "n new"],
                                "codex-one": ["enter open", "n new"]})

    def test_a_session_in_the_cloud_is_a_chat(self) -> None:
        # Arrange
        form = view.Form(None, ["claude · local", "claude · cloud"], [Path("/a")],
                         chat_only=frozenset({"claude · cloud"}))
        form.harness_at, form.field_at = 1, 1

        # Act
        form.move(1)
        lines = [text for text, _ in view.form_lines(form, 80)]

        # Assert
        self.assertEqual((form.kind, form.kind_at), ("chat", 0))
        self.assertEqual(lines[2].split(), ["kind", "chat:", "Flight", "Deck's", "skills", "aren't", "in", "the",
                                            "cloud"])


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
        self.assertEqual((form.harnesses, form.folders),
                         (["codex · local", "claude · local"], [self.root / "web", self.root]))

    def test_a_harness_that_isnt_installed_isnt_offered(self) -> None:
        # Arrange
        harnesses = [FakeHarness("claude")]
        found = self.deck(flight_control={"harness": "codex"})

        # Act
        form = actions.new_form(found, None, harnesses, self.root)

        # Assert
        self.assertEqual(form.harnesses, ["claude · local"])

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
                         (False, "air-boss runs on claude, which isn't installed here or can't show on this board"))

    def test_an_owner_that_has_a_session_isnt_started_twice(self) -> None:
        # Arrange: the board still shows it as not running.
        owner = deck.Owner("air-boss", "flight-deck", self.root, "claude")
        running = FakeHarness("claude", [strip("air-boss", IDLE)])
        finished = FakeHarness("claude", [strip("air-boss", DONE)])
        none, failing = FakeHarness("claude", [strip("other", IDLE)]), FakeHarness("claude")
        failing.strips = lambda: (_ for _ in ()).throw(RuntimeError("`claude agents` failed: timed out"))

        # Act
        said = [actions.start_owner(owner, [harness]).says for harness in (running, finished, none, failing)]

        # Assert
        self.assertEqual([len(harness.started) for harness in (running, finished, none, failing)], [0, 0, 1, 0])
        self.assertEqual(said, ["air-boss has a session already: Enter opens it"] * 2 + ["started air-boss",
                                "couldn't tell whether air-boss is running already: `claude agents` failed: timed out"])

    def test_two_projects_roles_of_one_name_are_said_to_need_their_own(self) -> None:
        # Arrange
        read = deck.read_deck({"session_name_prefixes": {"linear:p1": "web", "linear:p2": "api"}, "project_roles": {
            key: {"lead": {"launch_dir": str(self.root)}} for key in ("linear:p1", "linear:p2")}}, self.root)
        harness = FakeHarness("claude", [strip("lead", DONE)])

        # Act
        said = actions.start_owner(read.projects[1].owners[0], [harness], read.projects).says

        # Assert
        self.assertEqual(said, "web and api each have a role named lead: give each a name of its own in config")

    def test_the_form_offers_the_cloud_last_and_a_session_there_takes_the_request_as_it_is(self) -> None:
        # Arrange
        harnesses = [FakeCloud(), FakeHarness("claude")]
        found = self.deck()
        form = actions.new_form(found, found.projects[0], harnesses, self.root)
        form.text, form.harness_at = "Fix the retry", 1

        # Act
        new, why = actions.new_session(form, found.projects[0], harnesses)

        # Assert
        self.assertEqual((form.harnesses, form.chat_only), (["claude · local", "claude · cloud"],
                                                            frozenset({"claude · cloud"})))
        self.assertEqual((new.harness, new.name, new.folder, new.prompt, why),
                         (harnesses[0], "web-fix-the-retry", self.root / "web", "Fix the retry", ""))

    def test_a_cloud_whose_sessions_run_the_skills_takes_a_task_as_this_machine_does(self) -> None:
        # Arrange
        harnesses = [FakeCloud(skills=True), FakeCloud("codex", "task_"), FakeHarness("claude")]
        found = self.deck()
        form = actions.new_form(found, found.projects[0], harnesses, self.root)
        form.text, form.harness_at = "Fix the retry", 1

        # Act
        new, why = actions.new_session(form, found.projects[0], harnesses)

        # Assert
        self.assertEqual((form.chat_only, form.kind), (frozenset({"codex · cloud"}), "task"))
        self.assertEqual((new.harness, new.prompt, why),
                         (harnesses[0], "Use the fd-deliver skill: Fix the retry", ""))

    def test_a_teleported_session_leaves_the_cloud_list_saying_where_it_was(self) -> None:
        # Arrange
        cloud = FakeCloud()
        teleported = Strip("claude", "session_01abc", "web-fix-the-retry", UNKNOWN, where="cloud")

        # Act
        says = actions.after_teleport(cloud, teleported)

        # Assert
        self.assertEqual((cloud.forgotten, says),
                         (["session_01abc"], "teleported web-fix-the-retry, so it's off the cloud list: session_01abc"))

    def test_a_cloud_session_added_by_its_link_joins_the_tab_its_added_on(self) -> None:
        # Arrange
        cloud = FakeCloud()
        web = self.deck().projects[0]

        other = FakeCloud("codex", "task_")

        # Act
        named = actions.add_cloud("https://claude.ai/code/session_0123456789  fix the  retry", web,
                                  [other, cloud], self.root / "web")
        unnamed = actions.add_cloud("session_ABCDEF98765", None, [other, cloud], None)
        wrong = actions.add_cloud("https://example.com/x", web, [other, cloud], None)
        theirs = actions.add_cloud("task_0123456789", None, [other, cloud], None)

        # Assert
        self.assertEqual(cloud.added, [("session_0123456789", "web-fix-the-retry", self.root / "web"),
                                       ("session_ABCDEF98765", "cloud-def98765", None)])
        self.assertEqual((theirs.done, other.added), (True, [("task_0123456789", "cloud-23456789", None)]))
        self.assertEqual([named.done, unnamed.done, wrong.done], [True, True, False])
        self.assertEqual(wrong.says, "that isn't a cloud session's link: https://example.com/x")

    def test_a_page_opens_with_the_desktops_opener_or_says_its_address(self) -> None:
        # Arrange
        opened = []
        url = "https://claude.ai/code/session_0123456789"

        def open_on(platform: str, environ: dict, which=lambda name: f"/bin/{name}"):
            return actions.open_page(url, which, lambda args, **_: opened.append(args), platform, environ)

        # Act
        outcomes = [open_on("darwin", {}), open_on("linux", {"DISPLAY": ":0"}),
                    open_on("linux", {}), open_on("linux", {"WAYLAND_DISPLAY": "w"}, lambda name: None)]

        # Assert
        self.assertEqual([o.done for o in outcomes], [True, True, False, False])
        self.assertEqual(opened, [["open", url], ["xdg-open", url]])
        self.assertTrue(all(url in o.says for o in outcomes))

    def test_after_a_cloud_start_its_link_puts_it_on_the_board_and_a_failure_says_why(self) -> None:
        # Arrange
        cloud = FakeCloud()
        new = actions.NewSession(cloud, "web-fix", self.root, "fix it")
        runs = [Watched("", "session_0123456789", False, "> fix it"),
                Watched("web-fix ended with exit code 1", "", True, "Error: not logged in"),
                Watched("web-fix ended with exit code 1", "", True, ""),
                Watched("left web-fix", "", False, "> fix it"),
                Watched("", "", False, "bye")]

        # Act
        after = [actions.after_cloud_start(new, run) for run in runs]

        # Assert
        self.assertEqual(after, [("web-fix is on the board, as session_0123456789", False),
                                 ("web-fix ended with exit code 1: Error: not logged in", False),
                                 ("web-fix ended with exit code 1", False), ("", True), ("", True)])
        self.assertEqual(cloud.added, [("session_0123456789", "web-fix", self.root)])

    def test_a_role_starts_on_this_machine_not_in_the_cloud_and_each_row_finds_its_own(self) -> None:
        # Arrange
        cloud, here = FakeCloud(), FakeHarness("claude")
        harnesses = [cloud, here]
        found = self.deck()

        # Act
        actions.start_owner(found.projects[0].owners[0], harnesses)
        owners = (actions.harness_of(strip("a"), harnesses), actions.harness_of(in_cloud("b"), harnesses))

        # Assert
        self.assertEqual(len(here.started), 1)
        self.assertEqual(owners, (here, cloud))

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
        state.show_tab("web")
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

    def test_two_boards_open_at_once_keep_each_others_changes(self) -> None:
        # Arrange
        path = self.root / "state" / "board.json"
        actions.State(path).toggle_pin("claude:old")
        first, second = actions.State(path), actions.State(path)

        # Act: each changes something the other doesn't show yet.
        first.toggle_pin("claude:a")
        first.set_up("claude")
        second.show_tab("web")
        unpinned = second.toggle_pin("claude:old")
        again = actions.State(path)

        # Assert
        self.assertFalse(unpinned)
        self.assertEqual((again.pins, again.tab, again.cloud_set_up), ({"claude:a"}, "web", {"claude"}))

    def test_a_state_file_broken_while_the_board_is_open_doesnt_cost_it_the_pins(self) -> None:
        # Arrange
        path = self.root / "board.json"
        state = actions.State(path)
        state.toggle_pin("claude:a")
        path.write_text('{"pins": ["claude:a"],}')

        # Act
        state.show_tab("web")
        again = actions.State(path)

        # Assert
        self.assertEqual((again.pins, again.tab), ({"claude:a"}, "web"))

    def test_a_cloud_set_up_here_is_remembered_and_a_hand_edited_list_keeps_only_names(self) -> None:
        # Arrange
        path = self.root / "state" / "board.json"
        actions.State(path).set_up("claude")
        edited = self.root / "edited.json"
        edited.write_text('{"cloud_set_up": ["codex", 3, null]}')

        # Act
        again, read = actions.State(path), actions.State(edited)

        # Assert
        self.assertEqual((again.cloud_set_up, read.cloud_set_up), ({"claude"}, {"codex"}))

    def test_the_setup_walks_through_the_first_time_and_whenever_nothing_is_picked(self) -> None:
        # Arrange
        state, cloud = actions.State(self.root / "board.json"), FakeCloud()
        picked, unpicked = setup("env_01abc"), setup("")

        # Act
        first = actions.needs_setup(state, cloud, picked)
        state.set_up("claude")
        after = [actions.needs_setup(state, cloud, picked), actions.needs_setup(state, cloud, unpicked),
                 actions.needs_setup(state, cloud, None)]

        # Assert
        self.assertEqual((first, after), (True, [False, True, False]))

    def test_the_script_goes_to_the_desktops_clipboard_else_through_the_terminal_which_cant_say(self) -> None:
        # Arrange
        ran, written = [], []

        def run(command, **given):
            ran.append((command, given["input"]))
            return subprocess.CompletedProcess(command, 0)

        # Act
        mac = actions.copy_text("echo hi", lambda name: "/usr/bin/" + name, run, "darwin", {}, written.append)
        remote = actions.copy_text("echo hi", lambda name: None, run, "linux", {}, written.append)

        # Assert
        self.assertEqual((mac, remote, ran), (True, False, [(["pbcopy"], "echo hi")]))
        self.assertEqual(written, [b"\x1b]52;c;ZWNobyBoaQ==\x07"])

    def checkout(self) -> Path:
        """@returns a checkout on branch main, pushed to a remote of its own."""
        remote, here = self.root / "remote.git", self.root / "here"
        git(self.root, "init", "-q", "--bare", "-b", "main", str(remote))
        git(self.root, "clone", "-q", str(remote), str(here))
        git(here, "commit", "-q", "--allow-empty", "-m", "first")
        git(here, "push", "-q", "-u", "origin", "main")
        return here

    def test_a_session_moves_to_the_cloud_only_once_its_branch_is_all_pushed(self) -> None:
        # Arrange
        here = self.checkout()
        moving = strip("fix-retry", IDLE, cwd=here)
        local, cloud = FakeHarness("claude", [moving]), FakeCloud()
        said = [actions.move_problem(moving, local, cloud)]

        # Act
        git(here, "commit", "-q", "--allow-empty", "-m", "second")
        said.append(actions.move_problem(moving, local, cloud))
        git(here, "commit", "-q", "--allow-empty", "-m", "third")
        said.append(actions.move_problem(moving, local, cloud))
        (here / "notes.md").write_text("draft")
        said.append(actions.move_problem(moving, local, cloud))
        (here / "notes.md").unlink()
        git(here, "checkout", "-q", "-b", "new-idea")
        said.append(actions.move_problem(moving, local, cloud))
        git(here, "checkout", "-q", "--detach")
        said.append(actions.move_problem(moving, local, cloud))

        # Assert
        self.assertEqual(said, [
            ("main", ""),
            ("main", "fix-retry's branch main has 1 commit not pushed: push it first"),
            ("main", "fix-retry's branch main has 2 commits not pushed: push them first"),
            ("", f"fix-retry has changes not committed in {here}: commit and push them first"),
            ("new-idea", "fix-retry's branch new-idea isn't on its remote yet: push it first"),
            ("", "fix-retry's checkout is on no branch: check one out and push it first")])

    def test_a_branch_that_tracks_another_ones_hasnt_been_pushed(self) -> None:
        # Arrange
        here = self.checkout()
        git(here, "checkout", "-q", "-b", "fix-retry", "--track", "origin/main")
        moving = strip("fixer", IDLE, cwd=here)

        # Act
        said = actions.move_problem(moving, FakeHarness("claude", [moving]), FakeCloud())

        # Assert
        self.assertEqual(said, ("fix-retry", "fixer's branch fix-retry isn't on its remote yet: push it first"))

    def test_a_session_moves_only_to_a_cloud_that_can_start_from_its_repo(self) -> None:
        # Arrange
        here = self.checkout()
        moving = strip("fix-retry", IDLE, cwd=here)
        cloud = FakeCloud()
        cloud.cant_start_in = lambda folder: f"this cloud clones only from elsewhere, and {folder.name} isn't"

        # Act
        said = actions.move_problem(moving, FakeHarness("claude", [moving]), cloud)

        # Assert
        self.assertEqual(said, ("", "this cloud clones only from elsewhere, and here isn't"))

    def test_only_a_background_session_in_a_checkout_moves_to_the_cloud(self) -> None:
        # Arrange
        in_a_tab = strip("in-a-tab", openable=False, cwd=self.root)
        elsewhere = strip("elsewhere", IDLE, cwd=self.root / "web")
        local = FakeHarness("claude", [in_a_tab, elsewhere])

        # Act
        said = [actions.move_problem(in_a_tab, local, FakeCloud())[1],
                actions.move_problem(elsewhere, local, FakeCloud())[1]]

        # Assert
        self.assertEqual(said, ["in-a-tab runs in a terminal of its own: only a background session moves to the cloud",
                                "elsewhere isn't in a git checkout: the cloud starts from its branch as pushed"])

    def test_a_session_that_entered_a_worktree_moves_by_the_work_there(self) -> None:
        # Arrange: launched on main, all pushed, and working in a worktree with an edit not committed.
        here = self.checkout()
        tree = self.root / "tree"
        git(here, "worktree", "add", "-q", "-b", "fix-retry", str(tree))
        (tree / "notes.md").write_text("draft")
        moving = strip("fixer", IDLE, cwd=here, moved_to=tree)

        # Act
        said = actions.move_problem(moving, FakeHarness("claude", [moving]), FakeCloud())

        # Assert
        self.assertEqual(said, ("", f"fixer has changes not committed in {tree}: commit and push them first"))

    def test_a_session_in_the_middle_of_a_turn_stays_here(self) -> None:
        # Arrange
        here = self.checkout()
        waiting, working, asking = (strip("fixer", NEEDS_YOU, cwd=here, mid_turn=True),
                                    strip("fixer", WORKING, cwd=here, mid_turn=True), strip("fixer", NEEDS_YOU, cwd=here))

        # Act
        said = [actions.move_problem(moving, FakeHarness("claude", [moving]), FakeCloud())
                for moving in (waiting, working, asking)]

        # Assert: one whose turn ended on a question can go.
        self.assertEqual(said, [("", "fixer is in the middle of a turn: move it once that's done")] * 2 + [("main", "")])

    def test_a_move_stops_when_the_session_went_on_while_its_handoff_was_written(self) -> None:
        # Arrange: it pushed another commit, did a turn without one, is in one, or was removed.
        here = self.checkout()
        before = git(here, "rev-parse", "HEAD")
        asked = strip("fixer", IDLE, cwd=here)
        said, started = [], []

        # Act
        for listed, commit in (([asked], "0" * 40), ([strip("fixer", IDLE, ago=5, cwd=here)], before),
                               ([strip("fixer", WORKING, cwd=here, mid_turn=True)], before), ([], before)):
            local, cloud = FakeHarness("claude", listed), FakeCloud()
            board = screen.Screen(deck.read_deck({}, here), [local, cloud], actions.State(self.root / "b.json"),
                                  here, actions.Feed([]))
            board.start_cloud = lambda *_, **__: started.append(1)
            board.carry_on("claude:id-fixer", asked, local, cloud, "main", commit, Outcome(True, "note"), None)
            said.append(board.message)

        # Assert
        self.assertEqual(started, [])
        self.assertEqual(said, [
            "Enter moves fixer to the cloud from main as pushed: it stops here once the cloud has it",
            "Enter moves fixer to the cloud from main as pushed: it stops here once the cloud has it",
            "fixer is in the middle of a turn: move it once that's done",
            "fixer is no longer listed, so it didn't move to the cloud"])

    def test_a_session_moved_from_a_worktree_teleports_back_into_the_checkout_it_came_from(self) -> None:
        # Arrange
        here = self.checkout()
        tree = self.root / "tree"
        git(here, "worktree", "add", "-q", "-b", "fix-retry", str(tree))
        cloud = FakeCloud()
        new = actions.NewSession(cloud, "fixer", tree, "carry on", actions.main_checkout(tree))

        # Act
        actions.after_cloud_start(new, Watched("", "session_01abc", False, ""))
        elsewhere = actions.main_checkout(self.root)
        git(here, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(self.root / "remote.git"), "sub")
        inside = actions.main_checkout(here / "sub")

        # Assert
        self.assertEqual(inside, here / "sub")
        self.assertEqual([(id, name, Path(folder).resolve()) for id, name, folder in cloud.added],
                         [("session_01abc", "fixer", here.resolve())])
        self.assertEqual(elsewhere, self.root)

    def test_the_handoff_is_what_the_copy_printed_or_why_it_printed_nothing(self) -> None:
        # Arrange
        def answers(code, out, err=""):
            return lambda command, **_: subprocess.CompletedProcess(command, code, out, err)

        # Act
        notes = [actions.write_handoff(["claude"], self.root, answers(0, "  Task: fix the retry.\n")),
                 actions.write_handoff(["claude"], self.root, answers(1, "", "warn\nNo conversation found\n")),
                 actions.write_handoff(["claude"], self.root, answers(0, "\n"))]

        # Assert
        self.assertEqual([(note.done, note.says) for note in notes],
                         [(True, "Task: fix the retry."), (False, "No conversation found"), (False, "it wrote nothing")])

    def test_a_moved_session_stops_here_once_the_cloud_has_it(self) -> None:
        # Arrange
        moved, done, gone, busy = (strip("fix-retry", IDLE), strip("done", DONE), strip("gone", IDLE),
                                   strip("busy", WORKING, mid_turn=True))
        local = FakeHarness("claude", [moved, done, busy, strip("went-on", IDLE, ago=5)])

        # Act
        said = [actions.stop_moved(local, moved, "session_01abc"), actions.stop_moved(local, gone, "session_02def"),
                actions.stop_moved(local, busy, "session_03ghi"),
                actions.stop_moved(local, strip("went-on", IDLE), "session_04jkl"),
                actions.stop_moved(local, done, "session_05mno")]

        # Assert: one that finished its turn can still have a process, so it's stopped too.
        self.assertEqual(local.stopped, ["id-fix-retry", "id-done"])
        self.assertEqual(said, [
            "fix-retry moved to the cloud, as session_01abc, and stopped here: claude --resume opens it again",
            "gone is in the cloud, as session_02def, but didn't stop here: it's no longer listed",
            "busy is in the cloud, as session_03ghi, but didn't stop here: it's in the middle of a turn",
            "went-on is in the cloud, as session_04jkl, but didn't stop here: it went on working after its handoff",
            "done moved to the cloud, as session_05mno, and stopped here: claude --resume opens it again"])

    def test_a_moved_session_that_couldnt_be_stopped_says_why(self) -> None:
        # Arrange
        moved = strip("fix-retry", IDLE)
        local = FakeHarness("claude", [moved])
        local.stop = lambda session, dry=False: (_ for _ in ()).throw(FileNotFoundError("claude isn't installed"))

        # Act
        said = actions.stop_moved(local, moved, "session_01abc")

        # Assert
        self.assertEqual(said, "fix-retry is in the cloud, as session_01abc, but didn't stop here: claude isn't "
                               "installed")

    def test_a_harness_that_stops_listing_keeps_the_sessions_it_listed_last(self) -> None:
        # Arrange
        flaky = FakeHarness("claude", [strip("air-boss", IDLE)])
        feed = actions.Feed([flaky])
        feed.list_now()

        # Act
        flaky.strips = lambda: (_ for _ in ()).throw(RuntimeError("timed out"))
        feed.list_now()
        shown, notes, _ = feed.snapshot()

        # Assert
        self.assertEqual([found.name for found in shown], ["air-boss"])
        self.assertEqual(notes, [f"{flaky.label}: timed out"])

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
                         (["a"], ["codex · local: Codex's daemon didn't answer", "other · local: 'missing'"], 1))


if __name__ == "__main__":
    unittest.main()
