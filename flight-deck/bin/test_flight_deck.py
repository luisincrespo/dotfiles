#!/usr/bin/env python3
"""Tests for flight-deck's pull, migrate, drift and resume logic. Run: `python3 <this file>`."""

import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
from unittest import mock

_loader = SourceFileLoader("flight_deck", str(Path(__file__).with_name("flight-deck")))
fd = module_from_spec(spec_from_loader("flight_deck", _loader))
_loader.exec_module(fd)
sys.path.insert(0, str(fd.TOOLS))
import session_ops as ops  # noqa: E402

IDENTITY = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}

CONVENTIONS = "skills/fd-self-review/passes/personal-conventions.md"
CONVENTIONS_FOLDER = "skills/fd-self-review/passes/personal-conventions"
DESIGN_PASS = "skills/fd-self-review/passes/design.md"
ARCHITECTURE_PASS = "skills/fd-self-review/passes/architecture.md"
DOCS_PASS = "skills/fd-self-review/passes/docs.md"
WRITTEN_DOCS_PASS = "skills/fd-self-review/passes/written-docs.md"
PASS_NAMES_MIGRATION = "0010-pass-names"
SHARED_FILES_MIGRATION = "0011-shared-files"
SHIPPED_TYPESCRIPT = """- **Strict equality**: `!== undefined`, not `!= null`.
- **No non-null assertions**, and no `void`-operator fire-and-forget.
- **Interfaces and props**: required members before optional ones, and `readonly` props."""
"""The TypeScript section of the one-file conventions, as the platform shipped it before the split."""


def sh(cwd: Path, *args: str, when: int = 0) -> str:
    """Run git in a repo, optionally dating the commit `when` seconds from now."""
    env = {**os.environ, **IDENTITY}
    if when:
        stamp = f"@{int(time.time()) + when} +0000"
        env.update(GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                          check=True, env=env).stdout


def write(repo: Path, path: str, text: str) -> None:
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def commit(repo: Path, message: str, when: int = 0) -> None:
    sh(repo, "add", "--all")
    sh(repo, "commit", "--quiet", "-m", message, when=when)


_HARNESS = fd.session_ops


def setUpModule() -> None:
    """No test reaches this machine's sessions: the harness can't list or change any, unless a test
    gives it sessions of its own. Set directly, so `mock.patch.stopall` can't undo it."""
    fd.session_ops = ops.Sessions
    fd.os.execvp = mock.Mock(side_effect=AssertionError("a test opened a real harness in its own place"))


def tearDownModule() -> None:
    fd.session_ops = _HARNESS


def session(name: str, job: str = "", running: bool = True, busy: bool = False,
            pinned: bool = False, note: Optional[Path] = None, cwd: Path = Path("/work"),
            version: Optional[str] = None):
    """@returns a session as a harness lists it."""
    return ops.Session(name=name, job=job or f"job-{name}", session_id=f"sid-{name}", cwd=cwd,
                       running=running, busy=busy, pinned=pinned, note=note, version=version)


def finding(*commands: str):
    """@returns a patch under which `shutil.which` finds these commands and no other, whatever this
    machine has installed."""
    return mock.patch("shutil.which", side_effect=lambda command, *_, **__: (
        f"/usr/bin/{command}" if command in commands else None))


WITHOUT_FLIGHT_CONTROL = mock.patch.dict(sys.modules, {"flight_control": None, "flight_control.deck": None})
"""Makes loading Flight Control fail: it's experimental, so what doesn't open it mustn't need it."""


class PullTest(unittest.TestCase):
    """A checkout behind its upstream, which another clone moves ahead."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        upstream = root / "upstream.git"
        subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(upstream)], check=True)
        self.mine, self.theirs = root / "mine", root / "theirs"
        subprocess.run(["git", "clone", "--quiet", str(upstream), str(self.theirs)], check=True)
        write(self.theirs, "skills/a/SKILL.md", "a")
        write(self.theirs, "AGENTS.md", "rules")
        commit(self.theirs, "first")
        sh(self.theirs, "push", "--quiet", "origin", "HEAD:main")
        subprocess.run(["git", "clone", "--quiet", str(upstream), str(self.mine)], check=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def advance(self, path: str, text: str) -> None:
        write(self.theirs, path, text)
        commit(self.theirs, f"change {path}")
        sh(self.theirs, "push", "--quiet", "origin", "HEAD:main")

    def rewrite(self, path: str, text: str) -> str:
        """Replace upstream's last commit with one that writes `text` instead, by a force-push.

        @returns the commit it replaced."""
        replaced = sh(self.theirs, "rev-parse", "HEAD").strip()
        sh(self.theirs, "reset", "--quiet", "--hard", "HEAD~1")
        write(self.theirs, path, text)
        commit(self.theirs, f"change {path}, rewritten")
        sh(self.theirs, "push", "--quiet", "--force", "origin", "HEAD:main")
        return replaced

    ENTRY = ("# Skills say what they changed\n\nEach skill now ends with a line.\n\n"
             "## After pulling\n\n- Re-read `fd-land`\n  before its next round.\n- Run `flight-deck sync`.\n")

    def as_flight_deck(self):
        """@returns a patch under which this checkout is Flight Deck's."""
        return mock.patch.multiple(fd, PUBLIC=self.mine, MIGRATIONS=self.mine / "migrations")

    def test_incoming_says_what_upstream_brings_and_pulls_nothing(self) -> None:
        # Arrange
        self.advance("changes/2026-12-14-2234.md", self.ENTRY)
        self.advance("changes/2026-12-14-2101.md", "# An earlier one\n")
        self.advance("migrations/0010-skill-lines.py", '"""Skills end with a line now.\n\nMore."""\n')
        self.advance("skills/a/SKILL.md", "a, changed")
        before = sh(self.mine, "rev-parse", "HEAD")
        said = io.StringIO()

        # Act
        with self.as_flight_deck(), contextlib.redirect_stdout(said):
            code = fd.changes(incoming=True)

        # Assert
        text = said.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("Upstream has 4 commit(s) this checkout doesn't", text)
        self.assertLess(text.index("An earlier one"), text.index("Skills say what they changed"))
        self.assertIn("0010-skill-lines: Skills end with a line now.", text)
        self.assertEqual(sh(self.mine, "rev-parse", "HEAD"), before)

    def test_an_entry_reads_its_title_and_only_its_listed_steps(self) -> None:
        # Arrange
        entry = fd.Entry("2026-12-14-2234.md", (
            "# #42: fd-land reads the changelog\n\n"
            "## After pulling\n\nOnly if you use cmux:\n\n"
            "- Restart it\n  - then its banner\n\nThat's all.\n\n"
            "```markdown\n## After pulling\n- quoted, not a step\n```\n"))

        # Act
        steps = entry.section("After pulling")

        # Assert
        self.assertEqual(entry.title, "#42: fd-land reads the changelog")
        self.assertEqual(steps, ["Restart it - then its banner"])

    def test_incoming_with_nothing_new_says_so(self) -> None:
        # Arrange
        said = io.StringIO()

        # Act
        with self.as_flight_deck(), contextlib.redirect_stdout(said):
            code = fd.changes(incoming=True)

        # Assert
        self.assertEqual(code, 0)
        self.assertIn("Up to date", said.getvalue())

    def test_a_pull_names_what_it_brought(self) -> None:
        self.advance("changes/2026-12-14-2234.md", self.ENTRY)
        for dry in (True, False):  # the dry run first, since it leaves the pull to do
            with self.subTest(dry=dry):
                # Arrange
                report = fd.Report()

                # Act
                with self.as_flight_deck():
                    fd.pull(self.mine, "Flight Deck", dry, report)

                # Assert
                verb = "would bring" if dry else "brought"
                self.assertIn(f"Flight Deck {verb}: Skills say what they changed", report.done)

    def test_the_companion_s_pull_reads_no_changelog(self) -> None:
        # Arrange
        self.advance("changes/2026-12-14-2234.md", self.ENTRY)
        report = fd.Report()

        # Act: the companion has a folder of that name, but it isn't Flight Deck's.
        fd.pull(self.mine, "private companion", False, report)

        # Assert
        self.assertEqual([line for line in report.done if "brought" in line], [])

    def test_a_local_edit_upstream_also_changed_stops_the_pull(self) -> None:
        # Arrange
        self.advance("AGENTS.md", "rules, upstream")
        write(self.mine, "AGENTS.md", "rules, mine")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "Flight Deck", False, report)

        # Assert
        self.assertIn("AGENTS.md", report.needs_you[0])
        self.assertEqual((self.mine / "AGENTS.md").read_text(), "rules, mine")

    def test_a_local_edit_elsewhere_is_kept_through_the_pull(self) -> None:
        # Arrange
        self.advance("skills/b/SKILL.md", "b")
        write(self.mine, "AGENTS.md", "rules, mine")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "Flight Deck", False, report)

        # Assert
        self.assertEqual(report.needs_you, [])
        self.assertIn("new skill(s): b", report.done[0])
        self.assertTrue((self.mine / "skills/b/SKILL.md").exists())
        self.assertEqual((self.mine / "AGENTS.md").read_text(), "rules, mine")

    def test_a_dry_run_pulls_nothing(self) -> None:
        # Arrange
        self.advance("skills/b/SKILL.md", "b")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "Flight Deck", True, report)

        # Assert
        self.assertIn("would pull 1", report.done[0])
        self.assertFalse((self.mine / "skills/b/SKILL.md").exists())

    def test_a_force_pushed_upstream_isnt_merged_while_this_checkout_holds_what_it_replaced(self) -> None:
        # Arrange: upstream drops a commit for another, which a merge would take without a conflict.
        self.advance("skills/b/SKILL.md", "b, with a secret")
        fd.pull(self.mine, "Flight Deck", False, fd.Report())
        replaced = self.rewrite("skills/c/SKILL.md", "c")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "Flight Deck", False, report)

        # Assert
        self.assertIn("force-pushed", report.needs_you[0])
        self.assertIn(f"--not @{{u}} {replaced[:12]}", report.needs_you[0])
        self.assertEqual(sh(self.mine, "rev-parse", "HEAD").strip(), replaced)
        self.assertFalse((self.mine / "skills/c/SKILL.md").exists())

    def test_a_checkout_behind_the_commits_a_force_push_replaced_isnt_merged_either(self) -> None:
        # Arrange: this checkout merged the first of two commits, and fetched the second.
        self.advance("skills/b/SKILL.md", "b, with a secret")
        fd.pull(self.mine, "Flight Deck", False, fd.Report())
        held = sh(self.mine, "rev-parse", "HEAD").strip()
        self.advance("skills/c/SKILL.md", "c")
        sh(self.mine, "fetch", "--quiet")
        sh(self.theirs, "reset", "--quiet", "--hard", "HEAD~1")
        self.rewrite("skills/b/SKILL.md", "b")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "Flight Deck", False, report)

        # Assert
        self.assertIn("force-pushed", report.needs_you[0])
        self.assertEqual(sh(self.mine, "rev-parse", "HEAD").strip(), held)

    def test_after_two_force_pushes_the_commits_to_keep_are_only_this_checkouts_own(self) -> None:
        # Arrange: a merge by hand brought the first rewrite in over the history it replaced, a
        # commit of this checkout's own followed, and then upstream was rewritten again.
        self.advance("skills/b/SKILL.md", "b, with a secret")
        fd.pull(self.mine, "Flight Deck", False, fd.Report())
        self.rewrite("skills/c/SKILL.md", "c")
        fd.pull(self.mine, "Flight Deck", False, fd.Report())
        sh(self.mine, "merge", "--quiet", "--no-edit", "@{u}")
        write(self.mine, "skills/d/SKILL.md", "d")
        commit(self.mine, "mine")
        self.rewrite("skills/e/SKILL.md", "e")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "Flight Deck", False, report)

        # Assert
        self.assertIn("force-pushed", report.needs_you[0])
        command = report.needs_you[0].split("(`")[1].split("`)")[0]
        listed = subprocess.run(shlex.split(command), capture_output=True, text=True, check=True).stdout
        self.assertEqual([line.split(" ", 1)[1] for line in listed.splitlines()], ["mine"])

    def test_a_force_push_over_commits_this_checkout_never_merged_is_pulled(self) -> None:
        # Arrange: fetched, never merged, then replaced.
        self.advance("skills/b/SKILL.md", "b, with a secret")
        sh(self.mine, "fetch", "--quiet")
        self.rewrite("skills/b/SKILL.md", "b")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "Flight Deck", False, report)

        # Assert
        self.assertEqual(report.needs_you, [])
        self.assertEqual((self.mine / "skills/b/SKILL.md").read_text(), "b")

    def test_pulls_go_on_once_the_checkout_is_reset_to_the_rewritten_upstream(self) -> None:
        # Arrange
        self.advance("skills/b/SKILL.md", "b, with a secret")
        fd.pull(self.mine, "Flight Deck", False, fd.Report())
        self.rewrite("skills/b/SKILL.md", "b")
        fd.pull(self.mine, "Flight Deck", False, fd.Report())
        sh(self.mine, "reset", "--quiet", "--keep", "@{u}")
        self.advance("skills/c/SKILL.md", "c")
        report = fd.Report()

        # Act
        fd.pull(self.mine, "Flight Deck", False, report)

        # Assert
        self.assertEqual(report.needs_you, [])
        self.assertIn("pulled 1 commit(s)", report.done[0])
        self.assertEqual((self.mine / "skills/b/SKILL.md").read_text(), "b")


class TodosTest(unittest.TestCase):
    """What the changelog asks for after pulling, and what this machine has done of it."""

    OLD, FIRST, SECOND = "2026-12-14-2234", "2026-12-24-1451", "2026-12-28-1343"

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.public, self.local, self.claude = root / "public", root / "local", root / ".claude"
        write(self.public, "bin/flight-deck", "")
        self.entry(self.OLD, "An old one", "## After pulling\n\n- Re-read a skill\n")
        self.entry(self.FIRST, "Shared files moved", (
            "## After pulling\n\n- Look the prices up\n- Air Boss: Re-read a skill\n\n"
            "## For you\n\n- Choose a channel\n"))
        self.entry("2026-12-25-1510", "Nothing to do for this one", "")
        for patch in (mock.patch.multiple(fd, PUBLIC=self.public, CLAUDE_DIR=self.claude, HOME=root),
                      mock.patch.dict(os.environ, {"AGENTS_LOCAL": str(self.local),
                                                   "DOTFILES_PRIVATE": str(root / "private")})):
            patch.start()
            self.addCleanup(patch.stop)

    def entry(self, name: str, title: str, sections: str) -> None:
        write(self.public, f"changes/{name}.md", f"# {title}\n\nWhat it does.\n\n{sections}")

    def ran_before(self) -> None:
        fd.save_machine_state(self.local, {"migrations": {"0010-pass-names": "2026-12-15T00:00:00"}})

    def with_the_seeded_config(self) -> None:
        """As the installer leaves it, whether or not an Air Boss ever runs."""
        write(self.local, "config.json",
              json.dumps({"flight_deck": {"air_boss": {"name": "air-boss"}}}))

    def with_an_air_boss(self) -> None:
        self.with_the_seeded_config()
        write(fd.air_boss_folder(self.local), "notes.md", "# Notes\n")

    def listed(self) -> list[tuple[str, bool]]:
        """@returns each open step's id, and whether it's the user's."""
        return [(todo.id, todo.yours) for todo in fd.open_todos(self.local)]

    def finish(self, *names: str) -> tuple[int, str]:
        """@returns the exit code of `flight-deck done`, and all it said."""
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = fd.finish(list(names))
        return code, said.getvalue()

    def test_a_machine_that_ran_before_has_every_step_open_however_it_was_pulled(self) -> None:
        # Arrange: nothing recorded a pull, as after a plain `git pull`.
        self.ran_before()
        self.with_an_air_boss()

        # Act
        listed = self.listed()

        # Assert
        self.assertEqual(listed, [(f"{self.FIRST}.1", False), (f"{self.FIRST}.2", False),
                                  (f"{self.FIRST}.3", True)])
        self.assertEqual(fd.open_todos(self.local)[1].says, "Re-read a skill")

    def test_where_no_air_boss_has_run_the_steps_are_the_users_but_the_ones_about_it(self) -> None:
        # Arrange
        self.ran_before()
        self.with_the_seeded_config()

        # Act
        listed = self.listed()

        # Assert
        self.assertEqual(listed, [(f"{self.FIRST}.1", True), (f"{self.FIRST}.3", True)])

    def test_a_new_machine_starts_with_nothing_to_do_and_gets_what_comes_later(self) -> None:
        # Arrange
        before = self.listed()

        # Act
        fd.settle_new_machine(self.local)
        self.with_an_air_boss()  # which it only gets once it's set up
        settled = self.listed()
        self.entry(self.SECOND, "A later one", "## For you\n\n- Sign in\n")
        fd.settle_new_machine(self.local)
        later = self.listed()

        # Assert
        self.assertEqual((before, settled), ([], []))
        self.assertEqual(later, [(f"{self.SECOND}.1", True)])

    def installed_from(self, root: Path) -> None:
        link = self.claude / "skills" / "fd-own"
        link.parent.mkdir(parents=True, exist_ok=True)
        link.unlink(missing_ok=True)
        link.symlink_to(root / "skills" / "fd-own")

    def test_a_skill_linked_from_elsewhere_leaves_a_machine_new(self) -> None:
        # Arrange: the user's own skills, in a folder above the repo.
        subprocess.run(["git", "init", "--quiet", str(self.public)], check=True)
        self.installed_from(self.public.parent)

        # Act
        listed = self.listed()

        # Assert
        self.assertEqual(listed, [])

    def test_settling_leaves_a_machine_that_isnt_new_as_it_is(self) -> None:
        subprocess.run(["git", "init", "--quiet", str(self.public.parent)], check=True)
        record = self.local / "state" / "flight-deck.json"
        cases = {"ran before": self.ran_before,
                 "installed by hand": lambda: self.installed_from(self.public),
                 "installed by hand before Flight Deck's folder":
                     lambda: self.installed_from(self.public.parent),
                 "a record cut short": lambda: write(self.local, "state/flight-deck.json", '{"mig')}
        for name, arrange in cases.items():
            with self.subTest(name):
                # Arrange
                record.unlink(missing_ok=True)
                arrange()

                # Act
                fd.settle_new_machine(self.local)

                # Assert
                self.assertEqual(len(self.listed()), 2)

    def test_a_step_done_while_a_migration_runs_stays_done(self) -> None:
        # Arrange
        self.ran_before()
        during = mock.Mock(__doc__="A move.", plan=lambda ctx: self.finish(f"{self.FIRST}.1") and [])

        # Act
        with mock.patch.object(fd, "migrations", return_value=[("0099-move", Path("x"))]), \
                mock.patch.object(fd, "load_migration", return_value=during):
            fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(self.listed(), [(f"{self.FIRST}.3", True)])
        self.assertEqual(sorted(fd.machine_state(self.local)["migrations"]),
                         ["0010-pass-names", "0099-move"])

    def test_a_step_marked_done_leaves_the_list_and_keeps_the_rest_of_the_record(self) -> None:
        # Arrange
        self.ran_before()

        # Act
        code, said = self.finish(f"{self.FIRST}.3")

        # Assert
        self.assertEqual(code, 0)
        self.assertIn(f"Marked done: {self.FIRST}.3\n1 left", said)
        self.assertEqual(self.listed(), [(f"{self.FIRST}.1", True)])
        self.assertIn("0010-pass-names", fd.machine_state(self.local)["migrations"])

    def test_an_entrys_name_marks_all_its_steps_and_no_other_entrys(self) -> None:
        # Arrange
        self.ran_before()
        self.entry(self.SECOND, "A later one", "## For you\n\n- Sign in\n")

        # Act
        code, _ = self.finish(self.FIRST)
        left = self.listed()
        _, last = self.finish(f"{self.SECOND}.1")

        # Assert
        self.assertEqual(code, 0)
        self.assertEqual(left, [(f"{self.SECOND}.1", True)])
        self.assertIn("Nothing left to do after pulling", last)

    def test_marking_a_step_again_keeps_when_it_was_first_done(self) -> None:
        # Arrange
        fd.save_machine_state(self.local, {"after_pulling": {f"{self.FIRST}.1": "2026-12-24"}})

        # Act
        code, _ = self.finish(f"{self.FIRST}.1")

        # Assert
        self.assertEqual(code, 0)
        self.assertEqual(fd.machine_state(self.local)["after_pulling"],
                         {f"{self.FIRST}.1": "2026-12-24"})

    def test_marking_a_step_on_a_new_machine_settles_the_rest(self) -> None:
        # Act
        code, _ = self.finish(f"{self.FIRST}.1")

        # Assert
        self.assertEqual(code, 0)
        self.assertEqual(self.listed(), [])

    def test_a_name_that_isnt_a_step_marks_nothing(self) -> None:
        # Arrange
        self.ran_before()

        # Act
        code, said = self.finish(f"{self.FIRST}.1", f"{self.FIRST}.9", "2026-12-24")
        no_names, _ = self.finish()

        # Assert
        self.assertEqual((code, no_names), (1, 2))
        self.assertIn(f"no such step: {self.FIRST}.9, 2026-12-24.", said)
        self.assertEqual(len(self.listed()), 2)

    def test_the_list_keeps_yours_apart_and_says_how_to_mark_one_done(self) -> None:
        yours = fd.Todo("a.2", "A change", "Choose a channel", True)
        air_boss = fd.Todo("a.1", "A change", "Catch the sessions up", False)
        cases = {
            "both": ([air_boss, yours], "\nAfter pulling, for you\n"
                     "  a.2  A change\n       Choose a channel\n"
                     "\nAfter pulling, for the Air Boss\n"
                     "  a.1  A change\n       Catch the sessions up\n"
                     "\nEach stays listed until it's marked done: `flight-deck done a.2`. "
                     "The Air Boss marks its own.\n"),
            "yours alone": ([yours], "\nAfter pulling, for you\n"
                            "  a.2  A change\n       Choose a channel\n"
                            "\nEach stays listed until it's marked done: `flight-deck done a.2`.\n"),
            "the Air Boss's alone": ([air_boss], "\nAfter pulling, for the Air Boss\n"
                                     "  a.1  A change\n       Catch the sessions up\n"
                                     "\nThe Air Boss marks each one done, and it leaves this list.\n"),
            "none": ([], ""),
        }
        for name, (left, expected) in cases.items():
            with self.subTest(name):
                # Arrange
                said = io.StringIO()

                # Act
                with contextlib.redirect_stdout(said):
                    fd.print_todos(left)

                # Assert
                self.assertEqual(said.getvalue(), expected)

    def run_main(self, *argv: str) -> str:
        """@returns what a command says, with all it does to the machine but its own record left out."""
        said = io.StringIO()
        with contextlib.ExitStack() as stack:
            for name in ("pull", "pull_state", "resync", "sync", "settle_mode", "drift", "resume",
                         "first_run_steps", "sessions_behind", "undriven_tasks", "uploads_behind"):
                stack.enter_context(mock.patch.object(fd, name, return_value=[]))
            stack.enter_context(mock.patch.object(fd, "migrations", return_value=[]))
            stack.enter_context(contextlib.redirect_stdout(said))
            fd.main(list(argv))
        return said.getvalue()

    def test_start_status_and_sync_list_what_is_left_every_time(self) -> None:
        # Arrange
        self.ran_before()

        # Act
        said = [self.run_main(command) for command in ("start", "start", "status", "sync")]
        self.run_main("done", self.FIRST)
        after = self.run_main("status")

        # Assert
        for each in said:
            self.assertIn("Choose a channel", each)
        self.assertNotIn("After pulling", after)

    def test_a_first_run_settles_the_machine_unless_its_a_dry_one(self) -> None:
        # Act
        self.run_main("start", "--dry-run")
        after_dry = fd.machine_state(self.local)
        for first in ("migrate", "sync", "start"):
            with self.subTest(first):
                (self.local / "state" / "flight-deck.json").unlink(missing_ok=True)
                said = self.run_main(first) + self.run_main("start")

                # Assert
                self.assertEqual(after_dry, {})
                self.assertEqual(list(fd.machine_state(self.local)["after_pulling"]),
                                 [f"{self.FIRST}.{n}" for n in (1, 2, 3)])
                self.assertNotIn("After pulling", said)


class DriftTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.public, self.private, self.local = root / "public", root / "private", root / "local"
        for repo in (self.public, self.private):
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_an_override_older_than_upstreams_change_is_reported_with_its_commits(self) -> None:
        # Arrange
        write(self.public, "skills/fd-pr-review/refs/style.md", "v1")
        commit(self.public, "v1", when=-300)
        write(self.private, "skills/fd-pr-review/refs/style.md", "mine")
        commit(self.private, "override", when=-200)
        newer = []
        for n in (2, 3):
            write(self.public, "skills/fd-pr-review/refs/style.md", f"v{n}")
            commit(self.public, f"v{n}", when=-200 + n * 10)
            newer.insert(0, sh(self.public, "rev-parse", "HEAD").strip())

        # Act
        found = fd.shadowed(self.public, self.private)

        # Assert
        self.assertEqual(found, [("skills/fd-pr-review/refs/style.md", newer)])

    def test_moving_the_platform_into_a_folder_is_no_change_to_an_override(self) -> None:
        # Arrange
        style = "skills/fd-pr-review/refs/style.md"
        write(self.public, style, "v1")
        commit(self.public, "v1", when=-300)
        write(self.private, style, "mine")
        commit(self.private, "override", when=-200)
        newer = []
        for n in (2, 3):
            write(self.public, style, f"v{n}")
            commit(self.public, f"v{n}", when=-200 + n * 10)
            newer.insert(0, sh(self.public, "rev-parse", "HEAD").strip())
        (self.public / "flight-deck").mkdir()
        sh(self.public, "mv", "skills", "flight-deck/")
        commit(self.public, "move", when=-100)
        write(self.public, f"flight-deck/{style}", "v4")
        commit(self.public, "v4", when=-50)
        newer.insert(0, sh(self.public, "rev-parse", "HEAD").strip())

        # Act
        found = fd.shadowed(self.public / "flight-deck", self.private)

        # Assert
        self.assertEqual(found, [(style, newer)])

    def test_a_move_that_also_edits_the_file_is_a_change_to_an_override(self) -> None:
        # Arrange
        style = "skills/fd-pr-review/refs/style.md"
        write(self.public, style, "".join(f"line {n}\n" for n in range(20)))
        commit(self.public, "v1", when=-300)
        write(self.private, style, "mine")
        commit(self.private, "override", when=-200)
        (self.public / "flight-deck").mkdir()
        sh(self.public, "mv", "skills", "flight-deck/")
        write(self.public, f"flight-deck/{style}", "".join(f"line {n}\n" for n in range(21)))
        commit(self.public, "move and edit", when=-100)

        # Act
        found = fd.shadowed(self.public / "flight-deck", self.private)

        # Assert
        self.assertEqual(found, [(style, [sh(self.public, "rev-parse", "HEAD").strip()])])

    def test_an_override_newer_than_upstream_is_quiet(self) -> None:
        # Arrange
        style = "skills/fd-pr-review/refs/style.md"
        write(self.public, style, "theirs")
        commit(self.public, "theirs", when=-300)
        write(self.private, style, "mine")
        commit(self.private, "mine", when=-100)

        # Act
        found = fd.shadowed(self.public, self.private)

        # Assert
        self.assertEqual(found, [])

    def test_a_new_setting_is_reported_once(self) -> None:
        # Arrange
        self.local.mkdir()
        (self.local / "config.example.json").write_text(json.dumps({"//a": "", "a": 1, "b": 2}))
        (self.local / "config.json").write_text(json.dumps({"a": 1}))

        # Act
        first = fd.new_config_keys(self.local, dry=False)
        second = fd.new_config_keys(self.local, dry=False)

        # Assert
        self.assertEqual((first, second), (["b"], []))

    def test_a_companions_own_rules_are_named_unread_once_the_migration_has_run(self) -> None:
        write(self.public, "AGENTS.md", "1. a rule\n")
        commit(self.public, "rules")
        write(self.private, "AGENTS.md", "1. my rule\n")
        for ran, named in ((False, False), (True, True)):
            with self.subTest(ran=ran):
                # Arrange
                fd.save_machine_state(self.local, {"migrations": {fd.RULES_MIGRATION: "2026-01-01"}}
                                      if ran else {})
                report = fd.Report()

                # Act
                with mock.patch.object(fd, "PUBLIC", self.public), \
                        mock.patch.dict(os.environ, {"AGENTS_LOCAL": str(self.local),
                                                     "DOTFILES_PRIVATE": str(self.private)}):
                    fd.drift(True, report, detail=True)

                # Assert
                said = " ".join(report.needs_you)
                self.assertEqual("your companion's AGENTS.md isn't read" in said, named)


class ResumeTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.local = Path(self.tmp.name)
        self.config = {
            "flight_deck": {"air_boss": {"name": "air-boss"}},
            "session_name_prefixes": {"linear:p1": "billing"},
            "project_roles": {"linear:p1": {"lead": {"name": "billing-lead"},
                                            "tracking": {"name": "billing-tracking"}}},
        }

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def notes(self, *parts: str) -> None:
        write(self.local, "/".join(("state", "roles", *parts, "notes.md")), "notes")

    def test_only_roles_that_ran_here_before_are_resumed(self) -> None:
        # Arrange
        self.notes("flight-deck", "air-boss")
        self.notes("linear-p1", "lead")

        # Act
        found = fd.roles(self.config, self.local)

        # Assert
        self.assertEqual([(r.name, r.command) for r in found],
                         [("air-boss", "/fd-own flight-deck"), ("billing-lead", "/fd-own billing")])

    def test_a_role_already_running_isnt_started_again(self) -> None:
        # Arrange
        self.notes("flight-deck", "air-boss")
        (self.local / "config.json").write_text(json.dumps(self.config))
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "local_dir", return_value=self.local), \
                mock.patch.object(fd.shutil, "which", return_value="/usr/bin/claude"), \
                mock.patch.object(fd, "running_names", return_value={"air-boss"}), \
                mock.patch.object(fd.subprocess, "run") as run:
            fd.resume(False, report, start=True)

        # Assert
        run.assert_not_called()
        self.assertEqual(report.running, ["air-boss: already running"])

    def test_a_role_flight_control_runs_on_another_harness_is_left_to_it(self) -> None:
        # Arrange
        self.notes("flight-deck", "air-boss")
        self.notes("linear-p1", "lead")
        self.config["project_roles"]["linear:p1"]["lead"]["harness"] = "codex"
        self.config["flight_deck"]["air_boss"]["launch_dir"] = str(self.local)
        (self.local / "config.json").write_text(json.dumps(self.config))
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "local_dir", return_value=self.local), \
                mock.patch.object(fd.shutil, "which", return_value="/usr/bin/claude"), \
                mock.patch.object(fd, "running_names", return_value=set()), \
                mock.patch.object(fd.subprocess, "run",
                                  return_value=subprocess.CompletedProcess([], 0)) as run:
            fd.resume(False, report, start=True)

        # Assert
        self.assertEqual([call.args[0] for call in run.call_args_list],
                         [["claude", "--bg", "-n", "air-boss", "/fd-own flight-deck"]])
        self.assertEqual(report.running, ["billing-lead: runs on codex, so `flight-deck control` "
                                          "starts it, not `start`", "air-boss: resumed"])

    def test_an_air_boss_moved_to_another_harness_is_brought_up_once_thats_picked(self) -> None:
        # Arrange
        self.notes("flight-deck", "air-boss")
        self.config["flight_deck"]["air_boss"]["harness"] = "grok"
        (self.local / "config.json").write_text(json.dumps(self.config))
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "local_dir", return_value=self.local), \
                mock.patch.object(fd.subprocess, "run") as run:
            fd.resume(False, report, start=True)

        # Assert
        run.assert_not_called()
        self.assertEqual(report.running, ["air-boss: runs on grok, where `start` brings it up once you pick that"])

    def test_a_role_the_board_doesnt_show_isnt_left_to_it(self) -> None:
        # Arrange: its project has no short name, so it has no tab there.
        self.notes("linear-p2", "dashboards")
        self.config["project_roles"]["linear:p2"] = {"dashboards": {"name": "dashboards", "harness": "codex"}}
        (self.local / "config.json").write_text(json.dumps(self.config))
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "local_dir", return_value=self.local), \
                mock.patch.object(fd.shutil, "which", return_value=None), \
                mock.patch.object(fd.subprocess, "run") as run:
            fd.resume(False, report, start=True)

        # Assert
        run.assert_not_called()
        self.assertEqual((report.running, report.needs_you),
                         ([], ["dashboards: its project has no short name in session_name_prefixes"]))

    def test_start_and_the_board_agree_on_each_roles_name_and_harness(self) -> None:
        # Arrange: roles with no name, one on its project's harness, and a project with no short name.
        from flight_control.deck import read_deck
        self.config["project_roles"] = {"linear:p1": {"lead": {}, "tracking": {"harness": "claude"}},
                                        "linear:p2": {"dashboards": {}}}
        self.config["flight_control"] = {"projects": {"linear:p1": {"harness": "codex"},
                                                      "linear:p2": {"harness": "codex"}}}

        # Act
        started = {role.name: role.harness for role in fd.configured_roles(self.config, self.local)}
        deck = read_deck(self.config, self.local)
        shown = {owner.name: owner.harness for owner in [deck.air_boss, *deck.projects[0].owners]}

        # Assert
        self.assertEqual(shown, {"air-boss": "claude", "lead": "codex", "tracking": "claude"})
        self.assertEqual(started, {**shown, "dashboards": "codex"})

    def test_start_and_the_board_agree_on_the_folder_each_role_starts_in(self) -> None:
        # Arrange
        from flight_control.deck import read_deck
        self.config["flight_deck"]["air_boss"]["launch_dir"] = "~/deck"
        self.config["project_roles"] = {"linear:p1": {
            "lead": {"launch_dir": "~/shop"}, "tracking": {}, "typo": {"launch_dir": "~nobody-here"}}}

        # Act
        started = {role.name: role.launch_dir for role in fd.configured_roles(self.config, self.local)}
        deck = read_deck(self.config, self.local)
        shown = {owner.name: owner.folder for owner in [deck.air_boss, *deck.projects[0].owners]}

        # Assert
        self.assertEqual(started, {"air-boss": Path.home() / "deck", "lead": Path.home() / "shop",
                                   "tracking": None, "typo": Path("~nobody-here")})
        self.assertEqual(shown, started)

    def test_with_no_harness_configured_every_role_resumes_on_claude_code_as_before(self) -> None:
        # Arrange
        self.notes("flight-deck", "air-boss")
        self.config["flight_deck"]["air_boss"]["launch_dir"] = str(self.local)
        (self.local / "config.json").write_text(json.dumps(self.config))
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "local_dir", return_value=self.local), WITHOUT_FLIGHT_CONTROL, \
                mock.patch.object(fd.shutil, "which", return_value="/usr/bin/claude"), \
                mock.patch.object(fd, "running_names", return_value=set()), \
                mock.patch.object(fd.subprocess, "run",
                                  return_value=subprocess.CompletedProcess([], 0)) as run:
            fd.resume(False, report, start=True)

        # Assert
        self.assertEqual(run.call_count, 1)
        self.assertEqual(report.running, ["air-boss: resumed"])


class AdoptTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.public, self.private = root / "public", root / "private"
        for repo in (self.public, self.private):
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
        write(self.public, "skills/fd-pr-review/refs/style.md", "upstream's")
        commit(self.public, "first")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @contextlib.contextmanager
    def adopting(self):
        """Point flight-deck at these repos, running git for real and standing in for the installer."""
        real_run = subprocess.run

        def run(cmd, **kw):
            if str(cmd[0]).endswith("install.sh"):
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return real_run(cmd, **kw)

        with mock.patch.object(fd, "PUBLIC", self.public), \
                mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(self.private)}), \
                mock.patch.object(fd.subprocess, "run", side_effect=run), \
                mock.patch("builtins.print"), mock.patch("sys.stderr"):
            yield

    def test_an_edited_taste_file_moves_to_the_companion_and_the_public_one_is_restored(self) -> None:
        # Arrange
        write(self.public, "skills/fd-pr-review/refs/style.md", "mine")

        # Act
        with self.adopting():
            code = fd.adopt(["skills/fd-pr-review/refs/style.md"])

        # Assert
        self.assertEqual(code, 0)
        self.assertEqual((self.private / "skills/fd-pr-review/refs/style.md").read_text(), "mine")
        self.assertEqual((self.public / "skills/fd-pr-review/refs/style.md").read_text(), "upstream's")


    def test_an_edited_file_in_a_taste_folder_moves_to_the_companion_on_its_own(self) -> None:
        # Arrange
        conventions = f"{CONVENTIONS_FOLDER}/"
        write(self.public, conventions + "typescript.md", "upstream's")
        write(self.public, conventions + "react.md", "upstream's")
        commit(self.public, "conventions")
        write(self.public, conventions + "typescript.md", "mine")

        # Act
        with self.adopting():
            code = fd.adopt([conventions + "typescript.md"])

        # Assert
        self.assertEqual(code, 0)
        self.assertEqual((self.private / conventions / "typescript.md").read_text(), "mine")
        self.assertFalse((self.private / conventions / "react.md").exists())
        self.assertEqual((self.public / conventions / "typescript.md").read_text(), "upstream's")

    def test_an_edited_file_the_skills_share_becomes_the_companions_own_copy(self) -> None:
        # Arrange
        write(self.public, "skills/fd-refs/ledger.md", "upstream's")
        commit(self.public, "shared")
        write(self.public, "skills/fd-refs/ledger.md", "mine")

        # Act
        with self.adopting():
            code = fd.adopt(["skills/fd-refs/ledger.md"])

        # Assert
        self.assertEqual(code, 0)
        self.assertEqual((self.private / "skills/fd-refs/ledger.md").read_text(), "mine")
        self.assertFalse((self.private / "skills/fd-refs/refs").exists())
        self.assertEqual((self.public / "skills/fd-refs/ledger.md").read_text(), "upstream's")

    def test_an_edited_skill_becomes_an_addition_in_its_yours_file(self) -> None:
        # Arrange
        write(self.public, "skills/fd-pr-review/SKILL.md", "step one\nstep two\n")
        commit(self.public, "skill")
        write(self.public, "skills/fd-pr-review/SKILL.md", "step one\nstep two, twice\n")

        # Act
        with self.adopting():
            code = fd.adopt(["skills/fd-pr-review/SKILL.md"])

        # Assert
        self.assertEqual(code, 0)
        yours = (self.private / "skills/fd-pr-review/refs/yours.md").read_text()
        self.assertIn("-step two\n+step two, twice", yours)
        self.assertEqual((self.public / "skills/fd-pr-review/SKILL.md").read_text(),
                         "step one\nstep two\n")

    def test_a_file_outside_the_skills_and_taste_isnt_adopted(self) -> None:
        # Arrange
        write(self.public, "README.md", "mine")

        # Act
        with self.adopting():
            code = fd.adopt(["README.md"])

        # Assert
        self.assertEqual(code, 1)
        self.assertEqual((self.public / "README.md").read_text(), "mine")

    def test_rules_added_to_the_platforms_are_sent_to_agents_yours(self) -> None:
        # Arrange
        write(self.public, "AGENTS.md", "1. a rule\n")
        commit(self.public, "rules")
        write(self.public, "AGENTS.md", "1. a rule\n101. mine\n")

        # Act
        with self.adopting(), mock.patch("builtins.print") as said:
            code = fd.adopt(["AGENTS.md"])

        # Assert
        told = " ".join(str(call.args[0]) for call in said.call_args_list)
        self.assertEqual(code, 1)
        self.assertIn("put the rules you added in AGENTS.yours.md in your companion", told)
        self.assertNotIn("no place in your companion", told)
        self.assertEqual((self.public / "AGENTS.md").read_text(), "1. a rule\n101. mine\n")


