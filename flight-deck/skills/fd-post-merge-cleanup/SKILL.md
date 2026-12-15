---
name: fd-post-merge-cleanup
description: >-
  Clean up after a merged MR/PR. Advances stacked dependents (retarget off the disappearing base,
  merge forward), deletes the merged branch and its worktree, clears the per-PR state file, moves
  the tracker ticket to Done, marks the Slack review request merged with a reaction, and turns
  the task's deferred items, and the friction its testing hit, into follow-ups, proposing them
  for approval before filing anything. Normally triggered by fd-pr-merge.
allowed-tools:
  - Bash(~/.claude/skills/fd-deliver/ledger.py:*)
  - Bash(glab api:*)
  - Bash(glab mr list:*)
  - Bash(glab mr update:*)
  - Bash(gh api:*)
  - Bash(gh pr list:*)
  - Bash(gh pr edit:*)
  - Bash(gh pr ready:*)
  - Bash(gh issue create:*)
  - Bash(git remote get-url:*)
  - Bash(git worktree list:*)
  - Bash(git worktree remove:*)
  - Bash(git worktree unlock:*)
  - Bash(git worktree prune:*)
  - Bash(git branch -D:*)
  - Bash(git push origin --delete:*)
  - Bash(git ls-remote:*)
  - Bash(git show-ref:*)
  - Bash(git for-each-ref:*)
  - Bash(git status:*)
  - Bash(git rev-parse:*)
  - Bash(git merge origin/:*)
  - Bash(git fetch origin:*)
  - Bash(~/.claude/skills/fd-deliver/checkout.py:*)
  - Bash(git push origin:*)
  - Bash(git merge --no-edit:*)
  - Bash(git commit --no-edit)
  - Bash(git push)
  - Bash(git -C:*)
  - Bash(jq:*)
  - Bash(cat:*)
  - Bash(~/.claude/skills/fd-pr-babysit/pr_state.py:*)
  - Read
  - ExitWorktree
  - Skill(fd-my-voice)
  - mcp__claude_ai_Atlassian__getJiraIssue
  - mcp__claude_ai_Atlassian__getTransitionsForJiraIssue
  - mcp__claude_ai_Atlassian__transitionJiraIssue
  - mcp__claude_ai_Linear__get_issue
  - mcp__claude_ai_Linear__list_issue_statuses
  - mcp__claude_ai_Linear__save_issue
---

# fd-post-merge-cleanup

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

Runs after a **confirmed merge**. This is the last stage of the `fd-deliver` pipeline (create → `fd-pr-open`, babysit → `fd-pr-babysit`, merge → `fd-pr-merge`). Platform detected from `git remote get-url origin`. Write **"PR"** on GitHub, **"MR"** on GitLab.

## Args

- `<source_branch>`: the merged branch to clean up (required; `fd-pr-merge` passes it). If omitted, resolve from the merged MR/PR ref.
- `<target_branch>`: the branch it merged into (the new base for any dependents; usually the default branch).
- `<number>`: the merged MR/PR number (for the state-file name).
- `--task-slug <slug>`: the `fd-deliver` task, so its deferred-items ledger can be turned into follow-ups.
- `--lock-token <token>`: the checkout lock the caller holds (`../fd-deliver/refs/shared-checkout.md`).

## Config

> **Local overrides.** Values below are portable defaults. If `~/.agents/local/config.json` exists,
> its keys override or extend them (schema: `~/.agents/local/config.example.json`); any key absent
> there keeps the default. `config.json` is machine-local and never committed.

- **PR state file**: `~/.claude/cache/deliver/pr-<platform>-<repo-with-slashes-as-dashes>-<number>.json`
- **Task ledger**: `~/.agents/local/state/tasks/<repo-with-slashes-as-dashes>-<slug>.json` (`../fd-deliver/refs/ledger.md`)

## Step 0: Identify the main worktree root
First entry of `git worktree list` → `<main_root>`. Run every git command below as `git -C <main_root> …` so it doesn't depend on the (possibly about-to-be-deleted) current directory.

**Worktree-isolated sessions.** If this session is sandboxed to the worktree being cleaned up, `git -C <main_root> …` is refused. Do the non-git steps first (remote branch, state file, ticket, follow-ups), then call `ExitWorktree` — it drops the session to the main root, lifts the sandbox, and can delete the worktree + branch in one move. A worktree removed some other way leaves the session sandboxed to a directory that is gone, and once the shell lands in the main checkout every command is refused, a bare `cd` included; `ExitWorktree` with `keep` lifts it.

