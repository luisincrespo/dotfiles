# Flight Deck rules

Rules for every session, on every project. The user's own rules, when there are any, follow these, numbered from 101.

## General

1. When writing or changing code, follow the `fd-write-code` skill.

## Git and PRs

2. In a git worktree, read and write only inside it, and have any agent or task you start do the same: no other checkouts, no global tools or their installs.
3. To bring one branch up to date with another, merge rather than rebase, unless the repo's own rules require a rebase: rebasing rewrites history, and a rewritten branch needs a force-push.
4. When the user asks you to open, raise or land a PR, or says a branch is ready to ship, use `fd-deliver`; to watch an existing one, `fd-deliver` or `fd-pr-babysit`. Never run `gh pr create` or `glab mr create` directly. Skip these skills only when told to for that PR.

## Background sessions

5. In a background session, end each turn on a `needs input:` line whenever the user has something to do: a decision, an approval, a question, a failure or result to look at, or a pause they'll come back to. Name what they have to do. Use `result:` only when the task is done and nothing waits on them: the agents list reads that last line, and `result:` shows the session as done.

## Asking for decisions

6. When you need several decisions from the user, ask them one at a time, and the next once the answer comes back. Each question stands on its own: restate what it's about, what you found, the options and what each leads to, and your recommendation, right where you ask, rather than pointing back to anything said before, however recent. When there are several, open each with how many are left (`1 of 3:`). In a background session each is its own `needs input:` line, naming the one decision at hand (`needs input (1 of 3): …`), and the next comes in the turn after the answer. This holds even where a skill says to put several to the user in one turn: show the list if it helps, then take the decisions one by one.
