"""Which review passes could run on a cheaper model, and how the ones being tried are doing.

Local config's `pass_models` holds what the user agreed to for a pass in one harness, since each has
models of its own: under the harness's folder in Flight Deck's `tools/`, by the pass's file name in
`fd-self-review`'s `passes/` without the extension. A pass that isn't there runs on the session's
model, and may be suggested:

    "pass_models": {
      "<harness>": {
        "<pass>": {"model": "<the name the harness starts a subagent on it by>",
                   "trial_since": "<YYYY-MM-DD, only while it's being tried>"},
        "<pass>": false        stays on the session's model, and isn't suggested again
      }
    }

Trials are suggested and followed in each harness whose sessions can be read, apart from the others.
How the passes did is gathered over days of its own, whatever days the report covers: a trial is set
beside the four weeks before it, less what the harness has deleted of its transcripts since.
"""

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

from log_run import RUN_LOG
from prices import PRICES, Prices, without_speed
from transcripts import CLAUDE_CODE, Harness, Usage

CONFIG = RUN_LOG.parents[1] / "config.json"
TOOLS = Path(__file__).resolve().parents[2] / "tools"
"""A folder for each harness, whose name is what `pass_models` calls it."""
PASSES = Path(__file__).resolve().parents[1] / "fd-self-review" / "passes"
OWN_MODEL = {"architecture", "customer-data"}
"""Passes never suggested: one judges a change as a whole rather than against a list, and what the
other misses can't be taken back."""
LOOK_BACK = timedelta(days=28)
"""How far back a suggestion looks, and how long before a trial the pass is compared with."""
TRIAL = timedelta(days=14)
"""How long a trial lasts."""
LONGEST_TRIAL = timedelta(days=20)
"""How long one lasts when a pass has hardly run, so the third weekly check always ends it: a trial
holds up the next suggestion, and the harness deletes the transcripts from before it."""
TRIAL_REVIEWS = 3
"""Reviews a pass has to run in on the new model before there's much to compare."""
OFFER_REVIEWS = 5
"""Reviews a pass has to run in while a suggestion looks back, to likely reach that in a trial."""
CHEAPER = 0.75
"""The most a model may cost, as a share of what the pass costs now, to be worth the risk."""
WORTH_TRYING = 0.03
"""The least a trial must promise to save, as a share of all the spend, to be worth asking about."""
_PASS_FILE = re.compile(r"(?:^|/)fd-self-review/passes/(?:stack/)?([\w-]+)\.md$")


@dataclass(frozen=True)
class Choice:
    """What the user agreed to for one review pass."""

    model: str = ""
    """The name the harness starts a subagent on the pass's model by, or "" for the session's."""
    trial_since: Optional[date] = None
    """When its trial began, or None when it isn't being tried."""


@dataclass(frozen=True)
class Review:
    """One review's run of a pass on one model: what a session's subagents did of it in a day, since
    a review that loops starts the pass again. Two reviews in one session on one day count as one,
    before a trial and during it alike."""

    name: str
    """The pass."""
    model: str
    """The model it ran on, by its id."""
    session: str
    """The session that started it."""
    day: date
    """The day it began."""


@dataclass
class ReviewCost:
    """What a review's run of a pass cost."""

    now: float = 0.0
    """On the model it ran on, in dollars; 0 when that has no price."""
    elsewhere: Counter = field(default_factory=Counter)
    """What the same tokens would cost on each model a subagent can be started on, by its name."""


@dataclass
class PassEvidence:
    """How the review passes did in one harness since a moment."""

    since: datetime
    """The start of the days it covers, timezone-aware."""
    total: float = 0.0
    """What all the work in those days cost, the passes' and everything else's."""
    reviews: dict[Review, ReviewCost] = field(default_factory=lambda: defaultdict(ReviewCost))
    """What each review's run of a pass cost."""
    logged: list[tuple[str, str, date, int]] = field(default_factory=list)
    """Each time a pass applied in a self-review, by the pass log: the pass, the `pass_models` name
    it ran on or "" for the session's model, the day, and how many findings were kept."""
    misses: list[tuple[str, date]] = field(default_factory=list)
    """Each problem a pass should have caught and didn't: the pass, and the day it surfaced."""
    harness: Harness = CLAUDE_CODE
    """The harness."""

    def add_response(self, review: Review, usage: Usage, prices: Prices) -> None:
        """Count one response of a subagent running a pass.

        @param review: the review it's part of.
        @param usage: the tokens it used.
        @param prices: what the models cost.
        """
        cost = self.reviews[review]
        cost.now += prices.cost(usage) or 0.0
        for name, model in prices.startable(self.harness.folder).items():
            cost.elsewhere[name] += prices.cost(usage, prices.at_speed_of(model, usage.model))


