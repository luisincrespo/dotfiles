"""Flight Deck moved into a folder of its own, flight-deck/, in its repo.

Everything it had at the top of the repo is in that folder now: the skills, `bin/flight-deck`, the
installers, the leak guard and `AGENTS.md`. So the platform is one folder, apart from whatever else
its repo holds: a first step toward a repo of its own. The Air Boss starts in the folder, with the
Claude Code setting it needs beside it.

On this machine it:
- points the Air Boss's `launch_dir` in ~/.agents/local/config.json at the folder, when it names the
  top of the repo, where the platform was;
- points the old-layout paths in your machine config, project skills, the roles' notes and inboxes,
  and the notes of sessions paused for the day at the folder, after a backup;
- removes the folders the move left at the top of the repo with only Python's caches in them: git
  doesn't track those, so the pull left them behind.

The installer then points every link at the folder, and `start` relinks the `flight-deck` command.
The leak guard needs nothing: `.githooks` at the top of the repo is a link to the folder's now, so
git finds the hooks where it always has, and a branch from before the move still has its own there.

What it can't do: sessions already running know the old paths, so restart them; a Devin plugin
installed from the repo has to be installed again from the folder; a cloud environment whose setup
script runs the installer at its old path needs `flight-deck/` added to that path; and work from
before the move that a merge kept at the top of the repo, such as a skill from commits that weren't
pushed, has to be moved into the folder: it names each.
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


MOVED = [".devin-plugin", ".githooks", "AGENTS.md", "bin", "local", "migrations", "skills", "tools"]
"""What moved from the top of the repo into the platform's folder. Pinned, not read from the repo:
the top may hold some of these names again later, for something else."""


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
    tops = "|".join(map(re.escape, sorted(forms, key=len, reverse=True)))
    pattern = re.compile(r"(?<![\w./~$-])(" + tops + r")/(" + "|".join(map(re.escape, names))
                         + r")(?=/|$|[^\w.-]|\.(?!\w))")
    return lambda text: pattern.sub(lambda match: f"{match[1]}/{folder}/{match[2]}", text)


def names_top(launch: object, top: Path) -> bool:
    """@returns whether a launch folder, as config writes it, is the top of the repo."""
    return (isinstance(launch, str) and bool(launch.strip())
            and Path(os.path.expandvars(os.path.expanduser(launch))).resolve() == top.resolve())


def air_boss_launch(text: str) -> object:
    """@returns the Air Boss's launch_dir in a config's text; None when it has none or doesn't
    parse."""
    try:
        boss = json.loads(text).get("flight_deck", {}).get("air_boss", {})
        return boss.get("launch_dir")
    except (ValueError, AttributeError):
        return None


def point_air_boss(text: str, top: Path, folder: str) -> str:
    """@returns the config with the Air Boss's launch_dir moved into the folder when it names the
    top of the repo, keeping the rest of the file as it's written; else the config as it was."""
    launch = air_boss_launch(text)
    if not names_top(launch, top):
        return text
    new = f"{launch.rstrip('/')}/{folder}"
    section = re.search(r'"air_boss"\s*:\s*\{', text)
    value = re.compile(r'("launch_dir"\s*:\s*)' + re.escape(json.dumps(launch, ensure_ascii=False)))
    match = value.search(text, section.end()) if section else None
    if not match:
        return text
    changed = (text[:match.start()] + match[1] + json.dumps(new, ensure_ascii=False)
               + text[match.end():])
    # The first launch_dir after the Air Boss's brace is its own unless the file is shaped oddly:
    # then nothing changes, and the plan says what to set by hand.
    return changed if air_boss_launch(changed) == new else text


def set_up_before(home: Path, top: Path, folder: str) -> bool:
    """@returns whether this machine had the platform before the move: its checkout of the repo had
    a commit from before it, as the checkout's reflog remembers, or its `flight-deck` command or a
    skill links to where the platform sat at the top of the repo. The installer points the links at
    the folder, so after it runs, the reflog is what still says so. Only such a machine can have
    sessions or a Devin plugin from before the move."""
    shas = dict.fromkeys(git(top, "log", "--walk-reflogs", "--format=%H", "HEAD").split())
    if shas:
        listed = subprocess.run(["git", "-C", str(top), "cat-file", "--batch-check"],
                                input="".join(f"{sha}:{folder}\n" for sha in shas),
                                capture_output=True, text=True)
        if any(line.endswith(" missing") for line in listed.stdout.splitlines()):
            return True
    links = [home / ".local" / "bin" / "flight-deck",
             *sorted((home / ".claude" / "skills").glob("*"))]
    for link in links:
        if not link.is_symlink():
            continue
        target = Path(os.path.realpath(link.parent / os.readlink(link)))
        if target.is_relative_to(top) and not target.is_relative_to(top / folder):
            return True
    return False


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


