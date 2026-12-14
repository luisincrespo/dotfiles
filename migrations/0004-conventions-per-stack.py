"""Your code conventions are a file per stack now, so a copy of one leaves the others the platform's.

fd-self-review kept the user's code conventions in one file, passes/personal-conventions.md, so a
copy of it in your private companion replaced every stack's at once, and the platform's later
changes to any of them stopped reaching you. They now live in passes/personal-conventions/, a file
each: any-language.md, product-copy.md, and one per stack, such as typescript.md and react.md. A
copy of one replaces that file alone.

On this machine it:
- splits your companion's personal-conventions.md into that folder, a file per `##` section;
- leaves out a section that's the platform's own, as it last shipped in the one file or as its new
  file has it, so the platform's file reaches you instead, with its later changes;
- commits that in your companion, without pushing.

What it can't do: a section you changed stays yours, so the platform's later changes to that stack
still don't reach you. Delete its file to take the platform's again.
"""

import re
import subprocess

OLD = "skills/fd-self-review/passes/personal-conventions.md"
FOLDER = "skills/fd-self-review/passes/personal-conventions"
COMMIT_MESSAGE = "Split the conventions into a file per stack (flight-deck migration 0004)"
SHIPPED = """# Personal conventions

> **Personal layer.** These are the user's own code conventions: the recurring ones not written in
> the global rules or a repo's `CLAUDE.md`. The shared convention pass
> ([`conventions.md`](conventions.md)) reads this file. To use your own, put your version at this
> same path in your private companion repo (`install.sh` links it in place of this one), or edit
> it in your fork. Self-educate steps add to it when you correct a convention a review missed.

## Any language

- **Doc comments**: every export and interface member has one, in the language's own doc-comment
  format (`/** */` in TypeScript, not a `//` line), even when a `//` comment's text is already
  good. Each is **shorter than the thing it documents**: coverage is the rule, length is the failure
  mode. Keep only what a reader can't recover from the code.
- **Naming**: use the design-system and domain vocabulary already in the codebase (prefer the UI
  kit's existing noun), and watch for a new name colliding with a domain type name.

## Product copy

- **Say what happened**: "couldn't" for a failed action, not "can't" or "not available".
- **The user's things are theirs**: "your", not "a" or "an", for what belongs to the user.
- **Don't presume what the user gave you**: describe what's there, not what it probably is.

## TypeScript

- **Strict equality**: `!== undefined`, not `!= null`.
- **No non-null assertions**, and no `void`-operator fire-and-forget.
- **Interfaces and props**: required members before optional ones, and `readonly` props.

## React

- **Components are nouns**, not verb phrases.
- **New components** in a package with Storybook (`.storybook/` or existing `*.stories.*`) are
  expected to have a story, and **must** when the repo's `CLAUDE.md` requires one.
"""
"""The one file as the platform last shipped it, the version the new files were split from: the
fallback for a clone without that history, such as a shallow one."""


def sections(text: str) -> list[tuple[str, str, str]]:
    """@returns each `##` section of a conventions file: the name of its new file, its heading and
    its body."""
    found = []
    for part in re.split(r"^## ", text, flags=re.M)[1:]:
        heading, _, body = part.partition("\n")
        name = re.sub(r"[^a-z0-9]+", "-", heading.strip().lower()).strip("-")
        found.append((name, heading.strip(), body.strip()))
    return found


def head_and_body(text: str) -> tuple[str, str]:
    """@returns a conventions file's head, its title and note, and the conventions after them."""
    lines = text.split("\n")
    start = 0
    while start < len(lines) and (lines[start].startswith(("#", ">")) or not lines[start].strip()):
        start += 1
    return "\n".join(lines[:start]).strip(), "\n".join(lines[start:]).strip()


def same(a: str, b: str) -> bool:
    """@returns whether two sections hold the same conventions, however they're wrapped."""
    return a.split() == b.split()


