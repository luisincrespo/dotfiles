"""Flight Deck moved into a folder of its own, flight-deck/, in its repo.

Everything it had at the top of the repo is in that folder now: the skills, `bin/flight-deck`, the
installers, the leak guard and `AGENTS.md`. So the platform is one folder, apart from whatever else
its repo holds: a first step toward a repo of its own. The Air Boss starts in the folder, with the
Claude Code setting it needs beside it.

On this machine it:
- points the Air Boss's `launch_dir` in ~/.agents/local/config.json at the folder, when it names the
  top of the repo, where the platform was;
- changes the paths into the old layout that your machine config, project skills, the roles' notes
  and inboxes, and the notes of sessions paused for the day name, after a backup;
- names each worktree of the repo whose branch is from before the move: its commits get no leak
  guard until it merges the move;
- removes what the move left at the top of the repo that holds nothing but Python's caches, which
  git doesn't track, so they stayed where the platform's scripts were.

The installer then points every link, the leak guard and the `flight-deck` command at the folder.
What it can't do: sessions already running know the old paths, so restart them; and a Devin plugin
installed from the repo has to be installed again from the folder.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable


def git(repo: Path, *args: str) -> str:
    """@returns git's trimmed output in the repo, or "" when it fails."""
    run = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return run.stdout.strip() if run.returncode == 0 else ""


def moved(top: Path, folder: str) -> list[str]:
    """@returns what moved: the names the platform's folder tracks and the top of the repo doesn't."""
    inside = set(git(top, "ls-tree", "--name-only", f"HEAD:{folder}").splitlines())
    outside = set(git(top, "ls-tree", "--name-only", "HEAD").splitlines())
    return sorted(inside - outside)


def path_mover(top: Path, home: Path, folder: str, names: list[str]) -> Callable[[str], str]:
    """@returns a text transform that moves each path into the top of the repo that names one of
    `names` into the folder: absolute, or from the home folder as `~` or `$HOME` writes it."""
    if not names:
        return lambda text: text
    forms = {str(top)}
    if top.is_relative_to(home):
        rel = top.relative_to(home).as_posix()
        forms |= {f"~/{rel}", f"$HOME/{rel}", f"${{HOME}}/{rel}"}
    # A name ends where a path part would: at a slash, the end of a word, or a full stop ending
    # the sentence, so `skills.md` beside the top isn't taken for `skills`.
    pattern = re.compile(r"(?<![\w./~$-])(" + "|".join(map(re.escape, sorted(forms, key=len, reverse=True)))
                         + r")/(" + "|".join(map(re.escape, names)) + r")(?=/|$|[^\w.-]|\.(?!\w))")
    return lambda text: pattern.sub(lambda match: f"{match[1]}/{folder}/{match[2]}", text)


def names_top(launch: str, top: Path) -> bool:
    """@returns whether a launch folder, as config writes it, is the top of the repo."""
    return Path(os.path.expandvars(os.path.expanduser(launch))).resolve() == top.resolve()


def air_boss_launch(text: str) -> object:
    """@returns the Air Boss's launch_dir in a config's text, or None when it has none or doesn't parse."""
    try:
        boss = json.loads(text).get("flight_deck", {}).get("air_boss", {})
        return boss.get("launch_dir")
    except (ValueError, AttributeError):
        return None


def point_air_boss(text: str, top: Path, folder: str) -> str:
    """@returns the config with the Air Boss's launch_dir moved into the folder when it names the top
    of the repo, keeping the rest of the file as it's written; else the config as it was."""
    launch = air_boss_launch(text)
    if not isinstance(launch, str) or not launch.strip() or not names_top(launch, top):
        return text
    new = f"{launch.rstrip('/')}/{folder}"
    section = re.search(r'"air_boss"\s*:\s*\{', text)
    value = re.compile(r'("launch_dir"\s*:\s*)' + re.escape(json.dumps(launch, ensure_ascii=False)))
    match = value.search(text, section.end()) if section else None
    if not match:
        return text
    changed = text[:match.start()] + match[1] + json.dumps(new, ensure_ascii=False) + text[match.end():]
    # The first launch_dir after the Air Boss's brace is its own unless the file is shaped oddly:
    # then nothing changes, and the plan says what to set by hand.
    return changed if air_boss_launch(changed) == new else text


