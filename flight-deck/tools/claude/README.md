# Claude Code

Personal [Claude Code](https://claude.com/claude-code) config: skills, global instructions and
settings, kept portable so they can be installed on any machine.

## Setting up a new machine

```shell
git clone git@github.com:luisincrespo/dotfiles.git ~/code/dotfiles
cd ~/code/dotfiles/flight-deck
./tools/claude/install.sh
```

Then restart Claude Code, and fill in the four machine-local files below — none of them is ever
committed:

| File | What goes in it |
|---|---|
| `~/.claude/settings.json` | Model choice — the durable preferences are merged in by `install.sh`, the rest is yours |
| `~/.agents/local/config.json` | This machine's repo id, SonarQube host, protected branches, reviewer bots — see [Machine-local overrides](#machine-local-overrides) |
| `~/.agents/local/commit-denylist.txt` | Optional: employer, product and service names the [leak guard](#leak-guard) keeps out of the public repo |
| `~/.agents/local/placeholder-roster.txt` | Your own name, the one real person the leak guard lets appear in your voice corpus |

The skills work unconfigured, so filling these in can wait until you know the new setup: SonarQube
is skipped, no extra branches are protected, and `fd-pr-review` derives the repo from `git remote`.
The denylist is optional: the leak guard's own checks run without it. On a work machine it's an
extra layer for the terms you most want kept out of the public repo. Confirm it works with a
throwaway staged line:

```shell
echo "<denylisted term>" > leaktest.md && git add leaktest.md && .githooks/pre-commit
git reset -q leaktest.md && rm leaktest.md
```

Plugins aren't linked — Claude Code owns its own cache, so install those separately (see
[Plugins](#plugins)).

### Two shell aliases

`fd-respawn` ends by asking you to run `claude-catchup` in a terminal, so give your shell that
alias, and the one beside it, wherever yours keeps them (`~/.zshrc`, `~/.bashrc`):

```shell
alias claude-catchup='python3 -I ~/.claude/skills/fd-respawn/catchup.py'
alias claude-status='python3 -I ~/.claude/skills/fd-respawn/status.py'
```

`claude-catchup` restarts the background sessions waiting for you to restart them: those launched
in a folder Claude Code doesn't trust, which `claude respawn` refuses to restart from inside the
session. `claude-status` lists the background sessions by what their own records say: waiting on
you, working (and what will wake each one between turns), or done. The agents dashboard can file a
session waiting on its own background command as completed; this reads past that.

## Install, preview, roll back

```shell
./tools/claude/install.sh              # link into ~/.claude
./tools/claude/install.sh --dry-run    # show what would change, touch nothing
./tools/claude/install.sh --uninstall  # drop the symlinks, restore the last backup
./tools/claude/install.sh --uninstall --dry-run  # preview the rollback, touch nothing
```

Install symlinks each skill and `CLAUDE.md` into `~/.claude`, so edits made from any machine land
back in this repo ready to commit. Anything real it would replace is moved to
`~/.claude/.dotfiles-backup/<timestamp>/` first, and `--uninstall` puts it back. Uninstall judges
what's its own by where a link points (this repo, the private companion, `~/.agents/local/skills`),
never by what an entry looks like, so a skill another tool installed as symlinks stays. Restart
Claude Code after any of these to pick up the change.

### The private overlay

A companion repo mirroring Flight Deck's folder (`skills/` and `tools/claude/` at its top, and
`AGENTS.yours.md`) supplies content that can't be published — today, the `fd-my-voice` example
corpus. It's found as a sibling of this repo's checkout, or at `DOTFILES_PRIVATE`.

A skill present in **both** trees is assembled in `~/.claude/skills/<name>/` as a real directory of
symlinks, one per file, drawn from each. A skill in this repo alone stays a single directory
symlink, as before. Editing through `~/.claude` still writes back to whichever repo owns the file.

**A file at the same path in both trees comes from the private one.** That's how someone replaces
the personal layer (Flight Deck's README, *Make it yours*) without forking: their voice principles,
review style or conventions go at the file's path within Flight Deck's folder, in their companion. A
file only the companion has is linked in beside the public ones, which is how a skill's
`refs/yours.md` reaches it. Outside `skills/`: the companion's `AGENTS.yours.md` is joined after
this repo's `AGENTS.md` into `~/.agents/AGENTS.md` and linked as `~/.claude/CLAUDE.md`. Unlike a
link, that's a copy, rebuilt by each install: an edit to either reaches new sessions once
`flight-deck sync` or `start` runs, which `fd-land` does after every landing. An `AGENTS.md` of its
own isn't read, since the skills lean on these rules and cite some by number. Its
`tools/claude/settings.stable.json` and `global.stable.json` are merged on top of this repo's, key
by key. A companion folder for a skill this repo doesn't ship is never installed, and the installer
says so: most often an override left under a skill's old name.

The merge happens at install time and **never in a checkout**. Symlinking private files into this
tree and relying on `.gitignore` would be simpler and wrong: one missed entry publishes them, and
no leak check would catch it, because that content is anonymized by design and passes every rule.

`install.sh` also copies `.githooks/` into the private repo and sets its `core.hooksPath`. This
repo's hooks stay authoritative, so the two can't drift — don't edit the copy.

### What is linked, what is merged, what is yours

| Mode | Files | Why |
|---|---|---|
| **Linked** | `skills/`, `tools/claude/skills/`, `~/.agents/local/skills/*/*/`, `CLAUDE.md` | Edited deliberately; writing back to the source is the point |
| **Merged on install** | the keys in `settings.stable.json` and `global.stable.json` | Preferences that should hold on every machine |
| **Yours alone** | everything else in `settings.json` and `~/.claude.json`; `local/config.json`; `local/commit-denylist.txt` | Rewritten by the tool, or machine-specific by nature |

`settings.json` can't be linked: Claude Code rewrites it at runtime, and a `/model` switch strips
the `model` pin. But most of what's in it *is* worth carrying, so the durable half lives in
`settings.stable.json` and `install.sh` merges it in key-by-key. Anything not named there is left
untouched, so `model`, `modelSettings` and anything Claude Code writes later all survive. Hooks
merge per event: an event's list keeps the machine's own entries and takes the stable files', yours
and a private companion's, in place of those it shipped before, which it records in
`settings.json.shipped-hooks.json` beside it.

**Global config is merged the same way, from `global.stable.json`.** Some preferences exist only as
keys in `~/.claude.json`, Claude Code's global config, with no `settings.json` equivalent —
`defaultToAgentsView` is one. That file is also Claude Code's live state (account, per-project
history), rewritten by every running session, so the merge replaces it atomically and keeps its
mode, and skips it until Claude Code's first run has created it. A session writing the file at the
same moment can still undo the merge; re-running install puts it back.

**`model` and `modelSettings` are deliberately excluded.** Both encode a model id that ages out as
new models ship, so the intent worth carrying is "newest Opus, 1M context, xhigh effort" rather than
the literal strings. Set them per machine with `/model`.

Two consequences of merging rather than seeding: re-running install **re-asserts** the stable keys,
so a local `/config` change to one of them gets overwritten — set machine-specific preferences on
keys outside the stable set. And the merge needs `python3`; without it the step is skipped with a
warning and you copy the values by hand.

## What's here

This directory is the **Claude Code adapter**. The content it installs is portable and lives at the
top of Flight Deck's folder — `AGENTS.md` and `skills/` — in formats other agents read natively.
Only the wiring is here.

| Path | What |
|---|---|
| `install.sh` | Links the folder's `AGENTS.md` and `skills/`, plus `skills/` here, into `~/.claude`; `--dry-run` and `--uninstall` supported |
| `skills/` | Skills only Claude Code can run, installed beside the portable ones (see Flight Deck's README for which go where) |
| `settings.stable.json` | Durable preferences, merged into `~/.claude/settings.json` on install (see below) |
| `global.stable.json` | Durable global-config preferences, merged into `~/.claude.json` on install (see below) |
| `merge-settings.py` | Does that merge, key-by-key |
| `local/config.example.json` | Schema for the machine-local skill overrides (see below) |
| `local/commit-denylist.example.txt` | Starting point for the machine-local leak-guard denylist |

`~/.claude/CLAUDE.md` is a symlink to Flight Deck's `AGENTS.md` (or to the joined rules, above):
Claude Code looks for the first name, every other agent for the second, and there is one file
behind both.

### The skills

| Skill | What it does |
|---|---|
| `fd-deliver` | Conductor for a whole task: understand → plan → execute → verify → open → merge → clean up |
| `fd-understand-task` | Builds a grounded brief from a ticket or ask, before any code is written |
| `fd-write-code` | Writes code to your principles and conventions, and to the review passes that will check it |
| `fd-self-review` | Runs the repo's gates over your own diff, then composes the review passes |
| `fd-pr-open` | Opens one MR/PR following your conventions (title, template, ready unless it isn't) |
| `fd-pr-babysit` | Polls an open MR/PR toward merge-ready: sync, CI, comments, SonarQube |
| `fd-pr-merge` | Re-verifies every merge condition, verifies locally against the merged state, merges |
| `fd-post-merge-cleanup` | Advances stacked dependents, deletes branch/worktree, closes the ticket |
| `fd-pr-review` | Reviews someone else's PR, inline, in your voice, never posting without approval |
| `fd-my-voice` | Drafts outward-facing writing (Slack, PR comments, descriptions) in your voice |
| `fd-land` | Lands changes to this repo pair, the whole of it — judges public vs private, groups by concern, commits, pushes, then brings this machine and its running sessions up to date (`flight-deck sync`) |
| `fd-maintain` | The Air Boss's watch over the flight deck: lands what's pending each round through `fd-land`, folds the voice inbox, flags stale chat copies, trims the skill that's grown most |
| `fd-own` | Runs a standing role: a project area's owner, a project's lead, or the flight deck's Air Boss, from notes that outlive the session |
| `fd-usage-insights` | Reads the skills' run log, the review pass log and the sessions' own logs for what's worth improving, what each model costs, and which review passes to try on a cheaper one |
| `fd-merge-freeze` | Holds merges into a branch until it's lifted, and pushes, CI reruns and rollouts when asked, across every session, a hook included |
| `fd-shared-state` | Carries config, the freeze record, roles' notes and project skills to other machines and cloud sessions, through a backend the user picks |

**Every one of them self-educates.** Each ends by asking whether the run warranted a durable edit,
and routes what it finds by portability — repo- or employer-specific facts to `~/.agents/local/`, a
procedure that recurs on one project into a [project skill](#project-skills), a lesson that holds
anywhere into the skill (into its `refs/yours.md` in the companion, where the platform is someone
else's), a one-off into a memory. A lesson for this repo goes to the Air Boss's inbox rather than
into the file: the Air Boss writes it, with nothing from the job in it, without asking and reported
for review after the fact, unless it changes how a skill behaves
([`self-educate.md`](../../skills/fd-refs/self-educate.md) says which). Run under
`fd-deliver`, a skill hands its lesson up rather than editing, so `fd-deliver`'s end-of-run
reflection routes it once instead of two skills recording it twice.

## Skills in claude.ai chats

A claude.ai chat, on the web, desktop or mobile, can't read `~/.claude/skills`. It sees only the
skills uploaded to your account, and only claude.ai's own UI can upload one. `fd-claude-ai-upload`
packages an installed skill, private overlay included, and drives that upload through Claude in
Chrome once you approve it. Three things follow:

- **The copy goes by another name** (its `upload_name`). claude.ai skills sync down into Claude
  Code as `anthropic-skills:<name>`, and a stale copy under the same name could be picked in place
  of the live skill.
- **It stays as it was until the next upload.** `flight-deck status` and `sync` list a copy whose
  skill has changed once it's older than its `refresh_after_days`, and `fd-maintain` offers a new
  one.
- **It can't write back.** A correction made in a chat goes to the configured `voice_inbox`, and
  `fd-maintain` folds it into the corpus; with no inbox, the chat hands it back to paste.

The copy holds the private examples, so it stays in your account, shared with no one.

## Cloud sessions

A Claude Code cloud session (claude.ai/code) starts from the repos it's given, which it clones from
GitHub: from another host, `claude --cloud` uploads a copy its work can't be pushed back to, so
Flight Control starts none from one. Nothing under `~/.claude` on your machine reaches it, so neither
the rules nor these skills do. Two ways in:

- **The environment's setup script**, which runs as root before Claude starts and can fetch a
  public repo, so it can run the installer as a machine would. With your Flight Deck repo's host,
  `<host>` below, allowed in the environment's network:

  ```shell
  # Flight Deck's public skills and rules, into ~/.claude.
  # Without them a session still starts.
  repo=https://<host>/<you>/dotfiles
  here=~/code/dotfiles
  { [ -d "$here" ] || git clone -q --depth 1 "$repo" "$here"; } \
    && "$here"/flight-deck/tools/claude/install.sh \
    || echo "Flight Deck wasn't installed: sessions start without it"
  ```

  The script can't use the environment's secrets or fetch a private repo, but a private repo
  attached to the session is already cloned when it runs, and
  `export DOTFILES_PRIVATE="$PWD/dotfiles-private"` before the install picks the companion up.
  `claude --cloud` brings only the repo of the folder it runs in, so the sessions it starts, Flight
  Control's included, get the public half; it starts them in the environment `/remote-env` picks.
  Claude Code keeps what the script installed and runs it again only when the script or the
  network changes, or after about two days, so a session can be that far behind. Flight Control
  walks you through all this the first time it starts a cloud session, the script on your clipboard
  with this checkout's repo in it. A cloud session
  loads `~/.claude/skills` at start the way a local one does: confirm with `/skills` in the first
  session after adding the script. The desktop preferences it merges (fullscreen, the notification
  channel) do nothing there.
- **Account skills**: `fd-claude-ai-upload` puts a skill in your claude.ai account, and cloud
  sessions get those. A snapshot, as for chats.

The flight deck's state reaches a cloud session only through a `fd-shared-state` backend: set
`AGENTS_STATE` as an environment variable on the environment, and attach the store's repo for a git
backend. A session here may be allowed to push only its own branch: then it reads shared state but
can't change it, and `freeze.py` says `NOT SHARED` for a freeze set there. Cloud scheduled tasks
start a fresh session each run, so a role's duties carry over through its notes in the backend.

A cloud session's GitHub access adds a "Generated by Claude Code" footer to every PR description it
writes, edits included. To drop it, delete it on GitHub once nothing will rewrite the description: a
session still watching the PR reads that as your edit and stops keeping the description in step with
the code.

## Also read by Devin

The Devin CLI can consume this config directly — `CLAUDE.md` becomes an always-on rule and the
skills become `/`-commands — so nothing here needs duplicating for it. What it can't see are the
claude.ai connectors, which live on Anthropic's side rather than in `~/.claude/mcp_servers.json`.
See [`devin/README.md`](../devin/README.md).

## Machine-local overrides

The skills in this repo are generic. Anything that names a private repo, host, bot account or
build pipeline lives in `~/.agents/local/config.json`, which is **outside this repo and never
committed**. Skills read it at run time; every key is optional and falls back to a portable default.

`install.sh` copies the schema to `~/.agents/local/config.example.json` and seeds `config.json`
from it on first run only — an existing one is never overwritten.

| Key | Effect when set |
|---|---|
| `protected_branches_extra` | More branches to refuse to work from, on top of `main`/`master`/`stage-*`. Glob patterns — `*` matches any run of characters, so `rc-*` covers a dated release-candidate series |
| `pr_review_default_repo` | Repo `fd-pr-review` targets when the cwd has no useful origin remote |
| `rebase_sync_repos` | Repos that require rebase-before-push, enabling lease-only force-push there |
| `ai_reviewer_usernames_gitlab` / `_github` | Reviewer bots whose comments get auto-addressed rather than batched |
| `sonar_host_url` | Turns the SonarQube phase on (unset ⇒ skipped entirely) |
| `bot_noise_body_markers_extra` | More bot-comment markers to treat as noise |
| `verification_addenda` | Extra build/test commands for nested apps with their own pipeline |
| `code_review_effort` | Per repo: the effort level `fd-self-review` and `fd-pr-review` give the built-in `/code-review` (unset ⇒ `high`) |

### Project skills

A procedure specific to one employer or project, one that names its buckets, paths or tickets, is a
skill in `~/.agents/local/skills/<project>/<skill>/`, never committed anywhere. `install.sh` links
each into `~/.claude/skills/` like the repo's own, and refuses a name another skill root already
uses, so a project skill can't shadow a portable one. `--uninstall` removes the links and leaves
the skills.

The `<project>/` level only groups them on disk; Claude Code sees a flat list of names and finds a
skill by its description, so the description is what has to say when it applies. None are listed
anywhere in advance: which ones a project needs shows up as the work repeats itself.

## Plugins

Not linked by this repo (Claude Code manages its own plugin cache), so install them per machine:

```shell
/plugin marketplace add anthropics/claude-plugins-official
/plugin install frontend-design@claude-plugins-official
```

`settings.json` enables `frontend-design` once it's installed. Work marketplaces and their plugins
are per-machine and intentionally not listed here.

On an Nx monorepo, add `/plugin marketplace add nrwl/nx-ai-agents-config` as well — but only
there. `marketplace add` registers a source without installing anything from it, so anywhere the
codebase isn't Nx the line is inert. Check for an `nx.json`, or an `nx` dependency, first: a
yarn/pnpm workspaces monorepo is still not an Nx one.

## Leak guard

Two hooks in `.githooks/` (enabled by `install.sh` via `core.hooksPath`) block anything that
shouldn't follow this repo to another machine or employer. `pre-commit` scans the lines a commit
**adds**; `commit-msg` scans the **message** — equally public once pushed, and the one place the
reasoning behind a change can name an employer. They share `leak-checks.sh` so the patterns can't
drift apart:

| Check | Catches |
|---|---|
| Credential or token | `ghp_`/`gho_`, `github_pat_`, `glpat-`, `sk-ant-`, `xoxb-`, `AKIA…`, `AIza…`, `sk_live_`, `npm_`, JWTs, Slack webhooks, private keys, bearer headers |
| Password in a URL | `scheme://user:<secret>@host`, placeholders such as `<password>` or `${VAR}` aside |
| Real email address | any address outside `example.*` / `noreply@` |
| Internal hostname | `*.internal`/`*.corp`/`*.lan`, and `sonarqube.`/`gitlab.`/`jira.`/`jenkins.`… on a real domain |
| Secret or raw-data file | **`pre-commit` only**, by name — `.env`, private keys, `*.har`, logs, CSV/SQL dumps, database files |
| Absolute home path | **public only** — `/Users/<name>/…`, `/home/<name>/…` |
| Real-looking ticket id | **public only** — any `[A-Z]{2,}-\d+` that isn't the `ABC-1234` placeholder |
| Date without a year | **public only, `pre-commit` only** — a month and day, the shape of a story about what happened; a date with its year passes |
| Denylisted term | **public only** — anything in `~/.agents/local/commit-denylist.txt`; a `!term` line is refused in the companion too |
| Unrecognized person | **`pre-commit` only**, in `skills/fd-my-voice/refs/` — any person not on `.githooks/placeholder-roster.txt` or your local `~/.agents/local/placeholder-roster.txt` |
| Voice example | **`pre-commit` only**, in any repo but the private companion — a `skills/fd-my-voice/refs/examples-*` file, whatever it says |
| Commit identity | the author/committer address, when it names an employer or an internal host |

Checks not marked `pre-commit` only run over both a diff and a message. The person, example, file
and date checks are scoped to paths or files, so they stay in `pre-commit`.

**Two levels.** The companion holds your personal examples, so it skips the checks marked public
only: those are a problem in public, not in a private repo. What's never fine anywhere, credentials,
secret files, real addresses and internal hosts, is refused in both.

The example check goes by path because no content check can catch an example: the corpus is
anonymized by design, so an entry passes every rule above while still being someone's real message.
The hooks are shared with the companion, so `install.sh` marks it with `git config flight-deck.role
private`. A repo without the mark counts as public, so a lost mark blocks a commit, never publishes one.

### Commit identity

An author address is published with the repo like everything else, but no content scan reaches it —
it lives in the commit header, not in any file. It's also the one thing that can't be fixed
afterwards: changing it rewrites every sha from that commit on. So it's checked **before** the diff,
on every commit, and audited across all history.

The blanket "real email address" rule is deliberately not applied here: an identity is an address by
construction, so it would flag every commit ever made and say nothing. What's caught is an address
carrying a **denylisted term** or an **internal hostname**.

`install.sh` sets a repo-local identity to GitHub's no-reply address (`<id>+<login>@users.noreply.
github.com`), leaving your global identity alone so work repos still commit as you. That address is
also exempt from the email check — "noreply" sits in its domain rather than its local part, so the
`noreply@` exclusion doesn't match it.

**The audit reads historical identities too**, not only the ones about to be committed, so a wrong
address already in history gets reported rather than going quiet. `git filter-repo --mailmap` is
the fix for one it finds.

That last check works the other way round from the rest. The voice corpus is anonymized by contract,
so every person in it is invented; the hook therefore keeps an **allowlist** of placeholders and
flags anything person-shaped that isn't on it — `@mentions` and narrative references. A real name is
caught the first time it appears, with nobody having to predict it, which a denylist can't do.
Coined a new placeholder? Add it to the roster. The roster is committed, since fake names are safe
to share and it should work on a fresh machine with no setup.

The denylist is where employer, product and service names go, when you keep one: it's an optional
extra on a work machine, and a term in it is refused in the public repo only. Start a line with `!`
to refuse that term in the companion too, for what mustn't leave work even into a private repo.
It's **machine-local on purpose** — a
denylist naming your employer would itself be the leak it prevents, so it lives in `~/.agents/local/`,
outside this repo, and `.gitignore` blocks the in-repo path as a backstop. List what was named
in-house rather than what was bought: a codename nobody coins by accident is worth catching, while a
third-party product anyone might write about buys false positives instead. Previous employers belong
on it too — the repo outlives the job. `install.sh` copies
`local/commit-denylist.example.txt` as a starting point and seeds the real one only if absent.

### Auditing what's already in

The hooks only see content on its way in. `.githooks/leak-audit` covers the other half — every
commit message and every blob ever committed, on all refs, including content added and later
deleted:

```shell
.githooks/leak-audit           # all history
.githooks/leak-audit --tree    # current tree only, fast
```

Run it after adding denylist terms, before making a repo public, and when changing employers. That
first case is the one that matters: the denylist grows when you learn a new codename, and it is
retroactively wrong about every commit made before it. Exits non-zero on a finding, so it can gate a
release.

Reviewed findings go in `.githooks/leak-audit-allow.txt`, **pinned to a blob id** (`path@sha`) rather
than a bare path — a path prefix would exempt that location permanently and swallow a real leak
landing there later. It suppresses history findings only; the hooks ignore it. The run prints how
many exceptions were applied, so nothing is dropped invisibly.

False positive? `git commit --no-verify`. Two self-amending skills — `fd-my-voice` (Step 4) and
`fd-pr-review` (Step 8) — are also instructed to anonymize before writing anything to disk, so the hook
is the backstop rather than the only defence.

## Not in this repo

Credentials, tokens, chat history, caches and session state all live under `~/.claude` and stay
there — `.credentials.json`, `secrets/`, `history.jsonl`, `projects/`, `sessions/`, `plugins/`.
So do `local/config.json`, `local/commit-denylist.txt`, `local/placeholder-roster.txt` and the
project skills in `local/skills/`.
Nothing here should ever contain a secret.
