#!/usr/bin/env python3
"""Tests for the migrations' own logic. Run: `python3 <this file>`."""

import json
import os
import subprocess
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_loader = SourceFileLoader("fd_prefix", str(Path(__file__).with_name("0001-fd-prefix.py")))
fd_prefix = module_from_spec(spec_from_loader("fd_prefix", _loader))
_loader.exec_module(fd_prefix)
_loader = SourceFileLoader("fd_land", str(Path(__file__).with_name("0005-fd-land.py")))
fd_land = module_from_spec(spec_from_loader("fd_land", _loader))
_loader.exec_module(fd_land)
_loader = SourceFileLoader("rules_split", str(Path(__file__).with_name("0006-rules-split.py")))
rules_split = module_from_spec(spec_from_loader("rules_split", _loader))
_loader.exec_module(rules_split)
_loader = SourceFileLoader("folder_move", str(Path(__file__).with_name("0007-flight-deck-folder.py")))
folder_move = module_from_spec(spec_from_loader("folder_move", _loader))
_loader.exec_module(folder_move)
_loader = SourceFileLoader("plugin_rename",
                           str(Path(__file__).with_name("0008-flight-deck-plugin.py")))
plugin_rename = module_from_spec(spec_from_loader("plugin_rename", _loader))
_loader.exec_module(plugin_rename)
_loader = SourceFileLoader("pass_names", str(Path(__file__).with_name("0010-pass-names.py")))
pass_names = module_from_spec(spec_from_loader("pass_names", _loader))
_loader.exec_module(pass_names)
_loader = SourceFileLoader("shared_files", str(Path(__file__).with_name("0011-shared-files.py")))
shared_files = module_from_spec(spec_from_loader("shared_files", _loader))
_loader.exec_module(shared_files)
_loader = SourceFileLoader("grok_build", str(Path(__file__).with_name("0012-grok-build.py")))
grok_build = module_from_spec(spec_from_loader("grok_build", _loader))
_loader.exec_module(grok_build)


class RenameTextTest(unittest.TestCase):
    """0001's renamer, over the forms the skills and their users' files name each other in."""

    def test_each_form_of_a_skill_reference_gets_the_new_name(self) -> None:
        # Arrange
        cases = {
            "type `/own flight-deck` to start": "type `/fd-own flight-deck` to start",
            "invoke /deliver to do it": "invoke /fd-deliver to do it",
            "the `eod` skill": "the `fd-eod` skill",
            "read `../deliver/refs/harness.md`": "read `../fd-deliver/refs/harness.md`",
            "~/.claude/skills/respawn/catchup.py": "~/.claude/skills/fd-respawn/catchup.py",
            "name: own\n": "name: fd-own\n",
            "- Skill(own)": "- Skill(fd-own)",
            '"skills": ["own", "pr-merge"]': '"skills": ["fd-own", "fd-pr-merge"]',
            "hand it to the deliver skill": "hand it to the fd-deliver skill",
            "via pr-babysit → pr-merge.": "via fd-pr-babysit → fd-pr-merge.",
        }

        # Act
        renamed = {text: fd_prefix.rename_text(text) for text in cases}

        # Assert
        self.assertEqual(renamed, cases)

    def test_english_words_and_things_that_arent_skills_are_left_alone(self) -> None:
        # Arrange
        texts = [
            "Own the rollout, on your own, and deliver it by Friday.",
            "~/.agents/local/state/merge-freeze.json",
            "run `respawn.sh --wait`, then `claude respawn <id>`",
            'subprocess.run(["claude", "respawn", s.id])',
            "claude --session-name x",
            "and/or own it",
            "~/.claude/cache/deliver/task.json",
            "rm -f ~/.claude/cache/pr-review/github-acme-web-12.json",
            "git show refs/pr-review/12:README.md",
        ]

        # Act
        renamed = [fd_prefix.rename_text(text) for text in texts]

        # Assert
        self.assertEqual(renamed, texts)

    def test_renaming_twice_changes_nothing_more(self) -> None:
        # Arrange
        once = fd_prefix.rename_text("`/own x`, `deliver`, skills/pr-review/SKILL.md, the own skill")

        # Act
        twice = fd_prefix.rename_text(once)

        # Assert
        self.assertEqual(twice, once)

    def test_the_narrow_form_changes_only_installed_skill_paths(self) -> None:
        # Arrange
        text = "alias c='~/.claude/skills/respawn/catchup.py' # respawn, pr-merge\n"

        # Act
        renamed = fd_prefix.rename_paths(text)

        # Assert
        self.assertEqual(renamed, "alias c='~/.claude/skills/fd-respawn/catchup.py' # respawn, pr-merge\n")


    def test_maintain_dotfiles_keeps_its_name_but_the_air_boss_moves_to_fd_maintain(self) -> None:
        # Arrange
        text = "land it with `maintain-dotfiles`, as /maintain-dotfiles says"
        config = '"skills": ["maintain-dotfiles", "own"], "duties": ["the maintain-dotfiles watch"]'

        # Act
        renamed, configured = fd_prefix.rename_text(text), fd_prefix.rename_config(config)

        # Assert
        self.assertEqual(renamed, text)
        self.assertEqual(configured,
                         '"skills": ["fd-maintain", "fd-own"], "duties": ["the fd-maintain watch"]')


