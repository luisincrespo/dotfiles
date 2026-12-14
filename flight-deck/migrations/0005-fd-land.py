"""maintain-dotfiles is now fd-land, the skill that lands changes to Flight Deck and your companion.

It was named for one person's dotfiles and said it wasn't part of Flight Deck, yet the Air Boss's
fd-maintain watch runs it every round, and every user's Air Boss needs it to land what it writes.
It's Flight Deck's now, with an fd- name like the rest: `/maintain-dotfiles` is `/fd-land`.

On this machine it:
- renames the skill in your private companion (a `skills/maintain-dotfiles/` folder, and the name
  in its files) and commits that there, without pushing;
- renames it in ~/.agents/local/config.json, your project skills, the roles' notes and inboxes, and
  the notes of sessions paused for the day, after a backup.

The installer then removes the link under the old name. What it can't do: sessions started before
it still know the old name. The Air Boss catches them up (`flight-deck catch-up`); with no Air
Boss, it names them for you to restart.
"""

import re
import subprocess
from pathlib import Path

OLD, NEW = "maintain-dotfiles", "fd-land"
OLD_DIR, NEW_DIR = f"skills/{OLD}", f"skills/{NEW}"
COMMIT_MESSAGE = "Rename maintain-dotfiles to fd-land (flight-deck migration 0005)"

_WATCH = re.compile(rf"(?<![\w-]){OLD} watch\b")
_NAME = re.compile(rf"(?<![\w-]){OLD}(?![\w-]|\.[A-Za-z])")  # not a file named for it


def rename_text(text: str) -> str:
    """@returns the text with the landing skill's old name replaced by its new one.

    "the maintain-dotfiles watch" is older still: that watch became fd-maintain's (migration 0001),
    so the phrase takes fd-maintain's name rather than fd-land's.
    """
    return _NAME.sub(NEW, _WATCH.sub("fd-maintain watch", text))


def plan(ctx) -> list:
    """@returns the steps that bring this machine's layer up to fd-land's name."""
    steps = companion(ctx)
    config = ctx.local / "config.json"
    if config.is_file():
        steps += ctx.rewrite(config, rename_text, "your machine config")
    for folder, what in ((ctx.local / "skills", "a project skill"),
                         (ctx.local / "state" / "roles", "a role's notes or inbox")):
        if folder.is_dir():
            for path in ctx.text_files(folder):
                steps += ctx.rewrite(path, rename_text, what)
    for note in ctx.paused_sessions().values():
        steps += ctx.rewrite(note, rename_text, "a paused session's resume note")
    return steps + ctx.started_before(lambda: by_hand(ctx))


def by_hand(ctx) -> list:
    """@returns what to tell a user with no Air Boss about the sessions running from before."""
    live = ctx.running_sessions()
    if not live:
        return []
    return [ctx.tell(
        f"these sessions started before this update: {', '.join(sorted(live))}. They know {OLD}, "
        f"not {NEW}, and the rules and conventions as they were. Restart each when it reaches a "
        "stopping point: `flight-deck start` brings the standing roles back")]


def companion(ctx) -> list:
    """Rename the skill's folder in the companion and its name in the companion's files, and
    commit that there, with whatever of it an earlier run left uncommitted."""
    private = ctx.private
    if private is None:
        return []
    # Only what git tracks: what it ignores, or hasn't been given, isn't the companion's to commit.
    listed = subprocess.run(["git", "-C", str(private), "ls-files", "-z"], capture_output=True,
                            encoding="utf-8", errors="replace")
    if listed.returncode != 0:
        raise RuntimeError(listed.stderr.strip())
    tracked = [rel for rel in listed.stdout.split("\0") if rel]
    move = any(rel.startswith(OLD_DIR + "/") for rel in tracked)
    if move and (private / NEW_DIR).exists():
        return [ctx.ask(f"your companion has both {OLD_DIR}/ and {NEW_DIR}/: fold the first into the "
                        "second, then run `flight-deck migrate`")]
    rewrites = []
    for rel in tracked:
        if rel.startswith(".githooks/"):
            continue  # the installer copies the platform's hooks over these
        path = private / rel
        if path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if rename_text(text) != text:
            rewrites.append(rel)
    earlier, ours, mine = leftovers(ctx, private)
    if mine:
        return [ctx.ask(f"your companion has an earlier run's rename uncommitted, and your own edits "
                        f"in {', '.join(sorted(mine))}: commit them, then run `flight-deck migrate`")]
    touched = ([OLD_DIR] if move else []) + rewrites
    dirty = [p for p in ctx.local_edits(private)
             if p not in ours and any(p == t or p.startswith(t + "/") for t in touched)]
    if dirty:
        return [ctx.ask(f"your companion has uncommitted edits in {', '.join(sorted(dirty))}, which "
                        "this renames: commit them, so the rename carries them, then run "
                        "`flight-deck migrate`")]
    if not touched and not earlier:
        return []
    steps = [ctx.auto(f"companion: renamed {OLD_DIR}/ to {NEW_DIR}/",
                      lambda: ctx.git_mv(private, OLD_DIR, NEW_DIR))] if move else []
    for rel in rewrites:
        # Steps run in order, so the file is found where the folder move above put it.
        moved = NEW_DIR + rel[len(OLD_DIR):] if move and rel.startswith(OLD_DIR + "/") else rel
        steps.append(ctx.auto(
            f"companion: {rel}: renamed the skill it names",
            lambda m=moved: ctx.write(private, m,
                                      rename_text((private / m).read_text(encoding="utf-8")))))

    def commit() -> None:
        ctx.touch(private, *earlier)
        ctx.commit(private, COMMIT_MESSAGE)

    steps.append(ctx.auto("companion: committed the rename (not pushed)" if touched else
                          "companion: committed the rename an earlier run left uncommitted (not "
                          "pushed)", commit))
    return steps


def leftovers(ctx, private: Path) -> tuple[set[str], set[str], list[str]]:
    """Find what an earlier run of the rename left uncommitted in the companion, such as when a hook
    refused its commit or a write failed partway.

    Without this, the next run would find less, or nothing, left to rename, and record the
    migration with the rest uncommitted. An edit is the rename's own when it's exactly the rename
    of the file before it, or, in the renamed folder, the file moved as it was; any other edit in
    that folder is the user's, to commit first.

    @returns the paths to commit with the rename, the edits that are the rename's own, and the
        user's own edits in the renamed folder, those only when an earlier run moved it.
    """
    moved, files, ours, mine = False, set(), set(), []
    for rel in ctx.local_edits(private):
        inside = rel.startswith(NEW_DIR + "/")
        was = OLD_DIR + rel[len(NEW_DIR):] if inside else rel
        before = subprocess.run(["git", "-C", str(private), "show", f"HEAD:{was}"],
                                capture_output=True, encoding="utf-8", errors="replace")
        try:
            now = (private / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            now = None
        if before.returncode == 0 and now is not None and (
                now == rename_text(before.stdout) != before.stdout
                or (inside and now == before.stdout)):
            ours.add(rel)
            moved |= inside
            if not inside:
                files.add(rel)
        elif inside:
            mine.append(rel)
    return files | ({OLD_DIR, NEW_DIR} if moved else set()), ours, mine if moved else []