def last_shipped(ctx) -> dict[str, str]:
    """@returns each section's body in the last one-file conventions the platform shipped, the
    version its new files were split from, by the name of its new file.

    Only that version: a section that matches an older one may hold what the platform has since
    taken out and the user kept, so it stays theirs.
    """
    last = subprocess.run(["git", "-C", str(ctx.public), "log", "-1", "--format=%H", "--", OLD],
                          capture_output=True, text=True).stdout.strip()
    text = SHIPPED
    for ref in (f"{last}:{OLD}", f"{last}^:{OLD}") if last else ():
        show = subprocess.run(["git", "-C", str(ctx.public), "show", ref], capture_output=True, text=True)
        if show.returncode == 0:
            text = show.stdout
            break
    return {name: body for name, _, body in sections(text)}


def plan(ctx) -> list:
    """@returns the steps that split the companion's conventions into a file per stack."""
    private = ctx.private
    if private is None:
        return []
    if not (private / OLD).is_file():
        return left_uncommitted(ctx, private)
    if OLD in ctx.local_edits(private):
        return [ctx.ask(f"your companion has uncommitted edits in {OLD}, which this splits: commit or "
                        "stash them, then run `flight-deck migrate`")]
    text = (private / OLD).read_text(encoding="utf-8")
    found = sections(text)
    names = [name for name, _, _ in found]
    clashing = list(dict.fromkeys(f"`## {heading}`" for name, heading, _ in found
                                  if not name or names.count(name) > 1))
    if clashing:
        return [ctx.ask(f"in your companion's {OLD}, {', '.join(clashing)} would each need a file "
                        "name of their own: rename them so they differ in plain letters, then run "
                        "`flight-deck migrate`")]
    if head_and_body(re.split(r"^## ", text, flags=re.M)[0])[1]:
        return [ctx.ask(f"your companion's {OLD} has conventions above its first `##` heading, which "
                        "belong to no stack: put them under one, such as `## Any language`, then run "
                        "`flight-deck migrate`")]
    shipped = last_shipped(ctx)
    files = {}
    for name, heading, body in found:
        platform = ctx.public / FOLDER / f"{name}.md"
        head, current = head_and_body(platform.read_text(encoding="utf-8")) if platform.is_file() \
            else (f"# {heading}", None)
        if any(same(body, theirs) for theirs in (shipped.get(name), current) if theirs):
            continue
        files[f"{FOLDER}/{name}.md"] = f"{head}\n\n{body}\n"
    clash = sorted(rel for rel in files if (private / rel).exists())
    if clash:
        return [ctx.ask(f"your companion already has {', '.join(clash)}: fold {OLD} into the folder "
                        "by hand and delete it, then run `flight-deck migrate`")]

    def split() -> None:
        for rel, text in files.items():
            ctx.write(private, rel, text)
        ctx.remove(private, OLD)

    kept = ", ".join(rel.rsplit("/", 1)[1] for rel in files) or "no section: all are as shipped"
    steps = [ctx.auto(f"companion: split {OLD} into {FOLDER}/, keeping {kept}", split),
             ctx.auto("companion: committed the split (not pushed)",
                      lambda: ctx.commit(private, COMMIT_MESSAGE))]
    arriving = sorted(p.name for p in (ctx.public / FOLDER).glob("*.md") if p.stem not in names)
    if arriving:
        steps.append(ctx.tell(
            f"your {OLD.rsplit('/', 1)[1]} had no section for {', '.join(arriving)}, so the platform's "
            f"now reach you. To keep one out, put an empty file of that name in your companion's "
            f"{FOLDER}/"))
    return steps


def left_uncommitted(ctx, private) -> list:
    """Commit the split an earlier run made but couldn't commit, such as when a hook refused it.

    Without this, running `flight-deck migrate` again, as the failure says to, would find nothing to
    split and record the migration with the split still uncommitted.
    """
    edits = ctx.local_edits(private)
    made = [rel for rel in edits if rel.startswith(FOLDER + "/")]
    if OLD not in edits:  # with nothing made too, when every section was as shipped
        return []

    def again() -> None:
        for rel in made:
            ctx.write(private, rel, (private / rel).read_text(encoding="utf-8"))
        ctx.remove(private, OLD)
        ctx.commit(private, COMMIT_MESSAGE)

    return [ctx.auto("companion: committed the split an earlier run left uncommitted (not pushed)",
                     again)]
