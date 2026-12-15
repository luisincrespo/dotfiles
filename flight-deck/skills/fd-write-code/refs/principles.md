# Principles for writing code

> **Personal layer.** How the user wants code written, one line each. Most cite the review pass (or
> ref) that checks them in depth, which is where the detail lives; one with none is checked only by
> the general correctness review. To use your own, put your version at this same path in your
> private companion repo (`install.sh` links it in place of this one). `fd-write-code` adds to it
> when you correct code it wrote.

1. **One job per unit.** A function, module or component does one thing, and UI, data and side
   effects live apart. A unit doing several is worth splitting when that makes a change or a test
   easier, not by rule. → [`architecture.md`](../../fd-self-review/passes/architecture.md)
2. **Extensible for what's coming, not for hypotheticals.** Leave seams where the ticket, the
   project or the stack says change is on the way, and nowhere else.
   → [`architecture.md`](../../fd-self-review/passes/architecture.md)
3. **Testable by construction.** Logic stays pure and apart from I/O, and dependencies are passed
   in. Tests check behaviour, not implementation, each laid out as Arrange, Act, Assert. Code that
   recognizes an item by some of its fields (across a refresh, or between two lists) is tested both
   ways: it still matches once its other fields change, and no other item matches once it comes to
   share those fields. Widening a match key fixes the first and can cause the second. A test for a
   fix or a rule fails with that code removed: walk its fixture through the code without it before
   keeping it, since a fixture that never reaches the case passes either way.
   → [`claims.md`](../../fd-self-review/passes/claims.md) *Protection*
4. **Start from the closest existing example, with judgment.** Reuse before writing new, and match
   how the surrounding code does things: a way that's better on its own but unlike everything
   around it usually costs more than it saves. Don't copy what's clearly wrong, though, such as a
   bug, a deprecated API, a pattern the repo is moving away from, or something a pass would flag.
   Write it right, say in the PR why it differs, and leave fixing the old code to a follow-up
   (principle 5). → [`architecture.md`](../../fd-self-review/passes/architecture.md),
   [`conventions.md`](../../fd-self-review/passes/conventions.md)
5. **The smallest change that does the job.** When the change alters how one reader derives a value
   that others must agree with, the job includes moving those readers too. No drive-by fixes; those
   become their own PR or a follow-up. That includes folding existing copies into a new shared
   helper: a few lines repeated in callers the change doesn't need cost less than pulling those
   files into its diff. → [`breakdown.md`](../../fd-deliver/refs/breakdown.md)
6. **Every state the user can reach**, not only the success path. When one consumer of a shared
   pool picks before another (dedup, each item used once), decide what the second gets when the
   first takes everything it would have had.
   → [`ux.md`](../../fd-self-review/passes/ux.md)
7. **Handle errors where they can be acted on**, and let the rest propagate. Never swallow one
   silently, and handle them the same way throughout. Resilience is bounded: a failure that's rare
   and already fails cleanly (nothing lost or left behind, a retry recovers) gets no new handling,
   now or as a follow-up. Add it when the failure would lose data, leave spend or resources behind,
   open a security gap, or reach users often enough to notice.
   → [`architecture.md`](../../fd-self-review/passes/architecture.md)
8. **Make it observable.** From the signals it leaves, someone can tell how it's used and how it
   behaves: usage events for what the change is meant to move, traces that follow a request across
   services, and logs and error reports that say what failed. Signals use the repo's existing way of
   reporting them, and report what actually happened, not what was attempted.
   → [`observability.md`](../../fd-self-review/passes/observability.md)
9. **Names use the domain's own vocabulary;** a name that needs a comment is the wrong name.
   → [`any-language.md`](../../fd-self-review/passes/personal-conventions/any-language.md)
10. **Types say exactly what's allowed:** no `any`, non-null assertions or casts to make it compile.
    → [`typescript.md`](../../fd-self-review/passes/personal-conventions/typescript.md)
11. **Know where user data goes:** what's stored, logged or sent, and how it's deleted.
    → [`customer-data.md`](../../fd-self-review/passes/customer-data.md)
12. **Comments carry only what the code can't say.**
    → [`written-docs.md`](../../fd-self-review/passes/written-docs.md),
    [`any-language.md`](../../fd-self-review/passes/personal-conventions/any-language.md)
13. **When determinism matters, hand the step to a command or script.** A model following
    instructions decides well but writes exact formats, escapes and state changes unreliably, so
    give the exact part to code it runs and keep the judgment in the prompt.