class ModeTest(unittest.TestCase):
    """Recording whether the user maintains the platform, in a config written by hand."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = Path(self.tmp.name) / "config.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_the_mode_joins_an_existing_section_and_the_rest_keeps_its_layout(self) -> None:
        # Arrange
        self.config.write_text('{\n  "a": [1, 2],\n  "flight_deck": {\n    "air_boss": {}\n  }\n}\n')

        # Act
        written = fd.set_mode(self.config, "user")

        # Assert
        self.assertTrue(written)
        self.assertEqual(self.config.read_text(), '{\n  "a": [1, 2],\n  "flight_deck": {\n'
                                                  '    "mode": "user",\n    "air_boss": {}\n  }\n}\n')

    def test_the_seeded_configs_empty_mode_is_filled_in(self) -> None:
        # Arrange
        self.config.write_text('{\n  "flight_deck": {\n    "mode": "",\n    "air_boss": {}\n  }\n}\n')

        # Act
        fd.set_mode(self.config, "user")

        # Assert
        self.assertEqual(self.config.read_text(),
                         '{\n  "flight_deck": {\n    "mode": "user",\n    "air_boss": {}\n  }\n}\n')

    def test_a_config_without_the_section_gets_one(self) -> None:
        # Arrange
        self.config.write_text('{\n  "a": 1\n}\n')

        # Act
        fd.set_mode(self.config, "maintainer")

        # Assert
        self.assertEqual(json.loads(self.config.read_text()),
                         {"flight_deck": {"mode": "maintainer"}, "a": 1})

    def test_an_edit_to_a_skill_on_a_users_machine_points_at_its_yours_file(self) -> None:
        # Arrange
        report = fd.Report()

        # Act
        fd.drift_in_platform(["skills/fd-own/SKILL.md", "README.md"], report)

        # Assert
        self.assertIn("refs/yours.md", report.needs_you[0])
        self.assertIn("README.md", report.needs_you[1])
        self.assertNotIn("PR", " ".join(report.needs_you))


class LocalEditsTest(unittest.TestCase):
    """What counts as a checkout's uncommitted edits."""

    def test_a_staged_rename_counts_its_old_path_too_when_asked(self) -> None:
        # Arrange
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
            write(repo, "old.md", "the same text, long enough for git to pair it as a rename\n" * 3)
            commit(repo, "first")
            sh(repo, "mv", "old.md", "new.md")

            # Act
            plain, with_sources = fd.local_edits(repo), fd.local_edits(repo, sources=True)

        # Assert
        self.assertEqual((plain, sorted(with_sources)), (["new.md"], ["new.md", "old.md"]))

    def test_a_checkout_git_cant_read_raises_only_when_asked_to(self) -> None:
        # Arrange
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)

            # Act
            lenient = fd.local_edits(folder)

            # Assert
            self.assertEqual(lenient, [])
            with self.assertRaises(RuntimeError):
                fd.local_edits(folder, strict=True)


