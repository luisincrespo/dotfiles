---
name: deliver
description: >-
  Drive a whole task end to end: understand, plan, execute, verify, open the PR, babysit it to
  merge, clean up, raise follow-ups. Handles one PR or a stack, deciding the breakdown itself. Use
  for "deliver/ship this", a pasted ticket to implement, or the full cycle; it can also adopt work
  already in flight and enter at the right stage. Composes understand-task, self-review, pr-open,
  pr-babysit, pr-merge and post-merge-cleanup, so reach for those directly only when you want a
  single stage.
---

# deliver

A conductor for the whole task lifecycle. It owns only the **spine** — phase sequencing, the gates between phases, a per-task **ledger**, and handoff — and delegates the actual work to focused sub-skills.

**Mostly autonomous.** Stop only at the `## Gates` below, the plan checkpoint always among them; don't manufacture other check-ins.

**Terminology.** Write **"PR"** on GitHub and **"MR"** on GitLab in everything you say to the user.

**A task is not necessarily one PR.** `deliver` runs at two levels:
- **Task level (once):** understand + plan — where planning decides the **PR breakdown** (`units[]`: 1..N PR-sized pieces, `independent` or `stacked`).
- **Per-unit loop:** execute → verify → open → babysit, run once per unit. N=1 is the simple single-PR path with no stack bookkeeping. With several units, more than one is usually in flight at once (a stack, or small independent PRs merged early), all from the task's one worktree.

## Args (all optional)

