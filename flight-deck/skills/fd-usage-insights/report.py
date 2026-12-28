#!/usr/bin/env python3
"""Summarise how the skills are used, from the logs they write and the session transcripts.

Reads, over the last N days: the run log `log_run.py` writes (the rules that changed a run, and
what slipped past), the review pass log `fd-self-review` writes, the Claude Code transcripts (how
often each skill ran, in how many sessions, the tokens spent under it, and what each model cost in
the sessions and their subagents, at the prices kept on this machine), what local config says of the
review passes' models (`trials.py`), and the history of Flight Deck and its companion (the lessons
and trims landed per skill).

Usage:
    report.py [--days N] [--skill NAME] [--out FILE]

Prints Markdown, or writes it to FILE. With --skill, keeps only what concerns that skill.
"""

import argparse
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional

from log_run import RUN_LOG
from prices import PRICES, Prices, load_prices
from transcripts import (
    HARNESS,
    HARNESS_NAME,
    LOAD_MARKERS,
    USAGE_MARKERS,
    Subagent,
    Usage,
    loads_in,
    parse_time,
    read_records,
    subagent_of,
    transcripts_written_since,
    usage_in,
)
from trials import (
    PassEvidence,
    Review,
    evidence_since,
    load_choices,
    model_trials,
    pass_of,
    plain,
)

PASS_LOG = RUN_LOG.parent / "review-passes.jsonl"
PLATFORM = Path(__file__).resolve().parents[2]
"""Flight Deck's folder: a repo of its own, or a folder in a larger one."""
SKILL_FOLDERS = ("skills", "tools/claude/skills")
LOGGING_MARKER = "fd-refs/run-log.md"
"""What a skill's `SKILL.md` says when it logs its runs."""
COVERAGE_RUNS = 3
"""Runs since logging began, with none logged, that mean a skill isn't logging."""
UNIT_LOGGERS = {"fd-maintain", "fd-land", "fd-own", "fd-pr-merge"}
"""Skills that skip logging the invocations where nothing happened, by design."""
RENAMES = {"maintain-dotfiles": "fd-land"}
"""Skills renamed outright, old name to new (flight-deck migration 0005)."""
PASS_RENAMES = {"design": "architecture", "docs": "written-docs"}
"""Review passes renamed, old name to new (flight-deck migration 0010): the logs keep the name each
run logged, so a pass's runs from before count under its new one."""
SHARED_FILES = {f"{skill}/refs/{name}.md": f"fd-refs/{name}.md" for skill, names in (
    ("fd-deliver", ("breakdown", "harness", "ledger", "self-educate", "shared-checkout",
                    "sibling-sessions", "ticket-status")),
    ("fd-usage-insights", ("run-log",))) for name in names}
"""The files the skills share, where they were to where they are (flight-deck migration 0011)."""
REPEATED_MISS = 2
"""Misses of one file that make a pattern, not an accident."""
IDLE_PASS_RUNS = 5
"""Runs a pass can apply and keep nothing before that's worth a look."""
PRICES_AGE = timedelta(days=90)
"""How old prices get before they're worth looking up again."""
COSTLIEST = 3
"""How many of a kind of work's subagents the report names."""


def current_file(name: str) -> str:
    """@returns a skill file's name as it is now: a review pass's under its new name (`PASS_RENAMES`),
    a shared file's in its new folder (`SHARED_FILES`), any other as it is."""
    for old, new in SHARED_FILES.items():
        if name == old or name.endswith(f"/{old}"):
            return name[:-len(old)] + new
    folder, _, base = name.rpartition("/")
    if folder.endswith("fd-self-review/passes") and base.endswith(".md"):
        return f"{folder}/{PASS_RENAMES.get(base[:-3], base[:-3])}.md"
    return name

@dataclass
class SkillActivity:
    """What the transcripts show of one skill."""

    run_times: list = field(default_factory=list)
    """When it was invoked, by the `Skill` tool or a slash command."""
    sessions: set = field(default_factory=set)
    """The transcripts it ran in."""
    output_tokens: int = 0
    """Tokens written by responses attributed to it."""
    context_tokens: int = 0
    """Tokens of context read by responses attributed to it."""


