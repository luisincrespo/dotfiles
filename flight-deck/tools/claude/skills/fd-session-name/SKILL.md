---
name: fd-session-name
description: >-
  Set the display name of this Claude Code background session, the name the agents dashboard
  lists, from inside the session. Keeps a name the user gave it unless told to replace it. Use for
  "name this session X", "rename this session", or when a skill says to name the session. Claude
  Code background sessions only.
---

# fd-session-name — name this background session

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

Run `python3 -I <skill folder>/name.py <name>`, where the skill folder is this file's folder. It
normalizes the name to kebab case and prints one `SESSION NAME:` line saying what it did. Add
`--force` only when the user asked to replace a name they set themselves.

Outside a Claude Code background session the script does nothing and says so; in an interactive
session, the user names it with `/rename <name>`. Under any other harness, say this skill only
applies to Claude Code, and stop.

The name lives in a record Claude Code doesn't document, so the dashboard can stop showing it after
an update. When the printed line says it was set but the dashboard shows the old name, fix
`name.py`, the one place that writes it. The pins (`~/.claude/jobs/pins.json`) are the same kind of
record: `pin.py` is the one place that writes them, pinning a role's session when it takes the role
(`fd-own` Step 0) and carrying a session's pin to the one that replaces it (`fd-own` Step 6,
`flight-deck catch-up`).