class MigrateTest(unittest.TestCase):
    """A machine on the old skill names, caught up by the real migrations."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home, self.private = root / "home", root / "private"
        self.local = self.home / ".agents" / "local"
        subprocess.run(["git", "init", "--quiet", str(self.private)], check=True)
        write(self.private, "skills/my-voice/refs/examples-slack.md", "examples")
        write(self.private, "README.md", "the `my-voice` examples\n")
        commit(self.private, "first")
        write(self.local, "config.json", json.dumps({"flight_deck": {"air_boss": {
            "skills": ["maintain-dotfiles", "merge-freeze"],
            "duties": ["the maintain-dotfiles watch"]}}}, indent=2))
        self.patches = [mock.patch.object(fd, "HOME", self.home),
                        mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(self.private),
                                                     "AGENTS_LOCAL": str(self.local), **IDENTITY}),
                        mock.patch.object(fd, "listed_sessions", return_value=None),
                        mock.patch.object(fd.Context, "paused_sessions", return_value={}),
                        finding(),  # neither claude nor devin, unless a test says so
                        mock.patch("builtins.print")]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def ran(self) -> dict:
        return fd.machine_state(self.local).get("migrations", {})

    def test_the_companion_folder_moves_and_only_that_is_committed(self) -> None:
        # Arrange
        write(self.private, "notes.md", "staged by the user, not ready")
        sh(self.private, "add", "notes.md")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [])
        self.assertTrue((self.private / "skills/fd-my-voice/refs/examples-slack.md").exists())
        self.assertEqual((self.private / "README.md").read_text(), "the `fd-my-voice` examples\n")
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual(sorted(committed), ["README.md", "skills/fd-my-voice/refs/examples-slack.md"])
        self.assertIn("A  notes.md", sh(self.private, "status", "--short"))
        self.assertIn("0001-fd-prefix", self.ran())

    def test_the_config_is_renamed_after_a_backup(self) -> None:
        # Arrange
        before = (self.local / "config.json").read_text()

        # Act
        fd.migrate(False, fd.Report())

        # Assert
        config = json.loads((self.local / "config.json").read_text())
        self.assertEqual(config["flight_deck"]["air_boss"],
                         {"skills": ["fd-maintain", "fd-merge-freeze"],
                          "duties": ["the fd-maintain watch"]})
        backups = list((self.home / ".agents" / ".flight-deck-backup").rglob("config.json"))
        self.assertEqual([b.read_text() for b in backups], [before])

    def test_an_uncommitted_edit_in_the_way_stops_it_before_it_changes_anything(self) -> None:
        # Arrange
        write(self.private, "skills/my-voice/refs/examples-slack.md", "examples, edited")
        config = (self.local / "config.json").read_text()
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, ["0001-fd-prefix"])
        self.assertIn("skills/my-voice/refs/examples-slack.md", report.needs_you[0])
        self.assertTrue((self.private / "skills/my-voice").is_dir())
        self.assertEqual((self.local / "config.json").read_text(), config)
        self.assertEqual(self.ran(), {})

    def test_a_check_names_whats_pending_and_changes_nothing(self) -> None:
        # Arrange
        config = (self.local / "config.json").read_text()

        # Act
        pending = fd.migrate(False, fd.Report(), check=True)

        # Assert
        self.assertEqual(pending, ["0001-fd-prefix", "0005-fd-land"])  # each plans from the config as it is
        self.assertEqual((self.local / "config.json").read_text(), config)
        self.assertEqual(self.ran(), {})

    def test_a_machine_with_nothing_to_change_records_it_quietly(self) -> None:
        # Arrange
        sh(self.private, "mv", "skills/my-voice", "skills/fd-my-voice")
        write(self.private, "README.md", "the `fd-my-voice` examples\n")
        commit(self.private, "renamed by hand")
        (self.local / "config.json").write_text("{}")
        report = fd.Report()

        # Act
        fd.migrate(False, report)

        # Assert
        self.assertEqual((report.done, report.needs_you, report.next_steps), ([], [], []))
        self.assertIn("0001-fd-prefix", self.ran())

    def test_a_migration_run_here_isnt_run_again(self) -> None:
        # Arrange
        fd.migrate(False, fd.Report())
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual((stuck, report.done), ([], []))

    def test_a_run_whose_commit_failed_is_finished_by_the_next(self) -> None:
        # Arrange
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("no git identity")):
            first = fd.migrate(False, fd.Report())
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual((first, stuck), (["0001-fd-prefix"], []))
        self.assertIn("0001-fd-prefix: companion: committed the renames an earlier run left "
                      "uncommitted (not pushed)", report.done)
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual(sorted(committed), ["README.md", "skills/fd-my-voice/refs/examples-slack.md"])
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn("0001-fd-prefix", self.ran())

    def test_a_session_paused_for_the_day_is_named_and_its_note_renamed(self) -> None:
        # Arrange: no Air Boss to catch them up
        note = self.home / ".claude" / "jobs" / "abc-123" / "tmp" / "eod-resume.md"
        write(note.parent, note.name, "next: `/pr-babysit 12`, then the maintain-dotfiles watch\n")
        (self.local / "config.json").write_text("{}")
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "listed_sessions", return_value=[
                    session("area-a"), session("lead-b", running=False, note=note)]), \
                mock.patch.object(fd.Context, "paused_sessions", return_value={"lead-b": note}):
            fd.migrate(False, report)

        # Assert
        self.assertEqual(note.read_text(), "next: `/fd-pr-babysit 12`, then the fd-maintain watch\n")
        told = "\n".join(report.next_steps)
        self.assertIn("still call the old names: area-a", told)
        self.assertIn("paused for the day and come back knowing the old names: lead-b", told)


    def test_ledgers_move_where_shared_state_carries_them_and_the_pr_files_stay(self) -> None:
        # Arrange
        cache = self.home / ".claude" / "cache" / "deliver"
        write(cache, "task-acme-web-abc-1.json", '{"phase": "babysit"}')
        write(cache, "pr-github-acme-web-12.json", "{}")
        write(self.local, "skills/acme/deploy/SKILL.md", "read ~/.claude/cache/deliver/task-<x>.json\n")
        note = self.home / ".claude" / "jobs" / "abc-123" / "tmp" / "eod-resume.md"
        write(note.parent, note.name, "ledger: ~/.claude/cache/deliver/task-acme-web-abc-1.json\n")

        # Act
        with mock.patch.object(fd.Context, "paused_sessions", return_value={"web-abc": note}):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual((self.local / "state/tasks/acme-web-abc-1.json").read_text(),
                         '{"phase": "babysit"}')
        self.assertFalse((cache / "task-acme-web-abc-1.json").exists())
        self.assertTrue((cache / "pr-github-acme-web-12.json").exists())
        self.assertEqual((self.local / "skills/acme/deploy/SKILL.md").read_text(),
                         "read ~/.agents/local/state/tasks/<x>.json\n")
        self.assertEqual(note.read_text(), "ledger: ~/.agents/local/state/tasks/acme-web-abc-1.json\n")
        self.assertIn("0002-task-ledgers", self.ran())

    def test_a_ledger_in_both_places_that_differs_is_left_for_the_user(self) -> None:
        # Arrange
        cache = self.home / ".claude" / "cache" / "deliver"
        write(cache, "task-acme-web-abc-1.json", '{"phase": "babysit"}')
        write(self.local, "state/tasks/acme-web-abc-1.json", '{"phase": "execute"}')
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, ["0002-task-ledgers"])
        self.assertTrue((cache / "task-acme-web-abc-1.json").exists())
        self.assertIn("are both there and differ", "\n".join(report.needs_you))
        self.assertNotIn("0002-task-ledgers", self.ran())

    def test_a_running_session_with_a_task_is_told_where_its_ledger_went(self) -> None:
        # Arrange
        cache = self.home / ".claude" / "cache" / "deliver"
        write(cache, "task-acme-web-abc-1.json", json.dumps({"session": {"id": "s1", "name": "web-abc"}}))
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "listed_sessions",
                               return_value=[session("web-abc"), session("area-a")]):
            fd.migrate(False, report)

        # Assert
        told = "\n".join(report.next_steps)
        self.assertIn("still write their ledgers to ~/.claude/cache/deliver/: web-abc.", told)

    def test_sessions_started_before_are_left_to_the_air_boss_in_a_note(self) -> None:
        # Arrange
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "listed_sessions", return_value=[
                    session("area-a"), session("air-boss")]):
            fd.migrate(False, report)

        # Assert
        notes = fd.catch_up_notes(self.local)
        self.assertEqual(len(notes), 1)
        _, data = notes[0]
        self.assertIn("0005-fd-land", [change["id"] for change in data["changes"]])
        self.assertEqual(sorted(s["job"] for s in data["sessions"]), ["job-air-boss", "job-area-a"])
        told = "\n".join(report.next_steps)
        self.assertIn("The Air Boss catches them up from the note it has in its inbox", told)
        self.assertNotIn("claude stop", told)
        self.assertNotIn("Restart each", told)

    def test_a_paused_air_boss_reads_the_note_once_the_user_is_back(self) -> None:
        # Arrange
        note = self.home / "jobs" / "boss" / "tmp" / "eod-resume.md"
        write(note.parent, note.name, "paused\n")
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "listed_sessions", return_value=[
                    session("air-boss", running=False, note=note)]):
            fd.migrate(False, report)

        # Assert
        self.assertIn("to catch them up now, run `flight-deck catch-up`",
                      "\n".join(report.next_steps))

    def test_a_dry_run_leaves_the_air_boss_no_note(self) -> None:
        # Arrange
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "listed_sessions", return_value=[session("area-a")]):
            fd.migrate(True, report)

        # Assert
        self.assertEqual(fd.catch_up_notes(self.local), [])
        self.assertIn("would leave the Air Boss a note to catch up the sessions started before "
                      "these changes: area-a", "\n".join(report.next_steps))

    def test_finished_tasks_get_their_merges_and_open_ones_are_named_for_the_user(self) -> None:
        # Arrange
        units = [{"id": 1, "status": "open", "pr_number": 12}, {"id": 2, "status": "open", "pr_number": 13}]
        write(self.local, "state/tasks/acme-web-abc-1.json", json.dumps({"phase": "babysit", "units": units}))
        write(self.local, "state/tasks/acme-web-abc-2.json", json.dumps({"phase": "done", "units": units}))
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        told = "\n".join(report.next_steps)
        self.assertEqual(stuck, [])
        self.assertIn("acme-web-abc-1 (unit 1, PR 12, unit 2, PR 13)", told)
        self.assertNotIn("abc-2", told)
        finished = json.loads((self.local / "state/tasks/acme-web-abc-2.json").read_text())
        self.assertEqual([u["status"] for u in finished["units"]], ["merged", "merged"])
        self.assertIn("0003-unit-merges", self.ran())


    def test_older_ledger_shapes_are_brought_into_the_ones_the_scripts_read(self) -> None:
        # Arrange
        units = [{"id": 1, "status": "open", "pr_number": 12, "staging_verified": "pass: checkout flow",
                  "prod_checks": ["error rate flat", {"check": "alerts quiet", "done": True}]},
                 {"id": 2, "status": "deferred"}, {"id": 3, "status": "not_needed"}]
        write(self.local, "state/tasks/acme-web-abc-3.json", json.dumps({"phase": "post-merge", "units": units}))

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        ledger = json.loads((self.local / "state/tasks/acme-web-abc-3.json").read_text())
        self.assertEqual(stuck, [])
        self.assertEqual(ledger["phase"], "done")
        self.assertEqual([u["status"] for u in ledger["units"]], ["merged", "dropped", "dropped"])
        self.assertEqual([u.get("older_status") for u in ledger["units"][1:]], ["deferred", "not_needed"])
        self.assertEqual(ledger["units"][0]["staging_verified"], {"result": "pass", "note": "checkout flow"})
        self.assertEqual([c["result"] for c in ledger["units"][0]["prod_checks"]], ["not recorded", "done"])
        self.assertTrue(fd.ledgers().finished(ledger))

    def test_a_finished_tasks_older_results_read_as_recorded_and_its_file_keeps_its_time(self) -> None:
        # Arrange
        units = [{"id": 1, "status": "merged", "pr_number": 12, "needs_staging_verification": True,
                  "staging_verified": {"result": "PASS (checkout flow)", "at": "2026-01-02"},
                  "prod_checks": [{"what": "error rate", "seen": "flat", "checked_at": "2026-01-03"},
                                  {"what": "alerts", "checked_at": "2026-01-03"}]},
                 {"id": 2, "status": "merged", "pr_number": 13, "needs_staging_verification": True,
                  "staging_verified": {"result": "pass: search", "note": "on staging-2"}}]
        path = self.local / "state/tasks/acme-web-abc-7.json"
        write(self.local, "state/tasks/acme-web-abc-7.json", json.dumps({
            "phase": "done", "units": units,
            "carried_over": [{"from": "acme-web-abc-6", "item": "flaky test", "tracked_in": "ABC-9"}]}))
        os.utime(path, (1_700_000_000, 1_700_000_000))

        # Act
        fd.migrate(False, fd.Report())

        # Assert
        ledger = json.loads(path.read_text())
        first, second = ledger["units"]
        self.assertEqual(first["staging_verified"], {"result": "pass", "note": "checkout flow", "at": "2026-01-02"})
        self.assertEqual(second["staging_verified"], {"result": "pass", "note": "on staging-2; search"})
        self.assertEqual([c["result"] for c in first["prod_checks"]], ["flat", "done"])
        self.assertTrue(fd.ledgers().finished(ledger))
        self.assertEqual(path.stat().st_mtime, 1_700_000_000)

    def test_a_closed_pr_is_dropped_only_in_a_task_thats_done(self) -> None:
        # Arrange
        write(self.local, "state/tasks/acme-web-abc-5.json", json.dumps({"phase": "done", "units": [
            {"id": 1, "status": "merged", "pr_number": 12},
            {"id": 2, "status": "closed-not-merged", "pr_number": 13}]}))
        write(self.local, "state/tasks/acme-web-abc-6.json", json.dumps({"phase": "post-merge", "units": [
            {"id": 1, "status": "merged", "pr_number": 14},
            {"id": 2, "status": "closed-not-merged", "pr_number": 15}]}))

        # Act
        fd.migrate(False, fd.Report())

        # Assert
        done = json.loads((self.local / "state/tasks/acme-web-abc-5.json").read_text())
        under_way = json.loads((self.local / "state/tasks/acme-web-abc-6.json").read_text())
        self.assertEqual([u["status"] for u in done["units"]], ["merged", "dropped"])
        self.assertEqual(done["units"][1]["older_status"], "closed-not-merged")
        self.assertEqual((under_way["phase"], [u["status"] for u in under_way["units"]]),
                         ("post-merge", ["merged", "closed"]))
        self.assertTrue(fd.ledgers().finished(done))
        self.assertFalse(fd.ledgers().finished(under_way))

    def test_what_it_cant_translate_is_named_and_left_as_it_was(self) -> None:
        # Arrange
        units = [{"id": 1, "status": "open", "pr_number": 20}, {"id": 2, "status": "parked"},
                 {"id": 3, "status": "pending"}]
        write(self.local, "state/tasks/acme-web-abc-4.json", json.dumps({"phase": "dropped", "units": units}))
        report = fd.Report()

        # Act
        fd.migrate(False, report)

        # Assert
        ledger = json.loads((self.local / "state/tasks/acme-web-abc-4.json").read_text())
        self.assertEqual((ledger["phase"], ledger["ended_as"]), ("done", "dropped"))
        self.assertEqual([u["status"] for u in ledger["units"]], ["open", "parked", "dropped"])
        self.assertIn("acme-web-abc-4 (unit 2 reads `parked`, unit 1 still reads open, PR 20)",
                      "\n".join(report.next_steps))

    def past_the_skill_rename(self) -> None:
        """Record 0001 as run, so the migrations after it run on their own."""
        state = fd.machine_state(self.local)
        state.setdefault("migrations", {})["0001-fd-prefix"] = "2026-01-01T00:00:00+00:00"
        fd.save_machine_state(self.local, state)

    def test_the_conventions_split_into_a_file_per_stack_keeping_only_what_was_changed(self) -> None:
        # Arrange
        write(self.private, CONVENTIONS, "# Personal conventions\n\n> The note.\n\n"
              "## Any language\n\n- **Mine**: a convention of my own.\n\n"
              f"## TypeScript\n\n{SHIPPED_TYPESCRIPT}\n\n"
              "## Go\n\n- **Errors**: wrapped with context.\n")
        commit(self.private, "conventions")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        folder = self.private / CONVENTIONS_FOLDER
        self.assertEqual(stuck, [])
        self.assertFalse((self.private / CONVENTIONS).exists())
        mine = (folder / "any-language.md").read_text()
        self.assertTrue(mine.startswith("# Any language\n\n> **Personal layer**"))
        self.assertTrue(mine.endswith("\n\n- **Mine**: a convention of my own.\n"))
        self.assertEqual((folder / "go.md").read_text(), "# Go\n\n- **Errors**: wrapped with context.\n")
        self.assertFalse((folder / "typescript.md").exists())
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn("0004-conventions-per-stack", self.ran())

    def test_a_section_from_an_older_version_stays_the_users(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        public = Path(self.tmp.name) / "public"
        subprocess.run(["git", "init", "--quiet", str(public)], check=True)
        write(public, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n- **Names**: short.\n")
        commit(public, "first")
        write(public, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n")
        commit(public, "a convention taken out")
        (public / CONVENTIONS).unlink()
        write(public, f"{CONVENTIONS_FOLDER}/go.md", "# Go\n\n> The note.\n\n- **Errors**: wrapped.\n")
        commit(public, "split")
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n- **Names**: short.\n")
        commit(self.private, "conventions")

        # Act
        with mock.patch.object(fd, "PUBLIC", public):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual((self.private / CONVENTIONS_FOLDER / "go.md").read_text(),
                         "# Go\n\n> The note.\n\n- **Errors**: wrapped.\n- **Names**: short.\n")

    def test_the_last_shipped_version_is_found_after_the_platform_moved_into_a_folder(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        public = Path(self.tmp.name) / "public"
        subprocess.run(["git", "init", "--quiet", str(public)], check=True)
        write(public, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n- **Names**: short.\n")
        commit(public, "first")
        write(public, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n")
        commit(public, "a convention taken out")
        (public / CONVENTIONS).unlink()
        write(public, f"{CONVENTIONS_FOLDER}/go.md", "# Go\n\n> The note.\n\n- **Errors**: wrapped.\n")
        commit(public, "split")
        (public / "flight-deck").mkdir()
        sh(public, "mv", "skills", "flight-deck/")
        commit(public, "move")
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n- **Names**: short.\n")
        commit(self.private, "conventions")

        # Act
        with mock.patch.object(fd, "PUBLIC", public / "flight-deck"):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual((self.private / CONVENTIONS_FOLDER / "go.md").read_text(),
                         "# Go\n\n> The note.\n\n- **Errors**: wrapped.\n- **Names**: short.\n")

    def test_conventions_with_uncommitted_edits_are_left_for_the_user(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n")
        commit(self.private, "conventions")
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped with context.\n")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, ["0004-conventions-per-stack"])
        self.assertTrue((self.private / CONVENTIONS).exists())
        self.assertFalse((self.private / CONVENTIONS_FOLDER).exists())

    def test_a_split_whose_commit_failed_is_finished_by_the_next_run(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n")
        commit(self.private, "conventions")
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("a hook refused it")):
            first = fd.migrate(False, fd.Report())

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual((first, stuck), (["0004-conventions-per-stack"], []))
        self.assertIn(f"{CONVENTIONS_FOLDER}/go.md", committed)
        self.assertNotIn(CONVENTIONS, committed)
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn("0004-conventions-per-stack", self.ran())

    def test_a_split_that_kept_nothing_and_failed_to_commit_is_finished_by_the_next_run(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, f"## TypeScript\n\n{SHIPPED_TYPESCRIPT}\n")
        commit(self.private, "conventions")
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("a hook refused it")):
            first = fd.migrate(False, fd.Report())

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual((first, stuck), (["0004-conventions-per-stack"], []))
        self.assertNotIn(CONVENTIONS, committed)
        self.assertEqual(sh(self.private, "status", "--short"), "")

    def test_conventions_above_the_first_heading_are_left_for_the_user(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "# Personal conventions\n\n- **Mine**: tabs.\n\n"
              "## Go\n\n- **Errors**: wrapped.\n")
        commit(self.private, "conventions")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, ["0004-conventions-per-stack"])
        self.assertTrue((self.private / CONVENTIONS).exists())
        self.assertFalse((self.private / CONVENTIONS_FOLDER).exists())

    def test_two_headings_that_would_share_a_file_are_left_for_the_user(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "## C++\n\n- **Headers**: guarded.\n\n## C#\n\n- **Names**: Pascal.\n")
        commit(self.private, "conventions")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, ["0004-conventions-per-stack"])
        self.assertIn("`## C++` and `## C#` would each become c.md", " ".join(report.needs_you))
        self.assertTrue((self.private / CONVENTIONS).exists())

    def test_the_stacks_a_copy_had_no_section_for_are_named_as_now_the_platforms(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "## TypeScript\n\n- **Mine**: a convention of my own.\n")
        commit(self.private, "conventions")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        told = " ".join(line for line in report.next_steps if "had no" in line)
        self.assertEqual(stuck, [])
        for name in ("any-language.md", "product-copy.md", "react.md"):
            self.assertIn(name, told)
        self.assertNotIn("typescript.md", told)

    def test_a_kept_stack_is_told_what_the_platforms_file_gained(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, f"## TypeScript\n\n{SHIPPED_TYPESCRIPT}\n- **Mine**: tabs.\n")
        commit(self.private, "conventions")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        told = " ".join(line for line in report.next_steps if "you keep your own" in line)
        self.assertEqual(stuck, [])
        self.assertIn('you keep your own typescript.md', told)
        self.assertIn('"JSDoc tags"', told)
        self.assertNotIn('"Strict equality"', told)

    def test_a_clone_without_the_one_files_history_still_knows_what_shipped(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        public = Path(self.tmp.name) / "public"
        subprocess.run(["git", "init", "--quiet", str(public)], check=True)
        write(public, f"{CONVENTIONS_FOLDER}/typescript.md",
              f"# TypeScript\n\n> The note.\n\n{SHIPPED_TYPESCRIPT}\n- **Doc comments**: on exports.\n")
        commit(public, "the folder alone, as a shallow clone has it")
        write(self.private, CONVENTIONS, f"## TypeScript\n\n{SHIPPED_TYPESCRIPT}\n")
        commit(self.private, "conventions")

        # Act
        with mock.patch.object(fd, "PUBLIC", public):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertFalse((self.private / CONVENTIONS_FOLDER / "typescript.md").exists())

    def test_maintain_dotfiles_becomes_fd_land_across_the_machine(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, "skills/maintain-dotfiles/refs/yours.md", "Before `maintain-dotfiles` pushes, ask.\n")
        write(self.private, "notes.md", "land it with /maintain-dotfiles\n")
        commit(self.private, "mine")
        write(self.local, "skills/acme/deploy/SKILL.md", "then run maintain-dotfiles\n")
        write(self.local, "state/roles/flight-deck/air-boss/notes.md", "maintain-dotfiles landed two files\n")
        (self.local / "config.json").write_text('{"note": "the maintain-dotfiles watch, then maintain-dotfiles"}')

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual((self.private / "skills/fd-land/refs/yours.md").read_text(),
                         "Before `fd-land` pushes, ask.\n")
        self.assertFalse((self.private / "skills/maintain-dotfiles").exists())
        self.assertEqual((self.private / "notes.md").read_text(), "land it with /fd-land\n")
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertEqual((self.local / "skills/acme/deploy/SKILL.md").read_text(), "then run fd-land\n")
        self.assertEqual((self.local / "state/roles/flight-deck/air-boss/notes.md").read_text(),
                         "fd-land landed two files\n")
        self.assertEqual(json.loads((self.local / "config.json").read_text()),
                         {"note": "the fd-maintain watch, then fd-land"})
        self.assertIn("0005-fd-land", self.ran())

    def test_files_git_ignores_in_the_companion_are_left_alone(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, ".gitignore", "scratch.md\n")
        write(self.private, "notes.md", "land it with /maintain-dotfiles\n")
        commit(self.private, "mine")
        write(self.private, "scratch.md", "maintain-dotfiles, in a file git ignores\n")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual((self.private / "scratch.md").read_text(), "maintain-dotfiles, in a file git ignores\n")
        self.assertEqual(sh(self.private, "show", "HEAD:notes.md"), "land it with /fd-land\n")
        self.assertEqual(sh(self.private, "status", "--short"), "")

    def test_a_rename_whose_commit_failed_is_finished_by_the_next_run(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, "skills/maintain-dotfiles/refs/yours.md", "mine\n")
        write(self.private, "notes.md", "land it with /maintain-dotfiles\n")
        commit(self.private, "mine")
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("a hook refused it")):
            first = fd.migrate(False, fd.Report())

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual((first, stuck), (["0005-fd-land"], []))
        self.assertIn("skills/fd-land/refs/yours.md", committed)
        self.assertNotIn("skills/maintain-dotfiles/refs/yours.md", committed)
        self.assertEqual(sh(self.private, "show", "HEAD:notes.md"), "land it with /fd-land\n")
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn("0005-fd-land", self.ran())


    def ran_before(self, mid: str) -> None:
        """Record every migration before `mid` as run, so it runs on its own."""
        state = fd.machine_state(self.local)
        for path in sorted(fd.MIGRATIONS.glob("[0-9][0-9][0-9][0-9]-*.py")):
            if path.stem < mid:
                state.setdefault("migrations", {})[path.stem] = "2026-01-01T00:00:00+00:00"
        fd.save_machine_state(self.local, state)

    def test_a_split_a_hook_refused_is_finished_by_the_next_run(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        go = "".join(f"- **Rule {n}**: a convention of my own, long enough to stay mine.\n"
                     for n in range(12))
        write(self.private, CONVENTIONS, f"# Personal conventions\n\n> The note.\n\n## Go\n\n{go}")
        commit(self.private, "conventions")
        sh(self.private, "config", "core.hooksPath", ".git/hooks")
        hook = self.private / ".git/hooks/pre-commit"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text("#!/bin/sh\n[ -e .git/refused ] && exit 0\ntouch .git/refused\nexit 1\n")
        hook.chmod(0o755)
        first = fd.migrate(False, fd.Report())

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual((first, stuck), (["0004-conventions-per-stack"], []))
        self.assertIn(f"{CONVENTIONS_FOLDER}/go.md", committed)
        self.assertNotIn(CONVENTIONS, committed)
        self.assertEqual(sh(self.private, "status", "--short"), "")

    def test_a_refused_split_is_finished_after_the_platforms_file_changes(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        public = Path(self.tmp.name) / "public"
        subprocess.run(["git", "init", "--quiet", str(public)], check=True)
        write(public, f"{CONVENTIONS_FOLDER}/go.md", "# Go\n\n> The note.\n\n- **Errors**: wrapped.\n")
        commit(public, "split")
        write(self.private, CONVENTIONS,
              "## Go\n\n- **Errors**: wrapped with context.\n\n## Rust\n\n- **Errors**: typed.\n")
        commit(self.private, "conventions")
        sh(self.private, "config", "core.hooksPath", ".git/hooks")
        hook = self.private / ".git/hooks/pre-commit"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text("#!/bin/sh\n[ -e .git/refused ] && exit 0\ntouch .git/refused\nexit 1\n")
        hook.chmod(0o755)
        with mock.patch.object(fd, "PUBLIC", public):
            first = fd.migrate(False, fd.Report())
        write(public, f"{CONVENTIONS_FOLDER}/go.md",
              "# Go\n\n> A new note.\n\n- **Errors**: wrapped with context.\n")
        commit(public, "the platform's Go conventions change")

        # Act
        with mock.patch.object(fd, "PUBLIC", public):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual((first, stuck), (["0004-conventions-per-stack"], []))
        self.assertIn(f"{CONVENTIONS_FOLDER}/go.md", committed)
        self.assertIn(f"{CONVENTIONS_FOLDER}/rust.md", committed)
        self.assertNotIn(CONVENTIONS, committed)
        self.assertEqual(sh(self.private, "status", "--short"), "")

    def test_a_split_that_stopped_partway_is_finished_by_the_next_run(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n\n## Rust\n\n- **Errors**: typed.\n")
        commit(self.private, "conventions")
        with mock.patch.object(fd.Context, "remove", side_effect=OSError("the disk is full")):
            first = fd.migrate(False, fd.Report())

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual((first, stuck), (["0004-conventions-per-stack"], []))
        self.assertIn(f"{CONVENTIONS_FOLDER}/rust.md", committed)
        self.assertNotIn(CONVENTIONS, committed)

    def test_your_own_edits_in_a_rename_left_uncommitted_are_left_for_you(self) -> None:
        # Arrange
        self.ran_before("0005-fd-land")
        write(self.private, "skills/maintain-dotfiles/refs/yours.md", "mine\n")
        write(self.private, "skills/maintain-dotfiles/refs/more.md", "more of mine\n")
        commit(self.private, "mine")
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("a hook refused it")):
            fd.migrate(False, fd.Report())
        write(self.private, "skills/fd-land/refs/yours.md", "mine, edited since\n")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, ["0005-fd-land"])
        self.assertIn("your own edits in skills/fd-land/refs/yours.md", " ".join(report.needs_you))
        self.assertEqual(sh(self.private, "show", "HEAD:skills/maintain-dotfiles/refs/yours.md"),
                         "mine\n")

    def test_a_binary_file_edited_in_the_companion_doesnt_stop_the_rename(self) -> None:
        # Arrange
        self.ran_before("0005-fd-land")
        (self.private / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe")
        commit(self.private, "a logo")
        (self.private / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\xfe\xff")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertIn("0005-fd-land", self.ran())

    def test_a_companion_git_cant_read_keeps_the_rename_pending(self) -> None:
        # Arrange
        self.ran_before("0005-fd-land")
        write(self.private, "notes.md", "land it with /maintain-dotfiles\n")
        commit(self.private, "mine")
        (self.private / ".git" / "index").write_bytes(b"not an index")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, ["0005-fd-land"])
        self.assertIn("couldn't work out what to change", " ".join(report.needs_you))
        self.assertNotIn("0005-fd-land", self.ran())

    def test_your_own_edit_beside_a_split_left_uncommitted_is_left_for_you(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n")
        write(self.private, f"{CONVENTIONS_FOLDER}/rust.md", "# Rust\n\n- **Errors**: typed.\n")
        commit(self.private, "conventions")
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("a hook refused it")):
            fd.migrate(False, fd.Report())
        write(self.private, f"{CONVENTIONS_FOLDER}/rust.md", "# Rust\n\n- **Errors**: typed, and\n")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, ["0004-conventions-per-stack"])
        self.assertIn(f"your own edits in {CONVENTIONS_FOLDER}/rust.md", " ".join(report.needs_you))
        self.assertEqual(sh(self.private, "show", f"HEAD:{CONVENTIONS_FOLDER}/rust.md"),
                         "# Rust\n\n- **Errors**: typed.\n")

    def test_conventions_deleted_by_hand_without_their_split_are_left_for_you(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "## Go\n\n- **Errors**: wrapped.\n")
        commit(self.private, "conventions")
        (self.private / CONVENTIONS).unlink()
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, ["0004-conventions-per-stack"])
        self.assertIn("is deleted, and not committed, without the files", " ".join(report.needs_you))
        self.assertIn(CONVENTIONS, sh(self.private, "ls-tree", "-r", "--name-only", "HEAD"))

    def test_a_commit_takes_a_folder_move_and_a_new_file_in_it_together(self) -> None:
        # Arrange
        write(self.private, "notes/a.md", "a\n")
        commit(self.private, "notes")
        ctx = fd.Context()
        ctx.git_mv(self.private, "notes", "kept")
        ctx.write(self.private, "kept/b.md", "b\n")

        # Act
        ctx.commit(self.private, "Move the notes")

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertIn("kept/b.md", committed)
        self.assertNotIn("notes/a.md", committed)
        self.assertEqual(sh(self.private, "status", "--short"), "")

    def test_a_stack_file_the_companion_already_has_isnt_named_as_now_the_platforms(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, CONVENTIONS, "## TypeScript\n\n- **Mine**: tabs.\n")
        write(self.private, f"{CONVENTIONS_FOLDER}/react.md", "# React\n\n- **Mine**: hooks.\n")
        commit(self.private, "conventions")
        report = fd.Report()

        # Act
        fd.migrate(False, report)

        # Assert
        told = " ".join(line for line in report.next_steps if "had no" in line)
        self.assertIn("any-language.md", told)
        self.assertNotIn("react.md", told)

    def test_a_rename_that_stopped_partway_is_committed_whole_by_the_next_run(self) -> None:
        # Arrange
        self.ran_before("0005-fd-land")
        write(self.private, "skills/maintain-dotfiles/refs/a.md", "before maintain-dotfiles pushes\n")
        write(self.private, "skills/maintain-dotfiles/refs/b.md", "as it was\n")
        write(self.private, "zz-notes.md", "land it with /maintain-dotfiles\n")
        commit(self.private, "mine")
        real_write = fd.Context.write

        def write_but_the_notes(ctx, repo, rel, text):
            if rel == "zz-notes.md":
                raise OSError("the disk is full")
            real_write(ctx, repo, rel, text)

        with mock.patch.object(fd.Context, "write", write_but_the_notes):
            first = fd.migrate(False, fd.Report())

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual((first, stuck), (["0005-fd-land"], []))
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn("skills/fd-land/refs/b.md", committed)
        self.assertNotIn("skills/maintain-dotfiles/refs/b.md", committed)
        self.assertEqual(sh(self.private, "show", "HEAD:skills/fd-land/refs/a.md"),
                         "before fd-land pushes\n")
        self.assertEqual(sh(self.private, "show", "HEAD:zz-notes.md"), "land it with /fd-land\n")

    def test_an_old_skill_folder_git_ignores_doesnt_stop_the_rename(self) -> None:
        # Arrange
        self.ran_before("0005-fd-land")
        write(self.private, ".gitignore", "skills/maintain-dotfiles/\n")
        commit(self.private, "ignore it")
        write(self.private, "skills/maintain-dotfiles/scratch.md", "scratch\n")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertTrue((self.private / "skills/maintain-dotfiles/scratch.md").exists())

    def test_your_new_file_in_a_companion_that_never_had_the_old_name_is_yours(self) -> None:
        # Arrange
        self.ran_before("0005-fd-land")
        write(self.private, "skills/fd-land/refs/yours.md", "mine, not committed yet\n")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual(sh(self.private, "status", "--short"), "?? skills/fd-land/\n")

    def test_a_companion_file_citing_the_rules_is_told_they_changed(self) -> None:
        # Arrange
        self.ran_before("0006-rules-split")
        write(self.private, "AGENTS.yours.md", "101. mine\n")
        write(self.private, "skills/fd-write-code/refs/principles.md", "Tests follow global rule 1.\n")
        commit(self.private, "mine", when=-10**8)
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        told = " ".join(line for line in report.next_steps if line.startswith("0006"))
        self.assertEqual(stuck, [])
        self.assertIn("skills/fd-write-code/refs/principles.md cites the platform's rules", told)
        self.assertNotIn("AGENTS.yours.md", told)
        self.assertIn("0006-rules-split", self.ran())

    def test_rules_written_after_the_split_hear_nothing_of_it(self) -> None:
        # Arrange
        self.ran_before("0006-rules-split")
        write(self.private, "AGENTS.yours.md", "101. mine, after AGENTS.md rule 3\n")
        commit(self.private, "mine")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual([line for line in report.next_steps if line.startswith("0006")], [])

    def test_a_citation_a_migration_renamed_in_since_is_still_told_the_rules_changed(self) -> None:
        # Arrange
        self.ran_before("0005-fd-land")
        write(self.private, "AGENTS.yours.md", "101. Leave the lesson; don't run maintain-dotfiles "
                                               "(global rule 13).\n")
        commit(self.private, "mine", when=-10**8)
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        told = " ".join(line for line in report.next_steps if line.startswith("0006"))
        self.assertEqual(stuck, [])
        self.assertEqual((self.private / "AGENTS.yours.md").read_text(),
                         "101. Leave the lesson; don't run fd-land (global rule 13).\n")
        self.assertIn("AGENTS.yours.md cites the platform's rules", told)

    def test_a_companion_without_rules_of_its_own_hears_nothing_of_them(self) -> None:
        # Arrange
        self.ran_before("0006-rules-split")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual([line for line in report.next_steps + report.needs_you
                          if line.startswith(("0006", "0009"))], [])
        self.assertIn("0006-rules-split", self.ran())
        self.assertIn(fd.RULES_MIGRATION, self.ran())

    def test_rules_that_replaced_the_platforms_wait_for_the_user_to_move_them(self) -> None:
        for committed in (True, False):
            with self.subTest(committed=committed):
                # Arrange
                self.ran_before(fd.RULES_MIGRATION)
                write(self.private, "AGENTS.md", "1. my rule\n")
                if committed:
                    commit(self.private, "my rules")
                report = fd.Report()

                # Act
                stuck = fd.migrate(False, report)
                pending = fd.migrate(False, fd.Report(), check=True)

                # Assert
                asked = " ".join(line for line in report.needs_you if line.startswith("0009"))
                self.assertEqual((stuck, pending), ([fd.RULES_MIGRATION], [fd.RULES_MIGRATION]))
                self.assertIn("move your own rules from it into AGENTS.yours.md", asked)
                self.assertIn(f"diff {fd.PUBLIC / 'AGENTS.md'} {self.private / 'AGENTS.md'}", asked)
                self.assertNotIn(fd.RULES_MIGRATION, self.ran())
                sh(self.private, "rm", "-q", "--cached", "--ignore-unmatch", "AGENTS.md")
                (self.private / "AGENTS.md").unlink()

    def test_rules_in_a_companion_folder_git_doesnt_track_wait_too(self) -> None:
        # Arrange
        self.ran_before(fd.RULES_MIGRATION)
        folder = self.home / "rules-only"
        write(folder, "AGENTS.md", "1. my rule\n")
        report = fd.Report()

        # Act
        with mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(folder)}):
            stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [fd.RULES_MIGRATION])
        self.assertIn("move your own rules from it into AGENTS.yours.md", " ".join(report.needs_you))

    def test_a_copy_of_the_platforms_rules_is_only_told_to_go(self) -> None:
        # Arrange
        self.ran_before(fd.RULES_MIGRATION)
        write(self.private, "AGENTS.md", (fd.PUBLIC / "AGENTS.md").read_text() + "\n")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        told = " ".join(line for line in report.next_steps if line.startswith("0009"))
        self.assertEqual((stuck, report.needs_you), ([], []))
        self.assertIn("a copy of the platform's rules, and isn't read now: delete it", told)
        self.assertIn(fd.RULES_MIGRATION, self.ran())

    def test_rules_moved_out_of_the_companions_agents_md_let_it_run(self) -> None:
        # Arrange
        self.ran_before(fd.RULES_MIGRATION)
        write(self.private, "AGENTS.md", "1. my rule\n")
        commit(self.private, "my rules")
        fd.migrate(False, fd.Report())
        sh(self.private, "rm", "-q", "AGENTS.md")
        write(self.private, "AGENTS.yours.md", "101. my rule\n")
        commit(self.private, "my rules, after the platform's")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual(report.needs_you, [])
        self.assertIn(fd.RULES_MIGRATION, self.ran())

    def test_the_companions_passes_move_to_their_new_names_and_their_links_follow(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, DESIGN_PASS, "# My design pass\n\nReplaces fd-self-review/passes/design.md.\n")
        write(self.private, DOCS_PASS, "# My docs pass\n")
        write(self.private, "skills/fd-write-code/refs/principles.md",
              "1. **One job.** → [`design.md`](../../fd-self-review/passes/design.md)\n")
        write(self.private, "skills/fd-self-review/passes/stack/go.md",
              "As [`docs.md`](../docs.md#what-to-cut) says.\n")
        write(self.private, "notes.md", "Our app's docs/design.md is about UX.\n")
        commit(self.private, "my passes")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertFalse((self.private / DESIGN_PASS).exists())
        self.assertFalse((self.private / DOCS_PASS).exists())
        self.assertEqual((self.private / ARCHITECTURE_PASS).read_text(),
                         "# My design pass\n\nReplaces fd-self-review/passes/architecture.md.\n")
        self.assertEqual((self.private / WRITTEN_DOCS_PASS).read_text(), "# My docs pass\n")
        self.assertEqual(
            (self.private / "skills/fd-write-code/refs/principles.md").read_text(),
            "1. **One job.** → [`architecture.md`](../../fd-self-review/passes/architecture.md)\n")
        self.assertEqual((self.private / "skills/fd-self-review/passes/stack/go.md").read_text(),
                         "As [`written-docs.md`](../written-docs.md#what-to-cut) says.\n")
        self.assertEqual((self.private / "notes.md").read_text(),
                         "Our app's docs/design.md is about UX.\n")
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn("migration 0010", sh(self.private, "log", "-1", "--format=%s"))
        self.assertIn(PASS_NAMES_MIGRATION, self.ran())

    def test_a_project_skills_path_to_a_pass_follows_it(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        skill = self.local / "skills" / "deploy" / "SKILL.md"
        write(skill.parent, skill.name, "Run ~/.claude/skills/fd-self-review/passes/docs.md too.\n")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual(skill.read_text(),
                         "Run ~/.claude/skills/fd-self-review/passes/written-docs.md too.\n")

    def test_a_pass_move_whose_commit_failed_is_finished_by_the_next_run(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, DESIGN_PASS, "# My design pass\n")
        write(self.private, "skills/fd-write-code/refs/principles.md",
              "→ [`design.md`](../../fd-self-review/passes/design.md)\n")
        write(self.private, "notes.md", "mine\n")
        commit(self.private, "my passes")
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("a hook refused it")):
            first = fd.migrate(False, fd.Report())
        write(self.private, "notes.md", "mine, edited and not ready\n")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        committed = sh(self.private, "ls-tree", "-r", "--name-only", "HEAD").split()
        self.assertEqual((first, stuck), ([PASS_NAMES_MIGRATION], []))
        self.assertIn(ARCHITECTURE_PASS, committed)
        self.assertNotIn(DESIGN_PASS, committed)
        self.assertIn("passes/architecture.md",
                      sh(self.private, "show", "HEAD:skills/fd-write-code/refs/principles.md"))
        self.assertEqual(sh(self.private, "status", "--short").splitlines(), [" M notes.md"])
        self.assertIn(PASS_NAMES_MIGRATION, self.ran())

    def test_a_moved_pass_edited_before_the_next_run_waits_for_the_user(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, DESIGN_PASS, "# My design pass\n")
        commit(self.private, "my pass")
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("a hook refused it")):
            fd.migrate(False, fd.Report())
        write(self.private, ARCHITECTURE_PASS, "# My design pass, edited since\n")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [PASS_NAMES_MIGRATION])
        self.assertTrue(any(f"has {ARCHITECTURE_PASS} changed by an earlier run" in line
                            for line in report.needs_you))
        self.assertNotIn(PASS_NAMES_MIGRATION, self.ran())

    def test_uncommitted_edits_to_a_pass_wait_for_the_user(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, DESIGN_PASS, "# My design pass\n")
        commit(self.private, "my pass")
        write(self.private, DESIGN_PASS, "# My design pass, edited\n")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [PASS_NAMES_MIGRATION])
        self.assertTrue(any("uncommitted edits in " + DESIGN_PASS in line
                            for line in report.needs_you))
        self.assertEqual((self.private / DESIGN_PASS).read_text(), "# My design pass, edited\n")
        self.assertFalse((self.private / ARCHITECTURE_PASS).exists())
        self.assertNotIn(PASS_NAMES_MIGRATION, self.ran())

    def test_a_pass_in_a_companion_folder_git_doesnt_track_waits_for_the_user(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        folder = Path(self.tmp.name) / "untracked-companion"
        write(folder, DOCS_PASS, "# My docs pass\n")
        write(folder, "skills/fd-write-code/refs/principles.md",
              "→ [`docs.md`](../../fd-self-review/passes/docs.md)\n")
        report = fd.Report()

        # Act
        with mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(folder)}):
            stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [PASS_NAMES_MIGRATION])
        self.assertTrue(any(f"rename {DOCS_PASS} to {WRITTEN_DOCS_PASS}" in line
                            and "point skills/fd-write-code/refs/principles.md at" in line
                            for line in report.needs_you))
        self.assertTrue((folder / DOCS_PASS).exists())

    def test_a_pass_copy_git_ignores_moves_and_stays_out_of_the_repo(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, ".gitignore", "skills/fd-self-review/passes/docs.md\n"
              "skills/fd-self-review/passes/written-docs.md\nscratch.md\n")
        commit(self.private, "ignore my docs pass")
        write(self.private, DOCS_PASS, "# My docs pass\n")
        write(self.private, "scratch.md", "fd-self-review/passes/docs.md\n")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertFalse((self.private / DOCS_PASS).exists())
        self.assertEqual((self.private / WRITTEN_DOCS_PASS).read_text(), "# My docs pass\n")
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertEqual((self.private / "scratch.md").read_text(), "fd-self-review/passes/docs.md\n")
        self.assertIn(PASS_NAMES_MIGRATION, self.ran())

    def test_a_run_that_stopped_between_the_moves_is_finished_by_the_next(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, DESIGN_PASS, "# Mine\n\nReplaces fd-self-review/passes/design.md.\n")
        write(self.private, DOCS_PASS, "# My docs pass\n")
        commit(self.private, "my passes")
        real_mv = fd.Context.git_mv

        def first_only(ctx, repo, old, new) -> None:
            if old == DOCS_PASS:
                raise RuntimeError("index.lock exists")
            real_mv(ctx, repo, old, new)
        with mock.patch.object(fd.Context, "git_mv", first_only):
            first = fd.migrate(False, fd.Report())

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual((first, stuck), ([PASS_NAMES_MIGRATION], []))
        self.assertEqual(sh(self.private, "show", f"HEAD:{ARCHITECTURE_PASS}"),
                         "# Mine\n\nReplaces fd-self-review/passes/architecture.md.\n")
        self.assertIn(WRITTEN_DOCS_PASS, sh(self.private, "ls-tree", "-r", "--name-only", "HEAD"))
        self.assertEqual(sh(self.private, "status", "--short"), "")

    def test_a_file_relinked_by_a_failed_run_and_edited_since_waits_for_the_user(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        principles = "skills/fd-write-code/refs/principles.md"
        write(self.private, principles, "→ [`docs.md`](../../fd-self-review/passes/docs.md)\n")
        commit(self.private, "my principles")
        with mock.patch.object(fd.Context, "commit", side_effect=RuntimeError("a hook refused it")):
            fd.migrate(False, fd.Report())
        with (self.private / principles).open("a") as file:
            file.write("2. A principle of my own, not ready.\n")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [PASS_NAMES_MIGRATION])
        self.assertTrue(any(f"has {principles} changed by an earlier run" in line
                            for line in report.needs_you))

    def test_a_companion_with_both_names_for_a_pass_waits_for_the_user(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, DOCS_PASS, "# My docs pass\n")
        write(self.private, WRITTEN_DOCS_PASS, "# My written docs pass\n")
        commit(self.private, "both")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [PASS_NAMES_MIGRATION])
        self.assertTrue(any(f"both {DOCS_PASS} and {WRITTEN_DOCS_PASS}" in line
                            for line in report.needs_you))
        self.assertTrue((self.private / DOCS_PASS).exists())

    def test_a_paused_sessions_note_follows_the_passes(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        note = self.local / "notes" / "lead-b.md"
        write(note.parent, note.name, "Re-run ~/.claude/skills/fd-self-review/passes/design.md.\n")

        # Act
        with mock.patch.object(fd.Context, "paused_sessions", return_value={"lead-b": note}):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual(note.read_text(),
                         "Re-run ~/.claude/skills/fd-self-review/passes/architecture.md.\n")


    def test_the_companions_copy_of_a_shared_file_moves_and_what_names_it_follows(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        write(self.private, "skills/fd-deliver/refs/harness.md", "# Mine\n")
        write(self.private, "skills/fd-own/refs/yours.md", "Do as `../fd-deliver/refs/ledger.md` says.\n")
        commit(self.private, "mine")
        skill = self.local / "skills" / "acme" / "deploy" / "SKILL.md"
        notes = self.local / "state" / "roles" / "web" / "lead" / "notes.md"
        for path in (skill, notes):
            write(path.parent, path.name, "See ~/.claude/skills/fd-usage-insights/refs/run-log.md\n")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertFalse((self.private / "skills/fd-deliver").exists())
        self.assertEqual(sh(self.private, "show", "HEAD:skills/fd-refs/harness.md"), "# Mine\n")
        self.assertEqual(sh(self.private, "show", "HEAD:skills/fd-own/refs/yours.md"),
                         "Do as `../fd-refs/ledger.md` says.\n")
        self.assertEqual({path.read_text() for path in (skill, notes)},
                         {"See ~/.claude/skills/fd-refs/run-log.md\n"})
        self.assertEqual(sh(self.private, "status", "--short"), "")
        self.assertIn(SHARED_FILES_MIGRATION, self.ran())

    def test_only_a_machine_set_up_before_the_shared_files_moved_hears_of_its_sessions(self) -> None:
        # Arrange: a new machine; one that only ever ran the installer; one that ran migrations, then
        # the installer by hand after pulling this.
        earlier = {"0001-fd-prefix": "2026-01-01T00:00:00+00:00"}
        cases = [({}, ()), ({}, ("fd-deliver",)), (earlier, ("fd-deliver", "fd-refs"))]
        said = []

        # Act
        for number, (ran, installed) in enumerate(cases):
            home = Path(self.tmp.name) / f"home-{number}"
            for name in installed:
                (home / ".claude" / "skills" / name).mkdir(parents=True)
            fd.save_machine_state(self.local, {"migrations": ran})
            report = fd.Report()
            with mock.patch.object(fd, "HOME", home), \
                    mock.patch.object(fd, "listed_sessions", return_value=[session("area-a")]):
                fd.migrate(False, report)
            said.append(any(SHARED_FILES_MIGRATION in step and "area-a" in step
                            for step in report.next_steps))

        # Assert
        self.assertEqual(said, [False, True, True])

    def test_a_moved_copy_older_than_upstreams_changes_is_told_once_with_how_to_compare(self) -> None:
        # Arrange: upstream moved both files, one as it was and one with an edit.
        self.past_the_skill_rename()
        public = Path(self.tmp.name) / "upstream"
        subprocess.run(["git", "init", "--quiet", str(public)], check=True)
        body = "".join(f"line {n}\n" for n in range(20))
        for name in ("ledger", "harness"):
            write(public, f"skills/fd-deliver/refs/{name}.md", f"# {name}\n{body}")
            write(self.private, f"skills/fd-deliver/refs/{name}.md", "# Mine\n")
        commit(public, "first", when=-300)
        commit(self.private, "mine", when=-200)
        (public / "skills/fd-refs").mkdir()
        sh(public, "mv", "skills/fd-deliver/refs/ledger.md", "skills/fd-deliver/refs/harness.md",
           "skills/fd-refs/")
        write(public, "skills/fd-refs/ledger.md", f"# ledger\n{body}a new rule\n")
        commit(public, "move", when=-100)
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "PUBLIC", public):
            stuck = fd.migrate(False, report)

        # Assert
        behind = [step for step in report.next_steps if "predates" in step]
        self.assertEqual(stuck, [])
        self.assertEqual(["your copy of skills/fd-refs/ledger.md predates 1 upstream" in step
                          for step in behind], [True])

    def test_a_companion_file_with_a_name_that_isnt_utf_8_doesnt_stop_the_move(self) -> None:
        # Arrange
        self.past_the_skill_rename()
        with open(os.path.join(os.fsencode(self.private), b"caf\xe9.txt"), "w", encoding="utf-8") as file:
            file.write("mine\n")
        write(self.private, "skills/fd-own/refs/yours.md", "Do as `../fd-deliver/refs/ledger.md` says.\n")
        commit(self.private, "mine")

        # Act
        stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual((self.private / "skills/fd-own/refs/yours.md").read_text(),
                         "Do as `../fd-refs/ledger.md` says.\n")


class FakeSessions(ops.Sessions):
    """A harness that lists the sessions it's given and records what's done to them."""

    harness = "the fake harness"

    def __init__(self, listed: Optional[list], me: str = "", refuse: tuple = (),
                 installed: Optional[str] = None) -> None:
        self.listed, self.me, self.refuse, self.installed = listed, me, refuse, installed
        self.calls: list[tuple] = []

    def list(self) -> Optional[list]:
        return self.listed

    def this_session(self) -> str:
        return self.me

    def installed_version(self) -> Optional[str]:
        return self.installed

    def did(self, what: str, dry: bool, *args) -> ops.Outcome:
        self.calls.append((what, *args, dry))
        if what in self.refuse:
            return ops.Outcome(False, f"can't {what}: the folder isn't trusted")
        return ops.Outcome(True, f"{what} done", "new1" if what == "start" else "")

    def stop(self, session, dry=False):
        return self.did("stop", dry, session.job)

    def start(self, name, folder, prompt, dry=False):
        return self.did("start", dry, name, folder, prompt)

    def resume(self, session, message, dry=False):
        return self.did("resume", dry, session.job, message)

    def rename(self, session, name, dry=False):
        return self.did("rename", dry, session.job, name)

    def carry_pin(self, old, job, dry=False):
        return self.did("carry_pin", dry, old.job, job)


class CatchUpTest(unittest.TestCase):
    """`flight-deck catch-up`, working through the Air Boss's notes."""

    TITLE = "Rename maintain-dotfiles to fd-land"

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.local = self.root / "local"
        self.shop = self.root / "shop"
        self.shop.mkdir()
        write(self.local, "config.json", json.dumps({
            "flight_deck": {"air_boss": {"name": "air-boss", "launch_dir": str(self.root)}},
            "session_name_prefixes": {"github:example/shop": "shop"},
            "project_roles": {"github:example/shop": {
                "billing": {"name": "shop-billing", "launch_dir": str(self.shop)}}}}))
        self.patches = [mock.patch.dict(os.environ, {"AGENTS_LOCAL": str(self.local)})]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def leave_note(self, *names: str) -> Path:
        """@returns a catch-up note naming these sessions, as `migrate` leaves it."""
        return fd.write_catch_up(fd.air_boss_folder(self.local) / "inbox", {
            "ran": "2026-12-13T23:00:00+00:00",
            "changes": [{"id": "0005-fd-land", "title": self.TITLE}],
            "sessions": [{"job": f"job-{name}", "name": name, "done": ""} for name in names]})

    def paused(self, name: str, pinned: bool = False):
        """@returns a session paused for the day, its end-of-day note in its job folder."""
        note = self.root / "jobs" / f"job-{name}" / "tmp" / "eod-resume.md"
        write(note.parent, note.name, f"{name}: next, the billing watch\n")
        return session(name, running=False, pinned=pinned, note=note)

    def catch_up(self, harness: FakeSessions, running: bool = False,
                 dry: bool = False) -> fd.Report:
        report = fd.Report()
        with mock.patch.object(fd, "session_ops", return_value=harness):
            fd.catch_up(running, dry, report)
        return report

    def test_a_paused_role_is_restarted_fresh_and_stays_paused(self) -> None:
        # Arrange
        old = self.paused("shop-billing", pinned=True)
        note = self.leave_note("shop-billing")
        harness = FakeSessions([old])

        # Act
        report = self.catch_up(harness)

        # Assert
        self.assertEqual([call[0] for call in harness.calls if not call[-1]],
                         ["stop", "rename", "start", "carry_pin"])
        self.assertIn(("rename", "job-shop-billing", "shop-billing-retired", False), harness.calls)
        self.assertIn(("carry_pin", "job-shop-billing", "new1", False), harness.calls)
        _, name, folder, prompt, _ = [call for call in harness.calls if call[0] == "start"][-1]
        self.assertEqual((name, folder), ("shop-billing", self.shop))
        self.assertTrue(prompt.startswith("/fd-own shop billing\n"))
        self.assertIn(f"- {self.TITLE}", prompt)
        self.assertIn("stays paused for the day", prompt)
        inbox = list((self.local / "state/roles/github-example/shop/billing/inbox").iterdir())
        self.assertEqual(len(inbox), 1)
        carried = inbox[0].read_text()
        self.assertTrue(carried.startswith("# End-of-day note of the previous shop-billing session "
                                           "(job-shop-billing)\n"))
        self.assertTrue(carried.endswith("---\n\nshop-billing: next, the billing watch\n"))
        self.assertFalse(old.note.exists())
        self.assertTrue(old.note.with_name("eod-resume.carried-to-inbox.md").exists())
        self.assertFalse(note.exists())
        self.assertIn("kept paused for the day", "\n".join(report.done))

    def test_a_paused_task_is_resumed_with_what_changed(self) -> None:
        # Arrange
        self.leave_note("web-abc")
        harness = FakeSessions([self.paused("web-abc")])

        # Act
        self.catch_up(harness)

        # Assert
        self.assertEqual([call[0] for call in harness.calls], ["resume"])
        _, job, message, dry = harness.calls[0]
        self.assertEqual((job, dry), ("job-web-abc", False))
        self.assertIn(f"- {self.TITLE}", message)
        self.assertIn("you stay paused", message)
        self.assertIn("Re-arm nothing", message)
        self.assertEqual(fd.catch_up_notes(self.local), [])

    def test_running_sessions_are_left_as_they_are_until_the_user_says(self) -> None:
        # Arrange
        note = self.leave_note("shop-billing", "web-abc")
        harness = FakeSessions([session("shop-billing"), session("web-abc", busy=True)])

        # Act
        report = self.catch_up(harness)

        # Assert
        self.assertEqual(harness.calls, [])
        asked = "\n".join(report.needs_you)
        self.assertIn("shop-billing (a fresh restart)", asked)
        self.assertIn("web-abc (a message to re-read the rules and reload its skills)", asked)
        self.assertIn("`flight-deck catch-up --running`", asked)
        self.assertIn(str(note), asked)
        self.assertEqual([s["done"] for s in fd.catch_up_notes(self.local)[0][1]["sessions"]],
                         ["", ""])

    def test_once_the_user_says_an_idle_role_restarts_and_a_busy_one_gets_a_message(self) -> None:
        # Arrange
        self.leave_note("shop-billing", "web-abc")
        harness = FakeSessions([session("shop-billing"), session("web-abc", busy=True)])

        # Act
        report = self.catch_up(harness, running=True)

        # Assert
        started = [call for call in harness.calls if call[0] == "start" and not call[-1]]
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0][3], "/fd-own shop billing")
        told = "\n".join(report.next_steps)
        self.assertIn("send each of these sessions, with SendMessage, the message below: "
                      "web-abc", told)
        self.assertIn("Re-read the rules now", told)
        self.assertEqual(fd.catch_up_notes(self.local), [])

    def test_the_session_running_it_is_only_told_to_restart_last(self) -> None:
        # Arrange
        self.leave_note("air-boss")
        harness = FakeSessions([session("air-boss")], me="job-air-boss")

        # Act
        report = self.catch_up(harness, running=True)

        # Assert
        self.assertEqual(harness.calls, [])
        self.assertIn("restart it fresh (`/fd-own flight-deck --fresh`",
                      "\n".join(report.next_steps))
        self.assertEqual(fd.catch_up_notes(self.local), [])

    def test_a_dry_run_changes_nothing(self) -> None:
        # Arrange
        old = self.paused("shop-billing")
        note = self.leave_note("shop-billing")
        before = note.read_text()
        harness = FakeSessions([old])

        # Act
        report = self.catch_up(harness, dry=True)

        # Assert
        self.assertTrue(all(call[-1] for call in harness.calls))
        self.assertTrue(old.note.exists())
        self.assertEqual(note.read_text(), before)
        self.assertIn("shop-billing: would stop it, carry its end-of-day note into its inbox",
                      "\n".join(report.done))

    def test_a_role_that_couldnt_start_again_is_not_stopped(self) -> None:
        # Arrange
        old = self.paused("shop-billing")
        self.leave_note("shop-billing")
        harness = FakeSessions([old], refuse=("start",))

        # Act
        report = self.catch_up(harness)

        # Assert
        self.assertEqual([call[0] for call in harness.calls], ["start"])
        self.assertTrue(old.note.exists())
        self.assertIn("shop-billing: not restarted, since can't start", "\n".join(report.needs_you))
        self.assertEqual(fd.catch_up_notes(self.local)[0][1]["sessions"][0]["done"], "")

    def test_a_session_gone_since_is_settled(self) -> None:
        # Arrange
        self.leave_note("web-abc")

        # Act
        self.catch_up(FakeSessions([]))

        # Assert
        self.assertEqual(fd.catch_up_notes(self.local), [])

    def test_nothing_changes_when_the_sessions_cant_be_listed(self) -> None:
        # Arrange
        note = self.leave_note("web-abc")

        # Act
        report = self.catch_up(FakeSessions(None))

        # Assert
        self.assertTrue(note.exists())
        self.assertIn("the fake harness can't list its sessions", "\n".join(report.needs_you))