class FdLandRenameTest(unittest.TestCase):
    """0005's renamer: the landing skill's old name, and nothing named after it."""

    def test_the_name_changes_but_a_file_named_for_it_doesnt(self) -> None:
        # Arrange
        text = "run /maintain-dotfiles. Its log is maintain-dotfiles.log; see skills/maintain-dotfiles/."

        # Act
        renamed = fd_land.rename_text(text)

        # Assert
        self.assertEqual(renamed, "run /fd-land. Its log is maintain-dotfiles.log; see skills/fd-land/.")


class RulesSplitTest(unittest.TestCase):
    """0006's date for the split, read from inside the folder the platform moved into after it."""

    def test_the_split_is_dated_by_its_own_commit_not_the_move_after_it(self) -> None:
        # Arrange
        identity = {"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
                    "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"}
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)

            def commit(message: str, when: int) -> None:
                stamp = f"@{when} +0000"
                env = {**os.environ, **identity, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}
                subprocess.run(["git", "-C", str(top), "add", "--all"], check=True)
                subprocess.run(["git", "-C", str(top), "commit", "--quiet", "-m", message], check=True, env=env)

            subprocess.run(["git", "init", "--quiet", str(top)], check=True)
            (top / "AGENTS.md").write_text("# Rules\n")
            commit("one person's rules", 1_000_000_000)
            (top / "AGENTS.md").write_text("# Flight Deck rules\n")
            commit("the split", 1_100_000_000)
            (top / "flight-deck").mkdir()
            subprocess.run(["git", "-C", str(top), "mv", "AGENTS.md", "flight-deck/"], check=True)
            commit("the move into a folder", 1_200_000_000)
            ctx = SimpleNamespace(public=top / "flight-deck",
                                  history_paths=lambda rel: [f"flight-deck/{rel}", rel])

            # Act
            since = rules_split.split_at(ctx)

        # Assert
        self.assertEqual(since, 1_100_000_000)


class FolderMoveTextTest(unittest.TestCase):
    """0007's rewrites: paths into the repo's old layout, and the Air Boss's launch folder."""

    HOME = Path("/u/someone")
    TOP = HOME / "code" / "dotfiles"

    def move(self, text: str) -> str:
        return folder_move.path_mover(self.TOP, self.HOME, "flight-deck", ["AGENTS.md", "bin", "skills", "tools"])(text)

    def config(self, boss_launch: str, role_launch: str) -> str:
        return ('{\n  "flight_deck": {\n    "air_boss": {\n      "name": "air-boss",\n'
                f'      "launch_dir": "{boss_launch}"\n    }}\n  }},\n'
                f'  "project_roles": {{"p": {{"lead": {{"launch_dir": "{role_launch}"}}}}}}\n}}\n')

    def test_each_form_of_a_path_into_the_old_layout_moves_into_the_folder(self) -> None:
        # Arrange
        cases = {
            "edit /u/someone/code/dotfiles/skills/fd-own/SKILL.md":
                "edit /u/someone/code/dotfiles/flight-deck/skills/fd-own/SKILL.md",
            "run `~/code/dotfiles/bin/flight-deck start`": "run `~/code/dotfiles/flight-deck/bin/flight-deck start`",
            '"$HOME/code/dotfiles/tools/claude/install.sh"': '"$HOME/code/dotfiles/flight-deck/tools/claude/install.sh"',
            "the rules, ${HOME}/code/dotfiles/AGENTS.md.": "the rules, ${HOME}/code/dotfiles/flight-deck/AGENTS.md.",
            "(~/code/dotfiles/skills)": "(~/code/dotfiles/flight-deck/skills)",
        }

        # Act
        moved = {text: self.move(text) for text in cases}

        # Assert
        self.assertEqual(moved, cases)

    def test_what_didnt_move_and_what_only_looks_like_it_is_left_alone(self) -> None:
        # Arrange
        texts = [
            "~/code/dotfiles/zsh/README.md",
            "~/code/dotfiles/README.md",
            "~/code/dotfiles/skills.md",
            "~/code/dotfiles-private/skills/fd-own",
            "~/code/dotfiles/flight-deck/skills/fd-own",
            "/srv/u/someone/code/dotfiles/skills",
            "skills/fd-own/SKILL.md",
        ]

        # Act
        moved = [self.move(text) for text in texts]

        # Assert
        self.assertEqual(moved, texts)

    def test_only_the_air_boss_launch_folder_moves_and_only_from_the_top(self) -> None:
        # Arrange
        top, inside = str(self.TOP), f"{self.TOP}/flight-deck"
        cases = {
            self.config(top, top): self.config(inside, top),
            self.config("~/code/dotfiles", top): self.config("~/code/dotfiles/flight-deck", top),
            self.config(inside, top): self.config(inside, top),
            self.config("/elsewhere", top): self.config("/elsewhere", top),
            '{"flight_deck": {"air_boss": {}}}': '{"flight_deck": {"air_boss": {}}}',
            "not json": "not json",
        }

        # Act
        with mock.patch.dict(os.environ, {"HOME": str(self.HOME)}):
            pointed = {text: folder_move.point_air_boss(text, self.TOP, "flight-deck") for text in cases}

        # Assert
        self.assertEqual(pointed, cases)


