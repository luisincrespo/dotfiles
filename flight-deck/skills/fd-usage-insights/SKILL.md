---
name: fd-usage-insights
description: >-
  Turn how the skills are actually used into evidence for improving them: which skills run and
  where the tokens go, what each model costs in sessions and in their subagents, which rules change
  what a run does, what slips past the checks meant to catch it, and which review passes keep their
  findings. Reads the run log every skill writes at the end of a run, the review pass log and the
  sessions' own logs, then says what's worth acting on. Use for "how am I using my skills", "what's
  worth improving", "which rules earn their keep", "what do my subagents cost", before trimming a
  skill, or weekly from fd-maintain. Suggests review passes to try on a cheaper model, and follows
  each trial the user agrees to until they keep it or go back. Also lists the live sessions working from an outdated copy of a
  skill.
---

# fd-usage-insights

**Yours first.** If this skill's folder holds `refs/yours.md`, read it once you've read this file:
it's the user's own addition to the skill, kept in their private companion, and it wins where the
two disagree.

Every skill gains a rule whenever a run teaches something, and nothing showed which of those
rules ever change a run, or what keeps slipping past them. This skill keeps that evidence and
reads it.

The skill's own folder is the base dir for the paths below.

## What's recorded

| Source | Written by | Shows |
|---|---|---|
| `~/.agents/local/state/run-log.jsonl` | each skill, at the end of a run (`../fd-refs/run-log.md`) | the rules that changed what a run did, and what slipped past |
| `~/.agents/local/state/review-passes.jsonl` | `fd-self-review` | which review passes applied, what each raised and kept |
| Claude Code transcripts | the harness | how often each skill ran, in how many sessions, the tokens spent under it, and which model wrote each response, in a session or a subagent |
| Codex's logs | the harness | which model wrote each response, in a session or a subagent, and the tokens it used; not which skill it was for |
| local config's `pass_models` | you, on the user's word (*Model trials*) | the model each review pass runs on, and which are being tried |
| `~/.agents/local/state/model-prices.json` | you, from each vendor's price page (*Prices*) | what those tokens cost |
| the history of Flight Deck and its companion | `fd-land`, `fd-maintain` | lessons and trims landed per skill |

Transcripts and history are there anyway, so a log line records only what they can't show: a
judgment made during the run. All of it stays on this machine. It names repos, PRs and what went
wrong, so a report never goes into Flight Deck or its companion, a commit or a PR.

## Reporting

1. Run `report.py --days 7`; `--days 28` to judge whether a rule earns its keep, `--skill <name>`
   for one skill, without the costs, since transcripts seldom say which skill started a subagent.
   Keep the week's copy with `--out ~/.agents/local/state/usage-reports/<YYYY-MM-DD>.md`.
2. Say what's worth acting on, a line each, with the numbers behind it:
   - **What keeps slipping.** Repeated misses of one file mean its lesson never landed, or never
     got written: the ones not captured are the cue.
   - **Rules that never bite.** A rule with no hits over four weeks of its skill running often is
     a candidate to cut or merge. A rule guarding a rare, costly event (a hard constraint, the leak
     guard, a check before merging or publishing) is exempt: it earns its keep on the one run it
     fires.
   - **Passes that keep little.** A pass raising many findings and keeping few costs review time
     for nothing; one keeping none is a candidate to narrow its *When it applies*.
   - **Where the tokens go**, when a skill's share is out of line with what it does.
   - **Where the money goes.** Bounded work (exploring code, a review pass that checks a list) that
     takes a large share on the dearest model is a candidate for a cheaper one; finding bugs,
     security and architecture are not. The report can't say a cheaper model would do as well, so
     propose a trial, never the switch itself; for a review pass, *Model trials* runs one. A
     subagent counts as a review pass when its prompt says to apply the pass's file; one named only
     by its type can be any work, security and simplify reviews included, so read its costliest
     before judging the row. In Codex the name the subagent was given says which pass it ran, or its
     prompt where the log shows it.
   - **Logs that couldn't be read.** Each harness's logs are its own, and an update can change
     them: the costs are too low until `codex_logs.py` knows the new form. Read one of those logs,
     and send the Air Boss what changed as `../fd-refs/self-educate.md` says.
   - **A skill that runs but doesn't log** is a gap in the evidence, not a finding about the skill:
     fix the logging first.
