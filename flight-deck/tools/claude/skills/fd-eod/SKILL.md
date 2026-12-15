---
name: fd-eod
description: >-
  End the day for this Claude Code session, or every background session: reach a good stopping
  point, stop everything it has running (self-paced loops, crons, monitors, background tasks,
  workflows), and leave a summary of where things stand, then wait until the user says they're
  back, when it re-arms what it stopped and picks up from its next step. Use for "eod", "let's
  pause for the day", "stop at a good point and summarize", "I'm back". --all fans out to every
  background session; --back resumes. Claude Code only.
---

# fd-eod — stop for the day, pick up tomorrow

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

End of day means **everything stops until the user says they're back**: no overnight watches, no
loops waking up, no questions piling up. What makes that cheap is a note written at the stop, so
coming back is one message instead of re-explaining the day.

The skill's own folder is the base dir for the relative paths below. Under any harness but Claude
Code, say this skill drives Claude Code's loop, cron and messaging tools, and stop.

## Args

- `--all`: fleet mode, see `## Fleet mode`. Without it, only this session stops.
- `--back`: the user is back; see `## Coming back`. With `--all`, every session resumes.

## Stopping

**A finished session has nothing to pause.** When its task is done (its last turn ended on
`result:`), nothing is in flight, and step 3 would find nothing running, it writes no note: it says
so in a line and ends on `result:` again. A `needs input:` line would put it back on the user's list
as waiting, and a note would have `--back --all` wake it for nothing. One still running a watch is
paused like any other.

1. **Reach a good stopping point.** Finish the step you're on, and start nothing new. A step that
   can't finish soon stops at its last clean point (nothing half-edited), and the note says exactly
   where. Don't commit, push or post anything just to stop: what isn't ready stays local.
2. **Write the resume note** to `$CLAUDE_JOB_DIR/tmp/eod-resume.md` (a session with no job folder
   keeps it in its summary instead): each thing step 3 stops, with what re-arms it exactly (a
   self-paced loop's `prompt`, a monitor's `command`, `description` and `timeout_ms`, a cron's
   schedule and prompt, a workflow's run id and script path), and the next step. A role's session
   (`fd-own`) also writes what re-arms each duty, and what waits on the user, into the role's notes:
   a restart onto a new session starts from the notes, and the job folder stays behind.
3. **Stop everything this session has running:** a pending self-paced wakeup (`ScheduleWakeup`
   with `stop: true`), its cron jobs (`CronList`, then `CronDelete`), monitors, background commands
   and workflows (`TaskList`, then `TaskStop`), and background subagents. A dev server started
   outside the session's tasks is the user's: leave it, and mention it.
4. **Summarize, as your last message**, short enough to read in the agents dashboard:
   - what got done today;
   - what's in flight: each PR or branch, its state, and what it's waiting on;
   - what's waiting on the user, each in a line;
   - the next step tomorrow;
   - what was stopped, in a line.

   End with a `needs input:` line saying what brings it back, never `result:`. The agents list
   reads that last line, and `result:` shows the session as done, so a paused one drops out of
   sight.

Then wait. Until the user says they're back, a task notification or a message from another
session changes nothing: note it for the morning, re-arm nothing, and reply in a line at most. A
role's session notes it in the role's notes, whole, not as a pointer to the resume note: a restart
onto a new session reads the notes, and the job folder stays behind.

## Coming back

On "I'm back", "resume", or `/fd-eod --back`: read the note, re-arm each thing it lists with its
recorded arguments, mention anything that arrived overnight, then carry on from the next step.
Re-arm nothing for an `fd-deliver` task another session took over meanwhile: check the hold first,
as `../fd-deliver/refs/ledger.md` says. Delete the note, and report in a line what you re-armed and
each task you left alone, with the session that took it over and the machine `hold` named. With
no note, nothing was paused here: say so in a line and end the turn as the last one ended, on
`result:` for a finished task.

## Capture learnings (self-educate)

A stop and a return are a run each. Ask once, before Stopping's summary (it stays the last message)
and after Coming back's report, whether the run warrants a durable edit: usually not, said in a
line. Route one as `../fd-deliver/refs/self-educate.md` says. Then log the run as
`../fd-usage-insights/refs/run-log.md` says: a stop that leaves a role's re-arm only in the job
folder, or a return that re-arms the wrong thing, otherwise surfaces only when another session
trips on it.

## Fleet mode

With `--all`, from any session or typed in the `claude agents` dashboard (which starts a new
session to run it):

1. List the background sessions from `ListAgents`, leaving out this one. With `--back`, that isn't
   enough: a paused session's process can stop overnight, and `ListAgents` only shows running ones.
   Also take every row of `claude agents --json --all` whose job folder still holds
   `tmp/eod-resume.md`. One with no `pid` comes back with
   `cd <its job's state.json cwd> && claude --bg --resume <its sessionId>`, which wakes it under
   the same ID when that folder is trusted; for an untrusted one, give the user that command to run
   in a terminal.
   A finished task's old note (`state` "done") needs nothing: leave it.
2. Send each one, with `SendMessage`, "Run the fd-eod skill: stop at a good point, stop everything
   until I'm back, and leave your summary." With `--back`: "Run the fd-eod skill with --back: I'm
   back."
3. Then run it on this session too, unless the dashboard started it just for this.
4. Report who was asked, in a line. Their summaries are in their own sessions.
