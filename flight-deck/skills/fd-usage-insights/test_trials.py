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
from prices import Prices  # noqa: E402
from trials import Choice, PassEvidence, PassFindings, PassSpend  # noqa: E402

TODAY = date(2026, 12, 27)
BEGAN = TODAY - timedelta(days=14)
PRICES = Prices(TODAY, {"model-a": {}, "model-b": {"run_as": "b"}, "model-c": {"run_as": "c"}})
"""What a response costs isn't looked at here, only which models have a price and a name."""


def ran(runs: int, cost: float, on_b: float = 0, on_c: float = 0, day: date = TODAY) -> PassSpend:
    """@returns what a pass used, with what it would have cost on the two cheaper models."""
    latest = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)
    return PassSpend(runs, cost, Counter({"model-b": on_b, "model-c": on_c}), latest)


class SuggestionTest(unittest.TestCase):
    def suggest(self, spend: dict, choices: dict = {}, total: float = 100) -> str:
        return "\n".join(trials.suggestion(PassEvidence(spend), choices, PRICES, total))

    def test_passes_are_suggested_together_on_the_dearest_model_that_saves(self) -> None:
        # Arrange
        spend = {("ux", "model-a"): ran(3, 12, on_b=6, on_c=1),
                 ("rollout", "model-a"): ran(4, 8, on_b=4, on_c=1)}

        # Act
        line = self.suggest(spend)

        # Assert
        self.assertEqual(
            line, "- Worth a trial on `b` (`model-b`): the rollout and ux passes cost $20.00, 20% of "
                  "your spend. The same tokens at its prices come to $10.00, which would take 10% "
                  "off the total.")

    def test_a_pass_is_left_out_when_its_model_is_settled_or_it_judges_the_whole(self) -> None:
        # Arrange
        spend = {(name, "model-a"): ran(5, 10, on_b=5)
                 for name in ("ux", "rollout", "cost", "architecture", "customer-data", "gone")}
        choices = {"ux": Choice(), "rollout": Choice("b")}

        # Act
        line = self.suggest(spend, choices)

        # Assert
        self.assertIn("the cost pass cost $10.00", line)

    def test_nothing_is_suggested_when_a_trial_could_not_pay_or_be_judged(self) -> None:
        # Arrange
        cases = {
            "a trial is running": ({("ux", "model-a"): ran(5, 20, on_b=10)},
                                   {"cost": Choice("b", TODAY)}),
            "too few runs to compare": ({("ux", "model-a"): ran(2, 20, on_b=10)}, {}),
            "hardly cheaper": ({("ux", "model-a"): ran(5, 20, on_b=16, on_c=15.5)}, {}),
            "little to save": ({("ux", "model-a"): ran(5, 5, on_b=2.5)}, {}),
            "no price for its model": ({("ux", "model-x"): ran(5, 20, on_b=10)}, {}),
            "nothing ran": ({}, {}),
        }
        for name, (spend, choices) in cases.items():
            with self.subTest(name):
                # Act
                line = self.suggest(spend, choices)

                # Assert
                self.assertEqual(line, "")

    def test_the_passes_it_can_suggest_are_the_ones_self_review_starts(self) -> None:
        # Act
        names = trials.checklist_passes()

        # Assert
        self.assertLessEqual({"ux", "rollout", "written-docs", "official-docs", "react"}, names)
        self.assertFalse(names & {"claims", "conventions", "exercise", "second-opinion",
                                  "architecture", "customer-data"})


