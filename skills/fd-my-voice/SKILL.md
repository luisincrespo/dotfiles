---
name: fd-my-voice
description: >-
  Draft outward-facing content in the user's own voice: Slack messages, PR/MR review comments and
  replies, and PR/MR titles and descriptions. Use whenever composing ANY outward-facing message on
  their behalf. Loads real past examples and learned tone principles so the first draft already
  sounds like them, always shows the draft for approval before anything is sent, and folds each
  round of their edits back in so it keeps improving.
---

# fd-my-voice — write the way the user writes

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

The user has a specific, consistent communication style, and reworks drafts that don't match it.
This skill exists so messages sound like them on the first pass, and so every correction makes the
next one better. It applies to:

- **Slack** — messages to teammates or channels (review requests, heads-ups, questions).
- **PR/MR** — review comments, replies to reviewers, and PR/MR titles/descriptions.

The skill's own folder is the base dir for the relative paths below.

**This skill is shared machinery; the voice itself is the personal layer.** `refs/principles.md`
and the `refs/examples-*.md` files describe one person's writing. Someone else using this setup
replaces them with their own: an empty or near-empty principles file is a fine start, since Step 4
builds it up from their corrections. Their own files go at the same paths in their private
companion repo, which `install.sh` links in place of these.

> **Standing rule — this skill's files are public-shaped.** `SKILL.md` and everything in `refs/`
> live in a portable dotfiles repo that travels between machines and employers. **Nothing
> identifying may be written into them, ever** — not a real person's name or handle, org, repo,
> product, internal host, channel, ticket id, or proprietary identifier. Anonymize as you write
> (see Step 4.3); never append raw and plan to clean it later. This applies even when the message
> you're capturing was itself perfectly fine to send.

## Step 1 — Load the ground truth (always, before drafting)

Read `refs/principles.md`, the distilled voice rules, whole. Then the examples for the genre you're
drafting:

- `refs/examples-slack.md` — real Slack messages, for a Slack draft.
- `refs/examples-pr-comments.md` — real PR/MR review comments and replies, for a comment or reply.
- `refs/examples-pr-descriptions.md` — real PR/MR titles and descriptions, for a title or
  description. It's short: read it whole.

**Read the Slack and comment files by entry, not whole.** List their headings (`grep -n '^## '`),
pick the entries whose heading matches this draft (the kind of message, who it's to, the
situation), usually three to eight, and read just those, each from its heading to the next. When no
heading fits, read the latest entries of that kind. Whole, the Slack file alone is over 40,000
words: reading it for one draft cost about 60,000 tokens and helped fill `fd-deliver` sessions within
minutes (Dec 3).

**The examples are the ground truth.** When the abstract rules and a real example disagree, imitate
the closest example.

The `examples-*.md` files live in a **private companion repo** and are overlaid at install time, so
they can simply be absent — a public-only or cloud install has `principles.md` and nothing else.
Work from the principles when that happens, and say once that you're drafting without the corpus so
the weaker draft isn't a surprise. Never invent an example to fill the gap.

## Step 2 — Draft in their voice

Write the message following the principles and the closest example(s). Match their tone, length, and
shape — keep it as short as it can be while still clear; don't pad.

## Step 3 — Approve before sending (never skip)

Show the draft and get **explicit approval** before posting or sending. Post only the approved text.

The approval gate is for **a message to a person** (Slack, a reply to a human reviewer). Content drafted in this voice that *isn't* a message to a person — a PR/MR **title or description**, a bounded **ack to a bot reviewer** — is an editable draft the caller posts without a separate approval step. (Draw title/description drafts from `examples-pr-descriptions.md`, comments/replies from `examples-pr-comments.md` — different genres.)

If the caller asks to **generate but not send** — e.g. a review-request ping the user will send themselves — draft it and hand it over; don't send. Send only when they explicitly say to.

A Slack draft the user will paste themselves goes in a fenced code block, as plain text: Markdown rendered in the terminal (a `[text](url)` link, bold) loses its formatting when pasted into Slack, so each link is its full URL, after the term it backs.

- **Slack:** never send unapproved. After approval, send via the native Slack sender/scheduler.
- **PR/MR:** post via `gh api` (GitHub) / `glab api` (GitLab). If the message is a reply addressing a
  reviewer's comment and they've approved the PR, resolve that thread after posting.

## Step 4 — Learn from every iteration (this is the point of the skill)

