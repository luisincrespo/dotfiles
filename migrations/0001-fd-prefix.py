"""The shipped skills are now named fd-<name>, and the Air Boss's watch is fd-maintain.

Names like `own`, `deliver` and `eod` clashed with other people's skills and plugins, so every skill
the flight deck ships (both skill roots) now starts with `fd-`: `/deliver` is `/fd-deliver`, `/own
flight-deck` is `/fd-own flight-deck`. Project skills in ~/.agents/local/skills keep their names.

`maintain-dotfiles` keeps its name, since it covers the whole dotfiles repo, not just the flight
deck: it lands changes to the repo pair, in one pass. The watch it used to run, and the flight
deck's upkeep with it (trims, the voice inbox, stale chat copies), is the new `fd-maintain`, which
runs it every round. The Air Boss's duty is now the fd-maintain watch.

On this machine it:
- renames your private companion's folders for those skills (`skills/my-voice/` becomes
  `skills/fd-my-voice/`) and the names in its files, then commits that there, without pushing;
- renames them in ~/.agents/local/config.json, where the Air Boss's maintain-dotfiles becomes
  fd-maintain, in your project skills and in your record of chat uploads, after a backup;
- points the merge-freeze hook in ~/.codex/hooks.json and ~/.cursor/hooks.json, and the aliases in
  your shell's rc files, at the new folders, after a backup.

The installer then removes the links under the old names. What it can't do: sessions already running
still know the old names, so restart them; and a copy you uploaded to a chat app, or a Devin plugin
bundle, keeps the old name until you upload it again.
"""

import re
import subprocess
from pathlib import Path

RENAMED = ("claude-ai-upload", "deliver", "eod", "merge-freeze", "my-voice", "own",
           "post-merge-cleanup", "pr-babysit", "pr-merge", "pr-open", "pr-review", "respawn",
           "self-review", "session-name", "shared-state", "understand-task", "usage-insights",
           "write-code")
"""Every skill the platform shipped before the prefix (both skill roots) but maintain-dotfiles."""

SKILL_ROOTS = ("skills", "tools/claude/skills")

# A hyphenated name is never an English word, so it is renamed wherever it stands alone: not inside
# a longer name (`fd-pr-review`, `--session-name`), and not where it names state rather than the
# skill, which keeps its place: a file's stem (`merge-freeze.json`, the freeze record), a cache
# folder (`~/.claude/cache/pr-review/`, the review ledgers) or a git ref (`refs/pr-review/<N>`).
_HYPHENATED = "|".join(re.escape(n) for n in RENAMED if "-" in n)
_ALONE = r"(?![\w-])(?!\.[A-Za-z])"
_NOT_STATE = r"(?<!cache/)(?<!refs/)"
# A one-word name (`own`, `deliver`, `eod`, `respawn`) is also English, so it is renamed only where
# it can only be the skill: as a slash command, a whole code span, a skill folder in a path, a
# quoted string, `Skill(...)`, a frontmatter name, or right before the word "skill".
_WORD = "|".join(re.escape(n) for n in RENAMED if "-" not in n)
_PATTERNS = [
    re.compile(rf"(?<![\w-]){_NOT_STATE}(?P<n>{_HYPHENATED}){_ALONE}"),
    re.compile(rf"(?<![\w.~/-])(?P<pre>/)(?P<n>{_WORD}){_ALONE}"),
    re.compile(rf"(?<=`)(?P<n>{_WORD})(?=`)"),
    re.compile(rf"(?<=skills/)(?P<n>{_WORD})(?=[/`'\")\s]|$)", re.M),
    re.compile(rf"(?<=\.\./)(?P<n>{_WORD})(?=/)"),
    re.compile(rf"(?<!\"claude\", \")(?<=\")(?P<n>{_WORD})(?=\")"),
    re.compile(rf"(?<=')(?P<n>{_WORD})(?=')"),
    re.compile(rf"(?<=Skill\()(?P<n>{_WORD})(?=[\s)])"),
    re.compile(rf"^(?P<pre>name:[ \t]*)(?P<n>{_WORD})(?=[ \t]*$)", re.M),
    re.compile(rf"(?<![\w-])(?P<n>{_WORD})(?=\s+skill)"),
]


