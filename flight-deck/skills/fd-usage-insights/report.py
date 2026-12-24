#!/usr/bin/env python3
"""Summarise how the skills are used, from the logs they write and the session transcripts.

Reads, over the last N days: the run log `log_run.py` writes (the rules that changed a run, and
what slipped past), the review pass log `fd-self-review` writes, the Claude Code transcripts (how
often each skill ran, in how many sessions, and the tokens spent under it), and the history
of Flight Deck and its companion (the lessons and trims landed per skill).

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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional

from log_run import RUN_LOG
from transcripts import (
    LOAD_MARKERS,
    USAGE_MARKERS,
    loads_in,
    parse_time,
    read_records,
    transcripts_written_since,
    usage_in,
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

    def merge(self, other: "SkillActivity") -> None:
        """Add another tally of the same skill to this one.

        @param other: the tally to add.
        """
        self.run_times += other.run_times
        self.sessions |= other.sessions
        self.output_tokens += other.output_tokens
        self.context_tokens += other.context_tokens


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
    activity: dict[str, SkillActivity] = defaultdict(SkillActivity)
    for skill, seen in scan_transcripts(since).items():
        activity[name(skill)].merge(seen)
    edits: dict[str, Counter] = defaultdict(Counter)
    for skill, count in skill_edits(repos, since).items():
        edits[name(skill)] += count
    runs = list(read_log(RUN_LOG))
    passes = [entry for entry in read_log(PASS_LOG) if entry["_at"] >= since]
    for entry in runs + passes:
        if "skill" in entry:
            entry["skill"] = name(entry["skill"])
    report = render(
        since=since,
        until=until,
        only=name(args.skill),
        activity=activity,
        runs=runs,
        passes=passes,
        edits=edits,
        ours=ours,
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


def scan_transcripts(since: datetime) -> dict[str, SkillActivity]:
    """Tally each skill's runs, sessions and tokens across the transcripts.

    @param since: the start of the window.
    @returns each skill's activity; tokens with no skill are under "".
    """
    activity: dict[str, SkillActivity] = defaultdict(SkillActivity)
    for path in transcripts_written_since(since):
        seen: set = set()
        for record in read_records(path, LOAD_MARKERS + USAGE_MARKERS):
            for load in loads_in(record):
                if load.how in ("tool", "command") and load.at >= since:
                    activity[load.skill].run_times.append(load.at)
                    activity[load.skill].sessions.add(path.stem)
            usage = usage_in(record)
            if usage is None or usage.at < since or usage.response_id in seen:
                continue
            if usage.response_id is not None:
                seen.add(usage.response_id)
            activity[usage.skill].output_tokens += usage.output_tokens
            activity[usage.skill].context_tokens += usage.context_tokens
    return activity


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
            for name, result in (entry.get("passes") or {}).items():
                if isinstance(result, dict) and result.get("applied"):
                    totals = pass_totals[PASS_RENAMES.get(name, name)]
                    totals["applied"] += 1
                    totals["raised"] += count_of(result.get("raised"))
                    totals["kept"] += count_of(result.get("kept"))
        lines += ["", "## Review passes", "", f"{len(passes)} reviews logged.", ""]
        lines += ["| Pass | Applied | Raised | Kept |", "|---|---|---|---|"]
        lines += [
            f"| {name} | {t['applied']} | {t['raised']} | {t['kept']} |"
            for name, t in sorted(pass_totals.items(), key=lambda item: -item[1]["applied"])
        ]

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
    lines += ["", "## Worth a look", ""] + (signals or ["Nothing stands out."])
    return "\n".join(lines) + "\n"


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
