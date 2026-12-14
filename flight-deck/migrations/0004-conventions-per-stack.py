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


def sections(text: str) -> dict[str, tuple[str, str]]:
    """@returns each `##` section of a conventions file by the name of its new file, with the
    section's heading and body."""
    found = {}
    for part in re.split(r"^## ", text, flags=re.M)[1:]:
        heading, _, body = part.partition("\n")
        name = re.sub(r"[^a-z0-9]+", "-", heading.strip().lower()).strip("-")
        found[name] = (heading.strip(), body.strip())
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
    paths = ctx.history_paths(OLD)
    last = subprocess.run(["git", "-C", str(ctx.public), "log", "-1", "--format=%H", "--",
                           *(f":(top){path}" for path in paths)],
                          capture_output=True, text=True).stdout.strip()
    for ref in (f"{rev}:{path}" for rev in (last, f"{last}^") for path in paths) if last else ():
        show = subprocess.run(["git", "-C", str(ctx.public), "show", ref], capture_output=True, text=True)
        if show.returncode == 0:
            return {name: body for name, (_, body) in sections(show.stdout).items()}
    return {}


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
    shipped = last_shipped(ctx)
    files = {}
    for name, (heading, body) in sections((private / OLD).read_text(encoding="utf-8")).items():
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
    return [ctx.auto(f"companion: split {OLD} into {FOLDER}/, keeping {kept}", split),
            ctx.auto("companion: committed the split (not pushed)",
                     lambda: ctx.commit(private, COMMIT_MESSAGE))]


def left_uncommitted(ctx, private) -> list:
    """Commit the split an earlier run made but couldn't commit, such as when a hook refused it.

    Without this, running `flight-deck migrate` again, as the failure says to, would find nothing to
    split and record the migration with the split still uncommitted.
    """
    edits = ctx.local_edits(private)
    made = [rel for rel in edits if rel.startswith(FOLDER + "/")]
    if OLD not in edits or not made:
        return []

    def again() -> None:
        for rel in made:
            ctx.write(private, rel, (private / rel).read_text(encoding="utf-8"))
        ctx.remove(private, OLD)
        ctx.commit(private, COMMIT_MESSAGE)

    return [ctx.auto("companion: committed the split an earlier run left uncommitted (not pushed)",
                     again)]