class SessionsBehindTest(unittest.TestCase):
    """The sessions on an older harness than the one installed, which `status` names."""

    def test_running_sessions_on_an_older_version_are_named_idle_ones_too_not_this_one(
            self) -> None:
        # Arrange
        harness = FakeSessions([session("shop-billing", busy=True, version="2.1.340"),
                                session("air-boss", busy=True, version="2.1.346"),
                                session("idle-task", version="2.1.340"),
                                session("current", busy=True, version="2.1.347"),
                                session("unknown", busy=True),
                                session("stopped", running=False, busy=True, version="2.1.340"),
                                session("me", busy=True, version="2.1.340")],
                               me="job-me", installed="2.1.347")

        # Act
        lines = fd.sessions_behind(harness)

        # Assert
        self.assertEqual(lines, ["session(s) on an older the fake harness than the installed "
                                 "2.1.347: air-boss (2.1.346), idle-task (2.1.340), "
                                 "shop-billing (2.1.340). Once you "
                                 "say go, the Air Boss moves them onto it with `/fd-respawn "
                                 "--all`: a restart cuts off what each is doing"])

    def test_versions_compare_as_numbers_not_as_text(self) -> None:
        # Arrange
        behind = FakeSessions([session("task", busy=True, version="2.1.99")], installed="2.1.100")
        ahead = FakeSessions([session("task", busy=True, version="2.1.100")], installed="2.1.99")

        # Act
        lines = (fd.sessions_behind(behind), fd.sessions_behind(ahead))

        # Assert
        self.assertEqual(len(lines[0]), 1)
        self.assertIn("task (2.1.99)", lines[0][0])
        self.assertEqual(lines[1], [])

    def test_a_harness_that_cant_tell_the_installed_version_gets_no_line(self) -> None:
        # Arrange
        harness = FakeSessions([session("task", busy=True, version="2.1.340")])

        # Act
        lines = fd.sessions_behind(harness)

        # Assert
        self.assertEqual(lines, [])

    def test_a_version_check_that_fails_says_so(self) -> None:
        # Arrange
        class Failing(FakeSessions):
            def installed_version(self) -> Optional[str]:
                raise RuntimeError("`claude --version` failed: exit code 1")

        # Act
        lines = fd.sessions_behind(Failing([session("task", busy=True, version="2.1.340")]))

        # Assert
        self.assertEqual(lines, ["couldn't tell which sessions run an older the fake harness than "
                                 "the one installed: `claude --version` failed: exit code 1"])


