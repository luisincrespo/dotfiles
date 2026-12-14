#!/usr/bin/env python3
"""Tests for flight-deck's pull, migrate, drift and resume logic. Run: `python3 <this file>`."""

import contextlib
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

_loader = SourceFileLoader("flight_deck", str(Path(__file__).with_name("flight-deck")))
fd = module_from_spec(spec_from_loader("flight_deck", _loader))
_loader.exec_module(fd)

IDENTITY = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}

CONVENTIONS = "skills/fd-self-review/passes/personal-conventions.md"
CONVENTIONS_FOLDER = "skills/fd-self-review/passes/personal-conventions"
SHIPPED_TYPESCRIPT = """- **Strict equality**: `!== undefined`, not `!= null`.
- **No non-null assertions**, and no `void`-operator fire-and-forget.
- **Interfaces and props**: required members before optional ones, and `readonly` props."""
"""The TypeScript section of the one-file conventions, as the platform shipped it before the split."""


def sh(cwd: Path, *args: str, when: int = 0) -> str:
    """Run git in a repo, optionally dating the commit `when` seconds from now."""
    env = {**os.environ, **IDENTITY}
    if when:
        stamp = f"@{int(time.time()) + when} +0000"
        env.update(GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                          check=True, env=env).stdout


def write(repo: Path, path: str, text: str) -> None:
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def commit(repo: Path, message: str, when: int = 0) -> None:
    sh(repo, "add", "--all")
    sh(repo, "commit", "--quiet", "-m", message, when=when)


