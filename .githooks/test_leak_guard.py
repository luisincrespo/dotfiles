#!/usr/bin/env python3
"""Tests for the leak guard's two levels, public and private companion. Run: `python3 <this file>`.

Each test commits into a throwaway repo carrying these hooks. Token-shaped values are assembled at
run time, so this file holds none for a scanner to mistake for real.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent
NPM_TOKEN = "npm_" + "a1B2" * 9
URL_WITH_PASSWORD = "https://deploy:" + "hunter2" + "@registry.example.com/simple"


class Repo:
    """A scratch repo with these hooks, in a home of its own so no real denylist is read."""

    def __init__(self, root: Path, role: str) -> None:
        self.root = root / "repo"
        self.home = root / "home"
        (self.home / ".agents/local").mkdir(parents=True)
        self.root.mkdir()
        shutil.copytree(HOOKS, self.root / ".githooks", ignore=shutil.ignore_patterns("test_*", "__pycache__"))
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        if role == "private":
            self.git("config", "dotfiles.role", "private")

    def env(self) -> dict[str, str]:
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env["HOME"] = str(self.home)
        return env

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.root, env=self.env(), check=True, capture_output=True)

    def deny(self, *terms: str) -> None:
        (self.home / ".agents/local/commit-denylist.txt").write_text("\n".join(terms) + "\n")

    def stage(self, path: str, text: str) -> None:
        (self.root / path).write_text(text + "\n")
        self.git("add", path)

    def pre_commit(self) -> bool:
        """@returns whether the hook lets the staged change through."""
        run = subprocess.run([".githooks/pre-commit"], cwd=self.root, env=self.env(), capture_output=True)
        return run.returncode == 0

    def commit_msg(self, message: str) -> bool:
        """@returns whether the hook lets the message through."""
        (self.root / "MSG").write_text(message + "\n")
        run = subprocess.run([".githooks/commit-msg", "MSG"], cwd=self.root, env=self.env(), capture_output=True)
        return run.returncode == 0


class GuardTest(unittest.TestCase):
    def repo(self, role: str) -> Repo:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        return Repo(Path(scratch.name), role)


class BothReposTest(GuardTest):
    """What's refused everywhere, the private companion included."""

    def test_refuses_a_token_in_either_repo(self) -> None:
        for role in ("public", "private"):
            with self.subTest(role=role):
                # Arrange
                repo = self.repo(role)
                repo.stage("notes.md", f"token: {NPM_TOKEN}")

                # Act
                passed = repo.pre_commit()

                # Assert
                self.assertFalse(passed)

    def test_refuses_a_password_in_a_url_but_not_a_placeholder(self) -> None:
        cases = {URL_WITH_PASSWORD: False, "https://deploy:<password>@registry.example.com": True}
        for line, expected in cases.items():
            with self.subTest(line=line):
                # Arrange
                repo = self.repo("private")
                repo.stage("notes.md", line)

                # Act
                passed = repo.pre_commit()

                # Assert
                self.assertEqual(passed, expected)

    def test_refuses_secret_and_data_files_by_name(self) -> None:
        cases = {".env": False, "export.csv": False, "session.har": False, ".env.example": True}
        for path, expected in cases.items():
            with self.subTest(path=path):
                # Arrange
                repo = self.repo("private")
                repo.stage(path, "nothing secret in the text")

                # Act
                passed = repo.pre_commit()

                # Assert
                self.assertEqual(passed, expected)

    def test_passes_with_no_denylist(self) -> None:
        # Arrange
        repo = self.repo("public")
        repo.stage("notes.md", "A plain line with nothing to catch.")

        # Act
        passed = repo.pre_commit()

        # Assert
        self.assertTrue(passed)


class PublicOnlyTest(GuardTest):
    """What only the public repo refuses: the companion's personal examples may hold it."""

    def test_refuses_in_public_and_passes_in_private(self) -> None:
        lines = {"home path": "see /Users/someone/code", "ticket id": "Part of PAY-4521.",
                 "date without a year": "Seen on Dec 8 when the bot posted twice."}
        for what, line in lines.items():
            for role, expected in (("public", False), ("private", True)):
                with self.subTest(what=what, role=role):
                    # Arrange
                    repo = self.repo(role)
                    repo.stage("notes.md", line)

                    # Act
                    passed = repo.pre_commit()

                    # Assert
                    self.assertEqual(passed, expected)

    def test_passes_a_date_with_its_year(self) -> None:
        # Arrange
        repo = self.repo("public")
        repo.stage("notes.md", "Checked against the docs on Dec 10, 2026.")

        # Act
        passed = repo.pre_commit()

        # Assert
        self.assertTrue(passed)

    def test_denylist_term_is_public_only_unless_marked(self) -> None:
        cases = (("public", "plainterm", False), ("private", "plainterm", True),
                 ("private", "!plainterm", False))
        for role, entry, expected in cases:
            with self.subTest(role=role, entry=entry):
                # Arrange
                repo = self.repo(role)
                repo.deny(entry)
                repo.stage("notes.md", "a line naming PlainTerm in passing")

                # Act
                passed = repo.pre_commit()

                # Assert
                self.assertEqual(passed, expected)

    def test_message_follows_the_same_levels(self) -> None:
        for role, expected in (("public", False), ("private", True)):
            with self.subTest(role=role):
                # Arrange
                repo = self.repo(role)

                # Act
                passed = repo.commit_msg("Fix the export\n\nPart of PAY-4521.")

                # Assert
                self.assertEqual(passed, expected)


if __name__ == "__main__":
    unittest.main()
