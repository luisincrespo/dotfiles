# The task ledger: where it lives and who holds it

A task's ledger is `~/.agents/local/state/tasks/<repo-with-slashes-as-dashes>-<task-slug>.json`.
When the user chose a shared state backend (the `fd-shared-state` skill), it travels with the rest
of that state, so any session that reaches the backend can read the task and resume it: another
session on this machine, another machine, a cloud session. Without one it stays on this machine.
`ledger.py`, in this skill's folder, does the parts that need care; its docstring has the usage.

## Keeping it in step

- **Every `ledger.py` command but `push` pulls the shared state first.** Read siblings' ledgers
  through `list` (`sibling-sessions.md`), not straight from the folder, so they're current.
- **End every turn that changed the ledger with `ledger.py push <ledger> -m "<what changed>"`.**
  Not after each write: a turn's last state is what another session needs.
- **With an `mcp:` backend the scripts reach nothing**: sync over MCP at the start of the turn,
  before `hold`, and at its end, after the push (`../fd-shared-state/SKILL.md` *Syncing over
  MCP*).
- A backend that can't be reached doesn't stop the task: the scripts say so and go on with this
  machine's copy (`push` exits 1 then). Say in the turn's report that other machines won't see the
  change yet. Exit 2 names a file both sides changed: tell the user, and don't pick a side; once
  they choose, `../fd-shared-state/state.py resolve <file> --keep here|there` settles it. A push
  that says the user hasn't agreed to the backend sent nothing: ask them as `fd-shared-state`
  *Before anything is sent* says.

## Holding a task

One session at a time drives a task: the one the ledger's `session` names. **Start every turn that
works on the task with `ledger.py hold <ledger>`**: a resume, a babysit firing or Monitor event, a
reply to a question you asked. Under Claude Code it needs nothing more; another harness adds
`--session <its session id>` and `--harness <name>`. Pass `--name <session name>` once the session
is named (A1). A new ledger is taken by the first `hold` after it's seeded.

- **Exit 0**: this session holds it. Carry on.
- **Exit 3 on a firing** (the task's loop, a Monitor, `fd-pr-babysit` under `--task-slug`): another
  session took the task over. Stand down: release the checkout lock if this session holds it, stop
  the task's loop and every Monitor of it, write nothing more to the ledger, and say
  `result: task <slug> is held by <holder> now; this session stopped watching it.` A unit branch
  here with commits its remote lacks is work the new holder can't see: name each and end the turn
  on `needs input:` instead, since pushing it is the user's call.
- **Exit 3 on a turn the user started**: tell the user who holds it, where, and when it was last
  seen, and ask whether to take it over here; the other session stands down at its next check. Take
  it without asking, saying so in a line, when the holder has gone quiet (`hold` says so: three
  hours unseen) and, on this machine, isn't among the harness's live sessions.
- **Exit 2 or 4**: it couldn't check: the shared state conflicts, or the ledger can't be read
  (the task closed since, or the name is wrong). Drive nothing this turn: tell the user what it
  printed and end the turn on `needs input:`. A loop whose task closed stops itself.
- **Taking it over** is `ledger.py hold <ledger> --take`. A session continuing another's own
  conversation (a respawn or a fork of it) is that session: it takes the task over without asking.

## Picking it up on another machine

The ledger's `worktree` is the old machine's, and work that was never pushed stayed there. Set up
the task's worktree here as Phase B says, from each unit's pushed branch, and record its path in
`worktree`. Compare each unit's branch with what the ledger says was done: when commits are
missing, ask the old session to push them, or the user when it's gone, before building on the
branch.

## Closing it

A task is finished when no unit is in flight. `fd-post-merge-cleanup` then runs
`ledger.py close`, which sets `phase` to `done` and deletes the ledger unless something still needs
it; whoever finishes that item runs it again. It
pushes the change, deletion included, to the shared copy. A store keeps its history, though: the
ledger's earlier versions stay in it until the store itself is deleted.
