"""Your rules go after the platform's now, and can no longer replace them.

A companion's AGENTS.md used to replace the platform's rules whole. The skills lean on those rules,
and cite some by number, so a copy that dropped or renumbered one broke them without a word, and
none of the platform's later rules reached it. Now the installer always takes the platform's rules,
and adds your companion's AGENTS.yours.md after them.

On this machine, when your companion has an AGENTS.md, it asks you to move your own rules from it
into AGENTS.yours.md and delete it. Until you do, the installer doesn't run, so your rules still
load as they did. When the file is a copy of the platform's rules as they are now, there's nothing
of yours to lose, so it only tells you to delete it.

What it can't do: sort your rules from the platform's for you.
"""


def plan(ctx) -> list:
    """@returns the step that moves the user's rules out of a companion AGENTS.md."""
    # Wherever the installer looks, a repo or not: it reads the folder, not git.
    rules = ctx.private_folder / "AGENTS.md"
    if not rules.is_file():
        return []
    platform = ctx.public / "AGENTS.md"
    if rules.read_text(encoding="utf-8", errors="replace").strip() == \
            platform.read_text(encoding="utf-8").strip():
        return [ctx.tell("your companion's AGENTS.md is a copy of the platform's rules, and isn't "
                         "read now: delete it")]
    return [ctx.ask(
        "your companion's AGENTS.md would no longer be read: move your own rules from it into "
        "AGENTS.yours.md, numbered from 101 so they stay clear of the platform's, then delete "
        "AGENTS.md. Leave out the ones you copied from the platform's, which it still has, though "
        f"perhaps renumbered or moved into a skill since: `diff {ctx.shown(platform)} "
        f"{ctx.shown(rules)}` shows what differs now, and `git -C {ctx.shown(ctx.public)} log -p "
        "-- AGENTS.md ':(top)AGENTS.md'` how the platform's changed")]
