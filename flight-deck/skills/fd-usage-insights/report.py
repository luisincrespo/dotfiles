#!/usr/bin/env python3
"""Summarise how the skills are used, from the logs they write and the session transcripts.

Reads, over the last N days: the run log `log_run.py` writes (the rules that changed a run, and
what slipped past), the review pass log `fd-self-review` writes, the Claude Code transcripts (how
often each skill ran, in how many sessions, and the tokens spent under it), those and Codex's logs
(what each model cost in the sessions and their subagents, at the prices kept on this machine), what
local config says of the review passes' models (`trials.py`), and the history of Flight Deck and its
companion (the lessons and trims landed per skill).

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
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional

from codex_logs import CODEX, CODEX_DIR, logs_written_since, read_log as read_codex_log
from log_run import RUN_LOG
from prices import PRICES, Prices, load_prices
from transcripts import (
    CLAUDE_CODE,
    LOAD_MARKERS,
    USAGE_MARKERS,
    Harness,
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


@dataclass
class Run:
    """One transcript being tallied: a session's own work, or a subagent's."""

    id: str
    """The transcript's name."""
    session: str
    """The session's id; for a subagent, that of the session that started it."""
    subagent: Optional[Subagent] = None
    """What a subagent was started for, or None for a session."""
    doing: str = ""
    """What a subagent was doing, once its first response in the report's days has settled it:
    loading a skill later doesn't split it."""
    began: Optional[date] = None
    """The day a review pass began, so midnight doesn't split it."""


@dataclass
class Tally:
    """What one harness's sessions and subagents used."""

    since: datetime
    """The start of the report's days, timezone-aware."""
    prices: Prices
    """What the models cost."""
    evidence: PassEvidence
    """Takes what each review pass cost, over days of its own."""
    spending: dict[Work, Spend] = field(default_factory=lambda: defaultdict(Spend))
    """What each piece of work used in the report's days."""
    counted: set = field(default_factory=set)
    """The ids of the responses counted. A copy of a session repeats its responses under the same
    ids, and a subagent forked from one can repeat its responses too."""

    @property
    def earliest(self) -> datetime:
        """The start of the days either covers."""
        return min(self.since, self.evidence.since)

    def add(self, run: Run, usage: Usage) -> bool:
        """Count one response.

        @param run: the transcript it's in.
        @param usage: the tokens it used, under its skill's current name.
        @returns whether it's new, and in the report's days.
        """
        if usage.response_id in self.counted:
            return False
        if usage.response_id is not None:
            self.counted.add(usage.response_id)
        by_model = usage.context_tokens or usage.output_tokens  # not an error of the harness's
        cost = self.prices.cost(usage) or 0.0
        if by_model and usage.at >= self.evidence.since:
            self.evidence.total += cost
            if only_pass(run.subagent):
                run.began = run.began or usage.at.date()
                self.evidence.add_response(
                    Review(only_pass(run.subagent), usage.model, run.session, run.began), usage,
                    self.prices)
        if usage.at < self.since:
            return False
        if by_model and run.subagent is None:
            self.spending[Work(usage.model)].add(usage, cost)
        elif by_model:
            run.doing = run.doing or subagent_work(run.subagent, usage.skill)
            spend = self.spending[Work(usage.model, run.doing)]
            spend.add(usage, cost)
            spend.runs[(run.subagent.description, run.id)] += cost
        return True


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
    # Local config can be shared between machines, so it can hold a trial Codex runs on another.
    agreed = {CLAUDE_CODE: load_choices(CLAUDE_CODE),
              CODEX: load_choices(CODEX) if CODEX_DIR.is_dir() else ({}, "")}
    evidence = {harness: PassEvidence(evidence_since(choices, until), harness=harness)
                for harness, (choices, _) in agreed.items()}
    activity, in_claude_code = scan_transcripts(since, name, prices, evidence[CLAUDE_CODE])
    in_codex, unread = scan_codex(since, prices, evidence[CODEX])
    edits: dict[str, Counter] = defaultdict(Counter)
    for skill, count in skill_edits(repos, since).items():
        edits[name(skill)] += count
    runs = list(read_log(RUN_LOG))
    passes = list(read_log(PASS_LOG))
    for entry in runs + passes:
        if "skill" in entry:
            entry["skill"] = name(entry["skill"])
    for held in evidence.values():
        add_logs(held, runs, passes)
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
        spending={CLAUDE_CODE: in_claude_code, CODEX: in_codex},
        unread=unread,
        prices=prices,
        trials=[model_trials(evidence[harness], choices, problem, prices, until.date())
                for harness, (choices, problem) in agreed.items()],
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
    """Add what the logs say of the review passes to one harness's evidence on them. Reviews of
    other people's PRs are left out: what they keep is what went out as a comment, which is another
    measure. So are other harnesses' reviews and misses. In a line from before the logs named the
    harness, a review is Claude Code's, and so is a miss with a session; one without can be any
    harness's, so it counts in each.

    @param evidence: the evidence, which says how far back to go.
    @param runs: all the run log's entries.
    @param passes: all the pass log's entries.
    """
    for entry in passes:
        if entry.get("skill") == "fd-pr-review" or entry["_at"] < evidence.since:
            continue
        if entry.get("harness", CLAUDE_CODE.folder) != evidence.harness.folder:
            continue
        for name, result in passes_applied(entry):
            evidence.logged.append((plain(name), str(result.get("model") or ""),
                                    entry["_at"].date(), count_of(result.get("kept"))))
    for run in runs:
        if run.get("skill") == "fd-pr-review" or run["_at"] < evidence.since:
            continue
        harness = run.get("harness") or (CLAUDE_CODE.folder if run.get("session") else "")
        if harness not in ("", evidence.harness.folder):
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
    tally = Tally(since, prices, evidence)
    # Sessions come first, so a response a subagent repeats counts where it was written.
    paths = sorted(transcripts_written_since(tally.earliest),
                   key=lambda path: "subagents" in path.parts)
    for path in paths:
        subagent = subagent_of(path)
        session = path.parts[path.parts.index("subagents") - 1] if subagent else path.stem
        run = Run(path.stem, session, subagent)
        for record in read_records(path, LOAD_MARKERS + USAGE_MARKERS):
            for load in loads_in(record):
                if load.how in ("tool", "command") and load.at >= since:
                    activity[name(load.skill)].run_times.append(load.at)
                    activity[name(load.skill)].sessions.add(path.stem)
            usage = usage_in(record)
            if usage is None:
                continue
            usage = replace(usage, skill=name(usage.skill))
            if tally.add(run, usage):
                activity[usage.skill].output_tokens += usage.output_tokens
                activity[usage.skill].context_tokens += usage.context_tokens
    return activity, tally.spending


