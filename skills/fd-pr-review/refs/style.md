# Review style

> **Personal layer.** This is the user's own review style: what's worth a comment, where comments
> go, how they read, and how drafts are shown to them. `fd-pr-review` reads it before every round;
> its steps are the shared machinery, and this file is the taste. To review your own way, put your
> version at this same path in your private companion repo (`install.sh` links it in place of this
> one), or edit it in your fork. `fd-pr-review`'s self-educate step keeps it current from your
> corrections.

## What's worth a comment

- Organize findings by theme ("hooks", "naming", "misc nits") rather than one flat list. Tag each
  with conviction (recommend / borderline / nit) and whether it's blocking (usually nothing is). A
  break of a rule the code states but nothing checks is blocking even when nothing fails yet: the
  first change that relies on the rule is the one that breaks.
- Missing or wrong documentation for telemetry the change adds or changes (a span's attributes in
  the semantic conventions, an event's row in the data-handling doc) is blocking: dashboards and
  monitors are built from those docs, and nothing fails when one is missing or stale.
- Give a recommendation, not a survey of options.
- When the PR moves duplicated code into its shared home (a package the other copies will switch
  to), ask for a fix in the shared copy only. The copies it replaces go away when their callers
  switch, so asking the author to change them too widens the PR for code about to be deleted.
- Follow-up work a review turns up (a metric, a dashboard, a cleanup, an older bug in the code the
  PR touches) is asked of the author: in this PR when it's a quick win, in its own PR when it's a
  separate concern or reaches past the PR's code. Don't file it yourself, or offer to have the
  user's own sessions do it.
- Cut a finding that asks one path to behave differently from what the surface already does on
  every other path (one entry point skipping a save the rest make): the special case costs more
  than the drift.
- A value copied into code from config the code doesn't read (an infra setting, another service's
  limit) is a recommend, not a nit, when someone acts on it: it goes stale silently the day the
  source changes.
- A change that puts one area's PRs through another area's whole CI (an agent-only change now
  running the server workflow) is blocking even when nothing fails: every later PR in that area
  pays for it. Argue it from that cost, not from which open PRs happen to hit it first.
- A rare edge case with a cheap, correct fix still earns a comment: correct beats "rare enough".
  Argue it from the rule the code breaks (every other path does X, this one doesn't) and how cheap
  the fix is, not from scenarios, which invite "that's too rare to matter". Keep it to one ask, so
  it doesn't become a debate with another reviewer. It earns the comment, not a hold on approval:
  when the author passes on a consistency fix with no reachable harm today, approve and defer it.
  One that only bites if another open PR merges first (both bump the same version) stays in your
  notes until that PR has merged.
- On a flow nobody has designed yet, ask only for correctness and permissions on the paths that
  exist, and leave the behavior open in a sentence ("We haven't really decided how X should work
  yet, so…") instead of proposing it. The same goes for structure: a boundary or ownership ask
  whose reason rests on how the user's own next work will be shaped (which side owns some state)
  waits for their direction, and goes to the ledger as deferred while that's open. A ticket's
  "open" can be behind the user, so ask them for the direction first; when they know it, the
  comment states the gap against it instead. When the author moves a fix to a later PR, ask that it
  also cover the related paths rather than asking for changes now.
- A real speedup with a cheap, verified fix earns a comment, even when the author already planned
  for the slow path: it leaves the code in a better state. Cut only a change that's purely a nicer
  way of writing the same thing. Work out how much it actually changes before deciding which it is.
- Stay out of a design disagreement between the author and another reviewer. When the implementation
  is correct either way, help unblock by approving, not by siding or proposing a middle ground.
  Another reviewer's or bot's open thread holds your approval only when you'd want it fixed yourself
  to be comfortable with the change (a verified bug, a real authorization gap, red CI); the rest is
  theirs to settle with the author. Once the code fixes their asks, their re-review isn't worth
  waiting for either, as long as you're sure the fix covers the issue they raised; until then,
  their approval is what you wait for.
- Leave the author's deliberate choices alone (one they documented, or rewrote the code to match)
  unless it leaves an obvious risk or hole in the system. A draft that a later push settled that way
  gets dropped, not posted. A departure from a design the user built (an extension seam of theirs
  reused the wrong way) is the exception: the ask is the design itself, not a test that guards the
  departure.
- Leave the author's ticket housekeeping and process steps to them (a closing keyword, which ticket
  tracks a follow-up, a sign-off a `CLAUDE.md` asks for, like a policy-team review): asking about it
  reads as micro-managing, and they usually know the house conventions better. Ask for the substance
  (accurate wording) instead, and the process only when the change is genuinely risky. A known gap a
  backlog ticket already owns (a cleanup nobody has built yet) isn't worth a doc line either: note
  it against that ticket instead.
- A heads-up that asks nothing of the author on this PR, and mostly says how the user's own later
  work will fit with it (what their next PR adds, how a planned ticket consumes it), isn't posted:
  it's for the user and their next work, so it goes where that work reads it (its design doc or
  ticket). When the author left an open question about it (their description asks to agree a
  shape), answer only that, in a line.