@dataclass
class Spend:
    """What one model used on one kind of work."""

    responses: int = 0
    """How many responses it wrote."""
    context_tokens: int = 0
    """Tokens of context they read."""
    output_tokens: int = 0
    """Tokens they wrote."""
    cost: float = 0.0
    """What they cost in dollars, for a model that has a price."""
    runs: Counter = field(default_factory=Counter)
    """The cost of each subagent that did it, by description and transcript; empty for a session."""

    def add(self, usage: Usage, cost: float) -> None:
        """Count one response.

        @param usage: the tokens it used.
        @param cost: what it cost.
        """
        self.responses += 1
        self.context_tokens += usage.context_tokens
        self.output_tokens += usage.output_tokens
        self.cost += cost

    def merge(self, other: "Spend") -> None:
        """Add another tally's totals to this one's. Its runs stay with the work they did.

        @param other: the tally to add.
        """
        self.responses += other.responses
        self.context_tokens += other.context_tokens
        self.output_tokens += other.output_tokens
        self.cost += other.cost


@dataclass(frozen=True)
class Work:
    """Who did some work, and for what: what `Spend` is tallied by."""

    model: str
    """The model."""
    subagent: str = ""
    """What a subagent was doing (`subagent_work`), or "" for a session's own work."""


def subagent_work(subagent: Subagent, skill: str) -> str:
    """Name what a subagent was doing, by the most telling thing known of it.

    @param subagent: the subagent.
    @param skill: the skill its first response is attributed to, or "" when none.
    @returns the review pass it ran, else the skill, else its type.
    """
    if len(subagent.passes) > 1:
        return "several passes"
    return f"{only_pass(subagent)} pass" if subagent.passes else skill or subagent.kind


def only_pass(subagent: Optional[Subagent]) -> str:
    """@returns the review pass a subagent ran, by its current name, or "" for a session's own work
    and for a subagent that ran none or several."""
    if subagent is None or len(subagent.passes) != 1:
        return ""
    return PASS_RENAMES.get(subagent.passes[0], subagent.passes[0])


def main(argv: list[str]) -> int:
    """Write the report the command line asks for.

    @param argv: the arguments, without the program name.
    @returns the exit status.
    """
    parser = argparse.ArgumentParser(description="Summarise how the skills are used.")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--skill", default="")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    until = datetime.now(timezone.utc)
    since = until - timedelta(days=args.days)
    repos = platform_repos()
    ours = our_skills(repos)
    name = renamed(ours)
    prices = load_prices()
    choices, choices_problem = load_choices()
    evidence = PassEvidence(evidence_since(choices, until))
    activity, spending = scan_transcripts(since, name, prices, evidence)
    edits: dict[str, Counter] = defaultdict(Counter)
    for skill, count in skill_edits(repos, since).items():
        edits[name(skill)] += count
    runs = list(read_log(RUN_LOG))
    passes = list(read_log(PASS_LOG))
    for entry in runs + passes:
        if "skill" in entry:
            entry["skill"] = name(entry["skill"])
    add_logs(evidence, runs, passes)
    passes = [entry for entry in passes if entry["_at"] >= since]
    report = render(
        since=since,
        until=until,
        only=name(args.skill),
        activity=activity,
        runs=runs,
        passes=passes,
        edits=edits,
        ours=ours,
        spending=spending,
        prices=prices,
        trials=model_trials(evidence, choices, choices_problem, prices, until.date()),
    )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
    else:
        sys.stdout.write(report)
    return 0


def git_out(repo: Path, *args: str) -> str:
    """@returns what a git command in `repo` prints, or "" when it fails."""
    run = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return run.stdout.strip() if run.returncode == 0 else ""


