# Flight Deck

The skills and config in this folder, and the sessions launching from them, make up **the flight
deck**. Most of those sessions are sorties: a task launches, and lands when its work merges
(`fd-deliver`, `fd-pr-review`). Some are deck crews, each holding a standing role on a project, with
a lead for the project as a whole (`fd-own`). One role sits above the projects: the **Air Boss**,
which keeps the deck itself ready, landing the skill changes sessions make and trimming the skills
that grow (`fd-maintain`), and takes what no project owns or every session must hear, such as a
merge freeze.

It runs on any harness that reads `AGENTS.md` and Agent Skills (Claude Code, Codex, Gemini CLI,
Grok Build, which was Cursor, and Devin), locally or in the cloud. A harness with fewer features
flies it by hand in places: one cycle per turn where there are no wakeups, a role's inbox where
sessions can't message each other. Its state is files on one machine, so it reaches another machine
or a cloud session only through a backend you choose with `fd-shared-state`, weighed for who can
read and write it. With one, a task started anywhere resumes from any session that reaches it, and
one session at a time holds it.

The flight deck isn't a project: no tracker holds its tickets, and nothing that works over projects
sees the Air Boss. It's optional, too. Every skill runs without an Air Boss, which only does on one
schedule what you'd otherwise run by hand. What the skills leave to you stays yours: setting or
lifting a freeze, a skill change consequential enough to need your OK, anything sent or published.

## Install

Clone the repo it's in, and your private companion beside it if you keep one (*Make it yours*,
below). Then run its command once, from wherever the clone is:

```shell
~/code/dotfiles/flight-deck/bin/flight-deck start
```

It installs the skills and rules for each harness it finds (Claude Code, Codex, Gemini CLI, Grok
Build), puts `flight-deck` on your PATH, and ends with what's left for you. Each harness's README
under `tools/` covers its hook and what it lacks; Claude Code's plugins are in
[`tools/claude/README.md`](./tools/claude/README.md). Devin needs no step.

## Coming back

`flight-deck start` is also the command for every time after: a pull, a reboot, a week away. It
pulls this repo and the private companion, pulls the shared state, catches this machine up with any
breaking change it pulled, re-runs the installers, resumes the standing roles that ran here before,
lists what drifted, and then asks where you want to work. `flight-deck status` shows the same without
changing anything, and `flight-deck tasks` lists the open `fd-deliver` tasks, with who holds each and
how to resume it.

**Where you want to work** is one of two kinds of place:

- **A harness's own view of its sessions**, which `start` opens, for each harness installed here
  that has one: `claude agents`, `codex agents` or `grok dashboard`. It lists that harness's sessions
  alone, the ones you already have included; Grok Build's lists those open in another window, and the
  rest under its *Resume Session*.
