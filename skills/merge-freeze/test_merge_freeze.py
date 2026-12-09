#!/usr/bin/env python3
"""Tests for the merge freeze record and the hook that enforces it. Run: `python3 <this file>`."""

import json
import tempfile
import unittest
from pathlib import Path

import freeze
import guard

FROZEN_MAIN = {"repos": "github/acme-org/*", "branches": ["main"], "reason": "security review",
              "since": "2026-12-09T10:58:14-08:00"}
PR = "https://github.com/acme-org/web/pull/12"


def runner(outputs: dict[str, dict]):
    """Fake a forge CLI that answers each lookup by the PR selector it names."""
    seen: list[list[str]] = []

    def run(command: list[str], cwd: str, env: dict[str, str]) -> str:
        seen.append(command)
        key = next((arg for arg in command[3:4] if not arg.startswith("-")), "")
        if command[:2] == ["glab", "api"]:
            key = command[2]
        if key not in outputs:
            raise RuntimeError("no such PR")
        return json.dumps(outputs[key])

    run.seen = seen
    return run


class PrIdentityTest(unittest.TestCase):
    def test_github_subpage_reads_as_the_pr(self):
        # Arrange
        url = "https://github.com/acme-org/web/pull/12/files?w=1#top"

        # Act
        repo, canonical = freeze.pr_identity(url)

        # Assert
        self.assertEqual(repo, "github/acme-org/web")
        self.assertEqual(canonical, PR)

    def test_gitlab_nested_group(self):
        # Arrange
        url = "https://gitlab.com/group/sub/project/-/merge_requests/7"

        # Act
        repo, canonical = freeze.pr_identity(url)

        # Assert
        self.assertEqual(repo, "gitlab/group/sub/project")
        self.assertEqual(canonical, url)

    def test_other_url_is_refused(self):
        # Arrange
        url = "https://example.com/acme-org/web/issues/3"

        # Act / Assert
        with self.assertRaises(freeze.FreezeError):
            freeze.pr_identity(url)


class HoldingFreezeTest(unittest.TestCase):
    def test_holds_a_pr_into_a_frozen_branch(self):
        # Arrange
        freezes = [FROZEN_MAIN]

        # Act
        held = freeze.holding_freeze(freezes, PR, "main")

        # Assert
        self.assertIs(held, FROZEN_MAIN)

    def test_lets_another_branch_through(self):
        # Arrange
        freezes = [FROZEN_MAIN]

        # Act
        held = freeze.holding_freeze(freezes, PR, "feature/base")

        # Assert
        self.assertIsNone(held)

    def test_lets_another_org_through(self):
        # Arrange
        freezes = [FROZEN_MAIN]

        # Act
        held = freeze.holding_freeze(freezes, "https://github.com/other/web/pull/1", "main")

        # Assert
        self.assertIsNone(held)

    def test_no_branches_freezes_every_branch(self):
        # Arrange
        freezes = [{**FROZEN_MAIN, "branches": None}]

        # Act
        held = freeze.holding_freeze(freezes, PR, "release-1")

        # Assert
        self.assertIsNotNone(held)

    def test_a_cleared_pr_goes_through(self):
        # Arrange
        freezes = [{**FROZEN_MAIN, "allow": [PR]}]

        # Act
        held = freeze.holding_freeze(freezes, PR + "/files", "main")

        # Assert
        self.assertIsNone(held)


    def test_repo_case_doesnt_matter(self):
        # Arrange
        freezes = [{**FROZEN_MAIN, "repos": "github/Acme-Org/*"}]

        # Act
        held = freeze.holding_freeze(freezes, "https://github.com/ACME-ORG/Web/pull/12", "main")

        # Assert
        self.assertIsNotNone(held)


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "merge-freeze.json"
        self.real_file = freeze.FREEZE_FILE

    def tearDown(self):
        freeze.FREEZE_FILE = self.real_file

    def test_set_then_check_then_lift(self):
        # Arrange
        freeze.FREEZE_FILE = self.path
        freeze.main(["set", "--repos", "github/acme-org/*", "--branches", "main",
                     "--reason", "security review"])

        # Act
        held = freeze.main(["check", PR, "main"])
        freeze.main(["lift"])
        cleared = freeze.main(["check", PR, "main"])

        # Assert
        self.assertEqual(held, 1)
        self.assertEqual(cleared, 0)
        self.assertFalse(self.path.exists())

    def test_set_again_keeps_cleared_prs(self):
        # Arrange
        freeze.FREEZE_FILE = self.path
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "first"])
        freeze.main(["allow", PR])

        # Act
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "second"])

        # Assert
        [kept] = freeze.load(self.path)
        self.assertEqual(kept["reason"], "second")
        self.assertEqual(kept["allow"], [PR])

    def test_unreadable_record_holds(self):
        # Arrange
        freeze.FREEZE_FILE = self.path
        self.path.write_text("{not json", encoding="utf-8")

        # Act
        result = freeze.main(["check", PR, "main"])

        # Assert
        self.assertEqual(result, 2)

    def test_branches_as_text_is_unreadable(self):
        # Arrange
        freeze.FREEZE_FILE = self.path
        self.path.write_text(json.dumps({"freezes": [{**FROZEN_MAIN, "branches": "main"}]}))

        # Act
        result = freeze.main(["check", PR, "main"])

        # Assert
        self.assertEqual(result, 2)

    def test_allow_outside_any_freeze_fails(self):
        # Arrange
        freeze.FREEZE_FILE = self.path
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "x"])

        # Act
        result = freeze.main(["allow", "https://github.com/other/web/pull/1"])

        # Assert
        self.assertEqual(result, 1)