def platform_repos() -> list[Path]:
    """Locate Flight Deck's folder and its private companion, the way `install.sh` does: the
    companion sits beside the main checkout of the repo the folder is in.

    @returns the ones checked out on this machine.
    """
    common = git_out(PLATFORM, "rev-parse", "--git-common-dir")
    main = (PLATFORM / common).resolve().parent if common else PLATFORM
    private = Path(os.environ.get("DOTFILES_PRIVATE", main.parent / "dotfiles-private"))
    platform = [PLATFORM] if git_out(PLATFORM, "rev-parse", "--is-inside-work-tree") == "true" else []
    return platform + ([private] if (private / ".git").exists() else [])


def our_skills(repos: Iterable[Path]) -> dict[str, bool]:
    """Name the skills Flight Deck and its companion hold, and say which log their runs.

    @param repos: the repos.
    @returns each skill's folder name, with whether its `SKILL.md` points at the run log.
    """
    return {
        skill.parent.name: LOGGING_MARKER in skill.read_text(encoding="utf-8")
        for repo in repos
        for folder in SKILL_FOLDERS
        for skill in (repo / folder).glob("*/SKILL.md")
    }


def renamed(ours: dict[str, bool]) -> Callable[[str], str]:
    """Map a skill's name from before a rename to its name now: the fd- prefix (flight-deck
    migration 0001), or one in `RENAMES`.

    Logs, transcripts and history from before the rename name the skills the old way, and a report
    over a window that spans it should count one skill once.

    @param ours: the skills Flight Deck and its companion hold now.
    @returns a function giving a skill's current name: its new name when that's one of ours and the
        old one isn't, else the name as given.
    """
    def current(name: str) -> str:
        if not name or name in ours:
            return name
        new = RENAMES.get(name, f"fd-{name}")
        return new if new in ours else name
    return current


def read_log(path: Path) -> Iterator[dict]:
    """Yield a JSONL log's entries, each with its time under `_at`.

    @param path: the log; a missing one yields nothing.
    @returns an iterator over the entries whose `at` time, or failing that `date`, parses.
    """
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
            at = entry_time(entry.get("at") or entry.get("date"))
        except (json.JSONDecodeError, AttributeError):
            continue  # a hand-written line that didn't parse
        if at is not None:
            entry["_at"] = at
            yield entry


def entry_time(value: object) -> Optional[datetime]:
    """Read a log entry's time, as written by hand or by a script.

    @param value: an ISO 8601 time, or a `YYYY-MM-DD` date, which counts as its last second.
    @returns the time, in UTC when it gives no zone, or None when it isn't one.
    """
    if not isinstance(value, str):
        return None
    try:
        at = parse_time(value if "T" in value else f"{value}T23:59:59Z")
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def add_logs(evidence: PassEvidence, runs: list[dict], passes: list[dict]) -> None:
    """Add what the logs say of the review passes to the evidence on them. Reviews of other people's
    PRs are left out: what they keep is what went out as a comment, which is another measure. So
    are other harnesses' reviews; a line from before the log named the harness counts.

    @param evidence: the evidence, which says how far back to go.
    @param runs: all the run log's entries.
    @param passes: all the pass log's entries.
    """
    for entry in passes:
        if entry.get("skill") == "fd-pr-review" or entry["_at"] < evidence.since:
            continue
        if entry.get("harness", HARNESS) != HARNESS:
            continue
        for name, result in passes_applied(entry):
            evidence.logged.append((plain(name), str(result.get("model") or ""),
                                    entry["_at"].date(), count_of(result.get("kept"))))
    for run in runs:
        if run.get("skill") == "fd-pr-review" or run["_at"] < evidence.since:
            continue
        for miss in run.get("misses", []):
            missed_by = pass_of(current_file(miss.get("should_have", "")))
            if missed_by:
                evidence.misses.append((missed_by, run["_at"].date()))


def passes_applied(entry: dict) -> list[tuple[str, dict]]:
    """@returns the passes that applied in a review, by their current names, with what the pass log
    says of each."""
    passes = entry.get("passes")
    return [(PASS_RENAMES.get(name, name), result)
            for name, result in (passes.items() if isinstance(passes, dict) else ())
            if isinstance(result, dict) and result.get("applied")]