3. Route each fix as `../fd-refs/self-educate.md` says, and say which you made. A cut goes
   through `fd-maintain`'s trim, which checks it with a second model.

## Model trials

A review pass that checks a diff against a list may do as well on a cheaper model, and only trying
it tells. Any report but one on a single skill says when a trial is worth it and how a running one
is going, over days of its own. The user decides twice; the rest is yours. Ask one question at a
time:

1. **"Worth a trial on …"** → ask whether to try it for two weeks, with the passes, their share of
   the spend and what it would save, naming the harness. On yes, give each pass its entry in local
   config's `pass_models`, under that harness's folder name in Flight Deck's `tools/`: as `model`,
   the first name in that line, not the id in brackets, and today as `trial_since`. On no, set each
   to `false`, so it isn't asked again. The next self-review reads the entry, so nothing restarts.
2. **"The trial of … is over"** → show the *Model trials* table and ask which passes to keep on the
   new model, recommending an answer. A pass is worth keeping there when a review costs less, no
   more slipped past, and the findings kept haven't dropped by more than about a quarter. Before
   counting a miss against it, read the miss in the run log: one from a change reviewed before the
   trial, or in another harness, isn't the new model's. A few reviews show whether something went
   clearly wrong, not that the models are equal, so give the counts and say so, and say what a dash
   leaves unknown; under three reviews, recommend going back, since a pass that seldom runs saves
   little. On keep, remove `trial_since`; on going back, set the pass to `false`.
3. **"… has mostly not run on …"** → find out why now, or the trial ends with nothing to compare:
   the sessions didn't follow `pass_models`, or the name starts a newer model the prices file
   doesn't have yet (*Prices*). The same goes for **"… can't be followed"**, where the prices file
   lacks the model.

A trial changes the one harness it's for: each has models of its own, and starts them by names of
its own. Costs can be read in Claude Code and Codex, so trials are suggested and followed in each of
the two, apart from the other. An entry the user asks for under a third harness is followed when a
review runs in it, but no report compares it.

Between the two questions, a running trial isn't worth a line. Say what you wrote each time, and how
to undo it: without its entry, a pass runs on the session's model and can be suggested again. The
report sees this machine's reviews alone, so where `fd-shared-state` shares local config, say with
both questions that the trial also runs on the user's other machines and in the cloud, uncounted.

## Prices

Flight Deck holds no model ids and no prices, since both change as models ship. When the report
names a model with no price, or says the prices are old, look each one up on its vendor's own price
page, never from memory, write it to `~/.agents/local/state/model-prices.json` in the form
`prices.py`'s docstring gives, and run the report again. Set `checked` to today only once every model
in the file has been looked up again. A name ending in " (fast)", or another speed, is that model at
that speed, which has prices of its own: give it an entry beside the standard one, without a
`run_as`.

When no model there has a `run_as` for a harness the report covers, or a new one ships, add each
model the harness can start a subagent on, whether or not anything has run on it, with the name it
starts it by under the harness's folder (`claude`, `codex`) in `run_as`: only those can be suggested
for a trial. `codex debug models` lists Codex's, by their own ids: take the `slug` of each whose
`visibility` is `list`. When the report then names such a model by another id, one with a date at the
end for instance, rename its entry to that.

On `fd-maintain`'s watch nobody may be there to allow a web page, and only the price page of Claude
Code's own models is allowed in advance. When another is needed, or Codex's list, name the models in
the round's summary instead.

The costs are list prices, so they compare one kind of work with another; a subscription or a
negotiated rate bills something else. They cover Claude Code's transcripts and Codex's logs: a
second opinion run with `codex exec` counts as a Codex session, while one run through another tool,
sessions on other harnesses, and tokens a second model used inside a response (an advisor, or a
model that declined before a fallback) aren't in them.

## Sessions on an old copy

`stale_sessions.py <changed file>...` names each running session that last loaded a changed skill
before it changed, so it can be told to re-read; `flight-deck sync` runs it after every push or
pull. A load is the `Skill` tool, a slash command, or reading or writing the skill's `SKILL.md`; a
partial read with a shell command doesn't count, so a session that re-read that way may get a
redundant note, never a missed one. One that only grepped a skill gets one too: sessions read refs
whole with `cat` as often as with `Read`, so a shell lookup can't be told from a shell read. Claude
Code only.

## Capture learnings (self-educate)

Ask once whether the run warrants a durable edit; usually not, said in a line. Then log the run
as `../fd-refs/run-log.md` says.
