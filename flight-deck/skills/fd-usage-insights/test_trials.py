#!/usr/bin/env python3
"""Tests for suggesting and following model trials. Run: `python3 <this file>`."""

import json
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import trials  # noqa: E402
from prices import KINDS, Prices  # noqa: E402
from codex_logs import CODEX  # noqa: E402
from transcripts import CLAUDE_CODE, Usage  # noqa: E402
from trials import Choice, PassEvidence, Review, ReviewCost  # noqa: E402

TODAY = date(2026, 12, 27)
NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
BEGAN = TODAY - timedelta(days=14)
BEFORE = BEGAN - timedelta(days=3)
LONG_AGO = BEGAN - timedelta(days=29)
DURING = BEGAN + timedelta(days=3)
PRICES = Prices(TODAY, {
    "model-a": {}, "model-b1": {"run_as": {"claude": "b"}}, "model-b": {"run_as": {"claude": "b"}},
    "model-b (fast)": {}, "model-c": {"run_as": {"claude": "c"}}, "model-other": {"run_as": {"codex": "other"}}})
"""What a token costs isn't looked at here, only which models have a price and a name."""


def evidence(*reviews: dict, total: float = 100, **logs: list) -> PassEvidence:
    """@returns the evidence of these reviews."""
    held = PassEvidence(NOW - timedelta(days=28), total, **logs)
    for each in reviews:
        held.reviews.update(each)
    return held


def ran(name: str, count: int, cost: float, model: str = "model-a", day: date = DURING,
        b: float = 0, c: float = 0) -> dict:
    """@returns that many reviews' runs of a pass, with what each cost and would on b and c."""
    return {Review(name, model, f"session-{n}", day): ReviewCost(cost, Counter(b=b, c=c))
            for n in range(count)}


