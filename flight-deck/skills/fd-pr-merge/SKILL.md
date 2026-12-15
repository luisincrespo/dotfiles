---
name: fd-pr-merge
description: >-
  Merge one open, review-complete MR/PR. Re-verifies every condition (approved, threads resolved,
  CI green, platform-mergeable, not draft, not stacked on an open PR, no merge freeze), runs a local pre-merge check
  against the merged state to catch semantic conflicts CI missed, merges with the repo's enforced
  strategy, then triggers fd-post-merge-cleanup. No-ops with "not ready" if any condition fails, so it is safe to call
  speculatively.
allowed-tools:
  - Bash(glab api:*)
  - Bash(glab mr view:*)
  - Bash(glab mr merge:*)
  - Bash(gh api:*)
  - Bash(gh pr view:*)
  - Bash(gh pr merge:*)
  - Bash(gh repo view:*)
  - Bash(~/.claude/skills/fd-merge-freeze/freeze.py check:*)
  - Bash(git remote get-url:*)
  - Bash(git status:*)
  - Bash(git rev-parse:*)
  - Bash(git branch --show-current)
  - Bash(git fetch origin:*)
  - Bash(git merge-base:*)
  - Bash(git merge-tree:*)
  - Bash(~/.claude/skills/fd-deliver/checkout.py:*)
  - Bash(~/.claude/skills/fd-pr-babysit/pr_state.py queue:*)
  - Bash(git merge --no-ff:*)
  - Bash(git merge --abort)
  - Bash(git rebase origin/:*)
  - Bash(git rebase --abort)
  - Bash(git rebase --continue)
  - Bash(git reset --hard:*)
  - Bash(git grep:*)
  - Bash(git checkout --ours:*)
  - Bash(git checkout --theirs:*)
  - Bash(git diff --name-only:*)
  - Bash(git rev-list --count:*)
  - Bash(git commit --no-edit)
  - Bash(git push)
  - Bash(git push --force-with-lease origin:*)
  - Bash(npx nx affected:*)
  - Bash(npx nx eslint:lint:*)
  - Bash(npx tsc:*)
  - Bash(npx prettier --write:*)
  - Bash(pnpm install)
  - Bash(pnpm lint)
  - Bash(pnpm test:*)
  - Bash(pnpm build:*)
  - Bash(jq:*)
  - Bash(cat:*)
  - Skill(fd-post-merge-cleanup)
  - Read
---

# fd-pr-merge

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

Merges one open MR/PR **only when every condition holds**, after a local verification against the merged state. This is the merge stage of the `fd-deliver` pipeline (create → `fd-pr-open`, babysit → `fd-pr-babysit`, cleanup → `fd-post-merge-cleanup`). Write **"PR"** on GitHub, **"MR"** on GitLab.

**Safe to call speculatively.** `fd-pr-babysit` invokes this whenever a cycle looks plausibly ready; this skill is the authoritative gate: it re-checks every condition and returns "not ready — keep watching" if any fails.

## Args (all optional)

- `<mr-ref>`: URL, `!123`/`#123`, or branch name. Default: current branch.
- `--lock-token <token>`: the checkout lock the caller holds (`../fd-deliver/refs/shared-checkout.md`); a lock naming it counts as yours. Pass it on to `fd-post-merge-cleanup`.
- `--task-slug <slug>`: passed through to `fd-post-merge-cleanup` so it can raise the task's deferred follow-ups once the whole task is merged.

## Config

> **Local overrides.** Values below are portable defaults. If `~/.agents/local/config.json` exists,
> its keys override or extend them (schema: `~/.agents/local/config.example.json`); any key absent
> there keeps the default. `config.json` is machine-local and never committed.

