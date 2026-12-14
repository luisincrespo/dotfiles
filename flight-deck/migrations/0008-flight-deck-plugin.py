"""Flight Deck's Devin plugin is named flight-deck now, not dotfiles.

It took the repo's name when it was the whole repo. Since Flight Deck moved into a folder of its
own, the plugin is that folder, and it takes the platform's name: in Devin its skills are
`/flight-deck:<skill>` now, not `/dotfiles:<skill>`. Flight Deck refreshes the plugin by the name in
its manifest, so one installed under the old name would stop being refreshed.

On this machine, when Devin has this repo's plugin under the old name, installed from the top of
the repo before the move or from the folder since, it:
- installs it again from the folder, where it arrives as flight-deck, in your personal plugins, so
  your cloud sessions have it too;
- then removes the old one. A plugin named dotfiles from any other repo stays.

What it can't do: anything you wrote that calls a skill as `/dotfiles:<skill>`, such as a Devin
playbook, needs `/flight-deck:<skill>` now.
"""

import re
import shutil
import subprocess
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from typing import NamedTuple

OLD, NEW = "dotfiles", "flight-deck"

_SOURCE = re.compile(r"https://github\.com/([^/\s#]+/[^/\s#]+?)(?:\.git)?/?(?:#(\S*))?")


def _migration(name: str):
    """@returns another migration in this folder, loaded as a module."""
    loader = SourceFileLoader(f"migration_{name.replace('-', '_')}",
                              str(Path(__file__).with_name(f"{name}.py")))
    module = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


folder_move = _migration("0007-flight-deck-folder")
"""0007, whose reads of the repo this shares: git's output, and the repo's name on GitHub."""


class Plugin(NamedTuple):
    """A plugin Devin has installed from GitHub."""

    name: str
    repo: str
    """owner/repo."""
    folder: str
    """Where in the repo its manifest is: "" for the top."""
    source: str
    """As `devin plugins list` shows it."""

    def is_from(self, repo: str, folder: str) -> bool:
        """@returns whether it's installed from this folder of this repo."""
        return self.repo.casefold() == repo.casefold() and self.folder == folder


def devin(*args: str) -> str:
    """@returns what a `devin plugins` command printed.

    @raises RuntimeError: when it fails, with what it said.
    """
    run = subprocess.run(["devin", "plugins", *args], capture_output=True, text=True)
    if run.returncode != 0:
        said = (run.stderr or run.stdout).strip()[-300:]
        raise RuntimeError(f"`devin plugins {' '.join(args)}` failed: {said}")
    return run.stdout


def installed() -> list[Plugin]:
    """@returns the plugins Devin has from GitHub. A row of the list is the name, with its source
    after it in brackets when another plugin has the same name, then the version and the source."""
    found = []
    for line in devin("list").splitlines():
        fields = re.split(r"\s{2,}", line.strip())
        source = next((m for m in map(_SOURCE.fullmatch, fields[1:]) if m), None)
        if source:
            found.append(Plugin(fields[0].split(" (")[0], source[1], (source[2] or "").strip("/"),
                                source[0]))
    return found


def install(source: str, repo: str, folder: str) -> None:
    """Install the plugin from the folder, at personal scope, and check it arrived under its new
    name. It arrives under the old one while GitHub's manifest still says it, and removing the old
    plugin then could remove the one just installed."""
    devin("install", "-y", source)
    if not any(p.name == NEW and p.is_from(repo, folder) for p in installed()):
        raise RuntimeError(f"the plugin from {source} arrived without the name {NEW}, so the old "
                           f"one stays: the manifest on GitHub has to name it {NEW} first")


def retire(old: Plugin) -> None:
    """Remove an old plugin, unless installing the new one already replaced it. Devin takes a
    plugin by its name, or by its source when another plugin has the same name."""
    plugins = installed()
    if old not in plugins:
        return
    if sum(p.name == old.name for p in plugins) == 1:
        target = old.name
    else:
        target = f"{old.repo}#{old.folder}" if old.folder else old.repo
    devin("remove", "-y", target)


def plan(ctx) -> list:
    """@returns the steps that move this repo's Devin plugin to its new name."""
    if not shutil.which("devin"):
        return []
    repo = folder_move.plugin_source(ctx.public)
    folder = folder_move.git(ctx.public, "rev-parse", "--show-prefix").rstrip("/")
    plugins = installed()
    # The top's goes first: once it's gone, the folder's, if reinstalling left one, is the only
    # plugin of its name, which Devin takes by the name alone.
    old = sorted((p for p in plugins if p.name == OLD
                  and (p.is_from(repo, "") or p.is_from(repo, folder))), key=lambda p: p.folder)
    if not old:
        return []
    source = f"{repo}#{folder}" if folder else repo
    steps = []
    if not any(p.name == NEW and p.is_from(repo, folder) for p in plugins):
        steps.append(ctx.auto(f"Devin: installed the plugin again from {source}, named {NEW} now, "
                              "in your personal plugins", lambda: install(source, repo, folder)))
    steps += [ctx.auto(f"Devin: replaced the old plugin, {OLD} from {p.source}, with {NEW}",
                       lambda p=p: retire(p)) for p in old]
    return steps
