"""maintain-dotfiles is now fd-land: the skill that lands Flight Deck's repo and its companion.

It was named for one person's dotfiles and said it wasn't part of the flight deck, yet the Air
Boss's fd-maintain watch runs it every round, and every user's Air Boss needs it to land what it
writes. It's Flight Deck's now, with an fd- name like the rest: `/maintain-dotfiles` is
`/fd-land`.

On this machine it:
- renames the skill in your private companion (a `skills/maintain-dotfiles/` folder, and the name
  in its files) and commits that there, without pushing;
- renames it in ~/.agents/local/config.json, your project skills, the roles' notes and inboxes, and
  the notes of sessions paused for the day, after a backup.

The installer then removes the link under the old name. What it can't do: sessions already running
still know the old name, so restart them.
"""

import re
import subprocess
from pathlib import Path

OLD, NEW = "maintain-dotfiles", "fd-land"
COMMIT_MESSAGE = "Rename maintain-dotfiles to fd-land (flight-deck migration 0005)"

_WATCH = re.compile(rf"(?<![\w-]){OLD} watch\b")
_NAME = re.compile(rf"(?<![\w-]){OLD}(?![\w-]|\.[A-Za-z])")  # not a file named for it


def rename_text(text: str) -> str:
    """@returns the text with the landing skill's old name replaced by its new one.

    "the maintain-dotfiles watch" is older still: that watch became fd-maintain's (migration 0001),
    so the phrase takes fd-maintain's name rather than fd-land's.
    """
    return _NAME.sub(NEW, _WATCH.sub("fd-maintain watch", text))


def text_files(folder: Path) -> list[Path]:
    """@returns the UTF-8 text files under the folder, skipping git's own."""
    found = []
    for path in sorted(folder.rglob("*")):
        if ".git" in path.relative_to(folder).parts or not path.is_file() or path.is_symlink():
            continue
        try:
            path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        found.append(path)
    return found


def plan(ctx) -> list:
    """@returns the steps that bring this machine's layer up to fd-land's name."""
    steps = companion(ctx)
    config = ctx.local / "config.json"
    if config.is_file():
        steps += ctx.rewrite(config, rename_text, "your machine config")
    for folder, what in ((ctx.local / "skills", "a project skill"),
                         (ctx.local / "state" / "roles", "a role's notes or inbox")):
        if folder.is_dir():
            for path in text_files(folder):
                steps += ctx.rewrite(path, rename_text, what)
    for note in ctx.paused_sessions().values():
        steps += ctx.rewrite(note, rename_text, "a paused session's resume note")
    live = ctx.running_sessions()
    if live:
        steps.append(ctx.tell(
            f"these sessions started before the rename and know {OLD}, not {NEW}: "
            f"{', '.join(sorted(live))}. Stop each (`claude stop <name>`) and run `flight-deck "
            f"start`, which resumes the standing roles; or tell it the skill is `{NEW}` now"))
    return steps


def companion(ctx) -> list:
    """Rename the skill's folder in the companion and its name in the companion's files, and
    commit that there."""
    private = ctx.private
    if private is None:
        return []
    old, new = f"skills/{OLD}", f"skills/{NEW}"
    if (private / old).is_dir() and (private / new).exists():
        return [ctx.ask(f"your companion has both {old}/ and {new}/: fold the first into the second, "
                        "then run `flight-deck migrate`")]
    move = (private / old).is_dir()
    rewrites = []
    tracked = set(subprocess.run(["git", "-C", str(private), "ls-files", "-z"], capture_output=True,
                                 text=True).stdout.split("\0"))
    for path in text_files(private):
        rel = path.relative_to(private).as_posix()
        if rel not in tracked:
            continue  # what git ignores, or hasn't been given, isn't the companion's to commit
        if rel.startswith(".githooks/"):
            continue  # the installer copies the platform's hooks over these
        if rename_text(path.read_text(encoding="utf-8")) != path.read_text(encoding="utf-8"):
            rewrites.append(rel)
    if not move and not rewrites:
        return left_uncommitted(ctx, private)
    touched = ([old] if move else []) + rewrites
    dirty = [p for p in ctx.local_edits(private)
             if any(p == t or p.startswith(t + "/") for t in touched)]
    if dirty:
        return [ctx.ask(f"your companion has uncommitted edits in {', '.join(sorted(dirty))}, which "
                        "this renames: commit or stash them, then run `flight-deck migrate`")]
    steps = [ctx.auto(f"companion: renamed {old}/ to {new}/", lambda: ctx.git_mv(private, old, new))] \
        if move else []
    for rel in rewrites:
        # Steps run in order, so the file is found where the folder move above put it.
        moved = new + rel[len(old):] if move and rel.startswith(old + "/") else rel
        steps.append(ctx.auto(
            f"companion: {rel}: renamed the skill it names",
            lambda m=moved: ctx.write(private, m,
                                      rename_text((private / m).read_text(encoding="utf-8")))))
    steps.append(ctx.auto("companion: committed the rename (not pushed)",
                          lambda: ctx.commit(private, COMMIT_MESSAGE)))
    return steps


def left_uncommitted(ctx, private: Path) -> list:
    """Commit the rename an earlier run made in the companion but couldn't commit, such as when a
    hook refused it.

    Without this, running `flight-deck migrate` again, as the failure says to, would find nothing
    left to rename and record the migration with the rename uncommitted. Only an edit that is
    exactly the rename counts; any other is the user's, and stays as it is.
    """
    ours = []
    for rel in ctx.local_edits(private):
        was = f"skills/{OLD}/{rel[len(f'skills/{NEW}/'):]}" if rel.startswith(f"skills/{NEW}/") else rel
        before = subprocess.run(["git", "-C", str(private), "show", f"HEAD:{was}"],
                                capture_output=True, text=True)
        try:
            now = (private / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        renamed = was != rel or now != before.stdout
        if before.returncode == 0 and now == rename_text(before.stdout) and renamed:
            ours.append((rel, was))
    if not ours:
        return []

    def commit() -> None:
        for rel, was in ours:
            ctx.write(private, rel, (private / rel).read_text(encoding="utf-8"))
            if was != rel:
                ctx.remove(private, was)
        ctx.commit(private, COMMIT_MESSAGE)

    return [ctx.auto("companion: committed the rename an earlier run left uncommitted (not pushed)",
                     commit)]
