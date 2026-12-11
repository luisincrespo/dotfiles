---
name: fd-pr-open
description: >-
  Open one MR/PR for the current branch. Follows the user's conventions: a concise title with any
  ticket referenced in the summary rather than the title, the repo's template filled reviewer-
  facing, ready for review unless it isn't (stacked or not), and Storybook screenshots for UI
  changes. It creates and returns; it does not poll, babysit or merge. Use fd-deliver for the full
  lifecycle, this directly when you want create-without-babysit.
allowed-tools:
  - Bash(~/.claude/skills/fd-deliver/ledger.py unit:*)
  - Bash(glab api:*)
  - Bash(glab mr list:*)
  - Bash(glab mr create:*)
  - Bash(glab mr update:*)
  - Bash(gh api:*)
  - Bash(gh pr list:*)
  - Bash(gh pr create:*)
  - Bash(gh pr edit:*)
  - Bash(gh stack link:*)
  - Bash(gh extension list:*)
  - Bash(gh repo view:*)
  - Bash(git remote get-url:*)
  - Bash(git status:*)
  - Bash(git log:*)
  - Bash(git rev-parse:*)
  - Bash(git branch --show-current)
  - Bash(git fetch origin:*)
  - Bash(git rev-list --count:*)
  - Bash(git push origin:*)
  - Bash(git diff --name-only:*)
  - Bash(jq:*)
  - Bash(mkdir -p:*)
  - Bash(cat:*)
  - Read
  - Skill(fd-my-voice)
  - mcp__playwright__browser_navigate
  - mcp__playwright__browser_wait_for
  - mcp__playwright__browser_take_screenshot
  - mcp__playwright__browser_resize
  - mcp__playwright__browser_close
  - mcp__claude-in-chrome__tabs_context_mcp
  - mcp__claude-in-chrome__tabs_create_mcp
  - mcp__claude-in-chrome__navigate
  - mcp__claude-in-chrome__find
  - mcp__claude-in-chrome__read_page
  - mcp__claude-in-chrome__computer
  - mcp__claude-in-chrome__file_upload
  - mcp__claude-in-chrome__tabs_close_mcp
---

# fd-pr-open

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

Opens **one** MR/PR for the current branch and returns. This is the create stage of the `fd-deliver` pipeline; babysitting, merge and cleanup happen in `fd-pr-babysit` → `fd-pr-merge` → `fd-post-merge-cleanup`. Write **"PR"** on GitHub and **"MR"** on GitLab in everything you announce.

**Fully automatic**: stop to ask only when a required input can't be derived, or a risk gate trips (protected branch).

## Args (all optional)

- `--target <branch>` / `--base <branch>`: base branch for the new MR/PR. Default: the repo's default branch. For a **stacked** unit, `fd-deliver` passes the branch of the unit it depends on.
- `--task-slug <slug>`: the `fd-deliver` task this unit belongs to; Step 6 records the created PR number in its ledger's `units[]` entry. Omit when run standalone.
- `--no-review-ping`: skip the Step 7 review-request draft entirely.

## Config

> **Local overrides.** Values below are portable defaults. If `~/.agents/local/config.json` exists,
> its keys override or extend them (schema: `~/.agents/local/config.example.json`); any key absent
> there keeps the default. `config.json` is machine-local and never committed.

- `PROTECTED_BRANCHES`: `["main", "master", "stage-*"]` + `protected_branches_extra`. Entries are **glob patterns**: a bare name matches exactly, `*` matches any run of characters (`rc-*` covers every dated release candidate). A branch matching any entry is protected.
- `SCREENSHOT_WIDTH_PX`: `400` (reviewer-friendly default; ~640 for full-page/wide layouts)
- `SCREENSHOT_MARKER`: `<!-- pr:screenshots:start -->` … `<!-- pr:screenshots:end -->` (skill-owned, delimited region)
- `REVIEW_REQUEST_CHANNEL`: unset + `review_request_channel` — the Slack channel the Step 7 draft is addressed to. A project's own channel in `project_review_channels` (keyed like `project_context`) wins for that project's work.
- `REVIEW_REQUEST_HANDLE`: unset + `review_request_handle` — the group handle to @-mention there.

