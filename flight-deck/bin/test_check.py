#!/usr/bin/env python3
"""Tests for bin/check's changelog check, against a scratch Flight Deck folder."""

import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unittest import mock

_loader = SourceFileLoader("check", str(Path(__file__).with_name("check")))
check = module_from_spec(spec_from_loader("check", _loader))
_loader.exec_module(check)


def write(root: Path, path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")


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
              "# A change\n\nWhat it does.\n\n## Breaking\n\n- x\n\n## After pulling\n\n- y\n")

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


if __name__ == "__main__":
    unittest.main()
