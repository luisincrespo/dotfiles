"""Which review passes could run on a cheaper model, and how the ones being tried are doing.

Local config's `pass_models` holds what the user agreed to for a pass, by its file name in
`fd-self-review`'s `passes/` without the extension. A pass that isn't there runs on the session's
model, and may be suggested:

    "pass_models": {
      "<pass>": {"model": "<the name the harness starts a subagent on it by>",
                 "trial_since": "<YYYY-MM-DD, only while it's being tried>"},
      "<pass>": false        stays on the session's model, and isn't suggested again
    }
"""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

from log_run import RUN_LOG
from prices import Prices

CONFIG = RUN_LOG.parents[1] / "config.json"
PASSES = Path(__file__).resolve().parents[1] / "fd-self-review" / "passes"
OWN_MODEL = {"architecture", "customer-data"}
"""Passes never suggested: one judges a change as a whole rather than against a list, and what the
other misses can't be taken back."""
TRIAL = timedelta(days=14)
"""How long a trial lasts."""
TRIAL_RUNS = 3
"""Runs a pass needs before there's anything to compare, on its old model or the one being tried."""
CHEAPER = 0.75
"""The most a cheaper model may cost, as a share of what the work costs now, to be worth the risk."""
WORTH_TRYING = 0.03
"""The least a trial must promise to save, as a share of all the spend, to be worth asking about."""


@dataclass(frozen=True)
class Choice:
    """What the user agreed to for one review pass."""

    model: str = ""
    """The name the harness starts a subagent on the pass's model by, or "" for the session's."""
    trial_since: Optional[date] = None
    """When its trial began, or None when it isn't being tried."""


@dataclass
class PassSpend:
    """What a review pass's subagents used on one model."""

    runs: int = 0
    """How many ran."""
    cost: float = 0.0
    """What they cost in dollars."""
    elsewhere: Counter = field(default_factory=Counter)
    """What the same tokens would have cost on each model a subagent can be started on."""
    latest: Optional[datetime] = None
    """When the last of them wrote its last response."""

    def merge(self, other: "PassSpend") -> None:
        """Add another model's tally to this one.

        @param other: the tally to add.
        """
        self.runs += other.runs
        self.cost += other.cost
        self.elsewhere.update(other.elsewhere)
        self.latest = max(filter(None, (self.latest, other.latest)), default=None)


@dataclass
class PassFindings:
    """What a review pass found, by the pass log, on the model being tried or on any other."""

    runs: int = 0
    """How many times it applied."""
    kept: int = 0
    """How many of its findings were kept."""


@dataclass
class PassEvidence:
    """All that's known of how the review passes did in the window, each under its plain name."""

    spend: dict[tuple[str, str], PassSpend] = field(default_factory=dict)
    """What each used, by pass and model id."""
    findings: dict[tuple[str, str], PassFindings] = field(
        default_factory=lambda: defaultdict(PassFindings))
    """What each found, by pass and the `pass_models` name it ran on, "" for the session's."""
    misses: list[tuple[str, date]] = field(default_factory=list)
    """Each problem a pass should have caught and didn't, by pass, with the day it surfaced."""


def plain(name: str) -> str:
    """@returns a pass's name without its folder: the pass log says `stack/react`, a prompt's path
    gives `react`."""
    return name.rpartition("/")[2]


def load_choices(path: Path = CONFIG) -> tuple[dict[str, Choice], str]:
    """Read what the user agreed to for each pass.

    @param path: the local config.
    @returns the choices by pass, and what's wrong when they can't be read. One bad entry gives none
        at all: a report that skipped it could suggest what the user already turned down.
    """
    if not path.exists():
        return {}, ""
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        return {}, f"the file isn't JSON: {error}"
    held = config.get("pass_models", {}) if isinstance(config, dict) else {}
    if not isinstance(held, dict):
        return {}, "it isn't an object"
    choices = {}
    for name, entry in held.items():
        if entry is False:
            choices[plain(name)] = Choice()
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("model"), str) \
                or not entry["model"]:
            return {}, f"`{name}` is neither `false` nor names a `model`"
        since = entry.get("trial_since")
        try:
            choices[plain(name)] = Choice(entry["model"], since and date.fromisoformat(since))
        except (TypeError, ValueError):
            return {}, f"`{name}`: `trial_since` isn't a YYYY-MM-DD date"
    return choices, ""


def checklist_passes(folder: Path = PASSES) -> set[str]:
    """@returns the passes that can be tried on a cheaper model: each file saying when it applies,
    which is what makes it a pass `fd-self-review` starts on its own, less `OWN_MODEL`."""
    return {path.stem for path in folder.rglob("*.md")
            if "\n## When it applies\n" in path.read_text(encoding="utf-8")} - OWN_MODEL