class FakeDevin:
    """`devin plugins` over the plugins a machine has, each a name and a GitHub source. One
    installed from a source arrives under the name its manifest there says."""

    def __init__(self, *plugins: tuple[str, str], arrives_as: str = "flight-deck",
                 replaces: bool = True) -> None:
        self.plugins = list(plugins)
        self.arrives_as = arrives_as
        self.replaces = replaces
        """Whether installing a source replaces a plugin installed from it, or adds another."""
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        command, target = args[0], args[-1]
        url = f"https://github.com/{target}"
        if command == "install":
            if self.replaces:
                self.plugins = [p for p in self.plugins if p[1] != url]
            self.plugins.append((self.arrives_as, url))
        elif command == "remove":
            named = [p for p in self.plugins if p[0] == target]
            found = named if len(named) == 1 else [p for p in self.plugins if p[1] == url]
            if len(found) != 1:
                raise RuntimeError(f"`devin plugins remove` failed: no one plugin is {target}")
            self.plugins.remove(found[0])
        return self.listing() if command == "list" else ""

    def listing(self) -> str:
        names = [name for name, _ in self.plugins]
        rows = [(f"{name} ({url.rsplit('/', 1)[1]})" if names.count(name) > 1 else name, url)
                for name, url in self.plugins]
        width = max((len(label) for label, _ in rows), default=0)
        return f"Plugins  {len(rows)} installed\n\n" + "".join(
            f"  {label:<{width}}  v1.0.0       {url}\n" for label, url in rows)

    def changes(self) -> list[tuple[str, ...]]:
        """@returns the installs and removals it ran, in order."""
        return [call for call in self.calls if call[0] != "list"]


