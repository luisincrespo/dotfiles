#!/usr/bin/env python3
"""Tests for checkout.py, the shared checkout's lock and sync. Run: `python3 <this file>`."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import checkout  # noqa: E402

IDENTITY = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True,
                          env={**os.environ, **IDENTITY}).stdout.strip()


class Repos(unittest.TestCase):
    """A remote with `main` and a `feature` branch off it, and a clone of it as the worktree."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"HOME": str(root / "home"), **IDENTITY})
        self.env.start()
        self.remote, self.seed, self.work = root / "remote.git", root / "seed", root / "work"
        subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(self.remote)], check=True)
        subprocess.run(["git", "clone", "--quiet", str(self.remote), str(self.seed)],
                       check=True, capture_output=True)
        self.commit(self.seed, "a.txt", "one\n")
        sh(self.seed, "push", "--quiet", "origin", "HEAD:main")
        sh(self.seed, "switch", "--quiet", "-c", "feature")
        self.commit(self.seed, "b.txt", "feature\n")
        sh(self.seed, "push", "--quiet", "origin", "feature")
        sh(self.seed, "switch", "--quiet", "main")
        subprocess.run(["git", "clone", "--quiet", "-b", "feature", str(self.remote), str(self.work)],
                       check=True, capture_output=True)

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def commit(self, repo: Path, name: str, text: str) -> None:
        (repo / name).write_text(text)
        sh(repo, "add", name)
        sh(repo, "commit", "--quiet", "-m", f"change {name}")


class LockTest(Repos):

    def test_the_lock_is_one_holders_until_that_holder_releases_it(self) -> None:
        # Arrange
        code, token = checkout.take(str(self.work), "fd-deliver:abc-1", None)

        # Act
        second, said = checkout.take(str(self.work), "fd-pr-babysit:12", 12)
        refused, _ = checkout.release(str(self.work), "fd-pr-babysit:12:beef")
        released, _ = checkout.release(str(self.work), token)
        third, _ = checkout.take(str(self.work), "fd-pr-babysit:12", 12)

        # Assert
        self.assertEqual((code, second, refused, released, third),
                         (0, checkout.HELD_ELSEWHERE, checkout.HELD_ELSEWHERE, 0, 0))
        self.assertIn(f"held by {token}", said)

    def test_a_token_passed_on_counts_as_holding_it(self) -> None:
        # Arrange
        _, token = checkout.take(str(self.work), "fd-deliver:abc-1", None)

        # Act
        mine, other = checkout.holds(str(self.work), token), checkout.holds(str(self.work), "x")

        # Assert
        self.assertEqual((mine, other), (True, False))

    def test_a_lock_held_long_says_its_session_may_have_died(self) -> None:
        # Arrange
        folder = checkout.lock_dir(str(self.work))
        folder.mkdir(parents=True)
        (folder / "owner.json").write_text(json.dumps(
            {"owner": "fd-pr-merge:12:ab", "pr": 12, "at": "2026-01-01T00:00:00+00:00"}))

        # Act
        code, said = checkout.take(str(self.work), "fd-deliver:abc-1", None)

        # Assert
        self.assertEqual(code, checkout.HELD_ELSEWHERE)
        self.assertIn("may have died", said)
        self.assertIn(f"checkout.py release {self.work} --token fd-pr-merge:12:ab", said)

    def test_a_taker_that_died_before_recording_itself_still_holds_it(self) -> None:
        # Arrange
        checkout.lock_dir(str(self.work)).mkdir(parents=True)

        # Act
        code, said = checkout.take(str(self.work), "fd-deliver:abc-1", None)

        # Assert
        self.assertEqual(code, checkout.HELD_ELSEWHERE)
        self.assertIn("held by unknown", said)