def suggestion(evidence: PassEvidence, choices: dict[str, Choice], prices: Prices,
               total: float) -> list[str]:
    """Say which passes are worth trying on a cheaper model, once no trial is running.

    @param evidence: how the passes did.
    @param choices: what the user agreed to.
    @param prices: what the models cost.
    @param total: what all the work in the window cost.
    @returns the line that says so, or none.
    """
    if any(choice.trial_since for choice in choices.values()):
        return []
    open_passes = checklist_passes() - set(choices)
    tried: dict[str, PassSpend] = defaultdict(PassSpend)
    for (name, model), spend in evidence.spend.items():
        if name in open_passes and model in prices.models:
            tried[name].merge(spend)
    tried = {name: spend for name, spend in tried.items() if spend.runs >= TRIAL_RUNS}
    now = sum(spend.cost for spend in tried.values())
    elsewhere: Counter = Counter()
    for spend in tried.values():
        elsewhere.update(spend.elsewhere)
    # The dearest of the cheaper ones: the smallest step down that still saves something.
    cost, model = max(((cost, model) for model, cost in elsewhere.items()
                       if cost <= now * CHEAPER), default=(0.0, ""))
    if not model or now - cost < total * WORTH_TRYING:
        return []
    names = sorted(tried)
    listed = f"{', '.join(names[:-1])} and {names[-1]} passes" if names[1:] else f"{names[0]} pass"
    return [
        f"- Worth a trial on `{prices.run_as[model]}` (`{model}`): the {listed} cost ${now:,.2f}, "
        f"{now / total:.0%} of your spend. The same tokens at its prices come to ${cost:,.2f}, which "
        f"would take {(now - cost) / total:.0%} off the total."
    ]


def trials(evidence: PassEvidence, choices: dict[str, Choice], prices: Prices,
           today: date) -> tuple[list[str], list[str]]:
    """Set each pass being tried beside how it did before.

    @param evidence: how the passes did.
    @param choices: what the user agreed to.
    @param prices: what the models cost.
    @param today: the report's last day.
    @returns the section's lines, none when nothing is being tried, and what to look at.
    """
    running = {name: choice for name, choice in sorted(choices.items()) if choice.trial_since}
    if not running:
        return [], []
    signals: list[str] = []
    ready: list[str] = []
    lines = ["", "## Model trials", "",
             "Before → now: each pass on any other model in this report's days, then on the one "
             "being tried.", "",
             "| Pass | Trying | Since | Runs | Cost a run | Kept a run | Missed | State |",
             "|---|---|---|---|---|---|---|---|"]
    for name, choice in running.items():
        before, trial = PassSpend(), PassSpend()
        others = set()
        for (other, model), spend in evidence.spend.items():
            if other != name:
                continue
            on_trial = prices.run_as.get(model) == choice.model
            if model in prices.models:
                (trial if on_trial else before).merge(spend)
            if not on_trial and spend.latest.date() > choice.trial_since:
                others.add(model)
        found_before, found = PassFindings(), evidence.findings.get((name, choice.model),
                                                                    PassFindings())
        for (other, model), findings in evidence.findings.items():
            if other == name and model != choice.model:
                found_before.runs += findings.runs
                found_before.kept += findings.kept
        missed = Counter(day >= choice.trial_since for other, day in evidence.misses
                         if other == name)
        over = today - choice.trial_since >= TRIAL
        if over and trial.runs >= TRIAL_RUNS:
            state = "ready to decide"
            ready.append(name)
        elif over:
            state = f"too few runs yet ({trial.runs} of {TRIAL_RUNS})"
        else:
            state = f"day {max((today - choice.trial_since).days, 0) + 1} of {TRIAL.days}"
        lines.append(
            f"| {name} | {choice.model} | {choice.trial_since} | {before.runs} → {trial.runs} | "
            f"{_each(before.cost, before.runs, '$')} → {_each(trial.cost, trial.runs, '$')} | "
            f"{_each(found_before.kept, found_before.runs)} → {_each(found.kept, found.runs)} | "
            f"{missed[False]} → {missed[True]} | {state} |"
        )
        if others and not trial.runs:
            signals.append(
                f"- The {name} pass isn't running on `{choice.model}`: since its trial began it has "
                f"run on {_listed(others)}. Either the session didn't follow `pass_models`, or "
                f"no model in the prices file has `run_as` set to `{choice.model}`.")
    if ready:
        signals.append(f"- The trial of {_listed(ready)} is over: decide whether to keep "
                       f"{'each' if ready[1:] else 'it'}.")
    return lines, signals


def _each(amount: float, runs: int, unit: str = "") -> str:
    """@returns an amount per run, or a dash when there was no run."""
    return f"{unit}{amount / runs:.{2 if unit else 1}f}" if runs else "–"


def _listed(names: Iterable[str]) -> str:
    """@returns names in order, as code."""
    return ", ".join(f"`{name}`" for name in sorted(names))