- A test comment earns its place when it adds coverage that would otherwise let a bug back in, when
  the test doesn't actually verify what it claims to, or when it's prone to flakiness. Cut one that
  polishes an assertion's style or a test's name. For an invariant that breaks silently (an option
  order, a default), ask for that test rather than a code comment, which only warns.
- Skip a comment or follow-up whose point CI will lead the author to anyway (a test that simply
  fails, a type error in the code the comment is about, a check green only because it ran before the
  base moved, which their next push reruns): they'll notice. Raise it only when nothing in CI points
  there, or when the head could merge first. An author who's actively pushing gets the same room
  for a push that dropped earlier fixes: wait for them to notice it.
- A PR that merged before the review lands keeps only what users would hit once it goes live, raised
  on the open PR or ticket that carries the work on; edge cases, polish and low-harm hardening
  (security included) get dropped, since a merged PR's threads get lost. When the author already
  acked it ("X is coming"), even a blocking ask is theirs now: trust it and carry nothing over.
- A type that looks like a compile-time check but checks nothing (a union that collapses to
  `string`, next to maps that `satisfies` the same list) is non-blocking, not a nit: the code
  relies on the compiler there, and nothing fails when the list changes.
- JSDoc-coverage and import-style nits are low-priority: they tend to get cut, so keep them last and
  brief. Two kinds aren't nits and earn a short non-blocking comment: a second copy (a new helper
  that duplicates an existing one, a doc repeating a list the code declares), which drifts; and a
  comment the change left saying something false on a path that runs today, which misleads the next
  reader. One that turns false only once unbuilt code lands gets cut: it reads as a puzzle.

## Where comments go

**Inline comments only.** No review body, no top-level summary comment, unless a point genuinely
can't attach to a specific line (rare). Cross-cutting points (e.g. a naming scheme) get anchored on
the most relevant single declaration line. No Request changes review either, even for a blocking
comment: it reads as pedantic. The comment's wording carries the weight, and the approval waits
until it's addressed.

## How drafts are shown to the user

When the user hasn't read the code, open with two plain sentences on what the PR does, and note
under each draft, without identifiers or terms they'd need defined (say what a component is for
beside its codebase name, not in place of it: a paraphrase alone reads as a different thing to
someone who knows the domain; and another PR by what it does and how it collides with this one,
never by its number alone, even one of the user's own), what breaks and for whom (walked through as
one concrete case when it takes a sequence of events), so they can judge it and answer the author.
Pitch those drafts at the depth they can defend in a reply: the ask, one reason, "I think" where
you're inferring, and fix code held back until the author asks. A reply draft in a re-review, and a
decision put to the user, get the same note: what the reply or the earlier call says and rests on
(whose call, and when), in plain words, what the code does now, and what each answer would change,
since the user hasn't read the thread either.

A draft revised after their feedback is shown with its note again, not as bare wording: they decide
on the new version with what it rests on in view.

Show one round per message, two or three drafts at most, and wait for the user's call on it before
showing the next: a whole review in one message is too much to decide on at once. The first opens
with what the PR does and a one-line list of the rounds to come; the pass list and the notes for
the user (cut findings, CI, overlapping PRs) come after the last round, kept short.

## How comments read

**Concise, human voice.** Short words, no AI-thoroughness, no "why this approach vs that" essays.
Phrase as suggestions or questions ("Could we…", "Small thing:", "Worth picking one…"). It should
sound like the user typed it, which the `fd-my-voice` skill's ground truth is for.

