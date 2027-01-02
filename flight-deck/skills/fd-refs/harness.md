# What the skills need from a harness

Read when a skill calls for something your harness may not have: a tool it names that isn't in
your tool list, a loop, a session to start or message. The skills were written in Claude Code and
name its tools, but each tool stands for a capability, and every capability has a way to do
without it. Go by your tool list, not the harness's name: a capability is there when its tool is.

A missing capability makes the work slower or more manual, never different. Each gate still
holds, each approval is still the user's, and the skill says what it couldn't do rather than
implying it ran: a watch nothing re-runs isn't a watch.

| Capability | Claude Code | Used by | Without it |
|---|---|---|---|
| **Find a sibling skill's files** | the skill's base dir | every skill | Resolve from the skill's own folder (`../<skill>/…`), never from one harness's config folder: only the Claude Code installer makes `~/.claude/skills` |
| **Self-paced wakeup**, one per session | `Skill(loop)`, `ScheduleWakeup` | `fd-pr-babysit`, `fd-deliver` B4, `fd-pr-review`'s watch, `fd-maintain`, `fd-own` | A background command that wakes the session when it exits does the same: run one `sleep` until the next check is due, an hour at most, and start the next on each wake. With neither, run one cycle (`--once`), save its state, and end the turn with when the next check is due and the command that runs it. Something outside the session can re-run it: the harness's scheduled tasks, or cron running the harness headless (the adapter in `tools/<harness>/` says how) |
| **Event watch**: a command polled, waking the session when its output changes | `Monitor` | the same | Compute the signature on each wakeup instead, against the last one saved beside the state file, so nothing that changed between cycles is missed |
| **Schedule days out** | session cron | `fd-own`'s duties | Keep each due time in the role's notes, and run what's due whenever the role starts or wakes |
| **Background command that wakes the session when it exits** | Bash `run_in_background`; Grok Build's `run_terminal_command` with `block_until_ms: 0` | `fd-deliver` B5, storybook screenshots | Check the condition on each wakeup instead; never block a turn on it |
| **Start a session** with a prompt | `claude --bg -n <name> "<prompt>"` | `fd-own`, `fd-respawn`, `fd-eod` | Write the prompt to a file in the role folder, and end with `needs input:` naming the file, the folder to start in, and the session name. The adapter says the command for its harness, if it has one |
| **Name a session** | `fd-session-name` | `fd-own`, `fd-deliver`, `fd-pr-review` | Skip it. The role's notes carry its name; the user names the session where their harness lets them |
| **Operate on other sessions**: list, stop, start, resume with a message, rename, carry a pin, tell the version each runs and the one installed | `tools/claude/sessions.py`, behind `tools/session_ops.py` | `flight-deck catch-up` and `status`, the Air Boss | An operation the harness's `tools/<harness>/sessions.py` lacks does nothing and says so. With no listing at all, the catch-up changes nothing and names its notes, for the user to catch the sessions up by hand; with no installed version, `status` names no session as behind |
| **List and message live sessions** | `ListAgents`, `SendMessage` | `fd-own`'s routing, sibling sessions, `fd-merge-freeze`, `fd-land` Step 7, `fd-post-merge-cleanup`, `fd-pr-review`, `fd-understand-task` | Leave a note in the recipient's `inbox/` where it has one (every role does), read its ledger or notes for what's written down, and tell the user what to relay for the rest. A session only sees the ones its own harness lists: one on another harness, or another machine, is reached the same way |
| **Block a tool call** before it runs | `PreToolUse` hook (`fd-merge-freeze/guard.py`) | `fd-merge-freeze` | Only the skills' own checks hold a freeze (`fd-pr-merge` condition 12, `fd-pr-babysit` 0.7). Say so when setting one: a merge made outside them goes through |
| **Ask with options** | `AskUserQuestion` | `fd-understand-task`, `fd-pr-review` | Ask in chat, the options numbered |
| **Parallel subagents** | `Agent` (`Explore`, `general-purpose`) | `fd-understand-task`, review passes | Do the same work inline, one area at a time |
| **Start a subagent on another model** | `Agent`'s `model`; `spawn_agent`'s in Codex | `fd-self-review` and `fd-pr-review`, for a pass in `pass_models` | Run it on the session's model, and leave `model` out of the pass log |
| **Enter or leave a worktree** | `EnterWorktree`, `ExitWorktree` | `fd-post-merge-cleanup`, `fd-respawn` | `git worktree` and `cd` |
| **Notify the user** on their desktop | `PushNotification` | `fd-deliver` (a worktree move waiting for approval) | Skip it: the approval prompt itself is all they get |
| **Bundled correctness review** | `/code-review` | `fd-self-review`, `fd-pr-review` | Skip that sweep and say so; the passes still run |
| **IDE diagnostics** | `mcp__ide__getDiagnostics` | `fd-write-code`, `fd-self-review` | The type checker, scoped to the changed files |
| **Connectors** (Linear, Jira, Notion, Slack, Drive) | `mcp__claude_ai_*` | `fd-understand-task`, `fd-pr-review`, `fd-post-merge-cleanup`, ticket sync | The harness's own MCP server for that service, same operation under its own tool name; none → skip as `ticket-status.md` says |
| **Browser** | `mcp__playwright__*` | screenshots, the exercise pass | The harness's browser tool, or a Playwright script |
| **Transcripts, session id** | `~/.claude/projects/`, `CLAUDE_CODE_SESSION_ID` | `fd-usage-insights`, `fd-land` | Skip the transcript reading; a run is logged with no session. In Codex, `fd-usage-insights` reads what each model cost from its logs, and `log_run.py` knows the session |

## Where state lives

Everything the skills remember between sessions is files on one machine, under `~/.agents/local/`:
local config, role notes and inboxes, the freeze record, task ledgers and the run logs. PR watch
state and checkout locks are the exception, in `~/.claude/cache/deliver/`, a plain folder any
harness reads despite its name; they never leave the machine. Sessions on one machine share all of
it whatever harness runs them. A cloud session, in a container of its own, sees none of it: what it
needs reaches it only through the backend the user chose with the `fd-shared-state` skill. With
none, it runs on the skills' defaults, sees no freeze, can't resume a task started elsewhere, and
its own ledger goes with its container: say so when that matters to what it's doing.