class PullTest(unittest.TestCase):
    """A checkout behind its upstream, which another clone moves ahead."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        upstream = root / "upstream.git"
        subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(upstream)], check=True)
        self.mine, self.theirs = root / "mine", root / "theirs"
        subprocess.run(["git", "clone", "--quiet", str(upstream), str(self.theirs)], check=True)
        write(self.theirs, "skills/a/SKILL.md", "a")
        write(self.theirs, "AGENTS.md", "rules")
        commit(self.theirs, "first")
        sh(self.theirs, "push", "--quiet", "origin", "HEAD:main")
        subprocess.run(["git", "clone", "--quiet", str(upstream), str(self.mine)], check=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def advance(self, path: str, text: str) -> None:
        write(self.theirs, path, text)
        commit(self.theirs, f"change {path}")
        sh(self.theirs, "push", "--quiet", "origin", "HEAD:main")

    def test_a_local_edit_upstream_also_changed_stops_the_pull(self) -> None:
        # Arrange
        self.advance("AGENTS.md", "rules, upstream")
        write(self.mine, "AGENTS.md", "rules, mine")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "dotfiles", False, report)

        # Assert
        self.assertIn("AGENTS.md", report.needs_you[0])
        self.assertEqual((self.mine / "AGENTS.md").read_text(), "rules, mine")

    def test_a_local_edit_elsewhere_is_kept_through_the_pull(self) -> None:
        # Arrange
        self.advance("skills/b/SKILL.md", "b")
        write(self.mine, "AGENTS.md", "rules, mine")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "dotfiles", False, report)

        # Assert
        self.assertEqual(report.needs_you, [])
        self.assertIn("new skill(s): b", report.done[0])
        self.assertTrue((self.mine / "skills/b/SKILL.md").exists())
        self.assertEqual((self.mine / "AGENTS.md").read_text(), "rules, mine")

    def test_a_dry_run_pulls_nothing(self) -> None:
        # Arrange
        self.advance("skills/b/SKILL.md", "b")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "dotfiles", True, report)

        # Assert
        self.assertIn("would pull 1", report.done[0])
        self.assertFalse((self.mine / "skills/b/SKILL.md").exists())


class DriftTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.public, self.private, self.local = root / "public", root / "private", root / "local"
        for repo in (self.public, self.private):
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_an_override_older_than_upstreams_change_is_reported_with_the_count(self) -> None:
        # Arrange
        write(self.public, "skills/fd-pr-review/refs/style.md", "v1")
        commit(self.public, "v1", when=-300)
        write(self.private, "skills/fd-pr-review/refs/style.md", "mine")
        commit(self.private, "override", when=-200)
        for n in (2, 3):
            write(self.public, "skills/fd-pr-review/refs/style.md", f"v{n}")
            commit(self.public, f"v{n}", when=-200 + n * 10)

        # Act
        found = fd.shadowed(self.public, self.private)

        # Assert
        self.assertEqual(found, [("skills/fd-pr-review/refs/style.md", 2)])

    def test_moving_the_platform_into_a_folder_is_no_change_to_an_override(self) -> None:
        # Arrange
        style = "skills/fd-pr-review/refs/style.md"
        write(self.public, style, "v1")
        commit(self.public, "v1", when=-300)
        write(self.private, style, "mine")
        commit(self.private, "override", when=-200)
        for n in (2, 3):
            write(self.public, style, f"v{n}")
            commit(self.public, f"v{n}", when=-200 + n * 10)
        (self.public / "flight-deck").mkdir()
        sh(self.public, "mv", "skills", "flight-deck/")
        commit(self.public, "move", when=-100)
        write(self.public, f"flight-deck/{style}", "v4")
        commit(self.public, "v4", when=-50)

        # Act
        found = fd.shadowed(self.public / "flight-deck", self.private)

        # Assert
        self.assertEqual(found, [(style, 3)])

    def test_an_override_newer_than_upstream_is_quiet(self) -> None:
        # Arrange
        write(self.public, "AGENTS.md", "rules")
        commit(self.public, "rules", when=-300)
        write(self.private, "AGENTS.md", "my rules")
        commit(self.private, "mine", when=-100)

        # Act
        found = fd.shadowed(self.public, self.private)

        # Assert
        self.assertEqual(found, [])

    def test_a_new_setting_is_reported_once(self) -> None:
        # Arrange
        self.local.mkdir()
        (self.local / "config.example.json").write_text(json.dumps({"//a": "", "a": 1, "b": 2}))
        (self.local / "config.json").write_text(json.dumps({"a": 1}))

        # Act
        first = fd.new_config_keys(self.local, dry=False)
        second = fd.new_config_keys(self.local, dry=False)

        # Assert
        self.assertEqual((first, second), (["b"], []))

    def test_a_private_rules_file_missing_a_cited_rule_is_named(self) -> None:
        # Arrange
        cited = sorted(fd.cited_rules())
        write(self.private, "AGENTS.md", "\n".join(f"{n}. rule" for n in range(1, 40) if n != cited[-1]))

        # Act
        missing = fd.missing_cited_rules(self.private)

        # Assert
        self.assertEqual(missing, [cited[-1]])


class ResumeTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.local = Path(self.tmp.name)
        self.config = {
            "flight_deck": {"air_boss": {"name": "air-boss"}},
            "session_name_prefixes": {"linear:p1": "billing"},
            "project_roles": {"linear:p1": {"lead": {"name": "billing-lead"},
                                            "tracking": {"name": "billing-tracking"}}},
        }

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def notes(self, *parts: str) -> None:
        write(self.local, "/".join(("state", "roles", *parts, "notes.md")), "notes")

    def test_only_roles_that_ran_here_before_are_resumed(self) -> None:
        # Arrange
        self.notes("flight-deck", "air-boss")
        self.notes("linear-p1", "lead")

        # Act
        found = fd.roles(self.config, self.local)

        # Assert
        self.assertEqual([(r.name, r.command) for r in found],
                         [("air-boss", "/fd-own flight-deck"), ("billing-lead", "/fd-own billing")])

    def test_a_role_already_running_isnt_started_again(self) -> None:
        # Arrange
        self.notes("flight-deck", "air-boss")
        (self.local / "config.json").write_text(json.dumps(self.config))
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "local_dir", return_value=self.local), \
                mock.patch.object(fd.shutil, "which", return_value="/usr/bin/claude"), \
                mock.patch.object(fd, "running_names", return_value={"air-boss"}), \
                mock.patch.object(fd.subprocess, "run") as run:
            fd.resume(False, report, start=True)

        # Assert
        run.assert_not_called()
        self.assertEqual(report.running, ["air-boss: already running"])


class AdoptTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.public, self.private = root / "public", root / "private"
        for repo in (self.public, self.private):
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
        write(self.public, "skills/fd-pr-review/refs/style.md", "upstream's")
        commit(self.public, "first")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @contextlib.contextmanager
    def adopting(self):
        """Point flight-deck at these repos, running git for real and standing in for the installer."""
        real_run = subprocess.run

        def run(cmd, **kw):
            if str(cmd[0]).endswith("install.sh"):
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return real_run(cmd, **kw)

        with mock.patch.object(fd, "PUBLIC", self.public), \
                mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(self.private)}), \
                mock.patch.object(fd.subprocess, "run", side_effect=run), \
                mock.patch("builtins.print"), mock.patch("sys.stderr"):
            yield

    def test_an_edited_taste_file_moves_to_the_companion_and_the_public_one_is_restored(self) -> None:
        # Arrange
        write(self.public, "skills/fd-pr-review/refs/style.md", "mine")

        # Act
        with self.adopting():
            code = fd.adopt(["skills/fd-pr-review/refs/style.md"])

        # Assert
        self.assertEqual(code, 0)
        self.assertEqual((self.private / "skills/fd-pr-review/refs/style.md").read_text(), "mine")
        self.assertEqual((self.public / "skills/fd-pr-review/refs/style.md").read_text(), "upstream's")


    def test_an_edited_file_in_a_taste_folder_moves_to_the_companion_on_its_own(self) -> None:
        # Arrange
        conventions = "skills/fd-self-review/passes/personal-conventions/"
        write(self.public, conventions + "typescript.md", "upstream's")
        write(self.public, conventions + "react.md", "upstream's")
        commit(self.public, "conventions")
        write(self.public, conventions + "typescript.md", "mine")

        # Act
        with self.adopting():
            code = fd.adopt([conventions + "typescript.md"])

        # Assert
        self.assertEqual(code, 0)
        self.assertEqual((self.private / conventions / "typescript.md").read_text(), "mine")
        self.assertFalse((self.private / conventions / "react.md").exists())
        self.assertEqual((self.public / conventions / "typescript.md").read_text(), "upstream's")

    def test_an_edited_skill_becomes_an_addition_in_its_yours_file(self) -> None:
        # Arrange
        write(self.public, "skills/fd-pr-review/SKILL.md", "step one\nstep two\n")
        commit(self.public, "skill")
        write(self.public, "skills/fd-pr-review/SKILL.md", "step one\nstep two, twice\n")

        # Act
        with self.adopting():
            code = fd.adopt(["skills/fd-pr-review/SKILL.md"])

        # Assert
        self.assertEqual(code, 0)
        yours = (self.private / "skills/fd-pr-review/refs/yours.md").read_text()
        self.assertIn("-step two\n+step two, twice", yours)
        self.assertEqual((self.public / "skills/fd-pr-review/SKILL.md").read_text(),
                         "step one\nstep two\n")

    def test_a_file_outside_the_skills_and_taste_isnt_adopted(self) -> None:
        # Arrange
        write(self.public, "README.md", "mine")

        # Act
        with self.adopting():
            code = fd.adopt(["README.md"])

        # Assert
        self.assertEqual(code, 1)
        self.assertEqual((self.public / "README.md").read_text(), "mine")


class ModeTest(unittest.TestCase):
    """Recording whether the user maintains the platform, in a config written by hand."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = Path(self.tmp.name) / "config.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_the_mode_joins_an_existing_section_and_the_rest_keeps_its_layout(self) -> None:
        # Arrange
        self.config.write_text('{\n  "a": [1, 2],\n  "flight_deck": {\n    "air_boss": {}\n  }\n}\n')

        # Act
        written = fd.set_mode(self.config, "user")

        # Assert
        self.assertTrue(written)
        self.assertEqual(self.config.read_text(), '{\n  "a": [1, 2],\n  "flight_deck": {\n'
                                                  '    "mode": "user",\n    "air_boss": {}\n  }\n}\n')

    def test_the_seeded_configs_empty_mode_is_filled_in(self) -> None:
        # Arrange
        self.config.write_text('{\n  "flight_deck": {\n    "mode": "",\n    "air_boss": {}\n  }\n}\n')

        # Act
        fd.set_mode(self.config, "user")

        # Assert
        self.assertEqual(self.config.read_text(),
                         '{\n  "flight_deck": {\n    "mode": "user",\n    "air_boss": {}\n  }\n}\n')

    def test_a_config_without_the_section_gets_one(self) -> None:
        # Arrange
        self.config.write_text('{\n  "a": 1\n}\n')

        # Act
        fd.set_mode(self.config, "maintainer")

        # Assert
        self.assertEqual(json.loads(self.config.read_text()),
                         {"flight_deck": {"mode": "maintainer"}, "a": 1})

    def test_an_edit_to_a_skill_on_a_users_machine_points_at_its_yours_file(self) -> None:
        # Arrange
        report = fd.Report()

        # Act
        fd.drift_in_platform(["skills/fd-own/SKILL.md", "README.md"], report)

        # Assert
        self.assertIn("refs/yours.md", report.needs_you[0])
        self.assertIn("README.md", report.needs_you[1])
        self.assertNotIn("PR", " ".join(report.needs_you))


