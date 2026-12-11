#!/usr/bin/env python3
"""Tests for pr_state.py, a PR's babysitting state. Run: `python3 <this file>`."""

import io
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
        with mock.patch("sys.stderr"):
            code = pr_state.main(["path", named])

        # Assert
        self.assertEqual(code, 2)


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


class SetTest(StateTestCase):

    def run_set(self, given: str) -> int:
        with mock.patch("sys.stdin", new=io.StringIO(given)), mock.patch("sys.stdout"), \
                mock.patch("sys.stderr"):
            return pr_state.main(["set", PR])

    def test_it_writes_only_the_fields_given_keeping_what_another_command_wrote_since(self) -> None:
        # Arrange: the cycle read the file, then a queue and a fingerprint were written
        pr_state.queue(self.path, "fix lint")
        pr_state.body_mark(self.path, "## Summary\nDoes a thing.\n")

        # Act
        code = self.run_set('{"addressed_thread_ids": ["t1"], "metadata_synced_head_sha": "abc"}')

        # Assert
        state = self.state()
        self.assertEqual(code, 0)
        self.assertEqual((state["addressed_thread_ids"], state["metadata_synced_head_sha"]), (["t1"], "abc"))
        self.assertEqual([item["what"] for item in state["needs_checkout"]], ["fix lint"])
        self.assertIsNotNone(state["managed_body_hash"])

    def test_it_refuses_fields_another_command_writes_or_the_file_lacks(self) -> None:
        # Arrange
        pr_state.queue(self.path, "fix lint")
        before = self.path.read_text()

        # Act
        codes = [self.run_set(given) for given in (
            '{"needs_checkout": []}', '{"managed_body_hash": null}', '{"addresed_thread_ids": []}',
            '["t1"]', "{}", "not json")]

        # Assert
        self.assertEqual(codes, [2] * 6)
        self.assertEqual(self.path.read_text(), before)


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



class BodyOursTest(StateTestCase):

    def test_the_description_the_skills_wrote_is_theirs_until_someone_edits_it(self) -> None:
        # Arrange
        written = "## Summary\nDoes a thing.\n"
        pr_state.body_mark(self.path, written)

        # Act
        unchanged = pr_state.body_ours(self.path, written + "\n<!-- pr:screenshots:start -->x<!-- pr:screenshots:end -->")
        edited = pr_state.body_ours(self.path, "## Summary\nDoes a thing, says a person.\n")

        # Assert
        self.assertEqual((unchanged[0], edited[0]), (0, 1))

    def test_a_fingerprint_from_before_the_script_carries_over_instead_of_reading_as_an_edit(self) -> None:
        # Arrange
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"metadata_synced_head_sha": "abc", "managed_body_hash": "4f1c9e"}))
        body = "## Summary\nDoes a thing.\n"

        # Act
        first = pr_state.body_ours(self.path, body)
        edited = pr_state.body_ours(self.path, "## Summary\nSomething else.\n")

        # Assert
        self.assertEqual(first[0], 0)
        self.assertEqual(self.state()["managed_body_hash"], pr_state.body_hash(body))
        self.assertEqual(edited[0], 1)

    def test_no_description_on_stdin_is_neither_an_edit_nor_recorded(self) -> None:
        # Arrange: reading it from the platform failed inside a pipe
        pr_state.body_mark(self.path, "## Summary\nDoes a thing.\n")
        before = self.state()["managed_body_hash"]

        # Act
        codes = []
        for command in ("body-ours", "body-mark"):
            with mock.patch("sys.stdin", new=__import__("io").StringIO("  \n")), mock.patch("sys.stderr"):
                codes.append(pr_state.main([command, PR]))

        # Assert
        self.assertEqual(codes, [2, 2])
        self.assertEqual(self.state()["managed_body_hash"], before)


if __name__ == "__main__":
    unittest.main()
