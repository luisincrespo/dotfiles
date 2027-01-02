# Grok Build

Cursor's name since Nov 30, 2026. It's two programs, which read different files:

- **the terminal**, `grok`, which the `cursor-agent` command can update itself into;
- **the app**, which was Cursor's and keeps its files in `~/.cursor`.

The terminal's facts below were checked on `grok` 1.0.122 with a stand-in model, and against the
manual it puts in `~/.grok/docs`. The app's come from its docs as searched on Dec 10, 2026 and
Jan 1, 2027, not read in full. The ones marked *unconfirmed* are worth a look on first use.

```shell
cd ~/code/dotfiles/flight-deck
./tools/claude/install.sh   # assembles the skills and picks the rules file
./tools/agents/install.sh   # links them into ~/.agents/skills
```

| What | The terminal | The app |
|---|---|---|
| Skills | `~/.agents/skills/` and `~/.claude/skills/`, a skill in both listed once | The same two |
| Rules | `~/.claude/CLAUDE.md`, and a repo's own `AGENTS.md` | By hand: in Settings → Rules, add a User Rule: *At the start of every task, read `~/.claude/CLAUDE.md` and follow it: it holds my standing rules.* A repo's own `AGENTS.md` loads natively |
| Freeze hook | Claude Code's, from `~/.claude/settings.json` | By hand, in `~/.cursor/hooks.json` (below) |

`grok inspect` lists every rule, skill and hook the terminal picks up in a folder. Both read
`~/.claude/skills` too, so they also list the skills that only Claude Code can run.

## The freeze hook

**In the terminal** there's nothing to add. It runs your hooks only in a folder you trust, which it
asks about when it opens (`/hooks-trust` later), or in `grok -p`: in a folder you said no to, a
freeze doesn't hold. Turning off `hooks` under `[compat.claude]` in `~/.grok/config.toml` turns off
this one. On a model that runs with Cursor's tools (`agent_type = "cursor"`), Grok doesn't tell a hook
which folder a command runs in, so during any freeze the guard also holds a merge whose call doesn't
name its folder (`working_directory`), and says to name it.

**In the app**, add this to `~/.cursor/hooks.json`:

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

The app gives a hook the folder a call names, or none, so there too a merge whose call doesn't name
its folder is held during any freeze. The app's docs say it reads `~/.claude/settings.json`'s hooks
as well, unless you turn off Third-Party Imports: that Claude Code's `Bash` matches its shell tool is
*unconfirmed*, so keep this one. The terminal lists this entry as one it doesn't run, which is right:
it has the other. This entry was checked in the terminal, with `[features] cursor_hook_entries` on;
in the app itself it's *unconfirmed*.

In both, a hook that fails any other way lets the command run, so `fd-pr-merge` and
`fd-pr-babysit`'s own checks stay the freeze's main line.

## What it lacks (`skills/fd-refs/harness.md` has each fallback)

- **Starting a session**: `grok -p "<prompt>" --always-approve` runs one to its end, without a
  screen.
- **Wakeups**: the terminal has `/loop`, but each firing is a subagent that can't see the
  conversation. A background command does wake the session when it exits, in the same conversation
  (`run_terminal_command` with `block_until_ms: 0`; tried on 1.0.122, where an idle session started a
  turn as a `sleep` ended, without asking to run it), so a skill that paces itself runs a `sleep`
  until its next check. Its `monitor` tool wakes it too. All of it ends with the window, and a command
  after 10 hours. The app has none locally; its automations run cloud agents on a schedule or an event.
- **Listing and messaging sessions**: `grok sessions list --all` lists them, and `grok dashboard`
  shows and answers them on a board of its own, which `flight-deck start` opens. `start` also carries
  a session on from here in another harness, or from another one here, as `sessions.py` does it:
  Grok says which sessions are open in a window (`~/.grok/active_sessions.json`), but not which are at
  work, and stops none from outside, so closing the old one is yours. Nothing wires them into Flight
  Control yet, nor the cloud agents, which need an API key (`GET /v0/agents`,
  `POST /v0/agents/{id}/followup`).
- **What its sessions cost**: `fd-usage-insights` doesn't read them.

## Cloud agents

"Sync Skills for Cloud Agents" (the app's Settings → Agents) copies `~/.cursor/skills` only: not
`~/.agents/skills`. To send the skills to cloud agents, link each one there too, `ln -s
~/.agents/skills/<name> ~/.cursor/skills/`, and check one shows up in a cloud agent, since whether
the sync follows links is *unconfirmed*. Automations read only the repo's `.cursor/skills`.

Secrets come from the Secrets tab as environment variables. Set `AGENTS_STATE` there for
`skills/fd-shared-state`, with a credential scoped to the store alone.
