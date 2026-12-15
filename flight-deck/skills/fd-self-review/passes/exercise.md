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

A run on scratch data points every place the program finds its state at the scratch copy, not only
`HOME`: a variable it reads, a folder it looks for beside the checkout.

## What to check

Drive the actual path, and check two things, not one: **the change works as intended**, and **the
neighbouring case still works**. A guard added to fix one path is the likeliest thing to have
silently disabled another. Name the states you exercised.

**Run it through every part the change is meant to affect.** A request checked and then stopped
before the server shows only what the client sends. When the change exists to make the server (or
another service) behave differently, the run goes through that service, on a full local stack when
it can run locally, and checks what it did. When a flag decides what the change does, run each value
it can take; a value the local environment doesn't serve gets run where one does (staging), not
skipped.

**A failure the change didn't cause** (it reproduces without the change) is someone else's
regression or an old bug: follow `../../fd-write-code/refs/regressions.md` before digging into its
cause, and report it apart from what the change itself does.

**When the change produces something a later flow consumes**, run that flow on what it produced. The
write can be right while the consumer drops it.

**Exercise with data you change in the session, not only what's already there.** A feature that
reads a derived store (a search index, a cache) can look right on records some other path already
brought up to date and still miss everything the change creates.

**When scripted input reproduces a failure, rerun it at a person's pace before calling it
user-facing.** Automation types faster than anyone and can trip timing bugs people never hit, so
"fails every time" may describe the harness rather than the users.

**When the change is gated on a data migration, exercise both sides of it.** Migrating the
environment to make the new path reachable destroys the state the change actually ships into, and
that pre-migration state is what every user sees on day one.

## Keep the evidence

Every run that verifies something, locally or on staging, leaves its evidence where it outlives the
session, the worktree and the PR: `~/.agents/local/evidence/`, beside the rest of the deck's local
state, in a folder per task named by its slug (a review's, by the PR), with one folder per run named
`<date>-<what it ran on>`. Save what lets someone who
wasn't there tell, months after the merge, what was verified and how: the commit and environment it
ran against (stack, flags, data), each check and what it showed (screenshots, responses, log
excerpts, the script that drove it), and the result, what stayed unverified included. The task's
folder keeps a `README.md` with a few lines per run, its result first, saying in words what each
screenshot or recording showed: once the folder grows, the Air Boss prunes old tasks' media and
keeps their text (`fd-maintain` Step 5). Never only in the worktree or
the job's folder: cleanup deletes the one and `claude rm` the other. Leave out secrets and tokens,
and production users' data unless the user said the run may keep it.

Whether we verified something is a question that comes back after the session is gone, from a
regression, a reviewer or the user, and a claim with nothing behind it can't answer it. The PR gets
what a reviewer needs to trust it (`fd-pr-open` Step 3, the local run); this folder keeps the rest.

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