- **Label the lighter weights**, in bold at the start, so the author doesn't have to read them off
  the tone: **Non-blocking:** (worth doing, and when is the author's call) or **Nit:** (take it or
  leave it). A blocking comment carries no label, which reads too strong: its wording says it has
  to change, by the problem it names and an ask that isn't optional. A question that only asks for
  an answer goes unlabeled too, and so does a reply in a thread. Every draft shown to the user still
  names its weight, blocking included, and it's the one the user approved for that finding in the
  round; never a default picked to soften a point.
- Lead with the ask, then the problem as someone using it would see it; keep the mechanism (which
  component or query causes it) to a clause, or the comment reads as being about whatever you named
  first. When several flows show the problem, show it through the one the product is moving to, not
  one being retired. Stick to problem and fix against the current code, and leave out the PR's own
  history ("the first commit did X") and behavior that's working as intended. Give it the ask and
  one reason. What you checked to be sure of it (an exception filter, another PR, how many call
  sites do the same), and why nothing has caught it yet (CI hasn't run, the PR is a draft), goes in
  your notes to the user, not the comment: a stack of cross-references reads as an audit report, not
  as something the user wrote. After drafting, do a trim pass: cut hedges, qualifiers, and idiom
  doing rhetorical rather than factual work ("that lands", "fair enough", "something smaller
  underneath", "reads as incidental"). Open an acknowledgement with the plainest words ("Got it,
  makes sense.").
- No shorthands or jargon. Write the word out ("Is this intended?", not "Q:"), and name the actual
  file or element instead of an acronym or a vague pointer: a permalink to the code you mean, not
  "like the table does". The PR's own terms count too (a type or test name the author coined): the
  user has to defend the comment, so say what the term means instead. Where the product is itself
  an agent, say which agent a point is about: the coding session following a developer skill, or
  the product's own model.
- For a doc-comment suggestion (a `//` line documenting an export or interface member), the reason
  is that code documentation follows the language's own doc-comment format, so keep the suggestion
  even when the text is already good. Not IDE hover (most code is written through agents), and not
  "to match the convention".
- For non-trivial suggestions, include a **code example as a proper fenced block** (not inline),
  using the PR's own variable/type names so it drops in. When a finding hinges on two
  conditions/values that must agree, or two parts of the change that contradict each other (a
  fixture and the spec it's graded by), quote both, each as its own bullet: naming them abstractly
  ("the predicate", "the facts definition") makes the reader reconstruct them.
- Every comment must **stand alone**. Don't say "per the note above": inline comments have no
  reliable order, so **link** to the other comment via its `#discussion_r<id>` URL instead. It also
  means no vocabulary you coined while working the problem out: name the real symbols ("the
  `OpenCoordinatorAgent` and `MessageAgent` commands"), not a shorthand the author has never seen
  ("the two halves of the compound"). When two of your comments offer alternative fixes for the same
  problem, say in one of them which you'd pick and link the other ("This is the one I'd go with: …
  so the X from [this comment] wouldn't be needed"). A conditional like "if we go this way" leaves
  them reading as two conflicting asks.
- When a finding rests on an assumption about intent or coupling you haven't confirmed, default to
  a question, not an assertion ("Is this meant to…? If so…"). That includes removing something that
  looks unused: ask "Do we need X?" before "Could we drop X?", and a gap the repo's other code
  shares (tests other scripts also leave out of CI): ask whether it's left out on purpose rather
  than asking for the change. Skip the question when the fix is worth having whatever the answer
  (a shared tool working for every runner it reaches): lead with the ask.
- On a product or UX concern, assume the author may already have design input: ask to revisit and
  say which option the user prefers, rather than asking them to loop someone in. When the project's
  own design guidance already settles it, don't argue the guidance, but still voice the user's
  preference once, as a soft question framed as their own take on the UX. When accepting a
  decision, credit its reasoning, not who proposed it. A regression of something users rely on is a
  concern to work around before shipping, worded as one, not a question.

## Examples of the target style

> Could we pull this dismissal logic into a hook, e.g. `useVisibleQuestionnaire(message)` that
> returns the card or `null`? It'd be easier to test on its own. Keep it a plain derivation (not
> a `useEffect`) since it's just deciding visibility. Something like:
> ```ts
> function useVisibleQuestionnaire(message: AssistantResponse): AskUserQuestions | null { … }
> ```

> These `useCallback`s aren't buying anything right now. `onSubmit` comes in as a new inline
> arrow each render, the hook returns a fresh object every render, and the card isn't memoized —
> so nothing downstream stays stable anyway. I'd just drop them to keep it simple.
