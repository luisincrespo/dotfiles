"""What a model response costs at list price, from the prices kept on this machine.

Prices and model ids both change as models ship, so Flight Deck holds neither: whoever runs the
report looks the missing ones up on the vendor's price page and writes them to `PRICES`:

    {
      "checked": "<YYYY-MM-DD, when they were looked up>",
      "models": {
        "<model, as the report names it>": {
          "input": 1.0, "cache_write_5m": 1.25, "cache_write_1h": 2.0, "cache_read": 0.1,
          "output": 5.0,
          "long_prompt": {"over": 200000, "input": 2.0, ...the same five}
        }
      }
    }

Each price is in dollars per million tokens. `long_prompt` is only for a model that charges more
once a prompt passes a length: its prices apply to the whole of such a request.
"""

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

from log_run import RUN_LOG
from transcripts import Usage

PRICES = RUN_LOG.parent / "model-prices.json"
KINDS = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
"""The kinds of token a price page lists, each priced on its own."""


class BadPrices(ValueError):
    """The prices file doesn't say what a price needs. The message says where."""


@dataclass(frozen=True)
class Prices:
    """The list prices this machine holds."""

    checked: Optional[date] = None
    """When they were looked up, or None when there are none."""
    models: dict[str, dict] = field(default_factory=dict)
    """Each model's prices, as `PRICES` holds them."""

    def cost(self, usage: Usage) -> Optional[float]:
        """@returns what a response costs in dollars, or None when its model has no price here."""
        price = self.models.get(usage.model)
        if price is None:
            return None
        long_prompt = price.get("long_prompt")
        if long_prompt and usage.context_tokens > long_prompt["over"]:
            price = long_prompt
        return (
            usage.input_tokens * price["input"]
            + usage.cache_write_5m_tokens * price["cache_write_5m"]
            + usage.cache_write_1h_tokens * price["cache_write_1h"]
            + usage.cache_read_tokens * price["cache_read"]
            + usage.output_tokens * price["output"]
        ) / 1_000_000


def load_prices(path: Path = PRICES) -> Prices:
    """Read the prices file.

    @param path: the file; a missing one holds no prices.
    @returns the prices.
    @raises BadPrices: when the file is there but a price or the date can't be read.
    """
    if not path.exists():
        return Prices()
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
        checked, models = date.fromisoformat(held["checked"]), held["models"]
        for model, price in models.items():
            _check(model, price, KINDS)
            if "long_prompt" in price:
                _check(f"{model}'s long_prompt", price["long_prompt"], ("over", *KINDS))
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise BadPrices(f"{path}: {error}") from error
    return Prices(checked, models)


def _check(name: str, price: dict, keys: tuple[str, ...]) -> None:
    """Refuse a price missing one of its numbers, so no cost is ever counted short."""
    for key in keys:
        value = price.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} needs a number for {key}")