class SuggestionTest(unittest.TestCase):
    def suggest(self, held: PassEvidence, choices: dict = {}, prices: Prices = PRICES) -> str:
        return "\n".join(trials.suggestion(held, choices, prices))

    def test_passes_are_suggested_together_on_the_dearest_model_that_saves(self) -> None:
        # Arrange
        held = evidence(ran("ux", 6, 2, b=1, c=0.1), ran("rollout", 5, 1.6, b=0.8, c=0.1))

        # Act
        line = self.suggest(held)

        # Assert
        self.assertEqual(
            line, "- Worth a trial on `b` (`model-b`) in Claude Code: over 28 days the rollout and "
                  "ux passes cost $20.00, 20% of your spend there. The same tokens at its prices "
                  "come to $10.00, which would take 10% off the total.")

    def test_a_pass_is_left_out_when_its_model_is_settled_or_it_judges_the_whole(self) -> None:
        # Arrange
        held = evidence(*(ran(name, 5, 2, b=1) for name in (
            "ux", "rollout", "cost", "architecture", "customer-data", "gone")))
        choices = {"ux": Choice(), "rollout": Choice("b")}

        # Act
        line = self.suggest(held, choices)

        # Assert
        self.assertIn("the cost pass cost $10.00", line)

    def test_a_pass_that_would_cost_more_there_isnt_carried_along(self) -> None:
        # Arrange
        held = evidence(ran("ux", 5, 0.2, model="model-c", b=1), ran("rollout", 5, 4, b=2, c=4))

        # Act
        line = self.suggest(held)

        # Assert
        self.assertIn("the rollout pass cost $20.00", line)

    def test_a_cheaper_model_is_suggested_when_the_next_one_down_saves_too_little(self) -> None:
        # Arrange
        held = evidence(ran("ux", 5, 0.8, b=0.58, c=0.08))

        # Act
        line = self.suggest(held)

        # Assert
        self.assertIn("Worth a trial on `c`", line)

    def test_nothing_is_suggested_when_a_trial_could_not_pay_or_be_judged(self) -> None:
        # Arrange
        cases = {
            "too few reviews to compare": evidence(ran("ux", 4, 5, b=2.5),
                                                   ran("ux", 4, 5, model="model-c", b=2.5)),
            "hardly cheaper": evidence(ran("ux", 5, 4, b=3.2, c=3.1)),
            "little to save": evidence(ran("ux", 5, 1, b=0.5, c=0.5)),
            "no price for its model": evidence(ran("ux", 5, 4, model="model-x", b=2)),
            "free models": evidence(ran("ux", 5, 0), total=0),
            "nothing ran": evidence(),
        }
        for name, held in cases.items():
            with self.subTest(name):
                # Act
                line = self.suggest(held)

                # Assert
                self.assertEqual(line, "")

    def test_no_model_to_start_a_subagent_on_is_said_once_a_pass_could_use_one(self) -> None:
        # Arrange
        prices = Prices(TODAY, {"model-a": {}, "model-other": {"run_as": {"codex": "other"}}})

        # Act
        line = self.suggest(evidence(ran("ux", 5, 4)), prices=prices)
        with_no_pass = self.suggest(evidence(), prices=prices)

        # Assert
        self.assertIn("has a `run_as` for `claude`, so no cheaper one can be suggested", line)
        self.assertEqual(with_no_pass, "")

    def test_each_harness_is_offered_its_own_models(self) -> None:
        # Arrange
        costs = {Review("ux", "model-a", f"session-{n}", DURING): ReviewCost(4, Counter(other=1))
                 for n in range(5)}

        # Act
        line = self.suggest(evidence(costs, harness=CODEX))
        none_to_offer = self.suggest(evidence(costs, harness=CODEX),
                                     prices=Prices(TODAY, {"model-a": {}}))

        # Assert
        self.assertIn("Worth a trial on `other` (`model-other`) in Codex: over 28 days", line)
        self.assertIn("has a `run_as` for `codex`", none_to_offer)

    def test_the_passes_it_can_suggest_are_the_ones_self_review_starts(self) -> None:
        # Act
        names = trials.checklist_passes()

        # Assert
        self.assertLessEqual({"ux", "rollout", "written-docs", "official-docs", "react"}, names)
        self.assertFalse(names & {"claims", "conventions", "exercise", "second-opinion",
                                  "architecture", "customer-data"})