class FolderMoveTest(unittest.TestCase):
    """Migration 0007, on a machine whose platform just moved into a folder of its repo."""

    MIGRATION = "0007-flight-deck-folder"

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        self.home = root / "home"
        self.top = self.home / "code" / "dotfiles"
        self.local = self.home / ".agents" / "local"
        subprocess.run(["git", "init", "--quiet", str(self.top)], check=True)
        for path in ("skills/fd-own/SKILL.md", "bin/flight-deck", "AGENTS.md", ".githooks/pre-commit",
                     "README.md", "zsh/README.md"):
            write(self.top, path, "x\n")
        commit(self.top, "Before the move")
        sh(self.top, "branch", "before")
        (self.top / "flight-deck").mkdir()
        sh(self.top, "mv", "skills", "bin", "AGENTS.md", ".githooks", "flight-deck/")
        write(self.top, "flight-deck/README.md", "x\n")
        commit(self.top, "Move the platform into a folder")
        # Set up before the move: the command's link still points where the platform was.
        (self.home / ".local" / "bin").mkdir(parents=True)
        (self.home / ".local" / "bin" / "flight-deck").symlink_to(self.top / "bin" / "flight-deck")
        fd.save_machine_state(self.local, {"migrations": {mid: "2026-12-01T00:00:00+00:00"
                                                          for mid, _ in fd.migrations() if mid < self.MIGRATION}})
        self.patches = [mock.patch.object(fd, "PUBLIC", self.top / "flight-deck"),
                        mock.patch.object(fd, "HOME", self.home),
                        mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(root / "private"),
                                                     "AGENTS_LOCAL": str(self.local), **IDENTITY}),
                        mock.patch.object(fd, "listed_sessions", return_value=None),
                        mock.patch.object(fd.Context, "paused_sessions", return_value={}),
                        finding(),  # neither claude nor devin, unless a test says so
                        mock.patch("builtins.print")]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def test_the_air_boss_and_the_paths_this_machine_names_follow_the_platform_into_its_folder(self) -> None:
        # Arrange
        config = {"flight_deck": {"air_boss": {"launch_dir": "~/code/dotfiles"}},
                  "note": "see ~/code/dotfiles/skills/fd-own/SKILL.md, not ~/code/dotfiles/zsh/README.md"}
        (self.local / "config.json").write_text(json.dumps(config, indent=2))
        write(self.local, "state/roles/flight-deck/air-boss/notes.md", f"trimmed {self.top}/AGENTS.md.\n")
        write(self.local, "skills/acme/deploy/SKILL.md", "then run `$HOME/code/dotfiles/bin/flight-deck sync`\n")

        # Act
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            stuck = fd.migrate(False, fd.Report())

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual(json.loads((self.local / "config.json").read_text()),
                         {"flight_deck": {"air_boss": {"launch_dir": "~/code/dotfiles/flight-deck"}},
                          "note": "see ~/code/dotfiles/flight-deck/skills/fd-own/SKILL.md, "
                                  "not ~/code/dotfiles/zsh/README.md"})
        self.assertEqual((self.local / "state/roles/flight-deck/air-boss/notes.md").read_text(),
                         f"trimmed {self.top}/flight-deck/AGENTS.md.\n")
        self.assertEqual((self.local / "skills/acme/deploy/SKILL.md").read_text(),
                         "then run `$HOME/code/dotfiles/flight-deck/bin/flight-deck sync`\n")
        backups = [path.name for path in (self.home / ".agents" / ".flight-deck-backup").rglob("*") if path.is_file()]
        self.assertEqual(sorted(backups), ["SKILL.md", "config.json", "notes.md"])
        self.assertIn(self.MIGRATION, fd.machine_state(self.local)["migrations"])

    def test_what_the_move_left_at_the_top_goes_only_if_its_nothing_but_caches(self) -> None:
        # Arrange
        write(self.top, "bin/__pycache__/flight-deck.pyc", "x")
        write(self.top, "skills/fd-own/__pycache__/own.pyc", "x")
        write(self.top, "skills/notes.md", "mine\n")
        report = fd.Report()

        # Act
        stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [])
        self.assertFalse((self.top / "bin").exists())
        self.assertTrue((self.top / "skills/notes.md").is_file())
        self.assertTrue((self.top / "skills/fd-own/__pycache__/own.pyc").is_file())
        self.assertTrue((self.top / "flight-deck/bin/flight-deck").is_file())

    def test_a_clone_made_since_the_move_hears_nothing_of_sessions(self) -> None:
        # Arrange
        (self.home / ".local" / "bin" / "flight-deck").unlink()
        fresh = self.home / "code" / "fresh"
        sh(self.home, "clone", "--quiet", str(self.top), str(fresh))
        write(fresh, "bin/__pycache__/flight-deck.pyc", "x")
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "PUBLIC", fresh / "flight-deck"), \
                mock.patch.object(fd, "listed_sessions", return_value=[session("area-a")]):
            stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual((stuck, [step for step in report.next_steps if self.MIGRATION in step]), ([], []))
        self.assertFalse((fresh / "bin").exists())

    def test_a_checkout_from_before_the_move_counts_though_the_installer_moved_every_link(self) -> None:
        # Arrange: set up by the installer alone, which has pointed the links at the folder since.
        (self.home / ".local" / "bin" / "flight-deck").unlink()
        (self.home / ".claude" / "skills").mkdir(parents=True)
        (self.home / ".claude" / "skills" / "fd-own").symlink_to(self.top / "flight-deck" / "skills" / "fd-own")
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "listed_sessions", return_value=[session("area-a")]):
            stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [])
        self.assertEqual(["area-a" in step for step in report.next_steps if self.MIGRATION in step], [True])

    def clone(self) -> Path:
        """@returns a clone of the repo, whose upstream is the repo's branch."""
        fresh = self.home / "code" / "fresh"
        sh(self.home, "clone", "--quiet", str(self.top), str(fresh))
        return fresh

    def test_work_a_merge_kept_at_the_top_is_named_with_how_to_move_it_into_the_folder(self) -> None:
        # Arrange: a new skill, a file new to a skill, and a copy of the rules, from commits that
        # weren't pushed; a file never committed; and what isn't work.
        fresh = self.clone()
        for path in ("skills/fd-new/SKILL.md", "skills/fd-new/refs/a.md", "skills/fd-own/extra.md",
                     "AGENTS.md"):
            write(fresh, path, "mine\n")
        (fresh / ".githooks").symlink_to("flight-deck/.githooks")
        commit(fresh, "Work from before the move")
        write(fresh, "tools/notes.md", "mine\n")
        write(fresh, "bin/__pycache__/flight-deck.pyc", "x")
        write(fresh, "skills/.DS_Store", "x")
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "PUBLIC", fresh / "flight-deck"):
            stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual(stuck, [])
        told = [step for step in report.next_steps if "nothing installs these" in step]
        self.assertEqual(len(told), 1)
        self.assertEqual(told[0].split("then commit: ")[1].split("; "),
                         ["fold `AGENTS.md` into the folder's own",
                          "`git -C ~/code/fresh mv skills/fd-new flight-deck/skills/fd-new`",
                          "`git -C ~/code/fresh mv skills/fd-own/extra.md flight-deck/skills/fd-own/extra.md`",
                          "`mv ~/code/fresh/tools ~/code/fresh/flight-deck/tools`"])

    def test_the_repos_own_files_at_the_top_stay_where_they_are(self) -> None:
        # Arrange: the repo later holds a folder named as one that moved, for something else, with a
        # file of this checkout's beside it; and a detached checkout has no upstream to say so: the
        # remote's default branch does.
        write(self.top, "tools/README.md", "the repo's own\n")
        commit(self.top, "A folder of the repo's own")
        fresh = self.clone()
        write(fresh, "skills/fd-new/SKILL.md", "mine\n")
        commit(fresh, "A skill from before the move")
        sh(fresh, "checkout", "--quiet", "--detach")
        write(fresh, "tools/notes.md", "mine\n")
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "PUBLIC", fresh / "flight-deck"):
            fd.migrate(False, report)

        # Assert
        told = [step for step in report.next_steps if "nothing installs these" in step]
        self.assertEqual(len(told), 1)
        self.assertEqual(told[0].split("then commit: ")[1],
                         "`git -C ~/code/fresh mv skills/fd-new flight-deck/skills/fd-new`")

    def test_without_a_remote_only_files_git_doesnt_track_are_named(self) -> None:
        # Arrange
        write(self.top, "tools/README.md", "the repo's own, or work: nothing upstream tells\n")
        commit(self.top, "A folder at the top")
        write(self.top, "skills/fd-new/SKILL.md", "mine\n")
        report = fd.Report()

        # Act
        fd.migrate(False, report)

        # Assert
        told = [step for step in report.next_steps if "nothing installs these" in step]
        self.assertEqual(told[0].split("then commit: ")[1],
                         "`mv ~/code/dotfiles/skills/fd-new ~/code/dotfiles/flight-deck/skills/fd-new`")

    def test_a_platform_that_is_its_whole_repo_has_nothing_to_catch_up(self) -> None:
        # Arrange
        (self.local / "config.json").write_text(json.dumps({"note": f"{self.top}/skills/fd-own"}))
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "PUBLIC", self.top):
            stuck = fd.migrate(False, report)

        # Assert
        self.assertEqual((stuck, report.next_steps, report.done), ([], [], []))
        self.assertEqual(json.loads((self.local / "config.json").read_text()), {"note": f"{self.top}/skills/fd-own"})