def evidence_since(choices: dict[str, Choice], until: datetime) -> datetime:
    """@returns how far back to look: far enough for a suggestion, and for what a running trial is
    compared with."""
    ages = [until.date() - choice.trial_since for choice in choices.values() if choice.trial_since]
    return until - max(ages, default=timedelta()) - LOOK_BACK


def pass_of(file: str) -> str:
    """@returns the pass a file under the skills folder holds, or "" for any other file, the user's
    own conventions beside the passes included."""
    held = _PASS_FILE.search(file)
    return held[1] if held else ""


def plain(name: str) -> str:
    """@returns a pass's name without its folder: the pass log says `stack/react`, a prompt's path
    gives `react`."""
    return name.rpartition("/")[2]


def load_choices(harness: Harness, path: Path = CONFIG) -> tuple[dict[str, Choice], str]:
    """Read what the user agreed to for each pass in one harness.

    @param harness: the harness.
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
    if not isinstance(held, dict) or not all(isinstance(each, dict) for each in held.values()):
        return {}, "it isn't an object for each harness"
    for folder in held:
        if not (TOOLS / folder).is_dir():
            return {}, f"`{folder}` isn't a harness, one of the folders in `{TOOLS}`"
    choices = {}
    for name, entry in held.get(harness.folder, {}).items():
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


def model_trials(evidence: PassEvidence, choices: dict[str, Choice], problem: str, prices: Prices,
                 today: date) -> tuple[list[str], list[str]]:
    """Say how the trials are going, and suggest one when none is.

    @param evidence: how the passes did, since `evidence_since`.
    @param choices: what the user agreed to.
    @param problem: what's wrong with the choices, when they couldn't be read.
    @param prices: what the models cost.
    @param today: the report's last day.
    @returns the section on the running trials, empty when there are none, and what to look at.
    """
    if problem:
        return [], [f"- `pass_models` in `{CONFIG}` couldn't be read, so no model is suggested and "
                    f"no trial is shown: {problem}."]
    running = {name: choice for name, choice in sorted(choices.items()) if choice.trial_since}
    if not running:
        return [], suggestion(evidence, choices, prices)
    harness = evidence.harness
    names, startable = prices.run_as(harness.folder), prices.startable(harness.folder)

    def ran_as(review: Review) -> Optional[str]:
        return names.get(without_speed(review.model))

    lines = ["", f"## Model trials in {harness.name}", "",
             f"Before → now: each pass in the {LOOK_BACK.days} days before its trial, then on the "
             "model being tried. What was missed covers every review since, whatever its model.",
             "",
             "| Pass | Trying | Since | Reviews | Cost a review | Kept a review | Missed a review "
             "| State |",
             "|---|---|---|---|---|---|---|---|"]
    signals: list[str] = []
    over: list[str] = []
    unfollowed = 0
    for name, choice in running.items():
        since, compared = choice.trial_since, choice.trial_since - LOOK_BACK
        ran = {review: cost for review, cost in evidence.reviews.items() if review.name == name}
        before = {review: cost for review, cost in ran.items()
                  if compared <= review.day < since and ran_as(review) != choice.model}
        after = {review: cost for review, cost in ran.items() if review.day >= since}
        trial = {review: cost for review, cost in after.items()
                 if ran_as(review) == choice.model}
        kept_before = [kept for other, model, day, kept in evidence.logged
                       if other == name and compared <= day < since and model != choice.model]
        kept_after = [(model, kept) for other, model, day, kept in evidence.logged
                      if other == name and day >= since]
        kept_trial = [kept for model, kept in kept_after if model == choice.model]
        age = today - since
        # Each count can miss reviews the other has: two in a session's day, or one never logged.
        enough = max(_reviews(trial), len(kept_trial)) >= TRIAL_REVIEWS
        if choice.model not in startable:
            state = "can't tell"
            unfollowed += 1
            signals.append(f"- The trial of `{name}` in {harness.name} can't be followed: no model "
                           f"in `{PRICES}` has `{choice.model}` as its `run_as` for "
                           f"`{harness.folder}`.")
        elif age >= (TRIAL if enough else LONGEST_TRIAL):
            state = "over" if enough else f"over, under {TRIAL_REVIEWS} reviews"
            over.append(name)
        elif age >= TRIAL:
            state = f"waiting for {TRIAL_REVIEWS} reviews"
        else:
            state = f"day {age.days + 1} of {TRIAL.days}"
        missed = Counter(day >= since for other, day in evidence.misses
                         if other == name and day >= compared)
        lines.append(
            f"| {name} | {choice.model} | {since} | {_reviews(before)} → {_reviews(trial)} | "
            f"{_dollars_each(before, prices)} → {_dollars_each(trial, prices)} | "
            f"{_each(sum(kept_before), len(kept_before))} → "
            f"{_each(sum(kept_trial), len(kept_trial))} | "
            f"{_each(missed[False], len(kept_before))} → {_each(missed[True], len(kept_after))} | "
            f"{state} |"
        )
        # The day it began can hold reviews from before it did.
        strays = [review for review in after if review not in trial and review.day > since]
        if _reviews(strays) > _reviews(trial) and choice.model in startable:
            signals.append(
                f"- The {name} pass has mostly not run on `{choice.model}` since its trial in "
                f"{harness.name} began: {_reviews(strays)} reviews ran it on "
                f"{_code({review.model for review in strays})}. "
                f"Either the sessions didn't follow `pass_models`, or `{choice.model}` starts a "
                f"model now that `{PRICES}` doesn't have.")
    # They were agreed to together, so they're decided together.
    if over and len(over) + unfollowed == len(running):
        signals.append(f"- The trial of {_code(over)} in {harness.name} is over: decide whether to "
                       f"keep {'each' if over[1:] else 'it'}.")
    return lines, signals


def suggestion(evidence: PassEvidence, choices: dict[str, Choice], prices: Prices) -> list[str]:
    """Say which passes are worth trying on a cheaper model.

    @param evidence: how the passes did.
    @param choices: what the user agreed to.
    @param prices: what the models cost.
    @returns the line that says so, or none.
    """
    open_passes = checklist_passes() - set(choices)
    ran: dict[str, dict[Review, ReviewCost]] = defaultdict(dict)
    for review, cost in evidence.reviews.items():
        if review.name in open_passes and review.model in prices.models:
            ran[review.name][review] = cost
    ran = {name: costs for name, costs in ran.items() if _reviews(costs) >= OFFER_REVIEWS}
    startable = prices.startable(evidence.harness.folder)
    if ran and not startable:
        return [f"- No model in `{PRICES}` has a `run_as` for `{evidence.harness.folder}`, so no "
                "cheaper one can be suggested for a review pass: add the models a subagent can be started on."]
    offers = []
    for model in startable:
        moves = {}
        for name, costs in ran.items():
            now = sum(cost.now for cost in costs.values())
            there = sum(cost.elsewhere[model] for cost in costs.values())
            if there <= now * CHEAPER:
                moves[name] = (now, there)
        now = sum(now for now, _ in moves.values())
        there = sum(there for _, there in moves.values())
        if now > there and now - there >= evidence.total * WORTH_TRYING:
            offers.append((there / now, model, sorted(moves), now, there))
    if not offers:
        return []
    # The smallest step down that's worth it, since a dearer model is the safer bet.
    _, model, names, now, there = max(offers)
    listed = f"{', '.join(names[:-1])} and {names[-1]} passes" if names[1:] else f"{names[0]} pass"
    return [
        f"- Worth a trial on `{model}` (`{startable[model]}`) in {evidence.harness.name}: over "
        f"{LOOK_BACK.days} days the {listed} cost ${now:,.2f}, {now / evidence.total:.0%} of your "
        f"spend there. The same tokens at its prices come to ${there:,.2f}, which would take "
        f"{(now - there) / evidence.total:.0%} off the total."
    ]


def _reviews(ran: Iterable[Review]) -> int:
    """@returns how many reviews these are, one that used two models counting once."""
    return len({(review.session, review.day) for review in ran})


def _each(amount: float, reviews: int) -> str:
    """@returns an amount per review, or a dash when there was none."""
    return f"{amount / reviews:.1f}" if reviews else "–"


def _dollars_each(ran: dict[Review, ReviewCost], prices: Prices) -> str:
    """@returns what a review's run cost on average, or a dash when none ran on a model with a
    price."""
    priced = {review: cost.now for review, cost in ran.items() if review.model in prices.models}
    return f"${sum(priced.values()) / _reviews(priced):.2f}" if priced else "–"


def _code(names: Iterable[str]) -> str:
    """@returns names in order, as code."""
    return ", ".join(f"`{name}`" for name in sorted(names))