## Step 0: Platform + already-open guard

1. `git remote get-url origin` → contains `github.com` ⇒ `github`; contains `gitlab` ⇒ `gitlab`; else announce and stop.
2. `branch = git branch --show-current`. If `branch` matches `PROTECTED_BRANCHES` → announce and stop.
3. Already-open check:
   - **GitLab**: `glab mr list --source-branch <branch> --state opened --output json`.
   - **GitHub**: `gh pr list --head <branch> --state open --json number,url`.
   - Non-empty → announce `Found existing <platform> MR/PR for <branch> (<url>); nothing to open.` and return the existing number to the caller.

## Step 1: Target + preconditions

- Default branch: GitHub `gh repo view --json defaultBranchRef --jq .defaultBranchRef.name`; GitLab `glab api projects/<repo_id> --jq .default_branch`. Fallback `main`.
- `target` = `--target` if passed, else the default branch. `git fetch origin <target>`.
- **Clean tree**: `git status --porcelain` empty. Else stop: `Uncommitted changes on <branch> — commit them first.`
- **Has commits**: `git rev-list --count origin/<target>..HEAD` ≥ 1. Else stop: `<branch> has no commits ahead of <target>; nothing to open.`
- **Pushed**: `git push origin <branch>` (idempotent).

## Step 2: Title (concise — NO ticket prefix)

**Voice — write the title AND the Step 3 description in the user's voice.** Follow the `fd-my-voice` skill's ground truth (its `refs/principles.md`, `refs/examples-pr-descriptions.md`): plain, concise, first-person where natural, not robotic or "sophisticated." The template *structure* stays; the *prose within* sounds like them. This is editable PR metadata (kept current by `fd-pr-babysit`), not a message to a person, so there's no send-approval gate.

- One imperative line summarizing the diff (e.g. `Make onboarding progression resilient to storage failures`).

## Step 3: Description / template (reviewer-facing)

