#!/usr/bin/env python3
"""Tests for the usage report. Run: `python3 <this file>`."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import codex_logs  # noqa: E402
import report  # noqa: E402
import transcripts  # noqa: E402
from codex_logs import CODEX  # noqa: E402
from prices import Prices  # noqa: E402
from transcripts import CLAUDE_CODE  # noqa: E402
from trials import PassEvidence, Review, ReviewCost  # noqa: E402

NOW = datetime(2026, 12, 25, tzinfo=timezone.utc)
SINCE = NOW - timedelta(days=7)
RATES = {"input": 1, "cache_write_5m": 1, "cache_write_1h": 1, "cache_read": 1, "output": 1}
PRICES = Prices(date(2026, 12, 25), {"model-a": RATES, "model-b": RATES})


class ReviewPassesTest(unittest.TestCase):
    def test_a_renamed_pass_counts_its_runs_from_before_under_its_new_name(self) -> None:
        # Arrange
        until = datetime(2026, 12, 15, tzinfo=timezone.utc)
        passes = [{"passes": {"design": {"applied": True, "raised": 2, "kept": 1}}},
                  {"passes": {"architecture": {"applied": True, "raised": 1, "kept": 0},
                              "docs": {"applied": True, "raised": 0, "kept": 0}}}]

        # Act
        text = report.render(since=until - timedelta(days=7), until=until, only="", activity={},
                             runs=[], passes=passes, edits={}, ours={}, spending={},
                             prices=Prices())

        # Assert
        self.assertIn("| architecture | 2 | 3 | 1 |", text)
        self.assertIn("| written-docs | 1 | 0 | 0 |", text)
        self.assertNotIn("| design |", text)
        self.assertNotIn("| docs |", text)


class RunLogTest(unittest.TestCase):
    def test_misses_of_a_renamed_pass_count_together_across_the_rename(self) -> None:
        # Arrange
        until = datetime(2026, 12, 15, tzinfo=timezone.utc)
        at = until - timedelta(days=1)
        runs = [{"_at": at, "skill": "fd-self-review",
                 "misses": [{"by": "user", "should_have": f"fd-self-review/passes/{name}.md"}]}
                for name in ("design", "architecture")]

        # Act
        text = report.render(since=until - timedelta(days=7), until=until, only="", activity={},
                             runs=runs, passes=[], edits={}, ours={}, spending={},
                             prices=Prices())

        # Assert
        self.assertIn("`fd-self-review/passes/architecture.md` missed 2 times", text)

    def test_misses_of_a_shared_file_count_together_across_its_move(self) -> None:
        # Arrange
        until = datetime(2026, 12, 25, tzinfo=timezone.utc)
        at = until - timedelta(days=1)
        runs = [{"_at": at, "skill": "fd-deliver", "misses": [{"by": "user", "should_have": name}]}
                for name in ("fd-deliver/refs/ledger.md", "fd-refs/ledger.md")]

        # Act
        text = report.render(since=until - timedelta(days=7), until=until, only="", activity={},
                             runs=runs, passes=[], edits={}, ours={}, spending={},
                             prices=Prices())

        # Assert
        self.assertIn("`fd-refs/ledger.md` missed 2 times", text)


class TranscriptsTest(unittest.TestCase):
    """Tests that write transcripts to disk and report on them."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.projects = Path(folder.name)
        patched = mock.patch.object(transcripts, "PROJECTS_DIR", self.projects)
        patched.start()
        self.addCleanup(patched.stop)

    def session(self, name: str, *responses: dict) -> None:
        """Write a session's own transcript."""
        self.write(self.projects / "repo" / f"{name}.jsonl", responses)

    def subagent(self, name: str, *responses: dict, prompt: object = "Look around.",
                 kind: str = "general-purpose", description: str = "") -> None:
        """Write a subagent's transcript, and what the harness keeps about how it was started."""
        folder = self.projects / "repo" / "session" / "subagents"
        asked = {"type": "user", "message": {"role": "user", "content": prompt}}
        self.write(folder / f"agent-{name}.jsonl", [asked, *responses])
        (folder / f"agent-{name}.meta.json").write_text(
            json.dumps({"agentType": kind, "description": description}))

    @staticmethod
    def write(path: Path, records: list) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{json.dumps(record)}\n" for record in records))

    @staticmethod
    def response(id: str, millions: int, model: str = "model-a", skill: str = "") -> dict:
        """@returns a response that wrote that many million tokens, so it costs as many dollars."""
        return {"type": "assistant", "timestamp": "2026-12-24T12:00:00Z", "attributionSkill": skill,
                "message": {"id": id, "model": model, "usage": {"output_tokens": millions * 10**6}}}


