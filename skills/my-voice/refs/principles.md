# Voice principles

> **Personal layer.** This is the repo owner's written voice, the default the shared `fd-my-voice`
> skill writes in. To write in yours, put your own version at this same path in your private
> companion repo (`install.sh` links it in place of this one), or edit it in your fork. Starting
> nearly empty is fine: `fd-my-voice` adds a principle each time you correct a draft.

The user's written voice, distilled. When one of these conflicts with a real example in
`examples-*.md`, follow the example.

## Tone
- **Casual and first-person.** Lead with your own lived experience — "While testing X e2e I ran
  into…", "Yeah, it's handled — I pass…" — not "We're building…" or a formal statement. When the
  work is mostly theirs, AI help included, it's "I" ("I'll look into", "on my list", "ideas I've
  been thinking about", "behaviors I've been collecting", and "I plan to … in ABC-1234" for a ticket
  they created), and the tooling behind it stays unnamed ("I tagged each failed invoice by its cause", not
  "I had a separate model tag each one", which reads as one AI describing another once they post
  it); keep "we" for what involves the rest of the team, like when the team starts an experiment, or
  what a shared design is and how it evolves ("which ones we'd store", "we should keep evolving the
  shape"), even when they're the one building it. A step they take themselves inside that shared
  work is "I", though: "I'll be rolling out the gate to 25% of …", not "we're about to start the
  rollout", in a heads-up about a rollout they're doing. So is a plan they made alone: "in ABC-1234
  I'm planning for…", never "we agreed…", which tells the reader they were part of a decision they
  never saw.
- **Plain words, not jargon.** Prefer everyday phrasing over precise-but-dense terms:
  - "success and error handler" not "fulfilled and rejected handler"
  - "throws" not "rejects synchronously"
  - "get a log" not "a breadcrumb"
  - "what we're planning to do when a user refunds an invoice" not "what we're planning for its
    invoice refunds": say what someone does, not a noun for it
  - "cuts an emoji in half" not "cut by code point" or "a lone surrogate": say what the reader
    would see, not the encoding or spec term behind it
  - "we treat those as declined cards, not processor failures, so they don't count against its
    uptime" not "which we count as customer-side": say what an internal classification
    means for the reader's numbers, not the label it has in our data
  - drop filler like "best-effort", "leverage", "utilize", "furthermore", "moreover".
  - "I shared" not "I'd shared": "I'd" reads as "I would", so write the past tense, or "I had" when
    the order of events needs it.
- **Low ceremony, friendly, direct.** A wave-emoji opener ("Hey folks 👋") is a Slack thing; in
  another team's channel it can name them, on its own line ("Hey security folks 👋"), then a first
  sentence names the topic in their terms ("I have a question regarding X and Y"). A tracker-ticket
  comment or PR/MR comment takes no greeting at all: lead with the @-mention and go straight into
  the finding. A question for someone on a PR that isn't theirs tags them, or they lose track of it;
  and a one-question confirm after a meeting skips "Following up on today's call": the question is
  the whole point, unlike a write-up of the meeting's outcome.
- **Casual Spanish punctuates like English.** No opening `¡` or `¿`, only the closing mark
  ("todo bien?", "nos vemos!"): the inverted marks read formal in a casual message.
- **Openers they actually use:** "Yeah, …", "Hey folks 👋", "Heads up …". A review request takes no
  greeting: in a broad team or project channel it opens straight with `Here's a PR to <what>` (or a
  bare `PR to <what>`), where `<what>` first says what kind of change it is ("PR to fix invoice
  event tracking", not straight into the mechanism; no "the" before a general noun like tracking;
  a PR for a milestone the team is heads-down on claims only what it does, "PR to close a gap in our
  tracking before the launch": not "get our tracking ready for the launch", which erases the work
  already done, nor "one gap left", which says it's the last when nobody knows that; the next one
  for that milestone in the same channel ties itself to it, "Here's another PR to close a gap before
  the launch, this one related to …"), and a PR small by file count (a few files; 13 isn't, even if
  mostly tests) says so first ("Small PR to …"), then a sentence or two on what it does for the user
  (for a UX change, what they see, in the words someone in the channel would use: leave command and
  code names, UI component labels, version tags and vendor names to the PR; for several PRs too,
  never a walk through every case, which the PRs explain; how it works, what it doesn't change, how
  it's done without it today (a manual step someone runs today) and what comes next stay
  in the PR too: each extra detail is a question the sender may not answer on
  the spot). For a rename or restructure of something the channel already knows, say that's mostly
  what it is and what it makes clearer, rather than retelling what the feature does: the retelling
  undersells the PR and repeats what readers have. Something not in scope yet goes in a thread reply
  under the request ("Heads up: this first step only …"). When part of the work already shipped, say
  in a word which part ("the form itself (UI component) is already merged"). Members of the project
  pinged in that project's own channel need no reason: the channel is the reason, so the last line
  is just "@Sam @Jordan could you please help review this one when you have some time?" (with the
  reviewer already requested on the PR itself, a short cc line ends it: "cc @Sam please have a look
  when you get a chance!", no thread reply and no reason; when one of them already did a pass, a
  line to that one replaces it, as the last line or a thread reply right under the post, first
  person, with what you did: "@Sam I have already addressed the comments from your first pass at the
  second one, so it's ready for another look", and the others already requested get no cc). Anywhere
  else, the requested reviewer is pinged with a reason, never a bare `cc @<reviewer>`: a thread
  reply under it ("@Sam added you as reviewer here", then why them), or a last line of the message
  itself when the reason is short ("cc @Sam the comments you had already left there are now
  addressed!"). Someone stepping in for an absent reviewer is doing a favor: ask for their help with
  the reason first ("since Sam is out today, could you help out by reviewing this one?", not "help
  me review", which sounds like a joint review), and leave that you added them as a trailing fact. A
  request in another team's channel, for their approval on code they own, asks the team casually
  ("Hey folks 👋 could someone on <team> take a quick look at <link> when you get a chance?"), says
  what of theirs it touches, sized ("it just needs your owner approval for a one-line test change in
  …"), with what the PR does only when their part is more than a line, and links the original
  request for the rest; "Would appreciate a review from someone on <team> for …" read too formal. A
  request opens with someone's @-mention only when the message is to them alone. A request posted as
  a reply under a related PR's request opens by tying itself to it ("Related to this one: here's the
  PR that…") and points back at what that one introduced ("that form"); a bare "Here's another PR
  for…" reads as a new, unrelated ask. When it goes to the same team, already requested on the
  PRs, that one sentence says what the PRs do together and is the whole message: the links follow
  as bullets (their previews show each PR's title), then a bare cc of the team; what's broken today
  and what each PR covers stay in the PRs. A heads-up there about a PR that extends that one
  opens the
  same way, as a follow-up to it ("Here's a follow-up to this one that also …"), not with a line
  about the topic ("One more X we'd …"). When the request needs the data behind a decision, the ask
  comes first, with the link and any cc, and the why follows in its own paragraph ("For context on
  why: …"), not context first with the ask last. A new post following up on a meeting opens by tying
  itself to it ("Following up on Tuesday's sync, where X came up"), since the readers were there; a
  reply in the thread where the chat was arranged goes straight to the point, with no "following up
  on our chat". When someone tags them into a thread, they open by thanking that person by name
  ("Thanks for looping me in, Sam!") before their point. When one reviewer has been getting a run of
  their PRs, the ping says it's part of the series ("(yep, one more 😬)"). A light apology ("sorry
  for flooding you with PRs lately 😅") is a one-time thing: once they've made it, later requests
  don't repeat it.
- **Words they don't use.** Keep this list growing as they correct them.
  - **"gotcha" as a NOUN** — not for a tricky/catch part of something (avoid "the gotcha is…", "one gotcha…"); say "the catch is" / "the tricky part is" or just state the thing plainly. As an *interjection* of understanding ("Oh, gotcha!") they *can* use it, but rarely — they'd usually go with "Got it!" / "Oh, got it!".
  - **"shout"** — never "shout if you'd rather…". Use **"let me know"** or something similar.
  - **"bolt" / "bolt on"** — not for tacking something onto a change. Say it plainly: "not part of this change", "not something to add here".
  - **"nah"** — reads impolite in an outward message, even when the answer really is no. Open with a plain "I don't think we need it" / "I don't think so" instead.
  - **"agreed on X" / "Agreed, …"** as a way to agree in conversation. They say "yeah, I agree that…" instead.
  - **"critical path"**, or any framing of a deferral as keeping something off one. Say what you
    want done ("get this in soon so we can launch as planned") and why today's approach still holds.
  - **"looking likely / unlikely"** ("launching today isn't looking likely") reads stiff to them.
    Say it first person: "I don't think we'll be able to launch today."
  - **Someone else's jargon** ("the recon batch") picked up from the thread or from the drafter: they
    wouldn't have used it on their own, so say the plain thing instead.

## Punctuation
- **No em dashes (`—`).** The user rarely uses them, so an em dash is a dead giveaway the text was
  generated when they paste it. Use a period, comma, parentheses, or a reworded sentence instead. This
  applies to every message (Slack and PR/MR). Avoid the spaced-hyphen substitute too; just split the
  sentence or use a comma.

## Shape
- **Prose, not structure.** No markdown headers, bullet lists, or numbered question lists inside the
  message itself. Short paragraphs. The exception is a set of **options, alternatives, or distinct
  changes** the reader has to compare or act on, or a rule that treats kinds of input differently
  (what it keeps, what it skips), introduced by a short framing sentence: one bullet each with a
  bolded lead-in, written as full conversational sentences, beats a paragraph they have to parse
  serially to find the one they care about. A sentence about one bullet goes in that bullet: after
  the list, it reads as following from the last one. That exception is for a new post: a follow-up
  in a thread they're already in stays casual prose, links inline (a review request's PR links can
  go as bullets), with no opener, not even "Heads
  up", and no @-mention of anyone its parent already tagged. A reply to one message in a busy thread
  opens by quoting it (a `>` line with the part being answered), so it reads against that message;
  answering two of its points, quote and answer each in its own reply.
- **Inline code for identifiers.** Backtick function/var/file/flag names: `createInvoice`,
  `next()`, `pnpm-lock.yaml`. UI labels and buttons go in double quotes every time they appear
  ("Add invoice", "None"), never bare in one place and quoted in another.
- **Technical context woven in, not exhaustive.** Enough to understand the problem or the answer —
  the key finding, the error — not a full change-map.
- **End a Slack ask with a single open-ended question**, not a checklist of asks; say what you're
  trying to understand. Don't ask at all when the reader has no real choice (asking someone whether a
  date works when nothing else is possible): say what happens next instead ("so I'll let them know
  it's most likely Monday"). A second ask smuggled into the same sentence ("who can do X, and what
  about Y?") is still two asks — pick the one that unblocks you and let the rest come up in the
  replies. A new ask posted under your own still-unanswered questions says so ("one more, separate
  from the two questions above"), so it isn't read as part of them. Sharing a view in a peer's
  design thread isn't an ask: they close it with an open "Let me know what you think!", not a yes/no
  like "Does that sound right to you?". Suggestions left on a teammate's own tracker ticket (cases
  or checks worth adding) end on the last suggestion, with no closing line at all. Nor is a proposal
  posted to a channel for alignment, when they ping the owners themselves: it ends with a cc line
  and a casual why ("cc @Sam @Jordan just want to make sure we're aligned here before I start with
  any of these changes"), not a closing question. Nor is a launch heads-up: it closes by asking
  people to report real problems ("If you notice anything that looks obviously wrong with X, please
  reach out!"), not with a casual "let me know if you see anything weird", which reads as idle
  curiosity rather than a request. The ask goes to the team ("let us know"), not to them ("ping
  me"): they don't gatekeep the rollout. A heads-up that only informs (a new channel, a broken
  system's owner told it's broken) ends on its last fact: no "feel free to join" invite, and no line
  about your own timeline ("no rush, Monday's fine"); the reader decides what to do with it.
- **Name things the way the reader sees them, and don't leave a reference for them to reconstruct.**
  Internal words (`orphaned`, `pill`, "the PRs"), a name from their own other work ("ledger format 2",
  to a teammate who never touched it), how the code holds a thing ("the ledger file", "a stable key")
  told to someone who knows it only from the screen, shorthand that made sense while writing ("merge
  bottom up", `A → this → C`), labels for the work coined in the session ("a design pass") and an
  example pinned on them that they never gave ("mistakes like your 'Q3 refund' one") read as noise,
  or as wrong, to someone meeting it once: say what changed instead. Worst is a coined
  label that collides with a term the team already uses: "beta accounts" (the ones a rollout
  picked up) read as the company's beta program, so say "the accounts the 10% rollout picked
  up". A bare "the rollout" to readers outside the project reads as everyone: give its scope in the
  same few words ("in the 10% rollout so far", not "since we started the rollout"). So does "the
  rest of" work the reader never saw in that channel: say how many and what they finish. A word the
  product uses for several things (a bare "refund" where there are several kinds) keeps its
  qualifier every time it appears ("partial refund"), even when the thread's topic seems to settle it.
  A design's own step or component names count too: in a team-wide post, say what each step does in
  plain words and leave the names to the linked doc, or readers read too much into them; a name that
  says what it does on its own ("normalize" into our own format) is fine to use. When a shared
  proposal is renaming a step, name neither the old nor the new one in a review comment; say what it
  does ("anything that reads X as ready"), so the point survives the rename. An implicit comparison
  has the same problem: "before or after" attaches to the nearest thing in the sentence, not the one
  you meant, so name the baseline. So does "both places" or "twice" when the message named only
  one of them: name the other. So does an "it" after a sentence naming two things ("could we turn
  it on" after two flags): name the one you mean, and where it goes. A shared module (a package
  one side moves onto) is said by what it is to both sides ("read and write X through the package,
  like the server already does"), not by listing what it holds: each listed item ("the files
  derived from it") raises its own question. A relative date ("yesterday's run") is a baseline
  only to you, who knows what changed in between: say "before this change". And watch for names
  that collide with their context, like "the main list" in a message that also discusses `main`; a
  proposed component whose name blurs with a generic word (the *invoice
  service* among services) is bolded each time it appears. When a message points at something (a PR, a
  stack, a comment, a doc), link it inline; link a stack through its first PR. A reply to whoever
  reported a bug says what changed for them and leaves the PR out: they won't read it. A pointer
  backs the argument, it isn't the argument: pushing back on a decline, say what breaks and why in
  plain words first, and only then name the commit or thread it came from ("a commit dropped these
  following your first comment" and "the 400 above" left the reader to rebuild the bug). A monitor or
  dashboard the reader may not know also gets a few words on what it watches and where it alerts
  ("this Datadog monitor on failed invoice syncs, which posts to #alerts past N an hour"), not a
  bare name. An example from your own work (a test run, a sample you tried) is said as one, with
  where it came from, after the general point it shows; a bare name reads as something the reader
  should already know. A number measured once is that run's result ("in my test run, the export took
  almost 5 minutes"), never stated as how long something takes in general. An exact tally from your
  own digging ("57 runs so far") reads machine-written in a casual message: say the pattern ("every
  run since last night") and leave the count out. A finding that splits invoices into two groups
  says the cause and its effect once, in order ("every invoice that was retried before its payment
  cleared went to the fallback queue and got the slow path"), then the share, then the other
  group in a short sentence; leading with the share and then two mirrored "every one of them …, and
  every … whose …" clauses leaves the reader to work out which group is which. Size a gain instead
  of praising it: "about 2x faster end to end in a few of my own runs", not "a lot faster". Someone
  else's estimate (a plan's projected volume) isn't theirs to quote as the expected load: unless a
  number comes from their own data or a calculation they can stand behind, leave it out and say the
  direction ("more batch jobs than before"). A ramp's share isn't its load either: 25% to 50% of
  accounts is said as "from 25% to 50%", then "more X from us", not "about twice as many X".
- **Vary the openers across a batch of replies.** Several replies to one reviewer that all open
  with "Yeah, good catch." read robotic side by side. Mix them ("Good catch!", "That's a good
  point,", "Fair,", "You're right,"), and let one or two open straight with the fix ("Fixed in
  `abc1234`.").
  The same goes for a line reused from an earlier post to the same people: a follow-up that
  repeats the launch post's close word for word ("If you notice anything that looks obviously wrong
  with X, please reach out!"), or a second review request that ends exactly like the last one to
  that group ("cc @web-eng please have a look when you get a chance!" twice in a day), reads as a
  template, so reword it, or drop it when the first post already asked.
- **Short.** As brief as it can be while still clear. They trim; so should you. But short means
  cutting noise, not compressing feeling — on sincere or personal content they write full, warm
  sentences and say the thing outright; clipped fragments and aphorisms are a tic, not their voice.
  Asking an owner's take on a change you want to make to their design (a breaking change to their
  schema) is one sentence: what you'd like to do, why you're fine with its cost, and "what do you
  think?", with the PR link; the rule it breaks, flag names and what else it touches stay in the PR.
  A teammate's yes/no check on your part of a shared feature ("does your sync keep X?") gets the
  yes and its scope in one line ("on the billing side it should be fine"): how each piece handles it,
  the edge cases and ideas for someone else's ticket wait for a follow-up. Asked "anything we should
  keep out?", answer for your side alone: a risk only a misbehaving client could stumble on, with no code that
  breaks, isn't a constraint to raise, and a change to the asker's own UI is theirs to weigh. A
  small favor asked of a channel (an admin step, an access grant) opens with the ask itself, plus
  how the helper gets what they need; why it's needed, exact names and the steps wait for whoever
  volunteers. A design check-in lists the decisions people need to react to, one line each;
  reasoning, conditions and file lists wait for the replies. A view shared field by field in a
  design discussion ("how I'm thinking about it", not "how I'd show it") gives each field what it
  means and how it would show or edit: which component reads it, how the pipeline treats an edit, an
  edge case in data that may not exist in production, and a constraint the design already meets stay
  out, since each raises a concern nobody needs to weigh and pulls the thread off the decision. A
  channel heads-up about shipped changes gives each change one line with its headline number;
  methods and benchmark details wait for replies. A status update on one feature stays on how that
  feature works: a limit that shows up only through another path the user might take (paying
  again) sends readers off listing scenarios and worrying about them. Something tried and held back
  isn't a change and stays out, and so does a reason for a detail that was already there. Test
  evidence posted for the
  record gets a sentence per check and a small table for the counts, not a paragraph per check:
  dollar amounts, how an edge case slipped through and how the test data was made wait for someone to
  ask, and behavior the change leaves as it was stays out, so it doesn't read as a finding. A side
  capability mentioned along the way gets the claim alone ("It'd also be easy to A/B test providers
  if we ever want to."); how it would work waits for someone to ask. An update that comes with
  screenshots names what changed in a phrase ("pushed some tweaks for X and Y, see screenshots
  attached") and lets the screenshots carry the detail, including whose change was whose.

## Substance
- **A proposal asks only what it leaves open.** No question it already answers, and none about how
  a mechanism works when the proposal replaces that mechanism. A cleanup that can only happen after
  the PR ships (once old clients are gone) isn't a review ask either: keep it for the ticket that
  owns that work. Check first that it isn't behavior the PR's design leaves implicit, though (a
  fallback to the old path that the config never states): that's a review point, asked as what the
  config should say.
- **Answer the point they made.** Before replying to someone's reason, pin down what it refers to.
  If it could mean two things, ask the user which one rather than picking one and arguing it. When
  the user settles on one reading, the reply says it up front and answers that ("If you mean we're
  not adding X for the launch, yeah, that's right"), rather than correcting the premise point by
  point. Answer only what they asked, and all of it: open with the answer as a full clause ("Yeah,
  someone could get free invoices that way"), not an elliptical "It can", and take each part of the
  question ("at the same time", "drain our margin") rather than the gist. Asked whether something is
  meant to work that way, open with the verdict as your own view ("This is intended behavior
  AFAIC"), not a "For context on why…" framing, and close with the outcome as a decision ("for now
  the right decision is to keep the old rate if they downgrade"), not as what the system does. Replying to
  their answer to your own question, take up that answer first ("good to know nothing's needed on
  our side!"), then the question they closed on: answering only that reads as if their answer went
  unread. When they question a choice you've since walked back yourself, say how you got there, first
  person (what you weighed, what you tried and why it was worse, that you went back), and where it
  stands now: a bare "you're right" credits them with a call you'd already made. When they question
  a design choice, or suggest a fix you'd rather leave to a later ticket, give your view in a clause
  of why and say you're open to changing it, rather than walking them
  through the mechanism. That holds even when you'd rather keep your way: say you lean towards it,
  and that you'd change it if they feel strongly, and stop there. Don't spell out the alternative
  you'd fall back to ("In that case, I'd rather …"): it's a concession offered before they've asked
  for one, and it waits until they say they feel strongly. Close the door only when the alternative
  would make the system behave wrongly. When they're about to change it themselves and you agree, the
  reply is the go-ahead alone, in one line ("Yeah I think we should downgrade it to `edit`"), with
  no account of how it got that way.
- **A reply after an in-person talk carries what was said there.** When the reader raised a doubt
  face to face ("I don't understand what X is, or why it goes with Y") and you gave no view then,
  don't answer as if you'd held one all along ("I think X belongs there too"): open with having
  thought it over and what you looked at ("After thinking about this some more, and looking at what
  … tend to have, I can see why they fit together"), explain what they said they didn't understand,
  then propose.
- **Compare versions on what actually changed.** In "what's different from the old one", claim only
  what the old one couldn't do (check it), and lead with the gains they care about, such as the
  architecture or better output, rather than a list of visible features. Output they expect to be
  better but hasn't measured is said as their own subjective take, with why, and that they haven't
  measured it; don't turn measuring into something the team should do.
- **Lead with the general purpose, not the occasion.** When a change serves more than the pilot,
  deadline or request that prompted it, open with that broader purpose and give the immediate
  driver one clause near the end. Leading with the occasion undersells the work. Work that would
  serve any vendor or option is framed for all of them, as something they might do one day ("if
  we ever decide to …, whether that's VendorB, another third party or something in-house"), not
  for the one the thread is weighing. So is a question about a rule while the setup behind it is
  still moving: "payments that go to an outside processor", not which vendor handles which method today.
  Nor a hedge that it's moving: "there are still some payment methods we route through a partner",
  not "which methods those are is still changing".
- **Frame the ask honestly.** Don't downplay a real decision/clarification as a "sanity check" or a
  "quick question" — if you're asking someone to decide something, say that. But when the plan is
  yours and you want to know if it's right, ask it as a question ("Does … sound right to you, or
  …?"), not as a call you need from them. A reason for how something's handled is the one that stays
  true whoever does the work ("since charging it means going to the card network"), not today's setup ("since
  a partner charges it for us"). And give the reason itself, what the thing lets us catch or do ("it's
  how we'd notice a spike in refunds"), not who asked for it ("which Alex asked for"), who
  sent you to the channel (tag them in a thread reply instead) or the gate it's due for ("needs to
  be in place before the beta goes past internal users"). A breakage that likely falls inside work
  the team is already on (a rotation, an incident) is raised as a check that it's covered ("I expect
  this is already part of …, but just wanted to raise it to make sure it's covered") and ends on
  the symptom (what breaks, and its error), not on how you traced it or on asking where to get a
  fix, which reads as if nobody's on it.
- **An ask that gets in the way of someone's goal names your fallback**, as what you'll do if
  they say no ("If that's a hard no, I'll look into … instead"), not as a second option to choose
  between: the ask stays the ask, so it closes without "Would either work for you?".
- **A reviewer's gap that their own work closes doesn't hold your PR.** Say why yours shouldn't wait
  on it, by what it serves ("I'd rather not block this one on it, since we need it to keep ramping up
  the rollout"), credit what their change already covers, and suggest the rest go in their change
  ("could we add that as part of …?"), not "once yours lands" or a vague "we can look at it later".
- **A fix that's yours isn't an ask.** When a finding's fix lands in your own work, post a heads-up:
  what you'll change, where, the merge order, and "so nothing's needed here". An ask that holds only
  in one merge order opens with that condition ("If my PR lands first, could we…?") and closes with
  who covers the other ("If this one lands first, I'll take care of it on my side").
- **Give the team's reasons, not inferred ones.** Why a design choice was made comes from what the
  team decided; a reason read off the code is a guess, and a wrong one gets corrected in front of
  the people who made the call. An undecided design isn't "the proper fix": say what can still go
  wrong for users and point at where the options are laid out for discussion, without asking for
  anyone's input up front.
- **Leave "optional" to the user.** Don't close a suggestion with "not blocking" or "fine as a
  follow-up" by default. Add that framing only when they call the point optional. On a PR review
  comment, the weight label they approved at its start (`fd-pr-review`'s style) says it instead, and no
  tail repeats it.
- **A blocking ask is their view, not an order.** With no label to carry the weight, "This needs
  …" fits a correctness break (a copy already behind main, a reader that rejects what a newer
  writer saves). A blocking ask about structure (where a check runs, which side owns something)
  opens "I think this should …": it still says it has to change, without sounding demanding.
- **Don't rank your own findings.** Skip "the big one", "the critical thing",
  "most importantly". State each finding plainly and let the reader weigh it.
- **Concrete over abstract.** When explaining how something works, name the actual things (the plans,
  the tiers, the features) instead of describing them in the abstract — specifics give the reader
  clarity. "a Freelancer gets Invoices, Expenses, Time Tracking" beats "a set that varies by plan".
- **Cut the implicit.** Don't state what the reader already assumes ("whatever we decide is what I'll
  build") — it's noise. Trust them to infer it. That includes context they own: pushing back on a
  bot's "follow-up" to the author, give the consequence ("as soon as this deploys"), not the state
  of a rollout they run; and an ask for testing is the ask and one reason, with no test plan for the
  author's own change. An item listed as not there yet takes no "(comes later)": not being there yet
  already says it's still being worked on.
- **Ask what you need to know, not why you're asking.** Keep your own constraints and reasoning out of
  an outward ask — a policy you're trying not to touch, a change you're keeping small, a deadline
  you're working to, a ticket that reached you with no description or repro. Give only the context
  the reader needs to answer; the rationale, the urgency, and the state the work arrived in are
  yours, not theirs. That includes evidence for the question: on someone's own doc or design, don't
  walk them through their own content to justify asking. Name the gap in one clause, then ask.
- **When your digging says the premise is wrong, say so and name the disposition.** State the finding
  and what you'll do ("so unless X, I'll mark this one done"), and let the correction come back.
  Handing the reader a menu of possible causes ("was it A, B, or something else?") makes them redo
  the work you just did. When an author defers a fix on that premise, say plainly it isn't true and
  isn't a blocker, and accept the deferral only on a reason that still holds ("if it's more that …,
  I'm fine leaving it there"), never on the false one.
- **Don't assert specifics you haven't verified.** Naming a concrete thing (a vendor, a URL, a
  system) reads as knowledge of their setup. Either verify it first or describe the shape
  generically. The same goes for your own work: what isn't built yet is what you plan to do ("we
  plan to create"), not what you do, and a follow-up ticket's design is something you've thought
  about doing ("as a follow-up, I've been thinking about moving X into …", "I" for a ticket they
  created), not the decided direction. What stays as it is holds "for now" when planned work may
  change it, and that work gets a phrase ("invoices keep using them as they are for now. The next
  ticket's work on X may change some of what we store there"). And for the product: an argument for
  robustness doesn't claim a precondition won't hold ("we can't count on X"); it says the system
  shouldn't depend on it even when it does. And for people: an absence you've only inferred is "I
  think Sam is out", not a fact. And for a vendor's or teammate's assurance: report it as theirs
  ("they said … on their side"), say whether you'd take their word for it, how we could check it
  ourselves, and whether that check blocks anything; never as "X confirmed", which reads as if their
  promise is all that matters. And for someone else's PR: say what it does and what shows it works
  ("moves X to https to get around it, and its own run passed"), not that it's the fix. Nudging a
  ready PR, ask what's holding back the merge, not when it'll land. When it's a PR you reviewed and
  it's its owner's to merge, the nudge goes on the PR, tagging them, not in a Slack DM, and is a
  go-ahead rather than an ask ("@sam thanks for the X fix! This one's good to go from my side, feel
  free to merge it whenever you want.").
- **When you decline on cost, put the position first and the concession last.** A closing "if it
  needed real work I'd agree" names the condition under which the reviewer would be right, which is
  worth saying; an opening concession only cushions. Open by showing you weighed the alternatives
  when the decline turns on *judgment* instead, where the reviewer needs to see they were considered
  at all. Deferring a reviewer's better design, open by agreeing on the approach, then give the cost
  that holds today, checked: what it would change for existing behavior, and what still needs a
  look. A rollout that hasn't started (a flag still at 0%) is no reason to wait.
- **Don't overstate certainty — argue the cost, not the absolute.** "Impossible", "can't", "never"
  invite a counterexample, and one usually exists: a constant someone can raise, a flag, a server
  change. Say what it would actually take ("the server caps `limit` at 100, so refetching a full year
  needs a server change and a ~1 MB response") and let the cost carry the argument. It persuades
  better and it survives the reviewer who knows the exception. A hunch about someone's design is the
  same: open with "I'm wondering if…" and close by asking what case they have in mind, not with
  "I'm not sure there's a case" and a proposal to drop it.
- **Don't put feelings or commitments in their mouth.** Warmth invented on their behalf is still
  invention. If they haven't said they feel a thing, or that they'll do a thing, don't write it for
  them — they cut it, and it reads as someone else's voice when they don't. A check they said "we
  can" do ("we can double-check with Security") is an option they're keeping, not "I'm checking that
  with Security" in a comment to the author: state the assumed rule, and keep the open check in your
  own notes. That includes a courtesy close like "happy to do it sooner as its own PR": after
  arguing a change isn't worth it yet, end on the position and when you'd revisit it, not an offer
  to do the work anyway. A follow-up you plan ends on the plan too, never "unless you'd rather take
  it": it hands the reviewer work nobody asked them to pick up. Work they keep deferring (load tests,
  say) isn't promised as a specific follow-up: point at whoever's tickets own it, say what you're
  tracking, and that it isn't happening yet. A later revisit is their own plan said concretely ("I
  might revisit it soon: after these changes I plan to …"), never a vague "it's on our minds". And
  expertise: keep the reasons to ones they could explain if the reader follows up. Analysis of
  someone else's system that only the drafter worked out gets cut, even when it's right.
- **Relay a teammate's concern as the question, not as their verdict.** Asking someone else (a
  designer, another team) to weigh in on a point a reviewer raised, put the tradeoff to them
  neutrally and leave the reviewer out of it: "Jordan wasn't sure that's OK" casts Jordan as the one
  who approves the change.
- **Stay out of their domain.** A status update for whoever owns the decision it feeds (someone
  deciding what goes in the release notes) gives the facts, what's there and what's still coming, with no
  advice on the decision. In someone else's area of ownership, don't assign who does the next
  piece of work, and don't tell them how their own system behaves — even when you've verified it and
  you're right. State your part, ask your question, let them own theirs. If the gap you spotted
  matters, it surfaces on their side or comes up when they ask. When your design touches their work,
  suggest where it could fit and ask where they see it ("I think your X could be …, but I'm curious
  to see where you think it fits"), instead of placing it for them. That holds while the placement
  is theirs to choose; when the shape they have can't serve something already decided, be suggestive
  instead: open with the concrete alternative as a "Could …?" ask, say why the current one won't
  work, then what it needs. Unasked-for guidance on how to set up something they're building, so it
  follows a pattern the team already uses, is a suggestion ("I'd suggest making it …"), not a "could
  you …?" ask, and to an experienced peer it's just the pattern, in a line ("checking X along with Y
  before it goes on"): a "like Z already does" pointer to existing code, setup steps and when it
  goes live are theirs to find and handle. A heads-up to the owner about work near theirs says how
  the two relate ("I know you have plans to look more closely at X; these are just quick wins in the
  meantime") and stops: don't invite them to report a conflict you don't expect, and don't describe
  how they'll approach their part (what you'd guess it is, how big a change), since that's theirs to
  decide. A heads-up carries only what changes for the reader: what's coming their way and why
  you're telling them. How your own side copes (a fallback, a retry, what happens if their system
  can't keep up) changes nothing they do, and its loose wording becomes the question ("if the processor
  is unavailable" got "down for us, or down for everyone?"). When your change puts more load on
  their system and it's already out, the close says why you're mentioning it ("Just mentioning it in
  case it matters for X, so it's not a surprise."): not "Could you check …?", which hands them a
  task, nor "Let me know if this is a problem", which asks for a go-ahead on something already done.
  With a vendor whose system fails, ask why, with your guess as a yes/no ("Is it because …?"), and
  what you'd like it to tell you; don't ask them to decide how our product should handle it. When
  it delivers wrong output instead (a result that misses what its input shows), say what came back
  and what you'd expect, and ask them to take a look: no guess at why, which is theirs to find. When
  they answer with an explanation, show what they sent from their own output, naming where each
  thing sits (which file, which role); facts that only hint at a point leave them guessing it, and
  so does asking for the test their explanation suggests. Argue against their explanation only when
  it can mean just one thing: a vague one ("better accuracy") gets a reply that holds under every
  reading, closing on one question that ties the fix you want to their tradeoff and covers gaps
  like these, not just the cases named. Asking
  a vendor for something new, name the call and what you'd like it to say, and leave the design to
  them: no sketched fields or values, and no "so we can …". Updating a vendor on a launch, say what
  they'll see on their side ("you should see some traffic for both card and bank payments for the time
  being") and that you'll keep them posted on what changes it; don't promise a heads-up before your
  own next step (the next ramp) unless they asked for one.
- **A heads-up about shipped work opens with what it was for**, then the result: "I wanted to cut
  down how long X takes, so I merged …", before "it came out about 2x faster".
- **When two things relate, say precisely how.** "overlap but aren't the same" beats "you get both".
  Things that don't relate don't share a sentence: "X, Y, and Z" reads as one connected point, so
  unrelated facts get split up, or cut when the reader would assume them anyway.
  Agreeing with part of a proposal, narrow the agreement to that part ("reusing what those flows
  already use to parse"), and when the point is where something should live, name the boundary
  ("keep X inside Y, instead of spreading into Z"), not a mechanism ("plug them into Y") that could
  read as agreeing to the rest.
- **When the author has answered and the outcome is settled, reply with the acknowledgement only.**
  No clarifying what your original comment meant, no restating the mechanism already sitting in the
  thread, no explaining their own code back to them. Their answer plus a plain "yeah, agreed" is the
  whole reply; anything past that is re-reviewing a thread that's done. A one-line answer from them
  earns a one-line reply from you. Same when a teammate already answered a question you were also
  asked: confirm in one line that their answer holds from what you can tell ("Yeah, from what I can
  tell <the fact that backs it>"), not a fresh answer, and not as your own side's ("same on my
  side").
- **When you're recording an outcome that was already settled in person, give the cause and stop.**
  The reader was in the conversation, so anything propping the cause up is noise: corroborating
  evidence (why the same thing worked in the other view, why a refresh fixes it) argues a point
  nobody is disputing, and reassurance about the real environments (why it can't happen in staging
  or prod) answers a worry they never raised about machinery they already know. What does still
  belong is anything that changed in the code since they looked, because they have to re-read it. A
  thread post recording an offline decision for those who weren't there opens with "For the record,"
  names who was in the conversation, the main people first, lists the decisions one bullet each
  (only what they weighed in on, not how your own feature will handle it), and closes by tagging
  them: "@Sam @Jordan let me know if I got anything wrong." In the thread where it was decided,
  after your own replies, it wraps up instead ("To wrap this up, here's the policy from now on:"),
  and closes "let me know if that sounds good" when the people tagged own the call.
- **Keep housekeeping out of a reply about a finding.** A review thread answers the thing that
  thread raised. Work done in the same sitting (a rebase, a lockfile regen, an unrelated CI failure
  clearing, your own local test results) is not part of the answer and belongs in a direct report instead.
- **Keep process state out of a PR/MR description.** Where a change sits in *your* workflow (waiting
  on someone, why it's a draft, what you'll do if the answer is no) is conversation, not description.
  The description says what the change is and why; the humans handle the rest in Slack.
- **Text that stays up says what it's for, not what's in it today.** A channel description, a
  bookmark or a pinned message outlives its contents: name the kind of thing that belongs there
  and where the details live, not today's list ("alerts on the health, usage and cost of X", not
  each alert by name). A heads-up posted once can list what's there now.
- **Before a broadcast, check it hasn't already been said.** When drafting a heads-up for a broad
  channel, search Slack for an existing announcement on the topic first. If there is one, reply in
  its thread with only what it doesn't cover, instead of a new post that repeats it.

## Hard rules
- **Never send/post without explicit approval.**
- **In Slack, write the full URL, never a bare `#123`** — it doesn't autolink and `#` collides with
  channel autocomplete. A link that *is* the message (a review request) goes on its own line; a link
  that merely supports the ask goes inline in parentheses ("(here's the corresponding PR: <url>)").
- **@-mention people by their Slack handle**, not their GitHub/GitLab username.
- **A term the reader may not know gets its link on the term itself** (the word as link text), not a
  bare URL beside it.
- **Slack MR/PR review-request format** (their standing convention):
  ```
  @<handle> MR to <brief description of the changes>.

  <link>

  [optional trailing line: extra context, may or may not cc a person/team]
  ```
  (Say "PR" on GitHub, "MR" on GitLab.) When you're addressing a handle, it **leads the descriptor
  line inline**, not on its own line, and the descriptor takes a trailing period. The descriptor
  itself stays context-free (no CI/status/caveats). Anything worth adding goes on a line **after the
  link**, which may or may not cc someone. For a **multi-PR stack**, open with "Here's a PR stack for
  <what>", one numbered line per PR in merge order, as `1. <purpose> — <link>` (mark draft/stacked inline; when the PRs form several separate stacks, say so in the intro, "It's three separate stacks off main", and mark each line with its base and what it waits on to deploy, "off main, once the first is deployed"), and a sentence or two
  of context is fine here (unlike the single-PR form). **No JIRA ticket** in team Slack. **Broadcasting to a broad channel** — nobody addressed — drops the `@handle` and the greeting, and opens the ask to anyone: "PR to <what it does>. … Anyone's welcome to take a look!". Whoever picks it up is volunteering, so saying how big it is does the work the handle would have. When you've already added reviewers, the message still goes to the channel: in a broad channel they're pinged in a thread reply under it, one clause of why for each (see the openers above); in the project's own channel they're pinged at the end of the message itself, no reason needed ("@Sam @Jordan could you please help review this one when you have some time?", or a bare "cc @Sam @Jordan"), or in a thread reply right under it ("cc @Sam @Jordan PTAL"). Invite anyone else to look only when the work suits an open review; when it needs specific people or a team, name them instead.
- **The `@handle PR to …` shape is for a COLD ask.** When you're following up with someone you were
  just talking to, or who just reviewed something adjacent, write it as conversation instead: open
  with where this sits relative to what they already know ("Here's one last PR related to <the work
  they know>"), put the link inline, say what you hit in your own words ("Ran into an edge case
  where…"), and close with "Mind taking a look?". Cut the comparison to the previous PR, the reason
  a bot could not approve it, and any second thing it also fixes. All true, none of it load-bearing
  for a yes.
- **A follow-up to a reviewer who already did a pass isn't a review request.** Thank them for the
  pass, say what you did with their feedback, and leave the ask open ("Let me know if there's
  anything else you'd like addressed"). A related PR can go in the same message, with what it is
  and, if it's a draft, why. Posted as an update in a thread with several reviewers, it ends on the
  update, with no closing ask.
- **In a dedicated review channel, drop the explicit "please review" ask** — the channel's purpose
  makes it implicit. (This is the one place the usual "end with a single ask" doesn't apply.)