def scan_transcripts(
    since: datetime, name: Callable[[str], str], prices: Prices, evidence: PassEvidence
) -> tuple[dict[str, SkillActivity], dict[Work, Spend]]:
    """Tally each skill's runs, sessions and tokens, and each model's spend, across the transcripts.

    @param since: the start of the window.
    @param name: gives a skill's current name (`renamed`).
    @param prices: what the models cost.
    @param evidence: takes what each review pass cost, over days of its own.
    @returns each skill's activity, with tokens under no skill under "", and what each piece of
        work used.
    """
    activity: dict[str, SkillActivity] = defaultdict(SkillActivity)
    spending: dict[Work, Spend] = defaultdict(Spend)
    # A copy of a session repeats its responses under the same ids, and a subagent forked from one
    # repeats the response that forked it. Sessions come first, so each counts where it was written.
    counted: set = set()
    earliest = min(since, evidence.since)
    paths = sorted(transcripts_written_since(earliest), key=lambda path: "subagents" in path.parts)
    for path in paths:
        subagent = subagent_of(path)
        # Both settled by its first response: loading a skill later, or midnight, doesn't split it.
        doing, began = "", None
        for record in read_records(path, LOAD_MARKERS + USAGE_MARKERS):
            for load in loads_in(record):
                if load.how in ("tool", "command") and load.at >= since:
                    activity[name(load.skill)].run_times.append(load.at)
                    activity[name(load.skill)].sessions.add(path.stem)
            usage = usage_in(record)
            if usage is None or usage.at < earliest or usage.response_id in counted:
                continue
            if usage.response_id is not None:
                counted.add(usage.response_id)
            by_model = usage.context_tokens or usage.output_tokens  # not an error of the harness's
            cost = prices.cost(usage) or 0.0
            if by_model and usage.at >= evidence.since:
                evidence.total += cost
                if only_pass(subagent):
                    began = began or usage.at.date()
                    session = path.parts[path.parts.index("subagents") - 1]
                    evidence.add_response(
                        Review(only_pass(subagent), usage.model, session, began), usage, prices)
            if usage.at < since:
                continue
            skill = name(usage.skill)
            activity[skill].output_tokens += usage.output_tokens
            activity[skill].context_tokens += usage.context_tokens
            if not by_model:
                continue
            if subagent is None:
                spending[Work(usage.model)].add(usage, cost)
                continue
            doing = doing or subagent_work(subagent, skill)
            work = Work(usage.model, doing)
            spending[work].add(usage, cost)
            spending[work].runs[(subagent.description, path.stem)] += cost
    return activity, spending


def skill_edits(repos: Iterable[Path], since: datetime) -> dict[str, Counter]:
    """Count the commits that changed each skill, as lessons or trims.

    @param repos: Flight Deck and its companion.
    @param since: the start of the window.
    @returns each skill's counts under "lessons" and "trims".
    """
    edits: dict[str, Counter] = defaultdict(Counter)
    for repo in repos:
        # Git names files from the top of the repo; Flight Deck's are named from its folder, as
        # they were before it had one.
        prefix = git_out(repo, "rev-parse", "--show-prefix")
        log = subprocess.run(
            ["git", "-C", str(repo), "log", f"--since={since.isoformat()}", "--name-only",
             "--format=%x1e%s"],
            capture_output=True, text=True, check=True,
        ).stdout
        for commit in log.split("\x1e")[1:]:
            subject, *files = commit.strip().splitlines()
            files = [path.removeprefix(prefix) for path in files]
            kind = "trims" if subject.startswith("Trim") else "lessons"
            for skill in {skill_of(path) for path in files} - {""}:
                edits[skill][kind] += 1
    return edits