class SpendTest(TranscriptsTest):
    """What each model cost, from transcripts on disk to the report."""

    @staticmethod
    def report(only: str = "", prices: Prices = PRICES, until: datetime = NOW) -> str:
        """@returns the report on what's been written."""
        activity, spending = report.scan_transcripts(SINCE, lambda skill: skill, prices,
                                                     PassEvidence(SINCE))
        return report.render(since=SINCE, until=until, only=only, activity=activity, runs=[],
                             passes=[], edits={}, ours={}, spending={CLAUDE_CODE: spending},
                             prices=prices)

    def test_a_models_cost_is_split_between_sessions_and_subagents(self) -> None:
        # Arrange
        self.session("one", self.response("1", 5), self.response("2", 1, model="model-b"))
        self.session("two", self.response("3", 1))
        self.subagent("a", self.response("4", 3))

        # Act
        text = self.report()

        # Assert
        self.assertIn("## What each model cost in Claude Code", text)
        self.assertIn("About $10.00, at list prices checked on 2026-12-25.", text)
        self.assertIn("| model-a | sessions | 2 | 0 | 6.0M | $6.00 | 60% |", text)
        self.assertIn("| model-a | subagents | 1 | 0 | 3.0M | $3.00 | 30% |", text)
        self.assertIn("| model-b | sessions | 1 | 0 | 1.0M | $1.00 | 10% |", text)

    def test_a_skill_counts_under_its_name_now(self) -> None:
        # Arrange
        self.session("one", self.response("1", 5, skill="land"))
        self.subagent("a", self.response("2", 3, skill="land"))

        # Act
        activity, spending = report.scan_transcripts(SINCE, lambda skill: f"fd-{skill}", PRICES,
                                                     PassEvidence(SINCE))

        # Assert
        self.assertEqual({name: seen.output_tokens for name, seen in activity.items()},
                         {"fd-land": 8 * 10**6})
        self.assertIn(report.Work("model-a", "fd-land"), spending)

    def test_a_response_copied_into_other_transcripts_counts_once_for_its_session(self) -> None:
        # Arrange
        self.subagent("fork", self.response("1", 4), self.response("2", 1))
        self.session("one", self.response("1", 4), self.response("1", 4))
        self.session("copy", self.response("1", 4))

        # Act
        text = self.report()

        # Assert
        self.assertIn("| model-a | sessions | 1 | 0 | 4.0M | $4.00 | 80% |", text)
        self.assertIn("| model-a | subagents | 1 | 0 | 1.0M | $1.00 | 20% |", text)

    def test_a_subagent_is_named_by_its_review_pass_then_its_skill_then_its_type(self) -> None:
        # Arrange
        passes = "~/.claude/skills/fd-self-review/passes"
        self.subagent("a", self.response("1", 2), prompt=f"Read and apply {passes}/cost.md.")
        self.subagent("b", self.response("2", 4), prompt=f"Read and apply {passes}/stack/react.md.")
        self.subagent("c", self.response("3", 3), prompt=(
            f"Read the files and apply them: `{passes}/ux.md`, `{passes}/rollout.md` and "
            f"`{passes}/cost.md`."))
        self.subagent("d", self.response("4", 2, skill="code-review"))
        self.subagent("e", self.response("5", 1), kind="Explore")

        # Act
        text = self.report()

        # Assert
        for work in ("cost pass", "react pass", "several passes", "code-review", "Explore"):
            self.assertIn(f"| {work} | model-a | 1 |", text)

    def test_a_pass_is_known_by_the_file_its_prompt_applies_whatever_else_it_names(self) -> None:
        # Arrange
        passes = "fd-self-review/passes"
        prompts = {
            "claims checked elsewhere": f"Read and apply `{passes}/cost.md`. Check each claim as "
                                        f"{passes}/claims.md says; {passes}/ux.md runs apart.",
            "words between": f"Your pass: cost.\nRead and apply the checklist in {passes}/cost.md.",
            "its own line": f"Read and apply\n{passes}/cost.md\nto the diff.",
            "a space in the path": f"Read and apply `/my deck/{passes}/cost.md` to the diff.",
            "a long path": f"Read and apply /{'deep/' * 60}{passes}/cost.md.",
            "blocks of text": [{"type": "text", "text": f"Read and apply \"{passes}/cost.md\"."}],
        }
        for name, prompt in prompts.items():
            self.subagent(name, self.response(name, 1), prompt=prompt, description=name)

        # Act
        text = self.report()

        # Assert
        self.assertIn(f"| cost pass | model-a | {len(prompts)} |", text)

    def test_a_subagent_that_only_works_on_a_pass_file_isnt_running_it(self) -> None:
        # Arrange
        self.subagent("a", self.response("1", 1), prompt=(
            "Cut the examples from fd-self-review/passes/cost.md, then apply the voice rules."))
        self.subagent("b", self.response("2", 1), prompt=(
            "Apply the voice rules. Files:\n- fd-self-review/passes/cost.md"))

        # Act
        text = self.report()

        # Assert
        self.assertIn("| general-purpose | model-a | 2 |", text)
        self.assertNotIn("cost pass", text)

    def test_a_subagent_that_loads_a_skill_partway_stays_in_one_row(self) -> None:
        # Arrange
        self.subagent("a", self.response("1", 5), self.response("2", 6, skill="simplify"))

        # Act
        text = self.report()

        # Assert
        self.assertIn("| general-purpose | model-a | 1 | 0 | $11.00 |", text)
        self.assertNotIn("| simplify | model-a |", text)

    def test_the_costliest_subagents_of_a_kind_are_named(self) -> None:
        # Arrange
        for number, (description, cost) in enumerate(
                [("Security", 3), ("Scan", 9), ("", 4), ("Tidy", 1)]):
            self.subagent(str(number), self.response(str(number), cost), description=description)

        # Act
        text = self.report()

        # Assert
        self.assertIn("| 4 | 0 | $17.00 | 100% | Scan ($9.00), unnamed ($4.00), Security ($3.00) |",
                      text)

    def test_a_report_on_one_skill_leaves_the_costs_out(self) -> None:
        # Arrange
        self.session("one", self.response("1", 1, skill="fd-self-review", model="model-new"))

        # Act
        text = self.report(only="fd-self-review")

        # Assert
        self.assertNotIn("What each model cost", text)
        self.assertNotIn("has no price", text)

    def test_a_model_with_no_price_keeps_its_tokens_and_is_named(self) -> None:
        # Arrange
        self.session("one", self.response("1", 2), self.response("2", 5, model="model-new"))
        self.subagent("a", self.response("3", 1, model="model-new"), description="Look")

        # Act
        text = self.report()

        # Assert
        self.assertIn("About $2.00, not counting the models with no price, at list prices", text)
        self.assertIn("| model-new | sessions | 1 | 0 | 5.0M | no price | – |", text)
        self.assertIn("| general-purpose | model-new | 1 | 0 | no price | – |  |", text)
        self.assertIn("- `model-new` has no price, so its cost isn't counted", text)
        self.assertNotIn("- `model-a` has no price", text)

    def test_with_no_prices_the_report_shows_tokens(self) -> None:
        # Arrange
        self.session("one", self.response("1", 2))
        self.subagent("a", self.response("2", 1))

        # Act
        text = self.report(prices=Prices())

        # Assert
        self.assertIn("Tokens only: there's no price for any of these models yet", text)
        self.assertIn("| model-a | subagents | 1 | 0 | 1.0M | no price | – |", text)

    def test_prices_that_cant_be_read_leave_the_rest_of_the_report(self) -> None:
        # Arrange
        self.session("one", self.response("1", 2))

        # Act
        text = self.report(prices=Prices(problem="it isn't JSON"))

        # Assert
        self.assertIn("| model-a | sessions | 1 | 0 | 2.0M | no price | – |", text)
        self.assertIn("- Your model prices couldn't be read, so no cost is counted.", text)
        self.assertIn("it isn't JSON.", text)
        self.assertNotIn("`model-a` has no price", text)

    def test_old_prices_are_worth_a_look(self) -> None:
        # Arrange
        self.session("one", self.response("1", 2))
        warning = "- Your model prices are from 2026-12-25: look them up again."

        # Act
        after_90_days = self.report(until=NOW + timedelta(days=90))
        after_91_days = self.report(until=NOW + timedelta(days=91))

        # Assert
        self.assertNotIn(warning, after_90_days)
        self.assertIn(warning, after_91_days)

    def test_a_message_the_harness_wrote_itself_is_no_models_work(self) -> None:
        # Arrange
        self.session("one", self.response("1", 0, model="<synthetic>"), self.response("2", 1))

        # Act
        text = self.report()

        # Assert
        self.assertNotIn("<synthetic>", text)