def rename_text(text: str) -> str:
    """@returns the text with every reference to a renamed skill under its new name."""
    for pattern in _PATTERNS:
        text = pattern.sub(lambda m: (m.groupdict().get("pre") or "") + "fd-" + m["n"], text)
    return text


_WATCH = re.compile(r"(?<![\w-])maintain-dotfiles(?![\w-])(?!\.[A-Za-z])")


def rename_config(text: str) -> str:
    """@returns the machine config with every renamed skill under its new name.

    The config names maintain-dotfiles only as the Air Boss's skill and its watch, and both moved
    to fd-maintain; elsewhere the name still means the landing skill, so only here does it change.
    """
    return _WATCH.sub("fd-maintain", rename_text(text))


def rename_paths(text: str) -> str:
    """@returns the text with skill folders in `.claude/skills/` and `.agents/skills/` paths renamed.

    The narrow form, for files that aren't the flight deck's own (hook configs, shell rc files):
    only a path to an installed skill changes there.
    """
    names = "|".join(re.escape(n) for n in RENAMED)
    return re.sub(rf"(?<=/\.(?:claude|agents)/skills/)({names})(?=/)", r"fd-\1", text)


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
    """@returns the steps that bring this machine's layer up to the fd- names."""
    steps = companion(ctx)
    config = ctx.local / "config.json"
    if config.is_file():
        steps += ctx.rewrite(config, rename_config, "your machine config")
    uploads_record = ctx.local / "state" / "chat-uploads.json"
    if uploads_record.is_file():
        steps += ctx.rewrite(uploads_record, rename_text, "your record of chat uploads")
    project_skills = ctx.local / "skills"
    if project_skills.is_dir():
        for path in text_files(project_skills):
            steps += ctx.rewrite(path, rename_text, "a project skill")
    for name in (".codex/hooks.json", ".cursor/hooks.json", ".zshrc", ".bashrc", ".bash_profile",
                 ".zprofile", ".config/fish/config.fish"):
        path = ctx.home / name
        if path.is_file():
            steps += ctx.rewrite(path, rename_paths, "the paths to the skills")
    if steps:
        steps += sessions(ctx) + uploads(ctx)
    return steps


SAY_THE_NEW_NAMES = ("tell it the skills it knows now start with fd- (`/fd-deliver`, `/fd-own`), "
                     "and that the watch maintain-dotfiles ran is fd-maintain's")


def companion(ctx) -> list:
    """Rename the companion's skill folders and the names in its files, and commit that there."""
    private = ctx.private
    if private is None:
        return []
    moves = []
    for root in SKILL_ROOTS:
        for name in RENAMED:
            old, new = private / root / name, private / root / f"fd-{name}"
            if old.is_dir() and new.exists():
                return [ctx.ask(f"your companion has both {root}/{name}/ and {root}/fd-{name}/: "
                                f"fold the first into the second, then run `flight-deck migrate`")]
            if old.is_dir():
                moves.append((old.relative_to(private).as_posix(), new.relative_to(private).as_posix()))
    rewrites = []
    for path in text_files(private):
        rel = path.relative_to(private).as_posix()
        if rel.startswith(".githooks/"):
            continue  # the installer copies the platform's hooks over these
        text = path.read_text(encoding="utf-8")
        if rename_text(text) != text:
            rewrites.append(rel)
    if not moves and not rewrites:
        return left_uncommitted(ctx, private)
    touched = [old for old, _ in moves] + rewrites
    dirty = [p for p in ctx.local_edits(private)
             if any(p == t or p.startswith(t + "/") for t in touched)]
    if dirty:
        return [ctx.ask(f"your companion has uncommitted edits in {', '.join(sorted(dirty))}, which "
                        "this renames: commit or stash them, then run `flight-deck migrate`")]
    steps = [ctx.auto(f"companion: renamed {old}/ to {new}/", lambda o=old, n=new: ctx.git_mv(private, o, n))
             for old, new in moves]
    for rel in rewrites:
        # Steps run in order, so the file is found where the folder moves above put it.
        moved = next((new + rel[len(old):] for old, new in moves if rel.startswith(old + "/")), rel)
        steps.append(ctx.auto(
            f"companion: {rel}: renamed the skills it names",
            lambda m=moved: ctx.write(private, m, rename_text((private / m).read_text(encoding="utf-8")))))
    steps.append(ctx.auto("companion: committed the renames (not pushed)",
                          lambda: ctx.commit(private, COMMIT_MESSAGE)))
    return steps


