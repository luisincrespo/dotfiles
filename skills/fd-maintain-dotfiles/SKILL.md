---
name: fd-maintain-dotfiles
description: >-
  Land changes to the dotfiles repo pair — review what's pending, judge whether it belongs in
  the public repo or the private one, group it by concern, commit, push, and resync the tools
  that consume it. Use when changes are sitting uncommitted in the dotfiles repo or its private
  companion, when a skill has just amended itself, or to keep both repos current: it watches by
  default, re-checking on an interval (`--once` for a single pass). Knows the public/private
  split, the leak guard's three entry points, and which surfaces go stale. On idle rounds, trims
  whichever skill has grown most. Only for this repo pair; for any other repo use fd-deliver.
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
  - Bash(git pull)
  - Bash(git fetch:*)
  - Bash(git rev-parse:*)
  - Bash(git ls-files:*)
  - Bash(git -C:*)
  - Bash(stat:*)
  - Bash(date:*)
  - Bash(./.githooks/leak-audit:*)
  - Bash(./tools/devin/sync-plugin.sh:*)
  - Bash(./tools/claude/install.sh:*)
  - Bash(./bin/flight-deck:*)
  - Bash(devin plugins:*)
  - Bash(./skills/fd-usage-insights/stale_sessions.py:*)
  - Bash(./skills/fd-usage-insights/report.py:*)
  - Bash(./skills/fd-usage-insights/log_run.py:*)
  - SendMessage
  - Skill(loop)
  - Skill(fd-usage-insights)
---

# fd-maintain-dotfiles

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

## The repo pair

Two repos, split by what can be published, not by what a thing is:

| | | |
|---|---|---|
| this repo | **public** | `AGENTS.md`, `skills/`, `local/` schemas, `tools/<vendor>/` adapters |
| its companion | **private** | mirrors the public layout; today the `fd-my-voice` example corpus |

