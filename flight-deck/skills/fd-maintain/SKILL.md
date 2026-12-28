---
name: fd-maintain
description: >-
  The flight deck's upkeep, run by the Air Boss as a watch. Each round lands what's pending in
  Flight Deck and its companion through fd-land, folds in the lessons and voice corrections waiting
  in its inboxes, and offers to refresh chat-app copies and restart sessions that fell behind; on
  an idle round it trims whichever skill has grown most, reading the week's usage first. Use to
  keep the flight deck current and lean, or when the Air Boss takes up its duty. Watches by default
  (`--once` for a single round). To land a change now without the upkeep, use fd-land.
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
  # The price page fd-usage-insights reads for the models Claude Code runs.
  - WebFetch(domain:platform.claude.com)
  - Skill(loop)
  - Skill(fd-land)
  - Skill(fd-usage-insights)
---

# fd-maintain

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

Keeps the flight deck current and lean: what other sessions change lands, what reads the skills
hears about it, and what grows gets trimmed. It's the Air Boss's standing duty (`/fd-own
flight-deck`, local config `flight_deck.air_boss`), and it works in Flight Deck's repo and its
companion, as `fd-land` describes them. Landing itself is `fd-land`'s job, which covers the whole
repo, flight deck or not, and which anyone can run alone; this skill runs it every round and does
the rest.

**Whose platform it is.** In `user` mode (local config `flight_deck.mode`, which counts as `user`
while it's unset) the platform isn't the user's to change: `fd-land` lands their companion alone,
and Step 5 trims only what's theirs there, a skill's `refs/yours.md` or `AGENTS.yours.md`.

## Args

- `--once`: a single round, no watch.
- `--_looped`: internal — set by the wrap below.
- `--watch`: accepted and ignored; watching is already the default.

**Watches by default, like `fd-pr-babysit`.** Unless args contain `--once` or `--_looped`, invoke
`Skill(loop)` with `/fd-maintain --_looped`, then continue below; the loop re-enters this skill each
round. Changes land here from other sessions amending a skill after their own task, on no schedule
anyone announces, so a one-shot run only lands what happened to be pending when someone remembered
to ask. A harness with no `loop` (`../fd-refs/harness.md`) gets a single round: say so, and
that the user or a scheduler runs the next.

### Pacing, when watching

Don't arm a Monitor on the repo. A file watcher fires on every save, and the condition here is
the opposite: `fd-land` wants the tree to have been **quiet** for ten minutes.

**Watch upstream, though.** A commit that reaches either repo's remote (a merged PR, a push from a
cloud session or another machine) is finished work, and every session here runs the old copy until
a round pulls it, up to an hour later on an idle watch. Keep a background poll of each repo's
remote branch, every few minutes and each call under a timeout: `git ls-remote <remote> <branch>`,
set off when the checkout's `HEAD` doesn't hold that commit (`git merge-base --is-ancestor`, which
fails on one not fetched yet too). Not the remote-tracking ref: any session's `git fetch` moves it
without pulling, which hides the change, and this session's own pushes are in `HEAD` already. When
one moves, run a round then rather than at the wakeup: `fd-land` pulls what came in, catches this
machine up, and tells the sessions. Say in the round's summary what came in. A harness with no
background commands (`../fd-refs/harness.md`) only fetches at each round's start.

**Re-arm on every turn, not just loop turns.** The wakeup is scheduled by the turn that ends a
round, and an interactive exchange replaces that turn — so a conversation silently ends the
watch, and the longer the conversation the likelier it is already off. While watching, end *any*
turn that touched these repos by re-arming, and say when the next check is. If you cannot tell
whether a wakeup is pending, re-arm: a duplicate replaces the old one, a missing one goes
unnoticed until someone asks why nothing has been committed.

Start around 30 minutes and stretch when rounds come back clean — 50, then an hour. Skills
amend themselves on the scale of hours, and an uncommitted change sitting a little longer costs
nothing; polling an idle tree costs more than it saves. Say so and stop if the user is plainly
done for the day: the skill works the same when run on demand.

**Work each round from this file as it is now.** A watch runs for weeks and this skill is edited
like any other, so the copy loaded when the watch began goes stale: re-invoke it each round, or at
least re-read the step you're about to act on.

## Step 1 — Fold the inboxes

**Lessons.** Sessions don't edit Flight Deck: each leaves what it learned as a `*-lesson-*.md`
note in this role's `inbox/`. Write each one in as `../fd-refs/self-educate.md` says (*For
the Air Boss*), with nothing from the job and no examples in what lands publicly, then delete the
note. One that's consequential waits for the user's OK, and stays until then.

**Voice corrections.** When local config `voice_inbox` is set. Each entry it still marks new is a
correction that a chat copy of `fd-my-voice` couldn't write itself. Run `fd-my-voice` Step 4 on it,
checking the anonymization again before anything lands, then mark it folded in, or skipped with the
reason. Its connector missing this session → say so in a line, and leave the entries for a round
that has it.

**Catch-up notes.** A `*-session-catch-up.md` note names sessions started before a change: catch
them up as `fd-own`'s *The Air Boss* says.

