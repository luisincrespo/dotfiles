# dotfiles

Personal interactive shell and AI tooling config. Each folder is its own thing, with a README of its
own for the details.

| Folder | What it is |
|---|---|
| [`flight-deck/`](./flight-deck/README.md) | Flight Deck: the skills, rules and `flight-deck` command that run agent sessions on Claude Code, Codex, Gemini CLI, Grok Build and Devin, and the leak guard on what this repo commits |
| [`zsh/`](./zsh/README.md) | The shell: `ohmyzsh`, its plugins and their prerequisites |
| [`cmux/`](./cmux/README.md) | The terminal, for the macOS banner it raises when an agent needs input |
| [`.github/`](./.github/workflows/check.yml) | CI: Flight Deck's checks and its leak audit, on every push |
| [`.githooks`](./flight-deck/.githooks/) | Flight Deck's leak guard, linked where git has always found it, so a branch from before the folder keeps its own hooks |
| [`.claude/`](./.claude/settings.json) | Claude Code's settings for sessions started at the top of this repo: background ones edit the checkout in place, as in Flight Deck's folder |

`zsh/` and `cmux/` are one person's shell and terminal, and nothing in Flight Deck reads them. What
can't be published lives in a private companion repo,
[`dotfiles-private`](https://github.com/luisincrespo/dotfiles-private), which Flight Deck reads from
beside this one.

## New machine

Roughly in order — each step has something later that depends on it.

1. **Xcode Command Line Tools** — `xcode-select --install`. Ships `git` and `curl`, and
   Homebrew won't install without them.
2. **SSH key** — `ssh-keygen -t ed25519`, add the public half to GitHub, confirm with
   `ssh -T git@github.com`.
3. **Clone this repo**, and the private companion beside it if you have access:

   ```shell
   git clone git@github.com:luisincrespo/dotfiles.git ~/code/dotfiles
   git clone git@github.com:luisincrespo/dotfiles-private.git ~/code/dotfiles-private
   ```

   The second is optional — it's found as a sibling, or wherever `DOTFILES_PRIVATE` points.

4. **Shell** — Homebrew, `ohmyzsh`, the plugins and their prerequisites:
   [`zsh/README.md`](./zsh/README.md). Do this before the Claude install, which needs
   `python3` to merge settings.
5. **Terminal** — cmux, so an agent waiting on you raises a macOS banner:
   [`cmux/README.md`](./cmux/README.md). The Claude install below sets the notification channel
   it relies on, and its `cmux hooks setup` runs once the other agents you use are installed.
6. **Git identity** — a fresh Mac has no `~/.gitconfig` at all, so nothing commits until:

   ```shell
   git config --global user.name  "<name>"
   git config --global user.email "<email>"
   git config --global pull.rebase false   # flight-deck/AGENTS.md rule 3: merge, don't rebase
   ```

7. **Forge CLIs** — `gh auth login`, plus `glab auth login` if the job uses GitLab. Both
   need a real terminal for the browser handshake.
8. **Flight Deck** — `~/code/dotfiles/flight-deck/bin/flight-deck start`. It installs the skills
   and rules for each harness it finds, puts `flight-deck` on your PATH, and ends with what's left
   for you: [`flight-deck/README.md`](./flight-deck/README.md).

Anything that prompts for `sudo` or opens a browser needs a TTY, so run it in a terminal
window rather than through a pipe or an agent's shell.

## A machine set up before `flight-deck/`

Its next `flight-deck start` pulls the move, then stops with `No such file or directory:
'…/dotfiles/bin/flight-deck'`. Run `~/code/dotfiles/flight-deck/bin/flight-deck start` once, which
relinks it and carries on: [`flight-deck/README.md`](./flight-deck/README.md), *Coming back*.
