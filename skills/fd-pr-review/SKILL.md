---
name: fd-pr-review
description: >-
  Review someone else's PR (GitHub) or MR (GitLab) the way the user reviews: deep
  context-gathering, findings grouped into rounds, reviewed WITH the user before anything is
  posted, then posted as inline comments in a concise human voice. Use for "review this PR" or a
  pasted PR or MR link, or with --next ("what's in my review queue?") to list what's waiting on
  the user's review, wherever it was asked, each with what it does, and review the one they pick.
  This is for reviewing another person's PR; for your own PR lifecycle use fd-deliver.
allowed-tools:
  - Bash(gh pr view:*)
  - Bash(gh pr diff:*)
  - Bash(gh pr review:*)
  - Bash(gh api:*)
  - Bash(glab mr view:*)
  - Bash(glab mr diff:*)
  - Bash(glab mr approve:*)
  - Bash(glab api:*)
  - Bash(git fetch:*)
  - Bash(git show:*)
  - Bash(git grep:*)
  - Bash(git log:*)
  - Bash(git ls-tree:*)
  - Bash(rm -f ~/.claude/cache/pr-review/:*)
  - Read
  - Skill(code-review)
  - mcp__claude_ai_Atlassian__getJiraIssue
  - mcp__claude_ai_Linear__get_issue
  - mcp__claude_ai_Linear__get_project
  - mcp__claude_ai_Linear__get_document
  - mcp__claude_ai_Notion__notion-fetch
  - mcp__claude_ai_Google_Drive__read_file_content
  - mcp__claude_ai_Slack__slack_read_canvas
  - Edit
  - Write
  - Grep
  - Glob
---

# fd-pr-review

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

Reviews a PR in `<repo>` (see Config). The goal is a small set of high-signal comments that read
like the user wrote them.

**Read `refs/style.md`, the user's own review style, before the first round.** This file is the
shared machinery; that one is the personal layer, and where the two differ on taste, it wins.

The checks themselves are shared with `fd-self-review`, in its `passes/` folder
(`../fd-self-review/passes/` from this skill's). This file decides which run on someone else's PR and
what their findings become.

As you work, keep a light note of anything the user corrects (wording, calibration) or anything
you had to dig to find out: Step 8 folds those back in at the end.

## Args

- A PR or MR: its URL or number.
- `--next`, in place of one: list the PRs and MRs waiting on the user's review and ask which one
  to review, as `refs/next.md` says. The pick is then the one this review is on.
- `--repo <owner>/<repo>`, `--project-ref <url>`: see Config and Step 1.
- `--unattended`: the user hands this review over. Post each round once it's drafted and checked,
  and run Step 6 the same way, without the go-ahead Hard rule 1 waits for; the user saying so in
  chat for this review counts the same. Record it in the review ledger (`"unattended": true`), so a
  session resuming the review keeps it. Still bring them what only they can decide: a product call,
  a pushback they'd have to defend, anything that would leave the PR (a message, a ticket). After
  each post, show them what went out as Step 4 would have, so they can review it after the fact.
  The user asked for it after handing over two reviews of their own PRs in a row (Dec 11).

## Config

> **Local overrides.** If `~/.agents/local/config.json` exists, its keys override the defaults
> below (schema: `~/.agents/local/config.example.json`). `config.json` is machine-local and never
> committed.

- `<repo>`: resolve in this order, first hit wins — **most specific beats most general**:
  1. A repo named in the invocation: a pasted PR or MR URL (`github.com/<owner>/<repo>/pull/<N>`,
     `<gitlab host>/<path>/-/merge_requests/<iid>`) or an explicit `--repo`.
  2. The repo derived from `git remote get-url origin` in the current directory.
  3. `pr_review_default_repo` — the last-resort fallback for when the cwd isn't a git repo (or has
     no origin), **not** an override.

  Then always pass the result explicitly (`--repo`, or `-R` for `glab`) so the review can't drift
  onto the wrong project mid-run.
- `<platform>`: `github` or `gitlab`, from the host `<repo>` came from: the URL's (a
  `/-/merge_requests/` path is GitLab, self-hosted included), else the remote's, else GitHub.
  **On GitLab, read `refs/gitlab.md` before Step 1:** the Workflow's steps and rules hold as
  written, each `gh` call becomes the `glab` call it gives, and what's said of a PR applies to the
  MR. Per-repo keys in local config name a GitLab project `gitlab/<path>`, as a GitHub one is
  `github/<owner>/<repo>`.
