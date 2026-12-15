"""Two review passes have clearer names: design is architecture, and docs is written-docs.

fd-self-review's passes/design.md checks how code is shaped: whether its pieces have clear jobs,
its public APIs, where state lives and how data flows. Its name read as visual or UX design, to
people and agents alike. passes/docs.md checks the documentation a change writes, and its name read
like passes/stack/official-docs.md, which checks code against a library's own docs. They're
passes/architecture.md and passes/written-docs.md now.

On this machine it:
- moves your companion's own copy of either pass, when it has one, to the new name, so it still
  replaces the platform's;
- points links and paths to the old files at the new ones, in your companion, your project skills
  and the notes of sessions paused for the day: a copy of fd-write-code's principles, say;
- commits that in your companion, without pushing.

The review pass log keeps the names each run logged: `fd-usage-insights` counts a pass's runs from
before under its new name. Running sessions need no catch-up, since the review skills list the
passes each time they run.

What it can't do: a mention of the old name that's neither a link nor a path, such as a bare
`docs.md`, stays as it is.
"""

import posixpath
import re
import subprocess
from pathlib import Path
from typing import Optional

PASSES = "skills/fd-self-review/passes/"
NAMES = {"design": "architecture", "docs": "written-docs"}
MOVES = {f"{PASSES}{old}.md": f"{PASSES}{new}.md" for old, new in NAMES.items()}
COMMIT_MESSAGE = "Rename the design and docs passes (flight-deck migration 0010)"
INLINE = re.compile(r"\[([^\]\n]*)\]\((<?)([^)\s>]+)")
"""A Markdown link: its text, an opening `<`, and its target."""
DEFINITION = re.compile(r"^([ \t]*\[(?!\^)[^\]\n]+\]:[ \t]*<?)([^\s>]+)", re.M)
"""A reference-style link's definition, a footnote's aside: up to its target, and the target."""
PATH = re.compile(r"(?<![\w.-])((?:[\w.~-]+/)*fd-self-review/passes/)(design|docs)\.md\b")
"""A path to either pass, wherever it starts: in the repo, under ~/.claude/skills, or relative."""
OWN_PATH = re.compile(r"(?<![\w/.-])(passes/)(design|docs)\.md\b")
"""A path to either pass the way fd-self-review's own files write it, from the skill's folder."""


def moved(target: str, rel: str) -> Optional[str]:
    """@returns a link target pointed at its pass's new name, or None when it leads elsewhere.

    @param rel: the linking file's path, from the root of its folder: the link resolves from there,
        so `../docs.md` from a stack pass and `design.md` from a pass beside it both count, and a
        `docs.md` of anything else doesn't.
    """
    path, sep, anchor = target.partition("#")
    if not path.endswith(".md") or "://" in path:
        return None
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(rel), path))
    if resolved not in MOVES:
        return None
    new_name = posixpath.basename(MOVES[resolved])
    return path[:-len(posixpath.basename(resolved))] + new_name + sep + anchor


def renamed(text: str, rel: str) -> str:
    """@returns the text with its links and paths to either pass pointed at the new names, and a
    link's text too when it's the old file name."""
    def paths(text: str) -> str:
        text = PATH.sub(lambda match: f"{match[1]}{NAMES[match[2]]}.md", text)
        if rel.startswith("skills/fd-self-review/"):
            text = OWN_PATH.sub(lambda match: f"{match[1]}{NAMES[match[2]]}.md", text)
        return text

    def inline(match: re.Match) -> str:
        label, opening, target = match.groups()
        new = moved(target, rel) or (paths(target) if paths(target) != target else None)
        if new is None:
            return match[0]
        old_name, new_name = (posixpath.basename(t.partition("#")[0]) for t in (target, new))
        if label.strip("`") == old_name:
            label = label.replace(old_name, new_name)
        return f"[{label}]({opening}{new}"

    text = INLINE.sub(inline, text)
    text = DEFINITION.sub(lambda match: match[1] + (moved(match[2], rel) or match[2]), text)
    return paths(text)


def files(ctx, private: Path) -> list[Path]:
    """@returns the companion's text files that git doesn't ignore: one it ignores can't be
    committed, and isn't the user's to have this change."""
    run = subprocess.run(["git", "-C", str(private), "ls-files", "-z", "--cached", "--others",
                          "--exclude-standard"], capture_output=True)
    listed = {private / name for name in run.stdout.decode("utf-8", "replace").split("\0") if name}
    return [path for path in ctx.text_files(private) if path in listed]


def linking(paths: list[Path], root: Path) -> dict[str, str]:
    """@returns the files that link to either pass, by their path from `root`, each with its text
    once pointed at the new names."""
    found = {}
    for path in paths:
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        changed = renamed(text, rel)
        if changed != text:
            found[rel] = changed
    return found


def head(private: Path, rel: str) -> Optional[str]:
    """@returns a file as the companion last committed it, or None when it hasn't."""
    run = subprocess.run(["git", "-C", str(private), "show", f"HEAD:{rel}"], capture_output=True,
                         encoding="utf-8", errors="replace")
    return run.stdout if run.returncode == 0 else None