class FlightDeckPluginTest(unittest.TestCase):
    """0008's plan and its steps: this repo's Devin plugin moves from dotfiles to flight-deck."""

    TOP = "https://github.com/someone/dotfiles"
    FOLDER = TOP + "#flight-deck"

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        top = Path(self.tmp.name)
        subprocess.run(["git", "init", "--quiet", str(top)], check=True)
        subprocess.run(["git", "-C", str(top), "remote", "add", "origin", f"{self.TOP}.git"],
                       check=True)
        (top / "flight-deck").mkdir()
        self.ctx = SimpleNamespace(public=top / "flight-deck",
                                   auto=lambda says, apply: SimpleNamespace(says=says, apply=apply))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def migrate(self, devin: FakeDevin, found: bool = True) -> tuple[list, list]:
        """@returns the plan, each of its steps run, and the next plan after them."""
        with mock.patch.object(plugin_rename, "devin", devin), \
                mock.patch("shutil.which", return_value="/usr/bin/devin" if found else None):
            steps = plugin_rename.plan(self.ctx)
            for step in steps:
                step.apply()
            return steps, plugin_rename.plan(self.ctx)

    def test_a_machine_without_devin_has_nothing_to_do(self) -> None:
        # Arrange
        devin = FakeDevin(("dotfiles", self.TOP))

        # Act
        steps, _ = self.migrate(devin, found=False)

        # Assert
        self.assertEqual((steps, devin.calls), ([], []))

    def test_devin_without_this_repos_plugin_has_nothing_to_do(self) -> None:
        # Arrange
        devin = FakeDevin(("tools", "https://github.com/acme/market#plugins/tools"),
                          ("dotfiles", "https://github.com/someone-else/dotfiles"))

        # Act
        steps, _ = self.migrate(devin)

        # Assert
        self.assertEqual((steps, devin.changes()), ([], []))

    def test_the_old_plugin_from_the_top_is_installed_from_the_folder_then_removed(self) -> None:
        # Arrange
        devin = FakeDevin(("dotfiles", self.TOP))

        # Act
        _, after = self.migrate(devin)

        # Assert
        self.assertEqual(devin.changes(), [("install", "-y", "someone/dotfiles#flight-deck"),
                                           ("remove", "-y", "dotfiles")])
        self.assertEqual(devin.plugins, [("flight-deck", self.FOLDER)])
        self.assertEqual(after, [])

    def test_the_old_plugin_from_the_folder_ends_as_the_new_one_either_way(self) -> None:
        for replaces in (True, False):  # whether devin reinstalls a source in place or beside it
            with self.subTest(replaces=replaces):
                # Arrange
                devin = FakeDevin(("dotfiles", self.FOLDER), replaces=replaces)

                # Act
                _, after = self.migrate(devin)

                # Assert
                self.assertEqual(devin.plugins, [("flight-deck", self.FOLDER)])
                self.assertEqual(after, [])

    def test_a_machine_already_migrated_has_nothing_to_do(self) -> None:
        # Arrange
        devin = FakeDevin(("flight-deck", self.FOLDER))

        # Act
        steps, _ = self.migrate(devin)

        # Assert
        self.assertEqual((steps, devin.changes()), ([], []))

    def test_another_repos_dotfiles_plugin_stays_and_ours_goes_by_its_source(self) -> None:
        # Arrange
        theirs = ("dotfiles", "https://github.com/someone-else/dotfiles")
        devin = FakeDevin(("dotfiles", self.TOP), theirs)

        # Act
        self.migrate(devin)

        # Assert
        self.assertIn(("remove", "-y", "someone/dotfiles"), devin.changes())
        self.assertEqual(devin.plugins, [theirs, ("flight-deck", self.FOLDER)])

    def test_nothing_is_removed_when_the_new_one_arrives_under_the_old_name(self) -> None:
        # Arrange: GitHub's manifest doesn't have the new name yet.
        devin = FakeDevin(("dotfiles", self.FOLDER), arrives_as="dotfiles")

        # Act
        with self.assertRaisesRegex(RuntimeError, "arrived without the name flight-deck"):
            self.migrate(devin)

        # Assert
        self.assertEqual(devin.changes(), [("install", "-y", "someone/dotfiles#flight-deck")])
        self.assertEqual(devin.plugins, [("dotfiles", self.FOLDER)])



class PassNamesTextTest(unittest.TestCase):
    """Links and paths to the renamed review passes (migration 0010)."""

    PASSES = "skills/fd-self-review/passes/"

    def test_each_form_of_a_link_to_a_pass_gets_the_new_name(self) -> None:
        # Arrange
        cases = [
            ("skills/fd-write-code/refs/principles.md",
             "[`design.md`](../../fd-self-review/passes/design.md)",
             "[`architecture.md`](../../fd-self-review/passes/architecture.md)"),
            (self.PASSES + "stack/go.md", "[`docs.md`](../docs.md#what-to-cut)",
             "[`written-docs.md`](../written-docs.md#what-to-cut)"),
            (self.PASSES + "ux.md", "[x](./design.md) and [y](<docs.md>)",
             "[x](./architecture.md) and [y](<written-docs.md>)"),
            (self.PASSES + "ux.md", "[ref]: design.md", "[ref]: architecture.md"),
            ("skills/deploy/SKILL.md", "[design.md](~/.claude/skills/fd-self-review/passes/design.md)",
             "[architecture.md](~/.claude/skills/fd-self-review/passes/architecture.md)"),
            ("skills/fd-self-review/SKILL.md", "as `passes/docs.md` says",
             "as `passes/written-docs.md` says"),
        ]

        # Act
        got = [pass_names.renamed(text, rel) for rel, text, _ in cases]

        # Assert
        self.assertEqual(got, [want for _, _, want in cases])

    def test_what_only_looks_like_a_pass_is_left_alone(self) -> None:
        # Arrange
        cases = [
            (self.PASSES + "personal-conventions/go.md", "[a](docs.md) is a sibling here"),
            (self.PASSES + "ux.md", "[^1]: design.md is a footnote"),
            ("README.md", "docs/design.md and lint/passes/design.md"),
            ("skills/fd-pr-review/SKILL.md", "its own `passes/docs.md`"),
            ("README.md", "[`design.md`](https://example.com/passes/design.md)"),
            (self.PASSES + "ux.md", "[up](../../../../../design.md) and [none]()"),
        ]

        # Act
        got = [pass_names.renamed(text, rel) for rel, text in cases]

        # Assert
        self.assertEqual(got, [text for _, text in cases])

    def test_renaming_twice_changes_nothing_more(self) -> None:
        # Arrange
        text = "[`design.md`](../../fd-self-review/passes/design.md), fd-self-review/passes/docs.md"
        once = pass_names.renamed(text, "skills/fd-write-code/refs/principles.md")

        # Act
        twice = pass_names.renamed(once, "skills/fd-write-code/refs/principles.md")

        # Assert
        self.assertEqual(twice, once)


