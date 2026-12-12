---
name: fd-maintain
description: >-
  The flight deck's upkeep, run by the Air Boss as a watch. Each round lands what's pending in
  the dotfiles pair through maintain-dotfiles, folds in the lessons and voice corrections waiting
  in its inboxes, and offers to refresh chat-app copies that fell behind; on an idle round it
  trims whichever skill has grown most, reading the week's usage first. Use to keep the flight
  deck current and lean, or when the Air Boss takes up its duty. Watches by default (`--once` for
  a single round). To land a change now without the upkeep, use maintain-dotfiles.
allowed-tools:
  - Read
  - Grep
  - Glob
  - Edit
  - Write
  - Bash(git status:*)
  - Bash(git diff:*)
  - Bash(git log:*)
  - Bash(git add:*)
  - Bash(git commit:*)
  - Bash(git push)
  - Bash(git rev-parse:*)
  - Bash(git -C:*)
  - Bash(wc:*)
  - Bash(date:*)
  - Bash(./bin/flight-deck:*)
  - Bash(./skills/fd-usage-insights/report.py:*)
  - Bash(./skills/fd-usage-insights/log_run.py:*)
  - Bash(rm -f ~/.agents/local/state/roles/flight-deck/air-boss/inbox/:*)
  - Skill(loop)
  - Skill(maintain-dotfiles)
  - Skill(fd-usage-insights)
---

# fd-maintain

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

Keeps the flight deck current and lean: what other sessions change lands, what reads the skills
hears about it, and what grows gets trimmed. It's the Air Boss's standing duty (`/fd-own
flight-deck`, local config `flight_deck.air_boss`), and it works in the dotfiles repo pair that
`maintain-dotfiles` describes. Landing itself is `maintain-dotfiles`' job, which covers the whole
repo, flight deck or not, and which anyone can run alone; this skill runs it every round and does
the rest.

**Whose platform it is.** In `user` mode (local config `flight_deck.mode`) the platform isn't the
user's to change: `maintain-dotfiles` lands their companion alone, and Step 5 trims only what's
theirs there, a skill's `refs/yours.md` or `AGENTS.yours.md`.

## Args

- `--once`: a single round, no watch.
- `--_looped`: internal — set by the wrap below.
- `--watch`: accepted and ignored; watching is already the default.

**Watches by default, like `fd-pr-babysit`.** Unless args contain `--once` or `--_looped`, invoke
`Skill(loop)` with `/fd-maintain --_looped`, then continue below; the loop re-enters this skill each
round. Changes land here from other sessions amending a skill after their own task, on no schedule
anyone announces, so a one-shot run only lands what happened to be pending when someone remembered
to ask: one backlog of seven files sat uncommitted for three weeks that way. A harness with no
`loop` (`../fd-deliver/refs/harness.md`) gets a single round: say so, and that the user or a
scheduler runs the next.

### Pacing, when watching

Don't arm a Monitor on the repo. A file watcher fires on every save, and the condition here is
the opposite: `maintain-dotfiles` wants the tree to have been **quiet** for ten minutes.

**Re-arm on every turn, not just loop turns.** The wakeup is scheduled by the turn that ends a
round, and an interactive exchange replaces that turn — so a conversation silently ends the
watch, and the longer the conversation the likelier it is already off. While watching, end *any*
turn that touched these repos by re-arming, and say when the next check is. If you cannot tell
whether a wakeup is pending, re-arm: a duplicate replaces the old one, a missing one goes
unnoticed until someone asks why nothing has been committed for four days.

Start around 30 minutes and stretch when rounds come back clean — 50, then an hour. Skills
amend themselves on the scale of hours, and an uncommitted change sitting a little longer costs
nothing; polling an idle tree costs more than it saves. Say so and stop if the user is plainly
done for the day: the skill works the same when run on demand.

**Work each round from this file as it is now.** A watch runs for weeks and this skill is edited
like any other, so the copy loaded when the watch began goes stale: re-invoke it each round, or at
least re-read the step you're about to act on. Working from a three-week-old copy, without Step 5's
log cue or its 5% floor, one round sent a skill grown one lesson per commit to a trim that came
back at 3.7% (Dec 7).

## Step 1 — Fold the inboxes

**Lessons.** Sessions don't edit the dotfiles repo: each leaves what it learned as a `*-lesson-*.md`
note in this role's `inbox/`. Write each one in as `../fd-deliver/refs/self-educate.md` says (*For
the Air Boss*), with nothing from the job in what lands publicly, then delete the note. One that's
consequential waits for the user's OK, and stays until then.

**Voice corrections.** When local config `voice_inbox` is set. Each entry it still marks new is a
correction that a chat copy of `fd-my-voice` couldn't write itself. Run `fd-my-voice` Step 4 on it,
checking the anonymization again before anything lands, then mark it folded in, or skipped with the
reason (a duplicate, say). Its connector missing this session → say so in a line, and leave the
entries for a round that has it.

## Step 2 — Land what's pending

