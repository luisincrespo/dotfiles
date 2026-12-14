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
    """A scratch repo with these hooks, in a home of its own so no real denylist is read. The hooks
    sit at the top, or in `folder` when the platform is a folder of a larger repo."""

    def __init__(self, root: Path, role: str, folder: str = "") -> None:
        self.root = root / "repo"
        self.home = root / "home"
        self.hooks = Path(folder, ".githooks")
        (self.home / ".agents/local").mkdir(parents=True)
        self.root.mkdir()
        shutil.copytree(HOOKS, self.root / self.hooks, ignore=shutil.ignore_patterns("test_*", "__pycache__"))
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        if role == "private":
            self.git("config", "flight-deck.role", "private")
        elif role == "private, marked by the old name":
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
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text + "\n")
        self.git("add", path)

    def hook(self, name: str, *args: str, cwd: Path | None = None) -> bool:
        """@returns whether the hook lets the change through. Git runs hooks from the top of the repo."""
        run = subprocess.run([str(self.root / self.hooks / name), *args], cwd=cwd or self.root, env=self.env(),
                             capture_output=True)
        return run.returncode == 0

    def pre_commit(self) -> bool:
        """@returns whether the hook lets the staged change through."""
        return self.hook("pre-commit")

    def commit_msg(self, message: str) -> bool:
        """@returns whether the hook lets the message through."""
        (self.root / "MSG").write_text(message + "\n")
        return self.hook("commit-msg", "MSG")


class GuardTest(unittest.TestCase):
    def repo(self, role: str, folder: str = "") -> Repo:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        return Repo(Path(scratch.name), role, folder)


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


    def test_a_voice_example_names_only_invented_people(self) -> None:
        lines = {"an invented name": ("Sam approved it.", True),
                 "a noun opening a sentence": ("Fix approved: https://example.com/pull/1", True),
                 "a name not on the roster": ("Quentin approved it.", False)}
        for what, (line, expected) in lines.items():
            with self.subTest(what=what):
                # Arrange
                repo = self.repo("private")
                repo.stage("skills/fd-my-voice/refs/examples-slack.md", line)

                # Act
                passed = repo.pre_commit()

                # Assert
                self.assertEqual(passed, expected)


class PublicOnlyTest(GuardTest):
    """What only the public repo refuses: the companion's personal examples may hold it."""

    def test_refuses_in_public_and_passes_in_private(self) -> None:
        lines = {"home path": "see /Users/someone/code", "ticket id": "Part of PAY-4521.",
                 "date without a year": "Seen on Dec 8 when the bot posted twice."}
        for what, line in lines.items():
            for role, expected in (("public", False), ("private", True),
                                   ("private, marked by the old name", True)):
                with self.subTest(what=what, role=role):
                    # Arrange
                    repo = self.repo(role)
                    repo.stage("notes.md", line)

                    # Act
                    passed = repo.pre_commit()

                    # Assert
                    self.assertEqual(passed, expected)

    def test_a_voice_example_file_is_refused_outside_the_companion(self) -> None:
        for role, expected in (("public", False), ("private", True),
                               ("private, marked by the old name", True)):
            with self.subTest(role=role):
                # Arrange
                repo = self.repo(role)
                repo.stage("skills/fd-my-voice/refs/examples-slack.md", "Sam: shipped it, thanks all.")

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


