# Capturing a stage's learning

Read when a stage skill's run taught something durable: a pipeline skill's last step says when to
ask. Most runs teach nothing new, and "nothing to capture" is said in a line.

Route the lesson:

- repo- or employer-specific facts → `~/.agents/local/config.json`;
- a procedure that recurs on one project → a project skill (global rule 13);
- a preference that's the user's own taste, how they like it done rather than how it must be done →
  the personal-layer file it belongs to (global rule 13; the repo README's *Make it yours* lists
  them);
- a lesson that would hold at any job → the skill whose stage taught it;
- a durable one-off → a memory.

**When `fd-deliver` invoked the skill**, hand the lesson up with the stage's report instead of
editing: `fd-deliver`'s end-of-run reflection owns the routing, and two skills acting on one lesson
records it twice.

**Otherwise apply the edit yourself and say what you changed**, unless it's consequential (global
rule 13). Prefer refining an existing line to adding one, and if a section grows, cut a sentence
elsewhere.

**When the platform isn't the user's** (local config `flight_deck.mode` is `user`: they run someone
else's public repo and keep their own in a private companion), never edit the public checkout: it
only ever pulls. The same routes land in their layer instead, at the same paths in the companion:

- a lesson for a skill → that skill's `refs/yours.md`, created if it's missing: the skill reads it
  after its own file, and it wins where they disagree;
- the user's taste → the companion's copy of that personal-layer file, made by copying the
  platform's first when there's none;
- a rule → the companion's `AGENTS.yours.md`, which the installer adds after the platform's rules.

Then run the dotfiles repo's `tools/claude/install.sh`, so a new file is linked in.