class MigrateTest(unittest.TestCase):
    """A machine on the old skill names, caught up by the real migrations."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home, self.private = root / "home", root / "private"
        self.local = self.home / ".agents" / "local"
        subprocess.run(["git", "init", "--quiet", str(self.private)], check=True)
        write(self.private, "skills/my-voice/refs/examples-slack.md", "examples")
        write(self.private, "README.md", "the `my-voice` examples\n")
        commit(self.private, "first")
        write(self.local, "config.json", json.dumps({"flight_deck": {"air_boss": {
            "skills": ["maintain-dotfiles", "merge-freeze"],
            "duties": ["the maintain-dotfiles watch"]}}}, indent=2))
        self.patches = [mock.patch.object(fd, "HOME", self.home),
                        mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(self.private),
                                                     "AGENTS_LOCAL": str(self.local), **IDENTITY}),
                        mock.patch.object(fd, "running_names", return_value=set()),
                        mock.patch.object(fd.Context, "paused_sessions", return_value={}),
                        mock.patch("builtins.print")]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def ran(self) -> dict:
        return fd.machine_state(self.local).get("migrations", {})

    def test_the_companion_folder_moves_and_only_that_is_committed(self) -> None:
        # Arrange
        write(self.private, "notes.md", "staged by the user, not ready")
        sh(self.private, "add", "notes.md")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [])
        self.assertTrue((self.private / "skills/fd-my-voice/refs/examples-slack.md").exists())
        self.assertEqual((self.private / "README.md").read_text(), "the `fd-my-voice` examples\n")
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual(sorted(committed), ["README.md", "skills/fd-my-voice/refs/examples-slack.md"])
        self.assertIn("A  notes.md", sh(self.private, "status", "--short"))
        self.assertIn("0001-fd-prefix", self.ran())

    def test_the_config_is_renamed_after_a_backup(self) -> None:
        # Arrange
        before = (self.local / "config.json").read_text()

        # Act
        fd.migrate(False, fd.Report())

        # Assert
        config = json.loads((self.local / "config.json").read_text())
        self.assertEqual(config["flight_deck"]["air_boss"],
                         {"skills": ["fd-maintain", "fd-merge-freeze"],
                          "duties": ["the fd-maintain watch"]})
        backups = list((self.home / ".agents" / ".flight-deck-backup").rglob("config.json"))
        self.assertEqual([b.read_text() for b in backups], [before])

    def test_an_uncommitted_edit_in_the_way_stops_it_before_it_changes_anything(self) -> None:
        # Arrange
        write(self.private, "skills/my-voice/refs/examples-slack.md", "examples, edited")
        config = (self.local / "config.json").read_text()
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, ["0001-fd-prefix"])
        self.assertIn("skills/my-voice/refs/examples-slack.md", report.needs_you[0])
        self.assertTrue((self.private / "skills/my-voice").is_dir())
        self.assertEqual((self.local / "config.json").read_text(), config)
        self.assertEqual(self.ran(), {})

    def test_a_check_names_whats_pending_and_changes_nothing(self) -> None:
        # Arrange
        config = (self.local / "config.json").read_text()

        # Act
        pending = fd.migrate(False, fd.Report(), check=True)

        # Assert
        self.assertEqual(pending, ["0001-fd-prefix", "0005-fd-land"])  # each plans from the config as it is
        self.assertEqual((self.local / "config.json").read_text(), config)
        self.assertEqual(self.ran(), {})

    def test_a_machine_with_nothing_to_change_records_it_quietly(self) -> None:
        # Arrange
        sh(self.private, "mv", "skills/my-voice", "skills/fd-my-voice")
        write(self.private, "README.md", "the `fd-my-voice` examples\n")
        commit(self.private, "renamed by hand")
        (self.local / "config.json").write_text("{}")
        report = fd.Report()

        # Act
        fd.migrate(False, report)

        # Assert
        self.assertEqual((report.done, report.needs_you, report.next_steps), ([], [], []))
        self.assertIn("0001-fd-prefix", self.ran())

    def test_a_migration_run_here_isnt_run_again(self) -> None:
        # Arrange
        fd.migrate(False, fd.Report())
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual((stuck, report.done), ([], []))

    def test_a_run_whose_commit_failed_is_finished_by_the_next(self) -> None:
        # Arrange
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("no git identity")):
            first = fd.migrate(False, fd.Report())
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual((first, stuck), (["0001-fd-prefix"], []))
        self.assertIn("0001-fd-prefix: companion: committed the renames an earlier run left "
                      "uncommitted (not pushed)", report.done)
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual(sorted(committed), ["README.md", "skills/fd-my-voice/refs/examples-slack.md"])
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn("0001-fd-prefix", self.ran())

    def test_a_session_paused_for_the_day_is_named_and_its_note_renamed(self) -> None:
        # Arrange
        note = self.home / ".claude" / "jobs" / "abc-123" / "tmp" / "eod-resume.md"
        write(note.parent, note.name, "next: `/pr-babysit 12`, then the maintain-dotfiles watch\n")
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "running_names", return_value={"area-a"}), \
                mock.patch.object(fd.shutil, "which", return_value="/usr/bin/claude"), \
                mock.patch.object(fd.Context, "paused_sessions", return_value={"lead-b": note}):
            fd.migrate(False, report)

        # Assert
        self.assertEqual(note.read_text(), "next: `/fd-pr-babysit 12`, then the fd-maintain watch\n")
        told = "\n".join(report.next_steps)
        self.assertIn("still call the old names: area-a", told)
        self.assertIn("paused for the day and come back knowing the old names: lead-b", told)


    def test_ledgers_move_where_shared_state_carries_them_and_the_pr_files_stay(self) -> None:
        # Arrange
        cache = self.home / ".claude" / "cache" / "deliver"
        write(cache, "task-acme-web-abc-1.json", '{"phase": "babysit"}')
        write(cache, "pr-github-acme-web-12.json", "{}")
        write(self.local, "skills/acme/deploy/SKILL.md", "read ~/.claude/cache/deliver/task-<x>.json\n")
        note = self.home / ".claude" / "jobs" / "abc-123" / "tmp" / "eod-resume.md"
        write(note.parent, note.name, "ledger: ~/.claude/cache/deliver/task-acme-web-abc-1.json\n")

        # Act
        with mock.patch.object(fd.Context, "paused_sessions", return_value={"web-abc": note}):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual((self.local / "state/tasks/acme-web-abc-1.json").read_text(),
                         '{"phase": "babysit"}')
        self.assertFalse((cache / "task-acme-web-abc-1.json").exists())
        self.assertTrue((cache / "pr-github-acme-web-12.json").exists())
        self.assertEqual((self.local / "skills/acme/deploy/SKILL.md").read_text(),
                         "read ~/.agents/local/state/tasks/<x>.json\n")
        self.assertEqual(note.read_text(), "ledger: ~/.agents/local/state/tasks/acme-web-abc-1.json\n")
        self.assertIn("0002-task-ledgers", self.ran())

    def test_a_ledger_in_both_places_that_differs_is_left_for_the_user(self) -> None:
        # Arrange
        cache = self.home / ".claude" / "cache" / "deliver"
        write(cache, "task-acme-web-abc-1.json", '{"phase": "babysit"}')
        write(self.local, "state/tasks/acme-web-abc-1.json", '{"phase": "execute"}')
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, ["0002-task-ledgers"])
        self.assertTrue((cache / "task-acme-web-abc-1.json").exists())
        self.assertIn("are both there and differ", "\n".join(report.needs_you))
        self.assertNotIn("0002-task-ledgers", self.ran())

    def test_a_running_session_with_a_task_is_told_where_its_ledger_went(self) -> None:
        # Arrange
        cache = self.home / ".claude" / "cache" / "deliver"
        write(cache, "task-acme-web-abc-1.json", json.dumps({"session": {"id": "s1", "name": "web-abc"}}))
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "running_names", return_value={"web-abc", "area-a"}), \
                mock.patch.object(fd.shutil, "which", return_value="/usr/bin/claude"):
            fd.migrate(False, report)

        # Assert
        told = "\n".join(report.next_steps)
        self.assertIn("still write their ledgers to ~/.claude/cache/deliver/: web-abc.", told)

    def test_finished_tasks_get_their_merges_and_open_ones_are_named_for_the_user(self) -> None:
        # Arrange
        units = [{"id": 1, "status": "open", "pr_number": 12}, {"id": 2, "status": "open", "pr_number": 13}]
        write(self.local, "state/tasks/acme-web-abc-1.json", json.dumps({"phase": "babysit", "units": units}))
        write(self.local, "state/tasks/acme-web-abc-2.json", json.dumps({"phase": "done", "units": units}))
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        told = "\n".join(report.next_steps)
        self.assertEqual(stuck, [])
        self.assertIn("acme-web-abc-1 (unit 1, PR 12, unit 2, PR 13)", told)
        self.assertNotIn("abc-2", told)
        finished = json.loads((self.local / "state/tasks/acme-web-abc-2.json").read_text())
        self.assertEqual([u["status"] for u in finished["units"]], ["merged", "merged"])
        self.assertIn("0003-unit-merges", self.ran())


    def test_older_ledger_shapes_are_brought_into_the_ones_the_scripts_read(self) -> None:
        # Arrange
        units = [{"id": 1, "status": "open", "pr_number": 12, "staging_verified": "pass: checkout flow",
                  "prod_checks": ["error rate flat", {"check": "alerts quiet", "done": True}]},
                 {"id": 2, "status": "deferred"}, {"id": 3, "status": "not_needed"}]
        write(self.local, "state/tasks/acme-web-abc-3.json", json.dumps({"phase": "post-merge", "units": units}))

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        ledger = json.loads((self.local / "state/tasks/acme-web-abc-3.json").read_text())
        self.assertEqual(stuck, [])
        self.assertEqual(ledger["phase"], "done")
        self.assertEqual([u["status"] for u in ledger["units"]], ["merged", "dropped", "dropped"])
        self.assertEqual([u.get("older_status") for u in ledger["units"][1:]], ["deferred", "not_needed"])
        self.assertEqual(ledger["units"][0]["staging_verified"], {"result": "pass", "note": "checkout flow"})
        self.assertEqual([c["result"] for c in ledger["units"][0]["prod_checks"]], ["not recorded", "done"])
        self.assertTrue(fd.ledgers().finished(ledger))

    def test_a_finished_tasks_older_results_read_as_recorded_and_its_file_keeps_its_time(self) -> None:
        # Arrange
        units = [{"id": 1, "status": "merged", "pr_number": 12, "needs_staging_verification": True,
                  "staging_verified": {"result": "PASS (checkout flow)", "at": "2026-01-02"},
                  "prod_checks": [{"what": "error rate", "seen": "flat", "checked_at": "2026-01-03"},
                                  {"what": "alerts", "checked_at": "2026-01-03"}]},
                 {"id": 2, "status": "merged", "pr_number": 13, "needs_staging_verification": True,
                  "staging_verified": {"result": "pass: search", "note": "on staging-2"}}]
        path = self.local / "state/tasks/acme-web-abc-7.json"
        write(self.local, "state/tasks/acme-web-abc-7.json", json.dumps({
            "phase": "done", "units": units,
            "carried_over": [{"from": "acme-web-abc-6", "item": "flaky test", "tracked_in": "ABC-9"}]}))
        os.utime(path, (1_700_000_000, 1_700_000_000))

        # Act
        fd.migrate(False, fd.Report())

        # Assert
        ledger = json.loads(path.read_text())
        first, second = ledger["units"]
        self.assertEqual(first["staging_verified"], {"result": "pass", "note": "checkout flow", "at": "2026-01-02"})
        self.assertEqual(second["staging_verified"], {"result": "pass", "note": "on staging-2; search"})
        self.assertEqual([c["result"] for c in first["prod_checks"]], ["flat", "done"])
        self.assertTrue(fd.ledgers().finished(ledger))
        self.assertEqual(path.stat().st_mtime, 1_700_000_000)

    def test_a_closed_pr_is_dropped_only_in_a_task_thats_done(self) -> None:
        # Arrange
        write(self.local, "state/tasks/acme-web-abc-5.json", json.dumps({"phase": "done", "units": [
            {"id": 1, "status": "merged", "pr_number": 12},
            {"id": 2, "status": "closed-not-merged", "pr_number": 13}]}))
        write(self.local, "state/tasks/acme-web-abc-6.json", json.dumps({"phase": "post-merge", "units": [
            {"id": 1, "status": "merged", "pr_number": 14},
            {"id": 2, "status": "closed-not-merged", "pr_number": 15}]}))

        # Act
        fd.migrate(False, fd.Report())

        # Assert
        done = json.loads((self.local / "state/tasks/acme-web-abc-5.json").read_text())
        under_way = json.loads((self.local / "state/tasks/acme-web-abc-6.json").read_text())
        self.assertEqual([u["status"] for u in done["units"]], ["merged", "dropped"])
        self.assertEqual(done["units"][1]["older_status"], "closed-not-merged")
        self.assertEqual((under_way["phase"], [u["status"] for u in under_way["units"]]),
                         ("post-merge", ["merged", "closed"]))
        self.assertTrue(fd.ledgers().finished(done))
        self.assertFalse(fd.ledgers().finished(under_way))

    def test_what_it_cant_translate_is_named_and_left_as_it_was(self) -> None:
        # Arrange
        units = [{"id": 1, "status": "open", "pr_number": 20}, {"id": 2, "status": "parked"},
                 {"id": 3, "status": "pending"}]
        write(self.local, "state/tasks/acme-web-abc-4.json", json.dumps({"phase": "dropped", "units": units}))
        report = fd.Report()

        # Act
        fd.migrate(False, report)

        # Assert
        ledger = json.loads((self.local / "state/tasks/acme-web-abc-4.json").read_text())
        self.assertEqual((ledger["phase"], ledger["ended_as"]), ("done", "dropped"))
        self.assertEqual([u["status"] for u in ledger["units"]], ["open", "parked", "dropped"])
        self.assertIn("acme-web-abc-4 (unit 2 reads `parked`, unit 1 still reads open, PR 20)",
                      "\n".join(report.next_steps))

    def past_the_skill_rename(self) -> None:
        """Record 0001 as run, so the migrations after it run on their own."""
        state = fd.machine_state(self.local)
        state.setdefault("migrations", {})["0001-fd-prefix"] = "2026-01-01T00:00:00+00:00"
        fd.save_machine_state(self.local, state)

    def test_the_conventions_split_into_a_file_per_stack_keeping_only_what_was_changed(self) -> None:
        # Arrange
        write(self.private, CONVENTIONS, "# Personal conventions\n\n> The note.\n\n"
              "## Any language\n\n- **Mine**: a convention of my own.\n\n"
              f"## TypeScript\n\n{SHIPPED_TYPESCRIPT}\n\n"
              "## Go\n\n- **Errors**: wrapped with context.\n")
        commit(self.private, "conventions")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        folder = self.private / CONVENTIONS_FOLDER
        self.assertEqual(stuck, [])
        self.assertFalse((self.private / CONVENTIONS).exists())
        mine = (folder / "any-language.md").read_text()
        self.assertTrue(mine.startswith("# Any language\n\n> **Personal layer**"))
        self.assertTrue(mine.endswith("\n\n- **Mine**: a convention of my own.\n"))
        self.assertEqual((folder / "go.md").read_text(), "# Go\n\n- **Errors**: wrapped with context.\n")
        self.assertFalse((folder / "typescript.md").exists())
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn("0004-conventions-per-stack", self.ran())

    def test_a_section_from_an_older_version_stays_the_users(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        public = Path(self.tmp.name) / "public"
        subprocess.run(["git", "init", "--quiet", str(public)], check=True)
        write(public, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n- **Names**: short.\n")
        commit(public, "first")
        write(public, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n")
        commit(public, "a convention taken out")
        (public / CONVENTIONS).unlink()
        write(public, f"{CONVENTIONS_FOLDER}/go.md", "# Go\n\n> The note.\n\n- **Errors**: wrapped.\n")
        commit(public, "split")
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n- **Names**: short.\n")
        commit(self.private, "conventions")

        # Act
        with mock.patch.object(fd, "PUBLIC", public):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual((self.private / CONVENTIONS_FOLDER / "go.md").read_text(),
                         "# Go\n\n> The note.\n\n- **Errors**: wrapped.\n- **Names**: short.\n")

    def test_the_last_shipped_version_is_found_after_the_platform_moved_into_a_folder(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        public = Path(self.tmp.name) / "public"
        subprocess.run(["git", "init", "--quiet", str(public)], check=True)
        write(public, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n- **Names**: short.\n")
        commit(public, "first")
        write(public, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n")
        commit(public, "a convention taken out")
        (public / CONVENTIONS).unlink()
        write(public, f"{CONVENTIONS_FOLDER}/go.md", "# Go\n\n> The note.\n\n- **Errors**: wrapped.\n")
        commit(public, "split")
        (public / "flight-deck").mkdir()
        sh(public, "mv", "skills", "flight-deck/")
        commit(public, "move")
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n- **Names**: short.\n")
        commit(self.private, "conventions")

        # Act
        with mock.patch.object(fd, "PUBLIC", public / "flight-deck"):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual((self.private / CONVENTIONS_FOLDER / "go.md").read_text(),
                         "# Go\n\n> The note.\n\n- **Errors**: wrapped.\n- **Names**: short.\n")

    def test_conventions_with_uncommitted_edits_are_left_for_the_user(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n")
        commit(self.private, "conventions")
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped with context.\n")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, ["0004-conventions-per-stack"])
        self.assertTrue((self.private / CONVENTIONS).exists())
        self.assertFalse((self.private / CONVENTIONS_FOLDER).exists())

    def test_a_split_whose_commit_failed_is_finished_by_the_next_run(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n")
        commit(self.private, "conventions")
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("a hook refused it")):
            first = fd.migrate(False, fd.Report())

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual((first, stuck), (["0004-conventions-per-stack"], []))
        self.assertIn(f"{CONVENTIONS_FOLDER}/go.md", committed)
        self.assertNotIn(CONVENTIONS, committed)
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn("0004-conventions-per-stack", self.ran())

    def test_maintain_dotfiles_becomes_fd_land_across_the_machine(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, "skills/maintain-dotfiles/refs/yours.md", "Before `maintain-dotfiles` pushes, ask.\n")
        write(self.private, "notes.md", "land it with /maintain-dotfiles\n")
        commit(self.private, "mine")
        write(self.local, "skills/acme/deploy/SKILL.md", "then run maintain-dotfiles\n")
        write(self.local, "state/roles/flight-deck/air-boss/notes.md", "maintain-dotfiles landed two files\n")
        (self.local / "config.json").write_text('{"note": "the maintain-dotfiles watch, then maintain-dotfiles"}')

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual((self.private / "skills/fd-land/refs/yours.md").read_text(),
                         "Before `fd-land` pushes, ask.\n")
        self.assertFalse((self.private / "skills/maintain-dotfiles").exists())
        self.assertEqual((self.private / "notes.md").read_text(), "land it with /fd-land\n")
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertEqual((self.local / "skills/acme/deploy/SKILL.md").read_text(), "then run fd-land\n")
        self.assertEqual((self.local / "state/roles/flight-deck/air-boss/notes.md").read_text(),
                         "fd-land landed two files\n")
        self.assertEqual(json.loads((self.local / "config.json").read_text()),
                         {"note": "the fd-maintain watch, then fd-land"})
        self.assertIn("0005-fd-land", self.ran())

    def test_a_rename_whose_commit_failed_is_finished_by_the_next_run(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, "skills/maintain-dotfiles/refs/yours.md", "mine\n")
        write(self.private, "notes.md", "land it with /maintain-dotfiles\n")
        commit(self.private, "mine")
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("a hook refused it")):
            first = fd.migrate(False, fd.Report())

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual((first, stuck), (["0005-fd-land"], []))
        self.assertIn("skills/fd-land/refs/yours.md", committed)
        self.assertNotIn("skills/maintain-dotfiles/refs/yours.md", committed)
        self.assertEqual(sh(self.private, "show", "HEAD:notes.md"), "land it with /fd-land\n")
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn("0005-fd-land", self.ran())


class FolderMoveTest(unittest.TestCase):
    """Migration 0006, on a machine whose platform just moved into a folder of its repo."""

    MIGRATION = "0006-flight-deck-folder"

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        self.home = root / "home"
        self.top = self.home / "code" / "dotfiles"
        self.local = self.home / ".agents" / "local"
        subprocess.run(["git", "init", "--quiet", str(self.top)], check=True)
        for path in ("skills/fd-own/SKILL.md", "bin/flight-deck", "AGENTS.md", ".githooks/pre-commit",
                     "README.md", "zsh/README.md"):
            write(self.top, path, "x\n")
        commit(self.top, "Before the move")
        sh(self.top, "branch", "before")
        (self.top / "flight-deck").mkdir()
        sh(self.top, "mv", "skills", "bin", "AGENTS.md", ".githooks", "flight-deck/")
        write(self.top, "flight-deck/README.md", "x\n")
        commit(self.top, "Move the platform into a folder")
        fd.save_machine_state(self.local, {"migrations": {mid: "2026-12-01T00:00:00+00:00"
                                                          for mid, _ in fd.migrations() if mid < self.MIGRATION}})
        self.patches = [mock.patch.object(fd, "PUBLIC", self.top / "flight-deck"),
                        mock.patch.object(fd, "HOME", self.home),
                        mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(root / "private"),
                                                     "AGENTS_LOCAL": str(self.local), **IDENTITY}),
                        mock.patch.object(fd, "running_names", return_value=set()),
                        mock.patch.object(fd.Context, "paused_sessions", return_value={}),
                        mock.patch("builtins.print")]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def test_the_air_boss_and_the_paths_this_machine_names_follow_the_platform_into_its_folder(self) -> None:
        # Arrange
        config = {"flight_deck": {"air_boss": {"launch_dir": "~/code/dotfiles"}},
                  "note": "see ~/code/dotfiles/skills/fd-own/SKILL.md, not ~/code/dotfiles/zsh/README.md"}
        (self.local / "config.json").write_text(json.dumps(config, indent=2))
        write(self.local, "state/roles/flight-deck/air-boss/notes.md", f"trimmed {self.top}/AGENTS.md.\n")
        write(self.local, "skills/acme/deploy/SKILL.md", "then run `$HOME/code/dotfiles/bin/flight-deck sync`\n")

        # Act
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual(json.loads((self.local / "config.json").read_text()),
                         {"flight_deck": {"air_boss": {"launch_dir": "~/code/dotfiles/flight-deck"}},
                          "note": "see ~/code/dotfiles/flight-deck/skills/fd-own/SKILL.md, "
                                  "not ~/code/dotfiles/zsh/README.md"})
        self.assertEqual((self.local / "state/roles/flight-deck/air-boss/notes.md").read_text(),
                         f"trimmed {self.top}/flight-deck/AGENTS.md.\n")
        self.assertEqual((self.local / "skills/acme/deploy/SKILL.md").read_text(),
                         "then run `$HOME/code/dotfiles/flight-deck/bin/flight-deck sync`\n")
        backups = [path.name for path in (self.home / ".agents" / ".flight-deck-backup").rglob("*") if path.is_file()]
        self.assertEqual(sorted(backups), ["SKILL.md", "config.json", "notes.md"])
        self.assertIn(self.MIGRATION, fd.machine_state(self.local)["migrations"])

    def test_a_worktree_from_before_the_move_is_named_and_one_after_it_isnt(self) -> None:
        # Arrange
        old, new = self.home / "code" / "old-branch", self.home / "code" / "new-branch"
        sh(self.top, "worktree", "add", "--quiet", str(old), "before")
        sh(self.top, "worktree", "add", "--quiet", "--detach", str(new), "HEAD")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [])
        told = [step for step in report.next_steps if "worktrees" in step]
        self.assertEqual(len(told), 1)
        self.assertIn("~/code/old-branch", told[0])
        self.assertNotIn("new-branch", told[0])

    def test_a_platform_that_is_its_whole_repo_has_nothing_to_catch_up(self) -> None:
        # Arrange
        (self.local / "config.json").write_text(json.dumps({"note": f"{self.top}/skills/fd-own"}))
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "PUBLIC", self.top):
            stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual((stuck, report.next_steps, report.done), ([], [], []))
        self.assertEqual(json.loads((self.local / "config.json").read_text()), {"note": f"{self.top}/skills/fd-own"})


class MainTest(unittest.TestCase):
    """Which runs main lets through to a command, and from where."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.public, self.other = root / "public", root / "other"
        for repo in (self.public, self.other):
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
            write(repo, "bin/flight-deck", "")
        self.claude = root / ".claude"
        (self.claude / "skills").mkdir(parents=True)
        self.patches = [mock.patch.object(fd, "PUBLIC", self.public),
                        mock.patch.object(fd, "CLAUDE_DIR", self.claude),
                        mock.patch.object(fd, "HOME", root),
                        mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(root / "private"),
                                                     "AGENTS_LOCAL": str(root / "local")})]
        for name in ("pull", "migrate", "resync", "sync", "settle_mode", "drift", "resume",
                     "first_run_steps", "adopt", "changes"):
            stub = [] if name == "migrate" else 0
            self.patches.append(mock.patch.object(fd, name, return_value=stub))
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        mock.patch.stopall()
        self.tmp.cleanup()

    def install_from(self, repo: Path) -> None:
        (self.claude / "skills" / "fd-own").symlink_to(repo / "skills" / "fd-own")

    def test_help_shows_the_usage_and_runs_nothing_for_every_command(self) -> None:
        # Arrange
        runs = [[command, flag] for command in fd.COMMANDS for flag in ("--help", "-h")]

        # Act
        with mock.patch("builtins.print") as printed:
            codes = [fd.main(argv) for argv in runs]

        # Assert
        self.assertEqual(set(codes), {0})
        self.assertEqual(printed.call_count, len(runs))
        for name in ("migrate", "resync", "sync", "adopt", "changes", "drift"):
            getattr(fd, name).assert_not_called()

    def test_an_unknown_option_or_argument_is_refused_before_anything_runs(self) -> None:
        # Arrange
        runs = [["migrate", "--hlep"], ["start", "--dryrun"], ["status", "extra"],
                ["sync", "--no-pull"], ["changes", "--all"], ["reconcile", "-x"], ["nope"]]

        # Act
        with mock.patch("builtins.print"):
            codes = [fd.main(argv) for argv in runs]

        # Assert
        self.assertEqual(set(codes), {2})
        for name in ("migrate", "resync", "sync", "drift", "changes"):
            getattr(fd, name).assert_not_called()

    def test_a_checkout_the_skills_dont_come_from_changes_nothing_on_the_machine(self) -> None:
        # Arrange
        self.install_from(self.other)

        # Act
        with mock.patch("builtins.print") as printed:
            refused = [fd.main([command]) for command in ("migrate", "sync", "start")]
            checked = fd.main(["migrate", "--check"])

        # Assert
        self.assertEqual((refused, checked), ([1, 1, 1], 0))
        self.assertIn(str(self.other.resolve()), printed.call_args_list[0].args[0])
        fd.resync.assert_not_called()
        fd.sync.assert_not_called()

    def test_the_installed_checkout_runs_as_before(self) -> None:
        # Arrange
        self.install_from(self.public)

        # Act
        with mock.patch("builtins.print"):
            code = fd.main(["sync", "--dry-run"])

        # Assert
        self.assertEqual(code, 0)
        fd.sync.assert_called_once_with([], True, mock.ANY)

    def test_links_to_where_the_platform_sat_before_it_moved_are_this_checkouts(self) -> None:
        # Arrange
        moved = self.public / "flight-deck"
        write(moved, "bin/flight-deck", "")
        (self.public / "bin" / "flight-deck").unlink()
        self.install_from(self.public)

        # Act
        with mock.patch.object(fd, "PUBLIC", moved), mock.patch("builtins.print"):
            code = fd.main(["sync", "--dry-run"])

        # Assert
        self.assertEqual(code, 0)
        fd.sync.assert_called_once_with([], True, mock.ANY)

    def test_a_worktree_finds_the_companion_beside_its_main_checkout(self) -> None:
        # Arrange
        sh(self.public, "commit", "--quiet", "--allow-empty", "-m", "first")
        tree = self.public / ".claude" / "worktrees" / "w"
        sh(self.public, "worktree", "add", "--quiet", str(tree))
        del os.environ["DOTFILES_PRIVATE"]

        # Act
        with mock.patch.object(fd, "PUBLIC", tree):
            found = fd.private_root()

        # Assert
        self.assertEqual(found, self.public.resolve().parent / "dotfiles-private")