def skill_of(path: str) -> str:
    """Name the skill a repo path belongs to.

    @param path: a path relative to Flight Deck's folder or its companion.
    @returns the skill's folder name, or "" when the path is in none.
    """
    for folder in SKILL_FOLDERS:
        if path.startswith(f"{folder}/") and path.count("/") > folder.count("/") + 1:
            return path[len(folder) + 1:].split("/")[0]
    return ""


def concerns(only: str, *names: str) -> bool:
    """Say whether an entry is about the skill a report is limited to.

    @param only: the skill the report is limited to, or "" for all.
    @param names: the entry's skill names or skill-relative file paths.
    @returns True when the report isn't limited, or any name is that skill or a file in it.
    """
    return not only or any(name == only or name.startswith(f"{only}/") for name in names)


def render(
    *,
    since: datetime,
    until: datetime,
    only: str,
    activity: dict[str, SkillActivity],
    runs: list[dict],
    passes: list[dict],
    edits: dict[str, Counter],
    ours: dict[str, bool],
    spending: dict[Work, Spend],
    prices: Prices,
    trials: tuple[list[str], list[str]] = ([], []),
) -> str:
    """Write the report.

    @param since: the start of the window.
    @param until: its end.
    @param only: the one skill to report on, or "" for all.
    @param activity: each skill's activity in the transcripts.
    @param runs: all the run log's entries, which date when logging began.
    @param passes: the pass log's entries in the window.
    @param edits: each skill's lessons and trims landed in the window.
    @param ours: the skills Flight Deck and its companion hold, with whether each logs its runs.
    @param spending: what each piece of work used, by model.
    @param prices: what the models cost.
    @param trials: the section on the models being tried, and what to look at (`model_trials`).
    @returns the report, in Markdown.
    """
    log_start = min((run["_at"] for run in runs), default=None)
    runs = [run for run in runs if run["_at"] >= since]
    if only:
        passes = [entry for entry in passes if entry.get("skill") == only]
    logged = Counter(run.get("skill", "") for run in runs)
    activity = {**{skill: SkillActivity() for skill in logged}, **activity}
    lines = [
        f"# Skill usage{f' of {only}' if only else ''}, "
        f"{since:%Y-%m-%d} to {until:%Y-%m-%d}",
        "",
        "## Runs and tokens",
        "",
        "| Skill | Runs | Sessions | Logged runs | Output tokens | Context tokens |",
        "|---|---|---|---|---|---|",
    ]
    by_tokens = sorted(activity.items(), key=lambda item: -item[1].context_tokens)
    for skill, seen in by_tokens:
        if concerns(only, skill) and (seen.context_tokens or skill in ours or logged.get(skill)):
            lines.append(
                f"| {skill or '(no skill)'} | {len(seen.run_times)} | {len(seen.sessions)} | "
                f"{logged.get(skill, 0)} | {tokens(seen.output_tokens)} | "
                f"{tokens(seen.context_tokens)} |"
            )

    if only:
        spending = {}  # the transcripts seldom say which skill started a subagent
        trials = ([], [])
    lines += spend_tables(spending, prices)

    hits: Counter = Counter()
    # A miss or hit logged against a pass's old file counts against its new one.
    latest_change: dict[tuple, str] = {}
    misses: dict[str, list[dict]] = defaultdict(list)
    for run in runs:
        for hit in run.get("hits", []):
            if concerns(only, run.get("skill", ""), hit.get("file", "")):
                key = (current_file(hit.get("file", "")), hit.get("rule", ""))
                hits[key] += 1
                latest_change[key] = hit.get("changed", "")
        for miss in run.get("misses", []):
            if concerns(only, run.get("skill", ""), miss.get("should_have", "")):
                misses[current_file(miss.get("should_have", ""))].append(miss)

    lines += ["", "## Rules that changed a run", ""]
    if hits:
        lines += ["| File | Rule | Times | Latest change |", "|---|---|---|---|"]
        lines += [
            f"| {file} | {cell(rule)} | {count} | {cell(latest_change[(file, rule)])} |"
            for (file, rule), count in hits.most_common()
        ]
    else:
        lines.append("None logged.")

    lines += ["", "## What slipped past", ""]
    if misses:
        lines += ["| Should have caught it | Times | Caught by | Not captured | Latest |",
                  "|---|---|---|---|---|"]
        for should_have, found in sorted(misses.items(), key=lambda item: -len(item[1])):
            by = ", ".join(f"{who} {n}" for who, n in Counter(m.get("by") for m in found).items())
            uncaptured = sum(1 for m in found if not m.get("captured"))
            lines.append(
                f"| {should_have or '(nothing covers it)'} | {len(found)} | {by} | {uncaptured} | "
                f"{cell(found[-1].get('what', ''))} |"
            )
    else:
        lines.append("None logged.")

    pass_totals: dict[str, Counter] = defaultdict(Counter)
    if passes:
        for entry in passes:
            for name, result in passes_applied(entry):
                totals = pass_totals[name]
                totals["applied"] += 1
                totals["raised"] += count_of(result.get("raised"))
                totals["kept"] += count_of(result.get("kept"))
        lines += ["", "## Review passes", "", f"{len(passes)} reviews logged.", ""]
        lines += ["| Pass | Applied | Raised | Kept |", "|---|---|---|---|"]
        lines += [
            f"| {name} | {t['applied']} | {t['raised']} | {t['kept']} |"
            for name, t in sorted(pass_totals.items(), key=lambda item: -item[1]["applied"])
        ]

    trial_lines, trial_signals = trials
    lines += trial_lines
    lines += ["", "## Skill edits landed", "", "| Skill | Lessons | Trims |", "|---|---|---|"]
    lines += [
        f"| {skill} | {count['lessons']} | {count['trims']} |"
        for skill, count in sorted(edits.items(), key=lambda item: -item[1]["lessons"])
        if concerns(only, skill)
    ]

    logging_runs = {
        skill: seen.run_times
        for skill, seen in activity.items()
        if ours.get(skill) and concerns(only, skill)
    }
    if log_start is None:
        total = sum(len(times) for times in logging_runs.values())
        signals = (
            [f"- Skills that log their runs ran {total} times, and none was logged."]
            if total
            else []
        )
    else:
        signals = [
            f"- `{skill}` ran {count} times since the run log's first entry and logged none: "
            "its runs aren't being logged, so the log says nothing about it yet."
            for skill, times in logging_runs.items()
            for count in [sum(1 for at in times if at >= log_start)]
            if count >= COVERAGE_RUNS and not logged.get(skill)
        ]
        signals += [
            f"- `{skill}` logged {logged[skill]} of its {count} runs since the run log's first "
            "entry: read its zero-hit rules with that in mind."
            for skill, times in logging_runs.items()
            for count in [sum(1 for at in times if at >= log_start)]
            if skill not in UNIT_LOGGERS and 0 < logged.get(skill, 0) < count / 2
        ]
    signals += [
        f"- `{should_have or '(nothing covers it)'}` missed {len(found)} times, "
        f"{sum(1 for m in found if not m.get('captured'))} not captured as an edit."
        for should_have, found in misses.items()
        if len(found) >= REPEATED_MISS
    ]
    signals += [
        f"- Review pass `{name}` applied {t['applied']} times and kept nothing."
        for name, t in pass_totals.items()
        if t["applied"] >= IDLE_PASS_RUNS and not t["kept"]
    ]
    signals += price_signals({work.model for work in spending}, prices, until.date())
    signals += trial_signals
    lines += ["", "## Worth a look", ""] + (signals or ["Nothing stands out."])
    return "\n".join(lines) + "\n"