class GrokBuildConfigTest(unittest.TestCase):
    """`pass_models`' entry for Cursor, under its new name (migration 0012)."""

    def test_cursors_models_go_under_grok_and_the_rest_stays(self) -> None:
        # Arrange
        config = {"author": "é", "pass_models": {"claude": {"ux": False},
                                                 "cursor": {"ux": {"model": "model-a"}}}}

        # Act
        changed = grok_build.renamed(json.dumps(config))

        # Assert
        self.assertEqual(json.loads(changed), {
            "author": "é", "pass_models": {"claude": {"ux": False},
                                           "grok": {"ux": {"model": "model-a"}}}})
        self.assertEqual(grok_build.renamed(changed), changed)

    def test_what_grok_says_already_wins(self) -> None:
        # Arrange
        config = {"pass_models": {"cursor": {"ux": False, "security": False},
                                  "grok": {"ux": {"model": "model-a"}}}}

        # Act
        changed = json.loads(grok_build.renamed(json.dumps(config)))

        # Assert
        self.assertEqual(changed["pass_models"],
                         {"grok": {"ux": {"model": "model-a"}, "security": False}})

    def test_a_config_without_one_is_left_as_written(self) -> None:
        for text in ('{"pass_models":   {"claude": {}}}', '{}', '[]', '{"pass_models": {"cursor": 1}}',
                     '{"cursor": {}}', 'not JSON'):
            with self.subTest(text):
                # Act
                changed = grok_build.renamed(text)

                # Assert
                self.assertEqual(changed, text)


class SharedFilesTextTest(unittest.TestCase):
    """Paths to the files the skills share (migration 0011)."""

    def test_each_form_of_a_path_to_a_shared_file_gets_its_new_place(self) -> None:
        # Arrange
        cases = [
            ("skills/fd-own/refs/yours.md", "as `../fd-deliver/refs/ledger.md` says",
             "as `../fd-refs/ledger.md` says"),
            ("skills/fd-own/refs/yours.md", "[the log](../../fd-usage-insights/refs/run-log.md#runs)",
             "[the log](../../fd-refs/run-log.md#runs)"),
            ("", "~/.claude/skills/fd-deliver/refs/shared-checkout.md",
             "~/.claude/skills/fd-refs/shared-checkout.md"),
            ("skills/fd-deliver/refs/yours.md", "besides `refs/harness.md`",
             "besides `../fd-refs/harness.md`"),
            ("skills/fd-usage-insights/refs/yours.md", "see refs/run-log.md.",
             "see ../fd-refs/run-log.md."),
        ]

        # Act
        got = [shared_files.pointed(text, rel) for rel, text, _ in cases]
        again = [shared_files.pointed(text, rel) for (rel, _, _), text in zip(cases, got)]

        # Assert
        self.assertEqual(got, [want for _, _, want in cases])
        self.assertEqual(again, got)

    def test_what_only_looks_like_a_shared_file_is_left_alone(self) -> None:
        # Arrange
        cases = [
            ("skills/fd-deliver/refs/yours.md", "a bare `ledger.md`, and `refs/yours.md`"),
            ("skills/fd-own/SKILL.md", "its own `refs/ledger.md`"),
            ("", "fd-deliver/refs/run-log.md and my-fd-deliver/refs/ledger.md"),
            ("", "fd-deliver/ledger.py, fd-deliver/refs/ledger.mdx"),
        ]

        # Act
        got = [shared_files.pointed(text, rel) for rel, text in cases]

        # Assert
        self.assertEqual(got, [text for _, text in cases])


if __name__ == "__main__":
    unittest.main()
