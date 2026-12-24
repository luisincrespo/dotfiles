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


def plan(ctx) -> list:
    """@returns the steps that catch the companion, project skills and paused sessions up with the
    new names."""
    steps = ctx.move_files(MOVES, renamed, COMMIT_MESSAGE)
    skills = ctx.local / "skills"
    for path in ctx.text_files(skills) if skills.is_dir() else []:
        rel = path.relative_to(ctx.local).as_posix()
        steps += ctx.rewrite(path, lambda text, rel=rel: renamed(text, rel),
                             "links to the renamed passes")
    for note in ctx.paused_sessions().values():
        steps += ctx.rewrite(note, lambda text: renamed(text, ""), "a paused session's resume note")
    return steps