def spend_tables(spending: dict[Work, Spend], prices: Prices) -> list[str]:
    """Write what each model cost, and what the subagents' share of it went on.

    @param spending: what each piece of work used.
    @param prices: what the models cost.
    @returns the lines, or none when no model was used.
    """
    if not spending:
        return []
    by_place: dict[tuple, Spend] = defaultdict(Spend)
    for work, spend in spending.items():
        by_place[(work.model, "subagents" if work.subagent else "sessions")].merge(spend)
    by_work = {(work.subagent, work.model): spend for work, spend in spending.items()
               if work.subagent}
    unpriced = {work.model for work in spending} - set(prices.models)
    total = sum(spend.cost for spend in spending.values())

    def cost_and_share(model: str, spend: Spend) -> str:
        if model not in prices.models:
            return "no price | –"
        share = spend.cost / total if total else 0
        return f"{dollars(spend.cost)} | {'<1%' if 0 < share < 0.005 else f'{share:.0%}'}"

    def costliest(item: tuple[tuple, Spend]) -> tuple:
        return (-item[1].cost, -item[1].context_tokens)

    lines = ["", f"## What each model cost in {HARNESS_NAME}", ""]
    if len(unpriced) == len({work.model for work in spending}):
        lines.append("Tokens only: there's no price for any of these models yet, as *Worth a look* "
                     "says.")
    else:
        but = ", not counting the models with no price" if unpriced else ""
        lines.append(f"About {dollars(total)}{but}, at list prices checked on {prices.checked}. A "
                     "subscription doesn't bill you this: it's for comparing work.")
    lines += ["", "| Model | Where | Responses | Context tokens | Output tokens | Cost | Share |",
              "|---|---|---|---|---|---|---|"]
    lines += [
        f"| {model} | {place} | {spend.responses} | {tokens(spend.context_tokens)} | "
        f"{tokens(spend.output_tokens)} | {cost_and_share(model, spend)} |"
        for (model, place), spend in sorted(by_place.items(), key=costliest)
    ]
    if by_work:
        lines += ["", "### What your subagents did", "",
                  "| Work | Model | Subagents | Context tokens | Cost | Share | Costliest |",
                  "|---|---|---|---|---|---|---|"]
        for (work, model), spend in sorted(by_work.items(), key=costliest):
            costliest_runs = "" if model in unpriced else ", ".join(
                f"{cell(description) or 'unnamed'} ({dollars(cost)})"
                for (description, _), cost in spend.runs.most_common(COSTLIEST)
            )
            lines.append(
                f"| {cell(work)} | {model} | {len(spend.runs)} | {tokens(spend.context_tokens)} | "
                f"{cost_and_share(model, spend)} | {costliest_runs} |"
            )
    return lines