- **[Flight Control](#flight-control-experimental)**, one board for the sessions of several harnesses,
  Claude Code and Codex so far.

The harness you already work in comes first, and Enter picks it: the one your standing roles run in, or
else the one whose session changed last, in the last month. Type `0` to open nothing, which is also
what Enter does when there's no such harness. Add `r` to an answer, such as `1r`, to have it
remembered: `start` then opens that without asking, though it waits for Enter when it has just said something to do. `flight-deck
start --ask` asks again, and an answer there without the `r` forgets the old one.

**Carry on a session from another harness.** Pick a harness, and `start` lists the sessions of the
others that changed in the last week, closed ones too. Pick one, and it goes on where you work now:

1. A copy of the old session writes a brief: the task, what you decided, what's done and what's left.
   When it can't, out of quota for one, the new session reads the old conversation from disk instead.
2. The harness you picked opens in the same folder, with the brief as its first message. The brief is
   also kept in `~/.agents/local/state/pick-ups/`.
3. Once the new session has it, the old one stops, if it was running in Claude Code's background, so
   that two sessions never change the same files. One open in another terminal is yours to close. When
   you leave the new session, `start` says how that went and how to open the old one again.

It's a brief, not a copy: the new session knows what the old one wrote down, and can read the files.
What the old session knew goes to the new harness's model. Standing roles aren't offered, since config
says where they run, and one in the middle of a turn is refused until that's done. Grok Build doesn't
say whether an open session is at work, so look before you carry one on. After Enter, or for an answer
`start` remembered, the harness's own view opens as usual.

**Move the Air Boss to another harness.** It's on the same list, last. Only one session holds the role
at a time:

1. A copy of the old session writes down what its notes lack, into the role's inbox.
2. The old session stops, where the harness can stop one. One in the middle of a turn, paused for the
   day, or open in a Grok Build window has to end that first.
3. The new one starts, in the background in Claude Code and Codex, in front of you in Grok Build, and
   takes over from the notes and the inbox. Once it's up, the old one is renamed `air-boss-retired`,
   where the harness can rename one. If it doesn't come up, the old one goes on.

From then on `start` lists that harness first and brings the Air Boss up there
(`flight_deck.air_boss.harness` in config), and you move it back the same way. What it can do depends
on the harness:

| | Claude Code | Grok Build | Codex |
|---|---|---|---|
| Runs its duties on time | yes | while its window is open | no: when it starts, and when you ask it something |
| Messages your other sessions | yes | no: through their inboxes, or you | no: the same |
| Stays up with no window | yes | no | yes, idle |

In Grok Build, `←` at an empty prompt shows your other sessions without closing it.

`flight-deck sync` goes the other way: after you push or pull a change, it re-runs the installers
and refreshes Devin's copy, then names what can't catch up on its own: running sessions on an old
copy of what changed, and copies in a chat app that are behind their skill. `fd-land`,
which lands changes to this repo pair, runs it every time.

**Breaking changes catch themselves up.** When a change upstream would break what lives outside
this repo, it comes with a migration in [`migrations/`](./migrations/README.md). `start` runs each
one this machine hasn't, once: it renames and moves what's yours to match (your companion's files,
your config and project skills, hook configs and shell aliases that name the skills), backs up what
isn't in git and commits what is, then says what's left that it can't do. Sessions started before
the change are left to the Air Boss, which catches them up (`flight-deck catch-up`): the ones
paused for the day by itself, the running ones once you say. `flight-deck changes`
lists them all and which have run here; `flight-deck migrate --dry-run` shows what one would change.
The installer won't run while one is pending.

**What a pull brings, before it pulls.** Each set of changes comes with an entry in
[`changes/`](./changes/README.md) saying what changes for whoever runs the deck, what breaks, and
what to do once it's pulled. `flight-deck changes --incoming` prints the ones upstream has that this
checkout doesn't, without pulling; the Air Boss reads it before each pull and tells you, and `start`
names what it pulled.

**What to do after a pull stays listed until it's done.** `start` and `status` end with the steps the
changelog asks for, the ones for you apart from the ones the Air Boss does, whether `start`, the Air
Boss or a plain `git pull` brought them. `flight-deck done <step>` takes one off the list on this
machine.

**One needs a hand: Flight Deck's move into this folder.** On a machine set up before it, the next
`flight-deck start` pulls the move, then stops with `No such file or directory:
'…/dotfiles/bin/flight-deck'`, the file it was running. Run it once from its new place,
`~/code/dotfiles/flight-deck/bin/flight-deck start`, which relinks `flight-deck` and carries on. If
it says instead that nothing was pulled or merged, an edit here is in the way: land it (`fd-land`),
or move it to your companion with `flight-deck adopt <path>`, then run `start` again. Commits from
before the move that weren't pushed merge too: an edit follows its file into the folder, but a
folder they add, such as a skill, stays at the top of the repo, where nothing installs it from.
`start` names it, with how to move it.

**A rewritten upstream isn't merged.** When upstream was force-pushed and this checkout still holds
commits it replaced, `start` pulls nothing: a merge would bring them back, and a push would publish
them again. It says how to keep your own commits and reset to upstream.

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
- **Rules in a companion `AGENTS.md`.** Nothing reads one: the skills lean on Flight Deck's rules,
  and cite some by number, so yours go after them, in `AGENTS.yours.md`.

## Layout

Split by **what a thing is**, not by which tool reads it. The content at the top of this folder is
portable, and the adapters under `tools/` are the vendor-specific parts, all but two that their tool
finds only at the top: `.devin-plugin/` and `.claude/settings.json`.

That holds for skills too. A skill belongs in `skills/` when what it does makes sense in any
harness, even if it uses a Claude Code tool where one exists; most fall back gracefully elsewhere.
It belongs in `tools/claude/skills/` when its whole purpose is a Claude Code mechanism, so another
harness has nothing to fall back to.

A skill that only makes sense on one project, because it names that employer's buckets, paths or
tickets, belongs in neither repo: this one publishes, and the private one travels with you from job
to job. It lives in `~/.agents/local/skills/<project>/<skill>/`, machine-local like the rest of
`~/.agents/local/`, and `install.sh` links it in beside the others. Nobody plans these up front. One
appears when a procedure on a project recurs and the reflection that ends a Flight Deck skill's run
turns it into one rather than walking through it again, as
[`self-educate.md`](./skills/fd-refs/self-educate.md) routes it.

Skills share text the way code shares a module. A checklist two skills apply lives once, in the
folder of the skill that owns it, and the other reads it from there. `skills/fd-self-review/passes/`
holds every check `fd-self-review` and `fd-pr-review` both run: each file says what the check looks
for and when it applies, and each skill decides what a finding becomes, a fix in one and a drafted
comment in the other. A pass loads only when it runs.
Pointing at a sibling's step also works for a rule, but loads that whole skill to read one
paragraph. What the skills share and no one skill owns, such as where a run's lessons go, lives in
`skills/fd-refs/`. It has no `SKILL.md`, so it isn't a skill, and it's the only folder there without
one: the installers put it beside the skills, so each reads it from there as it reads a sibling's.

| Path | | |
|---|---|---|
| `AGENTS.md` | the rules | **portable** — the cross-tool standard for agent instructions |
| `skills/` | the skills | **portable** — `SKILL.md` is the Agent Skills format, read by Claude Code, Codex, Gemini CLI, Grok Build, Devin, Copilot and Windsurf |
| `bin/flight-deck` | the command | set up, update and resume the deck, on any harness; catches up with breaking changes; reports drift |
| `bin/flight_control/` | Flight Control | `flight-deck control`, experimental: every session on every harness on one board (*Usage*) |
| `bin/pick_up.py` | the command | carries a session on in another harness, from a brief, as `start` offers (*Coming back*) |
| `bin/air_boss.py` | the command | moves the Air Boss to another harness, or brings it up in the one it's in, as `start` offers (*Coming back*) |
| `bin/check` | the checks | every test, the structure skills rely on (names, references, the scripts they run), and that nothing here points outside this folder; run before each push and by CI |
| `migrations/` | catch-up | one per breaking change: what it does to each machine's own files, once |
| `changes/` | the changelog | one entry per set of changes: what changes for whoever runs the deck, and what to do after pulling |
| `tools/session_ops.py` | the command | what `flight-deck catch-up` does to a harness's sessions (list, stop, start, resume, rename, carry a pin), and what Flight Control shows and opens, and what `start` opens and carries on; each harness implements what it has in `tools/<harness>/sessions.py`, and its cloud sessions in `cloud.py` |
| `tools/claude/` | adapter | installer, settings, machine-local schemas, the skills only Claude Code can run, its session operations, and its cloud sessions, for Flight Control |
| `tools/agents/` | adapter | links the assembled skills into `~/.agents/skills/`, read by Codex, Gemini CLI and Grok Build, and the rules where those look |
| `tools/codex/`, `tools/gemini/`, `tools/grok/` | adapter | each harness's hook, rules and cloud notes; Gemini's settings; what `start` knows of each; Codex's and Grok Build's sessions, for `start`, and Codex's for Flight Control |
| `tools/devin/` | adapter | plugin packaging, config |
| `.devin-plugin/` | adapter | plugin manifest — must sit at the plugin's root, this folder, not under `tools/` |
| `.githooks/` | repo hygiene | leak guard; vendor-neutral |
| `.claude/settings.json` | Claude Code | lets background sessions started here, the Air Boss's among them, edit this checkout in place, where `fd-land` looks |

Anything that can't be published lives in a private companion repo,
[`dotfiles-private`](https://github.com/luisincrespo/dotfiles-private), which mirrors this folder's
layout. `install.sh` overlays the two into `~/.claude` at install time — a skill in both trees is
assembled file-by-file. Neither checkout ever holds the other's files, so publishing this repo can't
leak the private half by accident. Without it, everything still installs; only `fd-my-voice` runs
thinner.

Adding a tool means adding one directory under `tools/` that points it at `AGENTS.md` and `skills/`.
Nothing in either needs to change. The skills name Claude Code's tools, the harness they were first
written for, but each stands for a capability:
[`skills/fd-refs/harness.md`](./skills/fd-refs/harness.md) says which, and what a
skill does on a harness without it.

For the `flight-deck` command to know a harness too, its directory gets a `sessions.py`, and nothing
else changes. It holds `COMMAND`, the command that says the harness is installed, and a `Harness`
class, a `Sessions` from `tools/session_ops.py`, with whatever it has of these:

| In `Harness` | What it gets |
|---|---|
| `harness`, and `folders` or `other_commands` | its name; `start` finds it here, and links the skills into `~/.agents/skills/` for it |
| `rules_file` | the rules linked where it reads them |
| `view_command` | a place to work when `start` asks: its own view of its sessions. The command's `--help` has to say `Usage: <the command>`; else write `has_view` |
| `recent`, with `handoff_command` or `write_brief` | its sessions can be carried on in another harness. Add `log_format` if its logs aren't a JSON record on each line, and `reopen_command` for `start` to say how to open the old one again |
| `strips` and `stop` | the old session stops once it's carried on; without them, `start` asks the user to close it |
| `view_command`, `carry_on_command`, and `recent` or `logs` | another harness's sessions can be carried on in it. The last is how `start` sees that the new one is up |
| `carry_on_command`, or `start` for one in the background | the Air Boss can move there. `rename` takes the role's name off the old session, and `resume` has it go on when a move fails |
| `strips`, `open_command`, `start` | its sessions on Flight Control's board |

`tools/gemini/sessions.py` is the least there can be, and `tools/grok/sessions.py` a short one. A
merge-freeze hook is set up by hand, as the harness's README says. What stays Claude Code's alone is
what runs in its background sessions: the projects' standing roles, which `start` resumes, and
`flight-deck catch-up`.

Three of those placements aren't preferences. A Devin plugin's always-on rule must be an
`AGENTS.md` at the plugin root, its manifest must be at `.devin-plugin/plugin.json`, and its skills
path can't traverse `..` — so this folder's layout is forced, since the plugin installs from it, and
it happens to be the neutral standard anyway.

## Make it yours

This setup is opinionated on purpose, and built to be shared, as a platform: you run it, and you
make it yours without changing it. The skills, the review passes and the guidelines in them are the
**shared machinery**: they hold up for anyone, opinions included. A small set of files hold one
person's taste instead, the **personal layer**, and the machinery reads them. The ones in this repo
are Luis's, kept here as working defaults.

| Personal-layer file | What it holds |
|---|---|
| `skills/fd-my-voice/refs/principles.md` | How you write. `fd-my-voice` drafts PR descriptions, review comments and messages in it |
| `skills/fd-my-voice/refs/examples-*.md` | Real messages of yours, the voice's ground truth. Private by nature, so they only ever live in the private companion |
| `skills/fd-pr-review/refs/style.md` | How you review: what's worth a comment, where comments go, how they read, how drafts are shown to you |
| `skills/fd-write-code/refs/principles.md` | How you want code written, a line per principle, each pointing at the review pass that checks it |
| `skills/fd-self-review/passes/personal-conventions/` | Your code conventions beyond what the rules and each repo's `CLAUDE.md` say, a file per stack: a copy of one replaces that file alone, so the others keep this repo's changes |
| `tools/claude/settings.stable.json`, `tools/claude/global.stable.json` | Your Claude Code preferences |

**Your layer lives in a private companion repo.** Clone this repo as it is, and keep yours in a
private repo beside its checkout (`dotfiles-private`, or wherever `DOTFILES_PRIVATE` points), at the
same paths as in this folder. The installer assembles the two, and nothing you keep there can
collide with a pull here. Three ways in:

- **Replace a file.** Your copy of a personal-layer file is used in place of this repo's, and your
  two preference files are merged on top of these key by key, so they need only the keys you want
  different. Your copy stops this repo's later changes to that file reaching you; `flight-deck
  reconcile` says when there are some, and how to read them.
- **Add to a skill.** A `refs/yours.md` in the skill's folder is read after the skill's own files,
  and wins where they disagree. This repo never ships one, so the skill's later fixes still arrive.
- **Add rules.** An `AGENTS.yours.md` is added after Flight Deck's rules, so new ones still arrive
  (number yours from 101, clear of these). Those can't be replaced: the skills lean on them, and
  cite some by number.

Machine-specific values (repo ids, hosts, the leak guard's denylist, review settings) are a third
layer, in `~/.agents/local/`, which the installer seeds: see
[`tools/claude/README.md`](./tools/claude/README.md).

**Then it learns your way.** Every skill's self-educate step routes what it learns, and
`flight-deck start` records whose platform this repo is (`flight_deck.mode`, from whether you can
push to it; until it can tell, it's someone else's). A session never edits this repo to record a
lesson: it leaves it for the Air Boss, which writes it in with nothing from your job in it. On
yours, a lesson goes into the skill. On someone else's, it goes into your layer: a lesson into that
skill's `refs/yours.md`, your taste into your copy of its file, a rule into `AGENTS.yours.md`.
Nothing is sent upstream, and this checkout only ever pulls. A nearly empty voice principles file is
a fine start, since `fd-my-voice` adds a principle each time you correct a draft.

**Or fork it**, to change the platform itself. A fork you can push to counts as yours, so the
skills improve it in place, and pulling from upstream conflicts only where you changed the same
lines.

Devin reads this repo through its plugin, so it sees these defaults, not a private companion's
files.

## Usage

### Claude Code

`./tools/claude/install.sh` links `AGENTS.md` and `skills/` into `~/.claude`, and merges the durable
settings. Follow the instructions [here](./tools/claude/README.md).

Everything committed here is employer-neutral; machine-specific values live outside the repo and are
never committed. Roll back with `./tools/claude/install.sh --uninstall`.

### Devin

Devin reads the same `AGENTS.md` and `skills/` — natively, not through a translation. Follow the
instructions [here](./tools/devin/README.md).

### Flight Control (experimental)

Nothing opens Flight Control unless you do, and nothing else here needs it: every other command, the
skills and the installers work the same whether or not you use it. Open it with `flight-deck
control`, or pick it when `flight-deck start` asks where you want to work.

`flight-deck control` opens one board in the terminal for every session, whatever harness runs it:
the Air Boss on top, then a tab for all sessions, one per project, and Other. A project's tab starts
with its owners, each with its session or a way to start one, then the sessions you pinned, then the
rest grouped as needing you, working, idle and done, then those in the cloud. Enter opens a session
in the same terminal, and leaving it, or Ctrl+Z, brings you back while it keeps running. `n` starts
a new one: a task, which runs `fd-deliver` on what you type, or a chat, on the project's harness and
in its folder unless you change them. `--print` shows every tab once and stops.

Claude Code's cloud sessions show too, the ones the board started or was given a link to: Claude
Code can't list them, nor say what they're doing, so they show without a status for a week after
they start, unless pinned. Picking `claude · cloud` in `n` starts one in front of you, a task or a
chat, from a repo on GitHub, the only host Claude Code's cloud clones from: the board says so for a
folder whose remote is elsewhere, and starts nothing. A remote that names GitHub by an alias from
your SSH config counts as elsewhere, since Claude Code can't tell which host it stands for. A task
needs the environment to install Flight Deck, as [Cloud
sessions](tools/claude/README.md#cloud-sessions) says. The first time, and whenever no environment
is picked, the board walks you through making one before it starts: `o` opens claude.ai's
environment settings, with the setup script for this checkout's repo on your clipboard, `p` runs
`/remote-env` to pick it, and Enter starts the session once one's picked; `s` starts it as a chat
instead. The board watches the screen for its link, and asks for it once you leave if it didn't see
it. `a` adds one by its link, one started on
claude.ai/code included. On a cloud session, Enter opens its page in the browser, where it goes on
in the cloud; `m` sends it a message (`claude -p "…" --cloud <id>`); `t`, then Enter, teleports it
into this terminal (`claude --teleport <id>`), one way, in the folder it started in, or for one added
by its link, its project's, which has to be a checkout of its repo, and takes it off the cloud list
unless it fails: `/bg` in it keeps it running, with the local sessions; and `x` takes it off the
board, which leaves it running.

The other way, `t`, then Enter, on a local Claude Code session in the background moves it to the
cloud, which Claude Code can't do itself: once all of its branch is pushed, and between its turns, a
copy of it (`claude -p --resume <id> --fork-session`) writes a handoff note, which starts a session
in the cloud from that branch, as `n` would, and the local one stops once the cloud one is on the
board. The copy leaves the session as it was, and `claude --resume` opens it again. One that went on
working while the note was written stays here.

| Harness | Lists | Opens with |
|---|---|---|
| Claude Code | `claude agents`: its background sessions, and the ones open in a terminal, which it can't open | `claude attach` |
| Codex | its local daemon, which runs its sessions in the background | `codex resume` |
| Claude Code, in the cloud | the board's own record of the ones it started or was given | the browser, or `claude --teleport` |

Config, in `~/.agents/local/config.json`: `flight_control.harness` is where a session starts unless
its project or role says otherwise (`claude` if unset); `flight_control.projects`, keyed like
`project_roles`, gives a project its own `harness` and the `folder` its sessions start in; a role
takes a `harness` and a `launch_dir` of its own. The board writes only its own files, in
`~/.agents/local/state/flight-control/`: its pins, the tab last shown and the clouds you set up, in
`board.json`, and the cloud sessions it knows, in `claude-cloud.json`. A project's role your config
puts on another harness than Claude Code is the board's to start: `flight-deck start` leaves it alone,
and brings only the Air Boss up there.

## Leak guard

Commits are checked by two hooks in `.githooks/` — `pre-commit` over the lines and files a commit
adds, `commit-msg` over its message. Two levels: every repo, the private companion included, refuses
credentials, secret and raw-data files, real email addresses and internal hostnames. This public
repo also refuses home paths, ticket ids, dates without a year, and any term in your optional
`~/.agents/local/commit-denylist.txt`. That denylist stays outside the repo, since one naming your
employer would be the leak it prevents. Enabled by `./tools/claude/install.sh`, or by hand from the
top of the repo:

```shell
git config core.hooksPath .githooks
```

That `.githooks` is a link to this folder's, at the path the hooks had before Flight Deck had a
folder: a branch from before then, checked out, still finds its own hooks there.

Override a false positive with `git commit --no-verify`.

A third hook, `pre-push`, runs `bin/check` and stops a push it fails; CI runs the same on every
push, with the leak audit below (all but your private denylist, which this public repo never holds).

Hooks only catch content on the way in. `.githooks/leak-audit` scans what is already committed —
every message and every blob on every ref — for the same patterns. Worth a run after adding denylist
terms, since those are retroactively wrong about every earlier commit.
