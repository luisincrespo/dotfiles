---
name: fd-write-code
description: >-
  How to write or change code the way the user wants it: their principles (one job per unit,
  separation of concerns, extensible for what's coming, testable by construction), their
  conventions, and the fd-self-review passes that will check the change, read before writing so the
  code is built to pass them. Use whenever writing or changing code, in fd-deliver's execute stage
  or any coding session. Learns from corrections, and from what fd-self-review keeps having to fix.
---

# fd-write-code — write it the way it'll be reviewed

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

`fd-self-review`'s passes check a change in depth once it's written. This skill brings them forward:
`refs/principles.md` says in a line each how the user wants code written, and the pass each
principle cites says what it means in detail. Code written to both comes back from review with less
to fix.

The skill's own folder is the base dir for the relative paths below.

**This skill is shared machinery; `refs/principles.md` is the personal layer.** Someone else using
this setup puts their own principles at the same path in their private companion repo, which
`install.sh` links in place of these.

## Before writing

1. Read `refs/principles.md`.
2. Read the conventions for what you'll touch, the way `../fd-self-review/passes/conventions.md`
   finds them (the repo's `CLAUDE.md` and `REVIEW.md` files, and the user's own in
   `../fd-self-review/passes/personal-conventions/`, the files for what's in play).
3. Read the passes that will check this change: each file in `../fd-self-review/passes/` and its
   `stack/` folder whose *When it applies* matches what you're about to write. Their *What to look
   for* is what to build in, and the project guidance they point to binds the code as much as it
   binds the review.
4. **Fixing a regression** (behavior that used to work): read `refs/regressions.md` first. When it
   broke, whose change it was and whether a gate decides it come before the root cause, and the fix
   comes with a test that fails without it.
5. **Copy a user will read** (UI text, error and empty-state messages, replies a skill or prompt
   gives an agent to say): agree it with the user before writing it. Confirm first that the code
   can reach the case that shows it, then offer a few options written with a copywriter's care,
   with a recommendation and why. Read each option with the values it interpolates at their
   awkward ends (a name ending in "s", a long one, an empty one): a possessive built on a name
   someone else writes ("{name}'s") reads wrong for some, so phrase around it ("about {name}").
   Agent-facing output and PR text are out of scope: `fd-my-voice` owns PR text.

Where the repo's own rules disagree with a principle, the repo wins; say so once.

## While writing

Keep the change the smallest one that does the job. A principle this change can't meet without a
redesign it shouldn't carry is a deferred item or a question for the user, never a silent exception.
Building it differently from the approved plan is the same: say so in the report when you make the
change, not when review finds it.

A problem the user flags is fixed everywhere it appears in the change's reach, not only where they
pointed. Leaving some of it out is a question for them, asked in the plan or before opening, not a
deferred item: one they'd only find in the follow-up list is a silent deferral.

To check types as you go, use the IDE's diagnostics when the harness has them; otherwise run the
type checker scoped to what you changed, not the whole project.

## Learn from every correction

When the user corrects code you wrote, or a review fixes something a principle should have
prevented, capture it before moving on:

- a short, general rule → `refs/principles.md`, citing the pass that checks it in depth when one
  does;
- an in-depth check → that pass, with the principle it backs pointing to it;
- a convention (a name, a format, a language rule) → its file in
  `../fd-self-review/passes/personal-conventions/`, a new file for a new stack;
- something only one repo does → its `CLAUDE.md`, which is the user's to change: suggest the line.

Prefer sharpening a line to adding one. Route it as `../fd-deliver/refs/self-educate.md` says: a
change to Flight Deck's files goes to the Air Boss's inbox. Under `fd-deliver`, hand the lesson up
instead: its end-of-run reflection routes it once.

## Kept in step with the passes

A principle that cites a pass is that pass's rule in a sentence. Changing either means checking the
other still says the same thing: a pass that no longer backs its principle has code written to one
bar and reviewed against another.