**`ExitWorktree` only handles worktrees `EnterWorktree` created *in this session*.** When the worktree is simply the session's launch directory (the common case for a session started with `cwd` already inside one), `ExitWorktree` returns `No-op: there is no active EnterWorktree session to exit` and changes nothing. That is not an error to work around — fall through to the ordinary Step 3/4 removal below. A session that entered an existing worktree (`EnterWorktree({path})`) gets a "not the owner" refusal on `remove`; `keep` still returns it to the main root and lifts the sandbox, so run Step 3/4 from there. A squash-merged branch will be reported as having N unmerged commits: verify the squash commit is on the target and the change is present there, then confirm with the user before `discard_changes: true`.

## Step 0.5: Record the merge in the ledger
With `--task-slug`: `../fd-deliver/ledger.py unit <ledger> <source_branch> merged --pr <number>`, from this skill's folder. Any other unit the ledger still shows `open` with a `pr_number` may have merged or closed without a cleanup recording it: check each one's PR on the platform, and record a merge or a close the same way, by the unit's id. A close stays in flight until the user says what becomes of its work: ask them, as `fd-deliver` does for *A PR that merged or closed elsewhere*. Then read `../fd-deliver/ledger.py landed <ledger>` once: exit 0 means this was the **last** unit (no unit in flight, at least one merged, which needs this merge recorded first), and every step below that asks uses that answer. When `unit` exits non-zero, or `landed` exits anything but 0 or 1 (4: the ledger can't be read; 2: the shared state conflicts), the answer can't be trusted: skip every last-unit step and tell the user what it printed, rather than taking it as another unit in flight.

## Step 1: Stacked-PR guard — retarget, merge forward
When a PR in a stack merges, the rest of the stack must be advanced **before** deleting `<source_branch>` (deleting a base branch **closes** dependents on GitHub with no auto-retarget, and you can't reopen while the base is gone):
- **Native GitHub stacks retarget themselves, but may not rebase.** When the PRs are linked as a GitHub stack (`fd-pr-open` links them with `gh stack link`), GitHub retargets the dependent to the target after the merge, so skip the retarget below. A stack linked with `gh stack link` (no local `gh stack` tracking) may not rebase it, leaving the old head and the merged parent's files in its diff. So give it a few minutes; if the head moved (`gh pr view <dependent> --json headRefOid`), check its diff against the target and reset the local branch to the remote one, and if it didn't, do the merge-forward below with a plain push.
- **Retarget dependents.** GitHub: `gh pr list --base <source_branch> --state open --json number` → each `gh pr edit <number> --base <target_branch>`. GitLab: `glab mr list --target-branch <source_branch> --state opened` → `glab mr update <iid> --target-branch <target_branch>`.
- **Merge the target forward into each dependent's head that this task owns** (a unit in the task's ledger, or a PR this session opened) so its diff is clean against the new base, **without switching branches**. A dependent someone else owns, such as another session's or a teammate's PR stacked on this branch, is only retargeted: never push to its branch. Tell its owner it was retargeted, and pass on the squash-merge note below, so they merge forward themselves. Branches stay put because in a `fd-deliver` task the dependents' branches live in the same worktree as this one, and the session's checkout isn't this skill's to move. Use `../fd-deliver/checkout.py sync-branch <dependent's source_branch> <target_branch> --repo <main_root>`, as `../fd-deliver/refs/shared-checkout.md` says. A conflict (exit 1) → queue it for the dependent (`../fd-pr-babysit/pr_state.py queue <platform>:<repo path>#<dependent's number> "resolve conflicts with <target_branch>"`), and the `fd-deliver` session resolves it with the branch checked out, using the notes below. Only when the dependent is itself checked out and clean, merge in the checkout as before. The script creates the state file of a dependent never babysat. If the pre-commit hook fails only on files dragged in from the target that belong to a separate toolchain and are already CI-green, commit the forward-merge with `--no-verify` (the **only** sanctioned `--no-verify`; CI re-runs on push).
- **After a squash merge, expect conflicts in files both PRs touched.** The platform may retarget a dependent without rebasing it, and the dependent still carries the parent's original commits, which the squash replaced. When the target's copy of a conflicted file matches the parent's final head (`git diff --quiet origin/<target_branch> <parent_head> -- <file>`), take the dependent's side: it already holds the parent's version plus its own changes. Then check the dependent's diff against the target, by content, not only file names: `git diff origin/<target_branch> | grep '^+'` should show only the dependent's own additions. Git can auto-merge the parent's addition next to the dependent's identical copy without a conflict, leaving a duplicated function, and a type checker may not flag it.
- **Leave a dependent's draft state alone.** Stacked PRs open ready (`fd-pr-open` Step 5), so one still in draft is waiting on something else. Say it's now first in the stack, and what its draft is waiting on if the report says.
- **Deleted the base too early?** Recreate the branch at its last sha (`git push origin <sha>:refs/heads/<source_branch>`), reopen the closed PR, retarget, then delete.