Run `maintain-dotfiles`, passing the files Step 1 wrote: they're this round's own and complete, so
its hold doesn't apply to them. It pulls (and catches this machine up with what the pull brought),
lands what's settled, pushes, runs `flight-deck sync`, and tells the sessions working from an old
copy.

It found nothing to land and held nothing → the round is idle: Step 5.

## Step 3 — Check the uploaded copies

One goes stale silently. `bin/flight-deck status` lists, under *Next*, each copy in a chat app
(`~/.agents/local/state/chat-uploads.json`) uploaded more than its `refresh_after_days` ago whose
skill has changed since. Say so in one line of the round's summary and offer to run its surface's
`uploader`, at most once a day: record `reminded_on` in that entry. Only the user's go-ahead starts
an upload.

## Step 4 — Capture learnings (self-educate)

Ask once whether the round warranted a durable edit to the upkeep itself. "Nothing to capture" is
the usual answer. Route it as `../fd-deliver/refs/self-educate.md` says, and make the edit yourself
unless it needs the user (see `## Deciding without asking`). Then log the round as
`../fd-usage-insights/refs/run-log.md` says when it folded in or trimmed something.

## Step 5 — Trim (the counterweight to self-educate)

Every skill ends by capturing learnings, which adds rules; nothing removed them. In one week the
skills grew 16% — `fd-self-review` 67% — and `fd-deliver` loads seven of them per run. Growth is the
default, so trimming has to be a step, not a hope.

**When.** On an idle round — the tree is clean, so there's nothing else to do — pick the one skill
that has grown most since its last `Trim` commit, if that's over ~15%. One skill per round, so a
trim never arrives as a wall of diffs. Leave out growth that is design still arriving, not rules
accreting: a skill under two weeks old, or one whose growth is mostly a change the user asked for
that landed in the last two weeks (`git log` since the last `Trim` shows it). `fd-respawn` grew 81%
the day it was written, all of it features the user asked for, with under 30 words a trim could cut;
`fd-pr-babysit` grew 27% in one reviewed change for several PRs sharing a worktree. Pass over growth
that's one new lesson per commit, each carrying its reason, too: that log is the cue, so read it
before reading the skill whole. Four skills grown that way left under 2% to cut each (Nov 20).

**Once a week, read the usage first.** On the first idle round with no report from the last seven
days in `~/.agents/local/state/usage-reports/`, run `fd-usage-insights` and put what it finds worth
acting on in the round's summary. Its misses show what to strengthen, which no trim does.

**Cut what doesn't change behaviour:** a rule stated twice, in one skill or restated from
`AGENTS.md` or a sibling; a rule a later one supersedes; a second or third illustration of one
point; hedging and throat-clearing.

**Keep the reasons, even though they're the longest part.** The *why* is what lets a rule reach the
cases it didn't name, and an incident anchor ("it read twenty-eight transcripts") is what stops the
next editor deleting a rule as paranoia. Cut those and the imperative survives with less effect —
which is changing impact, not trimming.

**Cutting a step from the pipeline needs evidence, not a hunch.** A step earns removal when it
reliably produces nothing — the pass log, `~/.agents/local/state/review-passes.jsonl`, records for
each review which passes applied and what each found and kept — or when it re-does what an earlier
stage already established. "This seems slow" is not enough; a step that catches one bad merge in
twenty is worth its time on the other nineteen. Before trimming a skill, read its four weeks with
`./skills/fd-usage-insights/report.py --days 28 --skill <name>`: a rule the run log shows changing
runs keeps its wording, though a restatement of it can go, and one a miss names needs
strengthening, not cutting. A rule that never bites isn't a trim's to cut: the weekly read raises
it.

**Check nothing was lost.** Where `second_opinion_review` covers the repo (its own entry, else `*`;
see `fd-self-review`'s `passes/second-opinion.md`, which says which reviewers run), hand it the old
and new text and ask for any instruction the old version gives that the new one doesn't. That's a
precise question, and a second model is better at it than the author of the cut.

Then apply it yourself; where the check flags a cut, keep the text rather than ask. One skill per
commit, subject starting `Trim`, with the before and after word counts in the body — so the next
round can find the last trim and measure growth since. Push it and run `bin/flight-deck sync` with
no files: a trim changes no behaviour, so no session needs telling. Log the round as Step 4 says.

A draft that cuts under about 5% isn't worth the check or the churn: drop it, and treat that
skill's growth as behaviour until it has grown again. Two drafts in a week cut 1.7% and 2.4%, both
of files whose growth was nearly all checks with their reasons.

## Deciding without asking

Trims and small skill fixes are yours to make. Apply them, commit, and name each in the round's
summary, so they're reviewed after the fact rather than approved in advance. That covers a trim
the second opinion clears, and whatever `maintain-dotfiles` already leaves to you. The user asked
for this after a week of approving every trim and small fix one by one.

Bring a change to the user first only when it's big, or consequential as global rule 13 defines
it. `maintain-dotfiles` already flags anything that should stay private, and its hard constraints
hold here too: never `--no-verify`, and stop on a merge conflict.