class TrialsTest(unittest.TestCase):
    def follow(self, evidence: PassEvidence, choices: dict) -> tuple[str, str]:
        lines, signals = trials.trials(evidence, choices, PRICES, TODAY)
        return "\n".join(lines), "\n".join(signals)

    def test_a_pass_is_set_beside_how_it_did_before(self) -> None:
        # Arrange
        evidence = PassEvidence(
            spend={("ux", "model-a"): ran(4, 16), ("ux", "model-b"): ran(3, 6),
                   ("cost", "model-a"): ran(9, 90, day=BEGAN)},
            findings={("ux", ""): PassFindings(4, 8), ("ux", "b"): PassFindings(3, 3),
                      ("cost", ""): PassFindings(9, 90)},
            misses=[("ux", BEGAN - timedelta(days=1)), ("ux", BEGAN), ("ux", TODAY),
                    ("cost", TODAY)])

        # Act
        text, signals = self.follow(evidence, {"ux": Choice("b", BEGAN), "rollout": Choice("b")})

        # Assert
        self.assertIn("| ux | b | 2026-12-13 | 4 → 3 | $4.00 → $2.00 | 2.0 → 1.0 | 1 → 2 | "
                      "ready to decide |", text)
        self.assertNotIn("| rollout |", text)
        self.assertEqual(signals, "- The trial of `ux` is over: decide whether to keep it.")

    def test_a_trial_isnt_over_before_two_weeks_or_without_enough_runs(self) -> None:
        # Arrange
        spend = {("ux", "model-b"): ran(5, 5), ("cost", "model-b"): ran(2, 2)}
        choices = {"ux": Choice("b", BEGAN + timedelta(days=1)), "cost": Choice("b", BEGAN)}

        # Act
        text, signals = self.follow(PassEvidence(spend), choices)

        # Assert
        self.assertIn("| – → $1.00 | – → – | 0 → 0 | day 14 of 14 |", text)
        self.assertIn("too few runs yet (2 of 3)", text)
        self.assertEqual(signals, "")

    def test_a_trial_that_isnt_happening_says_so(self) -> None:
        # Arrange
        spend = {("ux", "model-a"): ran(3, 9), ("ux", "model-x"): ran(1, 0),
                 ("cost", "model-a"): ran(3, 9, day=BEGAN)}
        choices = {"ux": Choice("b", BEGAN), "cost": Choice("b", BEGAN)}

        # Act
        text, signals = self.follow(PassEvidence(spend), choices)

        # Assert
        self.assertIn("The ux pass isn't running on `b`: since its trial began it has run on "
                      "`model-a`, `model-x`.", signals)
        self.assertNotIn("The cost pass", signals)
        self.assertIn("| ux | b | 2026-12-13 | 3 → 0 | $3.00 → – |", text)

    def test_nothing_is_shown_with_nothing_being_tried(self) -> None:
        # Act
        shown = self.follow(PassEvidence(), {"ux": Choice(), "cost": Choice("b")})

        # Assert
        self.assertEqual(shown, ("", ""))


class LoadChoicesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = Path(folder.name) / "config.json"

    def load(self, held: object) -> tuple:
        self.config.write_text(json.dumps({"pass_models": held}))
        return trials.load_choices(self.config)

    def test_what_the_user_agreed_to_is_read(self) -> None:
        # Act
        choices, problem = self.load({"ux": {"model": "b", "trial_since": "2026-12-13"},
                                      "stack/react": {"model": "b"}, "cost": False})

        # Assert
        self.assertEqual(choices, {"ux": Choice("b", date(2026, 12, 13)), "react": Choice("b"),
                                   "cost": Choice()})
        self.assertEqual(problem, "")

    def test_no_file_or_no_entry_is_no_choice(self) -> None:
        # Act
        without_file = trials.load_choices(self.config)
        self.config.write_text("{}")
        without_entry = trials.load_choices(self.config)

        # Assert
        self.assertEqual(without_file, ({}, ""))
        self.assertEqual(without_entry, ({}, ""))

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
                    choices, problem = self.load({"cost": False, "ux": entry})

                    # Assert
                    self.assertEqual(choices, {})
                    self.assertIn("`ux`", problem)
                    self.assertIn(expected, problem)

    def test_a_file_that_isnt_the_right_shape_says_so(self) -> None:
        # Act
        _, not_an_object = self.load(["ux"])
        self.config.write_text("{")
        _, not_json = trials.load_choices(self.config)

        # Assert
        self.assertEqual(not_an_object, "it isn't an object")
        self.assertIn("isn't JSON", not_json)


if __name__ == "__main__":
    unittest.main()