**Steps after a pull.** `bin/flight-deck status` ends with the steps the changelog asks for that
aren't done on this machine, whoever pulled them. When it lists any, run `bin/flight-deck migrate`,
then `bin/flight-deck sync`, since a plain `git pull` does neither. A migration that waits on the
user stops both before the installers: pass that on, and leave the steps for a later round. Else do
yours, marking each one done, as `fd-land` Step 6 says, and tell the user about theirs once, when
they first show up. An `*-after-pulling*.md` note is one `flight-deck start` used to leave: do any
step in it that `status` doesn't list, then delete it.

## Step 2 — Land what's pending

Run `fd-land`, passing the files Step 1 wrote: they're this round's own and complete, so its hold
doesn't apply to them. It says what a pull brings, from the changelog, before it pulls (and catches
this machine up with what the pull brought), lands what's settled, pushes, runs `flight-deck sync`,
and tells the sessions working from an old copy.

It found nothing to land and held nothing → the round is idle: Step 5.

## Step 3 — Check what fell behind

One goes stale silently. `bin/flight-deck status` lists, under *Next*, each copy in a chat app
(`~/.agents/local/state/chat-uploads.json`) uploaded more than its `refresh_after_days` ago whose
skill has changed since. Say so in one line of the round's summary and offer to run its surface's
`uploader`, at most once a day: record `reminded_on` in that entry. Only the user's go-ahead starts
an upload.

It also names the sessions on an older Claude Code than the installed one. Offer to run
`/fd-respawn --all` once per installed version, recording the version offered in the role's notes
so a later round asks only for a newer one. Only the user's go-ahead starts it.

## Step 4 — Capture learnings (self-educate)

Ask once whether the round warranted a durable edit to the upkeep itself. "Nothing to capture" is
the usual answer. Route it as `../fd-refs/self-educate.md` says, and make the edit yourself
unless it needs the user (see `## Deciding without asking`). Then log the round as
`../fd-refs/run-log.md` says when it folded in or trimmed something.

## Step 5 — Trim (the counterweight to self-educate)

Every skill ends by capturing learnings, which adds rules; nothing removed them. Growth is the
default, so trimming has to be a step, not a hope.

**When.** On an idle round — the tree is clean, so there's nothing else to do — pick the one skill
that has grown most since its last `Trim` commit, if that's over ~15%. One skill per round, so a
trim never arrives as a wall of diffs. Leave out growth that is design still arriving, not rules
accreting: a skill under two weeks old, or one whose growth is mostly a change the user asked for
that landed in the last two weeks (`git log` since the last `Trim` shows it). Pass over growth
that's one new lesson per commit, each carrying its reason, too: that log is the cue, so read it
before reading the skill whole.

**Once a week, read the usage first.** On the first idle round with no report from the last seven
days in `~/.agents/local/state/usage-reports/`, run `fd-usage-insights` and put what it finds worth
acting on in the round's summary. Its misses show what to strengthen, which no trim does. When it
has a model trial to offer, or one to decide on, ask as its *Model trials* says, in a `needs input:`
turn, and act on the answer.

**On that round, measure the evidence too.** Verification evidence
(`../fd-self-review/passes/exercise.md`, *Keep the evidence*) only grows, mostly in screenshots,
recordings and saved runs. Past 10 GB in `~/.agents/local/evidence/`, list the task folders whose
newest file is more than 90 days old, leaving out any task whose ledger is still in
`~/.agents/local/state/tasks/`, oldest first, until deleting their images, videos and archives
would bring the folder back under 10 GB. Show the user that list with what each frees, and delete
only on their go. Every README, results file, log and other text stays, so whether something was
verified, and what it showed, can still be answered.

**Cut what doesn't change behaviour:** a rule stated twice, in one skill or restated from
`AGENTS.md` or a sibling; a rule a later one supersedes; a second or third illustration of one
point; hedging and throat-clearing.

**Keep the reasons, even though they're the longest part.** The *why* is what lets a rule reach the
cases it didn't name, and what stops the next editor deleting it as paranoia. Cut it and the
imperative survives with less effect — which is changing impact, not trimming. Keep the reason, not
a story: an example or incident in a public file goes, its reason stated in general words.

**Cutting a step from the pipeline needs evidence, not a hunch.** A step earns removal when it
reliably produces nothing — the pass log, `~/.agents/local/state/review-passes.jsonl`, records for
each review which passes applied and what each found and kept — or when it re-does what an earlier
stage already established. A sense that it's slow is not enough; a step that catches something only
rarely still earns its time. Before trimming a skill, read its four weeks with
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
skill's growth as behaviour until it has grown again.

## Deciding without asking

Trims and small skill fixes are yours to make. Apply them, commit, and name each in the round's
summary, so they're reviewed after the fact rather than approved in advance. That covers a trim
the second opinion clears, and whatever `fd-land` already leaves to you.

Bring a change to the user first only when it's big, or consequential as
`../fd-refs/self-educate.md` defines it. `fd-land` already flags anything that
should stay private, and its hard constraints hold here too: never `--no-verify`, and stop on a
merge conflict.
