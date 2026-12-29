---
name: fd-self-review
description: >-
  Review your OWN branch or uncommitted changes before pushing or opening a PR. Runs the repo's
  gates (lint, typecheck, build, tests), then correctness, simplification and security passes
  over the diff, plus architecture, UX, observability, customer-data, documentation, cost, React
  and accessibility passes when the change touches what they cover;
  fixes the clear findings and batches judgment calls for you, looping until the diff is clean. Use
  for "self-review", "check my diff", or before fd-pr-open. For someone ELSE's PR use fd-pr-review.
allowed-tools:
  - Skill(code-review)
  - Skill(simplify)
  - Skill(security-review)
  - Agent
  - Read
  - Grep
  - Glob
  - Edit
  - Bash(git status:*)
  - Bash(git diff:*)
  - Bash(git show:*)
  - Bash(git log:*)
  - Bash(git rev-parse:*)
  - Bash(git merge-base:*)
  - Bash(git branch --show-current)
  - Bash(npx nx affected:*)
  - Bash(npx nx eslint:lint:*)
  - Bash(npx nx test:*)
  - Bash(npx nx build:*)
  - Bash(npx nx format:write:*)
  - Bash(npx tsc:*)
  - Bash(npx prettier --write:*)
  - Bash(pnpm lint)
  - Bash(pnpm test:*)
  - Bash(pnpm build:*)
  - Bash(pnpm install)
  - Bash(yarn install)
  - Bash(yarn lint:*)
  - Bash(yarn test:*)
  - Bash(yarn build:*)
  - Bash(yarn workspace:*)
  - Bash(bun install)
  - Bash(bun run:*)
  - Bash(bun test:*)
  - mcp__ide__getDiagnostics
  # Step 3.6's second opinion (passes/second-opinion.md). Narrow to the non-interactive review
  # verb: this hands over your diff, so the grant should not also cover an interactive session or
  # a subcommand that writes. `devin -p` is the Devin CLI's print mode, which reaches Gemini.
  - Bash(codex exec:*)
  - Bash(devin -p:*)
---

# fd-self-review

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

