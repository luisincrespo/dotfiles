# Logging a run

Read at the end of a skill's run, beside its learnings step. Every run gets one line, even when
nothing bit and nothing slipped: that's how a reader tells "no rule mattered" from "nothing was
logged". A skill that runs for days, a watch or a standing role, logs each unit of work it finishes
(a round that landed something, a request handled) and skips the ones where nothing happened. Under
`fd-deliver`, each stage logs its own run and `fd-deliver` logs its own: a line isn't handed up the
way a lesson is. A skill read inside another's run, such as `fd-write-code`, logs nothing itself:
its rules' hits go on the line of the skill that was running.

Write it with `log_run.py`, in the `fd-usage-insights` skill's folder (`../fd-usage-insights/` from
the running skill's), which gets the format right:

```shell
../fd-usage-insights/log_run.py --skill fd-pr-review --repo github/<owner>/<repo> \
  --target <PR or branch> \
  --hit "fd-pr-review/SKILL.md" "When the PR belongs to a project, its other sessions" \
        "asked the area's owner before showing round 1" \
  --miss user "the draft opened with an offer to the reviewer" "fd-my-voice/refs/principles.md" yes
```

**A hit** is a rule that changed what this run did: without it, you'd have done something else or
missed something. A rule you'd have followed anyway isn't one. Name its file relative to the
skills folder (`fd-self-review/passes/cost.md`; `AGENTS.md` for a global rule), and the rule by its
bold lead-in, else its first words, copied exactly so a search of that file finds it.

**A miss** is something in this run that went wrong and got caught: by the user (a correction), a
reviewer, CI, or this run itself, late (`self`). Name the file whose rule or check should have
caught it, or `""` when none covers it, and say whether it was captured: an edit made, or a lesson
handed up to `fd-deliver`, both count. Only the run it surfaced in logs it, so a skill that called
another logs only what that one didn't: `fd-deliver` what no stage did, `fd-pr-review` what its
`fd-my-voice` drafts didn't (one correction logged by both counted twice, Dec 8). A miss nothing
covers and nobody captured is the most useful line in the log: a lesson not yet written.

Keep each `what` and `changed` to a line, with no secrets or customer data.