class FolderTest(GuardTest):
    """The hooks in a folder of a larger repo, as when the platform sits in one: each finds what it
    reads beside it, and passes over its own files there as it does at the top."""

    FOLDERS = ("", "flight-deck")

    def test_refuses_a_token_wherever_the_hooks_sit(self) -> None:
        for folder in self.FOLDERS:
            with self.subTest(folder=folder):
                # Arrange
                repo = self.repo("public", folder)
                repo.stage("zsh/notes.md", f"token: {NPM_TOKEN}")

                # Act
                passed = repo.pre_commit() or repo.commit_msg(f"Add the token {NPM_TOKEN}")

                # Assert
                self.assertFalse(passed)

    def test_the_hooks_find_their_files_with_a_cdpath_set(self) -> None:
        for folder in self.FOLDERS:
            with self.subTest(folder=folder):
                # Arrange
                repo = self.repo("public", folder)
                repo.stage("notes.md", "A plain line with nothing to catch.")
                (repo.root / "MSG").write_text(f"Add the token {NPM_TOKEN}\n")
                env = {**repo.env(), "CDPATH": ".:/tmp"}

                # Act: as git runs them, by their path from the top of the repo.
                runs = [subprocess.run([str(repo.hooks / name), *args], cwd=repo.root, env=env,
                                       capture_output=True).returncode
                        for name, args in (("pre-commit", []), ("commit-msg", ["MSG"]),
                                           ("leak-audit", ["--tree"]))]

                # Assert
                self.assertEqual(runs, [0, 1, 0])

    def test_git_runs_the_folders_hooks_through_a_link_at_the_top_of_the_repo(self) -> None:
        # Arrange
        repo = self.repo("public", "flight-deck")
        (repo.root / ".githooks").symlink_to("flight-deck/.githooks")
        repo.git("config", "core.hooksPath", ".githooks")

        # Act: the hooks' own files, then a token anywhere else.
        passed = []
        for path in ("flight-deck/.githooks/fixture.txt", "zsh/notes.md"):
            repo.stage(path, f"token: {NPM_TOKEN}")
            passed.append(subprocess.run(["git", "commit", "-q", "-m", f"Add {path}"], cwd=repo.root,
                                         env=repo.env(), capture_output=True).returncode == 0)

        # Assert
        self.assertEqual(passed, [True, False])

    def test_a_branch_from_before_the_folder_runs_its_own_hooks_at_the_same_path(self) -> None:
        # Arrange: the hooks at the top, then moved into a folder, with a link where they were.
        repo = self.repo("public")
        repo.git("add", ".githooks")
        repo.git("commit", "-q", "-m", "Before the folder")
        repo.git("branch", "before")
        (repo.root / "flight-deck").mkdir()
        repo.git("mv", ".githooks", "flight-deck/.githooks")
        (repo.root / ".githooks").symlink_to("flight-deck/.githooks")
        repo.git("add", ".githooks")
        repo.git("commit", "-q", "-m", "Move the hooks into the folder")
        repo.git("config", "core.hooksPath", ".githooks")
        old = repo.home / "old"
        repo.git("worktree", "add", "-q", str(old), "before")
        (old / "notes.md").write_text(f"token: {NPM_TOKEN}\n")
        subprocess.run(["git", "add", "notes.md"], cwd=old, env=repo.env(), check=True)

        # Act
        committed = subprocess.run(["git", "commit", "-q", "-m", "Add notes"], cwd=old, env=repo.env(),
                                   capture_output=True)

        # Assert
        self.assertNotEqual(committed.returncode, 0)

    def test_the_hooks_own_files_are_passed_over_and_a_copy_elsewhere_is_not(self) -> None:
        for folder in self.FOLDERS:
            for where, expected in ((folder, True), ("copy", False), ("elsewhere/.githooks", False)):
                with self.subTest(folder=folder, where=where):
                    # Arrange
                    repo = self.repo("public", folder)
                    if where != folder:
                        shutil.copytree(repo.root / repo.hooks, repo.root / where)
                    repo.git("add", "--", where or ".")

                    # Act
                    passed = repo.pre_commit()

                    # Assert
                    self.assertEqual(passed, expected)

    def test_the_audit_covers_its_own_repo_from_anywhere_and_reads_the_allowlist_beside_it(self) -> None:
        for folder in self.FOLDERS:
            for allowed in (True, False):
                with self.subTest(folder=folder, allowed=allowed):
                    # Arrange
                    repo = self.repo("public", folder)
                    repo.stage("zsh/notes.md", f"token: {NPM_TOKEN}")
                    repo.git("add", "--", str(repo.hooks))
                    repo.git("commit", "-q", "-m", "Add the notes")
                    if allowed:
                        blob = subprocess.run(["git", "rev-parse", "HEAD:zsh/notes.md"], cwd=repo.root,
                                              env=repo.env(), capture_output=True, text=True).stdout
                        with (repo.root / repo.hooks / "leak-audit-allow.txt").open("a") as allow:
                            allow.write(f"zsh/notes.md@{blob[:7]}\n")

                    # Act
                    passed = repo.hook("leak-audit", cwd=repo.home)

                    # Assert
                    self.assertEqual(passed, allowed)

    def test_the_audit_passes_over_the_hooks_own_files_and_not_a_copy_elsewhere(self) -> None:
        for folder in self.FOLDERS:
            for copy in ("", "elsewhere/.githooks"):
                for mode in ("--tree", "--history"):
                    with self.subTest(folder=folder, copy=copy, mode=mode):
                        # Arrange
                        repo = self.repo("public", folder)
                        if copy:
                            shutil.copytree(repo.root / repo.hooks, repo.root / copy)
                            # Blobs of their own, which history doesn't share with the hooks' files.
                            for file in (repo.root / copy).iterdir():
                                with file.open("a") as text:
                                    text.write("# a copy\n")
                        repo.git("add", "-A")
                        repo.git("commit", "-q", "-m", "Add the hooks")

                        # Act
                        passed = repo.hook("leak-audit", mode, cwd=repo.home)

                        # Assert
                        self.assertEqual(passed, not copy)

    def test_the_audit_passes_over_the_hooks_where_history_kept_them_before_they_moved(self) -> None:
        # Arrange
        repo = self.repo("public")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "Add the hooks")
        (repo.root / "flight-deck").mkdir()
        repo.git("mv", ".githooks", "flight-deck/.githooks")
        repo.hooks = Path("flight-deck", ".githooks")
        with (repo.root / repo.hooks / "leak-checks.sh").open("a") as checks:
            checks.write("# moved\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "Move the hooks")

        # Act
        passed = repo.hook("leak-audit", cwd=repo.home)

        # Assert
        self.assertTrue(passed)

    def test_a_push_runs_the_checks_in_the_platforms_folder_of_the_commit_pushed(self) -> None:
        for folder in self.FOLDERS:
            for dirty in (False, True):
                for status in (0, 1):
                    with self.subTest(folder=folder, dirty=dirty, status=status):
                        # Arrange
                        repo = self.repo("public", folder)
                        check = repo.root / folder / "bin" / "check"
                        check.parent.mkdir(parents=True)
                        check.write_text(f"#!/bin/sh\nexit {status}\n")
                        check.chmod(0o755)
                        repo.git("add", "-A")
                        repo.git("commit", "-q", "-m", "Add the checks")
                        repo.git("init", "-q", "--bare", str(repo.home / "remote.git"))
                        repo.git("remote", "add", "origin", str(repo.home / "remote.git"))
                        repo.git("config", "core.hooksPath", str(repo.hooks))
                        if dirty:
                            check.write_text("#!/bin/sh\nexit 0\n")

                        # Act
                        push = subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"],
                                              cwd=repo.root, env=repo.env(), capture_output=True)

                        # Assert
                        self.assertEqual(push.returncode == 0, status == 0)

    def test_a_push_of_a_commit_from_before_the_move_runs_the_checks_at_its_top(self) -> None:
        # Arrange
        repo = self.repo("public", "flight-deck")
        for place, status in (("", 1), ("flight-deck/", 0)):
            check = repo.root / place / "bin" / "check"
            check.parent.mkdir(parents=True, exist_ok=True)
            check.write_text(f"#!/bin/sh\nexit {status}\n")
            check.chmod(0o755)
            if not place:
                repo.git("add", "bin")
                repo.git("commit", "-q", "-m", "Before the move")
                repo.git("branch", "before")
                repo.git("rm", "-q", "-r", "--cached", "bin")
                shutil.rmtree(repo.root / "bin")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "After the move")
        repo.git("init", "-q", "--bare", str(repo.home / "remote.git"))
        repo.git("remote", "add", "origin", str(repo.home / "remote.git"))
        repo.git("config", "core.hooksPath", str(repo.hooks))

        # Act
        pushes = [subprocess.run(["git", "push", "-q", "origin", f"{ref}:refs/heads/{branch}"],
                                 cwd=repo.root, env=repo.env(), capture_output=True).returncode
                  for ref, branch in (("HEAD", "main"), ("before", "before"))]

        # Assert
        self.assertEqual([code == 0 for code in pushes], [True, False])

    def test_a_push_after_the_move_never_runs_a_check_left_at_the_top(self) -> None:
        # Arrange
        repo = self.repo("public", "flight-deck")
        for place, status in (("", 1), ("flight-deck/", 0)):
            check = repo.root / place / "bin" / "check"
            check.parent.mkdir(parents=True, exist_ok=True)
            check.write_text(f"#!/bin/sh\nexit {status}\n")
            check.chmod(0o755)
        repo.git("add", "bin", "flight-deck/.githooks")
        repo.git("commit", "-q", "-m", "The folder, before its checks are committed")
        repo.git("init", "-q", "--bare", str(repo.home / "remote.git"))
        repo.git("remote", "add", "origin", str(repo.home / "remote.git"))
        repo.git("config", "core.hooksPath", str(repo.hooks))

        # Act
        pushed = subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=repo.root,
                                env=repo.env(), capture_output=True, text=True)

        # Assert
        self.assertEqual(pushed.returncode, 0, pushed.stderr)


if __name__ == "__main__":
    unittest.main()