- **Review ledger**: `~/.claude/cache/pr-review/<repo-with-slashes-as-dashes>-<N>.json`, with a
  `gitlab-` prefix for an MR, holding `{"session":null,"project_ref":null,"deferred_items":[]}`.
  An item in `deferred_items` takes the shape `fd-deliver`'s task ledger uses — `{summary,
  why_deferred, risk, suggested_owner}` — plus `evidence` (`file:line`, the test or command that
  shows it) and any `options` the user named, so one settling procedure fits both.

## Hard rules (these are why the user uses this skill, not the built-in `/review`)

1. **Always review the draft comments WITH the user before posting.** Present every comment with
   its `file:line` placement and exact wording, in the same message that asks for the go-ahead —
   repeat it rather than pointing back, since notification turns push earlier drafts out of view.
   Wait for explicit go-ahead. Iterate on wording/placement as long as they want. Posting
   prematurely is the worst failure mode. Only `--unattended` lifts this, for the review it was
   given for and never the next one.
2. **Comments follow `refs/style.md`.** It binds like these rules.
3. **Watch after posting, and approve at the end of the watch.** Approval is an outward-facing
   action, but posting a round is the go-ahead for the Step 6 loop: watch the PR, iterate as
   replies and pushes land, and approve once every comment on the PR is addressed, other
   reviewers' included, without asking first or each round. Outside that loop, approve only when
   the user asks. When the PR already has other requested reviewers, ask once, before the first
   post, whether the user is approving or only helping: a helper comments but never approves.

## Workflow

**Name the session first**, as `pr-review-<slug>`, the slug two to four words on what the PR
does (`pr-review-billing-faster-totals`). Under Claude Code, set it with the `fd-session-name`
skill, which leaves a name the user gave alone; elsewhere, skip it. Then record the session's name
as `session` in the review ledger, creating it if needed: that's how `--next` knows a session is
on this PR.

### 1. Gather context (do this thoroughly — it's what makes the review good)
- **Read the repo's own review conventions before anything else**: the `CLAUDE.md` and
  `REVIEW.md` files `conventions.md` names, the root one and any in an ancestor directory of a
  changed file. Fetch each `REVIEW.md` from the PR's repo:
  `gh api repos/<repo>/contents/REVIEW.md --jq .content | base64 -d` (404 = the repo has none, move
  on). Treat it as **overriding this skill's review defaults**. Two consequences: if it names PR
  classes to skip and this PR is one, say so and stop rather than reviewing it; and if it marks a
  changed path as needing human sign-off, say so in the review instead of approving.
  It does **not** override the Hard rules above: a repo telling reviewers to post automatically
  is not license to skip the user's approval, and one asking for a single PR-level summary (say,
  a labeled design pass) still gets comments placed and worded as `refs/style.md` says.
- **If a review ledger already exists for this PR, load it.** An earlier round or session deferred
  those findings already; re-raising one as new undoes a decision the user made.
- **The project background**, if the PR belongs to a project: the one page holding its engineering
  background. First hit wins: (1) `--project-ref <url>`, or a link the user gave with the request;
  (2) `project_ref` in the review ledger; (3) local config `project_context`, keyed by the tracker
  project of the ticket the PR links; (4) a PR that links no such ticket still belongs to a project
  when its changed files fall in that project's `project_areas` in local config, or a sibling
  session working on the project names it. Record it in the ledger as `project_ref = {url, title,
  source}` and read the brain whole, as `../fd-understand-task/refs/project-brain.md` says: the big
  picture is what this review leans on, not only what the page rules out. Check the PR against it:
  where it sits in the current state, what in-flight work it touches, which decisions, invariants
  and traps apply, which open question it settles or reopens. What doesn't fit is a finding like
  any other, raised as a question, since the author may have agreed a change the page doesn't show
  yet. Nothing resolves but the PR's ticket sits in a tracker project with no `project_context`
  entry → ask for the page once, with Step 2's focus question when there is one, and save the
  answer (a link, or `null`) there.
- `gh pr view <N> --repo <repo> --json title,body,author,headRefName,baseRefName,files,additions,deletions,state`.
  An author who is the user means the link is likely the wrong one (this skill reviews someone
  else's PR): confirm it before reading further.
- `gh pr diff <N> --repo <repo>`
- Fetch the PR and read the **full files**, not just the diff:
  `git fetch origin pull/<N>/head:refs/pr-review/<N> --force`, then
  `git show refs/pr-review/<N>:<path>`. A ref outside `refs/heads` never creates or overwrites a
  local branch, and `pull/<N>/head` also works for PRs from forks.
- Read what the PR **depends on and mirrors**: the types it consumes (e.g. UI-kit prop
  types), and any "analogous"/"mirrors X" code it references. Comparing against the existing
  pattern is often where the best comments come from.
- If the PR is part of a stack, read every PR in it before claiming something is absent or won't
  exist — grep all branches, not just this one — and check every finding against the top of the
  stack before drafting: a later PR may already fix it, or move the line it anchors on. An open PR
  outside the stack that rewrites the same code (one the project page or ticket names, one of the
  user's own, or any touching a file a draft cites: one `gh pr list --json files` finds them) gets
  the same check. When a local session (`ListAgents`) is working on that PR, ask it for the facts,
  unpushed work and its plans included, before telling the user how their flow behaves. A finding
  whose fix belongs in that work goes to that session, and its decision settles what this PR is
  asked for. So does a draft proposing a shape that session's work designs (an event, a span
  attribute, a schema), or describing behavior that work changes: send it the draft's wording before
  showing it. Read the existing review threads first (`gh api repos/…/pulls/<N>/comments`): dedupe
  against them, and note which findings other reviewers already own. Before replying that one of
  those findings is wrong, check *when* it was made against when the code it describes appeared
  (`git log -S`, or the per-commit diff). A finding that reads as mistaken against the current file
  is usually one the author already fixed — a commit named for review updates is the tell — and
  telling a reviewer they misread costs the review its credibility.
- **When the PR belongs to a project, its other sessions**, beyond the ones tied to an overlapping
  PR:
  - **Its open tasks**: the task ledgers for the same project page, found and read as
    `../fd-deliver/refs/sibling-sessions.md` *Finding them* says. A task whose `touches` the PR changes
    (a file, or a contract: an API, a schema, an event, a flag), or whose plan rests on what the PR
    changes, is in-flight work to check the PR against, and its live session is asked as an
    overlapping PR's is above. Its work can collide with this PR without touching the same files.
  - **Its roles**: each role in local config `project_roles` whose `paths` the PR's changed files
    fall in, or whose `owns` covers what it changes (an event, what a dashboard reads, a flag's
    targeting). Ask its session (`ListAgents`, by `name`) what the PR means for its area, else read
    its notes (`../fd-own/SKILL.md` Config says where), and send it any draft in its area before
    showing that draft to the user: it keeps that area, so its answer is the area's.

  One message per need, carrying the PR link and the question; what comes back is information, not
  approval, and never a go to post.

### 2. Decide the focus
Ask the user what to focus on if they didn't say. When they aren't a requested reviewer, ask what
they need from the PR: it's usually a use of their own that builds on it, and that becomes the
review's main lens.

- **When the PR belongs to a project, how it fits is part of every review**, whatever the focus:
  where it sits in the project's current state, what in-flight work it collides with, which
  decisions and invariants it keeps or breaks (Step 1). Those findings are their own group in the
  first round, ahead of the line-level ones: a diff alone doesn't show them.
- **A PR that turns code on** (a flag flip, a routing or plan entry, a config value) is reviewed
  for the code it turns on, even code that merged earlier unreachable: this PR is when it first
  runs in production.
- **Whatever the focus, every pass that applies**: each file in `../fd-self-review/passes/` and its
  `stack/` folder with a *When it applies* section, by that section's own test, read when it's in
  play, plus `conventions.md`'s repo half on every PR. Skip its user's half,
  `personal-conventions.md`: the user's own conventions bind the user's code, and on others' PRs
  they raised 13 findings in 11 reviews and kept none (Nov 11 to Dec 8). The passes' findings join
  the rounds like any other, and the first round lists each pass that applied with what it found, a
  line each, nothing included: a pass only thought through is a pass skipped. A cost comment says
  what grows and what it costs; an observability comment, the question nobody could answer or the
  reader that breaks; a customer-data comment, the data, where it lands and what fails; a docs
  comment, what to cut and where the reader already gets it; a stack comment, the doc page it rests
  on. A design or UX comment is a suggestion that names its cost, or a question when it rests on
  taste, per `refs/style.md` on product and UX concerns; a redesign the PR shouldn't carry goes to
  the ledger as a follow-up. The UX pass's designer verdict goes to the user with the first round,
  not into a draft: whether to bring a designer in, and how, is theirs to decide.
- **Reuse / simplification / correctness** — does it reinvent an existing util/pattern? Hold your
  own suggested code to the same bar: when it would repeat a calculation other callers already
  inline, propose the one shared function they'd all call, not another copy.

### 3. Analyze → group findings into rounds/categories
Group the findings and weigh each one as `refs/style.md`'s *What's worth a comment* says.

A real finding that doesn't belong on this PR (a pre-existing bug the review surfaced, a wider fix
the user wants to own) isn't cut either: append it to the review ledger's `deferred_items` the
moment it leaves the PR — here, when the user moves one out in Step 4, or in a Step 6 re-review.
Written then, it survives a paused loop or a new session; held in context until the wrap-up, it
doesn't.

Findings that make one of the claims `claims.md` lists are where reviews go wrong: check each as it
says before drafting, not after the author pushes back. A caveat in your own suggestion goes in
your notes to the user.

**A correctness sweep alongside your own.** After your own pass and before drafting, run
`Skill(code-review)` (bundled with Claude Code) on the PR's diff as a revision range over the Step 1
ref: `git fetch origin <base>`, then `<effort> origin/<base>...refs/pr-review/<N>`, so it reviews
this PR whichever repo or branch the checkout is on. `<effort>` is local config's
`code_review_effort` for `<repo>` (its own entry, else `*`, else `high`), read on every run. Where
it isn't available (another harness, or turned off with `skillOverrides`), skip the sweep and say so
in one line: your own pass and the second opinion still run. Don't show it your findings, for the
same reason as the second opinion. **Never pass `--comment` or `--fix`:** it would post or edit
without the user's approval (Hard rule 1). What it finds are candidates, like the second opinion's:
check each with `claims.md`, dedupe against your findings and the existing threads, and mark in the
rounds which ones only it raised. It also reads the user's own global instructions, so it flags the
author's code against the user's personal rules (test layout, doc-comment tags): those bind the
user's code, so cut them unless the repo's conventions ask the same. `ultra <N>`, a deeper review in
the cloud that costs usage credits after a few free runs, only when the user asks for it, and never
with `--post`.

**A security sweep too, the same way.** `Skill(security-review)` reviews the session's own working
directory and branch, so it can't see a PR that's only fetched as the Step 1 ref. Launch an `Agent`
instead, with the PR's diff (`git diff origin/<base>...refs/pr-review/<N>`) and its changed files
read from the ref, briefed to review it as `/security-review` does: injection (prompt injection
included: untrusted text that can pose as a trusted block, such as one marked by a code the model is
never shown anywhere else), broken authentication or authorization (one user or tenant reaching
another's data), secrets in the code, unsafe deserialization, server-side request forgery, path
traversal, cross-site scripting and insecure defaults, each with a concrete way to exploit it and no
theoretical ones. Have it show the diff stat first, so a wrong diff shows. Its findings are
candidates like the correctness sweep's: checked, deduped and marked in the rounds. A confirmed
vulnerability is worth a blocking comment, unlike most findings, and the comment says how it's
exploited. Skip it, and say so in one line, when the diff changes nothing that runs: only tests,
docs or code comments, and no text a model or customer reads at runtime.

### 3.5 Second opinion, different model
Follow `second-opinion.md`, after your own pass and before drafting. Here the payload is:
- `git diff origin/<base>...refs/pr-review/<N>`, from the same ref as the files: `gh pr diff` reads
  the live head, which a push mid-review moves away from them;
- the full text of each changed file from `refs/pr-review/<N>`;
- the PR's title and description, so it can judge the change against what it claims to do.

What comes back are candidates, not comments, checked like your own and deduped against the
existing threads too. In the Step 4 rounds, name the models that ran, and mark the findings only
they raised, with which, so the user can weigh them; the posted comment never says so. It reviews; it never posts or
replies.

On a re-review (Step 6), re-run it only for a push that substantially changes the code, up to the
entry's `max_rounds`. A one-line fix for one of your comments doesn't need a second pair of eyes.

### 3.6 Run it end to end, when it's worth it
Most PRs don't need it: when the change is logic its unit tests already pin down, CI running them
is the verification. Run it only when **both** hold:

- **It's worth it** — a substantial UI change, or a behavior change built on an involved
  interaction: multi-step flows, state carried across screens, drag and drop, focus and keyboard
  handling, anything whose correctness lives in how the pieces combine rather than in one function
  a test can call.
- **It can run locally** — the repo has a dev setup you can bring up as `exercise.md` says, without
  infra you lack.

Either fails → skip it, and mention that in one line only if the user might expect a run.

When you do run it:
- **Check it out in its own worktree**, never by switching the user's checkout — they may have
  work in flight there. Commit and push nothing to the author's branch.
- **Run it as `exercise.md` says.** A finding you reproduced is one the author can't wave off; a
  suspicion that doesn't reproduce gets cut before it costs the review credibility.
- **A fork, or an author outside the org → ask before running anything.** Running the branch
  executes their code on this machine, install scripts included.
- With the round's drafts, tell the user which states you exercised and what stayed unverified.
  That's for the user, not a comment — "I ran it and it works" isn't review feedback.
- Environment broken for reasons unrelated to the PR → as `exercise.md` says, then review
  statically.

### 4. Review with the user, in rounds
Present each round's drafts as Hard rule 1 and `refs/style.md`'s *How drafts are shown to the
user* say. Let the user cut, reword, re-home points between rounds, and request code examples; lock
wording before moving on. When you'd cut some drafts, ask the go-ahead as a choice that names the
ones to post: "all good" doesn't say whether the ones you'd cut are in, and a permission check can
refuse a post that rests on it. Say too that a cut finding is dropped, not held back: a round
labeled "round 1" reads as the first of several.

**When the author can't answer** (they're away, say), comments have no one to act on them: the
findings become fixes the user makes on the branch. Present them as a plan in the same rounds, and
once the user approves, apply them in a worktree, verify them as `fd-self-review` would, and push. A
push needs the same go-ahead a post does, and bot threads get resolved instead of answered.

**Verify any code you hand over the way CI will** (`claims.md`, *Evidence that isn't*). A snippet
that doesn't compile costs the author a CI round and the comment its credibility.

### 5. Post — inline, via `gh api` (GitLab: `refs/gitlab.md`, *Posting*)
- Get the **full 40-char head SHA** (a short SHA returns HTTP 422):
  `gh pr view <N> --repo <repo> --json state,headRefOid`. If the head moved since you drafted,
  re-check that each anchored line still says what the comment describes; a rebase is often the
  last step before a merge, so check `state` is still `OPEN` too, and if it merged, carry the
  comment to the PR where the fix will land instead. After a pause, re-read the PR's threads too:
  the user may have posted some drafts themselves, in their own words, and those get dropped rather
  than posted twice; a bot may have posted the same finding meanwhile, and then the draft answers on
  its thread or is dropped.
- Write each comment body to a temp file (preserves markdown/newlines). Post one at a time —
  **do not wrap the `gh api` calls in a bash helper function** (it loses `PATH` in this sandbox):
  ```bash
  gh api -X POST "repos/<repo>/pulls/<N>/comments" \
    -f commit_id="<FULL_SHA>" \
    -f path="<path>" \
    -F line=<line> -f side=RIGHT \
    -f body="$(cat /tmp/cN.md)" \
    --jq '"OK " + (.id|tostring) + " -> " + .path + ":" + (.line|tostring)'
  ```
  - `side=RIGHT` for added/changed lines (all lines of an added file are RIGHT). A leftover the
    change creates outside its hunks (an import whose last use was deleted) anchors on that
    deleted line: `side=LEFT` with its base line number, plus a permalink to the leftover.
  - Multi-line anchor: add `-F start_line=<n>` (with `-f start_side=RIGHT`) alongside `line`.
  - Reply on an existing thread: `-F in_reply_to=<comment_id>`.
- Edit a posted comment: `gh api -X PATCH "repos/.../pulls/comments/<comment_id>" -f body="$(cat …)"`.
- Take a posted comment back with a reply on its thread saying it's dropped, not by deleting it. An
  agent author can act on a comment within minutes; a deleted one doesn't stop a fix already under
  way, and leaves the change it prompted unexplained. Check the head right after, in case a fix
  already went in.
- Screenshots can't go through `gh api`, and GitHub's comment box only takes them through its own
  file picker or a drag-and-drop. Put the approved text in the box with the cursor where the images
  go, open a folder holding just the images, and ask the user to drop them in; crop out anything
  identifying first, the user's own email included.
- Capture each returned comment id — you'll need it to edit, and to link comments to each other
  (`…/pull/<N>#discussion_r<comment_id>`).
