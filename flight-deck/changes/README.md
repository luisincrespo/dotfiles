# Changes

What changed in Flight Deck, for whoever runs it. Each set of changes that alters what Flight Deck
does comes with an entry here, written by whoever lands it, so a session about to pull can say what
the pull brings. `flight-deck changes --incoming` fetches, then prints the entries upstream has that
this checkout doesn't and the migrations they bring, without pulling. `fd-land` reads it before
every pull, and `flight-deck start` names what it pulled. `flight-deck changes` prints them all,
oldest first.

## Writing one

One file per entry, named for when it's written, in UTC, to the minute: `date -u +%Y-%m-%d-%H%M`
gives the name, as in `2026-12-14-2234.md`. Sorted by name, the entries are in the order they were
written. A file each, rather than one changelog, so two landings at once don't edit the same lines;
two in the same minute would share a name, so give the second the next minute.

Every set that changes what Flight Deck does gets one, in the same push: a PR, or a round of
`fd-land`. A lesson folded into a skill is worth a line too, since it changes what the skill does. A
set that only touches tests, fixes wording or trims needs none, and so does a change to the private
companion: this changelog is public, and its readers don't get those.

```markdown
# <What changed, in a line>

<What's different for whoever runs the deck: a few lines, naming the skills, commands or files it
touches.>

## Breaking

- <What stops working as it did, and the migration that catches a machine up, by its id
  (`0010-<what>`). What to do by hand, when none can, goes in one of the sections below.>

## After pulling

- <What the Air Boss does once it has pulled, beyond what the migrations do: re-read a skill,
  restart a role, run a command.>

## For you

- <What only the person running the deck can do or decide: sign in somewhere, choose a setting. Say
  it so it makes sense to someone who reads nothing else here.>
```

`flight-deck start`, `status` and `sync` list each item of the last two until it's marked done on
that machine (`flight-deck done <step>`), however the change was pulled, and those under *For you*
apart. On a machine with no Air Boss they're all the user's, so open an item that's about the Air
Boss itself with `Air Boss: `: there, it isn't listed. An item goes by its entry's name and its
place in the entry, counting *After pulling* first, so once an entry has landed, don't add, remove
or reorder its items. A machine Flight Deck hasn't run on before starts with none.

Leave out a section with nothing in it. Write for the person running the deck: the commits say how,
the entry says what changes for them. `bin/check` refuses an entry named any other way or with
another section, and a migration that no entry names by its id.

`bin/check` holds a branch to this, so a PR from a session that never read this file gets one too:
on any branch but upstream's default, it refuses one whose commits change what Flight Deck does (a
skill, `bin/` but its tests, `tools/`, `migrations/` or `AGENTS.md`) and add no entry. A branch that
needs none, since it only fixes wording or trims, says so with a `Changelog: none` trailer on one of
its commits, beside its other trailers at the end of the message. On the default branch the check
doesn't run: `fd-land` writes its own entries there.