class ModelTrialTest(TranscriptsTest):
    """What reaches the evidence on the review passes from the transcripts and the logs."""

    CHEAP = Prices(date(2026, 12, 25), {
        "model-a": RATES, "model-b": {**dict.fromkeys(RATES, 0.5), "run_as": {"claude": "b"}}})
    BRIEF = "Read and apply `fd-self-review/passes/ux.md`."

    def evidence(self) -> PassEvidence:
        """@returns the evidence from what's been written."""
        held = PassEvidence(SINCE)
        report.scan_transcripts(SINCE, lambda skill: skill, self.CHEAP, held)
        return held

    def test_a_reviews_subagents_count_as_one_run_of_the_pass(self) -> None:
        # Arrange
        self.session("own", self.response("0", 6))
        late = {**self.response("2", 1), "timestamp": "2026-12-25T00:10:00Z"}
        self.subagent("a", self.response("1", 2), late, prompt=self.BRIEF)
        self.subagent("b", self.response("3", 1), prompt=self.BRIEF)
        self.subagent("c", self.response("4", 1, model="model-b"), prompt=self.BRIEF)
        self.subagent("d", self.response("5", 0, model="<synthetic>"), prompt=self.BRIEF)

        # Act
        held = self.evidence()

        # Assert
        day = date(2026, 12, 24)
        self.assertEqual(dict(held.reviews), {
            Review("ux", "model-a", "session", day): ReviewCost(4, Counter(b=2)),
            Review("ux", "model-b", "session", day): ReviewCost(0.5, Counter(b=0.5))})
        self.assertEqual(held.total, 10.5)

    def test_a_subagent_that_ran_several_passes_or_none_is_no_passs_run(self) -> None:
        # Arrange
        self.subagent("a", self.response("1", 2), prompt=(
            "Apply `fd-self-review/passes/ux.md` and `fd-self-review/passes/cost.md`."))
        self.subagent("b", self.response("2", 2))

        # Act
        held = self.evidence()

        # Assert
        self.assertEqual(dict(held.reviews), {})
        self.assertEqual(held.total, 4)

    def test_the_evidence_and_the_report_each_keep_to_their_own_days(self) -> None:
        # Arrange
        self.subagent("a", self.response("1", 2), prompt=self.BRIEF)
        after = NOW - timedelta(hours=1)

        # Act
        seen_only_by_evidence = PassEvidence(SINCE)
        activity, spending = report.scan_transcripts(after, lambda skill: skill, self.CHEAP,
                                                     seen_only_by_evidence)
        seen_only_by_report = PassEvidence(after)
        _, reported = report.scan_transcripts(SINCE, lambda skill: skill, self.CHEAP,
                                              seen_only_by_report)

        # Assert
        self.assertEqual(seen_only_by_evidence.total, 2)
        self.assertEqual((activity, spending), ({}, {}))
        self.assertEqual(seen_only_by_report, PassEvidence(after))
        self.assertEqual([spend.cost for spend in reported.values()], [2])

    def test_the_logs_say_what_self_reviews_kept_and_missed(self) -> None:
        # Arrange
        old, at = SINCE - timedelta(hours=1), NOW - timedelta(days=1)
        ux = {"design": {"applied": True, "kept": 2}, "ux": {"applied": False, "kept": 5},
              "stack/react": {"applied": True, "kept": 1, "model": "b"}}
        passes = [{"_at": old, "passes": ux}, {"_at": at, "passes": ["ux"]},
                  {"_at": at, "skill": "fd-self-review", "passes": ux},
                  {"_at": at, "harness": "claude", "passes": {"cost": ux["design"]}},
                  {"_at": at, "harness": "codex", "passes": ux},
                  {"_at": at, "skill": "fd-pr-review", "passes": ux}]
        misses = [{"should_have": f"fd-self-review/passes/{name}.md"} for name in (
            "ux", "personal-conventions/react")]
        by_harness = [{"_at": at, "harness": harness, "session": session, "misses": [
            {"should_have": f"fd-self-review/passes/{name}.md"}]} for harness, session, name in (
                ("claude", "s", "cost"), ("codex", "s", "rollout"), ("", "s", "observability"))]
        runs = [{"_at": old, "misses": misses},
                {"_at": at, "skill": "fd-deliver", "misses": misses},
                {"_at": at, "skill": "fd-pr-review", "misses": misses}, *by_harness]
        held, in_codex = PassEvidence(SINCE), PassEvidence(SINCE, harness=CODEX)

        # Act
        report.add_logs(held, runs, passes)
        report.add_logs(in_codex, runs, passes)

        # Assert
        self.assertEqual(held.logged, [("architecture", "", at.date(), 2),
                                       ("react", "b", at.date(), 1),
                                       ("cost", "", at.date(), 2)])
        self.assertEqual(held.misses, [(name, at.date()) for name in (
            "ux", "cost", "observability")])
        self.assertEqual(in_codex.logged, [("architecture", "", at.date(), 2),
                                           ("react", "b", at.date(), 1)])
        self.assertEqual(in_codex.misses, [("ux", at.date()), ("rollout", at.date())])

    def test_a_trial_shows_in_a_whole_report_but_not_in_one_on_a_skill(self) -> None:
        # Arrange
        home = self.projects / "home"
        since = (datetime.now(timezone.utc) - timedelta(days=20)).date().isoformat()
        local = home / ".agents" / "local"
        (local / "state").mkdir(parents=True)
        (local / "config.json").write_text(json.dumps(
            {"pass_models": {"claude": {"ux": {"model": "b", "trial_since": since}}}}))
        (local / "state" / "model-prices.json").write_text(json.dumps(
            {"checked": since, "models": self.CHEAP.models}))
        self.write(local / "state" / "review-passes.jsonl", [
            {"date": since, "passes": {"ux": {"applied": True, "kept": 4, "model": "b"}}},
            {"date": since, "skill": "pr-review",
             "passes": {"ux": {"applied": True, "kept": 9, "model": "b"}}}])
        response = {**self.response("1", 2, model="model-b"), "timestamp": f"{since}T23:59:00Z"}
        self.write(home / ".claude/projects/repo/session/subagents/agent-a.jsonl", [
            {"type": "user", "message": {"role": "user", "content": self.BRIEF}}, response])
        script = [sys.executable, report.__file__, "--days", "1"]
        env = {**os.environ, "HOME": str(home), "CLAUDE_CONFIG_DIR": str(home / ".claude")}

        # Act
        whole, on_a_skill = (subprocess.run([*script, *more], env=env, capture_output=True,
                                            text=True, check=True).stdout
                             for more in ([], ["--skill", "fd-self-review"]))

        # Assert
        self.assertIn(f"| ux | b | {since} | 0 → 1 | – → $1.00 | – → 4.0 | – → 0.0 | over, under 3 "
                      "reviews |", whole)
        self.assertIn("- The trial of `ux` in Claude Code is over: decide whether to keep it.", whole)
        self.assertIn("## Model trials in Claude Code", whole)
        self.assertNotIn("Model trials", on_a_skill)
        self.assertNotIn("The trial of", on_a_skill)


