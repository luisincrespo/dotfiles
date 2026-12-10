# Reviewing on GitLab

The Workflow is written in GitHub's terms. On GitLab the steps and their rules stay the same, and
each `gh` call becomes the `glab` call below. Write "MR", not "PR", and `!<iid>`, not `#<N>`.

Not yet run against a live GitLab: when a call behaves differently from what's written here, fix
this file (Step 8).

## Addressing

- `<path>` is the project's full path (`group/subgroup/project`), and `<iid>` the MR's number. The
  API wants the path URL-encoded (`group%2Fsubgroup%2Fproject`), written `<pid>` below.
- A self-hosted GitLab adds `--hostname <host>` to every `glab api` call and `-R <host>/<path>` to
  the `glab mr` ones, the host taken from the MR's URL or the `origin` remote.
- The user is `glab api user` (`username`, `id`); the account this session posts as is the same one.
- A bot is a username in `ai_reviewer_usernames_gitlab` or matching `^project_\d+_bot_`, or a
  user whose `bot` field is true.

## Reading the MR

| What | GitHub | GitLab |
|---|---|---|
| The MR | `gh pr view <N> --json …` | `glab mr view <iid> -R <path> --output json`: `title`, `description`, `author.username`, `source_branch`, `target_branch`, `state` (`opened`/`merged`/`closed`), `draft`, `sha`, `diff_refs`, `web_url`, `source_project_id` vs `target_project_id` (they differ for a fork) |
| Changed files | `--json files` | `glab api "projects/<pid>/merge_requests/<iid>/diffs" --paginate` (`new_path`, `old_path`, `new_file`, `deleted_file`) |
| The diff | `gh pr diff` | `glab mr diff <iid> -R <path> --raw` (or the ref diff, as on GitHub) |
| The head as a local ref | `git fetch origin pull/<N>/head:refs/fd-pr-review/<N> --force` | `git fetch origin merge-requests/<iid>/head:refs/fd-pr-review/<iid> --force`, a fork's MR included |
| `REVIEW.md` | `gh api repos/<repo>/contents/REVIEW.md` | `glab api "projects/<pid>/repository/files/REVIEW.md/raw?ref=<target_branch>"` (404: none) |
| Existing threads | `gh api …/pulls/<N>/comments` | `glab api "projects/<pid>/merge_requests/<iid>/discussions" --paginate`: each discussion's `notes`, with `position` for a line comment, and `resolvable`/`resolved` |
| Reviewers and their state | requested reviewers | `glab api "projects/<pid>/merge_requests/<iid>/reviewers"`: each `user` and `state` (`unreviewed`, `reviewed`, `requested_changes`, `approved`) |
| Approvals | `reviewDecision` | `glab api "projects/<pid>/merge_requests/<iid>/approvals"`: `approved`, `approvals_left`, `approved_by` |
| When a review was asked | timeline `review_requested` | `glab api "projects/<pid>/merge_requests/<iid>/notes?sort=asc" --paginate`: system notes reading "requested review from @<username>" |
| Other open MRs on the same files | `gh pr list --json files` | no single call: `glab mr list -R <path>`, then `/diffs` of the likely ones |
| Remote head, after a cited push | `git ls-remote` | `git ls-remote origin refs/merge-requests/<iid>/head` |

## Posting

A line comment is a discussion with a position, built as JSON in a file (keeps markdown and the
nested fields intact) and sent one at a time, never from a shell function:

```bash
glab api -X POST "projects/<pid>/merge_requests/<iid>/discussions" \
  -H "Content-Type: application/json" --input /tmp/cN.json \
  | jq -r '"OK " + .id + " -> " + .notes[0].position.new_path'
```

with `/tmp/cN.json` as:

```json
{"body": "<comment>", "position": {"position_type": "text",
  "base_sha": "<diff_refs.base_sha>", "start_sha": "<diff_refs.start_sha>",
  "head_sha": "<diff_refs.head_sha>", "old_path": "<path>", "new_path": "<path>",
  "new_line": 42}}
```

- An added or changed line takes `new_line`; a deleted one `old_line` (its base line number); an
  unchanged line in the diff both. Re-read `diff_refs` right before posting: a push changes them,
  the same check Step 5 makes on GitHub's head SHA.
- A range takes `position.line_range` (`start` and `end`, each a `line_code` of
  `<sha1 of the path>_<old line>_<new line>`, plus `type` `new` or `old`). When that's fussy,
  anchor on the range's last line and name the range in the comment.
- Reply in a thread: `POST "projects/<pid>/merge_requests/<iid>/discussions/<discussion_id>/notes"`
  with `body`. A note not on a line: `POST "projects/<pid>/merge_requests/<iid>/notes"`.
- Edit a posted note: `PUT` on that reply path plus `/<note_id>`, with `body`.
- Link to a note: `<web_url>#note_<note_id>`. Keep the discussion id and the note id: replies and
  resolving take the first, edits both.
- Screenshots go in the way Step 5 says for GitHub: the user drops them into the comment box.

## Approving and resolving

- Approve: `glab mr approve <iid> -R <path>`. An approval has no body, so when `refs/style.md`
  wants one, post it as a note first.
- Another reviewer's open thread is a `resolvable` discussion not yet `resolved`.
- Resolve one of your own: `glab api -X PUT` on the discussion's path
  (`projects/<pid>/merge_requests/<iid>/discussions/<discussion_id>`) with `?resolved=true`.
- Step 3's "a requested reviewer" and Hard rule 3's "other requested reviewers" read the MR's
  reviewers; who must approve is in the approvals' rules.

## Watching (Step 6)

The signature is the MR's `state`, `sha`, `approved_by`, the reviewers with their states, the count
of unresolved resolvable discussions, and the count of non-system notes by anyone but the user with
the latest `updated_at` among them, since an edited note changes no count. A re-request shows as the
user's reviewer state going back to `unreviewed`.

A push takes the user's approval back, so an approval ends the watch, when the project's
`reset_approvals_on_push` is true (`glab api "projects/<pid>/approvals"`).

## Finding MRs that ask for the user's review (`--next`)

- Reviewer, across every project the user can see on that host:
  `glab api "merge_requests?scope=all&state=opened&reviewer_username=<username>" --paginate`.
- Any other ask: the same endpoint with the source's own parameters (`assignee_username`,
  `labels`, …).
