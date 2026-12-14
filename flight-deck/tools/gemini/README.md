# Gemini CLI

Gemini CLI reads Agent Skills natively, and `AGENTS.md` once told to. Facts below were checked
against the gemini-cli source (v0.75 nightly) on Dec 10, 2026; the ones marked *unconfirmed*
weren't.

## Setup

Run `gemini` once, so `~/.gemini` exists, then:

```shell
cd ~/code/dotfiles/flight-deck
./tools/claude/install.sh   # assembles the skills and picks the rules file
./tools/agents/install.sh   # links them where Gemini looks, and merges its settings
```

| What | Where Gemini reads it |
|---|---|
| Skills | `~/.agents/skills/<name>`, one level deep. Gemini asks the user's consent the first time a skill activates |
| Rules | `~/.gemini/AGENTS.md`, a link to the rules file, loaded because `context.fileName` names `AGENTS.md` |
| Freeze hook | `hooks.BeforeTool` on `run_shell_command`, calling the guard with `--dialect gemini` |

The last two are merged into `~/.gemini/settings.json` from [`settings.stable.json`](./settings.stable.json),
key by key, as Claude Code's settings are. `--uninstall` removes the links but leaves those keys.

*Unconfirmed*: that Gemini follows a symlinked skill folder (`gemini skills link` suggests it
does), and that a hook command runs through a shell, which the `[ ! -e … ] ||` guard needs. A
LaunchDarkly tool isn't hooked: under a rollout hold, only the skills hold it.

## What it lacks (`skills/fd-deliver/refs/harness.md` has each fallback)

- **Starting a session**: `gemini -p "<prompt>"` runs one headless; `gemini -r latest` resumes.
- **Wakeups, monitors, scheduling, messaging**: none. Each watch runs one cycle per turn, and roles'
  inboxes and the user carry messages.

There's no cloud version, so `fd-shared-state` matters only between machines.