def left_at_top(top: Path, folder: str, names: list[str]) -> dict[str, bool]:
    """@returns what to move into the folder to take the files at the top of the repo, among the
    names that moved, that nothing installs from there: work from before the move that a merge kept
    at its old path, such as a skill from commits that weren't pushed. Each is the first part of a
    file's path the folder doesn't have yet and upstream has nothing under, or the whole path, with
    whether git tracks any file in it. A file upstream has there is the repo's own, and so is the
    link to the folder's hooks; Python's caches and Finder's folder settings are no one's."""
    def listed(*args: str) -> list[str]:
        return [path for path in git(top, *args, "--", *names).split("\0") if path]

    # Without an upstream, the remote's default branch stands in for it; without either, nothing
    # tells a tracked file of the repo's own from work, so only untracked files count.
    base = next((ref for ref in ("@{u}", "origin/HEAD")
                 if git(top, "rev-parse", "--verify", "--quiet", ref)), "")
    upstream = set(listed("ls-tree", "-r", "-z", "--name-only", base)) if base else set()
    files = [(path, True) for path in listed("ls-files", "-z") if base and path not in upstream]
    files += [(path, False) for path in listed("ls-files", "-z", "--others", "--exclude-standard")]
    found: dict[str, bool] = {}
    for path, tracked in files:
        here, parts = top / path, Path(path).parts
        if ("__pycache__" in parts or parts[-1] == ".DS_Store" or not os.path.lexists(here)
                or here.is_symlink() and Path(os.path.realpath(here)).is_relative_to(top / folder)):
            continue
        heads = ("/".join(parts[:n]) for n in range(1, len(parts) + 1))
        unit = next((head for head in heads if not os.path.lexists(top / folder / head)
                     and not any(own.startswith(f"{head}/") for own in upstream)), path)
        found[unit] = found.get(unit, False) or tracked
    return found


def move_into(top: Path, shown: str, folder: str, unit: str, tracked: bool) -> str:
    """@returns how to move a part of the repo's top into the same place in the folder: by git when
    it tracks any of it, creating the folders it goes into when the folder lacks them."""
    if os.path.lexists(top / folder / unit):
        return f"fold `{unit}` into the folder's own"
    parent = Path(folder, unit).parent
    make = "" if (top / parent).is_dir() else f"mkdir -p {shown}/{parent} && "
    move = (f"git -C {shown} mv {unit} {folder}/{unit}" if tracked
            else f"mv {shown}/{unit} {shown}/{folder}/{unit}")
    return f"`{make}{move}`"


def plugin_source(top: Path) -> str:
    """@returns the repo as `devin plugins install` names a GitHub one, owner/repo, from its
    origin."""
    url = git(top, "remote", "get-url", "origin")
    match = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return match[1] if match else "<owner>/<repo>"


def plan(ctx) -> list:
    """@returns the steps that bring this machine's files to the platform's folder."""
    folder = git(ctx.public, "rev-parse", "--show-prefix").rstrip("/")
    if not folder:  # the platform is its repo's whole: nothing moved
        return []
    top = Path(git(ctx.public, "rev-parse", "--show-toplevel"))
    move = path_mover(top, ctx.home.resolve(), folder, MOVED)
    steps = []
    config = ctx.local / "config.json"
    if config.is_file():
        steps += ctx.rewrite(config, lambda text: point_air_boss(move(text), top, folder),
                             "your machine config")
        try:
            text = config.read_text(encoding="utf-8")
            launch = air_boss_launch(point_air_boss(text, top, folder))
        except (OSError, UnicodeDecodeError):
            launch = None
        if names_top(launch, top):
            steps.append(ctx.tell(
                f"set flight_deck.air_boss.launch_dir in {ctx.shown(config)} to "
                f"{ctx.shown(ctx.public)}: it names the top of the repo, where the platform was, "
                "and the Air Boss works from the platform's folder"))
    for where, what in ((ctx.local / "skills", "a project skill"),
                        (ctx.local / "state" / "roles", "a role's notes or inbox")):
        if where.is_dir():
            for path in ctx.text_files(where):
                steps += ctx.rewrite(path, move, what)
    for note in ctx.paused_sessions().values():
        steps += ctx.rewrite(note, move, "a paused session's resume note")
    # What the move left in the repo shows itself, whenever this machine was set up.
    caches = caches_left(top, MOVED)
    if caches:
        def clear() -> None:
            for path in caches:
                shutil.rmtree(path)

        steps.append(ctx.auto("removed the folders the move left at the top of the repo with only "
                              f"Python's caches in them: {', '.join(f'{p.name}/' for p in caches)}",
                              clear))
    left = left_at_top(top, folder, MOVED)
    if left:
        moves = [move_into(top, ctx.shown(top), folder, unit, tracked)
                 for unit, tracked in left.items()]
        more = f", and {len(moves) - 10} more like them" if len(moves) > 10 else ""
        steps.append(ctx.tell(
            "nothing installs these from the top of the repo, where the platform was before the "
            "move: work from then that a merge kept at its old path, such as a skill from commits "
            f"that weren't pushed. Move each into the folder, then commit: {'; '.join(moves[:10])}"
            f"{more}"))
    if ctx.check or not set_up_before(ctx.home, top, folder):
        return steps
    live = ctx.running_sessions()
    if live:
        steps.append(ctx.tell(
            f"these sessions started before the move and know the platform's old paths: "
            f"{', '.join(sorted(live))}. Restart each when it reaches a stopping point: stop it "
            "with `claude stop <id>`, its sessionId in `claude agents --json`. `flight-deck start` "
            "brings back the standing roles, such as the Air Boss; `claude attach <id>` brings "
            "back any other, with its conversation"))
    if shutil.which("devin"):
        steps.append(ctx.tell(
            f"if you installed the Devin plugin from the repo, install it again from the folder, "
            f"where its manifest is now: `devin plugins install {plugin_source(top)}#{folder}`. "
            "Until then Devin sessions find no plugin at the top of the repo"))
    return steps
