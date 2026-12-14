# Checking a claim before acting on it

Some kinds of claim are where reviews go wrong, whoever makes them: you, a review pass, a second
model, a bot, the author, a ticket. Check each one before acting on it, whether that means drafting
a comment, applying a fix, or repeating it in a commit message or PR description.

## The claims that need checking

- **Absence** (that something doesn't or won't exist): search everywhere it could come from before
  saying so, including the other branches of a stack. A claim that every reader ignores a value is
  one too: enumerate every query of that data, not just the shared builders, since a direct lookup
  bypasses the filter; and when the filter needs a new input, check each caller passes it.
- **Covered elsewhere** (by a follow-up, a ticket or the base branch): open the ticket and confirm
  it names this gap, since one for nearby work reads like coverage and isn't. Then check the order
  things ship in, since a fix landing after the risky window doesn't close it, and whether this
  change removed an invariant the base-branch logic relied on.
- **Equivalence** (that nothing observable changes): check side-effect ordering separately from
  rendered output. When a change alters how many rows stand for one thing, check every reader that
  iterates them, inside the diff or not: work fanned out per row shrinks with it. Offering an
  existing helper in place of new code is one too: run the change's own cases through it, what it
  must keep and what it must reject, since a helper built for another input can drop what the change
  already handles.
- **Regression** (that something the old version gave is lost): check what the code keeps of the old
  output today, not only what the old source delivered. A reader that already drops a field means
  there's nothing to lose. For a loss through a flow, write out the steps that lose it and check
  each can happen today: a step nothing calls yet, or a guard on the way, makes the loss latent, and
  the claim says so.
- **Redundancy** (that something buys nothing): check whether the thing is load-bearing for a
  documented invariant.
- **Detectability** (how a failure would show, or that it fails quietly): follow the bad case down
  every early return. One that skips the check makes the failure silent, not visible. The reverse
  holds too: a miss no test catches isn't silent when its first use fails where people see it.
- **Reachability** (that a session can still reach something): name what leads there, such as a
  listed skill or a pointer in a file that loads. Files merely on disk aren't a path, and an
  incident an old doc records may rest on a pointer since removed.
- **What the user sees** (a claim about rendered UI): find the component the live case mounts before
  quoting one. A flag or a count can route it to a sibling view that renders differently.
- **Implementability** (that a value could just be passed somewhere): follow the value to whoever
  consumes it, since passing it to a consumer that ignores it relocates the problem instead of
  fixing it. Then follow it to whoever else can supply it. Then run it through every path that
  reaches that code (each input source, each caller): a suggestion whose premise holds on one can be
  wrong on another. A fix offered in passing gets the same check as the main ask.
- **Untested** (that nothing tests X): an absence claim. Search the test file for calls that set up
  X's inputs, not for test names: a grep for test names skips parameterized tests.
- **Disagreement** (that two checks disagree on a value): confirm the same value reaches both by
  tracing its path between them. Storage that renames it, or a step that rewrites or fills it in,
  makes the gap unreachable, and "aligning" the checks then only moves where an edge case fails.
- **Free to tighten** (a type change): enumerate producers **including tests**. Loosely typed test
  helpers are what a production-only sweep misses, so "free to tighten" becomes a red build.
- **How an external engine behaves**: check it against that engine when a read-only call is
  available. A repo convention is a hint, not proof. The same goes for what a library or standard
  recommends: check it against the official docs for the version the repo uses, not memory.
  Recommended patterns change between versions, and a finding built on last year's advice reads as
  authoritative and is wrong.
- **Input shape**: before adding a rule that classifies what something sends, read what each real
  producer sends, from its code or a raw response. A framework's default error handler is a producer
  too.
- **Causation**: when a change bundles fixes for several diagnosed causes, confirm each is
  load-bearing by removing it alone and re-testing. A cause inferred from reading code, rather than
  isolated by experiment, may not exist, and a fix for a non-existent cause still passes every test
  written for it. The same goes for a causal story you inherited: before repeating a brief's or
  ticket's account of what went wrong, check it against the code (or, for a failed CI job, its log),
  and trace the whole path rather than stopping at the one suspect it names. Ruling that suspect out
  is not the same as finding the cause, and a misattributed cause ships as documentation and
  invalidates the test plan built on it.
- **Rarity or unreachability** (that a case is rare, or that an input can't happen): list what can
  produce the input, each option a control offers and each shape the schema accepts, rather than
  the one flow you pictured: it's the claim a second opinion's findings get wrongly cut on.
  Then walk the recovery path after a failure the change already admits. A retry is how the same
  input comes back, so the case that looks rare is often the recovery path.
- **Protection** (that a test guards a fix): check that it would fail if the bug came back, by
  walking the fixture through the broken version of the code. A bot saying a test proves something
  is a claim, not evidence. A bug fix with no test that would fail without it is a finding too. A
  rejection case guards its rule only when its input passes every other rule: one an earlier check
  refuses passes whatever its rule does, so break that rule alone and watch the case fail.
- **Second-hand facts** (a fact you took from a note, a memory, a summary, another session's report,
  or your own earlier read of live state): read the source before repeating it. A summary can turn
  what was planned into what happened, and live state changes while you work.

A caveat you notice in your own suggestion or fix gets said, even when it looks minor.

## Evidence that isn't

- **A filter over a failed command's output.** Check the command actually ran before trusting what
  its output does not contain: a filter finds nothing when the command never started, and finding
  nothing looks the same as never checking. Confirm the exit code and that the output has the shape
  you expect, then filter.
- **A check that doesn't enforce what you're claiming.** Verify code the way CI will, not just the
  way that's quickest. A test runner that strips types instead of checking them will happily pass
  code that fails the build, so a green scratch test proves nothing about types: run the real build
  or typecheck (`nx build <package>`, `tsc --noEmit`, `mypy`, `cargo check`, …). Code that doesn't
  compile costs a CI round and whoever handed it over their credibility.

## Left to the skill running it

When the check happens, and what a claim that fails it becomes: cut, turned into a question, or
handed to the user.
