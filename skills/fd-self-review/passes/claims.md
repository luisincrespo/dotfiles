# Checking a claim before acting on it

Some kinds of claim are where reviews go wrong, whoever makes them: you, a review pass, a second
model, a bot, the author, a ticket. Check each one before acting on it, whether that means drafting
a comment, applying a fix, or repeating it in a commit message or PR description.

## The claims that need checking

- **Absence** ("this will never exist"): search everywhere it could come from before saying so,
  including the other branches of a stack. "Every reader ignores X" is an absence claim too:
  enumerate every query of that data, not just the shared builders, since a direct lookup bypasses
  the filter; and when the filter needs a new input (a parent's id), check each caller passes it.
- **Covered elsewhere** ("the follow-up fixes that", "that's how the base branch does it"): check
  the order things ship in, since a fix landing after the risky window doesn't close it, and whether
  this change removed an invariant the base-branch logic relied on (copies it used to keep in sync).
- **Equivalence** ("this changes nothing observable"): check side-effect ordering separately from
  rendered output. When a change alters how many rows stand for one thing, check every reader that
  iterates them, inside the diff or not: work fanned out per row (a job queued per row's key)
  shrinks with it. Offering an existing helper in place of new code is one too: run the change's own
  cases through it, what it must keep and what it must reject, since a helper built for another
  input can drop what the change already handles.
- **Regression** ("this loses what the old provider gave us"): check what the code keeps of the old
  output today, not only what the old source delivered. A reader that already drops a field means
  there's nothing to lose. For a flow ("a re-read drops the user's edits"), write out the steps that
  lose it and check each can happen today: a step nothing calls yet, or a guard on the way (a
  version conflict), makes the loss latent, and the claim says so.
- **Redundancy** ("this buys nothing"): check whether the thing is load-bearing for a documented
  invariant. A `[]` dep array plus an `eslint-disable` is usually protecting a "runs exactly once"
  contract.
- **Detectability** ("this would only show up as X", "this fails quietly"): follow the bad case down
  every early return. An empty-input path that skips the check makes it silent, not visible as X.
  The reverse holds too: a miss no test catches isn't silent when its first use fails where people
  see it, such as a refusal with a clear message.
- **Reachability** ("a session can still reach X"): name what leads there, such as a listed skill or
  a pointer in a file that loads. Files merely on disk aren't a path, and an incident an old doc
  records may rest on a pointer since removed.
- **What the user sees** (a claim about rendered UI): find the component the live case mounts before
  quoting one. A flag or a count can route it to a sibling view that renders differently.
- **Implementability** ("we could just pass X here"): follow the value to whoever consumes it, since
  threading a field through a command whose only handler ignores it relocates the problem instead
  of fixing it. Then follow it to whoever else can supply it: a framework hook that reads request
  input before the handler's result lets the caller set the value. Then run it through every path
  that reaches that code (each input source, each caller): a suggestion whose premise holds on one
  (a source that carries the field) can be wrong on another that doesn't. A fix offered in passing
  ("if not, we could…") gets the same check as the main ask.
- **Untested** ("nothing tests X"): an absence claim. Search the test file for calls that set up X's
  inputs, not for test names: a `^test(` or `it(` grep skips parameterized `test.each(...)`
  blocks.
- **Disagreement** ("these two checks disagree on X"): confirm the same value reaches both by
  tracing its path between them. Storage that renames it, or a step that rewrites or fills it in,
  makes the gap unreachable, and "aligning" the checks then only moves where an edge case fails.
- **Free to tighten** (a type change): enumerate producers **including tests**. Loosely typed spec
  helpers (`Array<{ field: string }>`) are what a production-only sweep misses, so "free to
  tighten" becomes a red build.
- **How an external engine behaves** (a template language's escaping or scoping, a query planner, a
  provider's API): check it against that engine when a read-only call is available. A repo
  convention is a hint, not proof. The same goes for what a library or standard recommends (a
  framework's patterns, an accessibility rule): check it against the official docs for the version
  the repo uses, not memory. Recommended patterns change between versions, and a finding built on
  last year's advice reads as authoritative and is wrong.
- **Input shape** ("a gateway answers `{message}`", "a codeless 5xx means X"): before adding a rule
  that classifies what something sends, read what each real producer sends, from its code or a raw
  response. A framework's default error handler is a producer too: one can answer an unexpected
  error with a codeless JSON 500, so "codeless JSON means a gateway" sorted the server's own failures
  wrong.
- **Causation** ("this is what caused it"): when a change bundles fixes for several diagnosed
  causes, confirm each is load-bearing by removing it alone and re-testing. A cause inferred from
  reading code, rather than isolated by experiment, may not exist, and a fix for a non-existent
  cause still passes every test written for it. The same goes for a causal story you inherited:
  before repeating a brief's or ticket's account of what went wrong, check it against the code (a
  red CI job against its log: a retry of failed tests can clear the one a triage blamed), and
  trace the whole path rather than stopping at the one suspect it names. Ruling that suspect out is
  not the same as finding the cause, and a misattributed cause ships as documentation and
  invalidates the test plan built on it.
- **Rarity** ("this needs the same input twice", "only if X repeats"): walk the recovery path after
  a failure the change already admits (a wrong pick, a failed call, a user who sees no change and
  tries again). A retry is how the same input comes back, so the case that looks rare is often the
  recovery path.
- **Protection** ("this test guards the fix"): check that it would fail if the bug came back, by
  walking the fixture through the broken version of the code. A bot's "this proves X" is a claim,
  not evidence. A bug fix with no test that would fail without it is a finding too. A rejection
  case guards its rule only when its input passes every other rule: one an earlier check refuses
  passes whatever its rule does, so break that rule alone and watch the case fail.
- **Second-hand facts** (a shutdown, a rollout, a date you took from a note, a memory, a summary,
  another session's report, or your own read of live state such as a flag from earlier in the
  session): read the source before repeating it. A summary turns "scheduled for Thursday" into
  "done on Thursday", and live state changes while you work.

A caveat you notice in your own suggestion or fix gets said, even when it looks minor.

## Evidence that isn't

- **A filter over a failed command's output.** Check the command actually ran before trusting what
  its output does not contain: a grep for errors returns nothing when the compiler never started,
  and "no findings" and "never checked" look identical afterwards. Confirm the exit code and that
  the output has the shape you expect, then filter.
- **A check that doesn't enforce what you're claiming.** Verify code the way CI will, not just the
  way that's quickest. A test runner that strips types instead of checking them (vitest via esbuild,
  say) will happily pass code that fails the build, so a green scratch test proves nothing about
  types: run the real build or typecheck (`nx build <package>`, `tsc --noEmit`, `mypy`,
  `cargo check`, …). Code that doesn't compile costs a CI round and whoever handed it over their
  credibility.

## Left to the skill running it

When the check happens, and what a claim that fails it becomes: cut, turned into a question, or
handed to the user.