class TrialsTest(unittest.TestCase):
    def follow(self, held: PassEvidence, choices: dict, today: date = TODAY,
               problem: str = "") -> tuple[str, str]:
        lines, signals = trials.model_trials(held, choices, problem, PRICES, today)
        return "\n".join(lines), "\n".join(signals)

    def test_a_pass_is_set_beside_how_it_did_before(self) -> None:
        # Arrange
        held = evidence(
            ran("ux", 4, 4, day=BEFORE), ran("ux", 1, 9, model="model-b", day=BEFORE),
            ran("ux", 1, 0, model="model-x", day=BEFORE - timedelta(days=1)),
            ran("ux", 3, 2, model="model-b", day=BEGAN), ran("cost", 9, 10),
            ran("ux", 9, 50, day=LONG_AGO),
            logged=[("ux", "", LONG_AGO, 50), ("ux", "", BEFORE, 2), ("ux", "", BEFORE, 1),
                    ("ux", "b", BEFORE, 9), ("ux", "b", BEGAN, 1), ("ux", "b", DURING, 0),
                    ("ux", "b", DURING, 1), ("ux", "", DURING, 9), ("cost", "", DURING, 9)],
            misses=[("ux", LONG_AGO), ("ux", BEFORE), ("ux", BEGAN), ("ux", TODAY),
                    ("cost", TODAY)])

        # Act
        text, signals = self.follow(held, {"ux": Choice("b", BEGAN), "rollout": Choice("b")})

        # Assert
        self.assertIn("| ux | b | 2026-12-13 | 5 → 3 | $4.00 → $2.00 | 1.5 → 0.7 | 0.5 → 0.5 | "
                      "over |", text)
        self.assertNotIn("| rollout |", text)
        self.assertEqual(signals, "- The trial of `ux` in Claude Code is over: decide whether to "
                                  "keep it.")

    def test_a_review_counts_at_whatever_speed_its_session_ran(self) -> None:
        # Arrange
        held = evidence(ran("ux", 3, 2, model="model-b (fast)", day=BEGAN),
                        ran("ux", 1, 9, model="model-b (fast)", day=BEFORE))

        # Act
        text, signals = self.follow(held, {"ux": Choice("b", BEGAN)})

        # Assert
        self.assertIn("| 0 → 3 | – → $2.00 |", text)
        self.assertNotIn("mostly not run", signals)

    def test_a_trial_ends_at_two_weeks_or_at_twenty_days_when_the_pass_hardly_ran(self) -> None:
        # Arrange
        def tried(runs: int, logged: int) -> PassEvidence:
            return evidence(ran("ux", runs, 2, model="model-b"),
                            logged=[("ux", "b", DURING, 1)] * logged)

        cases = [(tried(3, 3), 13, "day 14 of 14", False), (tried(3, 3), 14, "over", True),
                 (tried(2, 3), 14, "over", True), (tried(3, 0), 14, "over", True),
                 (tried(2, 2), 14, "waiting for 3 reviews", False),
                 (tried(2, 2), 19, "waiting for 3 reviews", False),
                 (tried(2, 2), 20, "over, under 3 reviews", True)]
        for held, days, state, over in cases:
            with self.subTest(days=days, state=state):
                # Act
                text, signals = self.follow(held, {"ux": Choice("b", BEGAN)},
                                            BEGAN + timedelta(days=days))

                # Assert
                self.assertIn(f"| {state} |", text)
                self.assertEqual("is over" in signals, over)

    def test_a_trial_in_another_harness_says_so(self) -> None:
        # Arrange
        held = evidence(ran("ux", 3, 2, model="model-other"), harness=CODEX)

        # Act
        table, signals = self.follow(held, {"ux": Choice("other", BEGAN)})
        _, unknown_there = self.follow(held, {"ux": Choice("b", BEGAN)})

        # Assert
        self.assertIn("## Model trials in Codex", table)
        self.assertIn("| ux | other |", table)
        self.assertIn("- The trial of `ux` in Codex is over", signals)
        self.assertIn("`b` as its `run_as` for `codex`", unknown_there)

    def test_passes_tried_together_are_decided_together(self) -> None:
        # Arrange
        held = evidence(ran("ux", 3, 2, model="model-b"), logged=[("ux", "b", DURING, 1)] * 3)
        choices = {"ux": Choice("b", BEGAN), "cost": Choice("b", BEGAN)}

        # Act
        _, at_two_weeks = self.follow(held, choices)
        _, at_the_end = self.follow(held, choices, BEGAN + timedelta(days=20))

        # Assert
        self.assertEqual(at_two_weeks, "")
        self.assertIn("The trial of `cost`, `ux` in Claude Code is over: decide whether to keep "
                      "each.", at_the_end)

    def test_a_trial_that_cant_be_followed_doesnt_hold_up_the_rest(self) -> None:
        # Arrange
        choices = {"ux": Choice("b", BEGAN), "cost": Choice("d", BEGAN)}
        held = evidence(ran("ux", 3, 2, model="model-b"))

        # Act
        _, signals = self.follow(held, choices)
        _, with_none_followed = self.follow(held, {"cost": Choice("d", BEGAN)})

        # Assert
        self.assertIn("The trial of `ux` in Claude Code is over", signals)
        self.assertNotIn("is over", with_none_followed)

    def test_a_review_that_used_two_models_counts_once(self) -> None:
        # Arrange
        held = evidence(ran("ux", 2, 3, day=BEFORE), ran("ux", 2, 1, model="model-c", day=BEFORE),
                        ran("ux", 2, 2, model="model-b"))

        # Act
        text, _ = self.follow(held, {"ux": Choice("b", BEGAN)})

        # Assert
        self.assertIn("| 2 → 2 | $4.00 → $2.00 |", text)

    def test_a_trial_thats_mostly_not_happening_says_so(self) -> None:
        # Arrange
        held = evidence(
            ran("ux", 2, 2, model="model-b"), ran("ux", 3, 4),
            ran("ux", 1, 0, model="model-x", day=TODAY),
            ran("cost", 1, 2, model="model-b"), ran("cost", 1, 4),
            ran("rollout", 5, 4, day=BEGAN), ran("rollout", 5, 4, day=BEFORE))
        choices = {name: Choice("b", BEGAN) for name in ("ux", "cost", "rollout")}

        # Act
        text, signals = self.follow(held, choices)

        # Assert
        self.assertIn("The ux pass has mostly not run on `b` since its trial in Claude Code began: "
                      "4 reviews ran it on `model-a`, `model-x`.", signals)
        self.assertNotIn("The cost pass", signals)
        self.assertNotIn("The rollout pass", signals)
        self.assertIn("| ux | b | 2026-12-13 | 0 → 2 | – → $2.00 | – → – | – → – |", text)

    def test_a_name_that_moved_to_a_newer_model_keeps_what_ran_on_the_older_one(self) -> None:
        # Arrange
        held = evidence(ran("ux", 2, 1, model="model-b1"),
                        ran("ux", 1, 4, model="model-b", day=TODAY))

        # Act
        text, signals = self.follow(held, {"ux": Choice("b", BEGAN)})

        # Assert
        self.assertIn("| 0 → 3 | – → $2.00 |", text)
        self.assertNotIn("mostly not run", signals)

    def test_a_trial_on_a_model_the_prices_dont_have_cant_be_followed(self) -> None:
        # Arrange
        held = evidence(ran("ux", 5, 0, model="model-d"))

        # Act
        text, signals = self.follow(held, {"ux": Choice("d", BEGAN)}, BEGAN + timedelta(days=20))

        # Assert
        self.assertIn("| can't tell |", text)
        self.assertRegex(signals, r"^- The trial of `ux` in Claude Code can't be followed: no model "
                                  r"in `.*` has `d` as its `run_as` for `claude`\.$")

    def test_nothing_is_suggested_while_something_is_tried_or_unreadable(self) -> None:
        # Arrange
        held = evidence(ran("ux", 5, 4, b=2))

        # Act
        _, free = self.follow(held, {"cost": Choice("b"), "rollout": Choice()})
        _, trying = self.follow(held, {"cost": Choice("b", TODAY)})
        text, unreadable = self.follow(held, {}, problem="it's broken")

        # Assert
        self.assertIn("Worth a trial", free)
        self.assertNotIn("Worth a trial", trying)
        self.assertEqual(text, "")
        self.assertIn("no trial is shown: it's broken.", unreadable)
        self.assertNotIn("Worth a trial", unreadable)


