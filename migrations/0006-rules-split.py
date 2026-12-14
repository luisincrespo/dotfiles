"""The platform's rules are Flight Deck's own now, and yours go after them, numbered from 101.

AGENTS.md held one person's rules for every session. It now holds only the ones Flight Deck needs
in every session, renumbered, with merge rather than rebase as rule 3; the others moved into the
skills that use them, or out. Your own rules go in your private companion's AGENTS.yours.md, which
the installer adds after the platform's, so the platform's later rules still reach you.

On this machine it changes nothing. It tells you, for what your companion had before the change:
- when it keeps an AGENTS.md of its own, which replaces the platform's rules whole, so this change
  didn't reach you;
- which of its files cite the rules by number, since the numbers changed.

What it can't do: sort your rules from the platform's for you.
"""

import re
import subprocess
from pathlib import Path
from typing import Optional

_CITED = re.compile(r"(?:global|`?AGENTS\.md`?)\s+rules?\s+\d+")
_MIGRATION = "(flight-deck migration "
"""What a migration's commit message says, so a file it last touched still dates from before."""


def times(repo: Path, *args: str) -> list[int]:
    """@returns the commit times `git log` lists for the arguments, oldest last."""
    run = subprocess.run(["git", "-c", "log.showSignature=false", "-C", str(repo), "log",
                          "--format=%ct", *args], capture_output=True, encoding="utf-8")
    return [int(when) for when in run.stdout.split()] if run.returncode == 0 else []


def split_at(public: Path) -> Optional[int]:
    """@returns when the platform's rules were split, or None if its history doesn't say."""
    found = times(public, "-S", "# Flight Deck rules", "--", "AGENTS.md")
    return found[-1] if found else None


def written_before(private: Path, rel: str, since: Optional[int]) -> bool:
    """@returns whether a tracked companion file was last written before the rules were split: by a
    commit of its own, not a migration's, which only renamed things in it."""
    own = times(private, "-1", "--invert-grep", "--fixed-strings", f"--grep={_MIGRATION}", "--", rel)
    return since is None or not own or own[0] < since


def plan(ctx) -> list:
    """@returns what to tell the user about the rules their companion replaces or cites."""
    private = ctx.private
    if private is None:
        return []
    listed = subprocess.run(["git", "-C", str(private), "ls-files", "-z"], capture_output=True,
                            encoding="utf-8", errors="replace")
    if listed.returncode != 0:
        raise RuntimeError(listed.stderr.strip())
    since = split_at(ctx.public)
    old = [rel for rel in listed.stdout.split("\0") if rel and written_before(private, rel, since)]
    steps = []
    if "AGENTS.md" in old and (private / "AGENTS.md").is_file():
        unread = " While it's there, your AGENTS.yours.md isn't read either." \
            if (private / "AGENTS.yours.md").is_file() else ""
        steps.append(ctx.tell(
            "your companion's AGENTS.md replaces the platform's rules whole, and they changed under "
            "it: they're renumbered, with merge rather than rebase as rule 3, and the others moved "
            "into the skills, so those reach you there now. Keep only your own rules, in "
            "AGENTS.yours.md numbered from 101, and delete AGENTS.md to take the platform's; `git -C "
            f"{ctx.public} log -p -- AGENTS.md` shows the change.{unread}"))
    citing = []
    for rel in old:
        path = private / rel
        if rel == "AGENTS.md" or path.is_symlink() or not path.is_file():
            continue
        try:
            if _CITED.search(path.read_text(encoding="utf-8")):
                citing.append(rel)
        except (OSError, UnicodeDecodeError):
            continue
    if citing:
        steps.append(ctx.tell(
            f"your companion's {', '.join(citing)} cite the platform's rules by number, and the "
            "numbers changed: check each still points at the rule it means"))
    return steps
