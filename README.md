# dotfiles

Personal interactive shell and AI tooling config.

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
   git config --global pull.rebase false   # CLAUDE.md rule 10 — default to merge, not rebase
   ```

7. **Forge CLIs** — `gh auth login`, plus `glab auth login` if the job uses GitLab. Both
   need a real terminal for the browser handshake.
8. **The flight deck** — `~/code/dotfiles/bin/flight-deck start`. It installs the skills and rules
   for each harness it finds (Claude Code, Codex, Gemini CLI, Cursor), puts `flight-deck` on your
   PATH, and ends with what's left for you, the leak guard's denylist first. Each harness's README
   under `tools/` covers its hook and what it lacks; Claude Code's plugins are in
   [`tools/claude/README.md`](./tools/claude/README.md). Devin needs no step.

Anything that prompts for `sudo` or opens a browser needs a TTY, so run it in a terminal
window rather than through a pipe or an agent's shell.

## Coming back

`flight-deck start` is also the command for every time after: a pull, a reboot, a week away. It
pulls this repo and the private companion, pulls the shared state, catches this machine up with any
breaking change it pulled, re-runs the installers, resumes the standing roles that ran here before,
and lists what drifted. `flight-deck status` shows the same without changing anything, and
`flight-deck tasks` lists the open `fd-deliver` tasks, with who holds each and how to resume it.

`flight-deck sync` goes the other way: after you push or pull a change, it re-runs the installers
and refreshes Devin's copy, then names what can't catch up on its own: running sessions on an old
copy of what changed, and copies in a chat app that are behind their skill. `maintain-dotfiles`,
which lands changes to this repo pair, runs it every time.

**Breaking changes catch themselves up.** When a change upstream would break what lives outside
this repo (a skill renamed, a file the personal layer overrides moved, a config key renamed), it
comes with a migration in [`migrations/`](./migrations/README.md). `start` runs each one this
machine hasn't, once: it renames and moves what's yours to match (your companion's files, your
config and project skills, hook configs and shell aliases that name the skills), backs up what isn't
in git and commits what is, then says what's left that it can't do, such as restarting sessions
that still know the old names. `flight-deck changes` lists them all and which have run here;
`flight-deck migrate --dry-run` shows what one would change. The installer won't run while one is
pending.

Drift is what the split can't prevent on its own. The split keeps your layer out of the way of
the platform's (*Make it yours*, below), so a `git pull` here has nothing to merge. It holds as
long as your edits land in your layer. Four ways they don't, each of which `flight-deck reconcile`
names with its fix:

- **An edit in this checkout.** Skills are linked from here, so a skill editing itself, or you
  editing a taste file you haven't overridden yet, changes this repo. `start` won't pull over such a
  file; `flight-deck adopt <path>` moves it into your companion and restores the platform's: a
  taste file as your own copy, an edit to a skill as an addition in that skill's `refs/yours.md`.
- **An override upstream has moved past.** A companion file shadows every later change to the file
  it replaces. You're told how many upstream commits you're missing, and how to read them.
- **A setting upstream added.** Your `config.json` is never overwritten, so a new key is reported
  once, and its default applies until you set it.
- **A rule the skills cite.** A companion `AGENTS.md` replaces the rules whole, and must keep the
  numbered rules the skills cite. `AGENTS.yours.md` adds to them instead, and can't drop one.

## Layout

Split by **what a thing is**, not by which tool reads it. The content at the top is portable; the
adapters under `tools/` are the only vendor-specific parts.

That holds for skills too. A skill belongs in `skills/` when what it does makes sense in any
harness, even if it uses a Claude Code tool where one exists; most fall back gracefully elsewhere.
It belongs in `tools/claude/skills/` when its whole purpose is a Claude Code mechanism, so another
harness has nothing to fall back to: `fd-respawn`, which restarts a Claude Code background session,
is the first.

A skill that only makes sense on one project, because it names that employer's buckets, paths or
tickets, belongs in neither repo: this one publishes, and the private one's leak guard blocks
employer terms by design. It lives in `~/.agents/local/skills/<project>/<skill>/`, machine-local
like the rest of `~/.agents/local/`, and `install.sh` links it in beside the others. Nobody plans
these up front. One appears when a procedure on a project recurs and a session turns it into a
skill rather than walking through it again (the self-educate rule in `AGENTS.md`).

Skills share text the way code shares a module. A checklist two skills apply lives once, in the
folder of the skill that owns it, and the other reads it from there. `skills/fd-self-review/passes/`
holds every check `fd-self-review` and `fd-pr-review` both run, from cost to the second-model
review: each file says what the check looks for and when it applies, and each skill decides what a
finding becomes, a fix in one and a drafted comment in the other. A pass loads only when it runs.
Pointing at a sibling's step also works for a rule, but loads that whole skill to read one
paragraph. Don't give shared files a folder of their own under `skills/`, because `install.sh`
links every directory there as a skill.

| Path | | |
|---|---|---|
| `AGENTS.md` | the rules | **portable** — the cross-tool standard for agent instructions |
| `skills/` | the skills | **portable** — `SKILL.md` is the Agent Skills format, read by Claude Code, Codex, Gemini CLI, Cursor, Devin, Copilot and Windsurf |
| `bin/flight-deck` | the command | set up, update and resume the deck, on any harness; catches up with breaking changes; reports drift |
| `bin/check` | the checks | every test, and the structure skills rely on (names, references, the scripts they run); run before each push and by CI |
| `migrations/` | catch-up | one per breaking change: what it does to each machine's own files, once |
| `tools/claude/` | adapter | installer, settings, machine-local schemas, and the skills only Claude Code can run |
| `tools/agents/` | adapter | links the assembled skills into `~/.agents/skills/`, read by Codex, Gemini CLI and Cursor, and the rules where those look |
| `tools/codex/`, `tools/gemini/`, `tools/cursor/` | adapter | each harness's hook, rules and cloud notes; Gemini's settings |
| `tools/devin/` | adapter | plugin packaging, config |
| `.devin-plugin/` | adapter | plugin manifest — must sit at the repo root, not under `tools/` |
| `.githooks/` | repo hygiene | leak guard; vendor-neutral |
| `zsh/` | shell | nothing to do with agents |
| `cmux/` | terminal | setup only; the notification setting it needs is in `tools/claude/` |

Anything that can't be published lives in a private companion repo,
[`dotfiles-private`](https://github.com/luisincrespo/dotfiles-private), which mirrors this layout.
`install.sh` overlays the two into `~/.claude` at install time — a skill in both trees is assembled
file-by-file. Neither checkout ever holds the other's files, so publishing this repo can't leak the
private half by accident. Without it, everything still installs; only `fd-my-voice` runs thinner.

Adding a tool means adding one directory under `tools/` that points it at `AGENTS.md` and `skills/`.
Nothing in either needs to change. The skills name Claude Code's tools, the harness they were first
written for, but each stands for a capability:
[`skills/fd-deliver/refs/harness.md`](./skills/fd-deliver/refs/harness.md) says which, and what a
skill does on a harness without it.

Three of those placements aren't preferences. A Devin plugin's always-on rule must be an
`AGENTS.md` at the plugin root, its manifest must be at `.devin-plugin/plugin.json`, and its skills
path can't traverse `..` — so the root-level layout is forced, and it happens to be the neutral
standard anyway.

## The flight deck

The skills and config here, and the sessions launching from them, make up **the flight deck**. Most
of those sessions are sorties: a task launches, and lands when its work merges (`fd-deliver`,
`fd-pr-review`). Some are deck crews, each holding a standing role on a project, such as its rollout
or its tracking, with a lead for the project as a whole (`fd-own`). One role sits above the
projects: the **Air Boss**, which keeps the deck itself ready, landing the skill changes sessions
make and trimming the skills that grow (`fd-maintain`), and takes what no project owns or every
session must hear, such as a hold on launches (a merge freeze).

It runs on any harness that reads `AGENTS.md` and Agent Skills (Claude Code, Codex, Gemini CLI,
Cursor, Devin), locally or in the cloud. A harness with fewer features flies it by hand in places:
one cycle per turn where there are no wakeups, a role's inbox where sessions can't message each
other. Its state is files on one machine, so it reaches another machine or a cloud session only
through a backend you choose with `fd-shared-state`, weighed for who can read and write it. With
one, a task started anywhere resumes from any session that reaches it, and one session at a time
holds it.

The flight deck isn't a project: no tracker holds its tickets, and nothing that works over projects
sees the Air Boss. It's optional, too. Every skill runs without an Air Boss, which only does on one
schedule what you'd otherwise run by hand. What the skills leave to you stays yours: setting or
lifting a freeze, a skill change consequential enough to need your OK, anything sent or published.

## Make it yours

This setup is opinionated on purpose, and built to be shared, as a platform: you run it, and you
make it yours without changing it. The skills, the review passes and the guidelines in them are the
**shared machinery**: they hold up for anyone, opinions included. A small set of files hold one
person's taste instead, the **personal layer**, and the machinery reads them. The ones in this repo
are Luis's, kept here as working defaults.

| Personal-layer file | What it holds |
|---|---|
| `AGENTS.md` | The rules every session loads: workflow, git and PR conventions, code style, how much the agent does without asking. The skills cite some rules by number, so a copy keeps those numbers: `flight-deck reconcile` names any it drops |
| `skills/fd-my-voice/refs/principles.md` | How you write. `fd-my-voice` drafts PR descriptions, review comments and messages in it |
| `skills/fd-my-voice/refs/examples-*.md` | Real messages of yours, the voice's ground truth. Private by nature, so they only ever live in the private companion |
| `skills/fd-pr-review/refs/style.md` | How you review: what's worth a comment, where comments go, how they read, how drafts are shown to you |
| `skills/fd-write-code/refs/principles.md` | How you want code written, a line per principle, each pointing at the review pass that checks it |
| `skills/fd-self-review/passes/personal-conventions.md` | Your code conventions beyond what the rules and each repo's `CLAUDE.md` say, grouped by stack |
| `tools/claude/settings.stable.json`, `tools/claude/global.stable.json` | Your Claude Code preferences |

`zsh/` and `cmux/` document one person's shell and terminal; nothing reads them, so take or leave
them.

**Your layer lives in a private companion repo.** Clone this repo as it is, and keep yours in a
private repo beside it (`../dotfiles-private`, or wherever `DOTFILES_PRIVATE` points), at the same
paths. The installer assembles the two, and nothing you keep there can collide with a pull here.
Three ways in:

- **Replace a file.** Your copy of a personal-layer file is used in place of this repo's, and your
  two preference files are merged on top of these key by key, so they need only the keys you want
  different. Your copy stops this repo's later changes to that file reaching you; `flight-deck
  reconcile` says when there are some, and how to read them.
- **Add to a skill.** A `refs/yours.md` in the skill's folder is read after the skill's own files,
  and wins where they disagree. This repo never ships one, so the skill's later fixes still arrive.
- **Add rules.** An `AGENTS.yours.md` is added after this repo's rules, so new ones still arrive
  (number yours from 101, clear of these). An `AGENTS.md` of yours replaces them whole instead.

Machine-specific values (repo ids, hosts, the leak guard's denylist, review settings) are a third
layer, in `~/.agents/local/`, which the installer seeds: see
[`tools/claude/README.md`](./tools/claude/README.md).

**Then it learns your way.** Every skill's self-educate step routes what it learns, and
`flight-deck start` records whose platform this repo is (`flight_deck.mode`, from whether you can
push to it). A session never edits this repo to record a lesson: it leaves it for the Air Boss,
which writes it in with nothing from your job in it. On yours, a lesson goes into the skill. On
someone else's, it goes into your layer: a lesson into that skill's `refs/yours.md`, your taste into
your copy of its file, a rule into `AGENTS.yours.md`. Nothing is sent upstream, and this checkout
only ever pulls. A nearly empty voice principles file is a fine start, since `fd-my-voice` adds a
principle each time you correct a draft.

**Or fork it**, to change the platform itself. A fork you can push to counts as yours, so the
skills improve it in place, and pulling from upstream conflicts only where you changed the same
lines.

Devin reads this repo through its plugin, so it sees these defaults, not a private companion's
files.

## Usage

### ZSH

Personal `zsh` config: `ohmyzsh` setup and plugins. Follow the instructions [here](./zsh/README.md).

### cmux

The terminal app, for the macOS banner it raises when an agent needs input. Follow the
instructions [here](./cmux/README.md).

### Claude Code

`./tools/claude/install.sh` links `AGENTS.md` and `skills/` into `~/.claude`, and merges the durable
settings. Follow the instructions [here](./tools/claude/README.md).

Everything committed here is employer-neutral; machine-specific values live outside the repo and are
never committed. Roll back with `./tools/claude/install.sh --uninstall`.

### Devin

Devin reads the same `AGENTS.md` and `skills/` — natively, not through a translation. Follow the
instructions [here](./tools/devin/README.md).

## Leak guard

Commits are checked by two hooks in `.githooks/` — `pre-commit` over the lines a commit adds,
`commit-msg` over its message — which block credentials, real email addresses, internal hostnames,
ticket ids and any employer-specific term listed in `~/.agents/local/commit-denylist.txt`. That
denylist stays outside the repo, since one naming your employer would be the leak it prevents.
Enabled by `./tools/claude/install.sh`, or manually with:

```shell
git config core.hooksPath .githooks
```

Override a false positive with `git commit --no-verify`.

A third hook, `pre-push`, runs `bin/check` and stops a push it fails; CI runs the same on every
push, with the leak audit below (all but your private denylist, which this public repo never holds).

Hooks only catch content on the way in. `.githooks/leak-audit` scans what is already committed —
every message and every blob on every ref — for the same patterns. Worth a run after adding denylist
terms, since those are retroactively wrong about every earlier commit.