## Step 2: Delete the remote branch
If it still exists (`git ls-remote --exit-code --heads origin <source_branch>`): `git push origin --delete <source_branch>`. Some repos auto-delete on merge — already gone → skip without error.

## Step 3: Remove the worktree
**Which worktree:** with `--task-slug`, the ledger's `worktree`, whatever branch it has checked out, since a `fd-deliver` task's one worktree holds every unit's branch. Without it, `git worktree list --porcelain` → the worktree whose branch is `<source_branch>`. If that's a separate worktree `<wt_path>` (not `<main_root>`), first check it's safe to remove:
- **Another unit is still in flight** (`ledger.py landed` exits 1, naming it) → **keep the worktree** and skip to Step 4. It goes with the last unit's cleanup, which keeps it marked pending in the ledger until the removal succeeds.
- **Uncommitted changes** (`git -C <wt_path> status --porcelain` prints anything, untracked files included) → keep it and say so: `--force` below would destroy them, and they belong to whoever is working there.
- **A local dev stack running from it** is not a reason to keep it or to ask: stop it from the worktree first (the repo's dev tool has a stop command), then remove. Tearing down a finished task's worktree never needs the user's OK.

When it's safe:
- **Removing the session's own worktree (current cwd) is fine and expected** once its PRs are done. Run from `<main_root>`. The shell survives: the harness re-resolves the working directory after every command and falls back to the repo root once the worktree is gone (`Shell cwd was reset to <repo root>`), so you can keep running commands afterwards. Do not warn the user that removal will end the session.
- **Chain this one.** The cwd reset happens *between* invocations, so `cd <main_root> && worktree remove && branch -D && worktree prune && <verification>` in a single call is what lets you confirm the result while the shell is still somewhere valid. This is the documented exception to the separate-commands rule below.
- Locked (session/dev worktrees usually are) → `git -C <main_root> worktree unlock <wt_path>` first.
- Remove: `git -C <main_root> worktree remove --force <wt_path>` (keep `--force` — clears the checkout guard and untracked `node_modules`/`dist`/`.nx`).
- **Fallback** if it still errors `Directory not empty`: `rm -rf <wt_path>` then `git -C <main_root> worktree prune`. Scope `rm -rf` to the exact `<wt_path>` (may need a one-time approval — expected).
- Run destructive steps as **separate commands** (worktree remove → local branch → remote branch), not chained — a combined destructive command is more likely to trip the permission classifier.

**Stop the worktree's build daemon before removing it (Bazel especially).** `git worktree remove` does not touch it, so it survives as an orphan pointing at a path that no longer exists — a multi-GB JVM holding thousands of file descriptors until its idle timeout (`--max_idle_secs` is 3h). Before removing, from the workspace dir inside the worktree, run the repo's env setup if it has one, then `bazelisk shutdown` (or `bazel shutdown`). If the worktree is already gone, find and stop it by workspace:

```bash
pgrep -f bazel | while read p; do
  ws=$(ps -o args= -p "$p" | grep -o '\-\-workspace_directory=[^ ]*' | cut -d= -f2)
  [ -n "$ws" ] && [ ! -d "$ws" ] && kill -TERM "$p"
done
```

Killing a Bazel server loses nothing — the disk cache lives in `~/Library/Caches/bazel`, not the server. Nx has the same shape but is cheap; Bazel is the one worth the step.

**Enough open file descriptors will make removal fail partway.** `git worktree remove` reports `Too many open files in system` and leaves the directory behind, deregistered but intact — and `rm -rf` then also fails. That is a *system-wide* limit, so the cause is usually not this repo: check `lsof | awk '{print $1}' | sort | uniq -c | sort -rn | head` before blaming the worktree. Fix the hog, then retry — do not force-delete around it.

## Step 4: Delete the local branch
**Still checked out in a worktree you kept** (Step 3)? Leave it: `branch -D` refuses a checked-out branch, and moving that checkout isn't this skill's job. With `--task-slug`, mark it left in the ledger (`../fd-deliver/ledger.py unit <ledger> <source_branch> merged --branch-left`) and say so. The **last** unit's cleanup deletes every `branch_left` branch the same way, once the worktree is gone or they're no longer checked out: each is confirmed merged already.

If it still exists (`git -C <main_root> show-ref --verify --quiet refs/heads/<source_branch>`): `git -C <main_root> branch -D <source_branch>` (the merge is confirmed on the server, so `-D` is correct even if `<main_root>` hasn't pulled the merge commit).

**Also delete the `worktree-<name>` placeholder branch.** Creating a worktree leaves a second branch named after the *directory* alongside the real `<source_branch>`. It holds none of the work and survives Step 4, so `git -C <main_root> branch --list "worktree-*"` and delete the one matching the worktree just removed. Leave the others — they belong to live worktrees.

**Never touch stashes.** `git stash` is repo-global, not per-worktree, so a stash listed here probably belongs to unrelated work. Check `git -C <main_root> stash list` only to confirm you have not disturbed it; never drop one during cleanup.

## Step 5: Remove the PR state file
`../fd-pr-babysit/pr_state.py remove <platform>:<repo path>#<number>`, from this skill's folder.

## Step 5.5: Ticket → Done (last unit)
Run only when `--task-slug` is set, this was the **last** unit (`ledger.py landed` exits 0), and `ticket_sync.enabled == true` with a `task_ref` ticket. The task is now fully merged → move its ticket to Done: Read `../fd-deliver/refs/ticket-status.md` and follow it with target intent **`done`** (forward-only — skips silently if already Done, or if the tracker MCP is absent this session). Do it without asking: the user doesn't want to be asked before a finished task's ticket moves to Done. `ticket_sync`'s `in_progress`/`in_review`/`done` booleans record which transitions already happened, not whether to confirm one. This is the definitive completion moment — `fd-deliver` can't do it (the merge happened detached inside `fd-pr-babysit`'s `/loop`), so it lives here. When `task_ref.tracker == "personal_backlog"`, mark that entry done per `personal_backlog.layout`, with the date and without deleting it, instead — same `--task-slug` and last-unit gates, but **not** the `ticket_sync.enabled` one, which `fd-understand-task` never sets for a backlog page — a finished item left looking open gets picked up twice.

## Step 5.6: Revisit sibling tickets (last unit)
Same gate as Step 5.5. List the other open tickets assigned to the user in the task's milestone (or project, if it has none). Propose a change only where this task moved one: now unblocked (raise it), superseded or partly done by this work (lower or close it), or newly blocked by something it found. Give a one-line reason each, apply only what the user approves, and never touch other people's tickets. Nothing moved → say so in a line.

## Step 5.7: Tell the area's owners
Every unit, not just the last. When local config `project_roles` has a role, in any project, whose `paths` the merged PR's changed files fall in, leave it a note in its `inbox/` folder (`../fd-own/SKILL.md` Config says where; a new file named `<UTC timestamp>-pr-<number>.md`): the PR's number, title and link, the files in its area, and what changed for it. Push it when the user chose a shared state backend (`../fd-shared-state/SKILL.md`), since the role may run on another machine. When `ListAgents` lists the role's session (its `name`), also send it a one-line nudge with `SendMessage` that its inbox has a new note. The inbox is what keeps the notice: a session can stop before it reads a message, and a role learns what changed in its area this way instead of from a dashboard that reads wrong. No such role → skip silently.

## Step 5.8: Mark the review request merged
Every unit, when local config `merged_reaction` names an emoji. Find the Slack messages in which the user asked for this PR's review: search the user's own messages for the PR's URL, posted since it opened, and keep only the ones asking for review, not their other mentions of it. React to each with that emoji (`slack_add_reaction`), never a reply: whoever claimed or skimmed the request sees it's merged without one more message in the channel. A request that announced a stack gets the reaction only once every PR it lists has merged, or it tells readers the rest merged too. No request found, or no Slack connector this session → skip silently.

## Step 6: Raise deferred follow-ups and testing fixes (approval-gated)
This is the pipeline's loop-closer beyond a plain merge + cleanup. Only run when `--task-slug` is set AND this was the **last** unit of the task (`ledger.py landed` exits 0). If earlier units remain open, skip for now — the last unit's cleanup will do it.

1. Read `deferred_items` and `e2e_friction` from the task ledger. Both empty → announce `No deferred follow-ups or testing friction for this task.` and skip.
   **Turn the friction into fixes first.** `e2e_friction` holds what made running the change slow or
   needed the user (the exercise pass's notes, locally and on staging). Group notes with the same
   cause, drop any a merge since has fixed, and for each cause left propose the smallest change that
   would have saved that time, with what it cost as the reason: a seed or fixture, a script or make
   target, a fix to the repo's run instructions in its README or `CLAUDE.md`, a dev-only shortcut. A
   rework of the dev environment isn't slight: its backlog entry says so, as a ticket to propose to
   the environment's owner. Route each fix:
   - specific to this machine → the repo's `local_e2e` entry in local config: apply it, and say so;
   - a procedure for running this project that agents keep needing → a project skill, as
     `../fd-deliver/refs/self-educate.md` says;
   - a change to the codebase → the personal backlog as a devex task, written as step 3's no-ticket
     entry without waiting for the list, and named in step 4's announcement. Never
     offer it as a PR or ticket on this ledger: that keeps the task from closing.
2. **Before drafting, search the tracker for an existing ticket covering the item; if one exists, report it instead of proposing a new one.** An item that only matters once a feature it serves exists is searched for by that feature too: with no ticket tracking the feature, propose that ticket rather than dropping the item, since the drop loses the gap with it. A note proposed for that ticket says what the item means for the ticket's own goal, and drops what only mattered to the change it came from. **Then re-check each item against the current target branch** — a finding logged days ago may already be fixed by someone else's merge; drop it, with the evidence, if so. For a behavior bug, also check that current code can still produce the input it needs (who writes it, which flow reaches it) before stating what users would see. A reviewer's finding on code the change didn't touch needs two more checks: whether it's deliberate (a doc that records the behavior as intended, or evidence the team relies on it) and how much it affects the user's own area (how often it fires, what reads it); a deliberate or near-zero item is a one-line mention, not a proposal. **Then cut the list down before proposing.** A long list gets skimmed, not decided. Keep the items worth someone's time later, and mark the rest as drops, each with its reason in a few words: a merge already covers it, it's too small for anyone to pick up, it's rare and cosmetic, it's a refactor nothing needs yet. For each item kept, draft a concise follow-up (title + one-line why + risk + suggested owner + **a proposed priority and status, per the rule below**). **Propose the kept ones and ask which to file**, then list the drops after them, one line each, so the user can pull any back. Filing tickets/issues is outward-facing and often cross-team, so it always needs explicit approval (never auto-file; ties to the user's "scope: low-lift only, document the rest" and "no outward action without approval" habits). When the task's project has a lead (local config `project_roles` → `lead`), ask of each kept item which of four it gets: do it now, file a ticket, drop it, or punt it to the lead. Say of an item in code shared beyond the project that it is: the lead holds only the project's own, and the user needs to know which before deciding.
   **Match how the tracker project already uses priority and status.** If its tickets carry
   priorities, propose one per ticket alongside the filing decision and get it signed off with
   the rest (a proposal-shaped ticket takes the lowest rung, since anything higher implies the idea
   is already agreed, but the deferred rest of a ticket the user chose to split is agreed work and
   keeps the parent ticket's priority); if they don't, leave it unset rather than being the only
   one. File the ticket in the status its siblings use for ready work, not the tracker's untriaged
   inbox.
3. On approval, file the approved ones and skip the rest:
   - GitHub issue: `gh issue create --title "<title>" --body "<body>"`.
   - Jira/Linear, or a repo that ships its own ticket skill: delegate to that skill / MCP rather than guessing field values. Do NOT invent tracker field values.
   - **Punt** (the task's project has a lead, and the user won't decide yet): leave the lead a
     note in its `inbox/` (`../fd-own/SKILL.md` Config says where), a new file named
     `<UTC timestamp>-punt-<what>.md`, with the item as step 2 drafted it, its source link and what
     step 2's check found, and nudge its session with `SendMessage` when `ListAgents` lists it. The
     lead keeps it and raises it with the user later (`fd-own`'s *The lead*). A project's item never
     goes to the personal backlog, where project follow-ups pile up with nobody getting through
     them.
   - **No ticket warranted** (too small, or the user says so), in a task whose project has no
     lead: write it to the configured personal backlog (local config `personal_backlog`) as one
     self-contained, pickup-ready page, placed where its `layout` says new entries go — that
     destination is the source of truth, so don't also leave a local copy to drift. Whatever the
     destination, an entry carries where it came from (a link to the PR, thread or ticket), a
     priority, and its area when the backlog groups entries by one: the link is what lets a later
     session check the finding still holds before picking it up. With none configured, or its
     connector unavailable this session, fall back to a local markdown note with those fields as
     a short header, and say which you used.
   - **Do it now** (the user wants it acted on right away, as its own task): don't file it, and
     don't run it in this session. Send the lead role of the task's project (local config
     `project_roles` → `lead`) one self-contained `/fd-deliver` brief per item: what to change and
     why, where it came from (a link to the PR or thread), what step 2's check against the target
     branch found, and any caveat in force, such as a merge freeze. The lead starts and owns those
     sessions (`fd-own`'s code-work rule). With no lead for the project, start each `fd-deliver`
     session yourself the way that rule says. Either way, tell the user what went where.
4. Announce what was filed with links. No follow-up waits in the ledger: a kept one the user neither filed nor dropped, an offered PR they didn't take included, is punted to the project's lead as in step 3 (with no lead, it goes to the personal backlog); one they dropped, and a proposed drop they didn't pull back, is gone. Say so when proposing the list, so the user knows what each answer, and no answer, does. Then clear every item from the ledger, deferred items and friction alike.

## Step 7: Announce + housekeeping
- `🧹 Deleted branch <source_branch> and worktree <wt_path>.` (omit the worktree clause if there wasn't one).
- **Heads-up if the session ran inside the removed worktree**: that dir no longer exists, so tell the user to `/loop stop` and `cd <main_root>`.
- **If the merged PR carried the repo's needs-testing label** (`staging_verification.needs_testing_label` in local config), set `needs_staging_verification: true` on its unit, and arm the deploy watch `fd-deliver` B5 describes right away, even while the task's other units are still open: in a stack, waiting for the last merge would leave an early unit's deploy unwatched.
- After the last unit (`ledger.py landed` exits 0) is cleaned, `../fd-deliver/ledger.py close <ledger>`: it deletes the ledger, or keeps it and names what still needs it, since deleting it then would strand that item; whoever finishes it closes the ledger again (`fd-deliver` B5). If the user wants it closed anyway, move each pending item into the next task's ledger under `carried_over` (`fd-deliver` § Handoff / resume) rather than dropping it, and archive the closed ledger next to the task's evidence instead of only deleting it.

**Session / integration worktree.** The same recipe (Steps 3–4) applies to the worktree this session runs in once all its PRs are merged/closed. Hard prerequisite: no *unpushed, unmerged* work — verify `git -C <wt> status --porcelain` is empty and its HEAD is merged or still on a remote branch (`git -C <wt> for-each-ref --format='%(upstream:short)' refs/heads/<branch>`) before removing.

## Step 8: Capture learnings (self-educate)
Once cleanup finishes, ask whether anything about how this ran warrants a durable edit. Usually nothing does: say so in a line, and never invent one. When something does, route and apply it as `../fd-deliver/refs/self-educate.md` says. Then log the run as `../fd-usage-insights/refs/run-log.md` says, whether or not there was anything to capture.

What recurs at this stage: a stacked-dependent step that needed doing by hand; a tracker state that wouldn't map to an intent; a follow-up that should have been raised earlier, or shouldn't have been raised at all.

## Hard constraints

- Branch/worktree deletion happens ONLY here, only after a confirmed merge, only for the merged `<source_branch>`, always from `<main_root>`. Never delete an unmerged branch. Retarget stacked dependents (Step 1) **before** deleting the base.
- Never switch branches, and never remove a `fd-deliver` task's worktree while another of its units is unmerged, or any worktree with uncommitted changes. The only branches deleted besides `<source_branch>` are its worktree's `worktree-<name>` placeholder (Step 4) and the ledger's `branch_left` ones, each already confirmed merged.
- Never `--force` a push. `--no-verify` only for the sanctioned Step-1 forward-merge case. Leave `rm -rf` out of any broad allowlist — `worktree remove --force` covers the normal case; the `rm -rf` fallback stays prompt-gated.
- **Never file a follow-up ticket/issue without explicit user approval** (Step 6). Never send Slack messages: Step 5.8's reaction is the only Slack write, and only on the user's own review request.
- The **Done** ticket transition (Step 5.5) is forward-only and gated on `ticket_sync.enabled` (a personal-backlog page is exempt) — never move a ticket backward or fight a manual status; skip silently if the tracker MCP is absent.
- **Permissions note.** `git push origin --delete`, `git worktree unlock`, `git worktree prune`, and `gh issue create` may prompt the first time — expected; an agent can't self-grant them. Add Bash rules yourself for zero-prompt cleanup if desired; keep `rm -rf` out.
