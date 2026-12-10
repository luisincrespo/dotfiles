# ZSH

Personal interactive shell config for `zsh`: `ohmyzsh` plus the plugins below.

## Two things that bite on a fresh machine

Both are about *when* things load, not whether they're installed — and both fail quietly,
so they're worth knowing before you start rather than debugging after.

- **`brew shellenv` must run before `source $ZSH/oh-my-zsh.sh`.** The `autojump` and `pyenv`
  plugins probe for their binaries at load time and simply return if the Homebrew paths
  aren't on `$PATH` yet. No error — just a shell with no `j`.
- **`pyenv` needs its shims on `$PATH` for non-interactive shells too.** The plugin only
  covers interactive ones, so without this pyenv prints a `badly configured` warning on
  every shell and breaks in scripts.

The `~/.zprofile` and `~/.zshrc` below both handle this.

## Install

### 1. Homebrew

Follow the instructions [here](https://brew.sh/).

Run it in a **real terminal window**. The installer needs a TTY to prompt for `sudo`, so
anywhere that isn't one — a pipe, a CI step, Claude Code's `!` prefix — it aborts with
`Need sudo access on macOS`, which reads like a permissions problem but isn't. To run it
from somewhere without a TTY, prime the credential cache with `sudo -v` in a real terminal
first, then use `NONINTERACTIVE=1`.

### 2. ohmyzsh

Follow [these](https://github.com/ohmyzsh/ohmyzsh#basic-installation) instructions.

It replaces `~/.zshrc` with its own template and backs the old one up to
`~/.zshrc.pre-oh-my-zsh`; anything already in there has to be carried across by hand.
`--unattended` skips the confirmation prompt and the `chsh` call.

### 3. Plugin prerequisites

`autojump` and `pyenv` come from Homebrew:

```shell
brew update
brew install autojump pyenv
```

`nvm` does **not** — use the [official installer](https://github.com/nvm-sh/nvm#installing-and-updating):

```shell
PROFILE=/dev/null bash -c 'curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash'
nvm install --lts
```

Two reasons to skip `brew install nvm`. Homebrew's own caveat says upstream considers
managing nvm through it unsupported. And it loses either way against the plugin: the
plugin checks `~/.nvm` first and gives up when `~/.nvm/nvm.sh` isn't there, so the
Homebrew copy yields no `nvm` at all — while the Homebrew layout it *would* fall back to
puts `NVM_DIR` inside the Cellar, where `brew upgrade` takes every installed Node with it.

`PROFILE=/dev/null` stops the installer appending its own `NVM_DIR` block to `~/.zshrc`.
The plugin already does that; letting both do it sources `nvm.sh` twice on every shell.

### 4. `~/.zprofile`

Login-shell environment. Homebrew lives here so scripts and non-interactive shells get it,
and pyenv's shims go here for the reason above.

```shell
if [[ -x /opt/homebrew/bin/brew ]]; then
  eval "$(/opt/homebrew/bin/brew shellenv)"
fi

export PYENV_ROOT="$HOME/.pyenv"
if [[ -d "$PYENV_ROOT/bin" ]]; then
  export PATH="$PYENV_ROOT/bin:$PATH"
fi
if command -v pyenv >/dev/null 2>&1; then
  eval "$(pyenv init --path)"
fi
```

On Intel Macs Homebrew lives at `/usr/local` rather than `/opt/homebrew`.

### 5. `~/.zshrc`

Set the plugin list:

```shell
plugins=(git nvm npm yarn autojump pyenv)
```

and, **above** the `source $ZSH/oh-my-zsh.sh` line, repeat Homebrew as a fallback for
non-login interactive shells. The `command -v` guard keeps it from prepending `$PATH` a
second time when `~/.zprofile` already ran:

```shell
if [[ -x /opt/homebrew/bin/brew ]] && ! command -v brew >/dev/null 2>&1; then
  eval "$(/opt/homebrew/bin/brew shellenv)"
fi
```

and, anywhere in the file, make a bare `claude` open the agents dashboard even inside cmux. It
can't be a plain `claude()` here, because cmux replaces that with its own at the first prompt; a
one-shot `precmd` hook runs after cmux's and wraps it instead (the why is in
[`cmux/README.md`](../cmux/README.md)). It opens from `~/code`, or wherever your checkouts live,
once you've trusted that folder: sessions start where the dashboard opens, and Claude Code doesn't
save trust for your home folder, so a session started there can't restart itself:

```shell
autoload -Uz add-zsh-hook
_claude_default_to_agents() {
  add-zsh-hook -d precmd _claude_default_to_agents
  [[ "${functions[claude]-}" == *_claude_launch* ]] && return   # already wrapped
  if (( $+functions[claude] )); then
    functions[_claude_launch]=$functions[claude]
  else
    _claude_launch() { command claude "$@"; }
  fi
  claude() {
    if (( $# == 0 )); then (cd ~/code && _claude_launch agents); else _claude_launch "$@"; fi
  }
}
add-zsh-hook precmd _claude_default_to_agents
```

and an alias that restarts the background sessions waiting for you to restart them: those
launched in a folder Claude Code doesn't trust, which `claude respawn` refuses to restart from
inside the session (the `fd-respawn` skill has them wait for it):

```shell
alias claude-catchup='python3 -I ~/.claude/skills/fd-respawn/catchup.py'
```

and one that lists the background sessions by what their own records say: waiting on you,
working (and what will wake each one between turns), or done. The agents dashboard can file a
session waiting on its own background command as completed; this reads past that:

```shell
alias claude-status='python3 -I ~/.claude/skills/fd-respawn/status.py'
```

Nothing else is needed. The `autojump`, `pyenv` and `nvm` plugins all locate their own
installs, so none of the `source` lines from the various install caveats belong here.

## Verify

```shell
zsh -l -i -c 'command -v node; command -v pyenv; which j | head -1'
```

Expect a Node under `~/.nvm/versions/`, a `pyenv` shim, `j` defined as a function, and no
pyenv `badly configured` warning. Duplicate `$PATH` entries mean the `~/.zshrc` fallback
guard is missing:

```shell
zsh -l -i -c 'echo $PATH | tr ":" "\n" | sort | uniq -d'
```

## The plugins

- [git](https://github.com/ohmyzsh/ohmyzsh/tree/master/plugins/git)
- [nvm](https://github.com/ohmyzsh/ohmyzsh/tree/master/plugins/nvm)
- [npm](https://github.com/ohmyzsh/ohmyzsh/tree/master/plugins/npm)
- [yarn](https://github.com/ohmyzsh/ohmyzsh/tree/master/plugins/yarn)
- [autojump](https://github.com/ohmyzsh/ohmyzsh/tree/master/plugins/autojump)
- [pyenv](https://github.com/ohmyzsh/ohmyzsh/tree/master/plugins/pyenv)