def price_signals(models: set[str], prices: Prices, today: date) -> list[str]:
    """Say which prices to look up before trusting the costs.

    @param models: the models used.
    @param prices: what the models cost.
    @param today: the report's last day.
    @returns a line for each model with no price, and one when the prices are old.
    """
    if models and prices.problem:
        return [f"- Your model prices couldn't be read, so no cost is counted. `{PRICES}`: "
                f"{prices.problem}."]
    signals = [
        f"- `{model}` has no price, so its cost isn't counted: look it up on its vendor's price "
        f"page and add it to `{PRICES}`."
        for model in sorted(models - set(prices.models))
    ]
    if models and prices.checked is not None and today - prices.checked > PRICES_AGE:
        signals.append(f"- Your model prices are from {prices.checked}: look them up again.")
    return signals


def dollars(amount: float) -> str:
    """@returns an amount in dollars, with cents only below $100."""
    if 0 < amount < 0.01:
        return "<$0.01"
    return f"${amount:,.0f}" if amount >= 100 else f"${amount:.2f}"


def count_of(value: object) -> int:
    """Read a count from a hand-written log entry.

    @param value: the logged value.
    @returns it when it's a whole number, else 0.
    """
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def tokens(count: int) -> str:
    """Format a token count briefly.

    @param count: the count.
    @returns it in thousands or millions, e.g. "1.2M".
    """
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1_000:
        return f"{count / 1_000:.0f}k"
    return str(count)


def cell(text: str) -> str:
    """Make text safe for a Markdown table cell.

    @param text: the text.
    @returns it on one line, with pipes escaped.
    """
    return " ".join(str(text).split()).replace("|", "\\|")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