Find both the way `install.sh` does, since neither has a fixed location: this repo is the checkout
this skill's folder resolves into (`git -C "$(dirname "$(readlink -f <skill folder>)")" rev-parse
--show-toplevel`), and the companion is `$DOTFILES_PRIVATE` when it's set, else `dotfiles-private`
beside this repo. Run every command below in those two, not wherever the session started.

`tools/claude/install.sh` overlays them into `~/.claude` **at install time**. Neither checkout
ever holds the other's files — that is deliberate, and Step 3 below is why.

**Whose platform it is.** Local config `flight_deck.mode` says (`flight-deck start` sets it from
whether the user can push to the public repo's origin; unset counts as `maintainer`). A
`maintainer` lands in both repos, as below. A `user` runs someone else's public repo and owns only
the companion, so this skill commits and pushes the companion alone, and nothing goes upstream. Any
change found in their public checkout goes into the companion first: `bin/flight-deck reconcile`
says how for each file, and `bin/flight-deck adopt <path>` moves it (a taste file as their own copy,
an edit to a skill as an addition in its `refs/yours.md`).

Concepts live in the READMEs, not here: [`README.md`](../../README.md) for the layout and what's
forced vs chosen, [`tools/claude/README.md`](../../tools/claude/README.md) for the overlay and
leak guard, [`tools/devin/README.md`](../../tools/devin/README.md) for the plugin and the
freshness rules. Read the relevant one rather than re-deriving it.

## Args

- `--once`: a single pass — land what's pending and stop, no watch.
- `--_looped`: internal — set by the wrap below.
- `--watch`: accepted and ignored; watching is already the default.

**Watches by default, like `fd-pr-babysit`.** Unless args contain `--once` or `--_looped`, invoke
`Skill(loop)` with `/fd-maintain-dotfiles --_looped`, then continue below; the loop re-enters this
skill each round. Changes land here from other sessions amending a skill after their own task, on
no schedule anyone announces, so a one-shot run only lands what happened to be pending when
someone remembered to ask: one backlog of seven files sat uncommitted for three weeks that way.
A harness with no `loop` (`../fd-deliver/refs/harness.md`) gets a single pass: say so, and that the
user or a scheduler runs the next.

### Pacing, when watching

Don't arm a Monitor on the repo. A file watcher fires on every save, and the condition here is
the opposite: Step 2 wants the tree to have been **quiet** for ten minutes.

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
least re-read the step you're about to act on. Working from a three-week-old copy, without Step 8's
log cue or its 5% floor, one round sent a skill grown one lesson per commit to a trim that came
back at 3.7% (Dec 7).

## Step 1 — Survey

`git status --porcelain` in both repos, and `git fetch` to see if either is behind. Behind →
`git pull` (merge, never rebase — global rule 10) before anything else, then `bin/flight-deck
migrate` in the public repo: a pull can bring a breaking change (a skill renamed), and that catches
this machine's own files up with it, saying what it did. It stops on what needs the user; pass that
on, and don't install until it's done.

**Then fold the voice inbox**, when local config `voice_inbox` is set. Each entry it still marks new
is a correction that a chat copy of `fd-my-voice` couldn't write itself. Run `fd-my-voice` Step 4 on
it, checking the anonymization again before anything lands, then mark it folded in, or skipped with
the reason (a duplicate, say). Those writes are this round's own and complete, so Step 2's hold
doesn't apply to them. Its connector missing this session → say so in a line, and leave the entries
for a round that has it.

**And check the uploaded copies**, since one goes stale silently. For each copy in
`~/.agents/local/state/chat-uploads.json` uploaded more than its `refresh_after_days` ago, check
whether its skill changed since (`git log <uploaded commit>..HEAD -- skills/<skill>` in each
repo). If it did, say so in one line of the round's summary and offer to run its surface's
`uploader`, at most once a day: record `reminded_on` in that entry. Only the user's go-ahead
starts an upload.

Clean and in sync → skip to Step 8. That is the common outcome.

## Step 2 — Is anything still being written?

**Other sessions edit these files while working** — normal here, not a fault. Check the mtime
of everything modified: committing half a skill is worse than committing nothing.

**Hold per file, not per round.** A file touched in the last ~10 minutes waits; the rest
proceed. Backlogs here run to nine files spanning seven hours, and parking the settled ones
behind one active edit means they sit until the editing stops — which may be days.

Two things the clock alone won't tell you, so check both before acting on the settled ones:

- **Is the fresh file part of the same change?** A multi-file edit in progress can leave one
  file stale and another current. If the settled files only make sense alongside the fresh one,
  hold them together.
- **Right at the boundary, read the diff instead.** The mtime is a proxy for "is it finished";
  the content is the evidence. A complete, self-contained edit at exactly ten minutes is safe,
  and a truncated one at thirty is not.

## Step 3 — Judge where each change belongs

Read every diff in full, then ask of each: **should this be world-readable?** A push publishes
immediately.

The leak guard is mechanical. It catches credentials, real addresses, internal hostnames,
ticket ids, denylisted employer terms, and commit identities. It cannot catch a change that is
merely *private* — and the `fd-my-voice` corpus is the proof: anonymized by design, so it passes
every rule we have, which is exactly why it lives in the other repo.

So flag, don't assume, when a change:

- reads like a personal note, an unresolved opinion about a person, or something written to
  think rather than to publish;
- names a colleague, even a placeholder, outside `skills/fd-my-voice/refs/`;
- records a workplace situation rather than a portable lesson — the lesson belongs in the
  public skill, the anecdote may not;
- describes a private codebase's internals concretely enough to be recognisable, even without
  a denylisted word in it;
- would embarrass anyone if a stranger read it.

**Flagging is the job, not deciding.** Say what you'd move to `dotfiles-private` and why, and
let the user choose. If they say publish, publish.

Machine-specific values are a separate question with a settled answer: they go in
`~/.agents/local/`, never in either repo. See the local-overrides section of the Claude README.

So is the user's own taste, which global rule 13 routes to a personal-layer file rather than the
shared skill, so that someone who replaces those files gets their way and none of the user's. A
self-educate edit that puts one in a shared skill is a small fix: move it there before committing.

A `skills/fd-my-voice/refs/examples-*` file in the public checkout is a voice example saved to the
wrong repo. The pre-commit hook refuses it, so there's no rush: once the companion's copy of that
file is quiet, append the entries there, commit them in the companion, and delete the public file.
It happened three times in one day, all from one long-running session that had started writing to
the public path, which no skill fix reaches once it's in a session's context. When one recurs, find
the writer (grep recent transcripts under `~/.claude/projects/` for the public path) and message it
the companion's path.

## Step 4 — Check the change is finished

Twice now a skill has landed referencing something that did not exist. Before committing:

- a new config key the skill reads → is it in `local/config.example.json`?
- a referenced path, script or sibling skill → does it exist at that path?
- a renamed heading or moved file → did every link and doc reference follow?
- a change that breaks what lives outside the repo (a skill renamed or moved, a file the personal
  layer overrides moved, a config key renamed, a path a user's own files name) → does a migration
  in `migrations/` come with it, so `flight-deck` catches every machine up? Its README says when one
  is needed and how to write it. Writing one is consequential (global rule 13): ask first.
- a changed review pass, or a changed `fd-write-code` principle → does the other one still say the
  same thing? Each principle cites its pass, so the two drift apart quietly.
- a new list item → does it start where the item before it ends? Twice an edit cut an existing
  item in two, leaving that item's last sentence under the new item's heading: move it back.

Complete it, or say why you left it.

## Step 5 — Commit, one concern at a time

- **Group by concern.** Unrelated changes get separate commits, even in the same file: one body
  cannot carry the real rationale for two unrelated things.
- **Stage explicitly by path.** Never `git add -A` — it sweeps in whatever another session
  touched thirty seconds ago, and the message will not mention it.
- **Message style:** imperative subject, then a body saying what was wrong and why the fix
  takes the shape it does.

## Step 6 — Push and resync the surfaces

They do not stay current the same way:

| Surface | Current when |
|---|---|
| Claude Code | a new session immediately, since `~/.claude` symlinks into the repo; a running one only once it re-reads (Step 6.5) |
| Devin, cloud | next session — fetched from the git source |
| Devin, local | **only after** `devin plugins update` |
| A chat app's uploaded copy (`chat_skill_uploads`) | **only after** the user approves a new upload |

`./tools/devin/sync-plugin.sh` pushes and refreshes in one step (`--no-push` to refresh only).
Re-run `./tools/claude/install.sh` as well if a skill was added, renamed or removed, or if the
private overlay changed — symlinks do not appear on their own.
`local/config.example.json` is copied, not linked, so a schema change needs refreshing too:
`cp local/config.example.json ~/.agents/local/`, the one line of install it needs, which leaves
`settings.json` alone.

## Step 6.5 — Tell the sessions working from an old copy

A session reads a skill when it loads it and works from that copy until it ends, days later for
some. A change landed here never reaches it: a review session started six minutes before
`fd-pr-review` gained a step, and ran that step only because the user asked and this session
messaged it (Dec 7). So in Claude Code, after each push:

1. List the files the commits this push sent changed that alter what a skill does, in both repos:
   not a `Trim`, a rewrap or a wording fix, nor `fd-my-voice`'s principles or examples, which it
   re-reads before every draft and which change most rounds.
2. Run `./skills/fd-usage-insights/stale_sessions.py <file>...` with their absolute paths. It prints
   each running session that last loaded a changed skill before the change, with those skills;
   `AGENTS.md` counts for every session started before it changed.
3. Send each session one message (`SendMessage`, by its name), whatever the number of commits: per
   skill, the commit subjects and the file to re-read before its next step that uses it; and that a
   finished step the new text would change is redone if its result hasn't reached anyone yet, or
   raised with the user if it has.

## Step 7 — Capture learnings (self-educate)

Ask once whether the round warranted a durable edit. "Nothing to capture" is the usual answer. Route
by portability: repo- or employer-specific facts → `~/.agents/local/`; a procedure that recurs on
one project → a project skill (global rule 13); a lesson that holds anywhere → the relevant skill; a
durable one-off → a memory. Make the edit yourself unless it needs the user (see `## Deciding
without asking`). Then log the round as `../fd-usage-insights/refs/run-log.md` says when it landed
or trimmed something.

## Step 8 — Trim (the counterweight to Step 7)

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
round can find the last trim and measure growth since. Log the round as Step 7 says.

A draft that cuts under about 5% isn't worth the check or the churn: drop it, and treat that
skill's growth as behaviour until it has grown again. Two drafts in a week cut 1.7% and 2.4%, both
of files whose growth was nearly all checks with their reasons.

## Deciding without asking

Trims and small skill fixes are yours to make. Apply them, commit, and name each in the round's
summary, so they're reviewed after the fact rather than approved in advance. That covers a trim
the second opinion clears, a wording or formatting fix, a stale reference or wrong rule number,
finishing a half-done edit (Step 4), and a lesson whose fix is local and plainly what the user
would want. The user asked for this after a week of approving every trim and small fix one by one.

Bring a change to the user first only when it's big, or consequential as global rule 13 defines
it. Step 3 already flags anything that should stay private.

## Hard constraints

- **Never `--no-verify`.** If the guard blocks, fix the content: a false positive is a bug in
  the check worth fixing in `.githooks/`, not a reason to bypass it. Never edit the allowlist to
  silence a finding you have not understood — a pinned blob id is a reviewed exception; a path
  prefix is a hole.
- **Never move private content into the public checkout**, even behind `.gitignore`. One
  missed entry publishes it and no check here would notice.
- **Stop and ask** on: a guard block you cannot cleanly fix, a change that looks private, a
  merge conflict, or a diff that looks truncated despite Step 2.
- Publishing is one-way. A force-push does **not** remove data from GitHub — the old tip stays
  fetchable by sha. Deleting and recreating the repo is what actually removes it.