- Find the repo template: **GitLab** `.gitlab/merge_request_templates/*.md`; **GitHub** `pull_request_template.md` (any case) in `.github/`, the repo root or `docs/`, or `.github/PULL_REQUEST_TEMPLATE/*.md`. Multiple → pick by changed paths (`git diff --name-only origin/<target>..HEAD`): extension template under `apps/extension/`, http-client template for `libs/http-clients-*`, else the default.
- Fill sections from the diff, kept **reviewer-facing**:
  - **Reference the related ticket in the Summary (not the title)**, as a brief line (e.g. `Part of ABC-1001.`) when the change is part of one: detect its id (`[A-Z][A-Z0-9]+-\d+`, Jira and Linear alike) in the branch/commits or, when it isn't there, use one the caller (`fd-deliver`) knows.
  - **Open the summary with one or two plain sentences saying what the change is**, then short bullets only for what genuinely needs calling out separately. A stack of bold-lead bullets reads robotic: the lead is taxonomy, not information, and the reviewer never gets a sentence saying what the PR does. A bullet running to a dense paragraph is the same failure in another shape. The commonest way this goes wrong is explaining *each* sub-change's mechanism: a reviewer reads the diff for mechanism and the description for intent. Name what changed in one sentence; don't narrate the chain of cause for every part.
  - **State decisions; never solicit.** A description is no place to ask for a second opinion, flag what you're unsure about, or invite the reviewer to weigh in on an approach: the review itself is that conversation. State a genuine trade-off the reviewer should know about as a fact ("returning to a deep grid shows cached data until something invalidates it"), not a question, even where a repo template section *invites* uncertainty ("anything you'd like a closer look at?"). **And answer such a section with *few* things, usually one.** The bar is a decision a reviewer could reasonably have made differently, not an explanation of what the diff does: behaviour that follows obviously from the code, or that the summary already states, doesn't belong. Four or five bold-lead callouts means the bar has slipped to "anything notable", burying the item that needed scrutiny among restatements. The test that finds it: write down the choice you'd least like to defend; the real callout is routinely the one omitted while mechanism fills the section.
  - **"Testing" / "Test plan" tells a reviewer how to verify the change, and stays short.** Up to three parts, in this order, each only when it applies. Together they should take a reviewer about a minute; a section running past a screen has turned into a report:
    1. **Numbered steps a reviewer can run** (e.g. "open the side panel, switch agents, confirm the card renders"), each saying what to do and what they should see. Run each yourself, as written, before publishing it: a step nobody ran can be wrong, and running it is how a gap the tests missed turns up. Never what *you* did to validate ("added unit tests", "wrote a story", "ran e2e"). **This wins over a repo template that prescribes a different shape** for the section (a claim/evidence table, an assertion/proof pair): keep the repo's heading, fill it with reviewer steps. Nothing to check manually → say so briefly.
    2. **What the new or changed tests protect, only when the repo's template asks for it**: one line per test file or group, naming the behavior it guards (`retry.test.ts`: "a retried save doesn't create a duplicate"), not every case it asserts. No template prompt → leave the tests out: the diff shows them.
    3. **The local run**, where the description reports what was verified (some repos require it): two or three sentences on what ran, against what, what you saw and what stayed unverified, not a log of each attempt. When it genuinely can't run locally, the reason instead. A setup gap (missing secrets, stale dependencies, an expired login) is not a reason: set it up, or ask the user for the one step only they can take, before opening or merging. If it could run locally and hasn't, say so in the report too: the PR isn't merge-ready until it runs (`fd-pr-merge` checks).
  - Leave checklist boxes unchecked. Separately, when the change can only be verified by exercising
    the running app against real data, opt into the repo's staging-verification flag by its own
    mechanism (usually a label, not a template checkbox; see local config), set
    `needs_staging_verification: true` on the ledger unit, and say so in the report: it creates a
    human obligation with a deadline. Reviewer test-plan steps alone aren't the trigger; the bar is
    that a regression would be invisible to CI and unit tests.
  - **Drop a template section this diff can't fill**, e.g. `## Changeset` when the change touches no versioned package (check the repo's layout for which paths those are; don't assume `libs/**`). **When the repo's own instructions say to always follow the template, keep every section instead and write one line saying why it's empty**: a missing heading reads as not having followed the template, which is what gets asked about in review. A section whose own text is conditional ("if X was created, paste it here") is satisfied by **omitting** it when X doesn't exist: don't keep the heading to write "n/a", and never fill it with a substitute because the slot is there.
  - Don't cite Figma nodes, design-source names, or sibling implementations ("mirrors X.tsx"); describe behavior so each line stands alone.
  - **Describe the change as it stands in the final diff — what it does and why — not how it got there.** Out: file-by-file maps, function lists, code-level references, "changed from X to Y" for decisions internal to *this* PR, alternatives you weighed, and corrections to the ticket's premise. **The test that catches the rest: a sentence you wrote to convince *yourself* is the one to cut.** Every such drift starts as real reasoning (the fixture you built to see the bug, the proof you needed before trusting the code, the framing of a decision you changed mid-task): necessary context while you write, noise to someone meeting the diff once. Audit **every** section this way, not just the one inviting caveats. Explain a decision only when a reader can't get it from the code and its comments; a rejected alternative the repo asks you to name is one clause. Describing the prior behavior of already-shipped code this PR *fixes* is fine.
  - **Reference other PRs as full URLs, never bare `#123`.** For a stacked GitHub unit that Step 6 can link into a native stack (`github/gh-stack` installed), skip the stack list: GitHub shows the chain above the PR, so a hand-written one only repeats it. Otherwise fold the stack into whichever template section already carries context or the ticket reference, never its own section and never above the summary: an ordered list in merge order, one line per PR as `<short title> — <full URL>`, the current one bolded and marked `**← this PR**`.
