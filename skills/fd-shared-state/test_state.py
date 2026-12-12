#!/usr/bin/env python3
"""Tests for the fd-shared-state backends. Run: `python3 <this file>`."""

import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import state

FREEZE = "state/merge-freeze.json"


class GitBackendTest(unittest.TestCase):
    """Two machines sharing one branch of a bare repo standing in for the private remote."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.remote = root / "remote.git"
        subprocess.run(["git", "init", "--quiet", "--bare", str(self.remote)], check=True)
        self.spec = f"git:{self.remote}#agents-state"
        self.a = root / "a" / "local"
        self.b = root / "b" / "local"
        self.on(self.a, "agree")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def on(self, machine: Path, verb: str, *args: str) -> tuple[int, str]:
        """Run state.py as that machine would, returning its exit code and output."""
        env = {"AGENTS_STATE": self.spec, "AGENTS_LOCAL": str(machine)}
        with mock.patch.dict(os.environ, env), \
                mock.patch("sys.stdout", new_callable=lambda: _Capture()) as out, \
                mock.patch("sys.stderr", new=out):
            code = state.main([verb, *args])
        return code, out.getvalue()

    def write(self, machine: Path, path: str, text: str) -> None:
        file = machine / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def both_change_config(self) -> None:
        """Share config.json, then have machine a push one change to it and b make another."""
        self.write(self.a, "config.json", '{"v": 0}')
        self.on(self.a, "init", "--from-local")
        self.on(self.b, "pull")
        self.write(self.a, "config.json", '{"v": "a"}')
        self.on(self.a, "push")
        self.write(self.b, "config.json", '{"v": "b"}')

    def remote_files(self) -> set[str]:
        run = subprocess.run(["git", f"--git-dir={self.remote}", "ls-tree", "-r", "--name-only",
                              "agents-state"], capture_output=True, text=True, check=True)
        return set(run.stdout.split())

    def test_init_from_local_shares_only_the_shared_set(self) -> None:
        # Arrange
        self.write(self.a, "config.json", "{}")
        self.write(self.a, "state/roles/linear-p1/lead/notes.md", "notes")
        self.write(self.a, "state/run-log.jsonl", "{}")
        self.write(self.a, "config.example.json", "{}")

        # Act
        code, _ = self.on(self.a, "init", "--from-local")

        # Assert
        self.assertEqual(code, 0)
        self.assertEqual(self.remote_files(),
                         {"config.json", "state/roles/linear-p1/lead/notes.md",
                          f"{state.AGREED}{hashlib.sha256(self.spec.encode()).hexdigest()[:16]}.json"})

    def test_first_pull_takes_the_shared_copy_and_backs_up_what_was_there(self) -> None:
        # Arrange
        self.write(self.a, "config.json", '{"shared": true}')
        self.on(self.a, "init", "--from-local")
        self.write(self.b, "config.json", '{"seeded": true}')

        # Act
        code, out = self.on(self.b, "pull")

        # Assert
        self.assertEqual(code, 0, out)
        self.assertEqual((self.b / "config.json").read_text(), '{"shared": true}')
        backups = list((self.b / ".state-backup").glob("*/config.json"))
        self.assertEqual([b.read_text() for b in backups], ['{"seeded": true}'])

    def test_a_freeze_set_on_one_machine_reaches_the_other_and_so_does_its_lift(self) -> None:
        # Arrange
        self.write(self.a, "config.json", "{}")
        self.on(self.a, "init", "--from-local")
        self.on(self.b, "pull")
        self.write(self.a, FREEZE, '{"freezes": []}')
        self.on(self.a, "push")

        # Act
        self.on(self.b, "pull")
        arrived = (self.b / FREEZE).exists()
        (self.a / FREEZE).unlink()
        self.on(self.a, "push")
        self.on(self.b, "pull")

        # Assert
        self.assertTrue(arrived)
        self.assertFalse((self.b / FREEZE).exists())

    def test_changes_to_different_files_on_both_sides_merge(self) -> None:
        # Arrange
        self.write(self.a, "config.json", "{}")
        self.on(self.a, "init", "--from-local")
        self.on(self.b, "pull")
        self.write(self.a, "state/roles/r/lead/inbox/1-a.md", "from a")
        self.write(self.b, "state/roles/r/lead/inbox/2-b.md", "from b")
        self.on(self.a, "push")

        # Act
        code, out = self.on(self.b, "push")

        # Assert
        self.assertEqual(code, 0, out)
        self.assertLessEqual({"state/roles/r/lead/inbox/1-a.md", "state/roles/r/lead/inbox/2-b.md"},
                             self.remote_files())

    def test_both_sides_changing_one_file_is_left_for_the_user(self) -> None:
        # Arrange
        self.both_change_config()

        # Act
        code, out = self.on(self.b, "push")

        # Assert
        self.assertEqual(code, 2)
        self.assertIn("config.json", out)
        self.assertEqual((self.b / "config.json").read_text(), '{"v": "b"}')

    def test_a_conflict_is_settled_on_the_side_the_user_keeps(self) -> None:
        for keep, kept in (("here", '{"v": "b"}'), ("there", '{"v": "a"}')):
            with self.subTest(keep=keep):
                # Arrange
                self.tearDown()
                self.setUp()
                self.both_change_config()
                self.assertEqual(self.on(self.b, "push")[0], 2)

                # Act
                code, out = self.on(self.b, "resolve", "config.json", "--keep", keep)
                self.on(self.a, "pull")

                # Assert
                self.assertEqual(code, 0, out)
                self.assertEqual(((self.a / "config.json").read_text(),
                                  (self.b / "config.json").read_text()), (kept, kept))

    def test_a_deletion_against_a_change_is_settled_too(self) -> None:
        # Arrange: a task closed on one machine while the other changed its ledger
        ledger = "state/tasks/acme-web-1.json"
        self.write(self.a, ledger, '{"phase": "babysit"}')
        self.on(self.a, "init", "--from-local")
        self.on(self.b, "pull")
        (self.a / ledger).unlink()
        self.on(self.a, "push")
        self.write(self.b, ledger, '{"phase": "babysit", "session": {"id": "s2"}}')
        self.assertEqual(self.on(self.b, "push")[0], 2)

        # Act
        code, out = self.on(self.b, "resolve", ledger, "--keep", "there")

        # Assert
        self.assertEqual(code, 0, out)
        self.assertFalse((self.b / ledger).exists())
        self.assertNotIn(ledger, self.remote_files())

    def test_resolve_refuses_a_file_not_in_conflict(self) -> None:
        # Arrange
        self.both_change_config()

        # Act
        code, out = self.on(self.b, "resolve", "commit-denylist.txt", "--keep", "here")

        # Assert
        self.assertEqual(code, 1)
        self.assertIn("config.json", out)
        self.assertEqual((self.b / "config.json").read_text(), '{"v": "b"}')

    def test_a_task_ledger_reaches_the_other_machine_but_a_half_written_one_doesnt(self) -> None:
        # Arrange
        self.write(self.a, "config.json", "{}")
        self.on(self.a, "init", "--from-local")
        self.on(self.b, "pull")
        self.write(self.a, "state/tasks/acme-web-abc-1.json", '{"phase": "babysit"}')
        self.write(self.a, "state/tasks/.acme-web-abc-2.json.tmp", "{")

        # Act
        self.on(self.a, "push")
        code, out = self.on(self.b, "pull")

        # Assert
        self.assertEqual(code, 0, out)
        self.assertEqual((self.b / "state/tasks/acme-web-abc-1.json").read_text(),
                         '{"phase": "babysit"}')
        self.assertNotIn("state/tasks/.acme-web-abc-2.json.tmp", self.remote_files())

    def test_a_machine_set_up_before_the_set_grew_shares_the_new_paths(self) -> None:
        # Arrange
        self.write(self.a, "config.json", "{}")
        self.on(self.a, "init", "--from-local")
        exclude = self.a.parent / "state.git" / "info" / "exclude"
        exclude.write_text(exclude.read_text().replace("!/state/tasks/\n", ""))
        self.write(self.a, "state/tasks/acme-web-abc-1.json", "{}")

        # Act
        code, out = self.on(self.a, "push")

        # Assert
        self.assertEqual(code, 0, out)
        self.assertIn("state/tasks/acme-web-abc-1.json", self.remote_files())

    def test_a_credential_is_never_committed_in_config_or_a_ledger(self) -> None:
        for path in ("config.json", "state/tasks/acme-web-1.json"):
            with self.subTest(path=path):
                # Arrange
                self.tearDown()
                self.setUp()
                self.write(self.a, path, "{}")
                self.on(self.a, "init", "--from-local")
                token = "ghp_" + "A1" * 18
                self.write(self.a, path, json.dumps({"token": token}))

                # Act
                code, out = self.on(self.a, "push")

                # Assert
                self.assertEqual(code, 1)
                self.assertIn("credential", out)
                self.assertNotIn(token, out)
                shown = subprocess.run(["git", f"--git-dir={self.remote}", "show", f"agents-state:{path}"],
                                       capture_output=True, text=True).stdout
                self.assertEqual(shown, "{}")

    def test_a_refused_push_says_the_change_stayed_here(self) -> None:
        # Arrange
        if os.geteuid() == 0:
            self.skipTest("root writes through a read-only remote")
        self.write(self.a, "config.json", "{}")
        self.on(self.a, "init", "--from-local")
        subprocess.run(["chmod", "-R", "a-w", str(self.remote)], check=True)
        self.addCleanup(subprocess.run, ["chmod", "-R", "u+w", str(self.remote)])
        self.write(self.a, "config.json", '{"v": 1}')

        # Act
        code, out = self.on(self.a, "push")

        # Assert
        self.assertEqual(code, 1)
        self.assertIn("this machine only", out)

    def test_nothing_is_sent_until_the_user_agrees(self) -> None:
        # Arrange
        self.write(self.b, "config.json", "{}")

        # Act
        refused, said = self.on(self.b, "init", "--from-local")
        sent_before = self.remote_files_or_none()
        self.on(self.b, "agree")
        agreed, _ = self.on(self.b, "init", "--from-local")

        # Assert
        self.assertEqual(refused, 3)
        self.assertIn("hasn't agreed", said)
        self.assertIsNone(sent_before)
        self.assertEqual(agreed, 0)
        self.assertIn("config.json", self.remote_files())

    def test_a_yes_travels_with_its_backend_but_another_backend_asks_again(self) -> None:
        # Arrange
        self.write(self.a, "config.json", '{"v": 0}')
        self.on(self.a, "init", "--from-local")
        self.on(self.b, "pull")
        self.write(self.b, "config.json", '{"v": "b"}')
        other = Path(self.tmp.name) / "other.git"
        subprocess.run(["git", "init", "--quiet", "--bare", str(other)], check=True)

        # Act
        shared, _ = self.on(self.b, "push")
        self.spec = f"git:{other}#agents-state"
        elsewhere, _ = self.on(self.b, "push")

        # Assert
        self.assertEqual((shared, elsewhere), (0, 3))

    def test_a_wider_shared_set_asks_again(self) -> None:
        # Arrange
        self.write(self.a, "config.json", "{}")
        wider = (*state.SHARED, "state/new-kind/")

        # Act
        with mock.patch.object(state, "SHARED", wider):
            code, _ = self.on(self.a, "init", "--from-local")

        # Assert
        self.assertEqual(code, 3)

    def remote_files_or_none(self) -> "set[str] | None":
        run = subprocess.run(["git", f"--git-dir={self.remote}", "ls-tree", "-r", "--name-only",
                              "agents-state"], capture_output=True, text=True)
        return set(run.stdout.split()) if run.returncode == 0 else None

    def test_an_unreachable_backend_fails_the_pull(self) -> None:
        # Arrange
        self.spec = f"git:{Path(self.tmp.name) / 'missing.git'}#agents-state"

        # Act
        code, out = self.on(self.a, "pull")

        # Assert
        self.assertEqual(code, 1)
        self.assertIn("failed", out)


class ChoosingTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.local = Path(self.tmp.name) / "local"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_no_backend_is_this_machine_only(self) -> None:
        # Arrange
        env = {"AGENTS_LOCAL": str(self.local), "AGENTS_STATE": ""}

        # Act
        with mock.patch.dict(os.environ, env):
            said = state.pull()

        # Assert
        self.assertEqual(said, "no backend: this machine only")

    def test_the_pointer_file_names_the_backend_when_the_variable_doesnt(self) -> None:
        # Arrange
        self.local.parent.mkdir(parents=True, exist_ok=True)
        (self.local.parent / "state-backend").write_text("git:/x/y.git#agents-state\n")
        env = {"AGENTS_LOCAL": str(self.local), "AGENTS_STATE": ""}

        # Act
        with mock.patch.dict(os.environ, env):
            spec = state.backend_spec()

        # Assert
        self.assertEqual(spec, "git:/x/y.git#agents-state")

    def test_an_unknown_backend_is_refused(self) -> None:
        # Arrange
        env = {"AGENTS_LOCAL": str(self.local), "AGENTS_STATE": "notion:abc"}

        # Act, Assert
        with mock.patch.dict(os.environ, env), self.assertRaises(state.StateError):
            state.pull()

    def test_an_exec_backend_gets_the_verb_and_folder_and_its_exit_2_is_a_conflict(self) -> None:
        # Arrange
        program = Path(self.tmp.name) / "store"
        program.write_text("#!/bin/sh\necho \"$1 $2\" >&2\n[ \"$1\" = pull ] && exit 2\nexit 0\n")
        program.chmod(0o755)
        env = {"AGENTS_LOCAL": str(self.local), "AGENTS_STATE": f"exec:{program}"}

        # Act, Assert
        with mock.patch.dict(os.environ, env):
            with self.assertRaises(state.Conflict) as caught:
                state.pull()
        self.assertIn(f"pull {self.local}", str(caught.exception))

    def test_an_exec_backend_isnt_run_to_push_until_the_user_agrees(self) -> None:
        # Arrange
        ran = Path(self.tmp.name) / "ran"
        program = Path(self.tmp.name) / "store"
        program.write_text(f"#!/bin/sh\necho \"$1\" >> {ran}\n")
        program.chmod(0o755)
        env = {"AGENTS_LOCAL": str(self.local), "AGENTS_STATE": f"exec:{program}"}

        # Act
        with mock.patch.dict(os.environ, env):
            with self.assertRaises(state.NotAgreed):
                state.push("x")
            state.agree()
            state.push("x")

        # Assert
        self.assertEqual(ran.read_text().split(), ["push"])

    def test_an_exec_backend_is_told_the_shared_set(self) -> None:
        # Arrange
        program = Path(self.tmp.name) / "store"
        program.write_text("#!/bin/sh\nprintf '%s' \"$AGENTS_STATE_SHARED\"\n")
        program.chmod(0o755)
        env = {"AGENTS_LOCAL": str(self.local), "AGENTS_STATE": f"exec:{program}"}

        # Act
        with mock.patch.dict(os.environ, env):
            said = state.pull()

        # Assert
        self.assertEqual(said.splitlines(), list(state.SHARED))


class McpBackendTest(unittest.TestCase):
    """Two machines sharing one page, which only a session reaches: `self.page` stands in for it."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.spec = "mcp:notion:https://www.notion.so/agents-state-0123"
        self.a, self.b = root / "a" / "local", root / "b" / "local"
        self.page = ""
        for machine in (self.a, self.b):
            self.on(machine, "agree")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def on(self, machine: Path, verb: str, *args: str, stdin: str = "") -> tuple[int, str, str]:
        """Run state.py as that machine would: its exit code, what it printed, and what it said."""
        env = {"AGENTS_STATE": self.spec, "AGENTS_LOCAL": str(machine)}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch("sys.stdin", new=io.StringIO(stdin)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = state.main([verb, *args])
        return code, out.getvalue(), err.getvalue()

    def sync(self, machine: Path) -> None:
        """What a session does over MCP: bring the page in, then write back what export prints."""
        if self.page:
            code, _, said = self.on(machine, "import", stdin=self.page)
            self.assertEqual(code, 0, said)
        code, page, said = self.on(machine, "export")
        self.assertEqual(code, 0, said)
        if page:
            self.page = f"Agents' shared state.\n\n{page}"
            version = re.search(r"sent ([0-9a-f]{40})", said).group(1)
            self.assertEqual(self.on(machine, "sent", version)[0], 0)

    def document(self) -> dict:
        """@returns the document on the page, as JSON."""
        return json.loads(re.search(r"(`{3,})json\n(.*?)\n\1", self.page, re.S).group(2))

    def write(self, machine: Path, path: str, text: str) -> None:
        file = machine / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def make_stale(self, machine: Path) -> None:
        """Make that machine's copy read as brought in an hour ago."""
        hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
        subprocess.run(["git", f"--git-dir={machine.parent / 'state.git'}", "config", "agents.current",
                        hour_ago], check=True)

    def share_from_a(self) -> None:
        self.write(self.a, "config.json", '{"v": 0}')
        self.on(self.a, "init", "--from-local")
        self.sync(self.a)
        self.sync(self.b)

    def test_a_change_travels_through_the_page_and_the_other_machines_files_are_backed_up(self) -> None:
        # Arrange
        self.write(self.b, "config.json", '{"b": "before"}')
        self.share_from_a()
        self.write(self.b, "config.json", '{"v": "b"}')

        # Act
        pushed, _, said = self.on(self.b, "push")
        self.sync(self.b)
        self.sync(self.a)

        # Assert
        self.assertEqual(pushed, 1)
        self.assertIn("only the session can send it", said)
        self.assertEqual((self.a / "config.json").read_text(), '{"v": "b"}')
        backups = list((self.b / ".state-backup").rglob("config.json"))
        self.assertEqual([f.read_text() for f in backups], ['{"b": "before"}'])

    def test_scripts_read_the_copy_here_only_while_it_was_brought_in_recently(self) -> None:
        # Arrange
        never, _, _ = self.on(self.b, "pull")
        self.share_from_a()

        # Act
        fresh, _, _ = self.on(self.b, "pull")
        hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
        subprocess.run(["git", f"--git-dir={self.b.parent / 'state.git'}", "config", "agents.current",
                        hour_ago], check=True)
        stale, _, said = self.on(self.b, "pull")

        # Assert
        self.assertEqual((never, fresh, stale), (1, 0, 1))
        self.assertIn("bring it in again", said)

    def test_both_sides_changing_one_file_waits_on_the_user_then_is_settled_here(self) -> None:
        # Arrange
        self.share_from_a()
        self.write(self.a, "config.json", '{"v": "a"}')
        self.sync(self.a)
        self.write(self.b, "config.json", '{"v": "b"}')

        # Act
        conflicted, _, said = self.on(self.b, "import", stdin=self.page)
        held, _, _ = self.on(self.b, "pull")
        settled, _, _ = self.on(self.b, "resolve", "config.json", "--keep", "here")
        self.sync(self.b)
        self.sync(self.a)

        # Assert
        self.assertEqual((conflicted, held, settled), (2, 2, 0))
        self.assertIn("config.json", said)
        self.assertEqual((self.a / "config.json").read_text(), '{"v": "b"}')

    def test_a_version_written_over_one_never_seen_loses_neither_change(self) -> None:
        # Arrange: a sends a change; b, which never read it, sends its own over it
        self.write(self.a, "state/roles/acme/lead/notes.md", "a's note")
        self.share_from_a()
        self.write(self.a, "state/roles/acme/lead/notes.md", "a's note, changed")
        self.sync(self.a)
        overwritten = self.page
        self.write(self.b, "config.json", '{"v": "b"}')
        _, self.page, _ = self.on(self.b, "export")

        # Act
        self.sync(self.a)

        # Assert
        files = self.document()["files"]
        self.assertNotEqual(self.page, overwritten)
        self.assertEqual(files["config.json"], '{"v": "b"}')
        self.assertEqual(files["state/roles/acme/lead/notes.md"], "a's note, changed")

    def test_settling_a_conflict_leaves_the_copy_as_old_as_its_last_read(self) -> None:
        # Arrange
        self.share_from_a()
        self.write(self.a, "config.json", '{"v": "a"}')
        self.sync(self.a)
        self.write(self.b, "config.json", '{"v": "b"}')
        self.make_stale(self.b)
        self.on(self.b, "import", stdin=self.page)

        # Act
        self.on(self.b, "resolve", "config.json", "--keep", "here")
        after_resolve, _, _ = self.on(self.b, "pull")
        seen, _, _ = self.on(self.b, "seen", self.document()["version"])
        after_seen, _, _ = self.on(self.b, "pull")

        # Assert
        self.assertEqual((after_resolve, seen, after_seen), (1, 0, 0))

    def test_an_import_that_fails_part_way_leaves_the_copy_as_old_as_before(self) -> None:
        # Arrange
        self.share_from_a()
        self.write(self.a, "config.json", '{"v": "a"}')
        self.sync(self.a)
        self.make_stale(self.b)
        self.write(self.b, "state/roles/acme/lead/notes.md", "token ghp_" + "b" * 36)

        # Act
        imported, _, _ = self.on(self.b, "import", stdin=self.page)
        pulled, _, _ = self.on(self.b, "pull")
        seen, _, _ = self.on(self.b, "seen", self.document()["version"])

        # Assert
        self.assertEqual((imported, pulled, seen), (1, 1, 1))

    def test_a_version_built_on_ones_never_seen_merges_on_the_newest_one_known(self) -> None:
        # Arrange: a sends v1; b writes v2 over it from v0; c builds v3 on v2; a never saw v2
        c = Path(self.tmp.name) / "c" / "local"
        self.write(self.a, "state/roles/acme/lead/notes.md", "v0")
        self.share_from_a()
        self.sync(c)
        v0 = self.page
        self.write(self.a, "state/roles/acme/lead/notes.md", "a's change")
        self.sync(self.a)
        self.write(self.b, "config.json", '{"v": "b"}')
        self.page = v0
        self.on(self.b, "import", stdin=self.page)
        self.sync(self.b)
        self.write(c, "state/roles/acme/lead/inbox.md", "c's note")
        self.sync(c)

        # Act
        self.sync(self.a)

        # Assert
        files = self.document()["files"]
        self.assertEqual(files["state/roles/acme/lead/notes.md"], "a's change")
        self.assertEqual(files["config.json"], '{"v": "b"}')
        self.assertEqual(files["state/roles/acme/lead/inbox.md"], "c's note")

    def test_a_version_built_on_none_this_machine_knows_conflicts_wherever_they_differ(self) -> None:
        # Arrange
        c = Path(self.tmp.name) / "c" / "local"
        self.on(c, "agree")
        self.write(c, "config.json", '{"c": 1}')
        self.write(c, "state/roles/acme/lead/notes.md", "n")
        self.on(c, "init", "--from-local")
        self.write(self.a, "state/roles/acme/lead/notes.md", "n")
        self.share_from_a()

        # Act
        code, _, said = self.on(c, "import", stdin=self.page)

        # Assert
        self.assertEqual(code, 2)
        self.assertIn("both sides changed config.json:", said)

    def test_a_page_in_a_tools_json_wrapper_comes_in_from_a_file(self) -> None:
        # Arrange
        self.write(self.a, "config.json", '{"v": "a"}')
        self.on(self.a, "init", "--from-local")
        _, page, said = self.on(self.a, "export")
        self.on(self.a, "sent", re.search(r"sent ([0-9a-f]{40})", said).group(1))
        saved = Path(self.tmp.name) / "tool-result.json"
        saved.write_text(json.dumps({"metadata": {"type": "page"},
                                     "text": f"<page>\n<content>\n{page}</content>\n</page>"}))

        # Act
        code, _, said = self.on(self.b, "import", "--file", str(saved))

        # Assert
        self.assertEqual(code, 0, said)
        self.assertEqual((self.b / "config.json").read_text(), '{"v": "a"}')

    def test_a_page_too_big_for_one_write_is_refused_and_measure_says_so_first(self) -> None:
        # Arrange
        self.write(self.a, "config.json", '{"v": "' + "x" * 600 + '"}')
        self.on(self.a, "init", "--from-local")

        # Act
        with mock.patch.object(state, "LARGEST", 500):
            measured, said, _ = self.on(self.a, "measure")
            exported, page, refused = self.on(self.a, "export")
        fits, _, _ = self.on(self.a, "measure")

        # Assert
        self.assertEqual((measured, exported, page, fits), (1, 1, "", 0))
        self.assertIn("2 files", said)
        self.assertIn("past the 500 one write can carry", refused)

    def test_deletions_and_scripts_travel(self) -> None:
        # Arrange
        self.write(self.a, "state/roles/acme/lead/notes.md", "n")
        self.write(self.a, "state/roles/acme/lead/check.sh", "#!/bin/sh\n")
        (self.a / "state/roles/acme/lead/check.sh").chmod(0o755)
        self.share_from_a()
        (self.a / "state/roles/acme/lead/notes.md").unlink()

        # Act
        self.sync(self.a)
        self.sync(self.b)

        # Assert
        self.assertFalse((self.b / "state/roles/acme/lead/notes.md").exists())
        self.assertTrue(os.access(self.b / "state/roles/acme/lead/check.sh", os.X_OK))

    def test_a_document_naming_a_path_outside_the_shared_set_brings_nothing_in(self) -> None:
        # Arrange
        self.share_from_a()
        for path in ("../../.bashrc", "state/run-log.jsonl", "skills/../config.example.json"):
            document = self.document()
            document["files"][path] = "x"
            document["version"] = "f" * 40

            # Act
            code, _, said = self.on(self.b, "import", stdin=json.dumps(document))

            # Assert
            self.assertEqual(code, 1, path)
            self.assertIn("outside the shared set", said)
        self.assertFalse((self.b / "state" / "run-log.jsonl").exists())

    def test_a_file_holding_code_fences_travels_inside_a_longer_fence(self) -> None:
        # Arrange
        skill = "Run it:\n\n```shell\n./run.sh\n```\n\n````md\nnested\n````\n"
        self.write(self.a, "skills/acme/run/SKILL.md", skill)

        # Act
        self.share_from_a()

        # Assert
        self.assertIn("\n`````json\n", self.page)
        self.assertEqual((self.b / "skills/acme/run/SKILL.md").read_text(), skill)

    def test_a_document_copied_wrong_brings_nothing_in(self) -> None:
        # Arrange
        self.share_from_a()
        self.write(self.a, "config.json", '{"v": "a"}')
        self.sync(self.a)
        miscopied, emptied = self.document(), self.document()
        miscopied["files"]["config.json"] = '{"v": "A"}'
        emptied["files"] = {}

        # Act
        codes = [self.on(self.b, "import", stdin=json.dumps(doc))[0] for doc in (miscopied, emptied)]
        self.on(self.b, "import", stdin=self.page)
        known_but_edited, _, said = self.on(self.b, "import", stdin=json.dumps(miscopied))

        # Assert
        self.assertEqual(codes + [known_but_edited], [1, 1, 1])
        self.assertIn("don't match its `tree`", said)
        self.assertEqual((self.b / "config.json").read_text(), '{"v": "a"}')

    def test_seen_keeps_the_copy_current_only_while_the_page_holds_its_version(self) -> None:
        # Arrange
        self.share_from_a()
        held = self.document()["version"]
        hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
        subprocess.run(["git", f"--git-dir={self.b.parent / 'state.git'}", "config", "agents.current",
                        hour_ago], check=True)

        # Act
        seen, _, _ = self.on(self.b, "seen", held)
        fresh, _, _ = self.on(self.b, "pull")
        self.write(self.a, "config.json", '{"v": "a"}')
        self.sync(self.a)
        newer, _, said = self.on(self.b, "seen", self.document()["version"])

        # Assert
        self.assertEqual((seen, fresh, newer), (0, 0, 1))
        self.assertIn("state.py import", said)

    def test_nothing_is_exported_until_the_user_agrees_nor_with_a_credential_in_it(self) -> None:
        # Arrange
        other = Path(self.tmp.name) / "c" / "local"
        self.write(other, "config.json", "{}")
        self.write(self.a, "config.json", '{"token": "ghp_' + "a" * 36 + '"}')
        self.on(self.a, "init", "--from-local")

        # Act
        unasked, _, _ = self.on(other, "init", "--from-local")
        credential, document, said = self.on(self.a, "export")

        # Assert
        self.assertEqual((unasked, credential, document), (3, 1, ""))
        self.assertIn("credential", said)

    def test_text_that_holds_no_document_brings_nothing_in(self) -> None:
        # Act
        code, _, said = self.on(self.b, "import", stdin="An empty page.")

        # Assert
        self.assertEqual(code, 1)
        self.assertIn("no shared-state document", said)


class _Capture:
    """A text sink standing in for stdout and stderr together."""

    def __init__(self) -> None:
        self.parts: list[str] = []

    def write(self, text: str) -> int:
        self.parts.append(text)
        return len(text)

    def flush(self) -> None:
        pass

    def getvalue(self) -> str:
        return "".join(self.parts)


if __name__ == "__main__":
    unittest.main()