class FolderTest(unittest.TestCase):
    """The platform as a folder in a larger repo, and the command on the PATH when it moves."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        subprocess.run(["git", "init", "--quiet", str(self.repo)], check=True)
        self.public = self.repo / "flight-deck"
        write(self.public, "bin/flight-deck", "")
        write(self.public, "skills/fd-own/SKILL.md", "v1")
        write(self.repo, "zsh/zshrc", "v1")
        commit(self.repo, "first")
        self.link = self.root / ".local" / "bin" / "flight-deck"
        self.patches = [mock.patch.object(fd, "PUBLIC", self.public),
                        mock.patch.object(fd, "BIN_LINK", self.link),
                        mock.patch.dict(os.environ, {"PATH": os.pathsep.join(
                            (str(self.link.parent), os.environ.get("PATH", "")))})]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        mock.patch.stopall()
        self.tmp.cleanup()

    def test_its_edits_are_named_from_its_folder_and_the_rest_of_the_repo_is_left_out(self) -> None:
        # Arrange
        write(self.public, "skills/fd-own/SKILL.md", "v2")
        write(self.repo, "zsh/zshrc", "v2")

        # Act
        edits = fd.platform_edits()

        # Assert
        self.assertEqual(edits, ["skills/fd-own/SKILL.md"])

    def test_the_folder_is_a_checkout_and_only_the_repo_is_a_repo_of_its_own(self) -> None:
        # Act
        found = (fd.is_checkout(self.public), fd.is_repo(self.public), fd.is_repo(self.repo))

        # Assert
        self.assertEqual(found, (True, False, True))

    def test_a_link_to_where_flight_deck_was_before_it_moved_is_pointed_here(self) -> None:
        # Arrange
        self.link.parent.mkdir(parents=True)
        self.link.symlink_to(self.repo / "bin" / "flight-deck")
        report = fd.Report()

        # Act
        fd.link_self(False, report)

        # Assert
        self.assertEqual((Path(os.readlink(self.link)), report.needs_you),
                         (self.public / "bin" / "flight-deck", []))

    def test_another_flight_deck_on_the_path_is_left_alone(self) -> None:
        # Arrange
        other = self.root / "other" / "bin" / "flight-deck"
        write(self.root, "other/bin/flight-deck", "")
        self.link.parent.mkdir(parents=True)
        self.link.symlink_to(other)
        report = fd.Report()

        # Act
        fd.link_self(False, report)

        # Assert
        self.assertEqual((Path(os.readlink(self.link)), len(report.needs_you)), (other, 1))


class TasksTest(unittest.TestCase):
    """The open tasks, as `flight-deck tasks` and `status` show them."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.local = Path(self.tmp.name) / "local"
        self.env = mock.patch.dict(os.environ, {"AGENTS_LOCAL": str(self.local), "AGENTS_STATE": "none"})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def test_tasks_lists_each_open_one_with_how_to_resume_it(self) -> None:
        # Arrange
        write(self.local, "state/tasks/acme-web-abc-1.json",
              json.dumps({"repo": "acme/web", "phase": "babysit", "session": None}))
        out = io.StringIO()

        # Act
        with contextlib.redirect_stdout(out):
            code = fd.main(["tasks"])

        # Assert
        self.assertEqual(code, 0)
        self.assertIn("resume: /fd-deliver acme-web-abc-1 --resume, in a checkout of acme/web",
                      out.getvalue())

    def test_status_names_the_tasks_nobody_drives_but_not_paused_ones(self) -> None:
        # Arrange
        write(self.local, "state/tasks/acme-web-abc-1.json", json.dumps({"phase": "execute"}))
        write(self.local, "state/tasks/acme-web-abc-2.json",
              json.dumps({"phase": "babysit", "paused": "release in progress"}))
        write(self.local, "state/tasks/acme-web-abc-3.json", json.dumps({"phase": "babysit", "session": {
            "id": "s1", "seen": datetime.now(timezone.utc).isoformat(timespec="seconds")}}))
        write(self.local, "state/tasks/acme-web-abc-4.json", json.dumps({"phase": "babysit", "session": {
            "id": "s2", "name": "web-abc-4", "seen": "2026-01-01T00:00:00+00:00"}}))
        write(self.local, "state/tasks/acme-web-abc-5.json", json.dumps({"phase": "gate", "session": {
            "id": "s3", "name": "web-abc-5", "machine_id": fd.ledgers().machine_id(),
            "since": "2026-01-01T00:00:00+00:00", "seen": "2026-01-01T00:00:00+00:00"}}))

        # Act
        lines = fd.undriven_tasks(paused_sessions={"web-abc-4"}, live_sessions={"web-abc-5"})

        # Assert
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("no session is working on acme-web-abc-1. "), lines[0])

    def test_a_holder_from_before_holds_counts_as_this_machines(self) -> None:
        # Arrange: a live session here of that name drives it; one elsewhere of that name doesn't
        write(self.local, "state/tasks/acme-web-abc-1.json", json.dumps({"phase": "babysit", "session": {
            "id": "s1", "name": "web-abc-1"}}))
        write(self.local, "state/tasks/acme-web-abc-2.json", json.dumps({"phase": "babysit", "session": {
            "id": "s2", "name": "web-abc-2", "machine_id": "another-machine",
            "since": "2026-01-01T00:00:00+00:00", "seen": "2026-01-01T00:00:00+00:00"}}))

        # Act
        lines = fd.undriven_tasks(paused_sessions=set(), live_sessions={"web-abc-1", "web-abc-2"})

        # Assert
        self.assertEqual(lines, ["no session is working on acme-web-abc-2. `flight-deck tasks` shows "
                                 "who had each and how to pick it up"])