class CodexTest(unittest.TestCase):
    """What Codex's logs add to the report."""

    THERE = Prices(date(2026, 12, 25), {
        "model-a": {**RATES, "run_as": {"claude": "a"}},
        "model-b": {**RATES, "run_as": {"codex": "b"}}})

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        patched = mock.patch.object(codex_logs, "CODEX_DIR", self.home)
        patched.start()
        self.addCleanup(patched.stop)

    def log(self, name: str, *responses: tuple, task: str = "", cli: str = "1.0") -> Path:
        """Write a session's log, or that of the subagent it started for `task`.

        @param responses: each response's id, the millions of tokens it wrote, and its model.
        """
        own = {"id": name, "session_id": "session", "cli_version": cli, "source": {"subagent": {
            "thread_spawn": {"agent_path": f"/root/{task}"}}} if task else "cli"}
        at = "2026-12-24T12:00:00Z"
        path = self.home / "sessions" / f"rollout-{name}.jsonl"
        TranscriptsTest.write(path, [
            {"timestamp": at, "type": "session_meta", "payload": own},
            {"timestamp": at, "type": "turn_context", "payload": {"model": "model-a"}},
            {"timestamp": at, "type": "response_item", "payload": {"type": "function_call"}},
            *({"timestamp": at, "type": "token_usage_record", "payload": {
                "response_id": id, "model": model, "usage": {"output_tokens": millions * 10**6}}}
              for id, millions, model in responses),
            {"timestamp": at, "type": "event_msg", "payload": {"type": "task_complete"}}])
        os.utime(path, (NOW.timestamp(),) * 2)
        return path

    def report(self, held: PassEvidence, only: str = "") -> str:
        """@returns the report on what's been written."""
        spending, unread = report.scan_codex(SINCE, self.THERE, held)
        return report.render(since=SINCE, until=NOW, only=only, activity={}, runs=[], passes=[],
                             edits={}, ours={}, spending={CLAUDE_CODE: {}, CODEX: spending},
                             unread=unread, prices=PRICES)

    def test_its_costs_have_a_section_of_their_own(self) -> None:
        # Arrange
        self.log("1", ("a", 6, "model-a"))
        self.log("2", ("b", 1, "model-a"), ("a", 6, "model-a"), ("c", 3, "model-b"), task="look")
        held = PassEvidence(SINCE, harness=CODEX)

        # Act
        text = self.report(held)

        # Assert
        self.assertIn("## What each model cost in Codex", text)
        self.assertNotIn("What each model cost in Claude Code", text)
        self.assertIn("| model-a | sessions | 1 | 0 | 6.0M | $6.00 | 60% |", text)
        self.assertIn("| subagent | model-b | 1 | 0 | $3.00 | 30% | look ($3.00) |", text)
        self.assertIn("Nothing stands out.", text)
        self.assertEqual((held.total, dict(held.reviews)), (10, {}))

    def test_a_review_pass_its_subagent_ran_is_evidence_on_the_pass(self) -> None:
        # Arrange
        self.log("1", ("a", 2, "model-a"), task="pass_ux")
        held = PassEvidence(SINCE, harness=CODEX)

        # Act
        text = self.report(held)

        # Assert
        self.assertIn("| ux pass | model-a | 1 |", text)
        self.assertEqual(dict(held.reviews), {
            Review("ux", "model-a", "session", date(2026, 12, 24)): ReviewCost(2, Counter(b=2))})

    def test_logs_as_old_as_the_evidence_or_the_report_goes_are_read(self) -> None:
        # Arrange
        path = self.log("1", ("a", 6, "model-a"))
        at = NOW - timedelta(days=10)
        path.write_text(path.read_text().replace("2026-12-24T12:00:00Z", at.isoformat()))
        os.utime(path, (at.timestamp(),) * 2)
        long, short = NOW - timedelta(days=28), NOW - timedelta(days=7)
        for_evidence, for_report = PassEvidence(long), PassEvidence(short)

        # Act
        none_reported, _ = report.scan_codex(short, PRICES, for_evidence)
        reported, _ = report.scan_codex(long, PRICES, for_report)

        # Assert
        self.assertEqual((for_evidence.total, none_reported), (6, {}))
        self.assertEqual((for_report.total, [spend.cost for spend in reported.values()]), (0, [6]))

    def test_logs_that_cant_be_read_are_counted_by_why(self) -> None:
        # Arrange
        self.log("1", ("a", 6, "model-a"))
        self.log("2", cli="9.1")
        self.log("3", cli="9.1")
        compressed = self.home / "archived_sessions" / "rollout-4.jsonl.zst"
        compressed.parent.mkdir()
        compressed.write_bytes(b"\x28\xb5\x2f\xfd")
        os.utime(compressed, (NOW.timestamp(),) * 2)
        before = (SINCE - timedelta(hours=1)).timestamp()
        os.utime(self.log("5", cli="9.1"), (before, before))
        longer_ago = (SINCE - timedelta(days=29)).timestamp()
        os.utime(self.log("6", cli="9.1"), (longer_ago, longer_ago))
        held = PassEvidence(SINCE - timedelta(days=28), harness=CODEX)

        # Act
        whole, on_a_skill = self.report(held), self.report(held, only="fd-land")

        # Assert
        self.assertIn("- 4 of 5 Codex logs since 2026-11-20 couldn't be read in full, so some of "
                      "what they cost isn't counted, here or in a trial (3 begun on version 9.1, "
                      "1 compressed)", whole)
        self.assertNotIn("couldn't be read", on_a_skill)

    def test_a_run_of_the_report_covers_both_harnesses(self) -> None:
        # Arrange
        local = self.home / "home" / ".agents" / "local"
        (local / "state").mkdir(parents=True)
        config = local / "config.json"
        path = self.log("1", ("a", 6, "model-a"))
        now = datetime.now(timezone.utc)
        trial = {"ux": {"model": "b", "trial_since": now.date().isoformat()}}
        path.write_text(path.read_text().replace("2026-12-24T12:00:00Z", now.isoformat()))
        env = {**os.environ, "HOME": str(self.home / "home"),
               "CLAUDE_CONFIG_DIR": str(self.home / "none")}

        # Act
        texts = []
        both = {"claude": trial, "codex": trial}
        for agreed, codex in ((both, self.home), ({"nowhere": {}}, self.home),
                              (both, self.home / "none")):
            config.write_text(json.dumps({"pass_models": agreed}))
            env["CODEX_HOME"] = str(codex)
            texts.append(subprocess.run([sys.executable, report.__file__], env=env, text=True,
                                        capture_output=True, check=True).stdout)

        # Assert
        followed, cant_be_read, codex_is_elsewhere = texts
        self.assertIn("## What each model cost in Codex", followed)
        self.assertIn("- `model-a` has no price", followed)
        self.assertIn("## Model trials in Claude Code", followed)
        self.assertIn("## Model trials in Codex", followed)
        self.assertEqual(cant_be_read.count("`pass_models` in"), 1)
        self.assertIn("## Model trials in Claude Code", codex_is_elsewhere)
        self.assertNotIn("Codex", codex_is_elsewhere)