def stale_worktrees(top: Path, folder: str) -> list[Path]:
    """@returns the repo's other worktrees on a branch from before the move. The leak guard's hooks
    path names the folder, so git finds no hooks in them."""
    found, first = [], True
    for line in git(top, "worktree", "list", "--porcelain").splitlines():
        if not line.startswith("worktree "):
            continue
        path = Path(line[len("worktree "):])
        if first:  # the main checkout, the one this runs from
            first = False
            continue
        if path.is_dir() and not (path / folder / ".githooks").is_dir():
            found.append(path)
    return found


def caches_left(top: Path, names: list[str]) -> list[Path]:
    """@returns the folders at the top of the repo, among the names that moved, holding nothing but
    Python's caches. Git doesn't track those, so a pull leaves them where they were."""
    found = []
    for name in names:
        path = top / name
        if path.is_dir() and not path.is_symlink() and all(
                "__pycache__" in inside.relative_to(path).parts
                or (inside.is_dir() and not inside.is_symlink()) for inside in path.rglob("*")):
            found.append(path)
    return found


def plugin_source(top: Path) -> str:
    """@returns the repo as `devin plugins install` names a GitHub one, owner/repo, from its origin."""
    url = git(top, "remote", "get-url", "origin")
    match = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return match[1] if match else "<owner>/<repo>"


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
    """@returns the steps that bring this machine's files to the platform's folder."""
    folder = git(ctx.public, "rev-parse", "--show-prefix").rstrip("/")
    top = Path(git(ctx.public, "rev-parse", "--show-toplevel") or ctx.public)
    if not folder:  # the platform is its repo's whole: nothing moved
        return []
    names = moved(top, folder)
    move = path_mover(top, ctx.home.resolve(), folder, names)
    steps = []
    config = ctx.local / "config.json"
    if config.is_file():
        steps += ctx.rewrite(config, lambda text: point_air_boss(move(text), top, folder), "your machine config")
        try:
            launch = air_boss_launch(point_air_boss(config.read_text(encoding="utf-8"), top, folder))
        except (OSError, UnicodeDecodeError):
            launch = None
        if isinstance(launch, str) and launch.strip() and names_top(launch, top):
            steps.append(ctx.tell(f"set flight_deck.air_boss.launch_dir in {ctx.shown(config)} to "
                                  f"{ctx.shown(ctx.public)}: it names the top of the repo, where the "
                                  "platform was, and the Air Boss works from the platform's folder"))
    for where, what in ((ctx.local / "skills", "a project skill"),
                        (ctx.local / "state" / "roles", "a role's notes or inbox")):
        if where.is_dir():
            for path in text_files(where):
                steps += ctx.rewrite(path, move, what)
    for note in ctx.paused_sessions().values():
        steps += ctx.rewrite(note, move, "a paused session's resume note")
    if ctx.check:
        return steps
    live = ctx.running_sessions()
    if live:
        steps.append(ctx.tell(
            f"these sessions started before the move and know the platform's old paths: "
            f"{', '.join(sorted(live))}. Stop each (`claude stop <name>`) and run `flight-deck start`, "
            "which resumes the standing roles"))
    caches = caches_left(top, names)
    if caches:
        def clear() -> None:
            for path in caches:
                shutil.rmtree(path)

        steps.append(ctx.auto("removed the folders the move left at the top of the repo with only "
                              f"Python's caches in them: {', '.join(f'{p.name}/' for p in caches)}",
                              clear))
    stale = stale_worktrees(top, folder)
    if stale:
        steps.append(ctx.tell(
            f"these worktrees of the repo are on a branch from before the move, so their commits get no "
            f"leak guard until it merges the move: {', '.join(ctx.shown(path) for path in stale)}"))
    if shutil.which("devin"):
        steps.append(ctx.tell(
            f"if you installed the Devin plugin from the repo, install it again from the folder, where its "
            f"manifest is now: `devin plugins install {plugin_source(top)}#{folder}`. Until then Devin "
            "sessions find no plugin at the top of the repo"))
    return steps
