---
name: fd-land
description: >-
  Land changes to Flight Deck's repo and its private companion — review what's pending, judge
  whether it belongs in the public repo or the private one, group it by concern, commit, push,
  then bring this machine and the sessions running on it up to date. Use when changes are sitting
  uncommitted in the repo or its companion, or when a skill has just amended itself and it should
  land now. Covers the whole repo, whatever the files. One pass: the Air Boss's fd-maintain watch
  runs it every round. Knows the public/private split, the leak guard's three entry points, and
  which surfaces go stale. Only for this repo pair; for any other repo use fd-deliver.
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
  - Bash(./bin/flight-deck:*)
  - Bash(./skills/fd-usage-insights/log_run.py:*)
  - SendMessage
---

# fd-land

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

Lands what's pending in Flight Deck's repo and its private companion, whatever the files, and ends
by bringing this machine's Flight Deck up to date. One pass: keeping the pair current is the Air
Boss's `fd-maintain` watch, which runs this every round. Run alone, it lands what's pending now and
stops.

## The repo pair

Two repos, split by what can be published, not by what a thing is:

| | | |
|---|---|---|
| this repo | **public** | Flight Deck's folder: `AGENTS.md`, `skills/`, `local/` schemas, `tools/<vendor>/` adapters |
| its companion | **private** | mirrors that folder's layout; today the `fd-my-voice` example corpus |

Find both the way `install.sh` does, since neither has a fixed location. Flight Deck's folder is the
one this skill's files resolve into, two levels up (`readlink -f <skill folder>/SKILL.md` gives
`<it>/skills/fd-land/SKILL.md`; the folder itself can be a real one, when the companion adds files
to the skill): it holds `bin/flight-deck`, and the Air Boss starts there. This repo is the
one that folder is in (`git -C <it> rev-parse --show-toplevel`): the folder itself, or a larger repo
around it. The companion is `$DOTFILES_PRIVATE` when it's set, else `dotfiles-private` beside this
repo's main checkout (the folder holding `git rev-parse --git-common-dir`, for a worktree). Run git
in those two repos, and Flight Deck's own commands (`./bin/flight-deck`, `./.githooks/leak-audit`,
the usage scripts) from its folder, not wherever the session started. `git status --porcelain` names
each file from the top of its repo, so stage it from there (`git -C <top> add <path>`).

`tools/claude/install.sh` overlays them into `~/.claude` **at install time**. Neither checkout
ever holds the other's files — that is deliberate, and Step 3 below is why.

**Whose platform it is.** Local config `flight_deck.mode` says (`flight-deck start` sets it from
whether the user can push to the public repo's origin; unset counts as `user`, except that changes
in the public checkout stay where they are: the summary names them and says the mode isn't set). A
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

Paths, when given, are the caller's own finished writes (`fd-maintain` passes the voice entries it
just folded in): Step 2's hold doesn't apply to them. `--once` and `--watch` are accepted and
ignored: this is always one pass, and the watch is `fd-maintain`'s.

## Step 1 — Survey

Note each repo's `HEAD` first: Steps 6 and 7 act on what the round brought in or sent, from there.

`git status --porcelain` in both repos, and `git fetch` to see if either is behind. The public repo
behind → first `./bin/flight-deck changes --incoming` from Flight Deck's folder: the changelog
entries the pull brings, each saying what changes for whoever runs the deck, and the migrations it
runs. Put each entry's title and its *Breaking* items in the round's summary, so the user hears what
changed without asking. Then `git pull` in each repo behind (merge, never rebase: global rule 3)
before anything else, then `./bin/flight-deck migrate` from Flight Deck's folder: a pull can bring a
breaking change, and that catches this machine's own files up with it, saying what it did. It stops
on what needs the user; pass that on, and don't run Step 6 until it's done.

A rewritten upstream can bring back what the rewrite took out. The fetch reports a force-push as
`(forced update)`, and `git reflog @{u}` keeps one an earlier fetch saw, as `forced-update`. After
one, `git log --oneline @{u}..HEAD` lists what a merge would keep from here. If that holds more than
this machine's own unpushed work, the rest is the history the rewrite replaced: don't pull, since a
merge brings it back and the next push publishes it again. Stop and ask the user.
`flight-deck start` refuses that pull too.

Clean, nothing to push, and nothing pulled → stop: nothing to land. That is the common outcome. A
pull with nothing else → Step 6.

## Step 2 — Is anything still being written?

**Other sessions edit these files while working** — normal here, not a fault. Check the mtime
of everything modified: committing half a skill is worse than committing nothing.

**Hold per file, not per round.** A file touched in the last ~10 minutes waits; the rest
proceed. Parking the settled ones behind one active edit means they sit until the editing stops —
which may be days.

Two things the clock alone won't tell you, so check both before acting on the settled ones:

- **Is the fresh file part of the same change?** A multi-file edit in progress can leave one
  file stale and another current. If the settled files only make sense alongside the fresh one,
  hold them together.
- **Right at the boundary, read the diff instead.** The mtime is a proxy for "is it finished";
  the content is the evidence.

Say what you held, so a caller knows the round wasn't idle.

## Step 3 — Judge where each change belongs

Read every diff in full, then ask of each: **should this be world-readable?** A push publishes
immediately.

The leak guard is mechanical. It catches credentials, real addresses, internal hostnames,
ticket ids, denylisted employer terms, and commit identities. It cannot catch a change that is
merely *private*.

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

So is the user's own taste, which `../fd-refs/self-educate.md` routes to a personal-layer
file rather than the shared skill, so that someone who replaces those files gets their way and none
of the user's. A self-educate edit that puts one in a shared skill is a small fix: move it there
before committing.

