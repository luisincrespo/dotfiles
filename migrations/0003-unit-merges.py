"""fd-post-merge-cleanup records each merge in the task ledger, and reads the last unit from it.

A unit's `status` was meant to end `merged`, but no step wrote it, so the steps that wait for a
task's last unit (moving its ticket to Done, raising its follow-ups, removing its worktree) read
statuses that never got there. `ledger.py` now moves a unit's status and refuses a move it can't
make, cleanup records each merge, and `ledger.py landed` says when a task's merges are over.

On this machine it changes nothing. A task already under way can have units that merged before
this and still read `open`: its last merge would then never count as the last. It names each one,
so you can check the PR and record its merge.
"""

import json


def plan(ctx) -> list:
    """@returns a note naming the units of open tasks that may have merged unrecorded."""
    folder = ctx.local / "state" / "tasks"
    found = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            ledger = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(ledger, dict) or ledger.get("phase") == "done":
            continue
        opened = [u for u in ledger.get("units") or []
                  if isinstance(u, dict) and u.get("status") == "open" and u.get("pr_number")]
        if len(ledger.get("units") or []) > 1 and opened:
            found.append(f"{path.stem} (" + ", ".join(
                f"unit {u.get('id')}, PR {u['pr_number']}" for u in opened) + ")")
    if not found:
        return []
    return [ctx.tell(
        "these tasks have units still marked open, which may have merged before cleanup recorded "
        "merges: " + "; ".join(found) + ". For each PR that merged, run "
        "`~/.claude/skills/fd-deliver/ledger.py unit <ledger> <unit> merged`, or a task's last "
        "merge won't run its last-unit steps")]
