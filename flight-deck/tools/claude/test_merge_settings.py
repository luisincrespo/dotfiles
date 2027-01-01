#!/usr/bin/env python3
"""Tests for merge-settings.py: what ends up in a machine's own settings file."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
_loader = SourceFileLoader("merge_settings", str(Path(__file__).with_name("merge-settings.py")))
merge_settings = module_from_spec(spec_from_loader("merge_settings", _loader))
_loader.exec_module(merge_settings)


def hook(command: str, **fields) -> dict:
    """@returns a PreToolUse entry running this command."""
    return {"matcher": "Bash", "hooks": [{"type": "command", "command": command, **fields}]}


class MergeTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / "settings.json"

    def install(self, *layers: dict, dry: bool = False) -> str:
        """Merge these stable files into the target, in order.

        @returns what it printed."""
        paths = []
        for number, layer in enumerate(layers):
            paths.append(self.root / f"stable{number}.json")
            paths[-1].write_text(json.dumps(layer), encoding="utf-8")
        argv = ["merge-settings.py", *map(str, paths), str(self.target), *(["--dry-run"] if dry else [])]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(merge_settings.main(), 0)
        return out.getvalue()

    def settings(self) -> dict:
        return json.loads(self.target.read_text(encoding="utf-8"))

    def hooks(self) -> list:
        return self.settings().get("hooks", {}).get("PreToolUse", [])

    def test_a_companion_that_names_no_hooks_keeps_the_platforms(self):
        # Arrange
        platform = {"hooks": {"PreToolUse": [hook("guard")]}}
        companion = {"preferredNotifChannel": "ghostty"}

        # Act
        self.install(platform, companion)
        self.install(platform, companion)

        # Assert
        self.assertEqual(self.hooks(), [hook("guard")])
        self.assertEqual(self.settings()["preferredNotifChannel"], "ghostty")

    def test_both_files_hooks_are_kept_beside_the_machines_own(self):
        # Arrange
        self.target.write_text(json.dumps({"hooks": {"PreToolUse": [hook("mine")]}}), encoding="utf-8")

        # Act
        self.install({"hooks": {"PreToolUse": [hook("guard")]}}, {"hooks": {"PreToolUse": [hook("private")]}})

        # Assert
        self.assertEqual(self.hooks(), [hook("mine"), hook("guard"), hook("private")])

    def test_a_changed_hook_replaces_the_one_shipped_before(self):
        # Arrange
        self.install({"hooks": {"PreToolUse": [hook("guard")]}}, {})

        # Act
        self.install({"hooks": {"PreToolUse": [hook("guard", timeout=600)]}}, {})

        # Assert
        self.assertEqual(self.hooks(), [hook("guard", timeout=600)])

    def test_a_companions_hooks_go_when_its_file_does(self):
        # Arrange
        platform = {"hooks": {"PreToolUse": [hook("guard")]}}
        self.install(platform, {"hooks": {"PreToolUse": [hook("private")]}})

        # Act
        self.install(platform)

        # Assert
        self.assertEqual(self.hooks(), [hook("guard")])

    def test_the_companions_keys_win_and_merge_one_level_down(self):
        # Arrange
        self.target.write_text(json.dumps({"permissions": {"allow": ["x"]}}), encoding="utf-8")
        platform = {"effortLevel": "xhigh", "permissions": {"defaultMode": "auto"}}
        companion = {"effortLevel": "high", "permissions": {"deny": ["y"]}}

        # Act
        self.install(platform, companion)
        again = self.install(platform, companion)

        # Assert
        self.assertEqual(self.settings(), {
            "permissions": {"allow": ["x"], "defaultMode": "auto", "deny": ["y"]}, "effortLevel": "high"})
        self.assertIn("already matches", again)

    def test_the_new_copy_is_never_readable_by_others(self):
        # Arrange
        self.target.write_text("{}", encoding="utf-8")
        self.target.chmod(0o600)
        modes = []
        chmod = merge_settings.os.chmod

        def watched(path, mode):
            modes.append(Path(path).stat().st_mode & 0o777)
            chmod(path, mode)

        # Act
        with mock.patch.object(merge_settings.os, "chmod", watched):
            self.install({"effortLevel": "high"})

        # Assert
        self.assertEqual([*modes, self.target.stat().st_mode & 0o777], [0o600, 0o600])

    def test_a_failed_write_leaves_the_target_and_nothing_else(self):
        # Arrange
        self.target.write_text("{}", encoding="utf-8")

        # Act
        with mock.patch.object(merge_settings.os, "replace", side_effect=OSError("full")), \
                self.assertRaises(OSError):
            self.install({"effortLevel": "high"})

        # Assert
        self.assertEqual(self.settings(), {})
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["settings.json", "stable0.json"])

    def test_a_dry_run_says_what_it_would_set_and_writes_nothing(self):
        # Arrange
        layers = ({"effortLevel": "xhigh"}, {"effortLevel": "high"})

        # Act
        said = self.install(*layers, dry=True)

        # Assert
        self.assertIn("would set effortLevel: None -> 'high'", said)
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
