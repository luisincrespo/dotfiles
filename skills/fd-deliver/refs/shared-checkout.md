# Shared checkout

A `fd-deliver` task works in one worktree, and every unit's branch lives in it. The `fd-deliver`
session's agents check out whichever branch they're changing, so several of the task's PRs can be
open and babysat at once while only one branch is checked out. `fd-pr-babysit`, `fd-pr-merge` and
`fd-post-merge-cleanup` read these rules wherever they would change files.

## Who switches branches

**Only the `fd-deliver` session.** `fd-pr-babysit`, `fd-pr-merge` and `fd-post-merge-cleanup` never run
`git checkout <branch>` or `git switch`, inside a `fd-deliver` task or out of one: a cycle that
checked out its own PR's branch would pull the ground out from under whatever was being changed
there. Restoring files with `git checkout -- <path>` or `--ours`/`--theirs` during a merge is fine;
moving `HEAD` is not. The `fd-deliver` session switches with `git switch --no-guess <branch>`: a plain
`git switch` to a branch already deleted after its merge quietly recreates it from the stale
remote-tracking ref and checks out the old code.

## The checkout lock

Anyone about to change the checkout takes the lock **first**, then checks the state below while
holding it, so nothing can change between the check and the work. That includes the `fd-deliver`
session: it holds the lock while it switches branches or has uncommitted changes, and releases it
once those are committed. `checkout.py`, in `fd-deliver`'s folder, does every step; its docstring
has the usage.

- **Take it:** `checkout.py lock <worktree> --for <skill>:<pr or task> [--pr <number>]`. It prints
  the token that now owns it. A skill holding it passes that token to a skill it calls directly
  with `--lock-token <token>` (`fd-deliver` to `fd-pr-babysit --once`, `fd-pr-babysit` to
  `fd-pr-merge`, `fd-pr-merge` to `fd-post-merge-cleanup`), and the callee uses it as its own: it
  carries on without taking the lock again, and leaves releasing it to the taker. Anyone else, a
  sibling agent included, contends for it normally.
- **Release it** on every path out, failures included: `checkout.py release <worktree> --token
  <token>`, which releases it only while that token still holds it.
- **Held by another owner** (exit 3, naming who and since when) → treat the PR as not checked out
  this cycle. Never take over a lock because it's old: a long build or conflict resolution can hold
  it for a while. When it says its session may have died, pass that line on to the user once: it
  says how long, and how they free it if that session is gone.
- **Lost while working**: `release` exiting 3, or `checked-out --token` saying the token doesn't
  hold it, means someone cleared or took the lock mid-work, so another writer may have touched the
  checkout. Tell the user, and change nothing more there this cycle.

## When a PR counts as checked out

With the lock held, `checkout.py checked-out <worktree> <source_branch> --token <token> --sync`
decides, and brings the branch to origin's head without rebasing; its docstring says what counts.

- **Exit 0**: checked out and current. When it says the branch moved, read the PR again before
  going on, so every later step works on the head that's checked out.
- **Exit 1**: not checked out (it says why). Queue the work that needs the files.
- **Exit 2**: it couldn't tell, or couldn't sync: batch what it printed for the user, and skip the
  work this cycle. A conflict between the branch's own local and remote commits is one no automated
  step should pick between: it aborted the merge, so make no local change to this PR until it's
  resolved. A worktree that isn't a checkout here (the ledger's, from another machine) needs setting
  up first (`ledger.md` *Picking it up on another machine*).

**Work that needs the PR's files runs only when checked out:** CI fixes, AI-reviewer fixes, Danger
coverage tests, conflict resolution, screenshots, and `fd-pr-merge`'s local verification. Every
push from the checkout fetches and merges `origin/<source_branch>` just before it, and verifies
again when that changed the tree.

**Work that needs no checkout runs regardless:** reading CI, comments and annotations; reading a
file at the PR's head with `git show <head_sha>:<path>` (never the checkout, which may hold another
unit's version); replies and resolves; retrying a flaky job; the title and description, re-derived
from `origin/<target_branch>...origin/<source_branch>` after a fetch, never from `HEAD`; and
keeping the branch current with its base (below).

## Queuing work for a checkout

Work that needs the files but can't run now goes into the PR's state file, under `needs_checkout`,
once per kind of work: `../fd-pr-babysit/pr_state.py queue <platform>:<repo path>#<number> "<the
work>"`. It writes it at once, since a cycle that returns early would otherwise lose it, and creates
the state file when there's none yet (a dependent never babysat, a PR merged straight from
`fd-pr-merge`).

- **Say once** that it's waiting for a checkout of `source_branch`: when it says `queued`, not
  `already queued`. Don't batch it again every cycle.

`fd-pr-babysit` runs queued items first whenever it finds the PR checked out (its Phase 0.6), and
removes each one once it's done or no longer applies.

## Keeping a branch current without a checkout

For a repo that syncs by merging (not in `REBASE_SYNC_REPOS`), `checkout.py sync-branch
<source_branch> <target_branch> --repo <worktree>` merges `origin/<target_branch>` into
`origin/<source_branch>` and pushes the merge. It pushes objects and never touches the checkout, so
it needs no lock. Act on its exit:

- **0**: merged and pushed, or already current.
- **1**: a conflict. Queue `resolve conflicts with <target_branch>`. A lockfile conflict lands here
  too, since regenerating one needs the files.
- **2**: an error, the remote refusing the push (a protected branch, a push rule) included. Batch it.
- **3**: the branch moved since the fetch, so the push lost a race. Try again next cycle.

Its merge commit runs no commit hooks (the push still runs the repo's pre-push hook). That's
acceptable for a base merge, whose content is already on the base branch, and CI still runs on the
push; it's also what keeps the merge off the checkout.

A `REBASE_SYNC_REPOS` repo rebases and force-pushes with a lease, which needs the checkout: queue
it.

## Running queued work

The `fd-deliver` session runs it, between its own steps, holding the lock, and never with uncommitted
changes. For each in-flight unit whose state file has `needs_checkout` items:

1. Take the lock (`checkout.py lock <worktree> --for fd-deliver:<slug>`; held elsewhere → leave
   it for a later step). Note the branch checked out now, then check out the unit's branch, in the
   ledger's `worktree` (`git -C <worktree> …`).
2. Run `Skill(fd-pr-babysit) <pr> --once --task-slug <slug> --lock-token <token>`. It finds the PR
   checked out, runs the queued items first, and a merge-ready PR goes on to `fd-pr-merge` the usual
   way, after a fresh read of CI and comments.
3. Re-read the ledger. If the worktree is still registered (`git worktree list`), check the noted
   branch back out there; if the last unit's cleanup removed it, there's nothing to restore.
4. Release the lock (`checkout.py release <worktree> --token <token>`), and say what ran.

Outside `fd-deliver`, `fd-pr-babysit` says which branch to check out to let it do the work, once.