class PassBriefTest(unittest.TestCase):
    def test_the_skill_briefs_a_pass_in_the_words_the_report_knows(self) -> None:
        # Act
        skill = (Path(__file__).resolve().parents[1] / "fd-self-review" / "SKILL.md").read_text(
            encoding="utf-8")

        # Assert
        self.assertIn('"Read and apply `<its file in passes/, by absolute path>`"', skill)
        self.assertIn("`pass_customer_data` for `customer-data.md`", skill)


class UsageTest(unittest.TestCase):
    """What one response's record says it used."""

    @staticmethod
    def used(**usage: object) -> transcripts.Usage:
        """@returns the usage read from a record holding this one."""
        return transcripts.usage_in({"type": "assistant", "timestamp": "2026-12-24T12:00:00Z",
                                     "message": {"id": "1", "model": "model-a", "usage": usage}})

    def test_cache_writes_are_split_by_how_long_they_are_kept(self) -> None:
        # Act
        split = self.used(input_tokens=1, cache_read_input_tokens=2, cache_creation_input_tokens=30,
                          cache_creation={"ephemeral_5m_input_tokens": 10,
                                          "ephemeral_1h_input_tokens": 20})
        older = self.used(cache_creation_input_tokens=30)

        # Assert
        self.assertEqual((split.cache_write_5m_tokens, split.cache_write_1h_tokens), (10, 20))
        self.assertEqual(split.context_tokens, 33)
        self.assertEqual((older.cache_write_5m_tokens, older.cache_write_1h_tokens), (30, 0))

    def test_a_subagents_record_cut_short_leaves_only_its_type_unknown(self) -> None:
        # Arrange
        with tempfile.TemporaryDirectory() as folder:
            transcript = Path(folder) / "subagents" / "agent-a.jsonl"
            transcript.parent.mkdir()
            transcript.write_text("")
            for cut_short in (b"", b'{"agentType": "Explore"', '{"description": "é'.encode()[:-1]):
                with self.subTest(cut_short):
                    transcript.with_name("agent-a.meta.json").write_bytes(cut_short)

                    # Act
                    subagent = transcripts.subagent_of(transcript)

                    # Assert
                    self.assertEqual(subagent, transcripts.Subagent("subagent", "", ()))

    def test_fast_mode_is_a_model_of_its_own(self) -> None:
        # Act
        models = [self.used(speed=speed).model for speed in ("standard", "fast")]

        # Assert
        self.assertEqual(models, ["model-a", "model-a (fast)"])


if __name__ == "__main__":
    unittest.main()