class EvidenceTest(unittest.TestCase):
    def test_it_goes_back_to_four_weeks_before_the_oldest_trial(self) -> None:
        # Arrange
        choices = {"ux": Choice("b", TODAY - timedelta(days=20)), "cost": Choice("b", TODAY),
                   "rollout": Choice()}

        # Act
        with_trials = trials.evidence_since(choices, NOW)
        without = trials.evidence_since({"cost": Choice("b", TODAY)}, NOW)

        # Assert
        self.assertEqual(with_trials, NOW - timedelta(days=48))
        self.assertEqual(without, NOW - timedelta(days=28))

    def test_the_same_tokens_are_priced_elsewhere_at_the_speed_they_ran(self) -> None:
        # Arrange
        def rates(output: float, **more: object) -> dict:
            return {**dict.fromkeys(KINDS, 0), "output": output, **more}

        prices = Prices(TODAY, {"model-a (fast)": rates(20), "model-b (fast)": rates(4),
                                "model-b": rates(2, run_as={"claude": "b"}),
                                "model-c": rates(1, run_as={"claude": "c"})})
        held, review = PassEvidence(NOW), Review("ux", "model-a (fast)", "session", TODAY)

        # Act
        held.add_response(review, Usage(response_id="1", model="model-a (fast)", skill="", at=NOW,
                                        output_tokens=1_000_000), prices)

        # Assert
        self.assertEqual(held.reviews[review], ReviewCost(20, Counter(b=4, c=1)))

    def test_a_pass_is_told_from_the_other_files_beside_it(self) -> None:
        # Arrange
        files = {"fd-self-review/passes/ux.md": "ux",
                 "skills/fd-self-review/passes/stack/react.md": "react",
                 "fd-self-review/passes/personal-conventions/react.md": "",
                 "fd-write-code/react.md": "", "": ""}

        # Act
        passes = {file: trials.pass_of(file) for file in files}

        # Assert
        self.assertEqual(passes, files)


class LoadChoicesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = Path(folder.name) / "config.json"

    def load(self, held: object) -> tuple:
        self.config.write_text(json.dumps({"pass_models": held}))
        return trials.load_choices(CLAUDE_CODE, self.config)

    def test_what_the_user_agreed_to_in_this_harness_is_read(self) -> None:
        # Act
        choices, problem = self.load({
            "claude": {"ux": {"model": "b", "trial_since": "2026-12-13"},
                       "stack/react": {"model": "b"}, "cost": False},
            "codex": {"ux": False, "rollout": {"model": "other"}}})
        in_codex, _ = trials.load_choices(CODEX, self.config)

        # Assert
        self.assertEqual(choices, {"ux": Choice("b", date(2026, 12, 13)), "react": Choice("b"),
                                   "cost": Choice()})
        self.assertEqual(in_codex, {"ux": Choice(), "rollout": Choice("other")})
        self.assertEqual(problem, "")

    def test_no_file_or_no_entry_is_no_choice(self) -> None:
        # Act
        without_file = trials.load_choices(CLAUDE_CODE, self.config)
        self.config.write_text("{}")
        without_entry = trials.load_choices(CLAUDE_CODE, self.config)
        only_in_another = self.load({"codex": {"ux": False}})

        # Assert
        self.assertEqual(without_file, ({}, ""))
        self.assertEqual(without_entry, ({}, ""))
        self.assertEqual(only_in_another, ({}, ""))

    def test_one_bad_entry_gives_no_choices_and_says_which(self) -> None:
        # Arrange
        cases = {
            "neither `false` nor names": [True, "b", {}, {"model": ""}, {"model": 5}],
            "`trial_since` isn't": [{"model": "b", "trial_since": day} for day in ("soon", 5)],
        }
        for expected, entries in cases.items():
            for entry in entries:
                with self.subTest(entry):
                    # Act
                    choices, problem = self.load({"claude": {"cost": False, "ux": entry}})

                    # Assert
                    self.assertEqual(choices, {})
                    self.assertIn("`ux`", problem)
                    self.assertIn(expected, problem)

    def test_a_file_that_isnt_the_right_shape_says_so(self) -> None:
        # Act
        _, not_an_object = self.load(["ux"])
        _, not_by_harness = self.load({"ux": False})
        _, not_a_harness = self.load({"claude": {}, "claude-code": {"ux": False}})
        self.config.write_text("{")
        _, not_json = trials.load_choices(CLAUDE_CODE, self.config)

        # Assert
        self.assertEqual(not_an_object, "it isn't an object for each harness")
        self.assertEqual(not_by_harness, "it isn't an object for each harness")
        self.assertIn("`claude-code` isn't a harness", not_a_harness)
        self.assertIn("isn't JSON", not_json)


if __name__ == "__main__":
    unittest.main()
