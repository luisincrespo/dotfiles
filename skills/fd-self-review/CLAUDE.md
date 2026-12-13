# fd-self-review: contributor notes

## Passes

- `passes/` holds the checks any change can raise; `passes/stack/` holds one per language, framework
  or tool. Both reviews, this skill and `fd-pr-review`, run every file in either folder that has a
  `## When it applies` section, by that section's own test. So a new pass is a new file: no list to
  edit anywhere. The files with no such section (`claims`, `exercise`, `second-opinion`,
  `conventions`) are procedures their own steps call; adding one to a step is a change to that
  step. `passes/personal-conventions/` holds the user's own conventions, a file per stack, which
  `conventions` reads.
- A pass has *When it applies* (a test a reviewer can apply to the diff, ending with how to say it
  doesn't), *What to know first*, *What to look for*, *The bar for a finding* and *Why it's a pass
  of its own*, and optionally *Left to the skill running it*. It says what to check, never what a
  finding becomes: that's the reviewing skill's.
- Each root cause has one owning pass. A pass that touches another's ground names the owner in a
  line.

## Adding a stack pass

`stack/official-docs.md` checks every language or tool in a diff against its docs for the version
in use. A tool gets a pass of its own only when there's more to say than the docs: patterns worth
calling out on every change. That pass layers on `official-docs.md`, which still runs for the
tool, and owns the findings it lists. `stack/react.md` is the model. A stack pass:

- reads the version and docs as `official-docs.md` says, plus anything that changes the rules for
  this stack;
- lists only what the docs don't settle, each finding linked to the doc page it rests on;
- leaves out what the repo's linter or type checker already reports;
- lets the repo's own guidance for the stack win where they differ;
- carries no taste: the user's own conventions for a stack go in that stack's file in
  `personal-conventions/`.

A project's own library gets no pass here: the repo supplies that guidance.

## Kept in step with fd-write-code

A principle in `../fd-write-code/refs/principles.md` that cites a pass is that pass's rule in a
sentence. Changing a pass means checking the principle citing it still says the same thing, and
the reverse.