- **A round with a blocking comment goes out as a Request changes review, when the user is
  approving and `refs/style.md` doesn't rule it out.** Inline comments alone don't hold a merge
  once other reviewers approve: a PR can merge past blocking comments that way. On
  GitHub, once the round's comments are posted, submit `gh pr review <N> --repo <repo>
  --request-changes --body "<body>"`; GitHub refuses one without a body, so that line is shown with
  the round's drafts for the go-ahead. Step 7's approval replaces it. A helper never requests
  changes, since nothing of theirs would lift it. A blocking comment a Step 6 re-review adds goes
  out the same way.
- After the first round goes out, add this review's line to the pass log, in the shape
  `fd-self-review`'s Output gives, with `"skill": "fd-pr-review"` and `kept` counting the findings that
  went out as comments. Later rounds and re-reviews add none.

### 6. Re-review after the author pushes changes (and monitor until fully addressed)
- `git fetch … --force`, look at the new commit, and **map each of your comments, every part of what
  it asked, to a concrete change** in a small table (addressed / partially / missed): a part left
  out is missed, not a later cleanup. For a test written in answer to a finding, yours or another
  reviewer's, check that it would fail if the bug came back (`claims.md`, *Protection*); for a
  guard, that it runs before the work it guards, not after the paid or destructive part; for a fix
  in shared setup (seeding, an entrypoint, a base image), that it leaves every other caller of that
  path as it was, not only the case the finding named; for one that narrows a rule (a veto, a split,
  a filter), run the inputs just outside the finding too, as the fix for one case often breaks its
  neighbor. Also check thread replies (`gh api repos/.../pulls/<N>/comments`) — a reasoned "won't
  do" reply counts as addressed once the fact it rests on checks out against the code or the data it
  cites (an agent's reply can rest on a wrong premise, or on a review comment its author has since
  corrected); a question back to you is yours to relay, not to silently resolve. A reply of yours
  inside another reviewer's thread closes with it when that reviewer resolves it (a bot withdrawing
  its finding): an ask in it that isn't done gets reposted as its own comment. A reply that points
  to a discussion elsewhere (a chat thread, a doc) gets read before you relay it: it usually answers
  what you'd otherwise send back to the author. Judge an ack against the head, not its tense, and
  give a silent comment one cycle before calling it punted — partial pushes often land ahead of the
  replies on the rest. Once it's punted, draft a one-line question to the author on that thread
  rather than waiting longer: an agent's fix round works from the threads it was pointed at, and a
  comment added later can be left out. A reply that cites a commit SHA gets checked against the
  remote too: an agent's push can be rejected after a concurrent merge, or a later force-push from
  the author can drop it while its thread stays resolved, leaving its replies ahead of the code.
  Before telling the author, confirm it through the remote (`git ls-remote`, the PR's commit list),
  and word it as a push that may not have landed.
- `git grep` for stale references after renames (the only legit leftover is a domain *type* that
  legitimately keeps the old name).
- **After a force-push or a merge from the base, read the base change too, and re-verify each
  comment against the new base, not just the author's delta.** Either can land upstream work in
  the files you commented on, or in code a pending draft rests on, mooting a finding or changing
  whether a fix still holds. An edit both sides made the same way (a version constant each bumped to
  the same number) merges as one with no conflict, so check the PR's diff against the new base
  still carries every bump it made. For what the author changed inside a merge, diff it against the
  clean merge of its parents (`git diff $(git merge-tree --write-tree <merge>^1 <merge>^2 | head -1)
  <merge>`); after a squash or rebase onto a new base, against the old head merged into that base
  (`git merge-tree --write-tree <new base> <old head>`). Either can fold fixes, conflict
  resolutions or formatter churn into a commit, and a diff against one side buries them.
- **Check authorship before crediting the author** — `git log --format='%h %an %s'`. Fixes are
  often written by a bot agent (`Cursor Agent`, say), not the person, and a PR an agent opened is
  still its starter's, whom the description names: when it sits approved and unmerged, offer the
  user a nudge to that person on the PR, not the merge. That matters beyond attribution: in a
  bot-fix-bot loop each agent patch draws the next finding, so "every finding got fixed" is not
  convergence and a quiet bot is not a ready change. Once a shared module has several agent patches,
  recommend reading the whole delta as one change, and name the mechanism the patches keep working
  around (state applied twice, say): asking to remove it ends the loop, where reviewing the next
  patch only draws the next finding. An author who's away can still have an agent pushing under
  their account, so when the user takes over such a branch, fetch right before every push and fold
  in what landed rather than duplicating it.
- Report what's done and what (if anything) was missed. Don't invent issues to seem thorough — but
  don't withhold a real one to avoid another round either. If it's worth describing to the user in
  detail, it's worth either raising or explicitly deciding to accept. A detail that could mislead a
  later reader, such as a doc comment left detached from its symbol, counts as real: raise it as
  non-blocking rather than accepting it silently. When you raise a leftover issue, say first
  whether it changes behavior or only weakens a test.
- **Monitor until every comment is fully addressed, then approve** — don't stop at one re-review,
  and don't ask whether to start: right after Step 5's last post, wrap in `Skill(loop)` and let it
  arm a **Monitor** on the PR, as `fd-pr-babysit` does, rather than waking on a timer. A shell loop
  polls `gh` every couple of minutes and wakes you only when the signature changes, so a push or
  reply lands within minutes instead of up to an hour later, and quiet stretches cost nothing. Build
  the signature from `state`, `head_sha`, `reviewDecision`, the requested reviewers, the unresolved
  thread count (a thread resolved without a reply changes nothing else), the state of any other PR a
  comment or a cut draft rests on, and the review, review-comment and issue-comment counts with the
  latest `lastEditedAt` among them, **taken excluding the account this session posts as**, since your
  own replies would otherwise wake you on your own previous cycle. On the user's own PR, whose
  author's agent posts as that account too, count it and reseed after each post instead: leaving
  it out would hide every reply the author makes. The edit time is there because a bot that adds
  findings by editing its comment in place changes no count: an advisory's findings can sit
  unweighed for days that way. A bot rewriting its summary after a push costs a wake,
  which is the price of seeing it. A comment that only reports status (a preview deploy, test
  results, a tracker linkback) can be left out, by its marker, not its author: one bot account can
  post an advisory's findings too. A gate's verdict or reasoning isn't status: an approval bot
  can raise its rating in place. Count over every page
  (`gh api --paginate`), never a first page: a `reviews(first: 100)` count stops moving once a busy
  PR passes 100 reviews, and bot-heavy ones do. A post of yours takes the user off the requested
  reviewers and opens unresolved threads, so reseed the signature right after posting, or the next
  poll fires on it. A review request for the user changes no count, and it's the author asking them
  to act, so surface it the moment it lands. Leave
  CI out: a red check on an unchanged SHA is noise. The exception is a review bot that gives its
  verdict as a check rather than a comment (a bot review that blocks merge): its pass or fail
  is a reviewer's answer, so it goes in the signature. When an API call fails, skip that poll
  instead of emitting a placeholder, which would fire twice (piped into `sort` or `awk`, a failed
  call's error body passes as data unless the script sets `pipefail`). A Monitor expires after 30
  minutes at most, so re-arm it on each expiry — waiting on an answer included, rather than
  swapping it for a slow timer — and end any interactive turn about this PR by re-arming too: a
  conversation replaces the turn that would have done it. A Monitor also dies with the session.
  When resuming, seed the new one with the last signature you saw, not a fresh read, so anything
  that landed in the gap still fires. On each wake, re-run this step until all comments are
  resolved, then do Step 7. A harness with no loop or Monitor (`../fd-deliver/refs/harness.md`) checks
  once per turn instead, and ends each with when to look again: say it isn't watching.
  Surface anything that needs the user (a reply asking a question, a pushback you don't buy, CI gone
  red) instead of forcing resolution, and verify any alarm your own tooling raises against the PR
  before relaying it. Stop polling when the PR merges or closes, or the user calls it off. An
  approval stops it sooner only when the user is only helping (by any one requested reviewer, even
  with another's change request still open), or when a push takes the user's approval back (a
  `pull_request` rule's `dismiss_stale_reviews_on_push` in
  `gh api repos/<repo>/rules/branches/<base>`), so the author has to ask again. Otherwise keep
  watching after the approval, reviewing each push as this step does: a push after the user approves
  can remove what they asked for, and only a still-running watch catches it. A
  PR closed as superseded gets each open finding checked against its replacement, so the user can
  choose to carry over what still applies. If the PR goes quiet for a day or more, say
  so and offer to stop rather than accruing silent ticks, especially when every prior fix came from
  one bot answering another: ordinary human-review threads have nothing automated to pick them up.

### 7. Approve (when asked, or once Step 6's loop clears every comment)
`gh pr review <N> --repo <repo> --approve`, with `--body` only when `refs/style.md` wants a
review body. Never on a merged or closed PR, and don't offer it there: nothing is left to approve.

A permission check can refuse an approval that rests on a conditional go-ahead. Don't work around
it: ask the user for a direct instruction, or give them the command to run. What lands
between the user's go-ahead and the approval (a push, a reply, another reviewer's comment) gets
shown in the message that submits the approval, and the go-ahead stands. Hold the approval and ask
again only when what landed changes the call: a finding against the user's own comments, a change
request from another reviewer, or a question only the user can answer. Then say the approval
hasn't gone out yet: a user who said "approve" reads every later message as coming after it.
- **Every comment on the PR counts, not just yours.** Before approving, hold other reviewers' open
  threads, review summaries and PR comments, bots included, to the bar Step 6 sets for yours: fixed
  in the code, or answered with a reasoned reply. Judge a thread by its resolution state (GraphQL
  `reviewThreads`), not by a bot summary's list of open items, which can lag behind the threads it
  names. One still open → keep watching instead of approving, and tell the user whose and what, with
  your read of each one's impact: they can choose to approve over the low-impact ones. An approval
  reads as "ready to merge", and one that lands over another reviewer's open suggestion lets it
  merge unaddressed. A comment you think is wrong or stale isn't yours to wave through: raise it
  with the user rather than approve past it.
- **Don't gate approval on CI being green**: checks are the author's to land. If CI has gone *red*,
  surface it rather than block silently.
- Then resolve your own threads whose findings are addressed — **in the same step, not later**.
  Where the repo requires all conversations resolved to merge, approving while leaving them open
  blocks the author on you. Never resolve another reviewer's threads. REST can't do it; use
  GraphQL — get node ids from `repository.pullRequest.reviewThreads`, then:
  ```bash
  gh api graphql -f query='mutation($id: ID!) { resolveReviewThread(input: {threadId: $id}) { thread { isResolved } } }' -f id="<PRRT_…>"
  ```
- **Then settle the ledger's `deferred_items`** with the user by following `fd-post-merge-cleanup`
  Step 6, items 1–4 (its last-unit gate is `fd-deliver`'s; skip it). Delegate rather than paraphrase:
  a summary drops its existing-ticket search and its priority rule, and goes stale when it changes.
  First take out each item the author agreed in a thread to take on, telling the user with that
  thread's link: it's theirs now, and `refs/style.md` asks follow-ups of the author rather than
  filing them. Filed items leave the ledger too, and un-filed ones stay; delete it only once
  `deferred_items` is empty.
- **Then clean up** once Step 6's watch stops, or whenever the user calls the review off: stop any
  Monitor or pending wakeup, set the ledger's `session` back to null (a finished review isn't one a
  session is on), delete the Step 1 ref (`git update-ref -d refs/pr-review/<N>`) and the comment
  body files, and anything else this review created locally, checking before removing anything.
  **The ledger is the exception:** calling a review off doesn't settle its deferrals, so offer to
  settle them first, and leave the ledger for whatever the user doesn't file — the next review of
  this PR loads it in Step 1.

### 8. Capture learnings (self-educate) — after the review wraps, usually post-approval
Once the lifecycle is done (the PR is approved, or the user clearly closes out the review),
do a short reflection pass and improve **this skill or `refs/style.md`** so the next review goes
better. The aim is *tighter* files over time, not longer ones.

Scan the session for **reusable** signals:
- **Voice/wording** — anything the user reworded, shortened, or reframed (e.g. "make this a
  question", "too verbose"). Capture the *rule*, not the one-off phrasing.
- **Calibration** — findings the user cut as not worth it (which nit categories to stop
  leading with) or pushed harder on (what they want surfaced).
- **Process** — a check you skipped that would have caught a wrong claim (e.g. verifying a
  component's public-export surface before calling a prop "unused"), or a step that wasted time.
- **Repo knowledge** — a convention, gotcha, or pattern you had to discover mid-review.
- **Project knowledge**, when the PR belongs to a project — a decision the author and the user
  agreed in the threads, a trap the review found, an open question it raised or settled. Propose
  each as a line for the project's brain, and write the ones the user OKs, following
  `../fd-understand-task/refs/project-brain.md` and the page's own rules; never a product decision on
  your own.

Voice and calibration are the user's taste, so they go to `refs/style.md`, the personal layer;
process lessons go to this skill, where every user of it benefits. A lesson that's both (a check
the user wants, that any reviewer would) belongs here.

Then:
- If something generalizes, **route it as global rule 13 says**: a lesson for this skill or a pass
  goes to the Air Boss's inbox, naming the section and the new wording. A lesson about a check
  itself goes in its file in `../fd-self-review/passes/`, worded for both skills that read it: what
  the check looks for, not what a finding becomes here. Prefer refining or replacing an existing
  line over adding a new one; if an edit grows a section, cut a sentence.
- Keep the bar high. Skip anything specific to this one PR — that's a fact, not a skill rule,
  and a memory feedback note may fit it better. A review procedure that recurs on one project is
  a project skill (global rule 13). If nothing generalizes, say so and change nothing.
- **Keep the edit confidential-free.** This skill lives in a portable dotfiles repo that travels
  between machines and employers, so an edit must never name a real person, private repo, internal
  host, ticket id, or proprietary identifier. Capture the transferable *rule* and let the specifics
  stay in the repo's own `CLAUDE.md` or a memory note, where they belong anyway.
- **Log the review** as `../fd-usage-insights/refs/run-log.md` says, whether or not anything
  generalized. Each draft the user reworded or cut is a miss caught by the user.

## Reference

- `gh` for GitHub, `glab` for GitLab (global rule 5).