class MainTest(unittest.TestCase):
    """Which runs main lets through to a command, and from where."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.public, self.other = root / "public", root / "other"
        for repo in (self.public, self.other):
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
            write(repo, "bin/flight-deck", "")
        self.claude = root / ".claude"
        (self.claude / "skills").mkdir(parents=True)
        self.patches = [mock.patch.object(fd, "PUBLIC", self.public),
                        mock.patch.object(fd, "CLAUDE_DIR", self.claude),
                        mock.patch.object(fd, "HOME", root),
                        mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(root / "private"), "HOME": str(root),
                                                     "AGENTS_LOCAL": str(root / "local")})]
        for name in ("pull", "migrate", "resync", "sync", "settle_mode", "drift", "resume",
                     "first_run_steps", "adopt", "changes", "catch_up", "finish"):
            stub = [] if name == "migrate" else 0
            self.patches.append(mock.patch.object(fd, name, return_value=stub))
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        mock.patch.stopall()
        self.tmp.cleanup()

    def install_from(self, repo: Path) -> None:
        (self.claude / "skills" / "fd-own").symlink_to(repo / "skills" / "fd-own")

    def test_help_shows_the_usage_and_runs_nothing_for_every_command(self) -> None:
        # Arrange
        runs = [[command, flag] for command in fd.COMMANDS for flag in ("--help", "-h")]

        # Act
        with mock.patch("builtins.print") as printed:
            codes = [fd.main(argv) for argv in runs]

        # Assert
        self.assertEqual(set(codes), {0})
        self.assertEqual(printed.call_count, len(runs))
        for name in ("migrate", "resync", "sync", "adopt", "changes", "drift"):
            getattr(fd, name).assert_not_called()

    def test_an_unknown_option_or_argument_is_refused_before_anything_runs(self) -> None:
        # Arrange
        runs = [["migrate", "--hlep"], ["start", "--dryrun"], ["status", "extra"],
                ["sync", "--no-pull"], ["changes", "--all"], ["reconcile", "-x"], ["nope"]]

        # Act
        with mock.patch("builtins.print"):
            codes = [fd.main(argv) for argv in runs]

        # Assert
        self.assertEqual(set(codes), {2})
        for name in ("migrate", "resync", "sync", "drift", "changes"):
            getattr(fd, name).assert_not_called()

    def test_a_checkout_the_skills_dont_come_from_changes_nothing_on_the_machine(self) -> None:
        # Arrange
        self.install_from(self.other)

        # Act
        with mock.patch("builtins.print") as printed:
            refused = [fd.main([command]) for command in ("migrate", "sync", "start", "done")]
            checked = fd.main(["migrate", "--check"])

        # Assert
        self.assertEqual((refused, checked), ([1, 1, 1, 1], 0))
        self.assertIn(str(self.other.resolve()), printed.call_args_list[0].args[0])
        fd.resync.assert_not_called()
        fd.sync.assert_not_called()

    def test_no_command_but_control_loads_flight_control_until_the_user_picks_it(self) -> None:
        # Arrange: a terminal, so `start` asks, and 0 opens nothing.
        self.install_from(self.public)
        runs = [[command] for command in fd.COMMANDS if command not in ("control", "adopt")] + [["adopt", "a"]]

        # Act
        with WITHOUT_FLIGHT_CONTROL, mock.patch("builtins.print"), \
                mock.patch("builtins.input", return_value="0") as asked, \
                mock.patch.object(fd.termios, "tcflush"), \
                mock.patch.multiple(fd.sys, stdin=mock.Mock(), stdout=mock.Mock()), \
                mock.patch.object(fd, "ledgers") as ledgers:
            ledgers.return_value.main.return_value = 0
            ledgers.return_value.tasks.return_value = ([], [])
            codes = [fd.main(argv) for argv in runs]
            with self.assertRaises(ImportError):
                fd.main(["control"])

        # Assert
        self.assertEqual(set(codes), {0})
        asked.assert_called_once()

    def test_only_a_start_that_changes_the_machine_ends_by_opening_something(self) -> None:
        # Arrange
        self.install_from(self.public)
        runs = [["start", "--no-pull"], ["start", "--no-pull", "--ask"], ["start", "--no-pull", "--dry-run"],
                ["reconcile"]]

        # Act
        with mock.patch.object(fd, "where_next", return_value=("codex", True)) as asked, \
                mock.patch.object(fd, "open_sessions") as opened, mock.patch("builtins.print"):
            for argv in runs:
                fd.main(argv)

        # Assert
        self.assertEqual([call.args for call in asked.call_args_list], [(False,), (True,)])
        self.assertEqual(opened.call_args_list, [mock.call("codex", offer=True)] * 2)

    def test_an_answer_start_remembered_opens_without_offering_another_harnesss_sessions(self) -> None:
        # Arrange
        self.install_from(self.public)

        # Act
        with mock.patch.object(fd, "where_next", return_value=("codex", False)), mock.patch.object(fd, "resume"), \
                mock.patch.object(fd, "sessions_behind", return_value=[]), mock.patch.object(fd, "first_run_steps"), \
                mock.patch.object(fd, "open_sessions") as opened, mock.patch("builtins.print"):
            fd.main(["start", "--no-pull"])

        # Assert
        opened.assert_called_once_with("codex", offer=False)

    def test_a_new_version_a_pull_brought_is_told_whether_something_was_said_before(self) -> None:
        self.install_from(self.public)
        for needs_you, told in (([], None), (["nothing was merged"], "1")):
            with self.subTest(told=told):
                # Arrange
                command = self.public / "bin" / "flight-deck"

                def pull(repo, name, dry, report):
                    command.write_text(f"{told} {name}", encoding="utf-8")
                    report.needs_you += needs_you

                # Act
                with mock.patch.object(fd, "pull", pull), mock.patch.object(fd, "pull_state"), \
                        mock.patch.object(fd.os, "execv", side_effect=SystemExit) as became, \
                        mock.patch.dict(os.environ), mock.patch("builtins.print"):
                    self.assertRaises(SystemExit, fd.main, ["start", "--ask"])
                    found = os.environ.get(fd.UNREAD)

                # Assert
                self.assertEqual(found, told)
                self.assertEqual(sorted(became.call_args.args[1][-3:]), ["--ask", "--no-pull", "start"])

    def test_start_says_whether_it_left_the_user_something_to_do(self) -> None:
        # Arrange
        self.install_from(self.public)
        yours, air_boss = (fd.Todo("2027-01-01-0000.1", "A change", "Do it", yours=yours)
                           for yours in (True, False))

        def saying(*needs_you: str, next_steps: tuple = (), suggestions: tuple = ()):
            def resume(dry, report, start):
                report.needs_you += needs_you
                report.next_steps += next_steps
                report.suggestions += suggestions
            return resume

        cases = {"nothing": ([], saying(), {}, False),
                 "a suggestion": ([], saying(suggestions=("optional: a companion",)), {}, False),
                 "a step for the Air Boss": ([air_boss], saying(), {}, False),
                 "a step for them": ([yours], saying(), {}, True),
                 "something it needs": ([], saying("sign in"), {}, True),
                 "a next step": ([], saying(next_steps=("move a file",)), {}, True),
                 "something said before it carried on": ([], saying(), {fd.UNREAD: "1"}, True)}
        for name, (left, resume, env, expected) in cases.items():
            with self.subTest(name), mock.patch.object(fd, "open_todos", return_value=left), \
                    mock.patch.object(fd, "resume", resume), mock.patch.dict(os.environ, env), \
                    mock.patch.object(fd, "sessions_behind", return_value=[]), \
                    mock.patch.object(fd, "first_run_steps"), mock.patch("builtins.print"), \
                    mock.patch.object(fd, "where_next", return_value=("", True)) as asked:
                # Act
                fd.main(["start", "--no-pull"])

                # Assert
                self.assertEqual(asked.call_args.kwargs["unread"], expected)
                self.assertNotIn(fd.UNREAD, os.environ)

    def test_the_installed_checkout_runs_as_before(self) -> None:
        # Arrange
        self.install_from(self.public)

        # Act
        with mock.patch("builtins.print"):
            code = fd.main(["sync", "--dry-run"])

        # Assert
        self.assertEqual(code, 0)
        fd.sync.assert_called_once_with([], True, mock.ANY)

    def test_links_to_where_the_platform_sat_before_it_moved_are_this_checkouts(self) -> None:
        # Arrange
        moved = self.public / "flight-deck"
        write(moved, "bin/flight-deck", "")
        (self.public / "bin" / "flight-deck").unlink()
        self.install_from(self.public)

        # Act
        with mock.patch.object(fd, "PUBLIC", moved), mock.patch("builtins.print"):
            code = fd.main(["sync", "--dry-run"])

        # Assert
        self.assertEqual(code, 0)
        fd.sync.assert_called_once_with([], True, mock.ANY)

    def test_a_worktree_finds_the_companion_beside_its_main_checkout(self) -> None:
        # Arrange
        sh(self.public, "commit", "--quiet", "--allow-empty", "-m", "first")
        tree = self.public / ".claude" / "worktrees" / "w"
        sh(self.public, "worktree", "add", "--quiet", str(tree))
        del os.environ["DOTFILES_PRIVATE"]

        # Act
        with mock.patch.object(fd, "PUBLIC", tree):
            found = fd.private_root()

        # Assert
        self.assertEqual(found, self.public.resolve().parent / "dotfiles-private")


class WhereNextTest(unittest.TestCase):
    """How `start` ends: it asks where the user wants to work, unless it remembers, and opens that."""

    HELP = {"claude": "Usage: claude agents [options]", "codex": "Usage: codex agents [OPTIONS]",
            "grok": "Open the view\n\nUsage: grok dashboard [OPTIONS]"}

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.local = Path(self.tmp.name)
        (self.local / "state").mkdir()
        mock.patch.dict(os.environ, {"AGENTS_LOCAL": str(self.local), "HOME": str(self.local)}).start()
        for folder in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "GROK_HOME"):
            os.environ.pop(folder, None)
        mock.patch.multiple(fd.sys, stdin=mock.Mock(), stdout=mock.Mock()).start()
        self.flushed = mock.patch.object(fd.termios, "tcflush").start()
        self.printed = mock.patch("builtins.print").start()
        self.installed = dict(self.HELP)
        mock.patch.object(fd.shutil, "which", lambda command: self.installed.get(command)).start()
        mock.patch.object(fd.subprocess, "run", self.help).start()
        fd.save_machine_state(self.local, {"seen_config_keys": ["a"]})

    def tearDown(self) -> None:
        mock.patch.stopall()
        self.tmp.cleanup()

    def help(self, command, **_):
        self.assertEqual(command[-1], "--help")
        return subprocess.CompletedProcess(command, 0, self.installed[command[0]], "")

    def start(self, *typed, ask: bool = False, unread: bool = False) -> str:
        """@returns what `start` opens, with these lines typed at its questions."""
        with mock.patch("builtins.input", side_effect=typed) as self.asked:
            opened, self.was_asked = fd.where_next(ask, unread)
            return opened

    def said(self) -> str:
        return "\n".join(str(call.args[0]) for call in self.printed.call_args_list if call.args)

    def remembered(self) -> Optional[str]:
        return fd.machine_state(self.local).get("start_in")

    def test_it_opens_the_one_picked_and_asks_again_next_time(self) -> None:
        # Act
        opened = [self.start(typed) for typed in ("1", "2", "3", "4", "")]

        # Assert
        self.assertEqual(opened, ["claude", "codex", "grok", fd.BOARD, ""])
        self.assertEqual(fd.machine_state(self.local), {"seen_config_keys": ["a"]})

    def test_it_lists_only_the_harnesses_installed_and_the_board(self) -> None:
        # Arrange
        del self.installed["claude"], self.installed["grok"]

        # Act
        opened = [self.start(typed) for typed in ("1", "2")]

        # Assert
        self.assertEqual(opened, ["codex", fd.BOARD])
        self.assertNotIn("claude agents", self.said())
        self.assertNotIn("grok dashboard", self.said())

    def test_a_remembered_answer_isnt_asked_for_and_says_how_to_be_asked_again(self) -> None:
        for typed, where, name in (("2r", "codex", "Codex"), ("4 R", fd.BOARD, "Flight Control")):
            with self.subTest(where):
                # Arrange
                self.start(typed, ask=True)

                # Act
                opened = self.start()

                # Assert
                self.assertEqual(opened, where)
                self.asked.assert_not_called()
                self.assertIn(f"Opening {name}, as you asked it to remember.\n"
                              "`flight-deck start --ask` asks again.", self.said())

    def test_what_was_typed_before_a_question_doesnt_answer_it(self) -> None:
        # Arrange
        order = []
        self.flushed.side_effect = lambda *_: order.append("dropped")

        def asked(_):
            order.append("asked")
            return "1r"

        # Act
        with mock.patch("builtins.input", asked):
            fd.where_next(ask=True)
            fd.where_next(ask=False, unread=True)

        # Assert
        self.assertEqual(order, ["dropped", "asked"] * 2)

    def test_opening_nothing_is_remembered_too(self) -> None:
        # Arrange
        self.start("r")

        # Act
        opened = self.start(unread=True)

        # Assert
        self.assertEqual(opened, "")
        self.asked.assert_not_called()
        self.assertEqual(self.remembered(), "harness")  # as versions before the picker wrote it

    def test_a_remembered_answer_waits_while_there_is_something_to_read(self) -> None:
        # Arrange
        self.start("1r")

        # Act
        opened = [self.start(typed, unread=True) for typed in ("", KeyboardInterrupt, EOFError)]

        # Assert
        self.assertEqual(opened, ["claude", "", ""])
        self.assertEqual(self.remembered(), "claude")

    def test_a_remembered_harness_thats_gone_is_asked_about_and_kept(self) -> None:
        for gone, why in (("uninstalled", "it isn't installed here"),
                          ("without the view", "this version of it has no view")):
            with self.subTest(gone):
                # Arrange
                self.installed = dict(self.HELP)
                self.start("3r", ask=True)
                if gone == "uninstalled":
                    del self.installed["grok"]
                else:
                    self.installed["grok"] = "Usage: grok [OPTIONS] [PROMPT]"

                # Act
                opened = self.start("")

                # Assert
                self.assertEqual(opened, "")
                self.assertIn(f"You asked it to remember Grok Build, but {why}", self.said())
                self.assertEqual(self.remembered(), "grok")

    def test_leaving_while_a_harness_is_looked_at_opens_nothing(self) -> None:
        # Arrange
        self.start("1r")

        # Act
        with mock.patch.object(fd.subprocess, "run", side_effect=KeyboardInterrupt):
            opened = [self.start(), self.start("2", ask=True)]

        # Assert
        self.assertEqual(opened, ["", ""])
        self.assertEqual(self.remembered(), "claude")

    def test_a_version_without_the_view_isnt_opened(self) -> None:
        # Arrange: it would read `agents` as a prompt
        self.installed["codex"] = "Usage: codex [OPTIONS] [PROMPT]"

        # Act
        opened = self.start("2", "2r", "1")

        # Assert
        self.assertEqual(opened, "claude")
        self.assertEqual(self.said().count("This version of Codex has no view of its sessions"), 2)
        self.assertIsNone(self.remembered())

    def test_asked_again_an_answer_not_remembered_forgets_the_old_one(self) -> None:
        # Arrange
        self.start("4r")

        # Act
        opened = self.start("1", ask=True)

        # Assert
        self.assertEqual(opened, "claude")
        self.assertEqual(fd.machine_state(self.local), {"seen_config_keys": ["a"]})

    def test_leaving_the_question_opens_nothing_and_keeps_what_it_remembers(self) -> None:
        # Arrange
        self.start("4r")

        # Act
        opened = [self.start(KeyboardInterrupt, ask=True), self.start(EOFError, ask=True)]

        # Assert
        self.assertEqual(opened, ["", ""])
        self.assertEqual(self.remembered(), fd.BOARD)

    def test_anything_else_typed_is_asked_again(self) -> None:
        # Act
        opened = self.start("yes", "5", "r1", "²", "00", "1")

        # Assert
        self.assertEqual(opened, "claude")
        self.assertEqual(self.said().count("Type a number from 1 to 4"), 5)

    def worked_in(self, **ago) -> None:
        """Give harnesses a session each, which last changed that many seconds ago, or doesn't say when;
        an error raises."""
        for harness in fd.known_harnesses():
            when = ago.get(harness.key)
            recent = mock.Mock(side_effect=when) if isinstance(when, Exception) else mock.Mock(return_value=[
                ops.Strip(harness.key, "1", "fix-login", ops.IDLE, updated=None if when == "unsaid" else time.time() - when)]
                if when else [])
            mock.patch.object(type(harness), "recent", recent).start()

    def role(self, name: str, harness: Optional[str] = None, ran: bool = True) -> None:
        """Configure the Air Boss, with notes if it ran here."""
        boss = {"name": name, **({"harness": harness} if harness else {})}
        (self.local / "config.json").write_text(json.dumps({"flight_deck": {"air_boss": boss}}))
        notes = self.local / "state" / "roles" / "flight-deck" / "air-boss" / "notes.md"
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text("x") if ran else notes.unlink(missing_ok=True)

    def test_enter_picks_the_harness_the_standing_roles_run_in_which_comes_first(self) -> None:
        # Arrange
        self.worked_in(codex=5)
        for harness, opens, name in ((None, "claude", "Claude Code"), ("grok", "grok", "Grok Build")):
            with self.subTest(opens):
                self.role("air-boss", harness)
                self.printed.reset_mock()

                # Act
                opened = [self.start(typed) for typed in ("", "1", "0")]

                # Assert
                self.assertEqual(opened, [opens, opens, ""])
                self.assertRegex(self.said(), rf"  1  {name} .*, where air-boss runs\n")
                self.assertEqual(self.said().count("where air-boss runs"), 3)
                self.assertIn("Enter for 1, or 0 for nothing", self.asked.call_args.args[0])

    def test_without_one_enter_picks_the_harness_used_last(self) -> None:
        # Arrange: the Air Boss is configured, and never ran here
        self.role("air-boss", ran=False)
        for codex in (RuntimeError("half a log"), "unsaid"):
            with self.subTest(codex):
                self.worked_in(claude=900, codex=codex, grok=60)

                # Act
                opened = [self.start(typed) for typed in ("", "2", "3", "4")]

                # Assert
                self.assertEqual(opened, ["grok", "claude", "codex", fd.BOARD])
                self.assertRegex(self.said(), r"  1  Grok Build .*, where you worked last\n")

    def test_one_that_isnt_installed_is_no_default(self) -> None:
        # Arrange
        self.role("air-boss", "grok")
        self.worked_in(grok=5)
        del self.installed["grok"]

        # Act
        opened = self.start("")

        # Assert
        self.assertEqual(opened, "")
        self.assertIn("or Enter for nothing", self.asked.call_args.args[0])

    def test_one_whose_version_has_no_view_is_no_default_either(self) -> None:
        # Arrange: the roles' harness and the one used last are both too old
        self.role("air-boss", "grok")
        self.worked_in(grok=5, codex=60, claude=900)
        self.installed.update(grok="Usage: grok [OPTIONS] [PROMPT]", codex="Usage: codex [OPTIONS] [PROMPT]")

        # Act
        opened = self.start("")

        # Assert
        self.assertEqual(opened, "claude")

    def test_enter_with_r_remembers_what_enter_picks_and_0_nothing(self) -> None:
        # Arrange
        self.worked_in(codex=5)

        # Act
        remembered = [self.start(typed, ask=True) and None or self.remembered() for typed in ("r", "0r")]

        # Assert
        self.assertEqual(remembered, ["codex", fd.NOTHING])

    def test_with_no_terminal_it_neither_asks_nor_opens_anything(self) -> None:
        # Arrange
        self.start("1r")
        fd.sys.stdin.isatty.return_value = False

        # Act
        opened = [self.start(), self.start(ask=True)]

        # Assert
        self.assertEqual(opened, ["", ""])
        self.asked.assert_not_called()

    def test_a_harness_takes_this_programs_place_and_the_board_doesnt(self) -> None:
        # Act
        with mock.patch.object(fd.os, "execvp") as became, mock.patch.object(fd, "control") as board:
            fd.open_sessions("grok")
            fd.open_sessions(fd.BOARD)

        # Assert
        became.assert_called_once_with("grok", ["grok", "dashboard"])
        board.assert_called_once_with()

    def test_only_an_answer_given_now_is_offered_another_harnesss_sessions(self) -> None:
        # Act
        asked = [self.start("1r") and self.was_asked, self.start() and self.was_asked]

        # Assert
        self.assertEqual(asked, [True, False])

    def test_carrying_a_session_on_takes_the_place_of_the_harnesss_own_view(self) -> None:
        for carried_on, opened in ((True, 0), (False, 1)):
            with self.subTest(carried_on=carried_on):
                # Arrange
                del self.installed["grok"]
                (self.local / "config.json").write_text(json.dumps(
                    {"project_roles": {"app": {"lead": {"name": "app-lead", "launch_dir": "/work"}}}}))

                # Act
                with mock.patch.object(fd.os, "execvp") as became, \
                        mock.patch.object(fd.load_beside("pick_up"), "pick_up", return_value=carried_on) as offered:
                    fd.open_sessions("codex", offer=True)

                # Assert
                into, others, _, standing = offered.call_args.args
                self.assertEqual((into.key, [harness.key for harness in others], standing),
                                 ("codex", ["claude"], {"app-lead"}))  # with no notes yet
                self.assertEqual(became.call_count, opened)
                self.installed["grok"] = self.HELP["grok"]


class AirBossHarnessTest(unittest.TestCase):
    """Where the Air Boss runs, as a move writes it to local config."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.local = Path(tmp.name)
        self.file = self.local / "config.json"

    def test_the_rest_of_the_config_stays_as_the_user_laid_it_out(self) -> None:
        for before, after in (
                ('{"flight_deck": {\n  "air_boss": {\n      "name": "b",  "owns": ["a", "é"]}}}\n',
                 '{"flight_deck": {\n  "air_boss": {\n      "harness": "grok",\n      "name": "b",  "owns": ["a", "é"]}}}\n'),
                ('{"flight_deck": {"air_boss": {"name": "b", "harness": "codex"}}, "x": {"harness": "codex"}}',
                 '{"flight_deck": {"air_boss": {"name": "b", "harness": "grok"}}, "x": {"harness": "codex"}}')):
            with self.subTest(before=before):
                # Act
                changed = fd.with_air_boss_harness(before, "grok")

                # Assert
                self.assertEqual(changed, after)

    def test_a_layout_it_cant_follow_still_gets_it_and_nothing_else_changes(self) -> None:
        # Arrange: another "air_boss" first, and an empty one
        for deck in ({"air_boss": {"name": "{b}", "harness": "codex"}}, {"air_boss": {}}):
            config = {"notes": {"air_boss": {"harness": "x"}}, "flight_deck": deck}

            # Act
            changed = json.loads(fd.with_air_boss_harness(json.dumps(config), "grok"))

            # Assert
            self.assertEqual(changed, {**config, "flight_deck": {"air_boss": {**deck["air_boss"], "harness": "grok"}}})

    def test_its_undone_unless_the_config_changed_since_and_a_linked_one_stays_linked(self) -> None:
        # Arrange
        real = self.local / "companion.json"
        real.write_text('{"flight_deck": {"air_boss": {"name": "b"}}}')
        real.chmod(0o600)
        self.file.symlink_to(real)
        before = real.read_text()

        # Act
        undo = fd.set_air_boss_harness(self.local, "grok")
        moved = real.read_text()
        undo()
        undone = real.read_text()
        undo = fd.set_air_boss_harness(self.local, "grok")
        real.write_text("{}")
        with mock.patch("builtins.print") as printed:
            undo()

        # Assert
        self.assertIn('"harness": "grok"', moved)
        self.assertEqual((undone, real.read_text()), (before, "{}"))
        self.assertIn("yourself: it changed since", printed.call_args.args[0])
        self.assertTrue(self.file.is_symlink())
        self.assertEqual(real.stat().st_mode & 0o777, 0o600)

    def test_a_config_that_cant_be_read_or_has_no_air_boss_is_an_error(self) -> None:
        for text, error in ((None, OSError), ("{", ValueError), ("{}", ValueError), ('{"flight_deck": []}', ValueError)):
            with self.subTest(text=text):
                # Arrange
                if text is not None:
                    self.file.write_text(text)

                # Act, assert
                with self.assertRaises(error):
                    fd.set_air_boss_harness(self.local, "grok")


class AnotherHarnessTest(unittest.TestCase):
    """A harness nothing here names, added as a folder in `tools/`, and what `start` does with it. It
    comes before every other one by name."""

    SESSIONS = """
import sys
from session_ops import Outcome, Sessions, Strip, IDLE
COMMAND = "ace"
class Harness(Sessions):
    harness = "Ace Code"
    folders = (".ace",)
    rules_file = ".ace/RULES.md"
    view_command = ("ace", "sessions")
    def list(self): return []
    def strips(self): return []
    def recent(self, since, live=True): yield Strip(self.key, "1", "fix-login", IDLE)
    def carry_on_command(self, name, prompt): return ["ace", prompt]
"""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(mock.patch.stopall)
        self.tools = Path(tmp.name) / "tools"
        ops = fd.tools_session_ops()
        for folder in ops.TOOLS.glob("*/sessions.py"):
            (self.tools / folder.parent.name).mkdir(parents=True)
            shutil.copy(folder, self.tools / folder.parent.name)
        (self.tools / "ace").mkdir()
        (self.tools / "ace" / "sessions.py").write_text(self.SESSIONS)
        mock.patch.object(ops, "TOOLS", self.tools).start()
        mock.patch.object(fd, "HOME", Path(tmp.name)).start()
        mock.patch.dict(os.environ, {"AGENTS_LOCAL": tmp.name}).start()
        finding("ace").start()
        self.printed = mock.patch("builtins.print").start()

    def test_its_found_installed_for_and_offered_with_no_other_change(self) -> None:
        # Arrange
        report = fd.Report()
        ran = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "Usage: ace sessions [OPTIONS]", ""))

        # Act
        with mock.patch.multiple(fd.sys, stdin=mock.Mock(), stdout=mock.Mock()), \
                mock.patch.object(fd.termios, "tcflush"), mock.patch.object(fd.subprocess, "run", ran), \
                mock.patch.object(fd, "link_self"), mock.patch("builtins.input", return_value="1"):
            fd.install(False, report)
            where = fd.where_next(ask=True)
        said = "\n".join(str(call.args[0]) for call in self.printed.call_args_list if call.args)

        # Assert
        self.assertEqual([name for name, has in fd.harnesses().items() if has], ["Ace Code"])
        self.assertIn("installed for Ace Code: nothing changed", report.done)
        self.assertEqual(where, ("ace", True))
        self.assertIn("1  Ace Code        its own sessions, with `ace sessions`", said)
        self.assertIn("Ace Code's, Claude Code's and Codex's sessions on one board", said)

    def test_its_view_opens_and_its_sessions_are_offered_elsewhere(self) -> None:
        # Arrange
        finding("ace", "codex").start()
        offered = mock.patch.object(fd.load_beside("pick_up"), "pick_up", return_value=False).start()

        # Act
        with mock.patch.object(fd.os, "execvp") as became:
            fd.open_sessions("ace")
            fd.open_sessions("codex", offer=True)

        # Assert
        self.assertEqual(became.call_args_list[0], mock.call("ace", ["ace", "sessions"]))
        self.assertEqual([harness.harness for harness in offered.call_args.args[1]], ["Ace Code"])

    def air_boss(self, harness: str) -> Path:
        """Have an Air Boss that ran in a harness, and a project's lead. @returns the config file."""
        notes = self.tools.parent / "state" / "roles" / "flight-deck" / "air-boss" / "notes.md"
        notes.parent.mkdir(parents=True)
        notes.write_text("")
        file = self.tools.parent / "config.json"
        file.write_text(json.dumps({"flight_deck": {"air_boss": {"name": "boss", "harness": harness, "launch_dir":
                                                                 str(self.tools)}},
                                    "project_roles": {"linear:p1": {"lead": {"name": "lead"}}}}))
        return file

    def test_the_air_boss_can_move_to_it_and_its_sessions_are_told_from_the_rest(self) -> None:
        # Arrange
        finding("ace", "codex").start()
        config = self.air_boss("codex")
        offered = mock.patch.object(fd.load_beside("pick_up"), "pick_up", return_value=True).start()

        # Act
        fd.open_sessions("ace", offer=True)
        choice, bosses = offered.call_args.kwargs["boss"], offered.call_args.kwargs["bosses"]
        with mock.patch.object(fd.load_beside("air_boss"), "run_in_front", side_effect=lambda *_: None) as ran:
            choice.act()

        # Assert
        self.assertEqual(offered.call_args.args[3], {"lead"})
        self.assertEqual((choice.name, choice.does, choice.first), ("boss", "Codex         moves here for good", False))
        self.assertEqual([bosses(SimpleNamespace(name=name, log=None)) for name in
                          ("boss", "boss-retired", "lead-retired", "lead", "fix-login")], [True, True, True, False, False])
        self.assertEqual(ran.call_args.args[0][0], "ace")
        self.assertEqual(json.loads(config.read_text())["flight_deck"]["air_boss"]["harness"], "codex")

    def test_one_that_runs_there_opens_for_a_remembered_answer_too_and_the_view_when_it_cant(self) -> None:
        for went, views in ((True, 0), (False, 1)):
            with self.subTest(went=went):
                # Arrange
                finding("ace").start()
                shutil.rmtree(self.tools.parent / "state", ignore_errors=True)
                self.air_boss("ace")
                module = fd.load_beside("air_boss")

                # Act
                with mock.patch.object(module.AirBoss, "open", return_value=went) as opened, \
                        mock.patch.object(fd.os, "execvp") as became:
                    fd.open_sessions("ace")

                # Assert
                opened.assert_called_once()
                self.assertEqual(became.call_count, views)

    def test_a_remembered_answer_moves_it_nowhere(self) -> None:
        # Arrange
        finding("ace", "codex").start()
        self.air_boss("codex")
        module = fd.load_beside("air_boss")

        # Act
        with mock.patch.object(module.AirBoss, "move") as moved, mock.patch.object(fd.os, "execvp") as became:
            fd.open_sessions("ace")

        # Assert
        moved.assert_not_called()
        became.assert_called_once()

    def test_the_standing_roles_stay_in_claude_code(self) -> None:
        # Arrange
        finding("ace", "claude").start()

        # Act / Assert
        self.assertEqual(ops.on_this_machine().harness, "Claude Code")

    def test_its_help_can_say_how_its_view_is_used_in_any_common_way(self) -> None:
        # Arrange
        [ace] = [harness for harness in fd.known_harnesses() if harness.key == "ace"]
        shows = {"Usage: ace sessions [OPTIONS]": True, "Usage:\n  ace sessions [flags]": True,
                 "usage: ace sessions [-h]": True, "Usage: ace [OPTIONS] [PROMPT]": False, "Usage: ace sessionsfoo": False}

        for said, has in shows.items():
            with self.subTest(said):
                # Act
                with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, said, "")):
                    found = ace.has_view()

                # Assert
                self.assertEqual(found, has)

    def test_the_installer_links_the_rules_where_it_reads_them(self) -> None:
        # Arrange: only what the installer needs of a checkout, and of what Claude Code's installer made
        home = self.tools.parent / "home"
        (self.tools / "agents").mkdir()
        script = shutil.copy(fd.PUBLIC / "tools" / "agents" / "install.sh", self.tools / "agents")
        for folder in (".claude/skills", ".codex", ".ace"):
            (home / folder).mkdir(parents=True)
        (home / ".claude" / "CLAUDE.md").write_text("the rules")

        for argv in ([], ["--uninstall"]):
            with self.subTest(argv):
                # Act
                subprocess.run(["bash", script, *argv], env={"HOME": str(home), "PATH": os.environ["PATH"]}, check=True,
                               capture_output=True)

                # Assert
                found = {each: (home / each).is_symlink() for each in (".codex/AGENTS.md", ".ace/RULES.md")}
                self.assertEqual(found, dict.fromkeys(found, not argv))


class HarnessesTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def found(self, *commands: str) -> list[str]:
        """@returns the harnesses found in this home, with these commands installed."""
        with mock.patch.object(fd, "HOME", self.home), finding(*commands):
            return [name for name, has in fd.harnesses().items() if has]

    def test_grok_build_is_found_by_its_command_or_cursors(self):
        for command in ("grok", "cursor-agent"):
            with self.subTest(command):
                # Arrange: nothing in the home folder

                # Act
                found = self.found(command)

                # Assert
                self.assertEqual(found, ["Grok Build"])

    def test_grok_build_is_found_by_its_folder_or_cursors(self):
        for folder in (".grok", ".cursor"):
            with self.subTest(folder):
                # Arrange
                (self.home / folder).mkdir()

                # Act
                found = self.found()

                # Assert
                self.assertEqual(found, ["Grok Build"])
                (self.home / folder).rmdir()


class FolderTest(unittest.TestCase):
    """The platform as a folder in a larger repo, and the command on the PATH when it moves."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        subprocess.run(["git", "init", "--quiet", str(self.repo)], check=True)
        self.public = self.repo / "flight-deck"
        write(self.public, "bin/flight-deck", "")
        write(self.public, "skills/fd-own/SKILL.md", "v1")
        write(self.repo, "zsh/zshrc", "v1")
        commit(self.repo, "first")
        self.link = self.root / ".local" / "bin" / "flight-deck"
        self.patches = [mock.patch.object(fd, "PUBLIC", self.public),
                        mock.patch.object(fd, "BIN_LINK", self.link),
                        mock.patch.dict(os.environ, {"PATH": os.pathsep.join(
                            (str(self.link.parent), os.environ.get("PATH", "")))})]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        mock.patch.stopall()
        self.tmp.cleanup()

    def test_its_edits_are_named_from_its_folder_and_the_rest_of_the_repo_is_left_out(self) -> None:
        # Arrange
        write(self.public, "skills/fd-own/SKILL.md", "v2")
        write(self.repo, "zsh/zshrc", "v2")

        # Act
        edits = fd.platform_edits()

        # Assert
        self.assertEqual(edits, ["skills/fd-own/SKILL.md"])

    def test_a_users_edits_in_and_outside_the_folder_are_each_named_with_their_restore(self) -> None:
        # Arrange
        local = self.root / "local"
        write(local, "config.json", json.dumps({"flight_deck": {"mode": "user"}}))
        write(self.public, "skills/fd-own/SKILL.md", "v2")
        write(self.repo, "zsh/zshrc", "v2")
        report = fd.Report()

        # Act
        with mock.patch.dict(os.environ, {"AGENTS_LOCAL": str(local),
                                          "DOTFILES_PRIVATE": str(self.root / "private")}):
            fd.drift(True, report, detail=True)

        # Assert
        inside, outside = report.needs_you
        self.assertIn("skills/fd-own/SKILL.md", inside)
        self.assertNotIn("zsh", inside)
        self.assertIn("zsh/zshrc", outside)
        self.assertIn(f"git -C {self.repo.resolve()} checkout", outside)  # as git names it

    def test_edits_go_upstream_only_on_a_machine_whose_mode_says_its_the_maintainers(self) -> None:
        for config, github, upstream in (({"flight_deck": {"mode": "maintainer"}}, None, True),
                                         ({}, True, True),
                                         ({}, False, False),
                                         ({"flight_deck": {"mode": "user"}}, True, False),
                                         ({}, None, False),
                                         ({"flight_deck": {"mode": ""}}, None, False)):
            with self.subTest(config=config, github=github):
                # Arrange
                local = self.root / "local"
                write(local, "config.json", json.dumps(config))
                write(self.public, "skills/fd-own/SKILL.md", "v2")
                report = fd.Report()

                # Act
                with mock.patch.dict(os.environ, {"AGENTS_LOCAL": str(local),
                                                  "DOTFILES_PRIVATE": str(self.root / "private")}), \
                        mock.patch.object(fd, "can_push", return_value=github):
                    fd.drift(True, report, detail=True)

                # Assert
                self.assertEqual("the Air Boss" in " ".join(report.done), upstream)
                self.assertEqual("refs/yours.md" in " ".join(report.needs_you), not upstream)
                self.assertEqual("`flight_deck.mode` isn't set" in " ".join(report.needs_you),
                                 github is None and not config.get("flight_deck", {}).get("mode"))

    def test_adopt_takes_a_path_as_git_status_names_it_from_the_top_of_the_repo(self) -> None:
        # Arrange
        private = self.root / "private"
        subprocess.run(["git", "init", "--quiet", str(private)], check=True)
        write(self.public, "notes.md", "mine")
        said = io.StringIO()

        # Act
        with mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(private)}), \
                contextlib.redirect_stderr(said):
            code = fd.adopt(["flight-deck/notes.md"])

        # Assert
        self.assertEqual(code, 1)
        self.assertIn("notes.md: not a taste file or part of a skill", said.getvalue())

    def test_the_folder_is_a_checkout_and_only_the_repo_is_a_repo_of_its_own(self) -> None:
        # Act
        found = (fd.is_checkout(self.public), fd.is_repo(self.public), fd.is_repo(self.repo))

        # Assert
        self.assertEqual(found, (True, False, True))

    def test_a_link_to_where_flight_deck_was_before_it_moved_is_pointed_here(self) -> None:
        # Arrange
        self.link.parent.mkdir(parents=True)
        self.link.symlink_to(self.repo / "bin" / "flight-deck")
        report = fd.Report()

        # Act
        fd.link_self(False, report)

        # Assert
        self.assertEqual((Path(os.readlink(self.link)), report.needs_you),
                         (self.public / "bin" / "flight-deck", []))

    def test_a_broken_link_is_replaced_only_when_it_was_to_a_flight_deck(self) -> None:
        cases = {self.root / "moved" / "bin" / "flight-deck": self.public / "bin" / "flight-deck",
                 self.root / "gone" / "bin" / "my-wrapper": self.root / "gone" / "bin" / "my-wrapper"}
        for broken, expected in cases.items():
            with self.subTest(broken=broken.name):
                # Arrange
                self.link.parent.mkdir(parents=True, exist_ok=True)
                self.link.unlink(missing_ok=True)
                self.link.symlink_to(broken)
                report = fd.Report()

                # Act
                fd.link_self(False, report)

                # Assert
                self.assertEqual(Path(os.readlink(self.link)), expected)

    def test_another_flight_deck_on_the_path_is_left_alone(self) -> None:
        # Arrange
        other = self.root / "other" / "bin" / "flight-deck"
        write(self.root, "other/bin/flight-deck", "")
        self.link.parent.mkdir(parents=True)
        self.link.symlink_to(other)
        report = fd.Report()

        # Act
        fd.link_self(False, report)

        # Assert
        self.assertEqual((Path(os.readlink(self.link)), len(report.needs_you)), (other, 1))


class TasksTest(unittest.TestCase):
    """The open tasks, as `flight-deck tasks` and `status` show them."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.local = Path(self.tmp.name) / "local"
        self.env = mock.patch.dict(os.environ, {"AGENTS_LOCAL": str(self.local), "AGENTS_STATE": "none"})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def test_tasks_lists_each_open_one_with_how_to_resume_it(self) -> None:
        # Arrange
        write(self.local, "state/tasks/acme-web-abc-1.json",
              json.dumps({"repo": "acme/web", "phase": "babysit", "session": None}))
        out = io.StringIO()

        # Act
        with contextlib.redirect_stdout(out):
            code = fd.main(["tasks"])

        # Assert
        self.assertEqual(code, 0)
        self.assertIn("resume: /fd-deliver acme-web-abc-1 --resume, in a checkout of acme/web",
                      out.getvalue())

    def test_status_names_the_tasks_nobody_drives_but_not_paused_ones(self) -> None:
        # Arrange
        write(self.local, "state/tasks/acme-web-abc-1.json", json.dumps({"phase": "execute"}))
        write(self.local, "state/tasks/acme-web-abc-2.json",
              json.dumps({"phase": "babysit", "paused": "release in progress"}))
        write(self.local, "state/tasks/acme-web-abc-3.json", json.dumps({"phase": "babysit", "session": {
            "id": "s1", "seen": datetime.now(timezone.utc).isoformat(timespec="seconds")}}))
        write(self.local, "state/tasks/acme-web-abc-4.json", json.dumps({"phase": "babysit", "session": {
            "id": "s2", "name": "web-abc-4", "seen": "2026-01-01T00:00:00+00:00"}}))
        write(self.local, "state/tasks/acme-web-abc-5.json", json.dumps({"phase": "gate", "session": {
            "id": "s3", "name": "web-abc-5", "machine_id": fd.ledgers().machine_id(),
            "since": "2026-01-01T00:00:00+00:00", "seen": "2026-01-01T00:00:00+00:00"}}))

        # Act
        lines = fd.undriven_tasks(paused_sessions={"web-abc-4"}, live_sessions={"web-abc-5"})

        # Assert
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("no session is working on acme-web-abc-1. "), lines[0])

    def test_a_holder_from_before_holds_counts_as_this_machines(self) -> None:
        # Arrange: a live session here of that name drives it; one elsewhere of that name doesn't
        write(self.local, "state/tasks/acme-web-abc-1.json", json.dumps({"phase": "babysit", "session": {
            "id": "s1", "name": "web-abc-1"}}))
        write(self.local, "state/tasks/acme-web-abc-2.json", json.dumps({"phase": "babysit", "session": {
            "id": "s2", "name": "web-abc-2", "machine_id": "another-machine",
            "since": "2026-01-01T00:00:00+00:00", "seen": "2026-01-01T00:00:00+00:00"}}))

        # Act
        lines = fd.undriven_tasks(paused_sessions=set(), live_sessions={"web-abc-1", "web-abc-2"})

        # Assert
        self.assertEqual(lines, ["no session is working on acme-web-abc-2. `flight-deck tasks` shows "
                                 "who had each and how to pick it up"])


class LessonsTest(unittest.TestCase):
    """Lessons sessions leave the Air Boss show in status until a round writes them in."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.local = Path(self.tmp.name)
        self.inbox = "state/roles/flight-deck/air-boss/inbox"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_lesson_notes_are_counted_and_other_inbox_notes_are_not(self) -> None:
        # Arrange
        write(self.local, f"{self.inbox}/20261212T100000Z-lesson-fd-pr-merge.md", "a lesson")
        write(self.local, f"{self.inbox}/20261212T110000Z-lesson-fd-deliver.md", "another")
        write(self.local, f"{self.inbox}/20261212T120000Z-handover.md", "not a lesson")

        # Act
        waiting = fd.lessons_waiting(self.local)

        # Assert
        self.assertEqual(waiting, ["2 lesson(s) waiting in the Air Boss's inbox: `/fd-maintain --once` "
                                   "writes them in"])

    def test_no_inbox_or_an_empty_one_is_quiet(self) -> None:
        # Arrange
        missing = fd.lessons_waiting(self.local)
        (self.local / self.inbox).mkdir(parents=True)

        # Act
        empty = fd.lessons_waiting(self.local)

        # Assert
        self.assertEqual((missing, empty), ([], []))


class SyncTest(unittest.TestCase):
    """What sync brings up to date after a push or pull, and what it names for someone else."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.public, self.private, self.local = root / "public", root / "private", root / "local"
        for repo in (self.public, self.private):
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
        write(self.public, "skills/fd-my-voice/SKILL.md", "v1")
        commit(self.public, "v1")
        self.uploaded = sh(self.public, "rev-parse", "HEAD").strip()
        write(self.local, "config.json", json.dumps({"chat_skill_uploads": {"claude.ai": {
            "uploader": "fd-claude-ai-upload",
            "skills": {"fd-my-voice": {"refresh_after_days": 7}}}}}))
        self.now = fd.datetime(2026, 12, 10, 12, 0)
        self.patches = [mock.patch.object(fd, "PUBLIC", self.public),
                        mock.patch.dict(os.environ, {"DOTFILES_PRIVATE": str(self.private)})]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def uploaded_days_ago(self, days: int) -> None:
        when = (self.now - fd.timedelta(days=days)).isoformat(timespec="seconds")
        write(self.local, "state/chat-uploads.json", json.dumps({"claude.ai": {"fd-my-voice": {
            "uploaded_at": when, "uploaded_commits": {"public": self.uploaded}}}}))

    def test_a_copy_past_its_window_and_behind_its_skill_is_named_with_its_uploader(self) -> None:
        # Arrange
        self.uploaded_days_ago(10)
        write(self.public, "skills/fd-my-voice/SKILL.md", "v2")
        commit(self.public, "v2")

        # Act
        behind = fd.uploads_behind(self.local, self.now)

        # Assert
        self.assertEqual(behind, ["claude.ai's copy of fd-my-voice, uploaded 10 days ago, is 1 "
                                  "commit(s) behind it: `/fd-claude-ai-upload` uploads a new one"])

    def test_a_copy_inside_its_window_or_still_current_is_quiet(self) -> None:
        # Arrange
        write(self.public, "README.md", "a change elsewhere")
        commit(self.public, "elsewhere")

        # Act
        self.uploaded_days_ago(10)
        current = fd.uploads_behind(self.local, self.now)
        write(self.public, "skills/fd-my-voice/SKILL.md", "v2")
        commit(self.public, "v2")
        self.uploaded_days_ago(3)
        recent = fd.uploads_behind(self.local, self.now)

        # Assert
        self.assertEqual((current, recent), ([], []))

    def test_moving_the_platform_into_a_folder_leaves_a_copy_current(self) -> None:
        # Arrange
        self.uploaded_days_ago(10)
        (self.public / "flight-deck").mkdir()
        sh(self.public, "mv", "skills", "flight-deck/")
        write(self.public, "flight-deck/bin/flight-deck", "")
        commit(self.public, "move")

        # Act
        with mock.patch.object(fd, "PUBLIC", self.public / "flight-deck"):
            moved = fd.uploads_behind(self.local, self.now)
            write(self.public, "flight-deck/skills/fd-my-voice/SKILL.md", "v2")
            commit(self.public, "v2")
            changed = fd.uploads_behind(self.local, self.now)

        # Assert
        self.assertEqual((moved, len(changed)), ([], 1))

    def test_a_file_renamed_within_the_skill_leaves_a_copy_behind(self) -> None:
        # Arrange
        self.uploaded_days_ago(10)
        write(self.public, "skills/fd-my-voice/refs/a.md", "a reference, renamed and otherwise the same\n")
        commit(self.public, "a reference")
        self.uploaded = sh(self.public, "rev-parse", "HEAD").strip()
        self.uploaded_days_ago(10)
        sh(self.public, "mv", "skills/fd-my-voice/refs/a.md", "skills/fd-my-voice/refs/b.md")
        commit(self.public, "rename it")

        # Act
        behind = fd.uploads_behind(self.local, self.now)

        # Assert
        self.assertEqual(len(behind), 1)

    def test_a_move_that_also_edits_the_skill_leaves_a_copy_behind(self) -> None:
        # Arrange
        voice = "skills/fd-my-voice/SKILL.md"
        write(self.public, voice, "".join(f"line {n}\n" for n in range(20)))
        commit(self.public, "longer")
        self.uploaded = sh(self.public, "rev-parse", "HEAD").strip()
        self.uploaded_days_ago(10)
        (self.public / "flight-deck").mkdir()
        sh(self.public, "mv", "skills", "flight-deck/")
        write(self.public, f"flight-deck/{voice}", "".join(f"line {n}\n" for n in range(21)))
        write(self.public, "flight-deck/bin/flight-deck", "")
        commit(self.public, "move and edit")

        # Act
        with mock.patch.object(fd, "PUBLIC", self.public / "flight-deck"):
            behind = fd.uploads_behind(self.local, self.now)

        # Assert
        self.assertEqual(len(behind), 1)
        self.assertIn("is 1 commit(s) behind it", behind[0])

    def test_a_changed_rules_file_stands_for_the_rules_sessions_read(self) -> None:
        # Arrange
        joined = self.local / "AGENTS.md"
        write(self.local, "AGENTS.md", "joined")
        claude = Path(self.tmp.name) / ".claude"
        claude.mkdir()
        (claude / "CLAUDE.md").symlink_to(joined)
        write(self.private, "AGENTS.yours.md", "mine")
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "air-boss\tAGENTS.md\n", "")

        report = fd.Report()

        # Act
        with mock.patch.object(fd, "CLAUDE_DIR", claude), \
                mock.patch.object(fd.shutil, "which", return_value="/usr/bin/claude"), \
                mock.patch.object(fd.subprocess, "run", side_effect=run):
            fd.stale_sessions([str(self.private / "AGENTS.yours.md")], report)

        # Assert
        self.assertEqual(calls[0][2:], [str((self.private / "AGENTS.yours.md").resolve()),
                                        str(joined.resolve())])
        self.assertEqual(report.next_steps, ["session air-boss works from an old copy of "
                                             "AGENTS.md: tell it to re-read them"])

    def test_sync_waits_for_a_pending_migration_and_installs_nothing(self) -> None:
        # Arrange
        report = fd.Report()

        # Act
        with mock.patch.object(fd, "migrate", return_value=["0001-fd-prefix"]), \
                mock.patch.object(fd, "resync") as resync:
            fd.sync([], False, report)

        # Assert
        resync.assert_not_called()
        self.assertIn("flight-deck migrate", report.needs_you[0])


if __name__ == "__main__":
    unittest.main()
