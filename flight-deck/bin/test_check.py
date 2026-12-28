#!/usr/bin/env python3
"""Tests for bin/check's changelog checks, against a scratch Flight Deck folder."""

import os
import subprocess
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unittest import mock

_loader = SourceFileLoader("check", str(Path(__file__).with_name("check")))
check = module_from_spec(spec_from_loader("check", _loader))
_loader.exec_module(check)


IDENTITY = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}


def write(root: Path, path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True, env={**os.environ, **IDENTITY}).stdout


class ReferencesTest(unittest.TestCase):
    """`check_references`, for the files the skills share, whose folder is no skill."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        git(self.root, "init", "--quiet")
        write(self.root, "skills/fd-refs/ledger.md", "Run `../fd-own/own.py`.\n")
        write(self.root, "skills/fd-own/own.py", "")
        patched = mock.patch.object(check, "ROOT", self.root)
        patched.start()
        self.addCleanup(patched.stop)
        self.addCleanup(self.tmp.cleanup)

    def failures(self, skill: str) -> list:
        """@returns what the check says of a skill with this text."""
        write(self.root, "skills/fd-own/SKILL.md", skill)
        git(self.root, "add", "--all")
        return check.check_references()

    def test_a_skill_can_name_a_shared_file_that_exists(self) -> None:
        # Act
        found = self.failures("Read `../fd-refs/ledger.md` first.\n")

        # Assert
        self.assertEqual(found, [])

    def test_a_shared_file_that_doesnt_exist_is_refused(self) -> None:
        # Act
        found = self.failures("Read `../fd-refs/legder.md` first.\n")

        # Assert
        self.assertEqual(["../fd-refs/legder.md" in line for line in found], [True])

    def test_what_a_shared_file_names_is_checked_too(self) -> None:
        # Arrange
        write(self.root, "skills/fd-refs/ledger.md", "Run `../fd-own/gone.py`.\n")

        # Act
        found = self.failures("Nothing here.\n")

        # Assert
        self.assertEqual(["../fd-own/gone.py" in line for line in found], [True])


class ChangelogTest(unittest.TestCase):
    """The changelog's entries, and the migrations they have to name."""

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        write(self.root, "changes/README.md", "# Changes\n\n## Writing one\n")
        patch = mock.patch.multiple(check, ROOT=self.root)
        migrations = mock.patch.object(check.FLIGHT_DECK, "MIGRATIONS", self.root / "migrations")
        for each in (patch, migrations):
            each.start()
            self.addCleanup(each.stop)

    def test_a_well_formed_entry_passes(self) -> None:
        # Arrange
        write(self.root, "changes/2026-12-14-2234.md",
              "# A change\n\nWhat it does.\n\n## Breaking\n\n- x\n\n## After pulling\n\n- y\n\n"
              "## For you\n\n- z\n")

        # Act
        failures = check.check_changes()

        # Assert
        self.assertEqual(failures, [])

    def test_an_entry_named_or_shaped_otherwise_is_refused(self) -> None:
        cases = {"2026-12-14.md": "not named for when it landed",
                 "2026-13-40-2599.md": "not named for when it landed",
                 "notes.md": "not named for when it landed"}
        for name, said in cases.items():
            with self.subTest(name=name):
                # Arrange
                write(self.root, f"changes/{name}", "# A change\n")

                # Act
                failures = check.check_changes()
                (self.root / "changes" / name).unlink()

                # Assert
                self.assertEqual(len(failures), 1)
                self.assertIn(said, failures[0])

    def test_an_entry_without_a_title_or_with_another_section_is_refused(self) -> None:
        # Arrange
        write(self.root, "changes/2026-12-14-2234.md", "A change\n\n## Notes\n\n- x\n")

        # Act
        failures = check.check_changes()

        # Assert
        self.assertEqual(len(failures), 2)
        self.assertIn("doesn't open with its title", failures[0])
        self.assertIn("a `## Notes` section", failures[1])

    def test_a_heading_quoted_in_a_fenced_block_isnt_a_section(self) -> None:
        # Arrange
        write(self.root, "changes/2026-12-14-2234.md", "# A change\n\n```markdown\n## Notes\n```\n")

        # Act
        failures = check.check_changes()

        # Assert
        self.assertEqual(failures, [])

    def test_a_longer_id_doesnt_name_a_migration(self) -> None:
        # Arrange
        mid = f"{check.FIRST_LOGGED_MIGRATION:04d}-rules"
        write(self.root, f"migrations/{mid}.py", '"""A migration."""\n')
        write(self.root, "changes/2026-12-14-2234.md", f"# A change\n\nAbout `{mid}-v2`.\n")

        # Act
        failures = check.check_changes()

        # Assert
        self.assertEqual(len(failures), 1)
        self.assertIn(f"{mid}.py: no entry in changes/ names it", failures[0])

    def test_a_migration_since_the_changelog_began_needs_an_entry_naming_it(self) -> None:
        # Arrange
        for mid in ("0009-before", f"{check.FIRST_LOGGED_MIGRATION:04d}-after"):
            write(self.root, f"migrations/{mid}.py", '"""A migration."""\n')
        named = f"# A change\n\nMigration `{check.FIRST_LOGGED_MIGRATION:04d}-after` runs once.\n"

        # Act
        unnamed = check.check_changes()
        write(self.root, "changes/2026-12-14-2234.md", named)
        once_named = check.check_changes()

        # Assert
        self.assertEqual(len(unnamed), 1)
        self.assertIn(f"{check.FIRST_LOGGED_MIGRATION:04d}-after.py: no entry in changes/ names it",
                      unnamed[0])
        self.assertEqual(once_named, [])