- `<task-ref>`: a ticket id/URL, a Slack link, or free-text describing the task. Default: the task stated in the conversation.
- `--resume`: continue an existing task from its ledger instead of starting fresh.
- `--stage <understand|plan|execute|verify|open|babysit|verify-staging>` (alias `--from`): force the entry stage for a task with no ledger — e.g. `--stage babysit` on a branch whose PR is already open. Overrides A0's auto-detection.
- `--interval <time>`: passed through to `pr-babysit`'s loop, or used for the task's own babysit loop (B4).
- `--_babysit`: internal — set by the task's babysit loop (B4) so a firing runs one babysit cycle for the task instead of re-entering A0.
- `--no-ticket-sync`: don't touch the associated tracker ticket's status (see `## Ticket status sync`). Default: sync when a ticket + a connected tracker exist.
- `--project-ref <url>`: the task's project background page, passed to `understand-task`. On a resumed or running task it adds the page late (see `## Project page`).
- `--no-review-ping`: passed through to `pr-open` — skip the review request (the reviewer proposal, or the Slack draft where that's the mechanism).

## Config

> **Local overrides.** Values below are portable defaults. If `~/.agents/local/config.json` exists,
> its keys override or extend them (schema: `~/.agents/local/config.example.json`); any key absent
> there keeps the default. `config.json` is machine-local and never committed.

- `PROTECTED_BRANCHES`: `["main", "master", "stage-*"]` + `protected_branches_extra`. Entries are **glob patterns**: a bare name matches exactly, `*` matches any run of characters. A branch is protected if it matches any entry — so `rc-*` covers every dated release candidate, and a literal `prod` still matches only itself.
- **Task ledger**: `~/.claude/cache/deliver/task-<repo-with-slashes-as-dashes>-<task-slug>.json`
  ```json
  {"task_ref":null,"project_ref":null,"session":null,"touches":[],"requirements":null,"acceptance":null,"plan_summary":null,"phase":"understand","worktree":null,"paused":null,
   "deferred_items":[],"e2e_friction":[],"carried_over":[],
   "ticket_sync":{"enabled":false,"in_progress":false,"in_review":false,"done":false},
   "units":[{"id":1,"title":null,"branch":null,"base":null,"kind":"independent","depends_on":null,"pr_number":null,"status":"pending","needs_staging_verification":false,"staging_watch":null,"staging_verified":null,"prod_checks":[]}]}
  ```
  `task_slug` = the ticket id if there is one (lowercased, e.g. `abc-1234`), else a short kebab slug of the task. `task_ref` holds `{tracker, id, url, current_status}` when the task has an associated ticket, else `null`. `project_ref` holds `{url, title, source}` when the task has a project background page (see `understand-task` Step 1), else `null`. `session` holds `{harness, id, name}` for the session running the task, and `touches` the files and contracts (APIs, schemas, events, flags) its units change: they're how sibling tasks on the same project find and read each other (`refs/sibling-sessions.md`).
- `TICKET_SYNC`: **on by default** when `task_ref` has a ticket AND its tracker connector (the Atlassian / Linear MCP) is available this session; `--no-ticket-sync` forces it off. Governs the `## Ticket status sync` transitions.
- `TICKET_DONE_CONFIRM`: `false` — set `true` to confirm before the final **Done** transition (the others always run autonomously).

## Phase A — Task level (once)

### A0. Entry point — resume, adopt, or start fresh
`deliver` is a front door from **any** starting point, not just the top. Resolve where to begin. Compute `task_slug` (ticket id lowercased, else a kebab slug of the task/branch) and the ledger path.

0. **A babysit firing** — `--_babysit` → load the ledger and, unless `paused` is set, run one B4 cycle for its in-flight units, nothing else. Done.
1. **Resume** — `--resume`, or a ledger already exists for this task → load it and jump to the first unfinished phase/unit. Done.
2. **No ledger** — resolve the **entry stage** from the strongest signal available (in precedence), then seed a ledger from current reality so the rest of the spine runs unchanged:
   - **Explicit** — `--stage` always wins.
   - **Session context** — if *this* conversation already establishes the task and how far it's gotten (we scoped it, agreed a plan, implemented/committed it, or opened a PR earlier this session), use that: set the task identity + entry stage and seed `requirements`/`plan_summary`/`deferred_items` from what was already done, so you don't re-run `understand-task`/plan on work you just did. It also disambiguates *which* task the current branch belongs to. (Caveat: a long or summarized session can be stale — treat session context as authoritative for *intent* but verify *artifacts* against the probe below.)
   - **Git/PR probe** — the objective ground truth: the sole signal on a cold start (no relevant session context), and the artifact cross-check otherwise. Probe platform + git state (`git remote get-url origin`, `git branch --show-current`, the default branch, and `gh pr list --head <branch>` / `glab mr list --source-branch <branch>`):

     | Observed state | Entry stage |
     |---|---|
     | ≥1 open PR/MR for the branch | **babysit** |
     | commits ahead of the default branch, no open PR | **verify → open** |
     | uncommitted changes, no commits ahead | **execute** (finish the in-progress change) |
     | clean branch with nothing ahead (or on the default branch) | **understand** (fresh start) |

   - **Reconcile the signals:** session context is authoritative for *task identity, requirements, plan, and deferred items*; **git/PR state is authoritative for artifacts** (which commits/PRs actually exist). If they disagree on the stage, trust the artifacts and say so; if it's ambiguous or material, ask rather than guess.
   - **Adopt into the ledger:** set `phase` = entry stage and mark earlier phases done. For every open PR found, add a `unit` with its `branch`, `base` (target branch), `pr_number`, `kind` (`stacked` if base ≠ default branch), `status:"open"`; if the branch has dependent PRs (a stack), adopt them all in stack order. For commits-no-PR, add one unit for the current branch (`status:"pending"`). Record `task_ref` if one was given, and `project_ref` from `--project-ref` or a `project_context` entry for the ticket's project. Then name the session as A1 says.
   - Announce the decision: `deliver: adopting <task> at the <stage> stage (<N> existing PR(s): <refs>).`

When the resolved entry stage is past understand/plan (adoption, `--stage`, or work already covered by this session), **skip A1/A2** — don't re-understand or re-plan work already in flight; go straight to Phase B at the entry stage. (A light read of an adopted PR's description to seed `requirements`/`plan_summary` is fine, but don't gate on it.)

### A1. Understand *(skip when adopting past this stage)*
- Invoke `Skill(understand-task)` with `<task-ref>`, `--task-slug <slug>`, and `--project-ref` when given. It writes `project_ref`, `requirements`, `acceptance`, seeds `deferred_items`, and — when the task has a ticket — records `task_ref` (tracker/id/url/current status) and `ticket_sync` (see Config's `TICKET_SYNC`).
- **Ambiguity gate:** if it stopped to ask, relay the question and wait. Otherwise continue.
- **Name the session** (once), now that the task's project is known: `<prefix>-<slug>`. The prefix is local config `session_name_prefixes` for the task's project, keyed like `project_context` (none when the project has no entry, and not repeated when the slug already starts with it); the slug is two to four words on the work (`brand-rollout-gate`). Under Claude Code, set it with the `session-name` skill, which leaves a name the user gave alone, so a later accepted plan doesn't override it either. Elsewhere, propose the name and ask the user to rename the session, once, in a line, without gating on it. Don't rename on later units or resumes. Record it in the ledger's `session` (`{harness, id, name}`) at the same time, so sibling tasks can reach this one. It happens here, before the plan checkpoint, because a session waiting on the user there is when its name in the dashboard matters most.

### A2. Plan + PR breakdown *(skip when adopting past this stage)*
- From the brief, form the smallest approach that satisfies the acceptance criteria (reuse existing code first). Decide the **breakdown** as `refs/breakdown.md` says: the seams to split on, size as a prompt to look for one, stack versus separate, and the guard against over-splitting.
  - One cohesive, reviewable change → **one unit** (`kind:"independent"`).
  - Separable along a seam, or too large for one review → **multiple units**. Mark them `stacked` when a later unit builds on an earlier unit's not-yet-merged code (base = the branch of the unit it depends on, its `depends_on`); `independent` when they can each target the default branch on their own.
- **Check sibling sessions**: before writing the plan, read the other open tasks for the same project and ask the live ones what their work changes that this plan touches, as `refs/sibling-sessions.md` says. Write this task's `touches` with the plan.
- **Follow the brief's Project context.** The plan says in a line how it fits the project's current state and in-flight work. A plan that departs from a decision recorded on the project page says so at the plan checkpoint, rather than quietly diverging.
- Write `plan_summary` and the ordered `units[]` (with `title`, `base`, `kind`, `depends_on`) into the ledger.
- **Plan checkpoint (gate) — always, no exceptions.** Present the plan + breakdown for approval via `EnterPlanMode` → `ExitPlanMode` before building, however small the change looks. "Straightforward" is your own estimate of work you have not done yet, and the runs where that estimate is wrong are precisely the ones worth catching while the cost is a sentence rather than a diff. Approving a one-line plan takes seconds; finding out the approach was wrong once a PR is open costs the review.
- **Size the plan to the change.** A single-unit fix deserves a line or two — what you'll change, and why it's the smallest thing that satisfies the acceptance criteria. Don't pad it to justify the gate: a long plan for a small change is harder to check than a short one, which defeats the point of asking. A multi-unit or stacked breakdown is where detail belongs, because the stack is itself the decision: one line per unit on what it does on its own, its rough size and whether it stacks, and for a single unit past the size prompt, the cuts considered and why it stays whole.

## Phase B — Per-unit loop

Set up **one integration worktree per task** if not already working in one, per global rule 12 (the repo's own worktree tooling first, since it encodes setup like certs, secrets and direnv; else `<repo_root>/.claude/worktrees/<task-slug>`), record its path as the ledger's `worktree`, and create a branch per unit inside it. Read the repo's `local_e2e` notes in local config before running that setup: they record this machine's known setup failures.

**This session owns the worktree's checkout.** Several units' PRs are often in flight at once while only one branch is checked out, so `pr-babysit`, `pr-merge` and `post-merge-cleanup` never switch branches: work that needs a PR's files waits in its state file until that branch is checked out here. The rules, and how this session runs that queued work, are in `refs/shared-checkout.md`; read it before the first switch. Take the checkout lock before switching branches or changing files, and release it once the change is committed.

**Follow the repo's location convention even when you skip its setup steps.** "I won't need a running stack" is a prediction about work you haven't done, and the location is not where it pays off: a worktree nested inside the main checkout silently inherits that checkout's `.envrc` and breaks every sibling-relative path the repo resolves (a template or asset checkout beside the repo root). And if you do skip the setup, still verify **in that worktree** — verifying from a checkout that is already installed and built hides exactly the missing-prerequisite failures a collaborator will hit first.

**Ticket → In Progress** (once): before the first unit's `B1` — or, on adoption entering past execute, right away — move the associated ticket forward per `## Ticket status sync`.

**Sibling sessions during the units**: before changing a file or contract in a sibling's `touches`, when a fix belongs in a sibling's work, and after a unit changes or merges something a sibling depends on, follow `refs/sibling-sessions.md`. Keep `touches` current when a unit changes what the task touches.

Then, driven by the breakdown:

- **Adopted units** (from A0 adoption or `--stage`): enter the loop at the resolved entry stage and **skip the earlier steps** — an already-open PR runs **B4 only**; a committed-but-unopened branch runs **B2→B4**. Only run B1 (execute) for units still `pending`. Don't create a new worktree/branch for a PR you're adopting — you're already on it; record the worktree it's in as the ledger's `worktree`.
- **Independent / sequential units:** by default run the full sub-cycle (B1→B4) for a unit and let it merge + clean up **before** starting the next (each later unit branches off the freshly-updated default branch). When the user wants pieces merged early, or a later unit doesn't need an earlier one merged first, build and open the next while earlier ones are in review, branching off the current default branch, and babysit the open ones together (B4).
- **Stacked units:** run **B1→B3 for every unit first** (build + verify + open each, stacking bases: unit 1 off the default branch, each later unit off the unit it depends on, each ready for review unless `pr-open` Step 5 says draft), then babysit them together (B4). Merges still go **bottom-up**: `pr-merge` won't merge a unit into another unit's branch, so each waits until the one below merges and its `post-merge-cleanup` retargets it.

For each unit:

### B1. Execute
- **Risk gate** before starting: stop and check with the user before public-API changes, auth/security-sensitive or PII paths, destructive/irreversible actions, anything on a protected branch, or clearly cross-team/higher-risk work (the user's habit: do the low-lift part now, hand off the rest → log the hand-off to `deferred_items`). **A change that grants its own author access or privileges always stops here**, even when the user asked for it and it looks routine — confirm the access is actually needed before opening, not after. **Removing or weakening a test is a coverage decision, never a silent fallback** — even when an approved plan listed it as one: stop and confirm it with evidence nothing is lost before opening.
- Create the unit's branch off its `base` in the task worktree, holding the checkout lock (`refs/shared-checkout.md`) until the unit's change is committed. Implement the smallest change that satisfies this unit, written as `Skill(write-code)` says: the user's principles, their conventions and the repo's `CLAUDE.md`, and the review passes that will check it in B2. Anything you consciously punt → append to `deferred_items`. Commit (ticket-prefixed if the task has an id). Update the unit `status:"executing"`.

### B2. Verify
- **Reassess the split as the code grows**, before self-review: a unit whose diff passes the size prompt or picks up a second concern is cheaper to split now than after review (`refs/breakdown.md`, *When the code says otherwise*).
- Invoke `Skill(self-review)` with `--base <unit base>` and `--task-slug <slug>`. Address its fix-now items; relay its batch. **Loop B1↔B2** until the gates are green and no clear findings remain.

### B3. Open
- **Final check of the split.** Measure the unit's diff against its base (`git diff --stat <unit base>...HEAD`) and read it for a concern the plan didn't foresee, against `refs/breakdown.md`. Propose a change only for something new: an unforeseen concern, or growth well past what the user approved. Otherwise one line says why the breakdown still holds. A split follows that file's steps for splitting a built branch, and each new unit goes back through B1/B2.
- Invoke `Skill(pr-open)` with `--target <unit base>` and `--task-slug <slug>`. It creates the PR (ready unless it isn't, per its Step 5) and records `pr_number` / `status:"open"` in the unit. For a **ready** PR it also asks for review (Step 7): reviewers proposed for the PR itself where the repo works that way, else a Slack ping drafted via `my-voice`. Neither blocks — the PR is already open, so carry straight on to B4 and add reviewers when the user answers. Pass `--no-review-ping` through.
- **Ticket → In Review** (once per task): when every unit's PR has been sent for review (reviewers requested, or the review ping sent), not when the PRs open. A draft, or a PR held back for the user's own test, isn't in review yet, and a ticket in review tells teammates the work is ready for them. On adoption, when A0 found every unit's PR already sent for review. Move the ticket forward per `## Ticket status sync`.

### B4. Babysit → merge → cleanup
- **One unit in flight:** invoke `Skill(pr-babysit)` with the unit's PR ref, `--task-slug <slug>` (and `--interval` if set). It loops on CI/comments/keep-current and, when merge-ready, chains `Skill(pr-merge)` → `Skill(post-merge-cleanup)`.
- **Several in flight:** Monitors carry this, one per PR, and a session can hold many. What it holds only one of is the self-paced fallback wakeup: each `pr-babysit` loop started replaces the previous PR's, and stopping one PR's loop when it merges ends the wakeup for all of them. So run one loop for the task: `Skill(loop)` with `/deliver <task_slug> --resume --_babysit`, and one Monitor per in-flight PR, built from `pr-babysit`'s Phase -1 signature. A Monitor event runs `Skill(pr-babysit) <pr> --once --task-slug <slug>` for that PR; the fallback wakeup runs it for every in-flight PR; either then runs the queued checkout work (`refs/shared-checkout.md`). Once this loop runs, keep it until every unit is `merged` or `closed`, even with one PR left: handing the last PR back to its own `pr-babysit` loop would leave the task's queued checkout work with no one to run it. While any PR is in flight, end **every** turn of this task by re-arming it, including turns spent building another unit, since an interactive turn replaces the one that would have re-armed it. Add and drop Monitors as units open and merge.
- **A PR that merged or closed elsewhere:** `pr-babysit --once` returns `merged` or `closed`. For a merge, run `Skill(post-merge-cleanup)` for it as `pr-merge` would have (dependents, ledger, branch); for a close, mark the unit `closed` and ask the user what becomes of its work. Either way, drop its Monitor only.
- **`pr-merge` does not confirm before merging.** If the user adds a merge precondition the platform can't see (an RC cut, a freeze) and then steps away, pause the task rather than let the condition lift unattended: set the ledger's `paused` to the reason, stop the loop **and** every Monitor of the task (a Monitor event would otherwise still run a cycle), and resume with `--resume`, which clears it. A firing that finds `paused` set does nothing.
- `post-merge-cleanup` marks the unit `merged`, advances any stacked dependents, and — on the **last** unit — proposes the task's `deferred_items` as follow-ups (approval-gated). A follow-up the user raises mid-task ("let's add a follow-up") goes in `deferred_items` too, not straight into a ticket: it's decided with the rest when the ledger closes, unless the user says to file it now. Don't put deferred items up for decision before then: "what's left?" mid-task asks for the remaining work (units, checks, merges), not follow-ups.
- Advance to the next unit until all are `merged`.

### B5. Verify on staging (deploy-gated, resumable)
A unit whose PR carried the repo's needs-testing label isn't finished at merge: someone has to exercise it on the deployed environment, and it should happen as soon as the merge reaches staging, so a pending label doesn't hold up a release. `post-merge-cleanup` sets `needs_staging_verification` on the unit; this step clears it. Config comes from the repo's `staging_verification` entry in local config.

- **Watch for the deploy from the merge on.** Once `post-merge-cleanup` flags a unit, arm a Monitor that runs the repo's `deploy_state_cmd` against the unit's merge sha every few minutes and emits a line when every track the unit touched (server, client, agent image: read each, not the composite) has reached staging. A Monitor expires after 30 minutes, so pair it with a fallback wakeup and re-arm it while the unit is pending, as `pr-babysit` does for its signals. Record it on the unit as `staging_watch: {sha, tracks, armed_at}`, so `respawn`, `eod` and a resume re-arm it. Still not on staging a few hours after the merge: stop watching, say what deploy-state shows, and end the turn on `needs input:`.
- **Run the rest of this step the moment the watch fires**, for every unit with `needs_staging_verification: true` that hasn't passed yet. A unit that failed stays pending, label on, until its fix is verified or the user clears it. It's also entered by hand, with `deliver --stage verify-staging` or when the user says a deploy is ready to test. When the ask is broader than one task ("anything pending?"), don't stop at this ledger — it only knows units this task opened. Enumerate the user's recent merged PRs and read each one's labels directly; `--label` filters query a search index that lags both ways, so it both misses entries and reports ones already cleared.
- **Confirm the unit is actually deployed first.** Merged is not deployed, and a stack merges one unit at a time, so testing a unit still sitting on a branch produces findings that describe nothing. Run the repo's `deploy_state_cmd` against the unit's merge sha, read each surface separately rather than a composite verdict, and skip any unit that hasn't landed yet, saying so.
- **Take the steps from the unit's own PR description**, not from memory and not from a sibling unit's plan. That Test Plan section is the authored, reviewer-facing one, and it's what the label refers to.
- **Drive the deployed environment** (`staging_url`) the way `self-review`'s `passes/exercise.md` drives local: real clicks, and both the cancel and the confirm path of anything destructive.
- **Attribute failures before reporting them.** Check whether the same failure reproduces without the unit's change; a bug that pre-dates it is not a regression, and calling it one costs a deploy. Say which of the two you established. For a failure the unit didn't cause, `../write-code/refs/regressions.md` says what to find out next: when it broke, whose change it was, and whether a gate decides it.
- **Record the outcome** in `staging_verified` as `{at, sha, result}`. On a fail, report and stop: the fix is a new unit, not an edit to a merged one.
- **Record the friction** in `e2e_friction`, as `exercise.md`'s *Note the friction* says. `post-merge-cleanup` proposed fixes for what was recorded up to the last merge; once no unit is left pending verification, propose fixes for what's been recorded since, the same way (its Step 6).
- **On a clean pass, clear the label without asking**: post a one-line note on the PR saying what was verified and against which sha, then `gh pr edit <n> --remove-label <needs_testing_label>`, then whatever else the repo's `staging_verification` notes say clearing it takes (a release checklist already cut, say). Record the pass in `staging_verified` only once the label is off; a step that fails before that leaves it on and gets reported. The user chose this so a pending label doesn't hold up a release while they're away. The label is the signal: it's what the reminder and release-candidate workflows query, and an unresolved one blocks the promotion to production. Anything short of a clean pass (a failure, a step that couldn't run, a result you can't attribute) leaves the label on: report it and end the turn on `needs input:`.
- **Production checks after it lands.** A unit's PR description can name checks for once it's live in production (its "After it lands" section, or the Working signal in its risk table). Staging verification doesn't cover them. Record them on the unit as `prod_checks` at merge, run them once `deploy_state_cmd` shows the unit in production, and record each result. They keep the ledger open like a pending staging verification.

## Gates (the only reasons to stop)

- **Ambiguity** — requirements/acceptance genuinely unclear, or a material choice between different solutions that changes scope. Surfaced by `understand-task`; relay and wait.
- **Plan checkpoint** — **always**, before building anything (plan mode). Sized to the change, never skipped for being small.
- **Risk** — before public-API/auth/security/PII/destructive/protected-branch/cross-team actions (B1), before a merge (owned by `pr-merge`'s conditions), and before filing any follow-up ticket (owned by `post-merge-cleanup`).

Everything else runs autonomously — including auto-fixing CI, addressing clear AI-reviewer comments, and merging with confidence once every condition holds.

## Handoff / resume

The ledger is the single source of truth for the task's state. On any pause (a gate, `/loop` between babysit cycles, end of session), it already holds `phase`, per-unit `status`, `deferred_items`, and PR numbers — so a later `deliver --resume` (or a fresh session) picks up exactly where this left off. Keep a one-line status when you pause: `deliver: task <slug> — unit <i>/<N> in <phase>; <what's next>.` With several in flight, name each: `units 1 (babysit), 2 (babysit, waiting for a checkout), 3 (execute)`.

**One ledger per task; hand items across explicitly.** When one session runs two tasks, keep each task's work in its own ledger and its own loop. When a finished task's ledger should close but an item is still pending (a post-deploy check, a reminder), move it into the active task's ledger under `carried_over` as `{from, item, owner}`, then close and archive the old one. On resume, handle `carried_over` items before the task's own next step, and drop each once done.

## Project page

A task can belong to a project whose engineering background lives on one page (`project_ref`, resolved by `understand-task` Step 1). It is not the ledger, and the two never swap roles:

| | Ledger | Project page |
|---|---|---|
| **Scope** | this task | the whole project, across tasks |
| **Holds** | the pipeline's state: stage, units, PRs, deferred items | background: decisions, constraints, direction |
| **Written by** | this pipeline, constantly | the user, other agents, and this pipeline, narrowly |
| **Lives** | a private local cache file | a shared page |

So task state never goes on the page, and a project decision never lives only in the ledger, which stores the page's link, never its content. The page is shared: the user and other agents edit it too, so what you read is a snapshot.

- **Re-read it before relying on it** — on resume, at the plan checkpoint and before each unit's execute when its last-edited time has moved since your last read (`../understand-task/refs/project-brain.md`, *Reading it*), and always right before writing to it. A change since the last read that bears on finished work goes to the user as a question, as a late page does.
- **It can arrive late** — in the conversation, or as `deliver --resume --project-ref <url>`. Record it as `project_ref`, offer to save it under `project_context`, read it as `understand-task` Step 1 does, and apply it from the current stage on: add a Project context section to the brief, follow it for units not yet built, and check what's already built or open against it. A conflict with finished work goes to the user as a question; don't rework a unit or an open PR on your own.
- **The page's own rules come first.** A page that says how to update it (what agents may change, where decisions and questions go, how edits are logged) overrides the defaults in the next bullet, which are for a page that doesn't.
- **Update it when the task settles something the rest of the project should know**: a decision approved at the plan checkpoint, a constraint or trap found in the code, a change of direction the user agreed to, and the project's current state when a unit merges or ships (what's live, what's in flight). Not PR-by-PR progress or review history, which belong in the archive if anywhere, nor anything only this task needs. Re-read it first, then edit it the way `../understand-task/refs/project-brain.md` says: replace the line a change supersedes rather than appending, stay under the brain's cap, move history to the archive; never rewrite the page wholesale or remove what someone else wrote without moving it to the archive. Say what you changed in your report. When what you learned contradicts the page, ask the user rather than editing the page to match: it's the source of direction. A connector that can't write → give the user the text to add.

## Ticket status sync

When the task has an associated tracker ticket (`task_ref`) and `ticket_sync.enabled`, `deliver` moves it **forward** through the workflow as work progresses — autonomously (a low-risk internal status update), and only ever forward. The mechanics (read current status → valid transitions → match intent → forward-only guard → apply, via the connected Atlassian/Linear MCP) live in **`refs/ticket-status.md`** — Read it and follow it for each transition.

Three milestones:
- **→ In Progress** — start of Phase B (first unit's execute begins). Fires once.
- **→ In Review** — once every unit's PR has been sent for review (reviewers requested or the review ping sent), not merely opened. Fires once.
- **→ Done** — owned by `post-merge-cleanup`, **not here**: `pr-babysit` self-wraps in `/loop`, so the merge happens detached from this conductor across later turns. `post-merge-cleanup` runs *at* merge completion, on the **last** unit, and does the Done transition there (gated on the same `ticket_sync.enabled`).

Guards (all in the ref): skip silently if no ticket / the tracker MCP is absent this session / `--no-ticket-sync`; never move a ticket backward or fight a manual move (forward-only via a status-rank table); record each transition in `ticket_sync` so it's idempotent across `/loop` cycles and resumes.

## Learn from every iteration

Two triggers keep the pipeline sharpening:
- **When the user corrects how you ran the cycle** — a phase they wanted skipped or added, a gate that should/shouldn't have stopped, a wrong-sized breakdown, a convention missed — treat it as a durable lesson, not a one-off.
- **End-of-run reflection (proactive — do this, don't wait to be told).** When a run finishes — the task's last unit merges, or you pause/stop mid-way — take one beat and ask: *did anything about how this ran warrant a skill or memory edit?* (a gate that mis-fired, a phase you improvised, a breakdown that was the wrong size, a repeated manual step worth encoding, a convention you had to be reminded of). If yes, act on it now (routing below). If nothing surfaced, say so in one line and move on — never invent a lesson to seem diligent.

Fold each real lesson into the **right** place: spine/gate/breakdown lessons here in `deliver`; stage-specific lessons into `understand-task` / `write-code` / `self-review` / the `pr-*` skills; a procedure that recurs on one project into a project skill (global rule 13); a preference that's the user's own taste into the personal-layer file it belongs to (the repo README's *Make it yours* lists them); durable facts into a memory. **Apply each skill edit yourself and say what you changed** (which skill and section, and the new wording), unless it's consequential (global rule 13); prefer refining or replacing an existing line over adding one. A one-off fact is a memory, not a skill rule — write those directly and mention them. If an edit grows a section, cut a sentence elsewhere.

## Hard constraints

- Carry no conventions of your own — defer to repo `CLAUDE.md`, the nearest module `CLAUDE.md`/`AGENTS.md`, and the user's memories at every step. Don't duplicate them here.
- Never start execution on a `PROTECTED_BRANCHES` branch. Never merge outside `pr-merge`; never delete a branch/worktree outside `post-merge-cleanup`.
- Only this session switches branches in the task worktree, with a clean tree and the checkout lock free (`refs/shared-checkout.md`).
- Respect every sub-skill's own hard constraints (rebase/force-push rules, `--no-verify` limits, never touching human threads, no Slack without approval, no follow-up filed without approval).
- Outward-facing written content — PR titles/descriptions (`pr-open`) and review-thread replies (`pr-babysit`) — is written in the user's voice via the `my-voice` skill (see their **Voice** notes); a reply to a human still needs the user's approval.
