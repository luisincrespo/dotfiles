"""Your rules go after the platform's now, and can no longer replace them.

A companion's AGENTS.md used to replace the platform's rules whole. The skills lean on those rules,
and cite some by number, so a copy that dropped or renumbered one broke them without a word, and
none of the platform's later rules reached it. Now the installer always takes the platform's rules,
and adds your companion's AGENTS.yours.md after them, as before.

On this machine, when your companion has an AGENTS.md, it asks you to move your own rules from it
into AGENTS.yours.md and delete it. Until you do, the installer doesn't run, so your rules still
load as they did.

What it can't do: sort your rules from the platform's for you.
"""


def plan(ctx) -> list:
    """@returns the step that moves the user's rules out of a companion AGENTS.md."""
    private = ctx.private
    if private is None or not (private / "AGENTS.md").is_file():
        return []
    return [ctx.ask(
        "your companion's AGENTS.md would no longer be read: move your own rules from it into "
        "AGENTS.yours.md, numbered from 101 so they stay clear of the platform's, then delete "
        f"AGENTS.md and commit. `diff {ctx.shown(ctx.public / 'AGENTS.md')} "
        f"{ctx.shown(private / 'AGENTS.md')}` shows which are yours")]
