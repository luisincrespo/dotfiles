#!/usr/bin/env python3
"""Tests for the migrations' own logic. Run: `python3 <this file>`."""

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


if __name__ == "__main__":
    unittest.main()