The **verify** stage: put your own diff through the same scrutiny a reviewer would, *before* asking anyone else to look. Distinct from `fd-pr-review` (which reviews other people's PRs) — this is your work, and the point is to catch problems while they're cheap to fix.

The checks themselves live in `passes/` in this skill's folder, and `fd-pr-review` reads the same files. This file decides when each runs on your own diff and what happens to what it finds. Read each pass file when its step comes, not up front.

## Args (all optional)

- `--base <branch>`: what to diff against for "the change." Default: the merge-base with the repo's default branch (so it covers the whole branch, not just uncommitted work). Pass a parent branch for a stacked unit so it reviews only that unit's diff.
- `--task-slug <slug>`: when invoked by `fd-deliver`, so batched findings can be noted against the task.

## Step 1 — Scope the diff
- Compute the changeset: `git diff --name-only <base>...HEAD` plus any uncommitted changes (`git status --porcelain`). List the affected packages. **Resolve `<base>` to its remote-tracking ref (`origin/<base>`) when one exists** — in a worktree the local branch ref is frozen at creation time, so a bare name can be far behind and silently widen the diff to include other people's commits.
- Decide which **targeted passes** apply: every file in `passes/` and `passes/stack/` that has a *When it applies* section, by that section's own test. `passes/stack/` holds the ones for a language, framework or tool; the files with no such section are procedures other steps call. Give the architecture, UX and observability passes what they need to know first: the brief, ticket or project page for what's coming next and what the change should move, and the exercise pass's states when it ran. Note the ones that don't, so the report can say so.

## Step 2 — Automated gates (fix failures)
Run the repo-appropriate checks scoped to the change (don't reformat the world):
- **Read the repo first** — its `CLAUDE.md`/docs name the real lint, build, test and typecheck commands, and the package manager that runs them. Never assume a build system or a package manager.
- **A single command that bundles several gates is the whole gate.** When the repo says its one command already covers lint, types and formatting, run that and do **not** re-run the parts after it: a second pass costs minutes and can disagree with the bundled one. When it also formats, and formats more than the diff, it stays the gate: check `git status` after it and revert what it changed outside the diff, as the formatter rule below says.
- **Only when the repo names nothing**, fall back by ecosystem. nx monorepos: `npx nx affected --target=eslint:lint|build|test --base=<base> --head=HEAD` (fall back to `lint` if `eslint:lint` isn't the target). Typecheck via **IDE diagnostics first** (`mcp__ide__getDiagnostics`), falling back to scoped `npx tsc --noEmit`.
- **Repo addenda:** run any `verification_addenda` from `~/.agents/local/config.json` whose `when_paths_under` prefix matches a changed path — e.g. a subproject with its own build.
- **Check each gate actually ran** before trusting what its output doesn't contain: a filter over a failed command's output is not evidence (`passes/claims.md`, *Evidence that isn't*).
Fix failures at the source (preferred) or test. Run the formatter over **only the changed files** (`npx prettier --write <files>`, `ruff format`, `gofmt -w`, `cargo fmt --`, whatever the repo uses), never a format-everything target — it reformats unrelated code and buries the real diff.

## Step 3 — Compose the review passes

**Hand every pass the diff's location explicitly, and make it prove it found one.** A review command or agent resolves its target from the shell's working directory, which under `fd-deliver` is the main checkout, not the task worktree — so it reviews a clean tree and wanders into unrelated history without saying so. Put the worktree path in the prompt and require the reviewer to confirm a non-empty diff touching the expected paths *before* reviewing. (Step 3.6's second opinion is the exception: it gets the diff itself, never a path to the checkout, for the reasons `passes/second-opinion.md` gives.) A pass that can't state what it looked at has not run, whatever it reports — an empty diff and a clean diff produce the same verdict.

Run these over the diff and collect findings:
- **Correctness / bugs** (the primary hunt) — `Skill(code-review)` (bundled with Claude Code), with the diff as a revision range so it reviews this branch whatever is checked out: `<effort> origin/<base>...<branch>`. `<effort>` is local config's `code_review_effort` for this repo (its own `github/<owner>/<repo>` entry, else `*`, else `high`), read on every run. Never `--fix` or `--comment`: Step 4 decides what gets fixed. It runs as a background subagent and reports when done, so wait for its findings before Step 4. It doesn't read `REVIEW.md`; the convention sweep does. Not available (turned off with `skillOverrides`, or another harness) → launch a native review-focused `Agent` over the diff instead. `ultra`, a deeper review in the cloud that costs usage credits after a few free runs, only when the user asks for it.
- **Reuse / simplification** — `Skill(simplify)` (native built-in; quality only, applies its own fixes).
- **Security** — `Skill(security-review)` (native built-in) over the pending changes. It runs its own git commands in the session's working directory and ignores a worktree path given as args, so when the diff lives in a worktree (always under `fd-deliver`), launch an `Agent` with the security-review prompt and the worktree path instead, and require it to show the diff stat before reviewing.
- **Targeted passes (the ones Step 1 found apply)** — for each, launch a native `Agent` (general-purpose) over the diff, briefed with "Read and apply `<its file in passes/, by absolute path>`", in those words, which `fd-usage-insights` knows a pass by. Start it on the model local config's `pass_models` names for that pass under the harness you run in, by its folder in Flight Deck's `tools/` (`claude` for Claude Code, `codex` for Codex; the tool that starts a subagent takes it as `model`), read on every run: an entry there is the user asking for that model. No entry, `false`, or a harness that can't start a subagent on another model → the session's. In Codex, when `spawn_agent` takes a `task_name`, name it after the file, `pass_customer_data` for `customer-data.md`, with `_2`, `_3` after it when the session has used that name: its logs can hide the brief, so the name is what the pass is known by. Start it without the session's history (`fork_turns` `none`, or no `fork_context` where it takes that instead), which would cost more than the pass and carry your own view of the diff into it. The file is the whole checklist. Clear, bounded fixes are fix-now in Step 4; the trade-offs a file names are batched. A pass that doesn't apply is skipped, and the report says so.
Run the independent passes in parallel where the tooling allows.

## Step 3.5 — Exercise it
Whenever the changed behavior can run locally, user-facing or not, run it as `passes/exercise.md` says, from *this* checkout. For a fix, "works as intended" means the defect is gone. Name the states you exercised in the report, and what stayed unverified, so the PR can record the run. When it can't run locally, say why; "didn't run it" when it could have run blocks the merge (`fd-pr-merge` checks), rather than shipping as unverified. A setup gap (missing secrets, stale dependencies, an expired login) isn't a why: set it up, or ask the user for the one step only they can take. With `--task-slug`, append each friction note the pass asks for to the task ledger's `e2e_friction`.

## Step 3.6 — Second opinion, different model

Follow `passes/second-opinion.md`. Here the payload is `git diff $(git merge-base origin/<base> HEAD)` plus each changed file's full text from the worktree, and what comes back goes through Step 4 like your own findings. Step 4 also says when it runs again.

## Step 4 — Triage & fix (loop)
Triage fix-now vs batch:
- **Check the claim before acting on it.** A finding that asserts absence, equivalence, redundancy or the like gets checked as `passes/claims.md` says before you fix it: a wrong "this is redundant" becomes a fix that deletes load-bearing code.
- **Fix now** — clear, bounded, and you can verify the fix. Apply, then re-run the relevant Step-2 check. A finding that two readers of the same value can now disagree is fix-now when one side would offer what the other refuses, however rare: deferring it as "its own change" ships the bug.
- **Batch** — anything ambiguous, opinion-driven, cross-cutting, or where the "fix" needs a judgment call (including a Sonar/linter rule that fights another). Present these to the user with `file:line` + why-unsure; don't guess.
- After applying fixes, **re-review the changed areas** — don't stop at one pass; a fix can introduce a new issue. Loop Steps 2–4 until the automated gates are green and no clear findings remain.

**Converging with the second opinion.** Its findings are not privileged: triage them exactly like
your own, fix-now or batch. Then re-run Step 3.6 on the amended diff, up to `max_rounds`.

Three things end the loop, and one of them must:

- **Both clean.** Done.
- **The cap.** A second model will always find *something* on a large diff, so rounds are capped
  rather than run to silence. **The cap stops re-running the second opinion, not fixing.** A clear,
  bounded defect found on the final round is still fixed and still verified by your own Step 2
  gates — Step 4's ordinary rule — and the report says it landed after the last second-opinion
  round, so nobody reads it as having been double-checked.
- **A finding you think is wrong.** Do not edit code to make a reviewer stop saying it — that is
  how a correct implementation gets bent toward a misreading. State both positions with
  `file:line`, batch it, and let the user settle it.

A finding already batched does not restart the loop; re-raising it is the same finding, not a new
round.

## Step 5 — Convention sweep (reference, don't restate)
Apply `passes/conventions.md` to the diff, the repo's `REVIEW.md` included: it lists what a reviewer here will flag, so a miss caught now is one they don't have to raise. Flag anything off as a fix-now or batch item.

## Output
When the loop settles, report: gates status (green/what's red), what you ran it against (or why you couldn't), what you fixed, and the batch (unresolved items for the user), with the UX pass's designer verdict when it ran. If `--task-slug` was set, fold unresolved items into the task ledger's notes.

Then add one line to the **pass log**, `~/.agents/local/state/review-passes.jsonl`, outside the repos: `{"date", "skill": "fd-self-review", "harness" (its folder in Flight Deck's `tools/`), "repo", "target" (branch or PR), "passes": {"<pass>": {"applied": <bool>, "raised": <n>, "kept": <n>}}}`, with every targeted pass Step 1 considered, by its path under `passes/` without `.md` (`stack/react`). A pass that ran on its `pass_models` model adds `"model": "<that name>"`, which is how a trial's findings are told from the rest. `raised` counts the findings the pass reported; `kept`, the ones that survived triage as a fix or a batched item. A second opinion logs one entry per reviewer that ran, `second-opinion/<name>`, or `second-opinion` for an entry's single `command`, so the report compares the models. One line per run, not per loop. It's the evidence for deciding which passes earn their keep, so a pass that applied and found nothing is a line too. This stage does **not** commit, push, or open a PR — it leaves a clean, reviewed diff for the next stage (`fd-pr-open`).

## Step 6 — Capture learnings (self-educate)
After reporting, take one beat: did anything about *how this review ran* warrant a durable edit? Never invent one — "nothing to capture" is the common and correct answer, said in a line and moved past.

What actually recurs here:
- **A gate Step 2 got wrong** — the repo's real lint/test/build invocation, a bundled command whose parts shouldn't be re-run after it, a package manager the fallbacks don't cover.
- **A finding the user waved off** — something flagged that this codebase does deliberately. Record it so the next run doesn't re-raise it.
- **A pass that produced noise** instead of findings, or one that keeps earning its place.
- **A fix the loop kept making** that the code could have been written right for in the first place.

Route by **portability**, which decides the file:
- **Repo- or employer-specific mechanics** (the actual command, a nested pipeline, a host) → `verification_addenda` or another key in `~/.agents/local/config.json`. This skill travels between jobs.
- **A procedure that recurs on one project** → a project skill.
- **A convention that's the user's own taste** (they corrected something the review let through, or waved off something it flagged as theirs) → its file in `passes/personal-conventions/`, the personal layer, rather than the shared passes.
- **A lesson that would hold at any job** → the relevant section of this skill, or, when it's about a check itself, its file in `passes/`. `fd-pr-review` reads those too, so word the lesson for both: what the check looks for, not what happens to the finding here. A changed pass means checking the `fd-write-code` principle that cites it still agrees (`CLAUDE.md`).
- **A fix the code should have been written right for**, at the level of a principle rather than a convention (a convention goes to `personal-conventions/`, above) → `../fd-write-code/refs/principles.md`: a sharper principle, or a new one citing the pass that caught it.
- **A durable one-off fact** → a memory, not a rule.

**Under `fd-deliver`** (`--task-slug` set): don't edit a skill here. Hand the lesson up with the batch — `fd-deliver`'s end-of-run reflection owns the routing, and two skills acting on one lesson records it twice.

**Route it as `../fd-refs/self-educate.md` says**: local config and the companion's copy of a `personal-conventions/` file you write yourself; a lesson for this skill, a pass or `fd-write-code`'s principles goes to the Air Boss's inbox, naming the file, the section and the new wording.

Then log the run as `../fd-refs/run-log.md` says, whether or not there was anything to capture: a finding the loop fixed that a principle or pass should have prevented is a miss caught by `self`.

## Hard constraints
- Review *your* changes only; don't wander outside the diff hunting for unrelated issues (that's not the job, and it inflates scope).
- Don't invent findings to seem thorough — a clean diff is a valid result.
- Fix at the right layer: a real product bug the change exposes is fixed in source, not papered over in a test. For a problem *outside the task* — and the task decides that — take it only if it's a genuinely quick win; otherwise batch it rather than silently widening the diff.
- When the change bundles fixes for several diagnosed causes, or its commit message or description repeats an inherited account of what went wrong, check each cause as `passes/claims.md` (*Causation*) says before it ships. A fix for a cause that doesn't exist still passes every test written for it.
- Never bypass a check to make it pass.