def scan_codex(
    since: datetime, prices: Prices, evidence: PassEvidence
) -> tuple[dict[Work, Spend], list[str]]:
    """Tally each model's spend across Codex's logs, which don't say what skill a response is under.

    @param since: the start of the window.
    @param prices: what the models cost.
    @param evidence: takes what each review pass cost, over days of its own.
    @returns what each piece of work used, and what to look at: the logs that couldn't be read.
    """
    tally = Tally(since, prices, evidence)
    # By name is by when each began, so a session comes before what was forked from it.
    paths = sorted(logs_written_since(tally.earliest), key=lambda path: path.name)
    unread: Counter = Counter()
    for path in paths:
        log = read_codex_log(path)
        if log.unread:
            unread[log.unread] += 1
        run = Run(path.stem, log.session, log.subagent)
        for usage in log.responses:
            tally.add(run, usage)
    if not unread:
        return tally.spending, []
    reasons = ", ".join(f"{count} {reason}" for reason, count in sorted(unread.items()))
    return tally.spending, [
        f"- {sum(unread.values())} of {len(paths)} {CODEX.name} logs since "
        f"{tally.earliest:%Y-%m-%d} couldn't be read in full, so some of what they cost isn't "
        f"counted, here or in a trial ({reasons}): teach `codex_logs.py` their form."]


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
    spending: dict[Harness, dict[Work, Spend]],
    prices: Prices,
    unread: Iterable[str] = (),
    trials: Iterable[tuple[list[str], list[str]]] = (),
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
    @param spending: what each piece of work used in each harness, by model.
    @param prices: what the models cost.
    @param unread: what to look at of the logs that couldn't be read.
    @param trials: for each harness, the section on the models being tried and what to look at
        (`model_trials`).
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
        f"## Runs and tokens in {CLAUDE_CODE.name}",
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
        unread, trials = (), ()
    for harness, spent in spending.items():
        lines += spend_tables(harness, spent, prices)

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

    for trial_lines, _ in trials:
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
    signals += price_signals({work.model for spent in spending.values() for work in spent}, prices,
                             until.date())
    signals += unread
    for _, trial_signals in trials:
        signals += trial_signals
    # What's wrong with the config is wrong for every harness.
    signals = list(dict.fromkeys(signals))
    lines += ["", "## Worth a look", ""] + (signals or ["Nothing stands out."])
    return "\n".join(lines) + "\n"


def spend_tables(harness: Harness, spending: dict[Work, Spend], prices: Prices) -> list[str]:
    """Write what each model cost in a harness, and what the subagents' share of it went on.

    @param harness: the harness.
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

    lines = ["", f"## What each model cost in {harness.name}", ""]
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
