#!/usr/bin/env python3
"""Tests for the usage report. Run: `python3 <this file>`."""

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import report  # noqa: E402
import transcripts  # noqa: E402
from prices import Prices  # noqa: E402
from trials import Choice  # noqa: E402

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
        activity, spending = report.scan_transcripts(SINCE, lambda skill: skill, prices)
        return report.render(since=SINCE, until=until, only=only, activity=activity, runs=[],
                             passes=[], edits={}, ours={}, spending=spending, prices=prices)

    def test_a_models_cost_is_split_between_sessions_and_subagents(self) -> None:
        # Arrange
        self.session("one", self.response("1", 5), self.response("2", 1, model="model-b"))
        self.session("two", self.response("3", 1))
        self.subagent("a", self.response("4", 3))

        # Act
        text = self.report()

        # Assert
        self.assertIn("About $10.00, at list prices checked on 2026-12-25.", text)
        self.assertIn("| model-a | sessions | 2 | 0 | 6.0M | $6.00 | 60% |", text)
        self.assertIn("| model-a | subagents | 1 | 0 | 3.0M | $3.00 | 30% |", text)
        self.assertIn("| model-b | sessions | 1 | 0 | 1.0M | $1.00 | 10% |", text)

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
    """From the transcripts and the logs to what the report says of the passes' models."""

    CHEAP = Prices(date(2026, 12, 25), {
        "model-a": RATES, "model-b": {**dict.fromkeys(RATES, 0.5), "run_as": "b"}})

    def passes(self, count: int, model: str = "model-a", file: str = "ux") -> None:
        """Write the transcripts of that many runs of a pass, each writing two million tokens."""
        for n in range(count):
            self.subagent(f"{file.replace('/', '-')}-{model}-{n}",
                          self.response(f"{file}-{model}-{n}", 2, model=model),
                          prompt=f"Read and apply `fd-self-review/passes/{file}.md`.")

    def report_on(self, choices: dict = {}, only: str = "", problem: str = "", runs: list = [],
                  passes: list = []) -> str:
        activity, spending = report.scan_transcripts(SINCE, lambda skill: skill, self.CHEAP)
        return report.render(since=SINCE, until=NOW, only=only, activity=activity, runs=runs,
                             passes=passes, edits={}, ours={}, spending=spending,
                             prices=self.CHEAP, choices=choices, choices_problem=problem)

    def test_a_pass_that_would_cost_less_elsewhere_is_suggested(self) -> None:
        # Arrange
        self.passes(3)
        self.subagent("other", self.response("other", 6))

        # Act
        text = self.report_on()

        # Assert
        self.assertIn("- Worth a trial on `b` (`model-b`): the ux pass cost $6.00, 50% of your "
                      "spend. The same tokens at its prices come to $3.00, which would take 25% "
                      "off the total.", text)

    def test_a_trial_is_followed_through_the_costs_and_both_logs(self) -> None:
        # Arrange
        self.passes(3, file="stack/react")
        self.passes(1, model="model-b", file="stack/react")
        at = NOW - timedelta(days=1)
        passes = [{"passes": {"stack/react": {"applied": True, "raised": 4, "kept": 2}}},
                  {"passes": {"stack/react": {"applied": True, "raised": 4, "kept": 1,
                                              "model": "b"}}}]
        runs = [{"_at": at, "skill": "fd-deliver", "misses": [
            {"by": "ci", "should_have": "fd-self-review/passes/stack/react.md"},
            {"by": "ci", "should_have": "fd-write-code/react.md"}]}]

        # Act
        text = self.report_on({"react": Choice("b", at.date())}, runs=runs, passes=passes)

        # Assert
        self.assertIn("| react | b | 2026-12-24 | 3 → 1 | $2.00 → $1.00 | 2.0 → 1.0 | 0 → 1 | "
                      "day 2 of 14 |", text)
        self.assertNotIn("Worth a trial", text)

    def test_a_subagent_that_ran_several_passes_counts_for_none(self) -> None:
        # Arrange
        for name in ("a", "b", "c"):
            self.subagent(name, self.response(name, 2), prompt=(
                "Apply `fd-self-review/passes/ux.md` and `fd-self-review/passes/cost.md`."))

        # Act
        text = self.report_on()

        # Assert
        self.assertNotIn("Worth a trial", text)

    def test_a_pass_still_on_its_old_model_after_its_trial_began_is_noticed(self) -> None:
        # Arrange
        first = {**self.response("1", 1), "timestamp": "2026-12-23T12:00:00Z"}
        self.subagent("a", first, self.response("2", 1),
                      prompt="Read and apply `fd-self-review/passes/ux.md`.")

        # Act
        text = self.report_on({"ux": Choice("b", date(2026, 12, 23))})

        # Assert
        self.assertIn("- The ux pass isn't running on `b`", text)

    def test_choices_that_cant_be_read_stop_the_suggestion_and_say_so(self) -> None:
        # Arrange
        self.passes(3)

        # Act
        text = self.report_on(problem="it isn't an object")

        # Assert
        self.assertIn("no trial is shown: it isn't an object.", text)
        self.assertNotIn("Worth a trial", text)

    def test_a_report_on_one_skill_leaves_the_models_out(self) -> None:
        # Arrange
        self.passes(3)

        # Act
        text = self.report_on({"ux": Choice("b", SINCE.date())}, only="fd-self-review",
                              problem="it isn't an object")

        # Assert
        self.assertNotIn("Model trials", text)
        self.assertNotIn("pass_models", text)
        self.assertNotIn("ux pass", text)


class PassBriefTest(unittest.TestCase):
    def test_the_skill_briefs_a_pass_in_the_words_the_report_knows(self) -> None:
        # Act
        skill = (Path(__file__).resolve().parents[1] / "fd-self-review" / "SKILL.md").read_text(
            encoding="utf-8")

        # Assert
        self.assertIn('"Read and apply `<its file in passes/, by absolute path>`"', skill)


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