- `PROTECTED_BRANCHES`: `["main", "master", "stage-*"]` + `protected_branches_extra`. Entries are **glob patterns** (`*` matches any run of characters, a bare name only itself), and a branch matching any entry is protected: `rc-*` covers every dated release candidate.
- `REBASE_SYNC_REPOS`: `[]` + `rebase_sync_repos` — derive `SYNC_STRATEGY = "rebase"` if `repo_id` matches, else `"merge"` (only relevant if a conflict surfaces here).
- `NONBLOCKING_CHECKS`: `{}` + `nonblocking_checks` — per-repo map of check names that are red for reasons unrelated to any PR. Entries are **glob patterns** too, so `e2e-tests*` covers a sharded matrix whose shard count changes between runs, where a bare name silently misses `name (3)`. Only list a check whose **own repo history** shows PRs merging while it is red; never one that actually guards this change. Count only real runs in that history: a check that reports success when it skips inflates the pass rate, so compare against PRs whose run actually built.
- `RISK_REVIEWERS`: `{}` + `risk_reviewers` — per-repo, the automated reviewers that each rate a PR's risk or approve it, and where each one's verdict on the head commit is read (a review, a label, a check's summary), and whether it's `optional`. Condition 10 compares them.
- **State file**: `~/.claude/cache/deliver/pr-<platform>-<repo-with-slashes-as-dashes>-<number>.json` (shared with `fd-pr-babysit`; read `last_pipeline_id`).

## Phase 0: Resolve + guards

1. **Platform**: `git remote get-url origin` → `github`/`gitlab` (else stop).
2. **Resolve** the MR/PR and map to unified fields (same shape as `fd-pr-babysit` 0.1): `number`, `repo_id`, `source_branch`, `target_branch`, `web_url`, `state`, `head_sha`, `is_draft`, `has_conflicts`, `mergeable`. GitHub: `gh pr view [<arg>] --json number,headRefName,baseRefName,url,state,headRefOid,isDraft,mergeable,mergeStateStatus,reviewDecision`. GitLab: `glab mr view [<arg>] --output json`.
3. **Branch guard**: abort if `source_branch` matches `PROTECTED_BRANCHES`.
4. **Terminal**: `state != opened` → announce (already merged/closed) and return; if merged and `--task-slug` set, still invoke `Skill(fd-post-merge-cleanup)` once to finish any pending cleanup + follow-ups.

## Phase 1: Merge conditions (ALL must hold; else return "not ready")

1. `state == opened`.
2. **Approved**: GitLab `glab api "projects/<repo_id>/merge_requests/<number>/approvals"` → `approved: true` and `approvals_required` met; GitHub `reviewDecision == "APPROVED"`. A repo that keeps approvals across pushes reads APPROVED on a review of an earlier commit: when commits have landed since, say which commit each human approval is on and what came after, whenever you tell the user where the PR stands (otherwise the user learns at merge time that the only approval predates a scope change).
3. **All threads resolved**: GitLab every `resolvable` discussion resolved; GitHub every review thread `isResolved == true` (issue-comment pseudo-threads don't count, but each new one must be in `state.addressed_thread_ids` — `fd-pr-babysit` records replies there).
4. `state.last_pipeline_id` status == `success`, counting a failing check as green only when it is in `NONBLOCKING_CHECKS` for this repo.
5. **Platform mergeable**: GitLab `merge_status == "can_be_merged"` AND `!has_conflicts` AND `blocking_discussions_resolved`; GitHub `mergeable == "MERGEABLE"` AND `mergeStateStatus ∈ ["CLEAN", "HAS_HOOKS"]`. `UNSTABLE` passes only when every failing check is in `NONBLOCKING_CHECKS` for this repo; `BLOCKED`/`BEHIND`/`DIRTY` always fail.
6. **Local conflict check**: `git fetch origin <target_branch>` then `git merge-tree HEAD "origin/<target_branch>"` — no markers AND exit 0 → pass; else → Phase 3 (conflict).
7. `is_draft == false`.
8. **Exercised locally**: the PR description or the task ledger records a local run of the changed behavior (what ran, what was seen), or says why it can't run locally. A setup gap (missing secrets, stale dependencies, an expired login) isn't such a reason: it gets fixed, or the user is asked for the one step only they can take, and the merge waits. Only behavior that truly can't run locally is one, and every part that can run still does. A run that stopped short of the part the change targets counts only for what it reached. Unit tests, review passes and a later staging check don't count. Missing → not merge-ready.
9. **Not stacked on an open PR.** `target_branch` is the default branch or matches `PROTECTED_BRANCHES`, unless the user asked for this merge into its base. A stacked PR opens ready for review (`fd-pr-open` Step 5), so this keeps it from merging into the PR below and folding into it: it waits until that PR merges and `fd-post-merge-cleanup` retargets it.
10. **Automated reviewers agree.** When `RISK_REVIEWERS` lists more than one reviewer for this repo, read each one's verdict on the head commit: its risk rating, and whether it approved. One hasn't reported on the head yet, its latest verdict being on an older commit included → not merge-ready, keep watching (`fd-pr-babysit` Phase 4 asks a reviewer that skips pushes for one), unless it's marked `optional` and another listed reviewer approved the head: then go on without it, and say in the report that it hasn't reported. Another listed reviewer that passed the head at its lowest rating with no human required, but withheld its approval because one of its own inputs came back unknown, hasn't approved it: rather than wait on the optional one, which may never come, put that case to the user once, and take a standing answer from them (in chat, or a rule they saved) as settling later ones. A verdict an optional one does give counts like any other; verdicts on different commits aren't a disagreement to bring to the user, and neither is a reviewer that gives the same rating but says it couldn't approve for a technical reason: count it as agreeing, and say why its approval is missing. They disagree in either direction (one approves what another rates higher or won't approve, or their ratings differ) → the user's call, not this skill's: return `Not merge-ready (automated reviewers disagree: <each one's rating, and whether it approved>) — needs the user's call`, and merge only once the user says so in chat for this PR. A teammate's approval doesn't settle it; say so in the question. That the platform would accept the merge doesn't either: one bot's approval can satisfy the repo's review rule while another bot rated the change higher. Whenever you tell the user where a PR stands, give each reviewer's rating and whether it approved: a passing check can carry a rating the other reviewer didn't give.
11. **Infrastructure applied first.** When the PR's infrastructure must be applied before it merges (an Atlantis plan, or a brief that says apply then merge), every project the task applies must show as applied on the head commit. Otherwise it's not merge-ready.
12. **No merge freeze holds it.** `../fd-merge-freeze/freeze.py check <web_url> <target_branch>`, from this skill's folder, exits 0. Resolve it from there, never from one harness's config folder: a cloud session has no `~/.claude/skills`, and that path's exit 127 would read as a freeze on every PR. Any other exit holds the PR, an unreadable freeze record included: return `Not merge-ready (<its output>) — keep watching.` Exit 127 or 126 is the script missing, which no wait fixes: return `Not merge-ready (fd-merge-freeze not found) — needs the user`, since the install is broken. Exit 3 is a conflict in the shared state, which no wait fixes either: return `Not merge-ready (<its output>) — needs the user`. Only the user clears a PR during a freeze (`fd-merge-freeze`'s allow), never a comment, a post or another session; and a revert is a merge too.

