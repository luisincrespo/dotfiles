#!/usr/bin/env python3
"""Tests for what a response costs. Run: `python3 <this file>`."""

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from prices import Prices, load_prices  # noqa: E402
from transcripts import Usage  # noqa: E402

NOON = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
MILLION = 1_000_000
RATES = {"input": 4, "cache_write_5m": 5, "cache_write_1h": 8, "cache_read": 0.2, "output": 20}


def used(model: str = "model-a", **tokens: int) -> Usage:
    """@returns the usage of one response, with no tokens but those given."""
    return Usage(response_id="r", model=model, skill="", at=NOON, **{"output_tokens": 0, **tokens})


class CostTest(unittest.TestCase):
    def test_each_kind_of_token_is_charged_at_its_own_price(self) -> None:
        # Arrange
        prices = Prices(date(2026, 12, 25), {"model-a": RATES})
        kinds = {"input_tokens": 4, "cache_write_5m_tokens": 5, "cache_write_1h_tokens": 8,
                 "cache_read_tokens": 0.2, "output_tokens": 20}

        # Act
        costs = {kind: prices.cost(used(**{kind: MILLION})) for kind in kinds}

        # Assert
        self.assertEqual(costs, kinds)

    def test_a_long_prompt_is_charged_its_own_prices_only_past_its_length(self) -> None:
        # Arrange
        doubled = {kind: rate * 2 for kind, rate in RATES.items()}
        prices = Prices(date(2026, 12, 25),
                        {"model-a": {**RATES, "long_prompt": {"over": 100, **doubled}}})

        # Act
        at_the_length = prices.cost(used(cache_read_tokens=100, output_tokens=MILLION))
        past_it = prices.cost(used(cache_read_tokens=100, input_tokens=1, output_tokens=MILLION))

        # Assert
        self.assertAlmostEqual(at_the_length, 20, places=3)
        self.assertAlmostEqual(past_it, 40, places=3)

    def test_a_response_can_be_priced_on_another_model(self) -> None:
        # Arrange
        dear = {kind: price * 10 for kind, price in RATES.items()}
        prices = Prices(date(2026, 12, 25), {"model-a": dear, "model-b": RATES})
        usage = used(input_tokens=1_000_000)

        # Act
        own, other = prices.cost(usage), prices.cost(usage, "model-b")

        # Assert
        self.assertEqual(own, other * 10)

    def test_a_model_with_no_price_has_no_cost(self) -> None:
        # Arrange
        prices = Prices(date(2026, 12, 25), {"model-a": RATES})

        # Act
        cost = prices.cost(used("model-a (fast)", output_tokens=MILLION))

        # Assert
        self.assertIsNone(cost)


    def test_a_model_is_priced_at_the_speed_another_ran_at_when_that_has_a_price(self) -> None:
        # Arrange
        prices = Prices(date(2026, 12, 25), {"model-b": RATES, "model-b (fast)": RATES})

        # Act
        names = [prices.at_speed_of("model-b", ran) for ran in (
            "model-a", "model-a (fast)", "model-a (flex)")]

        # Assert
        self.assertEqual(names, ["model-b", "model-b (fast)", "model-b"])


class LoadPricesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "model-prices.json"

    def test_no_file_means_no_prices(self) -> None:
        # Act
        prices = load_prices(self.path)

        # Assert
        self.assertEqual(prices, Prices())

    def test_a_file_that_cant_be_read_whole_gives_no_prices_and_says_why(self) -> None:
        without_output = {kind: rate for kind, rate in RATES.items() if kind != "output"}
        day = {"checked": "2026-12-25"}
        broken = {
            "it isn't JSON": "{",
            "it has no `models`": json.dumps(day),
            "`checked` isn't a YYYY-MM-DD date": json.dumps({"checked": 2026, "models": {}}),
            "`model-b`: no number for `output`": json.dumps(
                {**day, "models": {"model-a": RATES, "model-b": without_output}}),
            "`model-b`: no number for `input`": json.dumps(
                {**day, "models": {"model-a": RATES, "model-b": 4}}),
            "`model-b`: `long_prompt`: no number for `over`": json.dumps(
                {**day, "models": {"model-b": {**RATES, "long_prompt": RATES}}}),
            "`model-b`: `run_as` isn't a name for each harness": json.dumps(
                {**day, "models": {"model-b": {**RATES, "run_as": "b"}}}),
            "`model-c`: `run_as` isn't a name for each harness": json.dumps(
                {**day, "models": {"model-c": {**RATES, "run_as": {"claude": 5}}}}),
        }
        for problem, text in broken.items():
            with self.subTest(problem):
                # Arrange
                self.path.write_text(text)

                # Act
                prices = load_prices(self.path)

                # Assert
                self.assertTrue(prices.problem.startswith(problem), prices.problem)
                self.assertEqual((prices.checked, prices.models), (None, {}))

    def test_a_file_in_the_form_the_docstring_gives_is_read(self) -> None:
        # Arrange
        models = {"model-0": {**RATES, "run_as": {"claude": "a"}},
                  "model-a": {**RATES, "run_as": {"claude": "a", "devin": "a-high"}},
                  "model-a (fast)": {**RATES, "run_as": {"claude": "a"}},
                  "model-b": {**RATES, "long_prompt": {"over": 100, **RATES}}}
        self.path.write_text(json.dumps({"checked": "2026-12-25", "models": models}))

        # Act
        prices = load_prices(self.path)

        # Assert
        self.assertEqual(prices, Prices(date(2026, 12, 25), models))
        self.assertEqual(prices.run_as("claude"), {"model-0": "a", "model-a": "a"})
        self.assertEqual(prices.startable("claude"), {"a": "model-a"})
        self.assertEqual(prices.startable("devin"), {"a-high": "model-a"})


if __name__ == "__main__":
    unittest.main()
