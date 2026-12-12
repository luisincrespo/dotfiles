---
name: fd-pr-babysit
description: >-
  Babysit an already-open MR/PR through to merge-ready. Each cycle brings the branch current with
  its base, resolves conflicts, auto-fixes safe CI failures (lint, format, typecheck, build, unit
  tests), sweeps every comment stream and addresses clear AI-reviewer notes while batching
  anything human-authored, and keeps the title and description current. Hands off to fd-pr-merge
  when ready, and self-wraps in /loop. It does not create the PR; that is fd-pr-open.
allowed-tools:
  - Bash(glab api:*)
  - Bash(glab mr view:*)
  - Bash(glab mr list:*)
  - Bash(glab mr update:*)
  - Bash(glab ci:*)
  - Bash(gh api:*)
  - Bash(gh pr view:*)
  - Bash(gh pr list:*)
  - Bash(gh pr edit:*)
  - Bash(gh pr comment:*)
  - Bash(gh pr checks:*)
  - Bash(gh repo view:*)
  - Bash(gh run view:*)
  - Bash(gh run list:*)
  - Bash(git remote get-url:*)
  - Bash(git add:*)
  - Bash(git commit:*)
  - Bash(git push)
  - Bash(git push origin:*)
  - Bash(git checkout --:*)
  - Bash(git status:*)
  - Bash(git log:*)
  - Bash(git rev-parse:*)
  - Bash(git branch --show-current)
  - Bash(git fetch origin:*)
  - Bash(git merge-base:*)
  - Bash(git merge origin/:*)
  - Bash(git merge --ff-only origin/:*)
  - Bash(~/.claude/skills/fd-deliver/checkout.py:*)
  - Bash(git merge --abort)
  - Bash(git merge --no-edit:*)
  - Bash(git rebase origin/:*)
  - Bash(git rebase --abort)
  - Bash(git rebase --continue)
  - Bash(git reset --hard:*)
  - Bash(git commit --no-edit)
  - Bash(git diff --name-only:*)
  - Bash(git grep:*)
  - Bash(git checkout --ours:*)
  - Bash(git checkout --theirs:*)
  - Bash(git rev-list --count:*)
  - Bash(git push --force-with-lease origin:*)
  - Bash(npx nx eslint:lint:*)
  - Bash(npx nx format:write:*)
  - Bash(npx nx test:*)
  - Bash(npx nx build:*)
  - Bash(npx nx affected:*)
  - Bash(npx nx storybook:*)
  - Bash(pnpm lint)
  - Bash(pnpm test:*)
  - Bash(pnpm build:*)
  - Bash(npx tsc:*)
  - Bash(npx prettier --write:*)
  - Bash(pnpm install)
  - Bash(jq:*)
  - Bash(~/.claude/skills/fd-merge-freeze/freeze.py:*)
  - Bash(~/.claude/skills/fd-deliver/ledger.py:*)
  - Bash(curl:*)
  - Bash(mkdir -p:*)
  - Bash(cat:*)
  - Bash(~/.claude/skills/fd-pr-babysit/pr_state.py:*)
  - Skill(loop)
  - Skill(fd-pr-merge)
  - Skill(fd-my-voice)
  - Read
  - mcp__playwright__browser_navigate
  - mcp__playwright__browser_wait_for
  - mcp__playwright__browser_take_screenshot
  - mcp__playwright__browser_resize
  - mcp__playwright__browser_close
---

# fd-pr-babysit

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

The babysit stage of the `fd-deliver` pipeline (creation is `fd-pr-open`, merging `fd-pr-merge`, cleanup `fd-post-merge-cleanup`). Write **"PR"** on GitHub, **"MR"** on GitLab in all user-facing text.

## Args (all optional)

- `<mr-ref>`: URL, `!123`/`#123`, or branch name. Default: current branch.
- `--task-slug <slug>`: the `fd-deliver` task this unit belongs to (passed through to `fd-pr-merge`). Omit when standalone.
- `--lock-token <token>`: the checkout lock the caller holds (`../fd-deliver/refs/shared-checkout.md`); a lock naming it counts as yours. Set by `fd-deliver` when it runs queued work.
- `--once`: run one cycle, no auto-loop.
- `--interval <time>`: fixed polling interval (e.g. `5m`). Default: dynamic pacing (~270s while CI runs, ~1200s idle).
- `--_looped`: internal flag — never pass manually.

## Config

> **Local overrides.** Values below are portable defaults. If `~/.agents/local/config.json` exists,
> its keys override or extend them (schema: `~/.agents/local/config.example.json`); any key absent
> there keeps the default. `config.json` is machine-local and never committed.

