"""fd-post-merge-cleanup records each merge in the task ledger, and reads the last unit from it.

A unit's `status` was meant to end `merged`, but no step wrote it, so the steps that wait for a
task's last unit (moving its ticket to Done, raising its follow-ups, removing its worktree) read
statuses that never got there. `ledger.py` now moves a unit's status and refuses a move it can't
make, cleanup records each merge, and `ledger.py landed` says when a task's merges are over.

On this machine it:
- records the merges in each finished task's ledger (`phase` done) whose units with a PR still read
  `open`: a task was only marked done once every unit's PR had merged, and a ledger kept open for a
  staging or production check couldn't be closed otherwise.

What it can't do: a task still under way can have units that merged before this and still read
`open`, which would keep its last merge from counting as the last. It names each one, so you can
check the PR and record its merge.
"""

import json

SETTLED = {"merged", "closed"}


def record_merges(text: str) -> str:
    """@returns a finished ledger with each unit that has a PR, and isn't settled, marked merged."""
    ledger = json.loads(text)
    for unit in ledger.get("units") or []:
        if isinstance(unit, dict) and unit.get("pr_number") and unit.get("status") not in SETTLED:
            unit["status"] = "merged"
    return json.dumps(ledger, indent=2) + "\n"


def plan(ctx) -> list:
    """@returns the steps that settle finished tasks' units, and a note naming open tasks' units
    that may have merged unrecorded."""
    folder = ctx.local / "state" / "tasks"
    steps, unsure = [], []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            ledger = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(ledger, dict):
            continue
        units = [u for u in ledger.get("units") or [] if isinstance(u, dict)]
        opened = [u for u in units if u.get("pr_number") and u.get("status") not in SETTLED]
        if not opened:
            continue
        if ledger.get("phase") == "done":
            steps += ctx.rewrite(path, record_merges, "its units' merges")
        elif len(units) > 1:
            unsure.append(f"{path.stem} (" + ", ".join(
                f"unit {u.get('id')}, PR {u['pr_number']}" for u in opened) + ")")
    if unsure:
        steps.append(ctx.tell(
            "these tasks have units still marked open, which may have merged before cleanup recorded "
            "merges: " + "; ".join(unsure) + ". For each PR that merged, run "
            "`~/.claude/skills/fd-deliver/ledger.py unit <ledger> <unit> merged`, or a task's last "
            "merge won't run its last-unit steps"))
    return steps
