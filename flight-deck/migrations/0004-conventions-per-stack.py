"""Your code conventions are a file per stack now, so a copy of one leaves the others the platform's.

fd-self-review kept your code conventions in one file, passes/personal-conventions.md, so a copy of
it in your private companion replaced every stack's at once, and the platform's later changes to
any of them stopped reaching you. They now live in passes/personal-conventions/, a file each:
any-language.md, product-copy.md, and one per stack, such as typescript.md and react.md. A copy of
one replaces that file alone.

On this machine it:
- splits your companion's personal-conventions.md into that folder, a file per `##` section;
- drops each section that matches the platform's, so you get the platform's file for it from now
  on, with its later changes;
- commits that in your companion, without pushing.

What it can't do: a section you changed stays yours, so the platform's changes to that stack don't
reach you, this update's included. It names the conventions the platform's file has gained that
yours lacks: copy what you want into yours, or delete yours to take the platform's.
"""

import re
import subprocess
from pathlib import Path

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


def sections(text: str) -> tuple[str, list[tuple[str, str, str]]]:
    """@returns what a conventions file has above its first `##` heading, and each `##` section:
    the name of its new file, its heading and its body."""
    above, *parts = re.split(r"^## ", text, flags=re.M)
    found = []
    for part in parts:
        heading, _, body = part.partition("\n")
        name = re.sub(r"[^a-z0-9]+", "-", heading.strip().lower()).strip("-")
        found.append((name, heading.strip(), body.strip()))
    return above, found


def labels(text: str) -> list[str]:
    """@returns the names of the conventions in a section: each bullet's bold lead."""
    return re.findall(r"^- \*\*(.+?)\*\*", text, flags=re.M)


def title(path: Path) -> str:
    """@returns a conventions file's title, its `#` heading, or its name when it has none."""
    first = path.read_text(encoding="utf-8").split("\n", 1)[0]
    return first[2:].strip() if first.startswith("# ") else path.stem


def listed(items: list[str], last: str = "and") -> str:
    """@returns the items as a sentence lists them: "a", "a and b", "a, b and c"."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} {last} {items[-1]}"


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
    last = subprocess.run(["git", "-C", str(ctx.public), "rev-list", "-1", "HEAD", "--",
                           *(f":(top){path}" for path in paths)],
                          capture_output=True, encoding="utf-8").stdout.strip()
    text = SHIPPED
    for ref in (f"{rev}:{path}" for rev in (last, f"{last}^") for path in paths) if last else ():
        show = subprocess.run(["git", "-C", str(ctx.public), "show", ref], capture_output=True,
                              encoding="utf-8", errors="replace")
        if show.returncode == 0:
            text = show.stdout
            break
    return {name: body for name, _, body in sections(text)[1]}


def split_of(ctx, found: list[tuple[str, str, str]]) -> tuple[dict[str, str], dict[str, list[str]]]:
    """@returns the files the split writes from a conventions file's sections, by path, and for each
    it keeps whose platform file has gained conventions since, what those are."""
    shipped = last_shipped(ctx)
    files, gained = {}, {}
    for name, heading, body in found:
        platform = ctx.public / FOLDER / f"{name}.md"
        head, current = head_and_body(platform.read_text(encoding="utf-8")) if platform.is_file() \
            else (f"# {heading}", None)
        if any(same(body, theirs) for theirs in (shipped.get(name), current) if theirs):
            continue
        files[f"{FOLDER}/{name}.md"] = f"{head}\n\n{body}\n"
        new = [f'"{label}"' for label in labels(current or "")
               if label not in labels(shipped.get(name, "")) and label not in labels(body)]
        if new:
            gained[f"{name}.md"] = new
    return files, gained


def plan(ctx) -> list:
    """@returns the steps that split the companion's conventions into a file per stack."""
    private = ctx.private
    if private is None:
        return []
    if not (private / OLD).is_file():
        return left_uncommitted(ctx, private)
    if OLD in ctx.local_edits(private):
        return [ctx.ask(f"your companion has uncommitted edits in {OLD}, which this splits: commit "
                        "them, so the split carries them, then run `flight-deck migrate`")]
    above, found = sections((private / OLD).read_text(encoding="utf-8"))
    names = [name for name, _, _ in found]
    nameless = [f"`## {heading}`" for name, heading, _ in found if not name]
    if nameless:
        return [ctx.ask(f"in your companion's {OLD}, {listed(nameless)} "
                        f"{'has' if len(nameless) == 1 else 'have'} no letters or digits to name a "
                        "file by: rename each after its stack, then run `flight-deck migrate`")]
    shared: dict[str, list[str]] = {}
    for name, heading, _ in found:
        if names.count(name) > 1:
            shared.setdefault(name, []).append(f"`## {heading}`")
    if shared:
        each = "; ".join(f"{listed(headings)} would each become {name}.md"
                         for name, headings in shared.items())
        return [ctx.ask(f"in your companion's {OLD}, {each}: merge the headings for one stack into "
                        "one section, and rename the others so they differ in plain letters, then "
                        "run `flight-deck migrate`")]
    if head_and_body(above)[1]:
        return [ctx.ask(f"your companion's {OLD} has conventions outside any `##` section, which "
                        "belong to no stack: put them under one, such as `## Any language`, then "
                        "run `flight-deck migrate`")]
    files, gained = split_of(ctx, found)

    def differs(rel: str, text: str) -> bool:
        try:
            return (private / rel).read_text(encoding="utf-8") != text
        except FileNotFoundError:
            return False
        except (OSError, UnicodeDecodeError):
            return True

    # A file just as this split writes it is one a run that stopped partway left, not the user's.
    clash = sorted(rel for rel, text in files.items() if differs(rel, text))
    if clash:
        return [ctx.ask(f"your companion already has {', '.join(clash)}: fold {OLD} into the folder "
                        "by hand and delete it, then run `flight-deck migrate`")]

    def split() -> None:
        for rel, text in files.items():
            ctx.write(private, rel, text)
        ctx.remove(private, OLD)

    says = f"companion: split {OLD} into {FOLDER}/, keeping " \
        f"{', '.join(rel.rsplit('/', 1)[1] for rel in files)}" if files else \
        f"companion: removed {OLD}: every section matched the platform's, so its files apply now"
    steps = [ctx.auto(says, split),
             ctx.auto("companion: committed the split (not pushed)",
                      lambda: ctx.commit(private, COMMIT_MESSAGE))]
    for file, new in gained.items():
        steps.append(ctx.tell(
            f"you keep your own {file}, so the platform's doesn't reach you, and it now also has "
            f"{listed(new)}: copy what you want into yours, or delete yours to take the platform's"))
    arriving = sorted(p for p in (ctx.public / FOLDER).glob("*.md")
                      if p.stem not in names and not (private / FOLDER / p.name).exists())
    if arriving:
        one = len(arriving) == 1
        steps.append(ctx.tell(
            f"your {OLD.rsplit('/', 1)[1]} had no {listed([title(p) for p in arriving], 'or')} "
            f"section, so the platform's {listed([p.name for p in arriving])} now "
            f"{'applies' if one else 'apply'} to you. To keep {'it' if one else 'one'} out, put an "
            f"empty file of {'that' if one else 'its'} name in your companion's {FOLDER}/"))
    return steps


