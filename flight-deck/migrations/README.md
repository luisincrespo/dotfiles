# Migrations

A change to the platform can break what lives outside it: a user's private companion, their
`~/.agents/local/` config and project skills, and files elsewhere that name the platform's paths. A
pull alone can't reach any of those. A migration does, on each machine, once.

**Every breaking change ships with one, in the same commit**, and in the same push with an entry in
[`changes/`](../changes/README.md) that names it by its id, which `bin/check` asks for. It's
breaking when it renames or moves a skill or a file the personal layer overrides, renames or
reshapes a config key, or changes a path that files outside the repos name.

## How they run

`flight-deck start` runs each migration this machine hasn't, oldest first, after it pulls and
before it installs; `flight-deck migrate` runs them alone. `flight-deck changes` lists them all,
saying which have run here. The installer refuses to run while one is pending, because it would
link the new names and leave the user's files under the old ones out.

A migration plans from what's on the machine, not from a version number: on a new machine, or one
already caught up by hand, the plan is empty and the migration is recorded as run without a word.
When it does have work, the CLI prints its docstring, then each step it took. A step that needs the
user first stops it, and the ones after it, before anything changes. Files outside git are backed up
to `~/.agents/.flight-deck-backup/` first; a change in the companion is committed there, not pushed.
What ran is recorded per machine in `~/.agents/local/state/flight-deck.json`, since each machine has
its own files to catch up.

## Writing one

A file `NNNN-<what>.py`, numbered after the last. Its docstring is what users read: a title line,
then what changed and why, what the migration does on their machine, and what it can't do for
them. Its `plan(ctx)` returns the steps, and changes nothing itself: `flight-deck`'s `Context`
documents what a plan can read and the steps it can return. Sessions started before the change
work from what it changed: name them with `ctx.started_before`, which leaves them to the Air Boss to
catch up, passing the steps to tell a user who has none. Make the plan idempotent: whatever a
step changes, the next plan doesn't find again. A run can also stop partway, such as at a commit a
hook refused, so the next plan finishes what it finds of its own. Tell that from the user's edits by
what the files say: a commit's date isn't when this machine had the change, and the platform's files
may have changed since the earlier run. Test it beside the others in
`test_migrations.py`, and run it against a copy of a real companion before it lands.