def read(path: Path) -> Optional[str]:
    """@returns a file's text, or None when it isn't one."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def left_uncommitted(private: Path, edits: list[str]) -> tuple[list[str], list[str]]:
    """@returns what an earlier run changed and couldn't commit, such as when a hook refused it, and
    the passes it moved that have been edited since.

    Without this, running `flight-deck migrate` again, as the failure says to, would find nothing
    left to move and record the migration with the move uncommitted. Only an edit that is exactly
    this migration's counts: a pass moved as it was, its links aside, or a file whose only change is
    its links. Any other edit is the user's, and stays out of the commit; a moved pass edited since,
    or a file whose links are rewritten and that has other edits too, is theirs to commit.
    """
    ours, edited = [], []
    for old, new in MOVES.items():
        if old in edits and new in edits and not (private / old).exists() \
                and (private / new).is_file():
            before = head(private, old)
            if before is not None and read(private / new) in (before, renamed(before, old)):
                ours += [old, new]
            else:
                edited.append(new)
    for rel in edits:
        if rel in MOVES or rel in MOVES.values():
            continue
        before, now = head(private, rel), read(private / rel)
        if before is None or now is None or before == now or renamed(before, rel) == before:
            continue
        if renamed(before, rel) == now:
            ours.append(rel)
        elif renamed(now, rel) == now:
            edited.append(rel)
    return ours, edited


def companion(ctx) -> list:
    """@returns the steps that move the companion's copies of the passes and its links to them."""
    folder = ctx.private_folder
    if not folder.is_dir():
        return []
    moving = {old: new for old, new in MOVES.items() if (folder / old).is_file()}
    both = [f"{old} and {new}" for old, new in moving.items() if (folder / new).exists()]
    if both:
        return [ctx.ask(f"your companion has both {'; '.join(both)}: fold what you want of the old "
                        "one into the new and delete the old, then run `flight-deck migrate`")]
    private = ctx.private
    if private is None:
        # The installer reads the folder, a repo or not, so a copy left there runs beside the
        # platform's pass; and with nothing to commit to, the user moves it.
        links = linking(ctx.text_files(folder), folder)
        if not (moving or links):
            return []
        todo = [f"rename {old} to {new}" for old, new in moving.items()] + \
            [f"point {rel} at the new names" for rel in sorted(links) if rel not in moving]
        return [ctx.ask(f"your companion folder, which isn't a git repo, has the old pass names: "
                        f"{'; '.join(todo)}, then run `flight-deck migrate`")]
    links = linking(files(ctx, private), private)
    edits = ctx.local_edits(private)
    leftover, edited = left_uncommitted(private, edits)
    if edited:
        return [ctx.ask(f"your companion has {', '.join(edited)} changed by an earlier run and not "
                        "committed, with edits since: commit them, then run `flight-deck migrate`")]
    # The earlier run's own changes aren't the user's edits, even where links are left to point.
    dirty = sorted(rel for rel in {*moving, *links} if rel in edits and rel not in leftover)
    if dirty:
        return [ctx.ask(f"your companion has uncommitted edits in {', '.join(dirty)}, which this "
                        "changes: commit them, so the change carries them, then run "
                        "`flight-deck migrate`")]
    if not (moving or links or leftover):
        return []

    tracked = set(subprocess.run(["git", "-C", str(private), "ls-files", "-z", "--", *moving],
                                 capture_output=True).stdout.decode("utf-8", "replace").split("\0"))

    def move() -> None:
        for old, new in moving.items():
            if old in tracked:
                ctx.git_mv(private, old, new)
            else:
                # A copy git ignores, kept out of the repo on purpose: moved, and left out of it.
                (private / old).rename(private / new)
        for rel, text in links.items():
            ctx.write(private, moving.get(rel, rel), text)
        ctx.touch(private, *leftover)

    pointed = sorted(set(links) - set(moving))
    done = [f"moved {old} to {new}" for old, new in moving.items()] + \
        ([f"pointed {', '.join(pointed)} at the new names"] if pointed else []) + \
        (["finished what an earlier run left uncommitted"] if leftover else [])
    return [ctx.auto(f"companion: {'; '.join(done)}", move),
            ctx.auto("companion: committed that (not pushed)",
                     lambda: ctx.commit(private, COMMIT_MESSAGE))]


def plan(ctx) -> list:
    """@returns the steps that catch the companion, project skills and paused sessions up with the
    new names."""
    steps = companion(ctx)
    skills = ctx.local / "skills"
    for path in ctx.text_files(skills) if skills.is_dir() else []:
        rel = path.relative_to(ctx.local).as_posix()
        steps += ctx.rewrite(path, lambda text, rel=rel: renamed(text, rel),
                             "links to the renamed passes")
    for note in ctx.paused_sessions().values():
        steps += ctx.rewrite(note, lambda text: renamed(text, ""), "a paused session's resume note")
    return steps
