#!/usr/bin/env python3
"""Tests for pr_state.py, a PR's babysitting state. Run: `python3 <this file>`."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pr_state  # noqa: E402

PR = "github:acme/web#12"


class StateTestCase(unittest.TestCase):
    """A home of its own, so state files land in a temporary folder."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"HOME": self.tmp.name})
        self.env.start()
        self.path = pr_state.state_path(PR)

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def state(self) -> dict:
        return json.loads(self.path.read_text())


class PathTest(StateTestCase):

    def test_a_pr_names_its_file_with_the_repos_slashes_as_dashes(self) -> None:
        # Arrange
        expected = Path(self.tmp.name) / ".claude/cache/deliver/pr-gitlab-group-sub-app-7.json"

        # Act
        path = pr_state.state_path("gitlab:group/sub/app!7")

        # Assert
        self.assertEqual(path, expected)

    def test_a_pr_named_another_way_is_refused(self) -> None:
        # Arrange
        named = "acme/web#12"

        # Act
        code = pr_state.main(["path", named])

        # Assert
        self.assertEqual(code, 1)


class InitTest(StateTestCase):

    def test_an_older_file_gains_the_fields_it_lacks_and_keeps_its_own(self) -> None:
        # Arrange
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"addressed_thread_ids": ["t1"], "needs_checkout": []}))

        # Act
        pr_state.main(["init", PR])

        # Assert
        state = self.state()
        self.assertEqual(state["addressed_thread_ids"], ["t1"])
        self.assertIsNone(state["head_seen_at"])
        self.assertIsNone(state["re_reviewed_head"])
        self.assertEqual(set(state), set(pr_state.DEFAULTS))


class QueueTest(StateTestCase):

    def test_work_is_queued_once_creating_the_file_and_taken_off_when_done(self) -> None:
        # Arrange
        what = "fix lint"

        # Act
        first = pr_state.queue(self.path, what)
        again = pr_state.queue(self.path, what)
        queued = self.state()["needs_checkout"]
        finished = pr_state.done(self.path, what)

        # Assert
        self.assertEqual((first, again), ("queued: fix lint", "already queued: fix lint"))
        self.assertEqual([item["what"] for item in queued], [what])
        self.assertEqual(finished, "done: fix lint")
        self.assertEqual(self.state()["needs_checkout"], [])


class BodyHashTest(unittest.TestCase):

    def test_screenshots_line_endings_and_trailing_space_dont_change_it(self) -> None:
        # Arrange
        plain = "## Summary\nDoes a thing.\n"
        edited_by_platform = ("## Summary  \r\nDoes a thing.\r\n\r\n<!-- pr:screenshots:start -->\n"
                              "![a](x.png)\n<!-- pr:screenshots:end -->\n")

        # Act
        hashes = {pr_state.body_hash(plain), pr_state.body_hash(edited_by_platform)}

        # Assert
        self.assertEqual(len(hashes), 1)

    def test_an_edit_to_the_prose_changes_it(self) -> None:
        # Arrange
        before, after = "## Summary\nDoes a thing.\n", "## Summary\nDoes two things.\n"

        # Act
        hashes = {pr_state.body_hash(before), pr_state.body_hash(after)}

        # Assert
        self.assertEqual(len(hashes), 2)


if __name__ == "__main__":
    unittest.main()