Whenever the user edits, rewrites, or rejects a draft — or gives tone feedback ("too formal", "less
robotic", "you don't say it like that") — capture it **before moving on**:

**In a copy that can't write these files** (one uploaded to a chat app, which carries a
`refs/chat-copy.md`), build the entry and any principle change exactly as below, anonymized first
(item 3), and save them where `refs/chat-copy.md` says. With no destination there, or when saving
fails, end your reply with them as one block the user can paste into a coding session, which
records it with this step.

1. Append a new entry to the **genre-matching** `refs/examples-*.md` (`examples-slack.md`, `examples-pr-comments.md`, or `examples-pr-descriptions.md`) **in the private companion repo**, never in this public one: they're real messages. The companion is the `dotfiles-private` checkout beside the public one (e.g. `~/code/dotfiles-private` next to `~/code/dotfiles`), or `$DOTFILES_PRIVATE`; write to its `skills/fd-my-voice/refs/<file>`. Before writing, check that `git -C <that dir> rev-parse --show-toplevel` names the companion, not the public repo: `principles.md` lives in the public checkout, and a session once created a fresh `examples-pr-comments.md` beside it there, one `git add` from publishing a real message. Create a missing file in the companion and re-run `tools/claude/install.sh` so it's linked in. With no companion repo at all, skip the example and keep only the principle (step 2), and say once that examples need one. Each entry has:
   - **A heading** naming the kind of message and its lesson ("Review request to one person,
     outside a review channel: ask them, warmly"): Step 1 picks entries by heading alone.
   - **Context** — one line on what the message was about.
   - **❌ draft** — the version that missed (verbatim), if there was one.
   - **✅ final** — their approved/edited wording (verbatim — this is the most valuable signal).
   - **What changed** — one line on the tone shift, so the lesson is explicit.
2. If it reveals a new or sharper rule, **apply the edit to the companion's `refs/principles.md` and say what you changed** (the line, new or changed), unless it's consequential (global rule 13); prefer refining an existing line over adding one. It's the personal layer, so it's yours to write; the public checkout's copy is a neutral default that only the Air Boss changes, and with no companion copy the rule goes to the Air Boss's inbox (`../fd-deliver/refs/self-educate.md`). The step-1 ✅ example append needs no approval — it's their own approved words.

3. **Anonymize as you write it — before it lands on disk.** These files live in a portable dotfiles
   repo that travels between machines and employers, so an entry must never carry confidential
   detail. While appending, replace:
   - **People** → placeholder first names and handles (`Sam`, `Jordan`, `@sam`), never real ones.
     Take them, group handles included, from the repo's `.githooks/placeholder-roster.txt`: the
     pre-commit hook refuses any name not on it (three coined ones were refused on Dec 3), and a
     new one is added there first.
   - **Org, repo, product and service names** → `acme-org/web-monorepo` and neutral stand-ins.
   - **Internal hosts, endpoints, scopes, channels** → `example.com` / `#website` style placeholders.
   - **Ticket ids** → `ABC-1234`.
   - **Proprietary identifiers** — table, column, function, codename — → plausible neutral
     equivalents (`syncAcmeLedgerId` → `syncLedgerId`, `acme_invoice_v2` → `invoice_record`).

   Keep **verbatim** everything that carries the voice: sentence shape, openers, hedges, punctuation,
   word choice, the ❌→✅ contrast. Those are the signal; the identifying nouns are not. If a lesson
   is unintelligible without the confidential specifics, state the lesson abstractly rather than
   quoting the message.

Keep the ✅ wording verbatim apart from that anonymization pass. Prune only true duplicates. Do this proactively, mid-session — the
moment they correct a message is exactly when the lesson is clearest.

**End-of-run reflection (even when they approve with no edits).** At send/approval, pause once: did
this exchange teach anything durable? A no-edit approval that nailed a *hard* tone is worth a ✅
example; a sharper rule earns a `principles.md` line. But if the message just reused a pattern the
corpus already covers well, add nothing — don't pad it. Their edits stay the richest signal (above);
this is the safety net for the runs where they approve as-is and there'd otherwise be no reflection.

Then log the run as `../fd-usage-insights/refs/run-log.md` says. Each correction they made to a draft
is a miss caught by the user.

## Notes

- Complements `fd-pr-review` (owns the review workflow) and the `fd-deliver` pipeline (MR/PR lifecycle): use `fd-my-voice`
  for the *wording* of any message those produce.
- This skill is the source of truth for the user's written voice; the `feedback_slack_message_style` memory
  is a lightweight pointer to it.
