#!/usr/bin/env python3
"""Tests for the record Flight Control keeps of Claude Code's cloud sessions, and what it does with
one. Run: `python3 <this file>`.

The `claude` command is a fake; the record is a file of the test's own.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))
import session_ops  # noqa: E402
from session_ops import UNKNOWN  # noqa: E402

cloud = session_ops.load(Path(__file__).with_name("cloud.py"), "fd_cloud")

ID = "session_01Lqd1SDPe9LYEWWgELWKSgL"


class FakeClaude:
    """Stands in for the `claude` command: records every call, and answers as told."""

    def __init__(self, code: int = 0, err: str = "") -> None:
        self.code, self.err = code, err
        self.calls: list[tuple[list[str], object]] = []

    def __call__(self, args: list[str], cwd: object) -> subprocess.CompletedProcess:
        self.calls.append((args, cwd))
        return subprocess.CompletedProcess(args, self.code, "", self.err)


class CloudTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.claude = FakeClaude()
        self.cloud = cloud.Cloud(self.root / "state" / "claude-cloud.json", self.claude)
        self.cloud.key = "claude"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_a_session_put_on_record_shows_in_the_cloud_with_no_status(self) -> None:
        # Arrange
        self.cloud.add(ID, "web-fix-retry", self.root, when=100.0)

        # Act
        strips = self.cloud.strips()

        # Assert
        self.assertEqual(strips, [session_ops.Strip("claude", ID, "web-fix-retry", UNKNOWN, cwd=self.root,
                                                    updated=100.0, where="cloud")])

    def test_a_session_put_on_record_again_replaces_the_first_and_forgetting_it_takes_it_off(self) -> None:
        # Arrange
        self.cloud.add(ID, "first", None, when=1.0)
        self.cloud.add("cse_0123456789", "other", None, when=2.0)
        self.cloud.add(ID, "second", None, when=3.0)

        # Act
        named = [strip.name for strip in self.cloud.strips()]
        self.cloud.forget(ID)

        # Assert
        self.assertEqual(named, ["other", "second"])
        self.assertEqual([strip.name for strip in self.cloud.strips()], ["other"])

    def test_a_record_it_cant_read_lists_nothing_and_the_next_add_starts_it_again(self) -> None:
        # Arrange
        self.cloud.record.parent.mkdir(parents=True)
        self.cloud.record.write_text("{not json", encoding="utf-8")

        # Act
        before = self.cloud.strips()
        self.cloud.add(ID, "web-fix-retry", None)

        # Assert
        self.assertEqual(before, [])
        self.assertEqual([strip.id for strip in self.cloud.strips()], [ID])

    def test_the_id_the_user_types_comes_from_a_link_or_the_bare_id(self) -> None:
        # Arrange
        texts = [f"https://claude.ai/code/{ID}", ID, f"  {ID}  name", f"{ID}?x=1", "cse_0123456789",
                 "no link here", "session_", "my-session_0123456789", "https://claude.ai/code/"]

        # Act
        found = [self.cloud.session_id(text) for text in texts]

        # Assert
        self.assertEqual(found, [ID, ID, ID, ID, "cse_0123456789", "", "", "", ""])

    def test_on_a_screen_only_a_link_or_what_follows_cloud_session_counts_the_first_one(self) -> None:
        # Arrange
        other = "session_0000000000000000X"
        screens = [f"> move the session_handler_into_its_own_file\nCreated cloud session: {ID}\n",
                   f"see https://claude.ai/code/{ID} and later https://claude.ai/code/{other}\n",
                   "> split session_managerAndTheRestOfIt and cse_backendServiceThings",
                   "https://claude.ai/code/session_01Lqd1SD"]

        # Act
        found = [self.cloud.link_in(screen) for screen in screens]
        besides = self.cloud.link_in(screens[1], f"pick up where https://claude.ai/code/{ID} left off")

        # Assert
        self.assertEqual(found, [ID, ID, "", ""])
        self.assertEqual(besides, other)

    def test_an_id_still_being_shown_isnt_taken_for_a_shorter_one(self) -> None:
        # Arrange: what's shown so far stops in the id, or in a change of colour inside it.
        link = f"https://claude.ai/code/{ID}"
        screens = [link[:-4], link, *(link[:-4] + start for start in ("\x1b", "\x1b[3", "\x1b(", "\x1b]0;claude"))]
        whole = [link + "\r\n", link + "\x1b]0;claude\x07 ", link + " \x1b["]

        # Act
        found = [[self.cloud.link_in(screen) for screen in group] for group in (screens, whole)]

        # Assert
        self.assertEqual(found, [[""] * 6, [ID] * 3])

    def test_a_record_edited_by_hand_shows_only_what_reads_right(self) -> None:
        # Arrange
        self.cloud.record.parent.mkdir(parents=True)
        self.cloud.record.write_text(json.dumps({"sessions": [
            {"id": ID, "name": 3, "started": "2026-12-01", "folder": ["x"]},
            {"id": 7}, "junk", {"name": "no id"}, {"id": "cse_0123456789", "started": True},
            {"id": "cse_inf", "started": float("inf")}, {"id": "cse_huge", "started": 10 ** 400},
            {"id": "cse_kept", "started": 1797242400.5}]}), encoding="utf-8")

        # Act
        strips = self.cloud.strips()

        # Assert
        self.assertEqual([(s.id, s.updated) for s in strips],
                         [(ID, None), ("cse_0123456789", None), ("cse_inf", None), ("cse_huge", None),
                          ("cse_kept", 1797242400.5)])
        self.assertEqual((strips[0].name, strips[0].cwd), (ID, None))

    def test_a_message_is_queued_with_claude_p_in_the_sessions_folder(self) -> None:
        # Arrange
        self.cloud.add(ID, "web-fix-retry", self.root)

        # Act
        outcome = self.cloud.message(self.cloud.strips()[0], "and the tests too")

        # Assert
        self.assertEqual(self.claude.calls, [(["-p", "and the tests too", "--cloud", ID], self.root)])
        self.assertTrue(outcome.done)
        self.assertIn("web-fix-retry", outcome.says)

    def test_a_message_claude_refuses_says_why_and_a_folder_thats_gone_isnt_used(self) -> None:
        # Arrange
        self.claude.code, self.claude.err = 1, "Error: something\nError: session not found\n"
        self.cloud.add(ID, "web-fix-retry", self.root / "gone")

        # Act
        outcome = self.cloud.message(self.cloud.strips()[0], "hello")

        # Assert
        self.assertFalse(outcome.done)
        self.assertIn("session not found", outcome.says)
        self.assertEqual(self.claude.calls[0][1], None)

    def test_a_message_claude_cant_run_says_why(self) -> None:
        # Arrange
        def timing_out(args, cwd):
            raise subprocess.TimeoutExpired(["claude", *args], 60)
        self.cloud.claude = timing_out
        self.cloud.add(ID, "web-fix-retry", None)

        # Act
        outcome = self.cloud.message(self.cloud.strips()[0], "hello")

        # Assert
        self.assertFalse(outcome.done)
        self.assertIn("timed out", outcome.says)

    def test_it_starts_teleports_and_opens_a_session_with_claude_codes_own_commands(self) -> None:
        # Arrange
        self.cloud.add(ID, "web-fix-retry", None)
        strip = self.cloud.strips()[0]

        # Act
        commands = (self.cloud.start_command("web-fix-retry", "fix the retry"),
                    self.cloud.teleport_command(strip), self.cloud.page(strip))

        # Assert
        self.assertEqual(commands, (["claude", "-n", "web-fix-retry", "--cloud", "fix the retry"],
                                    ["claude", "--teleport", ID], f"https://claude.ai/code/{ID}"))

    def test_the_board_finds_it_when_claude_is_installed_with_its_record_in_the_boards_folder(self) -> None:
        # Arrange
        which = {"claude": "/bin/claude"}.get

        # Act
        found = session_ops.every_cloud(self.root, which)
        none = session_ops.every_cloud(self.root, lambda _: None)

        # Assert
        self.assertEqual([(c.key, c.label, c.record) for c in found],
                         [("claude", "claude · cloud", self.root / "claude-cloud.json")])
        self.assertEqual(none, [])


class SetupTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.folder = self.root / "web"
        (self.folder / ".claude").mkdir(parents=True)
        (self.root / "home" / ".claude").mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def cloud(self, remote: str = "git@github.com:someone/dotfiles.git", inside: str = "flight-deck/"):
        (self.root / inside).mkdir(parents=True, exist_ok=True)
        answers = {"remote": remote, "rev-parse": str(self.root)}
        return cloud.Cloud(self.root / "claude-cloud.json", FakeClaude(), config=self.root / "home" / ".claude",
                           root=self.root / inside, git=lambda args, cwd: answers[args[0]],
                           managed=self.root / "managed-settings.json")

    def pick(self, path: Path, environment: str) -> None:
        path.write_text(json.dumps({"remote": {"defaultEnvironmentId": environment}}), encoding="utf-8")

    def test_a_session_starts_in_the_cloud_only_from_a_repo_on_github(self) -> None:
        # Arrange
        def checkout(name: str, *remote: str) -> Path:
            folder = self.root / "code" / name
            folder.mkdir(parents=True)
            subprocess.run(["git", "init", "-q", str(folder)], check=True)
            if remote:
                subprocess.run(["git", "-C", str(folder), "remote", "add", *remote], check=True)
            return folder

        folders = [checkout("web", "origin", "git@github.com:someone/web.git"),
                   checkout("api", "origin", "https://gitlab.com/someone/api.git"),
                   checkout("ops", "mirror", "/srv/git/ops.git"), checkout("notes"), self.root / "code",
                   checkout("shop", "origin", "https://GitHub.com/someone/shop"),
                   checkout("job", "origin", "git@github-work:someone/job.git")]
        claude_cloud = cloud.Cloud(self.root / "claude-cloud.json", FakeClaude(), config=self.root / "home")

        # Act
        with mock.patch.dict(os.environ, {"HOME": str(self.root)}):
            said = [claude_cloud.cant_start_in(folder) for folder in folders]

        # Assert
        only = "Claude Code's cloud clones only from GitHub, and"
        self.assertEqual(said, ["", f"{only} ~/code/api's remote is gitlab.com", f"{only} ~/code/ops's remote is "
                                "/srv/git/ops.git", f"{only} ~/code/notes has no remote",
                                f"{only} ~/code isn't in a git checkout", "",
                                f"{only} ~/code/job's remote is github-work"])

    def test_a_remote_becomes_an_address_that_clones_it_signed_out(self) -> None:
        # Arrange
        remotes = ["git@github.com:someone/dotfiles.git", "ssh://git@github.com/someone/dotfiles.git",
                   "https://github.com/someone/dotfiles", "ssh://git@github.com:2222/someone/dotfiles.git",
                   "https://someone:token@example.com/someone/dotfiles.git", "not a remote"]

        # Act
        urls = [cloud.public_url(remote) for remote in remotes]

        # Assert
        self.assertEqual(urls, ["https://github.com/someone/dotfiles"] * 4 + ["https://example.com/someone/dotfiles", ""])

    def test_the_setup_script_clones_this_checkouts_repo_and_installs_from_flight_decks_folder(self) -> None:
        # Arrange
        here = self.cloud()

        # Act
        setup = here.setup(self.folder)

        # Assert
        self.assertEqual(setup.script.splitlines()[2:6], [
            "repo=https://github.com/someone/dotfiles", "here=~/code/dotfiles",
            '{ [ -d "$here" ] || git clone -q --depth 1 "$repo" "$here"; } \\',
            '  && "$here"/flight-deck/tools/claude/install.sh \\'])
        self.assertLess(max(len(line) for line in setup.script.splitlines()), 72)
        self.assertIn("and github.com allowed in its network", setup.add)
        self.assertEqual((setup.page, setup.pick_command),
                         ("https://claude.ai/settings/claude-code#cloud-environments", ["claude", "/remote-env"]))

    def test_should_git_not_answer_flight_deck_is_taken_to_be_a_folder_of_its_repo(self) -> None:
        # Arrange
        (self.root / "flight-deck").mkdir()
        here = cloud.Cloud(self.root / "claude-cloud.json", FakeClaude(), root=self.root / "flight-deck",
                           git=lambda args, cwd: "", managed=self.root / "managed-settings.json")

        # Act
        setup = here.setup(None)

        # Assert
        self.assertIn('  && "$here"/flight-deck/tools/claude/install.sh \\', setup.script.splitlines())
        self.assertEqual(setup.script.splitlines()[2], "repo='https://<host>/<you>/dotfiles'")
        self.assertTrue(setup.add.endswith("and <host> allowed in its network"))

    def test_nothing_is_picked_until_remote_env_saves_a_pick(self) -> None:
        # Arrange
        here = self.cloud()
        (self.root / "home" / ".claude" / "settings.json").write_text('{"remote": {}}', encoding="utf-8")

        # Act
        setup = here.setup(self.folder)

        # Assert
        self.assertEqual(setup.picked, "")

    def test_the_folders_own_pick_comes_before_the_users_and_the_organizations_before_both(self) -> None:
        # Arrange
        here = self.cloud()
        self.pick(self.root / "home" / ".claude" / "settings.json", "env_user")
        self.pick(self.folder / ".claude" / "settings.json", "env_project")

        # Act
        picks = [here.setup(self.folder).picked, here.setup(None).picked]
        self.pick(self.root / "managed-settings.json", "env_org")
        picks.append(here.setup(self.folder).picked)

        # Assert
        self.assertEqual(picks, ["env_project", "env_user", "env_org"])


if __name__ == "__main__":
    unittest.main()
