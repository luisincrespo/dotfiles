"""The files the skills share have a folder of their own: skills/fd-refs/.

Eight reference files that no one skill owns sat in two skills' folders: seven in fd-deliver's refs/
(breakdown, harness, ledger, self-educate, shared-checkout, sibling-sessions and ticket-status) and
run-log in fd-usage-insights'. Up to seventeen skills read them from there. They're in skills/fd-refs/
now, which has no SKILL.md, so it isn't a skill.

On this machine it:
- moves your companion's own copy of any of them, when it has one, so it still replaces the
  platform's;
- points paths to the old places at the new ones, in your companion, your config, your project
  skills, the roles' notes and inboxes, and the notes of sessions paused for the day;
- commits that in your companion, without pushing.

What it can't do: a session started before it reads the files where they were, and they're gone from
there. The Air Boss catches those up (`flight-deck catch-up`); with no Air Boss, it names them for
you to restart. A mention of a file by its name alone, such as a bare `ledger.md`, stays as it is.
"""

import re

SHARED = "skills/fd-refs/"
OWNERS = {"fd-deliver": ("breakdown", "harness", "ledger", "self-educate", "shared-checkout",
                         "sibling-sessions", "ticket-status"),
          "fd-usage-insights": ("run-log",)}
"""The skill each file was in the `refs/` of."""
MOVES = {f"skills/{skill}/refs/{name}.md": f"{SHARED}{name}.md"
         for skill, names in OWNERS.items() for name in names}
COMMIT_MESSAGE = "Point at the skills' shared files in skills/fd-refs (flight-deck migration 0011)"


def pointed(text: str, rel: str) -> str:
    """@returns the text with its paths to the shared files' old places pointed at the new one.

    The folder they were in and the one they're in now sit side by side, so a path keeps whatever
    came before the skill's name, relative or not.

    @param rel: the file's path, from the root of its folder: a skill's own files name their
        `refs/` from the skill's folder.
    """
    for skill, names in OWNERS.items():
        files = "|".join(names)
        text = re.sub(rf"(?<![\w.-]){skill}/refs/({files})\.md\b", r"fd-refs/\1.md", text)
        if rel.startswith(f"skills/{skill}/"):
            text = re.sub(rf"(?<![\w/.-])refs/({files})\.md\b", r"../fd-refs/\1.md", text)
    return text


def plan(ctx) -> list:
    """@returns the steps that catch this machine's files up with where the shared ones are."""
    steps = ctx.move_files(MOVES, pointed, COMMIT_MESSAGE)
    config = ctx.local / "config.json"
    if config.is_file():
        steps += ctx.rewrite(config, lambda text: pointed(text, ""), "your machine config")
    for folder, what in ((ctx.local / "skills", "a project skill"),
                         (ctx.local / "state" / "roles", "a role's notes or inbox")):
        for path in ctx.text_files(folder) if folder.is_dir() else []:
            steps += ctx.rewrite(path, lambda text: pointed(text, ""), what)
    for note in ctx.paused_sessions().values():
        steps += ctx.rewrite(note, lambda text: pointed(text, ""), "a paused session's resume note")
    return steps + (ctx.started_before(lambda: by_hand(ctx)) if set_up_before(ctx) else [])


def set_up_before(ctx) -> bool:
    """@returns whether this machine had the skills before the move, so a session here can have the
    old paths: it ran earlier migrations, or its skills are still installed without the shared files.
    The folder alone can't say: the installer, run by hand after a pull, puts it there first."""
    skills = ctx.home / ".claude" / "skills"
    return ctx.caught_up_before or (
        (skills / "fd-deliver").exists() and not (skills / "fd-refs").exists())


def by_hand(ctx) -> list:
    """@returns what to tell a user with no Air Boss about the sessions running from before."""
    live = ctx.running_sessions()
    if not live:
        return []
    return [ctx.tell(
        f"these sessions started before this update: {', '.join(sorted(live))}. They look for the "
        "files the skills share where they were. Restart each when it reaches a stopping point: "
        "`flight-deck start` brings the standing roles back")]