class CheckedOutTest(Repos):

    def test_the_branch_clean_and_no_merge_in_progress_counts(self) -> None:
        # Arrange
        branch = "feature"

        # Act
        code, _ = checkout.checked_out(str(self.work), branch, None, sync=False)

        # Assert
        self.assertEqual(code, 0)

    def test_another_branch_an_untracked_file_or_a_lock_held_elsewhere_doesnt(self) -> None:
        # Arrange
        other, _ = checkout.checked_out(str(self.work), "main", None, sync=False)
        (self.work / "new.txt").write_text("untracked")
        untracked, why = checkout.checked_out(str(self.work), "feature", None, sync=False)
        (self.work / "new.txt").unlink()
        checkout.take(str(self.work), "fd-deliver:abc-1", None)

        # Act
        unlocked, _ = checkout.checked_out(str(self.work), "feature", "fd-pr-babysit:12:ab", sync=False)

        # Assert
        self.assertEqual((other, untracked, unlocked), (1, 1, 1))
        self.assertIn("untracked", why)

    def test_sync_fast_forwards_to_a_newer_remote_head_and_says_it_moved(self) -> None:
        # Arrange
        sh(self.seed, "switch", "--quiet", "feature")
        self.commit(self.seed, "c.txt", "pushed elsewhere\n")
        sh(self.seed, "push", "--quiet", "origin", "feature")

        # Act
        code, said = checkout.checked_out(str(self.work), "feature", None, sync=True)

        # Assert
        self.assertEqual(code, 0)
        self.assertIn("moved from", said)
        self.assertTrue((self.work / "c.txt").exists())

    def test_sync_merges_when_local_and_remote_commits_diverge_without_conflict(self) -> None:
        # Arrange
        sh(self.seed, "switch", "--quiet", "feature")
        self.commit(self.seed, "c.txt", "pushed elsewhere\n")
        sh(self.seed, "push", "--quiet", "origin", "feature")
        self.commit(self.work, "d.txt", "local\n")
        local = sh(self.work, "rev-parse", "HEAD")

        # Act
        code, said = checkout.checked_out(str(self.work), "feature", None, sync=True)

        # Assert
        self.assertEqual(code, 0, said)
        parents = sh(self.work, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
        self.assertEqual(parents[0], local)
        self.assertTrue((self.work / "c.txt").exists())
        self.assertTrue((self.work / "d.txt").exists())

    def test_sync_leaves_a_conflict_between_local_and_remote_commits_for_the_user(self) -> None:
        # Arrange
        sh(self.seed, "switch", "--quiet", "feature")
        self.commit(self.seed, "b.txt", "remote\n")
        sh(self.seed, "push", "--quiet", "origin", "feature")
        self.commit(self.work, "b.txt", "local\n")

        # Act
        code, _ = checkout.checked_out(str(self.work), "feature", None, sync=True)

        # Assert
        self.assertEqual(code, 2)
        self.assertEqual(sh(self.work, "status", "--porcelain"), "")
        self.assertEqual((self.work / "b.txt").read_text(), "local\n")


class WhereItCantTellTest(Repos):

    def test_a_worktree_that_isnt_a_checkout_here_is_no_detached_head(self) -> None:
        # Arrange: the ledger's worktree, from another machine
        gone = str(Path(self.tmp.name) / "elsewhere")

        # Act
        code, said = checkout.checked_out(gone, "feature", None, sync=False)

        # Assert
        self.assertEqual(code, 2)
        self.assertIn("isn't a git checkout here", said)

    def test_a_branch_named_like_a_tag_still_counts(self) -> None:
        # Arrange
        sh(self.work, "tag", "feature")

        # Act
        code, said = checkout.checked_out(str(self.work), "feature", None, sync=False)

        # Assert
        self.assertEqual(code, 0, said)

    def test_a_branch_name_that_reads_as_an_option_is_refused(self) -> None:
        # Act
        results = [checkout.checked_out(str(self.work), "--upload-pack=x", None, sync=False),
                   checkout.sync_branch("--depth=1", "main", str(self.seed))]

        # Assert
        self.assertEqual([code for code, _ in results], [2, 2])

    def test_sync_without_the_lock_is_refused(self) -> None:
        # Act, Assert
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            checkout.main(["checked-out", str(self.work), "feature", "--sync"])


class SyncBranchTest(Repos):

    def test_a_single_branch_clone_fetches_the_base_too(self) -> None:
        # Arrange
        clone = Path(self.tmp.name) / "single"
        subprocess.run(["git", "clone", "--quiet", "--single-branch", "-b", "feature", str(self.remote),
                        str(clone)], check=True, capture_output=True)
        self.commit(self.seed, "a.txt", "two\n")
        sh(self.seed, "push", "--quiet", "origin", "main")

        # Act
        code, said = checkout.sync_branch("feature", "main", str(clone))

        # Assert
        self.assertEqual(code, 0, said)

    def test_it_never_pushes_to_the_default_branch(self) -> None:
        # Arrange: the arguments swapped
        before = sh(self.remote, "rev-parse", "main")

        # Act
        code, said = checkout.sync_branch("main", "feature", str(self.work))

        # Assert
        self.assertEqual(code, 2, said)
        self.assertEqual(sh(self.remote, "rev-parse", "main"), before)

    def test_a_push_the_remote_refuses_is_an_error_not_a_race(self) -> None:
        # Arrange: a rule on the remote, such as a commit-message check, refuses the merge commit
        self.commit(self.seed, "a.txt", "two\n")
        sh(self.seed, "push", "--quiet", "origin", "main")
        hook = self.remote / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\necho 'commit message rule' >&2\nexit 1\n")
        hook.chmod(0o755)

        # Act
        code, said = checkout.sync_branch("feature", "main", str(self.seed))

        # Assert
        self.assertEqual(code, 2, said)
        self.assertIn("refused", said)

    def test_a_branch_behind_its_base_gets_a_merge_pushed_with_both_parents(self) -> None:
        # Arrange
        self.commit(self.seed, "a.txt", "two\n")
        sh(self.seed, "push", "--quiet", "origin", "main")
        before = sh(self.seed, "rev-parse", "origin/feature")

        # Act
        code, said = checkout.sync_branch("feature", "main", str(self.seed))

        # Assert
        self.assertEqual(code, 0, said)
        head = sh(self.remote, "rev-parse", "feature")
        parents = sh(self.remote, "rev-list", "--parents", "-n", "1", head).split()[1:]
        self.assertEqual(parents[0], before)
        self.assertEqual(sh(self.remote, "show", f"{head}:a.txt"), "two")

    def test_a_branch_already_current_pushes_nothing(self) -> None:
        # Arrange
        before = sh(self.remote, "rev-parse", "feature")

        # Act
        code, said = checkout.sync_branch("feature", "main", str(self.seed))

        # Assert
        self.assertEqual(code, 0)
        self.assertIn("already current", said)
        self.assertEqual(sh(self.remote, "rev-parse", "feature"), before)

    def test_a_conflict_pushes_nothing_and_says_it_needs_the_checkout(self) -> None:
        # Arrange
        self.commit(self.seed, "b.txt", "main's version\n")
        sh(self.seed, "push", "--quiet", "origin", "main")
        before = sh(self.remote, "rev-parse", "feature")

        # Act
        code, said = checkout.sync_branch("feature", "main", str(self.seed))

        # Assert
        self.assertEqual(code, 1)
        self.assertIn("needs the checkout", said)
        self.assertEqual(sh(self.remote, "rev-parse", "feature"), before)

    def test_a_branch_too_far_behind_is_left_for_the_checkout(self) -> None:
        # Arrange
        self.commit(self.seed, "a.txt", "two\n")
        self.commit(self.seed, "a.txt", "three\n")
        sh(self.seed, "push", "--quiet", "origin", "main")
        before = sh(self.remote, "rev-parse", "feature")

        # Act
        code, said = checkout.sync_branch("feature", "main", str(self.seed), max_behind=1)

        # Assert
        self.assertEqual(code, 1)
        self.assertIn("2 commits behind", said)
        self.assertEqual(sh(self.remote, "rev-parse", "feature"), before)


if __name__ == "__main__":
    unittest.main()
