"""Cleanup now records each PR merge in the task's ledger, so a task's last merge runs its closing
steps (ticket to Done, follow-ups, worktree removal).

Until now no step recorded merges, so those steps could wait on a merge that was never written down.

On this machine it:
- records the merges in each finished task's ledger (`phase` done) whose units with a PR still read
  `open`: a task was only marked done once every unit's PR had merged, and a ledger kept open for a
  staging or production check couldn't be closed otherwise.
- brings ledgers written before these scripts into the shapes they read. A unit deferred or not
  needed is dropped. A task closed or dropped is done, and so is one left in post-merge or cleanup
  with its last unit merged. A unit whose PR closed unmerged is dropped in a task that's done, and
  in one still under way stays closed, so the task waits for you to say what becomes of it. A
  staging result written as `pass: ...` or `PASS (...)` is a pass, a production check marked done
  or with a time it was checked is done, and one written as plain text in a finished task is marked
  `not recorded`.

What it can't do: a task still under way can have units that merged before this and still read
`open`, which would keep its last merge from counting as the last. It names each one, so you can
check the PR and record its merge. It also names what it couldn't translate, such as a unit status
it doesn't know, or a task closed or dropped with a PR still marked open.
"""

import json
import re

STATUSES = {"pending", "executing", "open", "merged", "closed", "dropped"}
BEFORE_MERGE = {None, "pending", "executing", "open"}
"""A unit not yet merged nor closed; one with no status yet is pending."""
SET_ASIDE = {"deferred", "not_needed"}
"""Older unit statuses for a unit the user set aside: each becomes `dropped`."""
CLOSED = {"closed", "closed-not-merged"}
"""Unit statuses for a PR closed unmerged: `closed`, which waits for the user to say what becomes
of it, until the task is done, when it's `dropped`."""
ENDED = {"closed", "dropped"}
"""Older phases for a task that ended: each becomes `done`."""
PAST_MERGES = {"post-merge", "cleanup"}
"""Older phases a task reached after a merge: `done` once at most one unit is left, and that one's
merge is the one that brought it there."""
_RESULT = re.compile(r"\s*(pass|fail)(?:ed)?\b\W*(.*)", re.I | re.S)


def staging_result(text: str):
    """@returns a staging result written as text (`pass: checkout flow`, `PASS (checkout flow)`) as
    its result and note, or None when it doesn't start with a pass or a fail."""
    found = _RESULT.match(text)
    if not found:
        return None
    note = found[2].strip()
    if note.endswith(")") and "(" not in note:
        note = note[:-1].rstrip()
    return found[1].lower(), note


def bring_up_to_date(ledger: dict) -> list[str]:
    """Translate an older ledger's shapes, and record a finished task's merges, in place. A
    translated unit keeps the status it had as `older_status`.

    @param ledger: the ledger, changed in place.
    @returns what it couldn't settle, each as `unit 3 reads parked`.
    """
    units = [u for u in ledger.get("units") or [] if isinstance(u, dict)]
    left = []
    for unit in units:
        status, label = unit.get("status"), f"unit {unit.get('id')}"
        if status in SET_ASIDE:
            unit["status"], unit["older_status"] = "dropped", status
        elif status in CLOSED and status != "closed":
            unit["status"], unit["older_status"] = "closed", status
        elif status is not None and status not in STATUSES:
            left.append(f"{label} reads `{status}`")
        verified = unit.get("staging_verified")
        kept = verified if isinstance(verified, dict) else {}
        written = kept.get("result") if kept else verified
        if isinstance(written, str) and not (kept and written in ("pass", "fail")):
            found = staging_result(written)
            if found is None:
                left.append(f"{label}'s staging result reads `{written}`")
            else:
                result, note = found
                if note and kept.get("note"):
                    note = f"{kept['note']}; {note}"
                unit["staging_verified"] = {**kept, "result": result, **({"note": note} if note else {})}
    phase = ledger.get("phase")
    unmerged = [u for u in units if u.get("status") in BEFORE_MERGE]
    closed = [u for u in units if u.get("status") == "closed"]
    if phase in ENDED:
        ledger["phase"], ledger["ended_as"] = "done", phase
    elif phase in PAST_MERGES and len(unmerged) <= 1 and not closed:
        ledger["phase"] = "done"
    if ledger.get("phase") == "done":
        for unit in closed:
            unit.setdefault("older_status", "closed")
            unit["status"] = "dropped"
        for unit in unmerged:
            if not unit.get("pr_number"):
                unit["older_status"], unit["status"] = unit.get("status") or "pending", "dropped"
            elif phase in ENDED:
                left.append(f"unit {unit.get('id')} still reads open, PR {unit['pr_number']}")
            else:
                unit["status"] = "merged"
    over = ledger.get("phase") == "done"
    for unit in units:
        checks = unit.get("prod_checks")
        for i, check in enumerate(checks if isinstance(checks, list) else []):
            if isinstance(check, str):
                checks[i] = {"check": check, "result": "not recorded" if over else None}
            elif isinstance(check, dict) and "result" not in check and "done" in check:
                check["result"] = "done" if check.pop("done") else None
            elif isinstance(check, dict) and "result" not in check and check.get("checked_at"):
                seen = check.get("seen")
                check["result"] = seen if isinstance(seen, str) and seen.strip() else "done"
    return left


def record(text: str) -> str:
    """@returns a ledger's text brought up to date, as `bring_up_to_date` says."""
    ledger = json.loads(text)
    bring_up_to_date(ledger)
    return json.dumps(ledger, indent=2) + "\n"


def plan(ctx) -> list:
    """@returns the steps that bring older ledgers up to date and settle finished tasks' units, and
    notes naming what it couldn't settle, and open tasks' units that may have merged unrecorded."""
    folder = ctx.local / "state" / "tasks"
    steps, unsure, left = [], [], []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            ledger = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(ledger, dict):
            continue
        before = json.dumps(ledger, sort_keys=True)
        problems = bring_up_to_date(ledger)
        if problems:
            left.append(f"{path.stem} ({', '.join(problems)})")
        if json.dumps(ledger, sort_keys=True) != before:
            steps += ctx.rewrite(path, record, "its older shapes and its units' merges",
                                 keep_time=True)
        units = [u for u in ledger.get("units") or [] if isinstance(u, dict)]
        opened = [u for u in units if u.get("pr_number") and u.get("status") in BEFORE_MERGE]
        if ledger.get("phase") != "done" and len(units) > 1 and opened:
            unsure.append(f"{path.stem} (" + ", ".join(
                f"unit {u.get('id')}, PR {u['pr_number']}" for u in opened) + ")")
    if unsure:
        steps.append(ctx.tell(
            "these tasks have units still marked open, which may have merged before cleanup recorded "
            "merges: " + "; ".join(unsure) + ". For each PR that merged, run "
            "`~/.claude/skills/fd-deliver/ledger.py unit <ledger> <unit> merged`, or a task's last "
            "merge won't run its last-unit steps"))
    if left:
        steps.append(ctx.tell(
            "these ledgers hold something this couldn't translate, so `flight-deck tasks` lists them "
            "as open until you settle it: " + "; ".join(left) + ". Settle each unit with "
            "`~/.claude/skills/fd-deliver/ledger.py unit <ledger> <unit> merged|dropped`"))
    return steps
