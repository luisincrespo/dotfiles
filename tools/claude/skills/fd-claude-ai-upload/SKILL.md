---
name: fd-claude-ai-upload
description: >-
  Upload a copy of a local skill to claude.ai so regular Claude chats (web, desktop, mobile) can
  use it, or refresh a copy uploaded before. Packages the installed skill, private overlay
  included, as the archive claude.ai's skill upload takes, uploads it through Claude in Chrome once
  the user approves, and records the upload. Use for "upload fd-my-voice to claude.ai", "refresh the
  claude.ai copy", or when fd-maintain-dotfiles says an uploaded copy is behind. Claude Code only.
---

# fd-claude-ai-upload — a local skill, in claude.ai chats

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

A claude.ai chat can't read `~/.claude/skills`. It sees only the skills uploaded to the user's
account, and nothing but claude.ai's own UI can upload one, so a copy goes up by hand and stays
as it was until the next upload. Which skills have a copy, what each is called there and how stale
it may get are in local config `chat_skill_uploads["claude.ai"]`.

The skill's own folder is the base dir for the relative paths below. Under any harness but Claude
Code, say this skill drives Claude in Chrome from Claude Code, and stop.

## Step 1 — Build

`python3 package.py build <skill>`. It copies the installed skill, private files and all, under its
`upload_name` and short `description`, adds `refs/chat-copy.md` (what the copy is and where it saves
corrections), and writes the archive, a ZIP named `<upload_name>.skill`, under
`~/.agents/local/build/claude.ai/`, outside both repos. A
warning about uncommitted changes means the copy won't match the commit it records: land them
first (`fd-maintain-dotfiles`), then build again.

## Step 2 — Ask before uploading

The archive holds the private corpus, and uploading puts it in the user's claude.ai account. Every
upload needs their go-ahead: name the skill, the commits it's built from, and whether it replaces a
copy already there.

## Step 3 — Upload through Claude in Chrome

**Since Nov 25, Claude in Chrome refuses claude.ai's Settings, Customize and Plugins pages under any
permission setting, so the upload is the user's.** Open the copy's page for them (`open <url>`; a
first upload's is the upload page below), copy the archive to the surface's `handoff_folder` when
local config sets one (readable only by the user), reveal it there with `open -R <archive>`, else in
the build folder, give them the clicks the steps below describe, and wait for them to say the scan
passed. A copy in the handoff folder is theirs to delete after the upload.
The steps stay as the clicks to give, and as the route should the browser tools reach those pages
again.

1. The file-upload tool takes only files this session can read, and the build folder isn't one:
   copy the archive into the session's scratch folder (a background job's `$CLAUDE_JOB_DIR/tmp`), in a
   subfolder only the user can read, and delete that copy once the upload is done.
2. **First upload:** open `https://claude.ai/customize/skills/new/upload` (Customize › Skills,
   + Add, Upload skill) and attach the copy to the page's hidden file input with the file-upload
   tool. Never click the drop zone: it opens the system file picker, which the browser tools
   can't reach. Check the preview's name and description, then Upload.
3. **A refresh:** open the copy's own page, `https://claude.ai/customize/skills/yours/id/<skill_id>`,
   with the `skill_id` its entry in `~/.agents/local/state/chat-uploads.json` records (the
   `skill_…` id in the page's URL; record it there after a first upload), else from the skills list
   (Yours). Its ⋯ › Upload new version (Replace until Dec 9) keeps the same skill, instead of
   removing it and uploading again; the ⋯ on the list row doesn't have it, and is the one people
   find first. Its file picker greys out `.zip` and takes the build's `.skill`. The previous
   version stays in use until the new one's scan passes. A "Caution" from an earlier scan ("may
   send your files or messages to an outside service", for a skill that drafts messages) doesn't
   block use. It refuses an archive under another name ("Skill name mismatch"), so a changed
   `upload_name` goes through ⋯ › Rename first, which keeps the same skill, then Upload new
   version.
4. A security scan runs before the copy can be used, and the list shows it as "In review" meanwhile;
   the page says a minute or two, but scans have taken seven to ten minutes. Don't hold the session
   on it: check back later (`fd-maintain-dotfiles`' next round will do). Once it passes, check it's
   turned on and listed only under Yours ("by you"), with "Publish to org" still on offer, which
   means it isn't published. A passed scan also brings a "Share" button, for sharing with named
   people. Never press either: the copy holds the private corpus.

When one step fails two or three times, stop driving the browser: `open` the skills page, reveal
the archive with `open -R <archive>`, tell the user the clicks, and wait for them to say it's done.

## Step 4 — Record it

`python3 package.py mark-uploaded <skill>` once the scan has passed, so staleness is measured from
it. Never before: a failed upload recorded as done hides a stale copy. To tell it has passed
without the page, look at the copy Claude Code syncs down under
`~/.claude/skills/synced/*/<upload_name>/`: a live version syncs there within minutes, so a line
only the new build has (a rule added since the last upload) shows the scan passed.

## Self-educate

The page is the fragile part. When a step behaved differently from what's written here (a path, a
button, whether a copy can be replaced in place, a limit the upload enforced, a folder the chat
couldn't read), fix the step, or `package.py` when it's the archive that has to change, and say what
changed. Then log the run as the `fd-usage-insights` skill's `refs/run-log.md` says.