A `skills/fd-my-voice/refs/examples-*` file in the public checkout is a voice example saved to the
wrong repo. The pre-commit hook refuses it, so there's no rush: once the companion's copy of that
file is quiet, append the entries there, commit them in the companion, and delete the public file.
A session that has started writing to the public path keeps doing so, since no skill fix reaches
what's already in its context. When one recurs, find the writer (grep recent transcripts under
`~/.claude/projects/` for the public path) and message it the companion's path.

## Step 4 — Check the change is finished

Before committing:

- a new config key the skill reads → is it in `local/config.example.json`?
- a referenced path, script or sibling skill → does it exist at that path?
- a renamed heading or moved file → did every link and doc reference follow?
- a change that breaks what lives outside the repo (a skill renamed or moved, a file the personal
  layer overrides moved, a config key renamed, a path a user's own files name) → does a migration
  in `migrations/` come with it, so `flight-deck` catches every machine up? Its README says when one
  is needed and how to write it. Writing one is consequential
  (`../fd-refs/self-educate.md`): ask first.
- a changed review pass, or a changed `fd-write-code` principle → does the other one still say the
  same thing? Each principle cites its pass, so the two drift apart quietly.
- a new list item → does it start where the item before it ends? An edit that cut an existing
  item in two leaves that item's last sentence under the new item's heading: move it back.

Complete it, or say why you left it.

## Step 5 — Commit, one concern at a time

- **Group by concern.** Unrelated changes get separate commits, even in the same file: one body
  cannot carry the real rationale for two unrelated things.
- **Stage explicitly by path.** Never `git add -A` — it sweeps in whatever another session
  just touched, and the message will not mention it.
- **Message style:** imperative subject, then a body saying what was wrong and why the fix
  takes the shape it does.
- **An entry for what changes.** When the round's commits to this repo change what Flight Deck
  does, add one changelog entry for the round, as Flight Deck's `changes/README.md` says, and commit
  it with them: a session that pulls them reads it first. A lesson is a line; a wording fix or a
  trim, none. The companion's commits get none, and so does every round in `user` mode: `changes/`
  is in the public checkout, which publishes what it holds, and its readers don't get the
  companion's changes.

## Step 6 — Push, then bring this machine up to date

`git push` in each repo with commits to send. The public repo's pre-push hook runs `bin/check`
first: when it fails, nothing was pushed. Fix what it names, commit, and push again. A failure the
round's change didn't cause goes to the user, never past the hook.
Then, after any round that pushed or pulled, first list the files the round's commits changed
(`git diff --name-only <Step 1's HEAD>..HEAD` in each repo) that alter what a skill does: not a
`Trim`, a rewrap or a wording fix, nor `fd-my-voice`'s principles or examples, which it re-reads
before every draft and which change most rounds. Then run `bin/flight-deck sync` with their absolute
paths, or with none when there are none.

It re-runs the installers (a skill added, renamed or removed has no link until then, and the
private overlay and joined rules are assembled at install), refreshes the local Devin plugin, and
lists what it can't bring up to date itself: running sessions on an old copy of those files
(Step 7), and the copies uploaded to a chat app that are now behind. Pass the second on in one line
of the summary; offering an upload is `fd-maintain`'s, once a day.

It ends with the steps the changelog asks for after pulling that aren't done on this machine, from
this pull or an earlier one. The Air Boss does its own now that the installers have linked what the
pull brought (a role restarted before then starts without a new skill), and marks each one done as
it finishes: `bin/flight-deck done <step>`. Any other session leaves those for the Air Boss's next
round. The user's go in the summary: mark one only once they say it's done or not wanted. An
unmarked step stays listed, so none needs a note.

A change to the leak guard comes back as a diff in the companion's `.githooks/`, since the install
copies it there: commit it in the companion the same round, as `Sync the leak guard: <what
changed>`, or the next round finds it pending.

The surfaces don't stay current the same way, which is why it's one command:

| Surface | Current when |
|---|---|
| Claude Code | a new session immediately, since `~/.claude` symlinks into the repo; a running one only once it re-reads (Step 7) |
| Devin, cloud | next session — fetched from the git source |
| Devin, local | **only after** `devin plugins update`, which `sync` runs |
| A chat app's uploaded copy (`chat_skill_uploads`) | **only after** the user approves a new upload |

## Step 7 — Tell the sessions working from an old copy

A session reads a skill when it loads it and works from that copy until it ends, days later for
some. A change landed here never reaches it. So send each session `sync` lists one message
(`SendMessage`, by its name), whatever the number of commits: per skill, the commit subjects and the
file to re-read before its next step that uses it; and that a finished step the new text would
change is redone if its result hasn't reached anyone yet, or raised with the user if it has.
`AGENTS.md` counts for every session started before it changed. Claude Code only: elsewhere `sync`
says it can't list them.

## Step 8 — Capture learnings (self-educate)

Ask once whether the round warranted a durable edit. "Nothing to capture" is the usual answer. Route
by portability: repo- or employer-specific facts → `~/.agents/local/`; a procedure that recurs on
one project → a project skill (`../fd-refs/self-educate.md`); a lesson that holds anywhere →
the relevant skill; a durable one-off → a memory. Make the edit yourself unless it needs the user
(see `## Deciding without asking`). Then log the round as `../fd-refs/run-log.md`
says when it landed something.

## Deciding without asking

Small fixes are yours to make. Apply them, commit, and name each in the round's summary, so they're
reviewed after the fact rather than approved in advance: a wording or formatting fix, a stale
reference or wrong rule number, finishing a half-done edit (Step 4), and a lesson whose fix is
local and plainly what the user would want.

Bring a change to the user first only when it's big, or consequential as
`../fd-refs/self-educate.md` defines it. Step 3 already flags anything that should stay
private.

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
