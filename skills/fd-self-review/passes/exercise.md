# Exercise it

Running a change to see what it does. Reading a diff shows what the code says; static passes miss
what only shows up at runtime.

## Bring it up

`Skill(run)`, or the repo's own local-dev skill when it has one. Read the repo's `local_e2e` entry
in local config first: how to bring it up, how to authenticate, and the traps that have cost time
before. Append a note there when a new one costs you time. Reuse a running environment rather than
starting a second.

Other sessions may be driving their own stacks from sibling worktrees. Only start, stop or
reconfigure the instance belonging to the checkout you're running, and treat anything shared
between them (a database, a container, a fixed port) as yours to read but not to reset.

A run on scratch data points every place the program finds its state at the scratch copy, not
only `HOME`: a variable it reads, a folder it looks for beside the checkout. A migration run with
only `HOME` moved found the real companion repo next to the checkout and rewrote files in it.

## What to check

Drive the actual path, and check two things, not one: **the change works as intended**, and **the
neighbouring case still works**. A guard added to fix one path is the likeliest thing to have
silently disabled another. Name the states you exercised.

**Run it through every part the change is meant to affect.** A request checked and then stopped
before the server shows only what the client sends. When the change exists to make the server (or
another service) behave differently, the run goes through that service, on a full local stack when
it can run locally, and checks what it did: a client-only diff whose whole point was the server
skipping an invoice's discount was once called verified from its request body alone. When a flag
decides what the change does, run each value it can take; a value the local environment doesn't
serve gets run where one does (staging), not skipped.

**A failure the change didn't cause** (it reproduces without the change) is someone else's
regression or an old bug: follow `../../fd-write-code/refs/regressions.md` before digging into its
cause, and report it apart from what the change itself does.

**When the change produces something a later flow consumes** (a saved invoice template, a
setting, a file another step reads), run that flow on what it produced. The write can be right while the consumer
drops it: an invoice template saved with the right payment terms still produced an invoice whose PDF left them out.

**Exercise with data you change in the session, not only what's already there.** A feature that
reads a derived store (a search index, a cache) can look right on records some other path already
brought up to date and still miss everything the change creates. Archived-invoice search passed on
an invoice archived long ago and returned nothing for one archived minutes earlier, because
archiving never reindexed.

**When scripted input reproduces a failure, rerun it at a person's pace before calling it
user-facing.** Automation types faster than anyone and can trip timing bugs people never hit, so
"fails every time" may describe the harness rather than the users. A crash that needed keystrokes
arriving faster than the page could keep up, with Enter right behind them, was reported as hitting
every form submit until a slow-typing run showed people never could.

**When the change is gated on a data migration, exercise both sides of it.** Migrating the
environment to make the new path reachable destroys the state the change actually ships into, and
that pre-migration state is what every user sees on day one. Backfilling a column locally so the
new branch has something to read leaves the un-backfilled path, which production runs until the
script does, verified by nothing.

## Note the friction

Write down, as it happens, what made running it slow or needed the user: a missing seed or fixture,
a manual login or secret, a slow or broken script, a run instruction that's wrong, state you had to
build by hand. Each note says what it cost (minutes, a step only the user could take) and how you
got past it. A trap specific to this machine also goes in `local_e2e`, as above. The notes are what
lets the next run be easier than this one, so keep them even when the run succeeded.

## When the environment is broken

A missing setup step (secrets not pulled, stale dependencies, an expired login) isn't a broken
environment: run it, or ask the user for the one only they can take, naming the command. Broken for
reasons unrelated to the change → say so plainly, and report what stayed unverified. Don't count
"couldn't run it" as verified, and don't sink the run into debugging someone's broken setup.

## Left to the skill running it

When running it is worth the time, where the code is checked out, who hears what was exercised, and
where the friction notes go.
