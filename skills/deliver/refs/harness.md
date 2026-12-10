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
| **Find a sibling skill's files** | the skill's base dir | every skill | Resolve from the skill's own folder (`../<skill>/…`), never from one harness's config folder: only the Claude Code installer makes `~/.claude/skills`, and a cloud session read every PR as frozen without it (Dec 10) |
| **Self-paced wakeup**, one per session | `Skill(loop)`, `ScheduleWakeup` | `pr-babysit`, `deliver` B4, `pr-review`'s watch, `maintain-dotfiles`, `own` | Run one cycle (`--once`), save its state, and end the turn with when the next check is due and the command that runs it. Something outside the session can re-run it: the harness's scheduled tasks, or cron running the harness headless (the adapter in `tools/<harness>/` says how) |
| **Event watch**: a command polled, waking the session when its output changes | `Monitor` | the same | Compute the signature on each wakeup instead, against the last one saved beside the state file, so nothing that changed between cycles is missed |
| **Schedule days out** | session cron | `own`'s duties | Keep each due time in the role's notes, and run what's due whenever the role starts or wakes |
| **Background command that wakes the session when it exits** | Bash `run_in_background` | `deliver` B5, storybook screenshots | Check the condition on each wakeup instead; never block a turn on it |
| **Start a session** with a prompt | `claude --bg -n <name> "<prompt>"` | `own`, `respawn`, `eod` | Write the prompt to a file in the role folder, and end with `needs input:` naming the file, the folder to start in, and the session name. The adapter says the command for its harness, if it has one |
| **Name a session** | `session-name` | `own`, `deliver`, `pr-review` | Skip it. The role's notes carry its name; the user names the session where their harness lets them |
| **List and message live sessions** | `ListAgents`, `SendMessage` | `own`'s routing, sibling sessions, `merge-freeze`, `maintain-dotfiles` 6.5, `post-merge-cleanup`, `pr-review`, `understand-task` | Leave a note in the recipient's `inbox/` where it has one (every role does), read its ledger or notes for what's written down, and tell the user what to relay for the rest. A session only sees the ones its own harness lists: one on another harness, or another machine, is reached the same way |
| **Block a tool call** before it runs | `PreToolUse` hook (`merge-freeze/guard.py`) | `merge-freeze` | Only the skills' own checks hold a freeze (`pr-merge` condition 12, `pr-babysit` 0.7). Say so when setting one: a merge made outside them goes through |
| **Ask with options** | `AskUserQuestion` | `understand-task`, `pr-review` | Ask in chat, the options numbered |
| **Parallel subagents** | `Agent` (`Explore`, `general-purpose`) | `understand-task`, review passes | Do the same work inline, one area at a time |
| **Enter or leave a worktree** | `EnterWorktree`, `ExitWorktree` | `post-merge-cleanup`, `respawn` | `git worktree` and `cd` |
| **Bundled correctness review** | `/code-review` | `self-review`, `pr-review` | Skip that sweep and say so; the passes still run |
| **IDE diagnostics** | `mcp__ide__getDiagnostics` | `self-review` | The type checker, scoped to the changed files (global rule 14) |
| **Connectors** (Linear, Jira, Notion, Slack, Drive) | `mcp__claude_ai_*` | `understand-task`, `pr-review`, `post-merge-cleanup`, ticket sync | The harness's own MCP server for that service, same operation under its own tool name; none → skip as `ticket-status.md` says |
| **Browser** | `mcp__playwright__*` | screenshots, the exercise pass | The harness's browser tool, or a Playwright script |
| **Transcripts, session id** | `~/.claude/projects/`, `CLAUDE_CODE_SESSION_ID` | `usage-insights`, `maintain-dotfiles` | Skip the transcript reading, and log runs with an empty session |

## Where state lives

Everything the skills remember between sessions is files on one machine: local config, role notes
and inboxes, the freeze record and the run logs under `~/.agents/local/`, and task ledgers under
`~/.claude/cache/deliver/`, a plain folder any harness on that machine reads despite its name.
Sessions on one machine share it whatever harness runs them. A cloud session, in a container of its
own, sees none of it: what it needs reaches it only through the backend the user chose with the
`shared-state` skill. With none, it runs on the skills' defaults, sees no freeze, and its ledger
goes with its container: say so when that matters to what it's doing.