Any condition unmet → announce which one and **return** `Not merge-ready (<reason>) — keep watching.` (no mutation), or, for condition 10's disagreement, the "needs the user's call" return above.

**When an infrastructure apply comes before the merge** (an Atlantis or manual `terraform apply` run from the PR), check the other conditions before asking the user for the apply go, unresolved threads above all: a finding addressed after the apply costs another plan and another apply. Check the threads again right before running the apply: a reviewer can post between the go and the apply.

## Phase 2: Merge (when all conditions pass)

**Merge with confidence.** Once the conditions hold and the local verification passes, merge: don't re-confirm with the user "to be safe", since the conditions are the safety check. Hold off only if one is unmet or the user said not to merge.

CI passed on the source alone; a semantic conflict with the current target can still break lint/build/tests. Verify against the merged state first:

1. Announce: `✅ !<number> looks mergeable. Running pre-merge local verification...`
2. **Pre-merge local verification**:
   - Preconditions: the PR is checked out, as `../fd-deliver/refs/shared-checkout.md` says. This skill never switches branches: in a `fd-deliver` task another unit's branch may be checked out. `<worktree>` is the ledger's `worktree` under `--task-slug`, else this checkout's root. Unless `--lock-token` names the lock already held, take it first: `../fd-deliver/checkout.py lock <worktree> --for fd-pr-merge:<number> --pr <number>`. Then `../fd-deliver/checkout.py checked-out <worktree> <source_branch> --token <token> --sync`; when it says the branch moved, read the PR again and re-check the conditions on the new head. The lock held elsewhere (exit 3), or not checked out (exit 1 or 2) → release a lock you took, queue `merge (ready)` (`../fd-pr-babysit/pr_state.py queue <platform>:<repo path>#<number> "merge (ready)"`), announce it, and return without merging; the `fd-deliver` session runs it once it has the branch checked out. Release a lock you took on every path out: `../fd-deliver/checkout.py release <worktree> --token <token>`.
   - **Scope the risk first: intersect the two changed-file sets.** `merge-tree` only finds *textual*
     conflicts, and the dangerous ones are semantic — `CLEAN` + approved + green and still wrong.
     ```bash
     MB=$(git merge-base HEAD origin/<target_branch>)
     comm -12 <(git diff --name-only $MB..HEAD | sort) \
              <(git diff --name-only $MB..origin/<target_branch> | sort)
     ```
     Non-empty → the target changed a file you changed; read those commits before trusting anything.
     Empty → still check whether the target touched machinery your diff *registers into* (shared
     service bags, DI containers, enum-to-implementation maps, generated manifests): two PRs adding
     an entry to the same list never conflict textually and routinely break a registry test.
   - `git merge-base --is-ancestor origin/<target_branch> HEAD` exit 0 → up-to-date, skip to checks. Else `git merge --no-ff --no-commit origin/<target_branch>` (`merged_locally = true`); unexpected conflict → `git merge --abort`, go to Phase 3.
   - **Always abort the probe merge before returning, on every path.** An interrupted run otherwise
     leaves the worktree mid-merge with hundreds of staged files; the next session must
     `git merge --abort` before anything else. Check `MERGE_HEAD` when resuming. If you ran a generator
     or formatter against the probe, `git checkout -- <its outputs>` first; `merge --abort` refuses
     on a file that differs from the index. A foreign uncommitted change set aside for the probe (a
     stash or a copy) goes back only once the abort has succeeded and `MERGE_HEAD` is gone: chain the
     restore with `&&`, never `;`. Restored onto a probe still in progress it conflicts, and a
     chained drop then loses it. To restore one file from a stash by its sha, brace the variable
     (`git show "${sha}:<path>"`): zsh reads `$sha:a…` as a path modifier, and the redirect empties
     the file.
   - **Re-run the intersection immediately before merging, not once at the start.** On a busy repo
     the target can move materially between verification and merge.
   - Run the repo's lint, build and test gates against the merged state, scoped to what the merge
     touched. Read the repo's `CLAUDE.md`/docs for the real commands; don't assume a build system.
     When the target changed a dependency pin, the lockfile or a schema a client is generated from,
     install the merged dependencies and regenerate first: a stale install or client reports type
     errors in code the PR never touched, which reads as a semantic conflict that isn't one.
     Where the repo has affected-graph tooling, scope with it — for an nx monorepo (falling back to
     `lint` if `eslint:lint` isn't the target name):
     ```bash
     npx nx affected --target=eslint:lint --base=origin/<target_branch> --head=HEAD
     npx nx affected --target=build       --base=origin/<target_branch> --head=HEAD
     npx nx affected --target=test        --base=origin/<target_branch> --head=HEAD
     ```
     Where it doesn't, run the documented suite, narrowed to the affected packages if the repo
     makes that easy.
   - Repo addenda: for each `verification_addenda` entry in local config whose `when_paths_under` prefix matches a changed path, also run its `run` command (separate child pipeline).
   - Any failure → batch `Pre-merge verification failed on merged state: <target> in <pkg>. <20-line error>. CI passed on source alone; likely semantic conflict.` and return (don't merge).
   - If `merged_locally`: `git merge --abort` (always, pass or fail).
3. Announce: `✅ Pre-merge verification passed. Merging !<number> now...`
4. **Merge — respect the repo's enforced/default strategy**; don't impose your own. **Run condition 12's check again right before the merge command, with the target branch read fresh** (`gh pr view <web_url> --json baseRefName`, `glab mr view <web_url> --output json`): a freeze set during the verification holds the PR here, and the hook that also refuses it isn't in every harness. A target that changed since Phase 0 means the verification tested the wrong merge: return not-ready. **Never pass `--delete-branch`** on either platform: cleanup is delegated, and a stacked dependent may still base on this branch. **Pin the merge to `head_sha`**, the commit the conditions checked, and make sure the local verification tested it too (`git rev-parse HEAD` equals it; else return not-ready, since the checkout isn't the PR's head). Unpinned, a push during verification merges a commit nothing checked, its infrastructure unapplied (condition 11). Pinned, a moved head makes the platform refuse: a failure (step 6) for the next cycle to re-check.
   - **GitLab**: `glab mr merge <number> --yes --sha <head_sha>` (uses the project's default/enforced strategy; pass `--squash` only if `squash_on_merge` requires it).
   - **GitHub**: rulesets override repo settings, so check them first: `gh api "repos/<repo_id>/rulesets" --jq '.[] | select(.target=="branch") | .id'` → for the ruleset covering `<target_branch>`, read `.rules[] | select(.type=="pull_request") | .parameters.allowed_merge_methods`. Use that list when present, else `gh api "repos/<repo_id>" --jq '.allow_merge_commit, .allow_squash_merge, .allow_rebase_merge'`. Exactly one allowed → use it (`--merge`/`--squash`/`--rebase`), always with `--match-head-commit <head_sha>`. Several → break the tie on the target's own history, not a fixed order: `git log --format='%p' -20 origin/<target_branch>` — all one-parent means the repo squashes or rebases; two-parent commits mean it takes real merges. Match what's there. Don't use `--auto` (already verified). **A PR linked in a native stack** rejects `gh pr merge` (*"must be merged using the asynchronous merge REST API"*) and `PUT .../merge` (403), even once it's the last one, based on the default branch. Use `gh api -X PUT "repos/<repo_id>/pulls/<number>/merge-async" -f merge_method=<method> -f sha=<head_sha>`.
5. **Success** → a returned merge call is not a merge: confirm the PR reports `state == MERGED` before anything else (`merge-async` returns `status: pending|enqueued|merged|failed` — poll until terminal; `failed` means it never merged, and an `enqueued` merge-queue entry can still fail). Only then announce `✅ Merged !<number>.` and invoke `Skill(fd-post-merge-cleanup)` with `<source_branch>`, `<target_branch>`, `<number>`, and `--task-slug <slug>` if set. Then Phase 4, and return.
6. **Failure** → announce the error verbatim and return (no cleanup — not merged). The caller's next cycle re-checks.

## Phase 3: Conflict resolution

Read `refs/conflict-resolution.md` and follow it. After it returns, **do not merge this cycle** — return so the caller re-verifies against the new pipeline next cycle.

## Phase 4: Capture learnings (self-educate)
Once the merge lands or returns not-ready, ask whether anything about how this ran warrants a durable edit. Usually nothing does: say so in a line, and never invent one. When something does, route and apply it as `../fd-deliver/refs/self-educate.md` says. Then log the run as `../fd-usage-insights/refs/run-log.md` says, except a not-ready return where no rule changed the outcome and nothing slipped: this skill is called speculatively every cycle.

What recurs at this stage: a merge condition the platform reports differently than expected; a strategy the repo enforces; a semantic conflict the local pre-merge check caught — or missed, which is the one actually worth encoding.

## Hard constraints

- Never merge unless **every** Phase 1 condition holds and the pre-merge local verification passed.
- Merge via this skill only.
- **Never rebase or force-push by default** — only the `REBASE_SYNC_REPOS` conflict path in `refs/conflict-resolution.md`, `--force-with-lease` only.
- Never pass `--delete-branch` to the merge — branch/worktree deletion happens only in `fd-post-merge-cleanup`.
- Never send Slack messages. Follow the repo `CLAUDE.md` + the user's feedback memories.