class MergeCallsTest(unittest.TestCase):
    def test_finds_gh_pr_merge_after_cd(self):
        # Arrange
        command = "cd /repo && gh pr merge 12 --squash --match-head-commit abc 2>&1 | tail -3"

        # Act
        [call] = guard.merge_calls(command, "/elsewhere")

        # Assert
        self.assertEqual(call.cwd, "/repo")
        self.assertEqual(call.lookup, ["gh", "pr", "view", "12", "--json", "url,baseRefName"])

    def test_redirection_isnt_read_as_the_pr(self):
        # Arrange
        command = "gh pr merge --squash 2>&1"

        # Act
        [call] = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(call.lookup, ["gh", "pr", "view", "--json", "url,baseRefName"])

    def test_disabling_auto_merge_isnt_a_merge(self):
        # Arrange
        command = "gh pr merge 12 --disable-auto"

        # Act
        calls = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_repo_option_and_env_carry_to_the_lookup(self):
        # Arrange
        command = "GH_PROMPT_DISABLED=1 gh pr merge 12 -R acme-org/web --auto"

        # Act
        [call] = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(call.lookup[3:6], ["12", "-R", "acme-org/web"])
        self.assertEqual(call.env, {"GH_PROMPT_DISABLED": "1"})

    def test_merge_api_put(self):
        # Arrange
        command = 'gh api -X PUT "repos/acme-org/web/pulls/12/merge-async" -f merge_method=squash'

        # Act
        [call] = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(call.lookup[3:6], ["12", "-R", "acme-org/web"])

    def test_reading_a_pr_isnt_a_merge(self):
        # Arrange
        command = "gh api repos/acme-org/web/pulls/12/merge && gh pr view 12"

        # Act
        calls = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_heredoc_text_isnt_a_command(self):
        # Arrange
        command = "git commit -q -F - <<'EOF'\nsubject\n\ngh pr merge 12 --squash\nEOF\ngit log -1"

        # Act
        calls = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_glab_merge_and_api(self):
        # Arrange
        command = ("glab mr merge 7 --yes --sha abc; "
                   "glab api -X PUT projects/42/merge_requests/8/merge")

        # Act
        first, second = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(first.lookup, ["glab", "mr", "view", "7", "--output", "json"])
        self.assertEqual(second.lookup, ["glab", "api", "projects/42/merge_requests/8"])

    def test_cancelling_gitlab_auto_merge_isnt_a_merge(self):
        # Arrange
        command = "glab api -X POST projects/42/merge_requests/8/cancel_merge_when_pipeline_succeeds"

        # Act
        calls = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_graphql_merge_names_no_pr(self):
        # Arrange
        command = "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'"

        # Act
        [call] = guard.merge_calls(command, "/repo")

        # Assert
        self.assertIsNone(call.lookup)


    def test_merge_inside_if_is_found(self):
        # Arrange
        command = "if gh pr merge 12 --squash; then echo merged; fi"

        # Act
        calls = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(len(calls), 1)

    def test_cd_in_a_subshell_doesnt_move_later_merges(self):
        # Arrange
        command = "(cd /unfrozen); gh pr merge 12"

        # Act
        [call] = guard.merge_calls(command, "/frozen")

        # Assert
        self.assertEqual(call.cwd, "/frozen")

    def test_disable_auto_false_is_still_a_merge(self):
        # Arrange
        command = "gh pr merge 12 --squash --disable-auto=false"

        # Act
        calls = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(len(calls), 1)

    def test_help_isnt_a_merge(self):
        # Arrange
        command = "gh pr merge --help && glab mr merge -h"

        # Act
        calls = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_variable_in_merge_endpoint_names_no_pr(self):
        # Arrange
        command = 'pr=12; gh api -X PUT "repos/acme-org/web/pulls/$pr/merge"'

        # Act
        [call] = guard.merge_calls(command, "/repo")

        # Assert
        self.assertIsNone(call.lookup)

    def test_api_hostname_carries_to_the_lookup(self):
        # Arrange
        command = "gh api --hostname git.example.com -X PUT repos/acme-org/web/pulls/12/merge"

        # Act
        [call] = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(call.env, {"GH_HOST": "git.example.com"})

    def test_graphql_mutation_in_a_heredoc_is_found(self):
        # Arrange
        command = ("gh api graphql --input - <<'EOF'\n"
                   '{"query": "mutation { mergePullRequest(input: {}) { clientMutationId } }"}\n'
                   "EOF")

        # Act
        [call] = guard.merge_calls(command, "/repo")

        # Assert
        self.assertIsNone(call.lookup)

    def test_graphql_mutation_in_a_file_is_found(self):
        # Arrange
        folder = tempfile.mkdtemp()
        Path(folder, "merge.graphql").write_text("mutation($id:ID!){mergePullRequest(input:{})}")
        command = "gh api graphql -F query=@merge.graphql -f id=PR_1"

        # Act
        [call] = guard.merge_calls(command, folder)

        # Assert
        self.assertIsNone(call.lookup)

    def test_graphql_read_isnt_a_merge(self):
        # Arrange
        command = "gh api graphql -f query='query { viewer { login } }'"

        # Act
        calls = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])


    def test_variable_repo_slug_names_no_pr(self):
        # Arrange
        command = 'gh api -X PUT "repos/$slug/pulls/42/merge"'

        # Act
        [call] = guard.merge_calls(command, "/repo")

        # Assert
        self.assertIsNone(call.lookup)


