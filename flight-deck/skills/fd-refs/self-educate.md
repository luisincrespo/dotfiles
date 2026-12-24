# Capturing a stage's learning

Read when a stage skill's run taught something durable: a pipeline skill's last step says when to
ask. Most runs teach nothing new, and "nothing to capture" is said in a line.

Route the lesson:

- repo- or employer-specific facts → `~/.agents/local/config.json`;
- a procedure that recurs on one project (you, or a memory, had to walk through its steps a second
  time) → a project skill in `~/.agents/local/skills/<project>/<skill>/`, not a memory;
- a preference that's the user's own taste, how they like it done rather than how it must be done →
  the private companion's copy of the personal-layer file it belongs to (the repo README's *Make it
  yours* lists them), or the Air Boss when the companion has no copy;
- a lesson that would hold at any job → the skill whose stage taught it, through the Air Boss;
- a durable one-off → a memory.

**When `fd-deliver` invoked the skill**, hand the lesson up with the stage's report instead:
`fd-deliver`'s end-of-run reflection owns the routing, and two skills acting on one lesson records
it twice.

**Write the private ones yourself and say what you changed**: local config, a project skill, the
companion's copy of a personal-layer file, a memory. None of them is published. A project skill's
description names the project and the moment it applies, since that's how a later session finds it;
run Flight Deck's `tools/claude/install.sh` to link it in, and keep going.

**Never edit Flight Deck itself: leave the lesson in the Air Boss's inbox.** That covers a
skill, a review pass, a rule, and a personal-layer file the companion has no copy of. Write one new
file, `~/.agents/local/state/roles/flight-deck/air-boss/inbox/<UTC timestamp>-lesson-<skill>.md`,
holding:

- **Where it goes**: the file, and the section when you know it.
- **The lesson**: the rule as it should read, in a line or two.
- **What happened**: the case that taught it, as it happened. The note stays in the user's own
  state, so names, products and dates can stay in it; the Air Boss leaves them out of its edit.
- **Consequential?**: whether it is, by the test in *For the Air Boss* below.

Then say in a line that the lesson is waiting for the Air Boss. That ends your part: don't commit,
and don't offer to run `fd-maintain` or `fd-land`. With one writer, the check that nothing from the
job reaches the public repo happens in one place.

## For the Air Boss: writing a lesson in

`fd-maintain` Step 1 reads each lesson note, writes the edit, and deletes the note:

- **Nothing from the job lands in the public repo.** No product nouns, code names, paths, people,
  work dates, or figures that describe the employer's codebase. No examples either: no sample text,
  no "say" or "e.g." asides, no story of what happened. State the rule and its reason. Usage docs
  for the flight deck itself (a command, a flag, a config key) stay, kept generic, and the voice
  skill's examples live in the companion. A lesson that only makes sense with the specifics goes to
  the skill's `refs/yours.md` in the companion instead.
- Prefer refining an existing line to adding one, and if a section grows, cut a sentence elsewhere.
- **Apply it and say what changed**, so it's reviewed after the fact. Ask the user first only when
  it's consequential: it adds, removes or reorders a step; changes when a skill asks, publishes,
  merges, files or sends; or touches permissions, the leak guard, or what goes public.

**When the platform isn't the user's** (local config `flight_deck.mode` is `user`, as an unset one
counts: they run someone else's public repo and keep their own in a private companion), the public
checkout only ever pulls. The same routes land in their layer instead, at the same paths in the
companion:

- a lesson for a skill → that skill's `refs/yours.md`, created if it's missing: the skill reads it
  after its own file, and it wins where they disagree;
- a lesson for a file the skills share (`skills/fd-refs/`) → the companion's own copy of that file,
  made the same way as a taste file's, since no skill reads a `refs/yours.md` there;
- the user's taste → the companion's copy of that personal-layer file, made by copying the
  platform's first when there's none;
- a rule → the companion's `AGENTS.yours.md`, which the installer adds after the platform's rules.

Then run Flight Deck's `tools/claude/install.sh`, so a new file is linked in.
