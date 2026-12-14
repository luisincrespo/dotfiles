#!/usr/bin/env python3
"""Tests for the migrations' own logic. Run: `python3 <this file>`."""

import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

_loader = SourceFileLoader("fd_prefix", str(Path(__file__).with_name("0001-fd-prefix.py")))
fd_prefix = module_from_spec(spec_from_loader("fd_prefix", _loader))
_loader.exec_module(fd_prefix)
_loader = SourceFileLoader("fd_land", str(Path(__file__).with_name("0005-fd-land.py")))
fd_land = module_from_spec(spec_from_loader("fd_land", _loader))
_loader.exec_module(fd_land)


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


if __name__ == "__main__":
    unittest.main()
