# Picking the next PR (`--next`)

The user's review queue is the open GitHub PRs that request their review, the usual way a team asks
for one. `--next` shows that queue with enough to choose from, and the PR the user picks is the one
this review is on.

## List

`gh api -X GET search/issues -f q='is:pr is:open review-requested:@me archived:false'` returns
each PR's number, repo, title, author, body, draft state and last update, and counts requests made
to a team the user is in. Leave out a PR with no activity in 60 days, and say how many were left
out: a request on a forgotten repo stays open for years (one from 2019 was in the first list).

For each remaining PR, read off the following from

```shell
gh pr view <N> --repo <repo> --json additions,deletions,changedFiles,files,baseRefName,\
reviewRequests,reviewDecision,statusCheckRollup
gh api repos/<repo>/pulls/<N>/reviews
gh api repos/<repo>/issues/<N>/timeline --paginate
```

- **Whom it asks**: the user alone, the user among several (CODEOWNERS adds whole groups, and
  another may take it), or only a team they're in.
- **Blocked on a review**: its review decision isn't `APPROVED` yet. An `APPROVED` one can merge
  without the user, often on a bot's approval, so the author wants their eyes but isn't stuck.
- **Re-review**: the reviews include one by the user, and the author has asked again.
- **Human reviews so far**: approvals and change requests by others. Reviews by a bot account
  (`user.type` `Bot`) don't count, nor do the author's own replies.
- **CI**: failing checks often mean the author isn't done.
- **Stacked**: its base isn't the repo's default branch, or its description gives a merge order
  with other PRs. Within one tier below, the PR that merges first comes first.
- **Project**: its changed files fall in a project's `project_areas` in local config.
- **Waiting since**: the newest `review_requested` event in the timeline naming the user or their
  team, not when the PR was opened: an author often asks only once the bots are done.
- **Underway**: a review ledger for it exists (Config), so an earlier review didn't finish.

## Show it

One numbered entry per PR, ordered by how long the author has been waiting on the user:

1. re-reviews first: the user already has the context, and the author has done their part;
2. then PRs blocked on a review that ask the user alone, longest waiting first;
3. then the rest, longest waiting first, with drafts and failing CI last.

Each entry gives `repo#N` and the title, linked; the author; the size (+/−, files); how long it has
waited; one plain line on what the PR does and why, taken from its description rather than its
title; and the signals above that apply. End with which one to take first, and why, in a line.

Then ask which one, with `AskUserQuestion` where it exists: the first four entries as options, by
number and title, and Other for any other number. Elsewhere, ask in chat. An empty queue says so and
stops.

## Then

The pick stands in for a PR named in the invocation: its URL resolves `<repo>` (Config, first rule),
and the review starts at Workflow's first line, naming the session.