COMMIT_MESSAGE = "Rename skills to their fd- names (flight-deck migration 0001)"


def left_uncommitted(ctx, private: Path) -> list:
    """Commit the renames an earlier run made in the companion but couldn't commit.

    A hook or a missing git identity can stop the commit after the folders moved and the files
    changed, and then there's nothing left to rename: without this, running `flight-deck migrate`
    again, as the failure says to, would record the migration with the renames still uncommitted.
    Only an edit that is exactly the rename counts; any other in a renamed folder is the user's.
    """
    roots = "|".join(re.escape(r) for r in SKILL_ROOTS)
    names = "|".join(re.escape(n) for n in RENAMED)
    moved = re.compile(rf"^(?P<root>{roots})/fd-(?P<name>{names})/(?P<rest>.+)$")
    folders, files, mine = set(), set(), []
    for rel in ctx.local_edits(private):
        found = moved.match(rel)
        before_path = f"{found['root']}/{found['name']}/{found['rest']}" if found else rel
        shown = subprocess.run(["git", "-C", str(private), "show", f"HEAD:{before_path}"],
                               capture_output=True, text=True)
        try:
            now = (private / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            now = None
        before = shown.stdout if shown.returncode == 0 else None
        if before is not None and now is not None and (
                now == rename_text(before) != before or (found and now == before)):
            if found:
                folders |= {f"{found['root']}/{found['name']}", f"{found['root']}/fd-{found['name']}"}
            else:
                files.add(rel)
        elif found:
            mine.append(rel)
    if mine:
        return [ctx.ask(f"your companion has an earlier run's renames uncommitted, and your own edits "
                        f"in {', '.join(sorted(mine))}: commit or stash those, then run "
                        "`flight-deck migrate`")]
    if not folders and not files:
        return []

    def commit() -> None:
        ctx.touched.setdefault(private, set()).update(folders | files)
        ctx.commit(private, COMMIT_MESSAGE)
    return [ctx.auto("companion: committed the renames an earlier run left uncommitted (not pushed)",
                     commit)]


def sessions(ctx) -> list:
    """Tell the user which sessions still know the old names, running or paused for the day, and
    rename the skills in a paused one's resume note."""
    steps = []
    live = ctx.running_sessions()
    if live:
        steps.append(ctx.tell(
            f"these sessions started before the rename and still call the old names: "
            f"{', '.join(sorted(live))}. Stop each (`claude stop <name>`) and run `flight-deck "
            "start`, which resumes the standing roles under the new names; or "
            f"{SAY_THE_NEW_NAMES}"))
    paused = {name: note for name, note in ctx.paused_sessions().items() if name not in live}
    for note in paused.values():
        steps += ctx.rewrite(note, rename_text, "a paused session's resume note")
    if paused:
        steps.append(ctx.tell(
            f"these sessions are paused for the day and come back knowing the old names: "
            f"{', '.join(sorted(paused))}. As you resume each (`/fd-eod --back`), "
            f"{SAY_THE_NEW_NAMES}; or stop them all and run `flight-deck start`"))
    return steps


def uploads(ctx) -> list:
    """Tell the user which copies outside this machine keep the old names."""
    told = []
    config = ctx.config()
    surfaces = [s for s in (config.get("chat_skill_uploads") or {}) if not s.startswith("<")]
    if surfaces:
        told.append(ctx.tell(f"upload the skills to {', '.join(surfaces)} again with "
                             "`/fd-claude-ai-upload`; the copies there keep the old names until then"))
    if (ctx.public / "dist" / "dotfiles-plugin.zip").exists():
        told.append(ctx.tell("package and upload the Devin plugin again "
                             "(`tools/devin/package-plugin.sh`); the uploaded one keeps the old names"))
    return told