class LessonsTest(unittest.TestCase):
    """Lessons sessions leave the Air Boss show in status until a round writes them in."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.local = Path(self.tmp.name)
        self.inbox = "state/roles/flight-deck/air-boss/inbox"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_lesson_notes_are_counted_and_other_inbox_notes_are_not(self) -> None:
        # Arrange
        write(self.local, f"{self.inbox}/20261212T100000Z-lesson-fd-pr-merge.md", "a lesson")
        write(self.local, f"{self.inbox}/20261212T110000Z-lesson-fd-deliver.md", "another")
        write(self.local, f"{self.inbox}/20261212T120000Z-handover.md", "not a lesson")

        # Act
        waiting = fd.lessons_waiting(self.local)

        # Assert
        self.assertEqual(waiting, ["2 lesson(s) waiting in the Air Boss's inbox: `/fd-maintain --once` "
                                   "writes them in"])

    def test_no_inbox_or_an_empty_one_is_quiet(self) -> None:
        # Arrange
        missing = fd.lessons_waiting(self.local)
        (self.local / self.inbox).mkdir(parents=True)

        # Act
        empty = fd.lessons_waiting(self.local)

        # Assert
        self.assertEqual((missing, empty), ([], []))


class SyncTest(unittest.TestCase):
    """What sync brings up to date after a push or pull, and what it names for someone else."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.public, self.private, self.local = root / "public", root / "private", root / "local"
        for repo in (self.public, self.private):
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
        write(self.public, "skills/fd-my-voice/SKILL.md", "v1")
        commit(self.public, "v1")
        self.uploaded = sh(self.public, "rev-parse", "HEAD").strip()
        write(self.local, "config.json", json.dumps({"chat_skill_uploads": {"claude.ai": {
            "uploader": "fd-claude-ai-upload",
            "skills": {"fd-my-voice": {"refresh_after_days": 7}}}}}))
        self.now = fd.datetime(2026, 12, 10, 12, 0)
        self.patches = [mock.patch.object(fd, "PUBLIC", self.public),
                        mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(self.private)})]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def uploaded_days_ago(self, days: int) -> None:
        when = (self.now - fd.timedelta(days=days)).isoformat(timespec="seconds")
        write(self.local, "state/chat-uploads.json", json.dumps({"claude.ai": {"fd-my-voice": {
            "uploaded_at": when, "uploaded_commits": {"public": self.uploaded}}}}))

    def test_a_copy_past_its_window_and_behind_its_skill_is_named_with_its_uploader(self) -> None:
        # Arrange
        self.uploaded_days_ago(10)
        write(self.public, "skills/fd-my-voice/SKILL.md", "v2")
        commit(self.public, "v2")

        # Act
        behind = fd.uploads_behind(self.local, self.now)

        # Assert
        self.assertEqual(behind, ["claude.ai's copy of fd-my-voice, uploaded 10 days ago, is 1 "
                                  "commit(s) behind it: `/fd-claude-ai-upload` uploads a new one"])

    def test_a_copy_inside_its_window_or_still_current_is_quiet(self) -> None:
        # Arrange
        write(self.public, "README.md", "a change elsewhere")
        commit(self.public, "elsewhere")

        # Act
        self.uploaded_days_ago(10)
        current = fd.uploads_behind(self.local, self.now)
        write(self.public, "skills/fd-my-voice/SKILL.md", "v2")
        commit(self.public, "v2")
        self.uploaded_days_ago(3)
        recent = fd.uploads_behind(self.local, self.now)

        # Assert
        self.assertEqual((current, recent), ([], []))

    def test_moving_the_platform_into_a_folder_leaves_a_copy_current(self) -> None:
        # Arrange
        self.uploaded_days_ago(10)
        (self.public / "flight-deck").mkdir()
        sh(self.public, "mv", "skills", "flight-deck/")
        write(self.public, "flight-deck/bin/flight-deck", "")
        commit(self.public, "move")

        # Act
        with mock.patch.object(fd, "PUBLIC", self.public / "flight-deck"):
            moved = fd.uploads_behind(self.local, self.now)
            write(self.public, "flight-deck/skills/fd-my-voice/SKILL.md", "v2")
            commit(self.public, "v2")
            changed = fd.uploads_behind(self.local, self.now)

        # Assert
        self.assertEqual((moved, len(changed)), ([], 1))

    def test_a_changed_rules_file_stands_for_the_rules_sessions_read(self) -> None:
        # Arrange
        joined = self.local / "AGENTS.md"
        write(self.local, "AGENTS.md", "joined")
        claude = Path(self.tmp.name) / ".claude"
        claude.mkdir()
        (claude / "CLAUDE.md").symlink_to(joined)
        write(self.private, "AGENTS.yours.md", "mine")
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "air-boss\tAGENTS.md\n", "")

        report = fd.Report()

        # Act
        with mock.patch.object(fd, "CLAUDE_DIR", claude), \
                mock.patch.object(fd.shutil, "which", return_value="/usr/bin/claude"), \
                mock.patch.object(fd.subprocess, "run", side_effect=run):
            fd.stale_sessions([str(self.private / "AGENTS.yours.md")], report)

        # Assert
        self.assertEqual(calls[0][2:], [str((self.private / "AGENTS.yours.md").resolve()),
                                        str(joined.resolve())])
        self.assertEqual(report.next_steps, ["session air-boss works from an old copy of "
                                             "AGENTS.md: tell it to re-read them"])

    def test_sync_waits_for_a_pending_migration_and_installs_nothing(self) -> None:
        # Arrange
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "migrate", return_value=["0001-fd-prefix"]), \
                mock.patch.object(fd, "resync") as resync:
            fd.sync([], False, report)

        # Assert
        resync.assert_not_called()
        self.assertIn("flight-deck migrate", report.needs_you[0])


if __name__ == "__main__":
    unittest.main()
