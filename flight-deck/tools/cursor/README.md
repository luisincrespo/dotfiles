# Cursor

Cursor reads Agent Skills natively and a repo's `AGENTS.md`, but has no user-level rules file.
Facts below come from Cursor's docs as searched on Dec 10, 2026, not read in full; the ones marked
*unconfirmed* are worth a look on first use. Cursor was renamed Grok Build around Nov 30, 2026:
check the paths below still hold.

## Local (the app and the `agent` CLI)

```shell
cd ~/code/dotfiles/flight-deck
./tools/claude/install.sh   # assembles the skills and picks the rules file
./tools/agents/install.sh   # links them into ~/.agents/skills
```

| What | How Cursor gets it |
|---|---|
| Skills | `~/.agents/skills/` and, for compatibility, `~/.claude/skills/`: both hold the same skills, so a skill listed twice is that |
| Rules | By hand: no user-level file exists. In Settings → Rules, add a User Rule: *At the start of every task, read `~/.claude/CLAUDE.md` and follow it: it holds my standing rules.* A repo's own `AGENTS.md` loads natively |
| Freeze hook | By hand, in `~/.cursor/hooks.json` (below) |

```json
{
  "version": 1,
  "hooks": {
    "beforeShellExecution": [
      { "command": "[ ! -e \"$HOME/.agents/local/state/merge-freeze.json\" ] || \"$HOME/.agents/skills/fd-merge-freeze/guard.py\" --dialect cursor" }
    ]
  }
}
```

The guard answers `{"permission": "deny"}` and exits 2, which Cursor reads as a denial on its own:
the message fields' names are *unconfirmed*, the exit code isn't. Any other failure lets the command
run, so `fd-pr-merge` and `fd-pr-babysit`'s own checks stay the freeze's main line.

## What it lacks (`skills/fd-deliver/refs/harness.md` has each fallback)

- **Starting a session**: `agent -p "<prompt>" --force` runs one headless (`--force` lets it write).
- **Wakeups and monitors**: none locally. Automations run cloud agents on a schedule or an event.
- **Listing and messaging sessions**: only cloud agents, through Cursor's API (`GET /v0/agents`,
  `POST /v0/agents/{id}/followup`), which needs an API key; nothing wires it in yet.

## Cloud agents

"Sync Skills for Cloud Agents" (Settings → Agents) copies `~/.cursor/skills` only: not
`~/.agents/skills`. To send the skills to cloud agents, link each one there too, `ln -s
~/.agents/skills/<name> ~/.cursor/skills/`, and check one shows up in a cloud agent, since whether
the sync follows links is *unconfirmed*. Automations read only the repo's `.cursor/skills`.

Secrets come from the Secrets tab as environment variables. Set `AGENTS_STATE` there for
`skills/fd-shared-state`, with a credential scoped to the store alone.
