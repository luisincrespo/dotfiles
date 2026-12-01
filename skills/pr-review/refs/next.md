# Picking the next PR (`--next`)

The user's review queue is every open PR or MR someone has asked them to review, wherever the
asking happens. `--next` gathers it and shows it with enough to choose from, and the one the user
picks is the one this review is on.

## Sources

Local config `review_queue` lists where those asks arrive, one entry per source; unset means GitHub
review requests alone. Read every source, merge what they return by URL, and keep which sources
each one came from. Then leave out, saying in a line how many each rule left out:

- **No activity in 60 days**: a request on a forgotten repo stays open for years (one from 2019
  was in the first list).
- **A review the user has started**: a review or comments of theirs since they were last asked,
  pending ones included (GitHub returns the user's own unsubmitted review with the others; GitLab
  shows their reviewer state past `unreviewed`). GitHub drops a reviewer from the request once they
  review, but a search, GitLab or a Slack link keeps listing what they've already reviewed.
- **One another session is reviewing**: a review ledger (Config) whose `session` is still running
  (`ListAgents`). That session is watching it already, re-requests included.

What the user reviewed before and has been asked about again stays in, as a re-review, unless a
session is on it.

- `github-review-requests`: `gh api -X GET search/issues -f q='is:pr is:open review-requested:@me
  archived:false'` returns each PR's number, repo, title, author, body, draft state and last
  update, and counts requests made to a team the user is in.
- `github-search`: the same call, with the entry's `query` after `is:pr is:open`, for a team that
  asks another way: assigning the PR (`assignee:@me`), a label, one org's PRs.
- `gitlab-reviewer` and `gitlab-search`: open MRs on the entry's `host` (gitlab.com when unset) that
  list the user as a reviewer, or that match the entry's `params`. `refs/gitlab.md` has the calls.
- `slack-channel`: PR and MR links posted in the entry's `channel` in its last `days` (7 when
  unset) by someone other than the user. Keep a link whose message names the user or
  `review_request_handle`, or that nobody has claimed yet, by a reaction or a reply saying they're
  taking it; drop one whose PR is closed.

## Read each one

For a GitHub PR, read off the following from

```shell
gh pr view <N> --repo <repo> --json additions,deletions,changedFiles,files,baseRefName,\
reviewRequests,reviewDecision,statusCheckRollup
gh api repos/<repo>/pulls/<N>/reviews
gh api repos/<repo>/issues/<N>/timeline --paginate
```

and for a GitLab MR from the calls in `refs/gitlab.md`'s *Reading the MR*.

- **Whom it asks**: the user alone, the user among several (CODEOWNERS adds whole groups, and
  another may take it), only a team they're in, or, asked on Slack, the user by name or the channel
  at large.
- **Blocked on a review**: it can't merge until someone approves it (GitHub's review decision isn't
  `APPROVED`, GitLab has approvals left). One already approved, often by a bot, can merge without
  the user: the author wants their eyes but isn't stuck.
- **Re-review**: the user has reviewed it before, and the author has asked again.
- **Human reviews so far**: approvals and change requests by others. A bot's don't count (a GitHub
  account of `user.type` `Bot`, a GitLab one as `refs/gitlab.md` says), nor do the author's own
  replies.
- **CI**: failing checks often mean the author isn't done.
- **Stacked**: it targets a branch other than the repo's default, or its description gives a merge
  order with other PRs. Within one tier below, the one that merges first comes first.
- **Project**: its changed files fall in a project's `project_areas` in local config.
- **Waiting since**: when the user was last asked, by a review request naming them or their team,
  or by the Slack message; not when the PR was opened, since an author often asks only once the
  bots are done.
- **Underway**: a review ledger for it exists but its session has ended, so an earlier review
  stopped before it finished.

## Show it

One numbered entry per PR or MR, ordered by how long the author has been waiting on the user:

1. re-reviews first: the user already has the context, and the author has done their part;
2. then those blocked on a review that ask the user alone, longest waiting first;
3. then the rest, longest waiting first, with drafts and failing CI last.

Each entry gives `repo#N` (or `path!iid`) and the title, linked; the author; the size (+/−, files);
how long it has waited, and where it was asked when that's not a GitHub review request; one plain
line on what it does and why, taken from its description rather than its title; and the signals
above that apply. End with which one to take first, and why, in a line.

Then ask which one, with `AskUserQuestion` where it exists: the first four entries as options, by
number and title, and Other for any other number. Elsewhere, ask in chat. An empty queue says so and
stops.

## Then

The pick stands in for a PR or MR named in the invocation: its URL resolves `<platform>` and
`<repo>` (Config, first rule), and the review starts at Workflow's first line, naming the session.