- `AI_REVIEWER_USERNAMES_GITLAB`: `[]` + `ai_reviewer_usernames_gitlab` (empty ⇒ every comment batches as human)
- `AI_REVIEWER_USERNAMES_GITHUB`: `["cursor"]` + `ai_reviewer_usernames_github` (`cursor[bot]` = Cursor Bugbot; 2.1 strips the `[bot]` suffix before matching)
- `PROTECTED_BRANCHES`: `["main", "master", "stage-*"]` + `protected_branches_extra`. Entries are **glob patterns** (a bare name matches exactly, `*` any run of characters); a branch is protected if it matches any entry.
- `AUTO_FIX_CATEGORIES`: `["lint", "format", "typecheck", "build", "unit-test"]`
- `SONAR_HOST_URL`: `sonar_host_url`
- `SONAR_TOKEN_FILE`: `~/.claude/secrets/sonar.env` (exports `SONAR_TOKEN`)
- `SCREENSHOT_WIDTH_PX`: `400` (~640 for full-page/wide layouts)
- `SCREENSHOT_MARKER`: `<!-- pr:screenshots:start -->` … `<!-- pr:screenshots:end -->`
- `BOT_USERNAME_PATTERN`: `/^project_\d+_bot_/`
- `BOT_NOISE_BODY_MARKERS` (skip on match): `<!-- STORYBOOK SNAPSHOT MESSAGE`, `<!-- STORYBOOK PREVIEW MESSAGE`, `<!-- SNAPSHOT MESSAGE`, `<!-- build-artifacts`, `<!-- definition-of-ready-status -->` + `bot_noise_body_markers_extra`
- `BOT_ACTIONABLE_BODY_MARKERS`: `["DangerID: danger-id-Danger", "dangerJS"]` (2.1's DangerJS rule)
- `REBASE_SYNC_REPOS`: `[]` + `rebase_sync_repos` — repos whose `CLAUDE.md` mandates rebase-before-push. For these, sync/conflict steps **rebase onto the target and force-push with `--force-with-lease`** instead of merging forward. Derive `SYNC_STRATEGY = "rebase"` if `repo_id` matches, else `"merge"`.
- **State file**: `~/.claude/cache/deliver/pr-<platform>-<repo-with-slashes-as-dashes>-<number>.json` (the `fd-deliver`-family namespace). `pr_state.py`, in this skill's folder, keeps it; it names the PR `<pr>` = `<platform>:<repo path>#<number>`, the repo's path (`<owner>/<repo>`, or the GitLab project's path, never its numeric id, so the file keeps the name it always had), and its docstring has the usage.

## Shared checkout

**This skill never switches branches.** A `fd-deliver` task keeps every unit's branch in one worktree,
and the `fd-deliver` session's agents check out whichever one they're changing, so this PR's branch is
often not the one checked out. Read `../fd-deliver/refs/shared-checkout.md` (from this skill's folder)
once per session. Phase 0.4b derives `checked_out`; every phase that changes files runs only when
it holds, and otherwise queues the work in `state.needs_checkout` for whoever has the checkout.
The rest (CI, comments, replies, the title and description, keeping the branch current) runs
regardless.

## Phase -1: Auto-wrap in /loop

If args contain `--_looped` or `--once` → skip to Phase 0. Otherwise invoke `Skill(loop)` with `[<interval>] /fd-pr-babysit <mr-ref> [--task-slug <slug>] --_looped` and return without running this cycle. A harness with no `loop` and no self-paced wakeup (`../fd-deliver/refs/harness.md`) runs this cycle as `--once` instead, and ends the turn with when the next check is due and the command that runs it: nothing watches between turns, so don't say it's watching.

**Monitor signature — poll the signal, not the churn.** When `loop` arms a Monitor for the MR/PR,
build its change signature from: `state`, `is_draft`, `reviewDecision`, `head_sha`, the **names** of
failing checks, a binary `running`/`all-done` for CI, whether it **conflicts** with its base (GitHub
`mergeable == CONFLICTING`, GitLab `has_conflicts`; hold the last known value while GitHub reports
`UNKNOWN`, which it does while recomputing), the number of **open review threads**, and the counts
of **human** reviews and of comments with the latest edit time among all reviews and comments
(GitHub `lastEditedAt`, GitLab a note's `updated_at`), **taken excluding the account this session
posts as**: a reply you post lands under that account (on GitHub a thread reply registers as an
empty-bodied review), so raw totals wake the loop on its own previous cycle. Tell a bot by the
GraphQL author's `__typename` (`Bot`), not its login: GraphQL drops the `[bot]` suffix the REST API
shows. Add, for each of the repo's `RISK_REVIEWERS` (`fd-pr-merge`), whether its verdict is on the
current head: once `reviewDecision` reads APPROVED, a bot's approval of a new head changes nothing
else here, so the loop would sleep through the last thing `fd-pr-merge` condition 10 waits on.
Count open threads, not reviews: a bot reviewer's clean re-review on each push adds a review but no
thread, so a review count wakes the loop on nothing, while a real finding, from a bot or a human,
always opens one. Don't drop a bot from the signature to quiet it; that hides its findings too.
The edit time is the one widening that pays its churn: a bot that adds findings by editing its
comment in place changes no count, and a review bot's advisory sat unweighed for three days that way
(Dec 5–8). A bot rewriting its summary after a push costs a wake. A comment that only reports
status (a preview deploy, test results, a tracker linkback) can be left out, by its marker, not its
author: one bot account can post an advisory's findings too. A gate's verdict or reasoning isn't
status: an approval bot edited its risk from medium to high in place on Dec 8.
Leave out `mergeStateStatus` (the conflict flag is the part of it that matters) and any per-check
running *count*: both flap on their own (GitHub recomputes merge state unprompted, and a draft is
permanently `BLOCKED`), each flip burning a wakeup on nothing. Resist widening any of these "so
nothing is missed": every false wake is churn, and the skipped/neutral check states are the usual
way in. When any API call in the loop fails, **skip the cycle** rather than substituting a
placeholder like `?`: it changes the signature and fires twice, once out and once back. A re-armed
Monitor compares with the last signature the previous one saw, kept in a file beside the PR's state
file, not with its own first poll: taking that poll as a silent baseline sleeps through whatever
changed between the two (an approval went unseen for two ticks).

**Re-arm on every turn, not just loop turns.** An interactive exchange replaces the turn that would
have called `ScheduleWakeup`, so a conversation silently ends the watch, and the longer the
conversation, the likelier it is off. While a babysit is active, end *any* turn that touched this PR
by re-arming, and say when the next check is. If you cannot tell whether a wakeup is pending,
re-arm: a duplicate is replaced, a missing one goes unnoticed until the user asks.

**Under a `fd-deliver` task with several PRs in flight, `fd-deliver` runs the loop.** A session holds one self-paced wakeup, so a second PR's loop would replace the first's: `fd-deliver` runs one loop for the task and calls this skill with `--once` per PR (its B4).

**One loop per PR, one task per loop.** Don't append another task's chores (a staging check, another
PR's watch) to this loop's prompt: every firing re-reads it, so piggybacked work runs under the
wrong task's state and blurs which ledger owns it. Give that work its own loop or monitor.

## Phase 0: Detect platform, resolve MR/PR, load state

**Under a task (`--task-slug`), check first that this session still holds it**:
`../fd-deliver/ledger.py hold <ledger>` (`<ledger>` is `<repo-with-slashes-as-dashes>-<task-slug>`),
as `../fd-deliver/refs/ledger.md` *Holding a task* says. Held by another session → stand down as it
says (this loop and this PR's Monitor included) and return; any other exit but 0 → as that file
says too. Skip the check when this turn already ran it for the task (`fd-deliver`'s loop, or its
queued checkout work, calling this cycle): it pulls the shared state each time. A cycle that
changed the ledger ends by pushing it, as that file says.

### 0.0 Platform
`git remote get-url origin` → `github.com` ⇒ `github`; `gitlab` ⇒ `gitlab`; else announce and stop. Set `AI_REVIEWER_USERNAMES` from the matching list.

### 0.1 Resolve via CLI; map to unified fields
- **GitLab**: `glab mr view [<arg>] --output json`
- **GitHub**: `gh pr view [<arg>] --json number,headRefName,baseRefName,url,title,state,mergedAt,mergedBy,closedAt,headRefOid,isDraft,mergeable,mergeStateStatus,reviewDecision,statusCheckRollup,reviewThreads,author,autoMergeRequest`. Derive `repo_id` (`<owner>/<repo>`) from the remote.

| Unified | GitLab | GitHub |
|---|---|---|
| `number` | `iid` | `number` |
| `repo_id` | `project_id` | `<owner>/<repo>` |
| `source_branch` | `source_branch` | `headRefName` |
| `target_branch` | `target_branch` | `baseRefName` |
| `web_url` | `web_url` | `url` |
| `state` | `opened`/`closed`/`merged` | `OPEN`/`CLOSED`/`MERGED` (lowercase) |
| `head_sha` | `sha` | `headRefOid` |
| `is_draft` | `work_in_progress`/`draft` | `isDraft` |
| `has_conflicts` | `has_conflicts` | `mergeable=="CONFLICTING"` OR `mergeStateStatus=="DIRTY"` |
| `mergeable` | `merge_status=="can_be_merged"` | `mergeable=="MERGEABLE"` AND `mergeStateStatus=="CLEAN"` |

### 0.2 Branch guard
Abort if `source_branch` matches `PROTECTED_BRANCHES`.

### 0.3 Terminal state
A merged/closed MR/PR won't be revisited — **delete its state file and stop** (`fd-pr-merge`/`fd-post-merge-cleanup` handle in-skill merges; this catches merges/closes done elsewhere):
- **Under `fd-deliver` (`--task-slug`)**: don't stop any loop or tell the user to; the task's loop serves its other PRs too. Return `merged` or `closed`: `fd-deliver` runs `fd-post-merge-cleanup` for a merge done elsewhere, marks a closed unit `closed`, and drops that PR's Monitor.
- `state == "merged"`: `pr_state.py remove <pr>`, announce `🎉 !<number> merged. Stopping.`, tell the user to `/loop stop`, return.
- `state == "closed"`: `pr_state.py remove <pr>`, announce `!<number> closed (not merged). Stopping.`, same, return.
- Either way, run Phase 5 before returning.

### 0.4 State file
`pr_state.py init <pr>` creates it, or adds the fields an older one lacks.

### 0.4b Checkout
`<worktree>` is the ledger's `worktree` under `--task-slug`, else this checkout's root. With `--lock-token`, that's your token; otherwise take the lock with `../fd-deliver/checkout.py lock <worktree> --for fd-pr-babysit:<number> --pr <number>` (exit 3: someone else holds it, so not `checked_out` this cycle). Then `../fd-deliver/checkout.py checked-out <worktree> <source_branch> --token <token> --sync` decides, as `shared-checkout.md` says: exit 0 sets `checked_out`, and re-run 0.1 when it says the branch moved; exit 1 or 2 → not `checked_out` (exit 2, which couldn't tell or couldn't sync, also batches what it printed for the user). Not checked out → release a lock you took; every phase below then works without the files. Checked out, every git command and file edit below that needs the files runs in `<worktree>` (`git -C <worktree>`), which may not be this session's directory. Release a lock you took on every path out of the cycle: `../fd-deliver/checkout.py release <worktree> --token <token>`.

### 0.5 Announce + derive flags
Announce: `Babysitting <platform>:<repo_id>!<number> (<source_branch> → <target_branch>): <title>`.
Derive `is_behind`: GitHub `mergeStateStatus == "BEHIND"`; GitLab `git fetch origin <target_branch> <source_branch>` then `git merge-base --is-ancestor origin/<target_branch> origin/<source_branch>` — exit 1 ⇒ behind. Compare the remote refs, never `HEAD`, which may be another unit's branch.

### 0.6 Queued work (when `checked_out` and `state.needs_checkout` isn't empty)
Run the queued items before any other phase, since their usual phases' skip gates (a synced head, a pipeline already seen) would pass them over: `fix <job>` (only if it still fails on this head), `address <thread url>` (only if the thread is still open), `resolve conflicts with …` (Phase 0.5a), `capture screenshots` (2.5.2 and 2.6b). Leave `merge (ready)` to Phase 4's normal path, which runs only after this cycle's fresh CI read and comment sweep: a "hold off merging" comment posted since it was queued has to be seen first. Take each item off the queue as it's done or found obsolete: `pr_state.py done <pr> "<what>"`.

### 0.7 Merge freeze
`../fd-merge-freeze/freeze.py check <web_url> <target_branch>`, from this skill's folder as `fd-pr-merge` condition 12 resolves it (exit 127 or 126 is a broken install: say so, don't wait on it): any other non-zero exit means a freeze holds the PR (`held_by_freeze`, with its output). Exit 3 is a conflict in the shared state, which holds it until the user picks a side: end this cycle's report on `needs input:` with what it printed. With an `mcp:` shared-state backend, sync it over MCP right before the check, even while the copy is current (`../fd-shared-state/SKILL.md` *Syncing over MCP*): another machine may have set a freeze since, and a copy brought in more than 15 minutes ago holds the PR. While it does, turn the PR's auto-merge off if it's on (GitHub `autoMergeRequest` set → `gh pr merge <web_url> --disable-auto`; GitLab `merge_when_pipeline_succeeds` → `glab api --hostname <web_url's host> -X POST "projects/<repo_id>/merge_requests/<number>/cancel_merge_when_pipeline_succeeds"`), and once that succeeds record it with `../fd-merge-freeze/freeze.py auto-merge-off <web_url>`. Auto-merge fires on the platform's schedule, not this loop's, so it can't wait for Phase 4. The rest of the cycle runs as usual: fixing CI and replying to reviewers merge nothing.

Then `../fd-merge-freeze/freeze.py holds <web_url> <source_branch>`, for what else a freeze holds: a line starting `push:` means this cycle pushes nothing (0.5's syncs, CI auto-fixes, review fixes, conflict resolution). `ci:` means it writes nothing to the PR either, since a retry, a title or description edit, a label change and a comment can each start CI (workflows on `edited`, `labeled` or `issue_comment`): no flaky retries, no Phase 2.5 edits, no Phase 4 label toggle or re-review ask, no replies. Don't start that work: it waits for the lift. Say in the report the PR is held by the freeze, with its line; exit 2 holds both, and so does exit 3, a shared-state conflict, reported as above.

## Phase 0.5: Upstream-conflict / out-of-date early exit

Conflicts or a stale base must be fixed first. After resolving, skip Phases 1-2 this cycle and go to Phase 3.
**Common preconditions** for 0.5a/0.5b: `checked_out` (0.4b). Not checked out → 0.5c instead.

### 0.5a — `has_conflicts == true`
1. Announce: `MR reports conflicts with origin/<target_branch>. Resolving before touching CI/comments.`
2. Read `refs/conflict-resolution.md` and follow it (it branches on `SYNC_STRATEGY`). After it returns, skip to Phase 3.

### 0.5b — `is_behind == true` AND `has_conflicts == false`
1. `git fetch origin <target_branch>`.
2. `git rev-list --count HEAD..origin/<target_branch>` > 50 → abort, batch `N commits behind — too stale for automatic sync`, skip to Phase 3.
3. **`SYNC_STRATEGY == "merge"`**: announce, `git merge origin/<target_branch> --no-edit`, unexpected conflict → `git merge --abort` + skip to Phase 1 (0.5a catches it next cycle); else `git push`, announce `✅ Merged origin/<target_branch> forward as <sha>`, skip to Phase 3.
4. **`SYNC_STRATEGY == "rebase"`**: `PRE=$(git rev-parse HEAD)`; `git rebase origin/<target_branch>` (conflict → `git rebase --abort` + skip to Phase 1); `git push --force-with-lease origin <source_branch>`. Lease rejected → `git reset --hard $PRE`, batch `Branch advanced on the remote — skipped rebase+force-push to avoid clobbering; needs a look`, skip to Phase 3. Else announce `✅ Rebased and force-pushed with lease as <sha>. Approval may reset (expected).`, skip to Phase 3.

### 0.5c — not checked out, and `has_conflicts` or `is_behind`
`has_conflicts` → queue `resolve conflicts with <target_branch>` in `needs_checkout`, then Phase 1. `is_behind` → a `REBASE_SYNC_REPOS` repo queues it; otherwise `../fd-deliver/checkout.py sync-branch <source_branch> <target_branch> --repo <worktree> --max-behind 50`: exit 1 (a conflict, or a stale branch) → queue it, 2 → batch it, 3 → try again next cycle. A successful push announces `✅ Merged origin/<target_branch> forward as <sha> (no checkout)` and skips to Phase 3, as 0.5a/0.5b do: the snapshot from 0.1 is stale now. Neither flag → Phase 1.

**Order:** both true → 0.5a. Both false → Phase 1.

## Phase 1: Pipeline / Checks

### 1.0 Fetch CI state
- **GitLab**: `glab api "projects/<repo_id>/merge_requests/<number>/pipelines" | jq '.[0]'` → `pipeline_id`, `status`.
- **GitHub**: `gh api "repos/<repo_id>/commits/<head_sha>/check-runs?per_page=100" --paginate` + `gh api "repos/<repo_id>/commits/<head_sha>/status"`. Synthesize `status`: any non-`completed`/pending → `running`; any `failure`/`timed_out`/`action_required` → `failed`; all success/skipped/neutral → `success`. `pipeline_id = head_sha`.

> **A `statusCheckRollup` entry without a `status` is not a pending check.**
> The rollup mixes `CheckRun` nodes with legacy `StatusContext` ones (Vercel
> deploys, external reviewers), and a StatusContext carries `state`, never
> `status` — so a bare `status != "COMPLETED"` test reads every one of them as
> forever-running and CI never looks finished. Filter on
> `__typename == "CheckRun"` before testing `status`, in the rollup read and in
> the Monitor signature alike.

> **Far fewer checks than the previous head_sha means conflicts, not broken CI.**
> GitHub cannot build a merge ref for a conflicting PR, and `pull_request`
> workflows run against that ref, so they never start — leaving only the
> `push`-triggered ones. Recheck `has_conflicts` (0.5) before investigating
> workflow config, dropped events or path filters. No conflict, and the
> branch's `gh run list` shows `startup_failure`? A run that never starts
> creates no check run, so the rollup reads all-done with nothing failing while
> nothing ran: the merge state stays `BLOCKED` on its required checks. When
> runs across the repo fail that way, it's the org's Actions, not the PR. Such a
> run can't be re-run ("cannot be retried"): once runs start again, a new head
> (merge the target forward) starts fresh ones.

> **A failure on a stale branch can be the base's, not a flake or the diff's.**
> A workflow that checks out the PR head runs the base's workflow file against
> the branch's older scripts, so a service the base removed or renamed fails
> setup on every run. And a test of code the diff never touches can fail because
> the branch was cut while the base was broken, with the fix landed since
> (`git log origin/<target> -S <symbol from the error>` finds it). Before
> retrying or editing, check the base's recent changes; merging the base forward
> is the fix.

### 1.1 Skip-fast
- `pipeline_id == state.last_pipeline_id` AND `status` ∈ {success, running, pending} → skip to Phase 2.
- `status` ∈ {running, pending} → note, skip to Phase 2.
- `status == success` → update `state.last_pipeline_id`, skip to Phase 2.

### 1.2 If `failed`
**Fetch failed jobs:** GitLab `glab api "projects/<repo_id>/pipelines/<pipeline_id>/jobs?scope[]=failed&per_page=50"` (logs via `.../jobs/<job_id>/trace`); GitHub filter check-runs `conclusion == "failure"`, for Actions extract run ID → `gh run view <run_id> --log-failed --job <job_id>`; non-Actions → batch with reason.

**Categorize by name (contains, case-insensitive):** `eslint`/`lint`/`format`/`prettier` → **lint**; `typecheck`/`tsc` → **typecheck**; `build` → **build**; `test`/`vitest`/`jest`/`unit-test` → **unit-test**; `e2e`/`playwright`/`integration`/`export` → **flaky-retry**; `security`/`codeowners`/`changeset`/`danger`/`scenario`/else → **skip** (batch `CI failure needs eyes: <job> — <reason>`).

The name is a heuristic, not the classification: read the failure before auto-fixing one that landed in **unit-test**. A suite whose name merely contains `test` can be a Docker-backed integration run against a third party, failing on that service's error page rather than anything in the diff. Don't edit source to satisfy it: retry once, then batch.

**Not `checked_out` (0.4b)?** A fix needs the files: queue `fix <job>` in `needs_checkout` instead. Retrying a flaky job needs no checkout.

**Auto-fix (lint/typecheck/build/unit-test):** if `state.failed_fix_counts[<job>] >= 2` → batch `Repeatedly failing — stopping auto-fix: <job>`. Else read log tail (~200 lines), identify package, `pnpm install` if in a worktree, then: **lint/format** `npx nx eslint:lint <pkg> --fix` then `npx nx format:write --all --no-sort-root-tsconfig-paths`; **typecheck/build** read errors, edit source (IDE diagnostics first, fall back to scoped `npx tsc --noEmit`); **unit-test** fix source (preferred) or test. Verify with the same nx target. Pass → `git add -A`, commit (ticket-prefixed if branch has one), `git push`. Fail → increment counter, `git checkout -- .`, batch `Auto-fix attempt failed: <job> — <reason>`.

**Flaky-retry (e2e/playwright/integration):** `e2e_retry_counts[<job>] == 0` → retry once (GitHub `gh api -X POST repos/<repo_id>/actions/jobs/<job_id>/rerun` or `gh run rerun <run_id> --failed`; GitLab `glab api --method POST "projects/<repo_id>/jobs/<job_id>/retry"`), increment, report `Retrying flaky: <job>`. `>= 1` → batch `Flaky retry exhausted — likely real failure: <job> — <reason>`. Retry API errors → batch.

**Commit messages** (one per category, ticket-prefix if present): `Fix lint` / `Fix typecheck errors` / `Fix build errors` / `Fix failing unit tests`. Push once at phase end. Update `state.last_pipeline_id`.

## Phase 1.5: SonarQube issues (when configured)

Surfaces the specific Sonar issues (the platform check only shows pass/fail).

### 1.5.0 Gate — run only when ALL hold
- `SONAR_HOST_URL` resolves from local config (unset → skip silently; this phase is opt-in per machine).
- `sonar-project.properties` exists at repo root (else skip silently).
- A token resolves: `$SONAR_TOKEN`, else `source` `SONAR_TOKEN_FILE`. Neither → skip silently (batch one line the first time). Never print the token.
- A check matching `/sonar/i` is `COMPLETED` for `head_sha` (else skip this cycle: `Sonar scan still running`; no sonar check ran → skip silently).

### 1.5.1 Query
- `project_key` = `sonar.projectKey=` from `sonar-project.properties`.
- Issues: `curl -s -u "$SONAR_TOKEN:" "$SONAR_HOST_URL/api/issues/search?pullRequest=<number>&componentKeys=<project_key>&resolved=false&ps=500"`.
- Gate: `curl -s -u "$SONAR_TOKEN:" "$SONAR_HOST_URL/api/qualitygates/project_status?projectKey=<project_key>&pullRequest=<number>"`.
- curl fails → skip + batch one line.

### 1.5.2 Surface (don't auto-fix)
- One batch item per issue: `Sonar (<severity> <rule>): <component>:<line> — <message>`. Sort by severity (BLOCKER > CRITICAL > MAJOR > MINOR > INFO).
- **Batch, don't auto-fix** — a Sonar rule can conflict with another linter, so it needs judgment. Add the gate verdict to the header: `Sonar gate: <OK|ERROR> (<N> open issues)`. The CI sonar job enforces the gate as a merge-blocking check, so this phase adds **no** separate merge condition.

## Phase 2: Comments

> **STOP — Phase 2 runs on EVERY cycle, never abbreviated.** Fetch **every** GitHub stream (2.0) — even when "just waiting on CI/approval," and **especially right after an approval lands** (reviewers often leave line comments *with* their approval). Never conclude "nothing new" without having swept them all.

### 2.0 Fetch threads
Unified per thread: `{ thread_id, resolvable, resolved, notes:[{note_id, author, body, system, url}] }`.
- **GitLab**: `glab api "projects/<repo_id>/merge_requests/<number>/discussions?per_page=100" --paginate`.
- **GitHub** — FOUR places, ALL fetched every cycle:
  1. Review threads (line-level) via GraphQL: `gh api graphql -f query='query($owner:String!,$repo:String!,$number:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$number){reviewThreads(first:100){nodes{id isResolved isOutdated comments(first:50){nodes{id databaseId author{login} body url createdAt}}}}}}}' -F owner=<owner> -F repo=<repo> -F number=<number>`
  2. Issue comments (PR-level, NOT resolvable): `gh api "repos/<repo_id>/issues/<number>/comments?per_page=100" --paginate`.
  3. Reviews with body: `gh api "repos/<repo_id>/pulls/<number>/reviews?per_page=100" --paginate` (`COMMENTED` + non-empty body = pseudo-thread; APPROVED/CHANGES_REQUESTED feed the approval check in `fd-pr-merge`).
  4. **Check-run annotations** — these render in Files Changed as `Check warning on line N`, so they read as review comments even though no API above returns them. For each check run with `output.annotations_count > 0`: `gh api "repos/<repo_id>/check-runs/<check_run_id>/annotations"`. A **passing** check still emits them, so never gate this on `conclusion == failure`. Treat a `warning`/`failure` annotation pointing at a file in your diff as an auto-fix item (it is usually lint the formatter does not cover); `notice` level and anything outside the diff is noise.

### 2.1 Iterate threads
Skip if `thread_id` ∈ `state.addressed_thread_ids`, OR all notes `system`, OR (`resolvable && resolved`). Take the first non-system note → `author`, `body`, `note_id`. Normalize `author_base` (GitHub: strip trailing `[bot]`).
**Bot pre-filter:** GitLab `author` matches `BOT_USERNAME_PATTERN`, or GitHub `author` ends `[bot]` → classify body (`BOT_NOISE_BODY_MARKERS` → skip; `BOT_ACTIONABLE_BODY_MARKERS` → DangerJS rule; else fail-open to 2b). **DangerJS:** match `/(\d+)\s+failure:/` — 0 → skip; >0: **coverage-threshold** failure → (needs `checked_out`, else queue it) add unit tests for the listed files/lines, verify, commit (`<TICKET> Add unit tests to address coverage gap`), push (only batch if genuinely untestable; never use `ALLOW_COVERAGE_DECREASE` without approval); other DangerJS failures → 2b.
Then: `author_base` ∈ `AI_REVIEWER_USERNAMES` → 2a; else → 2b.

### 2a. AI-reviewer comment
Classify `body`: **auto-fix** (clear, bounded, scoped to diff lines, no opinion); **ask-user** (ambiguous/opinion/cross-cutting/unverifiable); **ignore-as-noise** (trivially wrong / already done / misread — verify by reading the file at the PR's head first, `git show <head_sha>:<path>` after a fetch, never the checkout; a check that needs running the code needs `checked_out`, else queue it).
Reply/resolve: GitLab reply `glab api --method POST ".../discussions/<thread_id>/notes" -f body="<text>"`, resolve `glab api --method PUT ".../discussions/<thread_id>?resolved=true"`; GitHub review-thread reply `gh api graphql -f query='mutation($t:ID!,$b:String!){addPullRequestReviewThreadReply(input:{pullRequestReviewThreadId:$t,body:$b}){comment{id}}}' -F t=<thread_id> -F b="<text>"`, resolve `gh api graphql -f query='mutation($t:ID!){resolveReviewThread(input:{threadId:$t}){thread{id isResolved}}}' -F t=<thread_id>`; GitHub issue-comment pseudo-thread reply `gh pr comment <number> --body "<text>"` where `<text>` **opens with a blockquote of the finding** — one or two trimmed lines plus a link to it — because a PR-level comment lands with no visual tie to what it answers (mark addressed in state; UI keeps showing it open).
- **auto-fix**: not `checked_out` → queue `address <thread url>` in `needs_checkout` and leave the thread open. Else edit → verify (IDE diagnostics / scoped `npx tsc --noEmit`) → commit `Address review: <summary>` (ticket-prefixed) → push → reply `Addressed in <sha>.` → resolve → append to `addressed_thread_ids`.
- **ask-user**: skip if in `shown_but_unaddressed_thread_ids`. Else batch `AI reviewer (unclear): <url> — <summary> — why unsure: <reason>`, append to `shown_but_unaddressed_thread_ids`.
- **ignore-as-noise**: reply (one polite sentence) → resolve → append to `addressed_thread_ids`.

**Voice.** Reply *prose* is in the user's voice — follow the `fd-my-voice` skill's ground truth, read as its Step 1 says (`refs/principles.md` whole, `refs/examples-pr-comments.md` by the entries that match). A bounded ack like `Addressed in <sha>.` is fine as-is; apply the voice to anything with latitude (the `ignore-as-noise` sentence, an explanatory reply). These go to a **bot** reviewer → they post autonomously. A reply to a **human** thread is a message to a person → draft it via the full `Skill(fd-my-voice)` (draft → their approval → post). The keep-current title/description (Phase 2.5) inherits `fd-pr-open`'s voice too.

### 2b. Human / unfiltered bot comment
Filter notes with `note_id` not in `state.seen_human_note_ids` and not system. Batch each: `Human (@<author>): <url> — <body trunc 200>`. Append note IDs to `seen_human_note_ids`. **Never reply to or resolve human threads.**

## Phase 2.5: Keep title / description / screenshots current

Reconcile metadata with the diff as commits land — **without clobbering human edits.**
- **2.5.0** No fingerprint (`managed_body_hash == null`, as a state file from before `pr_state.py` reads): pipe the current description to `pr_state.py body-mark <pr>` now, whether or not the head moved, so a person's edit before the next commit reads as theirs. First sight (`metadata_synced_head_sha == null`): baseline it (`metadata_synced_head_sha = head_sha`, `managed_title = current title`, and the description fingerprinted as above), skip the rest. `head_sha == metadata_synced_head_sha` → skip. Else proceed.
- **2.5.1** `git fetch origin <target> <source_branch>`, then re-derive intended title/description against `origin/<target>...origin/<source_branch>`, never `HEAD`, exactly as `fd-pr-open` Steps 2-3 would; determine whether snapshottable UI changed (Step 4 gate).
- **2.5.2 Screenshots** (capturing needs `checked_out`, since it runs Storybook from the files; else queue it): a story is stale when the component it renders changed, not only its stories file, so a commit to a component re-captures its co-located stories, the description's screenshots and any repo gallery comment (e.g. `storybook-screens`) alike. GitLab — the `SCREENSHOT_MARKER` block is skill-owned; re-capture/re-embed if in-scope stories changed, remove if UI no longer in scope, else leave. GitHub — if the in-scope set changed, re-capture and upload through the description editor in Chrome as `fd-pr-open` Step 4 does, replacing the stale images in place; with no Chrome automation, copy the captures to `~/Desktop/pr-screenshots-<branch>/` and batch `UI changed — refreshed screenshots; re-attach on GitHub and ask me to organize them.` Don't touch a block the user arranged.
- **2.5.3 Title**: current == `managed_title` and re-derived differs materially → update (GitLab `glab mr update <number> --title`; GitHub `gh pr edit <number> --title`), set `managed_title`. Human renamed → don't touch (batch one line if clearly stale).
- **2.5.4 Description**: pipe the current description to `pr_state.py body-ours <pr>`. Exit 0 (still the one the skills wrote) → regenerate body + re-attach screenshots block, update, then read it back from the platform and pipe that to `pr_state.py body-mark <pr>`. Exit 1, a human edited the prose → leave prose; still swap only the marker-delimited screenshots block if 2.5.2 changed it (batch one line if prose clearly stale). Exit 2 (no description read, or state it can't read) → change nothing this cycle and batch what it printed.
- **2.5.5** Set `metadata_synced_head_sha = head_sha`, and `managed_title` when 2.5.3 changed it. Announce `📝 Updated <title|description|screenshots> to match new commits.`

## Phase 2.6: Screenshots for UI PRs — auto-size attached, else nudge

Runs every cycle. Read `refs/storybook-screenshots.md` (Step 7) for the sizing algorithm.
- **2.6a Auto-size (GitHub)**: find image refs outside any `SCREENSHOT_MARKER` block that are unsized (bare markdown, `<img>` no width, or width ≥ 900). None/all reasonable → do nothing. Else run Step 7 and announce `🖼️ Sized N attached screenshot(s).` Idempotent (marker-wrapped blocks are left alone). (GitLab embeds are sized at capture time.)
- **2.6b Nudge once (`screenshot_nudged`)**: if snapshottable UI changed (Step 4 gate on `origin/<target>...origin/<source_branch>`) and the body has no screenshots at all (no marker, no `## Screenshots`, no image/`<img>`/attachment link) → capture the in-scope stories (GitHub → `~/Desktop/pr-screenshots-<branch>/`; GitLab → embed) and batch one nudge, then set `screenshot_nudged = true`. Not `checked_out` → queue `capture screenshots` instead and leave `screenshot_nudged` false, so the nudge goes out with the capture. If already covered → set the flag and skip. Capture fails → still nudge without images.

## Phase 3: Write state + report

1. Persist what this cycle changed: pipe only those fields, as a JSON object, to `pr_state.py set <pr>`, which writes them into the file as it is now, under the lock other writers take. Never write the file another way: writing back the copy read at 0.4 would undo what `queue`, `done` and the description commands wrote since. `set` refuses `needs_checkout` and `managed_body_hash`, which those commands own.
2. Header: `Cycle: pipeline <status> [(fixed N jobs)], <N> new batch items.` New `needs_checkout` items → one line: `Waiting for a checkout of <source_branch>: <items>`, said once per item.
3. Batch non-empty → list items with indices, ask **"Go through these now, or keep watching?"** ("Go through" → walk one-by-one, proposing fixes, awaiting approval; "Keep watching" → return, /loop schedules next). **Skip Phase 4.**
4. Batch empty → continue to Phase 4.

## Phase 4: Hand off to fd-pr-merge

`fd-pr-merge` owns the full merge gate and the merge itself, so this stage only decides whether it's worth *asking*:

- **First, ask a label-triggered reviewer to review a head it skipped.** When the repo's `auto_approval` entry has a `re_review` and that reviewer hasn't reviewed the current head 15 minutes after this loop first saw it (record `head_seen_at` with the head through `pr_state.py set`), ask it once for that head: its `opt_in` when the label isn't on the PR (it only requests a review, so it needs no ask), else `re_review`. Record it as `re_reviewed_head` the same way, and say so in the report. Some bots never review a push on their own, and re-adding a label that's still on does nothing, so without this the PR waits on a verdict that won't come (`fd-pr-merge` condition 10, or the only approval it has). This runs even when a skip below applies.
- Skip (keep looping) if any of: `held_by_freeze` (0.7; the report says the PR is held by the freeze, with its reason), `is_draft == true`, `state != opened`, batch non-empty this cycle (Phase 3 already gated), `state.last_pipeline_id` status is not `success`, a question to the user about this PR (reviewers, scope) is still unanswered, or **no approval has landed yet** — GitHub `reviewDecision` ∈ {`REVIEW_REQUIRED`, `CHANGES_REQUESTED`} (already in the 0.1 payload, so free), GitLab an empty `approved_by`. Approval is `fd-pr-merge`'s first gate, so without one the handoff can only load the skill, re-run local pre-merge verification and come back "not ready", every cycle the review sits unclaimed. **Fail open**: no cheap approval signal ⇒ hand off anyway.
- **Not `checked_out`?** `fd-pr-merge` verifies against the merged state in the files, so it can't run: queue `merge (ready)` in `needs_checkout` and keep looping.
- Otherwise invoke `Skill(fd-pr-merge)` with `<mr-ref>` (this MR/PR), `--task-slug <slug>` if set and `--lock-token <token>` (the checkout lock you hold), and take any `merge (ready)` item off the queue (`pr_state.py done <pr> "merge (ready)"`). It re-verifies every condition and either merges (→ `fd-post-merge-cleanup`) or returns "not ready — keep watching." A "needs the user's call" return (its automated reviewers disagree) goes in this cycle's batch as a question about this PR, asked once; while it's unanswered, the skip above holds. Either way this cycle ends; `/loop` re-checks next cycle (Phase 0.3 catches a successful merge and stops the loop).

## Phase 5: Capture learnings (self-educate)
Once the PR hands off or you stop polling, ask whether anything about how this ran warrants a durable edit. Usually nothing does: say so in a line, and never invent one. When something does, route and apply it as `../fd-deliver/refs/self-educate.md` says. Then log the run as `../fd-usage-insights/refs/run-log.md` says, whether or not there was anything to capture.

What recurs at this stage: a CI failure class that was safely auto-fixable — or looked it and wasn't; a bot whose comments are noise (→ `bot_noise_body_markers_extra`) or a reviewer worth auto-addressing (→ `ai_reviewer_usernames_*`); a sync or conflict pattern that keeps recurring.

## Hard constraints

- Never push to `PROTECTED_BRANCHES`. **Never rebase or force-push by default** — the sole exception is a `REBASE_SYNC_REPOS` repo via the 0.5b / `conflict-resolution.md` rebase path: `--force-with-lease` only, discard-and-batch on a rejected lease.
- Never approve, close, or comment on human threads. Allowed actions: commit, push (force only as above), reply to AI-reviewer threads, resolve threads, turn auto-merge off under a merge freeze (0.7). Merging and cleanup are delegated to `fd-pr-merge`/`fd-post-merge-cleanup`.
- Never mark a thread resolved unless the commit actually pushed.
- Never switch branches (`git checkout <branch>`, `git switch`): only the `fd-deliver` session moves the task worktree's checkout. Change files only when `checked_out`, holding the checkout lock.
- Never bypass pre-commit hooks except the sanctioned large cross-toolchain sync case (0.5b / `conflict-resolution.md`) where the hook fails only on CI-green files from the target.
- Never send Slack messages (always needs user approval).
- Maintain JSDoc coverage on edited files that already have it. Follow the repo `CLAUDE.md` + the user's feedback memories rather than re-deriving conventions.

## Notes

- `addressed_thread_ids` (won't re-surface) vs `shown_but_unaddressed_thread_ids` (silent until the user resolves on-platform).
- Approval-reset-on-push clears approvals after a rebase force-push (0.5b) — expected; re-approve, and the next cycle hands off to `fd-pr-merge` again. Rebase-sync repos churn approvals every sync.
