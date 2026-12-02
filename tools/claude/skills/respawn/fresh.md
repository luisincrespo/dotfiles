# Fresh copy (`--fresh`)

The agents list can show a background session as completed while it still has work: its state in
`claude agents --json --all` is `done`, though it still has a pid. Sending it a message doesn't move
it back. A fresh copy is a new session that resumes the same conversation (`claude --bg --resume
<id> --fork-session`), so it lists as active, and it removes the old one once it has taken over.

## What the copy gets

| | |
|---|---|
| The conversation, so everything the session knew | Yes: the fork resumes its transcript |
| Ledgers and state on disk (`deliver`'s, `pr-review`'s, a skill's cache) | Yes: they're keyed by task or PR, not by session |
| Its name | No: a fork names itself. The copy sets the old name again |
| Monitors, wakeups, crons, background commands, workflows | No: they belong to the old session. The copy re-arms them |
| Files in the old job folder's `tmp/` | Only until the old session is removed, so the copy copies them first |

## From the session itself (`/respawn --fresh`)

1. Write the handoff note as Step 1 says, and add the `tmp/` files the work still needs.
2. Stop what this session runs, so it doesn't run beside the copy's re-arms: a pending wakeup
   (`ScheduleWakeup` with `stop: true`), cron jobs (`CronDelete`), monitors and background commands
   (`TaskStop`). A workflow stays in the note by its run id.
3. Run `bash <skill folder>/fresh.sh` with `run_in_background: true`, and end the turn in a line:
   `Handing over to a fresh copy; it removes this session once it has picked up.`
4. On its notice: `FRESH STARTED` → reply in a line naming the copy, and do nothing else, since the
   copy stops this session. `FRESH FAILED` → quote it, re-arm what step 2 stopped, and keep the
   note for a retry.

## For another session (`/respawn --fresh <name or id>`)

From the dashboard or any session, for one that's idle. No note gets written: the copy holds the
whole conversation, so it rebuilds what to re-arm from its own history. Run `bash <skill
folder>/fresh.sh <name or id>` and report its last line. A session still working (state `working`)
is asked to run `/respawn --fresh` itself instead, so it can write its note and stop its own work.

## Pickup (in the copy)

1. Copy the note, if there is one, and the `tmp/` files it lists into your own
   `$CLAUDE_JOB_DIR/tmp/`.
2. Stop the old session (`claude stop <old id>`), then remove it (`claude rm <old id>`). Its
   conversation stays under `claude --resume`, but its job folder goes, which is why step 1 comes
   first. Doing it now, before any re-arm, keeps two sessions from running the same loops.
3. Take its name with the `session-name` skill, replacing the one the fork gave itself.
4. Re-arm from the note, or without one from your own history: each Monitor with no later stop or
   expiry notice, with its recorded arguments; the last self-paced wakeup (a fork gets no crons, so
   always reschedule it); cron jobs; workflows, relaunched with `resumeFromRunId`; and the worktree,
   by `cd` back into it. Background commands the old session ran stop with it: start again only
   the ones the task still needs.
5. Carry on with the task in progress, and report in a line: the old id, and what you re-armed.

Self-educate as Step 4 says: a row of the table above that proved wrong is the likeliest find.
