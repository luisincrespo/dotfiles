# Codex

Codex reads both halves natively: `AGENTS.md` for rules and Agent Skills for skills. Only the wiring
lives here. Facts below were checked against Codex's docs and source on Dec 10, 2026; the ones
marked *unconfirmed* weren't, and are worth a look on first use.

## Local CLI

```shell
cd ~/code/dotfiles/flight-deck
./tools/claude/install.sh   # assembles the skills and picks the rules file
./tools/agents/install.sh   # links them where Codex looks
```

| What | Where Codex reads it |
|---|---|
| Skills | `~/.agents/skills/<name>`, links to what the Claude installer assembled (Codex follows them) |
| Rules | `~/.codex/AGENTS.md`, a link to the same rules file; linked only once `~/.codex` exists |

Codex caps instructions at 32 KiB in all (`project_doc_max_bytes`); `AGENTS.md` is well under it,
but a work repo's own `AGENTS.md` counts toward the same cap.

### The fd-merge-freeze hook

Codex answers a `PreToolUse` hook in Claude Code's form, so the guard runs as it is. Add to
`~/.codex/hooks.json` (*unconfirmed*: the file mirrors Claude Code's `hooks` shape):

```json
{
  "hooks": {
    "PreToolUse": [
      { "hooks": [ { "type": "command",
        "command": "[ ! -e \"$HOME/.agents/local/state/merge-freeze.json\" ] || \"$HOME/.agents/skills/fd-merge-freeze/guard.py\" --dialect codex" } ] }
    ]
  }
}
```

Then trust it with `/hooks`: Codex runs a hook you added only once trusted, and pins the trust to
its contents, so trust it again after it changes. No matcher, since the shell tool's name in a hook
payload is *unconfirmed*: the guard ignores what isn't a shell command or a LaunchDarkly call.
Codex's docs say its `PreToolUse` doesn't intercept every shell call yet, so `fd-pr-merge` and
`fd-pr-babysit`'s own checks stay the freeze's main line, as everywhere.

### Its sessions

Codex runs its sessions in a local daemon (`codex app-server daemon`), which outlives the terminal
that started one. `sessions.py` lists them from it, with what each is doing, starts one there and
names it, and opens one with `codex resume <id>`, for `flight-deck control`. Without the daemon
running, the board shows no Codex session, and starting one starts the daemon. Checked on 0.177.4;
opening a session from the board, and that it keeps running after you leave it, are *unconfirmed*.

`flight-deck start` carries a session on from here in another harness, or from another one here. It
finds them in Codex's logs, whether or not the daemon runs. A copy that can only read writes the
brief (`codex exec --sandbox read-only fork --ephemeral <id>`), and Codex keeps none of it. Nothing
stops a Codex session from outside, so closing the old one is yours.

### What its sessions cost

`fd-usage-insights` reads the tokens each model used from the log Codex keeps of each session and
subagent, under `~/.codex/sessions/` (`archived_sessions/` once archived; `codex exec --ephemeral`
keeps none). The skill's `codex_logs.py` says how they differ between versions. That was checked on
logs that 0.136, 0.151, 0.163, 0.177.4 and 0.180 wrote with a stand-in model server in place of
OpenAI's: a `model_providers` entry in a scratch `CODEX_HOME`, whose `base_url` answers the
Responses API with made-up text and token counts. The same setup shows what a new version writes,
without an account.

### What it lacks (`skills/fd-refs/harness.md` has each fallback)

- **Starting a session**: `codex exec "<prompt>"` runs one headless; `codex exec resume` continues.
  Use it where a skill says `claude --bg`.
- **Wakeups and monitors**: none in the CLI. The Codex app's automations run a prompt on a
  schedule; otherwise each watch runs one cycle per turn. An Air Boss moved here runs what's due when
  `flight-deck start` starts it and when you ask it something.
- **Listing and messaging sessions** from inside a session: no tool for it. Roles' inboxes and the
  user carry messages.

## Cloud tasks

Codex cloud doesn't sync personal skills: only skills committed to the repo reach it. The
environment's setup script can install them, as on a machine:

```shell
git clone --depth 1 https://github.com/<you>/dotfiles ~/code/dotfiles
~/code/dotfiles/flight-deck/tools/claude/install.sh && ~/code/dotfiles/flight-deck/tools/agents/install.sh
```

The container is cached between tasks and rebuilt when the script, variables or secrets change.
Secrets reach only the setup script, never the agent, so a shared state backend
(`skills/fd-shared-state/SKILL.md`) can be pulled during setup but not pushed from a task, unless
the environment gives the agent its own credential. Set `AGENTS_STATE` as a plain variable.
