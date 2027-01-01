#!/usr/bin/env python3
"""Tests for the merge freeze record and the hook that enforces it. Run: `python3 <this file>`."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Union
from unittest import mock

import freeze
import guard

FROZEN_MAIN = {"repos": "github/acme-org/*", "branches": ["main"], "reason": "release",
              "since": "2026-01-15T10:00:00+00:00"}
PR = "https://github.com/acme-org/web/pull/12"
HOLDING_ALL = {**FROZEN_MAIN, "holds": ["push", "ci", "rollout"]}
HOLDING_MAIN_PROD = {**HOLDING_ALL, "hold_branches": ["main", "prod"]}
RUN_5 = ("gh run view 5 -R acme-org/web --json event,headBranch --jq "
         + guard.PR_EVENT.format("headBranch"))
"""The lookup of run 5's branch, which prints it only for a PR's own CI."""


def sources(name: str) -> str:
    """The lookup of the local refs git may push for a source `name` given alone."""
    return (f"git for-each-ref --format=%(refname) %(symref) refs/{name} refs/tags/{name} "
            f"refs/heads/{name} refs/remotes/{name} refs/remotes/{name}/HEAD")


ON_FIX = {"git branch --show-current": "fix",
          "git config --default= --get branch.fix.remote": "origin",
          "git remote get-url --push --all origin": "git@github.com:acme-org/web.git",
          "git rev-parse --path-format=absolute --git-common-dir": "/repo/.git",
          "git for-each-ref --format=%(refname) refs/tags/fix": "",
          sources("fix"): "refs/heads/fix "}
"""Git's answers in a checkout of acme-org/web on branch `fix`, tracking origin, with no tag
`fix`, no legacy remote files, and `fix` a branch of its own rather than a symbolic ref."""
CLEARED_FIX = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:fix"]}]
"""A freeze holding pushes to acme-org/web, with its branch `fix` cleared."""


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


def scripted(outputs: dict[str, Union[str, Exception]]):
    """Fake the commands a lookup runs, answering each by its whole command line, or raising its
    answer when that's an error. A config read it isn't given answers unset, as git does under
    `--default`; any other command fails."""
    seen: list[str] = []

    def run(command: list[str], cwd: str, env: dict[str, str]) -> str:
        line = " ".join(command)
        seen.append(line)
        answer = outputs.get(line, "" if line.startswith("git config ") else None)
        if answer is None:
            raise RuntimeError("exit 1")
        if isinstance(answer, Exception):
            raise answer
        return answer + "\n"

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
                     "--reason", "release"])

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

    def test_a_comment_hides_nothing_after_it(self):
        for command in ("# merge the PR\ngh pr merge 5", "gh pr view 5 # look first\ngh pr merge 5",
                        "# don't wait \\\ngh pr merge 5", "ls; # \"now\n  gh pr merge 5",
                        "echo a#b && gh pr merge 5", "echo '# no' \"# no\" \\# no; gh pr merge 5"):
            with self.subTest(command):
                # Act
                calls = guard.merge_calls(command, "/repo")

                # Assert
                self.assertEqual([call.shown for call in calls], ["gh pr merge 5"])

    def test_a_merge_in_a_comment_isnt_one(self):
        for command in ("# gh pr merge 5\nls", "ls # then gh pr merge 5", "ls;#gh pr merge 5"):
            with self.subTest(command):
                # Act
                calls = guard.merge_calls(command, "/repo")

                # Assert
                self.assertEqual(calls, [])

    def test_a_merge_in_the_text_of_a_heredoc_isnt_one(self):
        for opening, closing in (("<<EOF", "EOF"), ("<<'END-NOTES'", "END-NOTES"), ('<<-"EOF"', "\tEOF"),
                                 ("<<\\EOF", "EOF"), ("<< END.md", "END.md")):
            with self.subTest(opening):
                # Arrange
                notes = f"cat > notes.md {opening}\n# Release\ngh pr merge 5\n{closing}\n"

                # Act
                calls = guard.merge_calls(f"{notes}gh pr merge 6", "/repo")

                # Assert
                self.assertEqual([call.shown for call in calls], ["gh pr merge 6"])

    def test_a_merge_under_a_time_limit_is_found(self):
        for limit in ("timeout 60", "timeout -k 5 -s INT 60", "gtimeout --signal=INT 1m"):
            with self.subTest(limit):
                # Act
                [call] = guard.merge_calls(f"{limit} gh pr merge 5", "/repo")

                # Assert
                self.assertEqual(call.shown, "gh pr merge 5")

    def test_redirection_isnt_read_as_the_pr(self):
        # Arrange
        command = "gh pr merge --squash 2>&1"

        # Act
        [call] = guard.merge_calls(command, "/repo")

        # Assert
        self.assertEqual(call.lookup, ["gh", "pr", "view", "--json", "url,baseRefName"])

    def test_a_lone_dash_is_the_pr_as_the_clis_read_it(self):
        # Arrange
        commands = ["gh pr merge - --squash", "glab mr merge - --squash"]

        # Act
        lookups = [guard.merge_calls(command, "/repo")[0].lookup for command in commands]

        # Assert
        self.assertEqual(lookups, [["gh", "pr", "view", "-", "--json", "url,baseRefName"],
                                   ["glab", "mr", "view", "-", "--output", "json"]])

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
        self.addCleanup(shutil.rmtree, folder)
        Path(folder, "merge.graphql").write_text("mutation($id:ID!){mergePullRequest(input:{})}")
        for sends in ("-F query=@merge.graphql", "-Fquery=@merge.graphql", "--field=query=@merge.graphql",
                      "-iFquery=@merge.graphql", "-iF query=@merge.graphql",
                      '--field "query=@merge.graphql"', "--input merge.graphql", "--input=merge.graphql",
                      f"--input {folder}/merge.graphql"):
            with self.subTest(sends):
                # Act
                [call] = guard.merge_calls(f"gh api graphql {sends} -f id=PR_1", folder)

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
        self.assertIn("release", reason)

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
        path = Path(tempfile.mkdtemp()) / "merge-freeze.json"
        undated = {k: v for k, v in FROZEN_MAIN.items() if k != "since"}
        path.write_text(json.dumps({"freezes": [undated]}), encoding="utf-8")

        # Act
        reason = guard.denial("gh pr merge 12", "/repo", lambda: freeze.load(path), runner({}))

        # Assert
        self.assertIn("can't be read", reason)

    def test_unparseable_merge_is_held(self):
        # Arrange
        command = "gh pr merge 12 -b 'unterminated"

        # Act
        reason = guard.denial(command, "/repo", lambda: [FROZEN_MAIN], runner({}))

        # Assert
        self.assertIn("couldn't tell which branch", reason)


class RepoIdentityTest(unittest.TestCase):
    def test_scp_like_remote(self):
        # Arrange
        remote = "git@github.com:Acme-Org/Web.git"

        # Act
        repo = freeze.repo_identity(remote)

        # Assert
        self.assertEqual(repo, "github/acme-org/web")

    def test_ssh_remote_with_a_port(self):
        # Arrange
        remote = "ssh://git@github.com:22/acme-org/web.git"

        # Act
        repo = freeze.repo_identity(remote)

        # Assert
        self.assertEqual(repo, "github/acme-org/web")

    def test_gitlab_nested_group_over_https(self):
        # Arrange
        remote = "https://gitlab.com/group/sub/project.git"

        # Act
        repo = freeze.repo_identity(remote)

        # Assert
        self.assertEqual(repo, "gitlab/group/sub/project")

    def test_local_path_is_refused(self):
        # Arrange
        remote = "/tmp/elsewhere.git"

        # Act / Assert
        with self.assertRaises(freeze.FreezeError):
            freeze.repo_identity(remote)


class HoldingTest(unittest.TestCase):
    def test_holds_a_push_to_a_frozen_repo(self):
        # Arrange
        freezes = [HOLDING_ALL]

        # Act
        held = freeze.holding(freezes, "push", "github/acme-org/web", ["fix"])

        # Assert
        self.assertIs(held, HOLDING_ALL)

    def test_lets_a_push_to_another_org_through(self):
        # Arrange
        freezes = [HOLDING_ALL]

        # Act
        held = freeze.holding(freezes, "push", "github/other/web", ["fix"])

        # Assert
        self.assertIsNone(held)

    def test_a_merge_freeze_alone_holds_no_push(self):
        # Arrange
        freezes = [FROZEN_MAIN]

        # Act
        held = freeze.holding(freezes, "push", "github/acme-org/web", ["fix"])

        # Assert
        self.assertIsNone(held)

    def test_a_cleared_branch_goes_through(self):
        # Arrange
        freezes = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:fix"]}]

        # Act
        held = freeze.holding(freezes, "push", "github/acme-org/web", ["fix"])

        # Assert
        self.assertIsNone(held)

    def test_a_push_writing_one_branch_not_cleared_is_held(self):
        # Arrange
        freezes = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:fix"]}]

        # Act
        held = freeze.holding(freezes, "push", "github/acme-org/web", ["fix", "other"])

        # Assert
        self.assertIs(held, freezes[0])

    def test_a_push_hold_holds_a_merge_into_any_branch(self):
        # Arrange
        freezes = [HOLDING_ALL]

        # Act
        held = freeze.holding_freeze(freezes, PR, "feature/base")

        # Assert
        self.assertIs(held, HOLDING_ALL)

    def test_clearing_a_branch_for_pushes_doesnt_clear_merges_into_it(self):
        # Arrange
        freezes = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:feature/base"]}]

        # Act
        held = freeze.holding_freeze(freezes, PR, "feature/base")

        # Assert
        self.assertIs(held, freezes[0])

    def test_a_scoped_ci_hold_lets_a_pr_branch_through(self):
        # Arrange
        freezes = [HOLDING_MAIN_PROD]

        # Act
        held = freeze.holding(freezes, "ci", "github/acme-org/web", ["fix"])

        # Assert
        self.assertIsNone(held)

    def test_a_scoped_ci_hold_holds_its_branch(self):
        # Arrange
        freezes = [HOLDING_MAIN_PROD]

        # Act
        held = freeze.holding(freezes, "ci", "github/acme-org/web", ["prod"])

        # Assert
        self.assertIs(held, HOLDING_MAIN_PROD)

    def test_a_scoped_hold_holds_what_it_cant_place(self):
        # Arrange
        freezes = [HOLDING_MAIN_PROD]

        # Act
        held = freeze.holding(freezes, "ci", "github/acme-org/web", None)

        # Assert
        self.assertIs(held, HOLDING_MAIN_PROD)

    def test_hold_branches_leave_a_push_hold_on_every_branch(self):
        # Arrange
        freezes = [HOLDING_MAIN_PROD]

        # Act
        merge = freeze.holding_freeze(freezes, PR, "feature/base")
        push = freeze.holding(freezes, "push", "github/acme-org/web", ["fix"])

        # Assert
        self.assertIs(merge, HOLDING_MAIN_PROD)
        self.assertIs(push, HOLDING_MAIN_PROD)
    def test_rollouts_are_held_whatever_the_repo(self):
        # Arrange
        freezes = [HOLDING_ALL]

        # Act
        held = freeze.holding(freezes, "rollout")

        # Assert
        self.assertIs(held, HOLDING_ALL)


class HoldsRecordTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "merge-freeze.json"
        self.real_file = freeze.FREEZE_FILE
        freeze.FREEZE_FILE = self.path

    def tearDown(self):
        freeze.FREEZE_FILE = self.real_file

    def test_set_with_holds_describes_them(self):
        # Arrange
        args = ["set", "--repos", "github/acme-org/*", "--branches", "main", "--reason", "incident",
                "--holds", "rollout,push"]

        # Act
        with redirect_stdout(io.StringIO()) as out:
            freeze.main(args)

        # Assert
        [kept] = freeze.load(self.path)
        self.assertEqual(kept["holds"], ["push", "rollout"])
        self.assertIn("also pushes to any branch; also ramp-ups", out.getvalue())

    def test_hold_branches_scope_the_description(self):
        # Arrange
        args = ["set", "--repos", "github/acme-org/*", "--branches", "main", "--reason", "incident",
                "--holds", "push,ci", "--hold-branches", "main,prod"]

        # Act
        with redirect_stdout(io.StringIO()) as out:
            freeze.main(args)

        # Assert
        self.assertIn("also pushes to any branch; also CI reruns on main, prod", out.getvalue())
    def test_hold_branches_without_a_ci_hold_is_refused(self):
        # Arrange
        args = ["set", "--repos", "github/acme-org/*", "--reason", "incident",
                "--holds", "push,rollout", "--hold-branches", "main"]

        # Act
        result = freeze.main(args)

        # Assert
        self.assertEqual(result, 1)
    def test_holds_check_skips_a_pr_branch_outside_the_scope(self):
        # Arrange
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "incident",
                     "--holds", "ci", "--hold-branches", "main,prod"])

        # Act
        result = freeze.main(["holds", PR, "fix"])

        # Assert
        self.assertEqual(result, 0)

    def test_an_unknown_hold_is_refused(self):
        # Arrange
        args = ["set", "--repos", "github/acme-org/*", "--reason", "incident", "--holds", "deploys"]

        # Act
        result = freeze.main(args)

        # Assert
        self.assertEqual(result, 1)
        self.assertFalse(self.path.exists())

    def test_holds_check_names_each_hold_on_the_branch(self):
        # Arrange
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "incident",
                     "--holds", "push,ci"])

        # Act
        with redirect_stdout(io.StringIO()) as out:
            result = freeze.main(["holds", PR, "fix"])

        # Assert
        self.assertEqual(result, 1)
        self.assertEqual([line.split(":")[0] for line in out.getvalue().splitlines()],
                         ["push", "ci"])

    def test_a_multiline_reason_prints_one_line_per_hold(self):
        # Arrange
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "incident\nci: later",
                     "--holds", "push"])

        # Act
        with redirect_stdout(io.StringIO()) as out:
            freeze.main(["holds", PR, "fix"])

        # Assert
        self.assertEqual(len(out.getvalue().splitlines()), 1)

    def test_a_cleared_branch_keeps_only_the_ci_hold(self):
        # Arrange
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "incident",
                     "--holds", "push,ci"])
        freeze.main(["allow-push", PR, "fix"])

        # Act
        with redirect_stdout(io.StringIO()) as out:
            result = freeze.main(["holds", PR, "fix"])

        # Assert
        self.assertEqual(result, 1)
        self.assertTrue(out.getvalue().startswith("ci:"))
        self.assertNotIn("push:", out.getvalue())

    def test_set_again_keeps_cleared_branches(self):
        # Arrange
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "1", "--holds", "push"])
        freeze.main(["allow-push", "github/acme-org/web", "fix"])

        # Act
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "2", "--holds", "push"])

        # Assert
        [kept] = freeze.load(self.path)
        self.assertEqual(kept["allow_pushes"], ["github/acme-org/web:fix"])

    def test_allow_push_takes_a_repo_url(self):
        # Arrange
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "x", "--holds", "push"])

        # Act
        freeze.main(["allow-push", "https://github.com/Acme-Org/web", "fix"])

        # Assert
        [kept] = freeze.load(self.path)
        self.assertEqual(kept["allow_pushes"], ["github/acme-org/web:fix"])

    def test_allow_push_without_a_push_hold_fails(self):
        # Arrange
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "merges only"])

        # Act
        result = freeze.main(["allow-push", "github/acme-org/web", "fix"])

        # Assert
        self.assertEqual(result, 1)

    def test_a_merge_freeze_alone_holds_nothing_on_the_branch(self):
        # Arrange
        freeze.main(["set", "--repos", "github/acme-org/*", "--reason", "merges only"])

        # Act
        result = freeze.main(["holds", PR, "fix"])

        # Assert
        self.assertEqual(result, 0)


class HoldCallsTest(unittest.TestCase):
    def test_git_push_after_global_options(self):
        # Arrange
        command = "git -C sub -c push.default=current push origin HEAD:refs/heads/fix"

        # Act
        [push] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(push.git, ("git", "-C", "sub", "-c", "push.default=current"))
        self.assertEqual((push.remote, push.refspecs), ("origin", ("HEAD:refs/heads/fix",)))

    def test_dry_run_and_other_git_commands_push_nothing(self):
        # Arrange
        command = "git push --dry-run origin fix && git log --format=push && git status"

        # Act
        calls = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_gh_run_rerun_names_its_repo(self):
        # Arrange
        command = "gh run rerun 5 --failed -R acme-org/web"

        # Act
        [call] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual((call.kind, call.url), ("ci", "https://github.com/acme-org/web"))

    def test_job_rerun_api(self):
        # Arrange
        command = "gh api -X POST repos/acme-org/web/actions/jobs/9/rerun"

        # Act
        [call] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual((call.kind, call.url), ("ci", "https://github.com/acme-org/web"))

    def test_reading_a_run_reruns_nothing(self):
        # Arrange
        command = "gh api repos/acme-org/web/actions/runs/9 && gh run view 9"

        # Act
        calls = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_update_branch_without_a_repo_looks_it_up(self):
        # Arrange
        command = "gh pr update-branch 12"

        # Act
        [call] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(call.kind, "push")
        self.assertIsNone(call.url)
        self.assertEqual(call.lookup[:3], ["gh", "repo", "view"])

    def test_syncing_the_local_clone_pushes_nothing(self):
        # Arrange
        command = "gh repo sync"

        # Act
        calls = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_push_inside_bash_c_and_eval_is_found(self):
        # Arrange
        command = "bash -lc 'cd sub && git push origin fix' && eval \"git push upstream main\""

        # Act
        pushes = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual([(p.cwd, p.remote) for p in pushes],
                         [("/repo/sub", "origin"), ("/repo", "upstream")])

    def test_update_branch_reads_the_repo_from_a_pr_url(self):
        # Arrange
        command = "gh pr update-branch https://github.com/acme-org/web/pull/12"

        # Act
        [call] = guard.hold_calls(command, "/elsewhere")

        # Assert
        self.assertEqual(call.url, "https://github.com/acme-org/web/pull/12")

    def test_graphql_commit_on_a_branch_is_a_push(self):
        # Arrange
        command = "gh api graphql -f query='mutation { createCommitOnBranch(input: $i) { id } }'"

        # Act
        [call] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual((call.kind, call.url, call.lookup), ("push", None, None))

    def test_a_line_continuation_joins_the_push(self):
        # Arrange
        command = "git \\\n  push origin main"

        # Act
        [push] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual((push.remote, push.refspecs), ("origin", ("main",)))

    def test_push_after_env_options_is_found(self):
        # Arrange
        command = "env -u GIT_DIR -- git push origin main"

        # Act
        [push] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(push.remote, "origin")

    def test_an_exported_repo_reaches_the_later_call(self):
        # Arrange
        command = "export GH_REPO=acme-org/web; gh workflow run deploy.yml --json"

        # Act
        [call] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(call.url, "https://github.com/acme-org/web")

    def test_bundled_dry_run_pushes_nothing(self):
        # Arrange
        command = "git push -nv origin fix"

        # Act
        calls = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_help_false_still_reruns(self):
        # Arrange
        command = "gh workflow run deploy.yml -R acme-org/web --help=false"

        # Act
        [call] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(call.kind, "ci")

    def test_variable_slug_in_an_endpoint_names_nothing(self):
        # Arrange
        command = 'gh api -X POST "repos/$slug/actions/runs/5/rerun"'

        # Act
        [call] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual((call.kind, call.url, call.lookup), ("ci", None, None))

    def test_partial_placeholder_names_nothing(self):
        # Arrange
        command = "gh api -X POST 'repos/acme-org/{repo}/actions/runs/5/rerun'"

        # Act
        [call] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual((call.url, call.lookup), (None, None))

    def test_absolute_api_url_names_its_repo(self):
        # Arrange
        command = "gh api -X POST https://api.github.com/repos/acme-org/web/merge-upstream"

        # Act
        [call] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual((call.kind, call.url), ("push", "https://github.com/acme-org/web"))

    def test_shell_options_before_c_still_run_the_script(self):
        # Arrange
        command = "bash -e -o pipefail -c 'git push origin main'"

        # Act
        [push] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(push.remote, "origin")

    def test_command_v_looks_names_up(self):
        # Arrange
        command = "command -v git push"

        # Act
        calls = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_no_dry_run_after_dry_run_pushes(self):
        # Arrange
        command = "git push --dry-run --no-dry-run origin main"

        # Act
        [push] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(push.remote, "origin")

    def test_an_abbreviated_no_dry_run_undoes_a_dry_run(self):
        # Arrange
        undone, dry = "git push --dry-run --no-dry origin main", "git push --dr origin main"

        # Act
        found = [guard.hold_calls(command, "/repo") for command in (undone, dry)]

        # Assert
        self.assertEqual([len(calls) for calls in found], [1, 0])

    def test_words_after_the_end_of_options_are_refspecs(self):
        # Arrange
        commands = ["git push origin -- -n", "git push --end-of-options origin -n"]

        # Act
        pushes = [guard.hold_calls(command, "/repo") for command in commands]

        # Assert
        self.assertEqual([[(p.remote, p.refspecs) for p in found] for found in pushes],
                         [[("origin", ("-n",))]] * 2)

    def test_recurse_submodules_takes_the_next_word(self):
        # Arrange
        command = "git push --recurse-submodules check origin fix"

        # Act
        [push] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual((push.remote, push.refspecs), ("origin", ("fix",)))

    def test_a_repo_named_like_a_route_isnt_one(self):
        # Arrange
        command = "gh api -X POST repos/acme-org/contents/issues -f title=x"

        # Act
        calls = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual(calls, [])

    def test_variable_repo_names_nothing(self):
        # Arrange
        command = 'gh workflow run deploy.yml -R "$REPO"'

        # Act
        [call] = guard.hold_calls(command, "/repo")

        # Assert
        self.assertEqual((call.url, call.lookup), (None, None))


class HoldDenialTest(unittest.TestCase):
    def test_denies_a_bare_push_to_a_frozen_repo(self):
        # Arrange
        run = scripted(ON_FIX)

        # Act
        reason = guard.denial("git push", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIn("would push to github/acme-org/web", reason)

    def test_lets_a_push_to_another_repo_through(self):
        # Arrange
        elsewhere = {"git remote get-url --push --all origin": "https://github.com/me/dotfiles"}
        run = scripted({**ON_FIX, **elsewhere})

        # Act
        reason = guard.denial("git push", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIsNone(reason)

    def test_lets_a_cleared_branch_through(self):
        # Arrange
        freezes = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:fix"]}]

        # Act
        reason = guard.denial("git push origin abc123:refs/heads/fix", "/repo", lambda: freezes,
                              scripted(ON_FIX))

        # Assert
        self.assertIsNone(reason)

    def test_pushing_every_branch_isnt_cleared_by_one(self):
        # Arrange
        freezes = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:fix"]}]

        # Act
        reason = guard.denial("git push --all origin", "/repo", lambda: freezes, scripted(ON_FIX))

        # Assert
        self.assertIn("would push to", reason)

    def test_any_push_url_of_the_remote_can_hold_it(self):
        # Arrange
        urls = "https://github.com/other/web.git\nhttps://github.com/acme-org/web.git"
        run = scripted({**ON_FIX, "git remote get-url --push --all origin": urls})

        # Act
        reason = guard.denial("git push origin fix", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIn("would push to github/acme-org/web", reason)

    def test_a_bare_push_goes_to_the_only_remote(self):
        # Arrange
        run = scripted({"git branch --show-current": "fix",
                        "git rev-parse --path-format=absolute --git-common-dir": "/repo/.git",
                        "git remote": "upstream",
                        "git remote get-url --push --all upstream": "https://github.com/other/web"})

        # Act
        reason = guard.denial("git push", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIsNone(reason)

    def test_configured_push_refspecs_arent_cleared_by_the_branch(self):
        # Arrange
        freezes = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:fix"]}]
        configured = {"git config --default= --get remote.origin.push":
                      "refs/heads/fix:refs/heads/main"}

        # Act
        reason = guard.denial("git push origin", "/repo", lambda: freezes,
                              scripted({**ON_FIX, **configured}))

        # Assert
        self.assertIn("would push to", reason)

    def test_following_tags_isnt_cleared_by_the_branch(self):
        # Arrange
        freezes = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:fix"]}]
        follows = {"git config --type=bool --default=false --get push.followTags": "true"}

        # Act
        reason = guard.denial("git push origin fix", "/repo", lambda: freezes,
                              scripted({**ON_FIX, **follows}))

        # Assert
        self.assertIn("would push to", reason)

    def test_a_variable_remote_url_is_held(self):
        # Arrange
        command = 'git push "https://github.com/$owner/web.git" main'

        # Act
        reason = guard.denial(command, "/repo", lambda: [HOLDING_ALL], scripted(ON_FIX))

        # Assert
        self.assertIn("couldn't tell which repo", reason)

    def test_an_upstream_of_another_name_isnt_cleared_by_the_branch(self):
        # Arrange
        freezes = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:fix"]}]
        upstream = {"git config --default= --get branch.fix.merge": "refs/heads/release"}
        run = scripted({**ON_FIX, **upstream})

        # Act
        reason = guard.denial("git push", "/repo", lambda: freezes, run)

        # Assert
        self.assertIn("would push to", reason)

    def test_config_that_widens_a_bare_push_isnt_cleared_by_the_branch(self):
        # Arrange
        matching = {"git config --default= --get push.default": "matching"}
        mirror = {"git config --type=bool --default=false --get remote.origin.mirror": "true"}

        # Act
        reasons = [guard.denial("git push origin", "/repo", lambda: CLEARED_FIX,
                                scripted({**ON_FIX, **config}))
                   for config in (matching, mirror)]

        # Assert
        self.assertTrue(all(r and "would push to" in r for r in reasons), reasons)

    def test_abbreviated_and_bundled_options_arent_cleared_by_the_branch(self):
        # Arrange
        other = "https://github.com/other/web"
        commands = ["git push --al origin", "git push --mir origin", "git push --fol origin fix",
                    f"git push --rep {other} origin main", f"git push -fo {other} origin main"]

        # Act
        reasons = [guard.denial(command, "/repo", lambda: CLEARED_FIX, scripted(ON_FIX))
                   for command in commands]

        # Assert
        self.assertTrue(all(r and "would push to github/acme-org/web" in r for r in reasons),
                        reasons)

    def test_config_that_maps_a_branch_elsewhere_isnt_cleared_by_it(self):
        # Arrange
        mapped = {"git config --default= --get remote.origin.push":
                  "refs/heads/fix:refs/heads/main"}
        upstream = {"git config --default= --get push.default": "upstream",
                    "git config --default= --get branch.fix.merge": "refs/heads/main"}

        # Act
        reasons = [guard.denial("git push origin fix", "/repo", lambda: CLEARED_FIX,
                                scripted({**ON_FIX, **config}))
                   for config in (mapped, upstream)]

        # Assert
        self.assertTrue(all(r and "would push to" in r for r in reasons), reasons)

    def test_a_branch_named_alone_keeps_its_name_by_default(self):
        # Arrange
        # `git checkout -b fix origin/main` tracks main
        from_main = {"git config --default= --get branch.fix.merge": "refs/heads/main"}

        # Act
        reason = guard.denial("git push origin fix", "/repo", lambda: CLEARED_FIX,
                              scripted({**ON_FIX, **from_main}))

        # Assert
        self.assertIsNone(reason)

    def test_a_destination_git_may_resolve_elsewhere_isnt_cleared(self):
        # Arrange
        freezes = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:fix",
                                                    "github/acme-org/web:heads/main"]}]
        commands = ["git push origin HEAD:heads/main",  # git writes refs/heads/main
                    "git push origin main:HEAD",  # a new branch called HEAD
                    "git push origin {fix,main}"]  # two refspecs, once the shell expands it

        # Act
        reasons = [guard.denial(command, "/repo", lambda: freezes, scripted(ON_FIX))
                   for command in commands]

        # Assert
        self.assertTrue(all(r and "would push to" in r for r in reasons), reasons)

    def test_a_tag_push_isnt_cleared_by_a_branch_of_its_name(self):
        # Arrange
        tag_fix = {"git for-each-ref --format=%(refname) refs/tags/fix": "refs/tags/fix"}
        tag_v1 = {"git for-each-ref --format=%(refname) refs/tags/fix refs/tags/v1": "refs/tags/v1"}
        pushes = [("git push origin fix", tag_fix), ("git push origin HEAD:fix", tag_fix),
                  ("git push origin v1:fix", tag_v1), ("git push origin refs/tags/v1:fix", {}),
                  ("git push origin tag fix", {})]

        # Act
        reasons = [guard.denial(command, "/repo", lambda: CLEARED_FIX, scripted({**ON_FIX, **tags}))
                   for command, tags in pushes]

        # Assert
        self.assertTrue(all(r and "would push to" in r for r in reasons), reasons)

    def test_a_tag_named_like_the_branch_doesnt_hide_its_remote(self):
        # Arrange
        frozen = "https://github.com/acme-org/web"
        run = scripted({"git symbolic-ref --short -q HEAD": "heads/main",  # with a tag `main` too
                        "git branch --show-current": "main",
                        "git rev-parse --path-format=absolute --git-common-dir": "/repo/.git",
                        "git config --default= --get branch.main.remote": "upstream",
                        "git remote": "origin\nupstream",
                        "git remote get-url --push --all origin": "https://github.com/me/web",
                        "git remote get-url --push --all upstream": frozen})

        # Act
        reason = guard.denial("git push", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIn("would push to github/acme-org/web", reason)

    def test_no_repo_sends_the_push_to_the_default_remote(self):
        # Arrange
        command = "git push --rep=https://github.com/other/web --no-rep"

        # Act
        reason = guard.denial(command, "/repo", lambda: [HOLDING_ALL], scripted(ON_FIX))

        # Assert
        self.assertIn("would push to github/acme-org/web", reason)

    def test_a_config_read_that_fails_isnt_taken_for_unset(self):
        # Arrange
        reads = ["--default= --get push.default",
                 "--type=bool --default=false --get push.followTags",
                 "--type=bool --default=false --get remote.origin.mirror"]
        runs = [scripted({**ON_FIX, f"git config {read}": RuntimeError("timed out")})
                for read in reads]

        # Act
        reasons = [guard.denial("git push origin fix", "/repo", lambda: CLEARED_FIX, run)
                   for run in runs]

        # Assert
        self.assertTrue(all(r and "would push to" in r for r in reasons), reasons)

    def test_a_failed_read_doesnt_send_the_push_to_another_remote(self):
        # Arrange
        two = {"git remote": "origin\nupstream",
               "git remote get-url --push --all origin": "https://github.com/me/web"}
        timeout = RuntimeError("timed out")
        failing = ["git config --default= --get branch.fix.remote", "git branch --show-current"]
        runs = [scripted({**ON_FIX, **two, line: timeout}) for line in failing]

        # Act
        reasons = [guard.denial("git push", "/repo", lambda: [HOLDING_ALL], run) for run in runs]

        # Assert
        self.assertTrue(all(r and "couldn't tell which repo" in r for r in reasons), reasons)

    def test_a_failed_head_read_leaves_a_push_elsewhere_alone(self):
        # Arrange
        run = scripted({"git branch --show-current": RuntimeError("timed out")})

        # Act
        reason = guard.denial("git push https://github.com/other/web main", "/repo",
                              lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIsNone(reason)

    def test_a_branch_that_is_a_symbolic_ref_isnt_cleared_by_its_name(self):
        # Arrange
        to_main = {sources("fix"): "refs/heads/fix refs/heads/main"}

        # Act
        reason = guard.denial("git push origin fix", "/repo", lambda: CLEARED_FIX,
                              scripted({**ON_FIX, **to_main}))

        # Assert
        self.assertIn("would push to", reason)

    def test_a_legacy_remote_file_isnt_cleared_by_the_branch(self):
        # Arrange
        reasons = []
        for layout in ("remotes", "branches"):
            with tempfile.TemporaryDirectory() as git_dir:
                Path(git_dir, layout).mkdir()
                Path(git_dir, layout, "origin").write_text("Push: refs/heads/fix:refs/heads/main\n")
                legacy = {"git rev-parse --path-format=absolute --git-common-dir": git_dir}

                # Act
                reasons.append(guard.denial("git push origin fix", "/repo", lambda: CLEARED_FIX,
                                            scripted({**ON_FIX, **legacy})))

        # Assert
        self.assertTrue(all(r and "would push to" in r for r in reasons), reasons)

    def test_a_url_shaped_name_of_a_configured_remote_is_its_name(self):
        # Arrange
        frozen = "git@github.com:acme-org/web.git"
        runs = [scripted({**ON_FIX, f"git config --default= --get remote.gitlab.com:x.{key}":
                          frozen, "git remote get-url --push --all gitlab.com:x": frozen})
                for key in ("url", "pushurl")]

        # Act
        reasons = [guard.denial("git push gitlab.com:x fix", "/repo", lambda: [HOLDING_ALL], run)
                   for run in runs]

        # Assert
        self.assertTrue(all(r and "would push to github/acme-org/web" in r for r in reasons),
                        reasons)

    def test_a_configured_remote_named_like_a_url_with_slashes_is_its_name(self):
        # Arrange
        name, frozen = "https://github.com/other/web", "git@github.com:acme-org/web.git"
        run = scripted({**ON_FIX, f"git config --default= --get remote.{name}.url": frozen,
                        f"git remote get-url --push --all {name}": frozen})

        # Act
        reason = guard.denial(f"git push {name} fix", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIn("would push to github/acme-org/web", reason)

    def test_a_push_mapping_of_whitespace_isnt_taken_for_unset(self):
        # Arrange
        # set after `refs/heads/fix:refs/heads/main`, a lone U+00A0 is the value `--get` reads
        nbsp = {"git config --default= --get remote.origin.push": " "}

        # Act
        reason = guard.denial("git push origin fix", "/repo", lambda: CLEARED_FIX,
                              scripted({**ON_FIX, **nbsp}))

        # Assert
        self.assertIn("would push to", reason)

    def test_a_push_remote_ending_in_a_space_is_read_whole(self):
        # Arrange
        frozen, mine = "https://github.com/acme-org/web", "https://github.com/me/web"
        run = scripted({**ON_FIX, "git config --default= --get remote.pushDefault": "publish ",
                        "git remote get-url --push --all publish ": frozen,
                        "git remote get-url --push --all publish": mine})

        # Act
        reason = guard.denial("git push", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIn("would push to github/acme-org/web", reason)

    def test_a_git_dir_ending_in_a_space_is_read_whole(self):
        # Arrange
        with tempfile.TemporaryDirectory() as tmp:
            git_dir = Path(tmp, "web.git ")  # as `git --git-dir='web.git ' push` gives it
            Path(git_dir, "remotes").mkdir(parents=True)
            Path(git_dir, "remotes", "origin").write_text("Push: refs/heads/fix:refs/heads/main\n")
            legacy = {"git rev-parse --path-format=absolute --git-common-dir": str(git_dir)}

            # Act
            reason = guard.denial("git push origin fix", "/repo", lambda: CLEARED_FIX,
                                  scripted({**ON_FIX, **legacy}))

        # Assert
        self.assertIn("would push to", reason)

    def test_an_unborn_branch_picks_the_remote_as_git_reads_it(self):
        # Arrange
        frozen, mine = "https://github.com/acme-org/web", "https://github.com/me/web"
        # HEAD is refs/heads/unborn, and rev-parse reads a refs/HEAD pointing to refs/heads/other
        run = scripted({"git branch --show-current": "unborn",
                        "git rev-parse --symbolic-full-name HEAD": "refs/heads/other",
                        "git config --default= --get branch.unborn.remote": "upstream",
                        "git config --default= --get branch.other.remote": "origin",
                        "git remote get-url --push --all upstream": frozen,
                        "git remote get-url --push --all origin": mine,
                        "git rev-parse --path-format=absolute --git-common-dir": "/repo/.git"})

        # Act
        reason = guard.denial("git push", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIn("would push to github/acme-org/web", reason)

    def test_a_source_git_matches_to_another_ref_isnt_cleared_by_its_name(self):
        # Arrange
        freezes = [{**HOLDING_ALL, "allow_pushes": ["github/acme-org/web:upstream/fix"]}]
        no_tag = {"git for-each-ref --format=%(refname) refs/tags/upstream/fix": ""}
        to_main = "refs/remotes/upstream/fix refs/heads/main"  # a symbolic ref, so git writes main
        itself = "refs/remotes/upstream/fix "  # git writes refs/remotes/upstream/fix, no branch
        runs = [scripted({**ON_FIX, **no_tag, sources("upstream/fix"): matched})
                for matched in (to_main, itself)]

        # Act
        reasons = [guard.denial("git push origin upstream/fix", "/repo", lambda: freezes, run)
                   for run in runs]

        # Assert
        self.assertTrue(all(r and "would push to" in r for r in reasons), reasons)

    def test_a_lone_dash_and_a_doubled_plus_are_refspecs_as_written(self):
        # Arrange
        dash = {"git for-each-ref --format=%(refname) refs/tags/-": "",
                sources("-"): "refs/heads/- "}
        plus = {"git for-each-ref --format=%(refname) refs/tags/+fix": "",
                sources("+fix"): "refs/heads/+fix "}
        pushes = [("git push origin -", dash), ("git push origin ++fix", plus)]  # `-`, `+fix`

        # Act
        reasons = [guard.denial(command, "/repo", lambda: CLEARED_FIX, scripted({**ON_FIX, **refs}))
                   for command, refs in pushes]

        # Assert
        self.assertTrue(all(r and "would push to" in r for r in reasons), reasons)

    def test_a_config_file_only_git_config_reads_isnt_cleared_by_the_branch(self):
        # Arrange
        # `git config` reads GIT_CONFIG in place of the repo's config, which can map fix elsewhere
        # for `git push`, which doesn't read it
        command = "GIT_CONFIG=/dev/null git push origin fix"

        # Act
        in_command = guard.denial(command, "/repo", lambda: CLEARED_FIX, scripted(ON_FIX))
        with mock.patch.dict(guard.os.environ, {"GIT_CONFIG": "/dev/null"}):
            in_hook = guard.denial("git push origin fix", "/repo", lambda: CLEARED_FIX,
                                   scripted(ON_FIX))

        # Assert
        self.assertTrue(all(r and "would push to" in r for r in (in_command, in_hook)),
                        (in_command, in_hook))

    def test_head_given_alone_isnt_cleared_by_the_branch_when_a_ref_or_config_moves_it(self):
        # Arrange
        no_ref = {sources("HEAD"): "", sources("@"): ""}
        mapped = {"git config --default= --get remote.origin.push":  # a ref named HEAD takes it
                  "refs/heads/HEAD:refs/heads/main"}
        named_head = {sources("HEAD"): "refs/heads/HEAD "}  # git pushes that branch, not fix
        pushes = [("git push origin HEAD", {**no_ref, **mapped}),
                  ("git push origin @", {**no_ref, **mapped}), ("git push origin HEAD", named_head)]

        # Act
        reasons = [guard.denial(command, "/repo", lambda: CLEARED_FIX, scripted({**ON_FIX, **refs}))
                   for command, refs in pushes]

        # Assert
        self.assertTrue(all(r and "would push to" in r for r in reasons), reasons)

    def test_head_given_alone_is_the_current_branch(self):
        # Arrange
        no_ref = {sources("HEAD"): "", sources("@"): ""}

        # Act
        reasons = [guard.denial(f"git push origin {word}", "/repo", lambda: CLEARED_FIX,
                                scripted({**ON_FIX, **no_ref}))
                   for word in ("HEAD", "@")]

        # Assert
        self.assertEqual(reasons, [None, None])

    def test_denies_a_push_whose_remote_cant_be_found(self):
        # Arrange
        run = scripted({})

        # Act
        reason = guard.denial("git push upstream fix", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIn("couldn't tell which repo", reason)

    def test_a_merge_freeze_alone_looks_up_no_push(self):
        # Arrange
        run = scripted(ON_FIX)

        # Act
        reason = guard.denial("git push", "/repo", lambda: [FROZEN_MAIN], run)

        # Assert
        self.assertIsNone(reason)
        self.assertEqual(run.seen, [])

    def test_denies_a_rerun_in_the_directorys_repo(self):
        # Arrange
        run = scripted({"gh repo view --json url --jq .url": "https://github.com/acme-org/web"})

        # Act
        reason = guard.denial("gh run rerun 5", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIn("would rerun CI in github/acme-org/web", reason)

    def test_lets_a_rerun_elsewhere_through(self):
        # Arrange
        command = "gh run rerun 5 -R other/web"

        # Act
        reason = guard.denial(command, "/repo", lambda: [HOLDING_ALL], scripted({}))

        # Assert
        self.assertIsNone(reason)

    def test_a_scoped_rerun_of_a_prs_ci_goes_through(self):
        # Arrange
        run = scripted({RUN_5: "fix"})

        # Act
        reason = guard.denial("gh run rerun 5 -R acme-org/web", "/repo",
                              lambda: [HOLDING_MAIN_PROD], run)

        # Assert
        self.assertIsNone(reason)
    def test_a_scoped_rerun_on_main_is_held(self):
        # Arrange
        run = scripted({RUN_5: "main"})

        # Act
        reason = guard.denial("gh run rerun 5 -R acme-org/web", "/repo",
                              lambda: [HOLDING_MAIN_PROD], run)

        # Assert
        self.assertIn("would rerun CI in github/acme-org/web", reason)
    def test_a_scoped_rerun_whose_branch_cant_be_found_is_held(self):
        # Arrange
        failing = scripted({})
        not_a_pr_run = scripted({RUN_5: ""})  # e.g. pull_request_target, which runs main

        # Act
        reasons = [guard.denial("gh run rerun 5 -R acme-org/web", "/repo",
                                lambda: [HOLDING_MAIN_PROD], run)
                   for run in (failing, not_a_pr_run)]

        # Assert
        self.assertTrue(all(r and "would rerun CI in" in r for r in reasons), reasons)

    def test_a_scoped_job_rerun_is_held_unlooked(self):
        # Arrange
        commands = ["gh run rerun 5 --job 9 -R acme-org/web",
                    "gh api -X POST repos/acme-org/web/actions/jobs/9/rerun"]
        run = scripted({})

        # Act
        reasons = [guard.denial(c, "/repo", lambda: [HOLDING_MAIN_PROD], run) for c in commands]

        # Assert
        self.assertTrue(all(r and "would rerun CI in" in r for r in reasons), reasons)
        self.assertEqual(run.seen, [])
    def test_an_api_rerun_looks_up_its_runs_branch(self):
        # Arrange
        lookup = ("gh api repos/acme-org/web/actions/runs/5 --jq "
                  + guard.PR_EVENT.format("head_branch"))
        run = scripted({lookup: "fix"})

        # Act
        reason = guard.denial("gh api -X POST repos/acme-org/web/actions/runs/5/rerun-failed-jobs",
                              "/repo", lambda: [HOLDING_MAIN_PROD], run)

        # Assert
        self.assertIsNone(reason)
        self.assertIn(lookup, run.seen)
    def test_a_dispatch_runs_on_the_ref_it_names(self):
        # Arrange
        with_ref = "gh workflow run deploy.yml -R acme-org/web --ref refs/heads/fix"
        without = "gh workflow run deploy.yml -R acme-org/web"

        # Act
        on_fix = guard.denial(with_ref, "/repo", lambda: [HOLDING_MAIN_PROD], scripted({}))
        on_default = guard.denial(without, "/repo", lambda: [HOLDING_MAIN_PROD], scripted({}))

        # Assert
        self.assertIsNone(on_fix)
        self.assertIn("would rerun CI in", on_default)
    def test_a_dispatch_on_a_ref_that_isnt_surely_a_branch_is_held(self):
        # Arrange
        refs = ["fix", "v1", "refs/tags/v1", "refs/heads/{branch}", "$REF"]
        commands = [f"gh workflow run deploy.yml -R acme-org/web --ref '{ref}'" for ref in refs]
        commands.append("gh workflow run deploy.yml -R acme-org/web -r refs/heads/fix --ref "
                        "refs/heads/main")  # the last one wins
        commands.append("gh workflow run deploy.yml -R acme-org/web --ref refs/heads/fix "
                        "-f checkout_ref=refs/heads/main")  # an input can pick another ref

        # Act
        reasons = [guard.denial(c, "/repo", lambda: [HOLDING_MAIN_PROD], scripted({}))
                   for c in commands]

        # Assert
        self.assertTrue(all(r and "would rerun CI in" in r for r in reasons), reasons)
    def test_an_api_dispatch_runs_on_its_ref_field(self):
        # Arrange
        endpoint = "repos/acme-org/web/actions/workflows/deploy.yml/dispatches"
        command = f"gh api -X POST {endpoint} -f ref=refs/heads/fix"

        # Act
        reason = guard.denial(command, "/repo", lambda: [HOLDING_MAIN_PROD], scripted({}))

        # Assert
        self.assertIsNone(reason)
    def test_an_api_dispatch_it_cant_place_is_held(self):
        # Arrange
        dispatch = "gh api -X POST repos/acme-org/web/actions/workflows/deploy.yml/dispatches"
        commands = [f"{dispatch} -F ref=@ref.txt", f"{dispatch} -f ref=fix",
                    f"{dispatch} --input body.json -f ref=refs/heads/fix",
                    f"{dispatch} -f ref=refs/heads/fix -f=ref=refs/heads/main",
                    f"{dispatch} -f ref=refs/heads/fix -f inputs[env]=production",
                    "gh api -X POST repos/acme-org/web/dispatches -f ref=refs/heads/fix"]

        # Act
        reasons = [guard.denial(c, "/repo", lambda: [HOLDING_MAIN_PROD], scripted({}))
                   for c in commands]

        # Assert
        self.assertTrue(all(r and "would rerun CI in" in r for r in reasons), reasons)
    def test_a_lookup_runs_this_machines_tools(self):
        # Arrange
        command = [sys.executable, "-c", "import os; print(os.environ['PATH'])"]

        # Act
        printed = guard.run_cli(command, "/", {"PATH": "/planted", "GH_HOST": "ghe.example"})

        # Assert
        self.assertNotIn("/planted", printed)
    def test_an_unscoped_rerun_looks_up_no_branch(self):
        # Arrange
        run = scripted({})

        # Act
        reason = guard.denial("gh run rerun 5 -R acme-org/web", "/repo", lambda: [HOLDING_ALL], run)

        # Assert
        self.assertIn("would rerun CI in", reason)
        self.assertEqual(run.seen, [])

    def test_unparseable_push_is_held(self):
        # Arrange
        command = "git push origin 'unterminated"

        # Act
        reason = guard.denial(command, "/repo", lambda: [HOLDING_ALL], scripted({}))

        # Assert
        self.assertIn("couldn't tell which repo", reason)


class RolloutDenialTest(unittest.TestCase):
    def test_denies_a_targeting_change(self):
        # Arrange
        tool = "mcp__launchdarkly__update-flag-targeting"

        # Act
        reason = guard.rollout_denial(tool, lambda: [HOLDING_ALL])

        # Assert
        self.assertIn("changes LaunchDarkly", reason)

    def test_grok_builds_names_are_read_like_claude_codes(self):
        # Arrange
        change, read = "LaunchDarkly__update-feature-flag", "LaunchDarkly__get-feature-flag"

        # Act
        reasons = [guard.rollout_denial(tool, lambda: [HOLDING_ALL]) for tool in (change, read)]

        # Assert
        self.assertIn("changes LaunchDarkly", reasons[0])
        self.assertIsNone(reasons[1])

    def test_lets_a_read_through(self):
        # Arrange
        tool = "mcp__plugin_launchdarkly_LaunchDarkly__get-flag-status-across-envs"

        # Act
        reason = guard.rollout_denial(tool, lambda: [HOLDING_ALL])

        # Assert
        self.assertIsNone(reason)

    def test_lets_a_change_through_without_a_rollout_hold(self):
        # Arrange
        tool = "mcp__launchdarkly__toggle-flag"

        # Act
        reason = guard.rollout_denial(tool, lambda: [FROZEN_MAIN])

        # Assert
        self.assertIsNone(reason)

    def test_an_unreadable_record_holds_a_change(self):
        # Arrange
        def unreadable():
            raise freeze.FreezeError("corrupt")

        # Act
        reason = guard.rollout_denial("mcp__launchdarkly__start-guarded-rollout", unreadable)

        # Assert
        self.assertIn("can't be read", reason)

    def test_the_hook_denies_it_from_the_payload(self):
        # Arrange
        path = Path(tempfile.mkdtemp()) / "merge-freeze.json"
        path.write_text(json.dumps({"freezes": [HOLDING_ALL]}), encoding="utf-8")
        payload = json.dumps({"tool_name": "mcp__launchdarkly__update-rollout", "tool_input": {}})

        # Act
        with mock.patch.object(freeze, "FREEZE_FILE", path), \
                mock.patch("sys.stdin", io.StringIO(payload)), \
                redirect_stdout(io.StringIO()) as out:
            guard.main()

        # Assert
        decision = json.loads(out.getvalue())["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")


class CrashDenialTest(unittest.TestCase):
    def test_a_push_goes_through_when_nothing_holds_pushes(self):
        # Arrange
        command = "git push"

        # Act
        reason = guard.crash_denial(command, RuntimeError("bug"), lambda: [FROZEN_MAIN])

        # Assert
        self.assertIsNone(reason)

    def test_a_push_is_held_when_the_record_cant_be_read_again(self):
        # Arrange
        def overflowing():
            raise RecursionError("nested too deep")

        # Act
        reason = guard.crash_denial("git push", RecursionError("nested"), overflowing)

        # Assert
        self.assertIn("guard failed", reason)

    def test_a_push_is_held_when_a_freeze_holds_pushes(self):
        # Arrange
        command = "git push"

        # Act
        reason = guard.crash_denial(command, RuntimeError("bug"), lambda: [HOLDING_ALL])

        # Assert
        self.assertIn("guard failed", reason)


class ShippedHookTest(unittest.TestCase):
    def test_the_guard_is_given_time_for_many_lookups(self):
        # Arrange
        settings = Path(__file__).resolve().parents[2] / "tools" / "claude" / "settings.stable.json"
        groups = json.loads(settings.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]

        # Act
        given = [hook.get("timeout", 0) for group in groups for hook in group["hooks"]
                 if "guard.py" in hook["command"]]

        # Assert
        self.assertEqual(len(given), 2)
        self.assertGreaterEqual(min(given), 10 * guard.LOOKUP_TIMEOUT)


class DialectTest(unittest.TestCase):
    """The hook reads and answers each harness in its own form."""

    def setUp(self) -> None:
        self.path = Path(tempfile.mkdtemp()) / "merge-freeze.json"
        self.path.write_text(json.dumps({"freezes": [HOLDING_ALL]}), encoding="utf-8")

    def call(self, payload: dict, dialect: str) -> tuple[int, dict]:
        """Run the hook on a payload, returning its exit code and the JSON it printed."""
        with mock.patch.object(freeze, "FREEZE_FILE", self.path), \
                mock.patch.object(guard, "run_cli", lambda *a: ""), \
                mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                redirect_stdout(io.StringIO()) as out:
            code = guard.main(["--dialect", dialect])
        return code, json.loads(out.getvalue() or "{}")

    def test_gemini_gets_a_deny_decision_for_its_shell_tool(self):
        # Arrange
        payload = {"tool_name": "run_shell_command", "tool_input": {"command": "git push"},
                   "cwd": "/repo"}

        # Act
        with mock.patch.object(guard, "push_target", lambda call, run: (["github/acme-org/web"], ["main"])):
            code, answer = self.call(payload, "gemini")

        # Assert
        self.assertEqual((code, answer.get("decision")), (0, "deny"))

    def test_cursors_hook_gets_a_deny_permission_and_the_reason(self):
        # Arrange
        payload = {"command": "git push", "cwd": "/repo"}

        # Act
        with mock.patch.object(guard, "push_target", lambda call, run: (["github/acme-org/web"], ["main"])):
            code, answer = self.call(payload, "cursor")

        # Assert
        self.assertEqual((code, answer.get("permission")), (0, "deny"))
        self.assertIn("Merge freeze", answer["agent_message"])

    def test_codex_argv_commands_are_read_as_one_line(self):
        # Arrange
        payload = {"tool_name": "shell", "tool_input": {"command": ["bash", "-lc", "git push"]},
                   "cwd": "/repo"}

        # Act
        with mock.patch.object(guard, "push_target", lambda call, run: (["github/acme-org/web"], ["main"])):
            code, answer = self.call(payload, "codex")

        # Assert
        self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_grok_builds_shell_tools_get_claude_codes_denial(self):
        for tool in ("run_terminal_command", "Shell"):
            with self.subTest(tool):
                # Arrange
                payload = {"tool_name": tool, "tool_input": {"command": "git push"}, "cwd": "/repo"}

                # Act
                with mock.patch.object(guard, "push_target",
                                       lambda call, run: (["github/acme-org/web"], ["main"])):
                    code, answer = self.call(payload, "claude")

                # Assert
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny")

    def merge_in_grok(self, **tool_input: str) -> tuple[dict, list[str]]:
        """Run the hook on a merge from Grok Build's `Shell`, in a session started in a repo no freeze
        covers, with the frozen one checked out in /frozen.

        @returns what it printed, and the folders it looked the PR up from."""
        looked_from = []

        def lookup(command: list[str], cwd: str, env: dict[str, str]) -> str:
            looked_from.append(cwd)
            repo = {"/free": "acme-org/other", "/frozen": "acme-org/web"}[cwd]
            return json.dumps({"url": f"https://github.com/{repo}/pull/5", "baseRefName": "main"})

        payload = {"tool_name": "Shell", "tool_input": tool_input, "cwd": "/free"}
        self.path.write_text(json.dumps({"freezes": [
            {"repos": "github/acme-org/web", "reason": "trial", "since": "2026-12-01T00:00:00+00:00"}]}),
            encoding="utf-8")
        with mock.patch.object(freeze, "FREEZE_FILE", self.path), \
                mock.patch.object(guard, "run_cli", lookup), \
                mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                redirect_stdout(io.StringIO()) as out:
            guard.main([])
        return json.loads(out.getvalue() or "{}").get("hookSpecificOutput", {}), looked_from

    def test_grok_builds_shell_is_judged_by_the_folder_the_call_names(self):
        # Arrange
        merge = {"command": "gh pr merge 5", "working_directory": "/frozen"}

        # Act
        answer, looked_from = self.merge_in_grok(**merge)

        # Assert
        self.assertEqual(looked_from, ["/frozen"])
        self.assertIn("held by the merge freeze", answer["permissionDecisionReason"])

    def test_a_merge_from_an_unknown_folder_is_held_and_says_how_to_name_it(self):
        # An earlier `cd` may have moved the shell, and the payload doesn't say. What the command
        # names isn't enough: a relative folder or file, or a GitLab project without its host.
        for command in ("gh pr merge 5", "cd app && gh pr merge 5", "gh pr merge 5 -R acme-org/other",
                        "cd /free && gh pr merge 5", "pushd /free && popd && gh pr merge 5",
                        "cd /free && gh api graphql --field=query=@merge.graphql",
                        "gh api graphql -F query=@/tmp/not-written-yet.graphql",
                        "glab api -X PUT projects/12/merge_requests/5/merge",
                        "gh api graphql -F query=@merge.graphql", "gh api --input merge.json graphql",
                        'gh api graphql -F query="@merge.graphql"',
                        "gh pr merge 5 'unterminated"):
            with self.subTest(command):
                # Arrange
                merge = {"command": command}

                # Act
                answer, looked_from = self.merge_in_grok(**merge)

                # Assert
                self.assertIn("working_directory", answer.get("permissionDecisionReason", ""))
                self.assertEqual(looked_from, [])

    def test_an_unknown_folder_holds_only_what_a_freeze_holds(self):
        for command in ("git push", "gh run rerun 7", "gh pr view 5",
                        "gh api graphql -f query='{viewer{login}}'",
                        "npx graphql-codegen --input schema.json",
                        "git commit -m 'graphql: read fields given as key=@file'"):
            with self.subTest(command):
                # Arrange: the freeze holds merges alone
                call = {"command": command}

                # Act
                answer, _ = self.merge_in_grok(**call)

                # Assert
                self.assertEqual(answer, {})

    def test_an_unknown_folder_holds_a_push_when_a_freeze_holds_pushes(self):
        # Arrange
        command = "git push https://github.com/acme-org/web HEAD:refs/heads/fix"

        # Act
        reason = guard.denial(command, None, lambda: [HOLDING_ALL], scripted({}))

        # Assert
        self.assertIn("working_directory", reason)

    def test_an_unknown_folder_holds_nothing_without_a_freeze(self):
        # Arrange
        command = "gh pr merge 5"

        # Act
        reason = guard.denial(command, None, lambda: [], scripted({}))

        # Assert
        self.assertIsNone(reason)

    def test_a_relative_folder_is_an_unknown_one(self):
        # Arrange: it's relative to a folder the payload doesn't say
        command = {"command": "gh pr merge 5"}
        for dialect, payload in (
                ("claude", {"tool_name": "Shell", "cwd": "/free",
                            "tool_input": {**command, "working_directory": "web"}}),
                ("cursor", {**command, "cwd": "web"})):
            with self.subTest(dialect):
                # Act
                folder = guard.shell_folder(payload, dialect)

                # Assert
                self.assertIsNone(folder)

    def test_a_merge_into_a_free_repo_goes_through_once_its_folder_is_named(self):
        # Arrange
        merge = {"command": "gh pr merge 5", "working_directory": "/free"}

        # Act
        answer, _ = self.merge_in_grok(**merge)

        # Assert
        self.assertEqual(answer, {})

    def test_cursors_hook_without_a_folder_is_an_unknown_folder(self):
        # Arrange
        payload = {"command": "gh pr merge 5", "cwd": ""}

        # Act
        folder = guard.shell_folder(payload, "cursor")

        # Assert
        self.assertIsNone(folder)

    def test_a_call_nothing_holds_prints_nothing(self):
        # Arrange
        payload = {"tool_name": "run_shell_command", "tool_input": {"command": "ls"}}

        # Act
        code, answer = self.call(payload, "gemini")

        # Assert
        self.assertEqual((code, answer), (0, {}))


class SharedRecordTest(unittest.TestCase):
    """A freeze carried between machines by a shared state backend (a bare repo here)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.remote = root / "remote.git"
        subprocess.run(["git", "init", "--quiet", "--bare", str(self.remote)], check=True)
        self.real_file = freeze.FREEZE_FILE
        self.machines = {name: root / name / "local" for name in ("a", "b")}
        self.on("a", "agree")

    def tearDown(self) -> None:
        freeze.FREEZE_FILE = self.real_file
        self.tmp.cleanup()

    def on(self, name: str, *argv: str, spec: Union[str, None] = None) -> tuple[int, str]:
        """Run freeze.py as machine `name`, returning its exit code and what it printed."""
        local = self.machines[name]
        env = {"AGENTS_LOCAL": str(local), "AGENTS_STATE": spec or f"git:{self.remote}#agents-state"}
        freeze.FREEZE_FILE = local / "state" / "merge-freeze.json"
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), redirect_stdout(out):
            code = (freeze.shared_state().main(["agree"]) if argv == ("agree",)
                    else freeze.main(list(argv)))
        return code, out.getvalue()

    def test_a_freeze_set_on_one_machine_holds_a_merge_on_the_other(self) -> None:
        # Arrange
        self.on("a", "set", "--repos", "github/acme-org/*", "--branches", "main", "--reason", "x")

        # Act
        held, _ = self.on("b", "check", PR, "main")
        self.on("a", "lift")
        cleared, _ = self.on("b", "check", PR, "main")

        # Assert
        self.assertEqual((held, cleared), (1, 0))

    def test_an_unreachable_backend_holds_the_merge(self) -> None:
        # Arrange
        missing = f"git:{Path(self.tmp.name) / 'missing.git'}#agents-state"

        # Act
        code, out = self.on("a", "check", PR, "main", spec=missing)

        # Assert
        self.assertEqual(code, 2)
        self.assertTrue(out.startswith("held: couldn't read the shared freeze record"))

    def test_a_freeze_the_backend_refuses_still_holds_here_and_says_so(self) -> None:
        # Arrange
        missing = f"git:{Path(self.tmp.name) / 'missing.git'}#agents-state"

        # Act
        code, out = self.on("a", "set", "--repos", "github/acme-org/*", "--reason", "x", spec=missing)

        # Assert
        self.assertEqual(code, 0)
        self.assertIn("NOT SHARED", out)
        self.assertTrue((self.machines["a"] / "state" / "merge-freeze.json").exists())

    def test_a_conflict_in_the_shared_state_holds_the_merge_for_the_user(self) -> None:
        # Arrange: b changed its copy of the record without sharing it, then a shared another change
        self.on("a", "set", "--repos", "github/acme-org/*", "--reason", "x")
        self.on("b", "list")
        record = self.machines["b"] / "state" / "merge-freeze.json"
        record.write_text(record.read_text().replace('"x"', '"changed on b"'))
        self.on("a", "set", "--repos", "github/acme-org/*", "--reason", "changed on a")

        # Act
        code, out = self.on("b", "check", PR, "main")

        # Assert
        self.assertEqual(code, 3)
        self.assertTrue(out.startswith("held: the shared state conflicts"), out)
        self.assertIn("state.py resolve", out)


if __name__ == "__main__":
    unittest.main()