class BranchEntryTest(unittest.TestCase):
    """A clone of the repo Flight Deck sits in, as a folder of it, on a branch off upstream's
    default."""

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        upstream, self.repo = Path(scratch.name) / "upstream.git", Path(scratch.name) / "clone"
        git(Path(scratch.name), "init", "--quiet", "--bare", "-b", "master", str(upstream))
        git(Path(scratch.name), "clone", "--quiet", str(upstream), str(self.repo))
        self.deck = self.repo / "flight-deck"
        write(self.deck, "skills/fd-land/SKILL.md", "Lands.\n")
        write(self.deck, "changes/README.md", "# Changes\n")
        write(self.repo, "zsh/zshrc", "rc\n")
        self.commit("First")
        git(self.repo, "push", "--quiet", "origin", "HEAD:master")
        git(self.repo, "remote", "set-head", "origin", "master")  # an empty repo's clone has none
        git(self.repo, "checkout", "--quiet", "-b", "fix-landing")
        patch = mock.patch.object(check, "ROOT", self.deck)
        patch.start()
        self.addCleanup(patch.stop)

    def commit(self, *message: str) -> None:
        git(self.repo, "add", "--all")
        git(self.repo, "commit", "--quiet", *(arg for part in message for arg in ("-m", part)))

    def change_a_skill(self, *message: str) -> None:
        write(self.deck, "skills/fd-land/SKILL.md", "Lands, and says what it landed.\n")
        self.commit(*(message or ("Say what landed",)))

    def test_a_branch_that_changes_what_flight_deck_does_with_an_entry_passes(self) -> None:
        # Arrange
        write(self.deck, "changes/2026-12-14-2234.md", "# fd-land says what it landed\n")
        self.change_a_skill()

        # Act
        failures = check.check_branch_entry()

        # Assert
        self.assertEqual(failures, [])

    def test_a_branch_that_changes_what_flight_deck_does_without_an_entry_is_refused(self) -> None:
        self.change_a_skill()
        for recorded in (True, False):  # CI's clone records no origin/HEAD
            with self.subTest(origin_head_recorded=recorded):
                # Arrange
                if not recorded:
                    git(self.repo, "remote", "set-head", "origin", "--delete")

                # Act
                failures = check.check_branch_entry()

                # Assert
                self.assertEqual(len(failures), 1)
                self.assertIn("`fix-landing` changes what Flight Deck does "
                              "(skills/fd-land/SKILL.md) and adds no entry", failures[0])
                self.assertIn("changes/README.md", failures[0])
                self.assertIn("`Changelog: none` trailer", failures[0])

    def test_a_changelog_none_trailer_on_one_of_its_commits_lets_it_through(self) -> None:
        # Arrange
        self.change_a_skill("Say what landed")
        write(self.deck, "skills/fd-land/SKILL.md", "Lands, and says what landed.\n")
        self.commit("Tighten the wording", "Changelog: none")

        # Act
        failures = check.check_branch_entry()

        # Assert
        self.assertEqual(failures, [])

    def test_a_branch_changing_only_tests_or_files_outside_flight_deck_needs_no_entry(self) -> None:
        cases = {"tests": (self.deck, "bin/test_flight_deck.py"),
                 "outside": (self.repo, "zsh/zshrc"),
                 "the changelog's readme": (self.deck, "changes/README.md")}
        for case, (root, path) in cases.items():
            with self.subTest(case=case):
                # Arrange
                git(self.repo, "checkout", "--quiet", "-B", "fix-landing", "origin/master")
                write(root, path, f"{case}, changed\n")
                self.commit(f"Change {path}")

                # Act
                failures = check.check_branch_entry()

                # Assert
                self.assertEqual(failures, [])

    def test_on_the_default_branch_it_doesnt_run(self) -> None:
        # Arrange: fd-land's commits, on their way to a direct push.
        git(self.repo, "checkout", "--quiet", "master")
        self.change_a_skill()

        # Act
        failures = check.check_branch_entry()

        # Assert
        self.assertEqual(failures, [])

    def test_a_checkout_on_no_branch_isnt_judged(self) -> None:
        # Arrange: as the pre-push hook checks a commit, in a spare checkout of it.
        self.change_a_skill()
        git(self.repo, "checkout", "--quiet", "--detach")

        # Act
        failures = check.check_branch_entry()

        # Assert
        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