- No template → write a short reviewer-facing description (what + why, a few lines). Same rules.

## Step 4: UI screenshots (when snapshottable UI changed)

Give reviewers Storybook screenshots. **Capture at create time (interactive — permission prompts are fine).**

**Gate — only run when all hold:** changed component files (`*.tsx`/`*.jsx`/`*.vue`/`*.svelte` in the diff that are NOT `*.stories.*`/`*.spec.*`/`*.test.*`); at least one with a co-located story (`Foo.tsx` → `Foo.stories.tsx`), scope = the stories of those changed components only; Playwright MCP available. Gate fails → skip silently and open without them (one-line note if Playwright was the blocker).

Gate passes → Read `refs/storybook-screenshots.md` and follow it. Delivery differs by platform:
- **GitHub** (upload through the browser): `gh` can't attach an image to a PR body: its only upload command, `gh release upload`, is for release assets, and the REST API advertises no attachment endpoint, because the web UI posts to a private session-authenticated one. So drive the real UI: capture in-scope stories into the session scratchpad with descriptive filenames (`file_upload` only reads files the session can read, and rejects `~/Desktop`), create the PR, then open its description editor in Chrome and attach them with `file_upload`, which yields proper `user-attachments` URLs. No Chrome automation this run → copy the files to `~/Desktop/pr-screenshots-<branch>/`, tell the user the folder path and **arm a `Monitor` polling the PR body every 60s that emits when the `<img>` count rises** (`gh pr view <n> --json body --jq .body | grep -c '<img'`); on that event fold the new images in unasked, stop the monitor once every captured file is accounted for, and tell the user it's armed so they know not to prompt.
  - **Layout:** screenshots live in the `## Screenshots` section, never above `## Summary`: a reviewer should read what the change is before seeing pictures of it. Group by state, one labelled light/dark table each, with a short line saying when that state shows. Strip `width`/`height` off dropped uploads so they scale to their cell.
- **GitLab** (auto-embed): upload each via the uploads API and embed a `SCREENSHOT_MARKER`-wrapped, reviewer-sized `## Screenshots` block into the Step-3 description before creating.

Any capture step fails → don't block; create without screenshots and note it in one line.

## Step 5: Draft vs ready

- **Ready** by default, stacked or not. A stack exists so its small PRs get reviewed side by side, and reviewers and review bots pass over drafts. Merge order is `fd-pr-merge`'s job: it won't merge a PR into another PR's branch.
- **Draft** only when the PR isn't ready for review: its diff still carries changes that aren't its own (a merge of someone else's open PR, say), or its design hangs on a question still open on the PR below. Say why in the report, and mark it ready (`gh pr ready` / `glab mr update --ready`) once that's settled.

## Step 6: Create

- **GitLab**: `glab mr create --source-branch <branch> --target-branch <target> --title "<title>" --description "<desc>" [--draft] --yes`
- **GitHub**: `gh pr create --base <target> --head <branch> --title "<title>" --body "<desc>" [--draft]`
- `--draft` only when Step 5 says draft.
- Announce: `✅ Opened <web_url> (<draft|ready>, → <target>).`
- **Link a stacked GitHub PR into a native stack.** When its base is another open PR's branch, run `gh stack link <base PR number> <new PR number>` (bottom to top) right after creating it; it adds the PR to the base PR's stack, or creates one when the base isn't in a stack, and never removes a PR. Skip it when the base PR is itself based on a branch other than the default (stacked on someone else's PR): creating the stack moves the bottom PR onto the default branch, so its diff suddenly carries that other PR's changes; use Step 3's stack list instead. Don't pass `--open`: it marks every PR in the stack ready, drafts included. It needs GitHub's `gh-stack` extension (`gh extension list` shows `github/gh-stack`); don't install it. Without it, or when the link fails, add Step 3's stack list with `gh pr edit` and say so in the report.
- If `--task-slug` was passed, record the PR on its unit in the task ledger (`~/.agents/local/state/tasks/<repo-dashes>-<slug>.json`): `../fd-deliver/ledger.py unit <ledger> <branch> open --pr <number>`, from this skill's folder. When it says no unit has that branch (a task begun before units recorded theirs), name the unit by its id instead and add `--branch <branch>`.
- **Automated-approval opt-in.** When the repo configures one (local config `auto_approval`) and the diff meets its `opt_in_criterion`, add the label once the MR/PR exists and say so in the report. Applying it only *requests* a review, so it needs no gate: the bot triages risk itself and declines what it doesn't like.

