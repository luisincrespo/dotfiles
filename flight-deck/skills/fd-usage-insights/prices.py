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


@dataclass(frozen=True)
class Prices:
    """The list prices this machine holds."""

    checked: Optional[date] = None
    """When they were looked up, or None when there are none."""
    models: dict[str, dict] = field(default_factory=dict)
    """Each model's prices, as `PRICES` holds them."""
    problem: str = ""
    """What's wrong with the file, when it's there and can't be read."""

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
    @returns the prices, or none and what's wrong when any of the file can't be read: a report on
        half the prices would look whole.
    """
    if not path.exists():
        return Prices()
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        return Prices(problem=f"it isn't JSON: {error}")
    if not isinstance(held, dict) or not isinstance(held.get("models"), dict):
        return Prices(problem="it has no `models`")
    try:
        checked = date.fromisoformat(held.get("checked") or "")
    except (TypeError, ValueError):
        return Prices(problem="`checked` isn't a YYYY-MM-DD date")
    for model, price in held["models"].items():
        problem = _missing(price, KINDS)
        if not problem and "long_prompt" in price:
            problem = _missing(price["long_prompt"], ("over", *KINDS))
            problem = problem and f"`long_prompt`: {problem}"
        if problem:
            return Prices(problem=f"`{model}`: {problem}")
    return Prices(checked, held["models"])


def _missing(price: object, keys: tuple[str, ...]) -> str:
    """@returns which of a price's numbers isn't there, or "" when they all are."""
    for key in keys:
        value = price.get(key) if isinstance(price, dict) else None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"no number for `{key}`"
    return ""