def left_uncommitted(ctx, private) -> list:
    """Commit the split an earlier run made but couldn't commit, such as when a hook refused it.

    Without this, running `flight-deck migrate` again, as the failure says to, would find nothing to
    split and record the migration with the split still uncommitted. A split that kept no file,
    every section being as shipped, is the deletion alone, and counts too. Only a file that ends
    with its section of the committed file, as the split writes it, counts, whatever head the
    platform's file gave it: the platform may have changed since. Any other edit in the folder is
    the user's, to commit first.
    """
    edits = ctx.local_edits(private)
    if OLD not in edits:
        return []
    before = subprocess.run(["git", "-C", str(private), "show", f"HEAD:{OLD}"], capture_output=True,
                            encoding="utf-8", errors="replace")
    found = sections(before.stdout)[1] if before.returncode == 0 else []
    bodies = {f"{FOLDER}/{name}.md": body for name, _, body in found}
    made, mine = [], []
    for rel in edits:
        if rel.startswith(FOLDER + "/"):
            try:
                ours = rel in bodies and \
                    (private / rel).read_text(encoding="utf-8").endswith(f"\n\n{bodies[rel]}\n")
            except (OSError, UnicodeDecodeError):
                ours = False
            (made if ours else mine).append(rel)
    if mine:
        return [ctx.ask("your companion has an earlier run's split uncommitted, and your own edits "
                        f"in {', '.join(sorted(mine))}: commit them, then run "
                        "`flight-deck migrate`")]
    if not made and split_of(ctx, found)[0]:
        return [ctx.ask(f"your companion's {OLD} is deleted, and not committed, without the files "
                        f"splitting it would keep: restore it (`git -C {private} checkout -- {OLD}`) "
                        "to have it split, or commit the deletion to take the platform's, then run "
                        "`flight-deck migrate`")]

    def again() -> None:
        ctx.touch(private, *made, OLD)
        ctx.commit(private, COMMIT_MESSAGE)

    return [ctx.auto("companion: committed the split an earlier run left uncommitted (not pushed)",
                     again)]