## Step 7: Request review

Only for a **ready** PR, stacked or not; a draft gets its request when it's marked ready. Unless `--no-review-ping`:

- **Ask on the PR, not in Slack**, where local config sets `review_request_mechanism` to `github-reviewers`. A Slack ping as well just splits the thread.
- **Propose reviewers; don't pick them, and don't block on it**: the PR already exists, so nothing waits on this. Name two or three candidates, each with a one-line reason, drawn from a CODEOWNERS rule matching the changed paths, recent authorship in those paths (`git log --since`), and whoever reviewed the closest recent PR. Surface them with the open announcement and let the caller carry on to `fd-pr-babysit`. The user confirms, substitutes, or says no one — **"no one" is a normal answer** and ends the step. No standing list: a default puts the same names on every PR regardless of what it touches.
- **When the user answers**, add them with `gh pr edit <n> --add-reviewer <each>` (GitLab: `glab mr update <n> --reviewer <each>`), a team as `<org>/<team>`, and report who was added.
- **Slack only when no mechanism is configured, or the user asks for one.** Invoke `Skill(fd-my-voice)` to **draft** a Slack review-request following the review-request template in `AGENTS.md` rule 8 (`PR to …` on GitHub), addressed to `REVIEW_REQUEST_CHANNEL` and opening with `REVIEW_REQUEST_HANDLE`. **Prefer that group handle over naming individuals**: it reaches whoever is free, which is how a claim-by-reaction channel works. With no handle configured, use whoever the user names (an arg or in-conversation), else leave a clear `@<reviewer>` placeholder for them to fill.
- **Announce a stack as a stack**: say so in the first line, then one line per PR in merge order giving what that PR alone handles, its full URL, and a marker on any that are draft — a reviewer has to know which to pick up first.
- **Generate it, don't send it.** Present the draft for the user to send themselves; send it yourself only if they *explicitly* tell you to this run.
- Autonomous (`fd-deliver`) run: surface the draft alongside the open announcement (`✅ Opened <web_url> (ready). Review-request draft ready for you to send.`) and let `fd-pr-babysit` proceed — don't wait on it.

Then, after Step 8, **return to the caller**; don't loop or babysit. `fd-deliver` (or the user) hands off to `fd-pr-babysit` next.

## Step 8: Capture learnings (self-educate)
Once the PR is open, ask whether anything about how this ran warrants a durable edit. Usually nothing does: say so in a line, and never invent one. When something does, route and apply it as `../fd-deliver/refs/self-educate.md` says. Then log the run as `../fd-usage-insights/refs/run-log.md` says, whether or not there was anything to capture.

What recurs at this stage: a template section filled or dropped wrongly; a title or summary convention the user corrected; where a repo actually keeps its template, or which one it picks for a given path.

## Hard constraints

- Never open from a `PROTECTED_BRANCHES` branch. Never auto-commit uncommitted work — stop and ask.
- GitHub screenshots go through the PR's own description editor (Step 4), or the user drops them in; never push an assets branch or embed raw-URL images in a GitHub PR body.
- Reviewers are **proposed and confirmed**, never added from a standing list. A Slack review-request is **generated, not sent**: the user sends it, unless they explicitly tell you to this run.
- Follow the repo `CLAUDE.md` and the user's feedback memories (ticket-in-summary-not-title, changeset conventions, reviewer-facing testing section) rather than re-deriving them.