class DenialTest(unittest.TestCase):
    def test_denies_a_held_merge(self):
        # Arrange
        run = runner({"12": {"url": PR, "baseRefName": "main"}})

        # Act
        reason = guard.denial("gh pr merge 12 --squash", "/repo", lambda: [FROZEN_MAIN], run)

        # Assert
        self.assertIn("security review", reason)

    def test_lets_a_merge_into_another_branch_through(self):
        # Arrange
        run = runner({"12": {"url": PR, "baseRefName": "feature/base"}})

        # Act
        reason = guard.denial("gh pr merge 12 --squash", "/repo", lambda: [FROZEN_MAIN], run)

        # Assert
        self.assertIsNone(reason)

    def test_denies_when_the_target_cant_be_found(self):
        # Arrange
        run = runner({})

        # Act
        reason = guard.denial("gh pr merge 99", "/repo", lambda: [FROZEN_MAIN], run)

        # Assert
        self.assertIn("couldn't tell which branch", reason)

    def test_no_freeze_looks_nothing_up(self):
        # Arrange
        run = runner({})

        # Act
        reason = guard.denial("gh pr merge 12", "/repo", lambda: [], run)

        # Assert
        self.assertIsNone(reason)
        self.assertEqual(run.seen, [])

    def test_a_command_that_merges_nothing_reads_no_record(self):
        # Arrange
        def unreadable():
            raise freeze.FreezeError("corrupt")

        # Act
        reason = guard.denial("git status && ls", "/repo", unreadable, runner({}))

        # Assert
        self.assertIsNone(reason)

    def test_a_record_without_since_holds_merges(self):
        # Arrange
        def unreadable():
            raise freeze.FreezeError("not a freeze record")

        # Act
        reason = guard.denial("gh pr merge 12", "/repo", unreadable, runner({}))

        # Assert
        self.assertIn("can't be read", reason)

    def test_unparseable_merge_is_held(self):
        # Arrange
        command = "gh pr merge 12 -b 'unterminated"

        # Act
        reason = guard.denial(command, "/repo", lambda: [FROZEN_MAIN], runner({}))

        # Assert
        self.assertIn("couldn't tell which branch", reason)


if __name__ == "__main__":
    unittest.main()
