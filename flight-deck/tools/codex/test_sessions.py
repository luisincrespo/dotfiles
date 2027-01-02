#!/usr/bin/env python3
"""Tests for Codex's session operations. Run: `python3 <this file>`.

The daemon is a fake: a stand-in for the connection where the tests are about what the board
shows, and a small WebSocket server on a Unix socket where they're about the connection itself.
"""

import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))
import session_ops  # noqa: E402

codex_sessions = session_ops.load(Path(__file__).with_name("sessions.py"))


def thread(tid: str, status: dict, **extra) -> dict:
    """@returns a thread as the daemon lists it."""
    return {"id": tid, "name": None, "preview": "", "cwd": "/work/app", "ephemeral": False,
            "parentThreadId": None, "updatedAt": 1797242400, "status": status, **extra}


class FakeDaemon:
    """Stands in for a connection to the daemon: answers each method from what it holds, and
    records every call."""

    def __init__(self, threads: list[dict], loaded: list[str] = (), reads: dict = None) -> None:
        self.threads = threads
        self.loaded = list(loaded)
        self.reads = reads or {}
        self.calls: list[tuple[str, dict]] = []
        self.refuse = ""
        """A method it answers with an error."""
        self.drop = ""
        """A method it stops answering at."""
        self.dead = False
        """Whether only its socket is left."""

    def __call__(self, path: Path) -> "FakeDaemon":
        if self.dead:
            raise codex_sessions.NoDaemon("Codex's daemon didn't answer: [Errno 111] Connection refused")
        return self

    def __enter__(self) -> "FakeDaemon":
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def call(self, method: str, params: dict) -> dict:
        self.calls.append((method, params))
        if method == self.refuse:
            raise codex_sessions.Refused(f"Codex's daemon refused {method}: no")
        if method == self.drop:
            raise codex_sessions.DaemonError(f"Codex's daemon stopped answering {method}: timed out")
        return {"thread/list": {"data": self.threads}, "thread/loaded/list": {"data": self.loaded},
                "thread/read": {"thread": self.reads.get(params.get("threadId"))},
                "thread/start": {"thread": {"id": "new-thread"}}}.get(method, {})


class HarnessTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ)
        self.env.start()
        os.environ.pop("CODEX_HOME", None)
        self.socket = self.home / ".codex" / "app-server-control" / "app-server-control.sock"

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def harness(self, daemon: FakeDaemon, codex=None, running: bool = True):
        if running:
            self.socket.parent.mkdir(parents=True, exist_ok=True)
            self.socket.touch()
        harness = codex_sessions.Harness(home=self.home, connect=daemon,
                                         codex=codex or (lambda args: subprocess.CompletedProcess(args, 0, "", "")))
        harness.key = "codex"
        return harness

    def log(self, n: int, *records: dict, at: float = 1000, copied: dict = None, **header) -> str:
        """Write a session's log, last changed at a time, opening with the copied header if given.
        @returns its id."""
        id = f"01a2d28b-0000-7000-8000-{n:012}"
        own = {"type": "session_meta", "payload": {"id": id, "cwd": str(self.home), "source": "cli", **header}}
        records = (own, *records) if not copied else (copied, own, *records)
        file = self.home / ".codex" / "sessions" / "2027" / "01" / "01" / f"rollout-2027-01-01T10-00-00-{id}.jsonl"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("".join(json.dumps(record) + "\n" for record in records))
        os.utime(file, (at, at))
        return id

    @staticmethod
    def message(text: str) -> dict:
        return {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                     "content": [{"type": "input_text", "text": text}]}}

    def test_every_session_the_user_opened_can_be_carried_on_with_or_without_the_daemon(self) -> None:
        # Arrange
        asked = self.message("Fix the login")
        named = self.log(1, asked, at=5000)
        running = self.log(2, asked, at=4000)
        unnamed = self.log(3, self.message("<environment_context>x"), self.message("# AGENTS.md instructions"), asked,
                           at=3000)
        self.log(4, asked, source="exec")
        self.log(5, asked, source={"subagent": "review"})
        self.log(6)
        self.log(7, asked, at=10)
        (self.home / ".codex" / "session_index.jsonl").write_text(
            f'{{"id": "{named}", "thread_name": "old name"}}\nnot json\n{{"id": "{named}", "thread_name": "fix-login"}}\n')
        daemon = FakeDaemon([thread(running, {"type": "active", "activeFlags": []}, name="running")])

        # Act
        found, without = (list(self.harness(each).recent(100)) for each in (daemon, FakeDaemon([])))

        # Assert
        self.assertEqual([(strip.id, strip.name, strip.status, strip.updated, strip.mid_turn) for strip in found],
                         [(named, "fix-login", "unknown", 5000, False), (running, "running", "working", 4000, True),
                          (unnamed, "Fix the login", "unknown", 3000, False)])
        self.assertEqual([(strip.id, strip.status) for strip in without],
                         [(id, "unknown") for id in (named, running, unnamed)])
        self.assertEqual(found[0].log.stem[-36:], named)

    def test_the_session_used_last_is_found_without_the_daemon(self) -> None:
        # Arrange
        self.log(1, self.message("Fix it"), at=5000)
        daemon = FakeDaemon([])

        # Act
        last = self.harness(daemon).last_used(100)

        # Assert
        self.assertEqual((last, daemon.calls), (5000, []))

    def test_one_the_daemon_has_but_doesnt_run_may_be_open_without_it(self) -> None:
        # Arrange
        id = self.log(1, self.message("x" * 600_000))

        # Act
        [strip] = self.harness(FakeDaemon([thread(id, {"type": "notLoaded"}, name="fix-login")])).recent(100)

        # Assert
        self.assertEqual((strip.name, strip.status), ("fix-login", "unknown"))

    def test_a_forks_log_is_read_by_its_own_header_and_the_folder_of_its_last_turn(self) -> None:
        # Arrange
        worktree, repo = self.home / "tree", self.home / "repo"
        for folder in (worktree, repo):
            (folder / ".git").mkdir(parents=True)
        parents = {"type": "session_meta", "payload": {"id": "another", "cwd": "/elsewhere", "source": "exec"}}
        turn = {"type": "turn_context", "payload": {"cwd": str(worktree)}}
        self.log(1, self.message("Fix it"), turn, copied=parents, cwd=str(repo))

        # Act
        [strip] = self.harness(FakeDaemon([])).recent(100)

        # Assert
        self.assertEqual((strip.cwd, strip.workplace), (repo, worktree))

    def test_a_copy_that_can_only_read_writes_the_brief_and_isnt_kept(self) -> None:
        # Arrange
        id = self.log(1, self.message("Fix it"))
        harness = self.harness(FakeDaemon([]))
        [strip] = harness.recent(100)

        # Act
        command = harness.handoff_command(strip, "Write it")

        # Assert
        self.assertEqual(command, ["codex", "exec", "--skip-git-repo-check", "--sandbox", "read-only", "fork",
                                   "--ephemeral", id, "Write it"])

    def test_each_thread_shows_what_its_status_says_it_is_doing(self) -> None:
        # Arrange
        daemon = FakeDaemon([
            thread("t1", {"type": "active", "activeFlags": ["waitingOnApproval"]}, name="asks"),
            thread("t2", {"type": "active", "activeFlags": []}, name="turning"),
            thread("t3", {"type": "idle"}, name="between"),
            thread("t4", {"type": "notLoaded"}, name="finished"),
            thread("t5", {"type": "systemError"}, name="broken")])

        # Act
        found = self.harness(daemon).strips()

        # Assert
        self.assertEqual([(s.harness, s.name, s.status, s.asks) for s in found],
                         [("codex", "asks", "needs you", "waiting for an approval"),
                          ("codex", "turning", "working", ""),
                          ("codex", "between", "idle", ""),
                          ("codex", "finished", "done", ""),
                          ("codex", "broken", "needs you", "stopped on an error")])
        self.assertEqual((found[0].cwd, found[0].updated), (Path("/work/app"), 1797242400))

    def test_a_thread_in_memory_without_a_turn_yet_is_read_and_shown(self) -> None:
        # Arrange
        fresh = thread("t9", {"type": "idle"}, name="fresh")
        daemon = FakeDaemon([thread("t1", {"type": "idle"})], loaded=["t1", "t9"], reads={"t9": fresh})

        # Act
        found = self.harness(daemon).strips()

        # Assert
        self.assertEqual([s.id for s in found], ["t1", "t9"])
        self.assertIn(("thread/read", {"threadId": "t9"}), daemon.calls)
        self.assertNotIn(("thread/read", {"threadId": "t1"}), daemon.calls)

    def test_an_unnamed_thread_goes_by_its_first_message(self) -> None:
        # Arrange
        daemon = FakeDaemon([thread("0123456789", {"type": "idle"}, preview="fix the\nretry"),
                             thread("abcdef0123", {"type": "idle"})])

        # Act
        found = self.harness(daemon).strips()

        # Assert
        self.assertEqual([(s.name, s.asks) for s in found],
                         [("fix the retry", "fix the retry"), ("abcdef01", "")])

    def test_subagents_and_threads_never_saved_are_left_out(self) -> None:
        # Arrange
        daemon = FakeDaemon([thread("t1", {"type": "idle"}),
                             thread("t2", {"type": "idle"}, parentThreadId="t1"),
                             thread("t3", {"type": "idle"}, ephemeral=True)])

        # Act
        found = self.harness(daemon).strips()

        # Assert
        self.assertEqual([s.id for s in found], ["t1"])

    def test_without_a_daemon_nothing_runs_and_nothing_is_asked(self) -> None:
        # Arrange
        daemon = FakeDaemon([thread("t1", {"type": "idle"})])

        # Act
        found = self.harness(daemon, running=False).strips()

        # Assert
        self.assertEqual((found, daemon.calls), ([], []))

    def test_a_daemon_that_fails_says_why_rather_than_showing_nothing(self) -> None:
        # Arrange
        daemon = FakeDaemon([])
        daemon.refuse = "thread/list"

        # Act / Assert
        with self.assertRaisesRegex(RuntimeError, "refused thread/list"):
            self.harness(daemon).strips()

    def test_a_start_names_the_thread_then_sends_its_first_message(self) -> None:
        # Arrange
        daemon = FakeDaemon([])
        folder = self.home / "app"
        folder.mkdir()

        # Act
        outcome = self.harness(daemon).start("app-fix-retry", folder, "$fd-deliver fix the retry")

        # Assert
        self.assertEqual((outcome.done, outcome.job), (True, "new-thread"))
        self.assertEqual(daemon.calls, [
            ("thread/start", {"cwd": str(folder)}),
            ("thread/name/set", {"threadId": "new-thread", "name": "app-fix-retry"}),
            ("turn/start", {"threadId": "new-thread",
                            "input": [{"type": "text", "text": "$fd-deliver fix the retry"}]})])

    def test_a_start_with_no_daemon_starts_it_first(self) -> None:
        # Arrange
        daemon = FakeDaemon([])
        ran = []

        def codex(args):
            ran.append(args)
            self.socket.parent.mkdir(parents=True, exist_ok=True)
            self.socket.touch()
            return subprocess.CompletedProcess(args, 0, "", "")

        # Act
        outcome = self.harness(daemon, codex=codex, running=False).start("x", self.home, "hi")

        # Assert
        self.assertTrue(outcome.done)
        self.assertEqual(ran, [["app-server", "daemon", "start"]])

    def test_a_daemon_that_left_its_socket_behind_is_none_to_list_and_is_started_again_to_start(self) -> None:
        # Arrange
        daemon = FakeDaemon([])
        daemon.dead = True
        ran = []

        def codex(args):
            ran.append(args)
            daemon.dead = False
            return subprocess.CompletedProcess(args, 0, "", "")
        harness = self.harness(daemon, codex=codex)

        # Act
        listed = harness.strips()
        outcome = harness.start("x", self.home, "hi")

        # Assert
        self.assertEqual((listed, outcome.done, ran), ([], True, [["app-server", "daemon", "start"]]))

    def test_a_daemon_that_wont_come_back_is_started_once_and_says_why(self) -> None:
        # Arrange
        daemon = FakeDaemon([])
        daemon.dead = True
        ran = []

        # Act
        outcome = self.harness(daemon, codex=lambda args: ran.append(args) or subprocess.CompletedProcess(
            args, 0, "", "")).start("x", self.home, "hi")

        # Assert
        self.assertEqual((outcome.done, len(ran)), (False, 1))
        self.assertIn("Connection refused", outcome.says)

    def test_a_loaded_thread_that_cant_be_read_leaves_the_rest_on_the_board(self) -> None:
        # Arrange
        daemon = FakeDaemon([thread("t1", {"type": "idle"})], loaded=["t9"])
        daemon.refuse = "thread/read"

        # Act
        found = self.harness(daemon).strips()

        # Assert
        self.assertEqual([s.id for s in found], ["t1"])

    def test_a_start_whose_message_is_refused_leaves_no_empty_thread(self) -> None:
        # Arrange
        daemon = FakeDaemon([])
        daemon.refuse = "turn/start"

        # Act
        outcome = self.harness(daemon).start("x", self.home, "hi")

        # Assert
        self.assertEqual((outcome.done, outcome.says),
                         (False, f"couldn't start x in {self.home}: Codex's daemon refused turn/start: no"))
        self.assertEqual(daemon.calls[-1], ("thread/archive", {"threadId": "new-thread"}))

    def test_a_start_whose_message_isnt_confirmed_counts_as_started_and_says_so(self) -> None:
        # Arrange
        daemon = FakeDaemon([])
        daemon.drop = "turn/start"

        # Act
        outcome = self.harness(daemon).start("x", self.home, "hi")

        # Assert
        self.assertEqual((outcome.done, outcome.job), (True, "new-thread"))
        self.assertIn("Codex didn't confirm its first message", outcome.says)
        self.assertNotIn("thread/archive", [method for method, _ in daemon.calls])

    def test_a_session_is_renamed_through_the_daemon(self) -> None:
        # Arrange
        daemon = FakeDaemon([])
        session = session_ops.Session("air-boss", "t1", "t1", self.home, running=True, busy=False, pinned=False)

        # Act
        renamed = self.harness(daemon).rename(session, "air-boss-retired")
        daemon.drop = "thread/name/set"
        failed = self.harness(daemon).rename(session, "air-boss")

        # Assert
        self.assertEqual(daemon.calls[0], ("thread/name/set", {"threadId": "t1", "name": "air-boss-retired"}))
        self.assertEqual((renamed.done, failed.done), (True, False))
        self.assertIn("couldn't rename air-boss (t1)", failed.says)

    def test_a_start_cut_off_before_its_message_failed_and_names_what_it_left(self) -> None:
        # Arrange
        daemon = FakeDaemon([])
        daemon.drop = "thread/name/set"

        # Act
        outcome = self.harness(daemon).start("x", self.home, "hi")

        # Assert
        self.assertFalse(outcome.done)
        self.assertIn("an empty session is left behind, new-thread", outcome.says)

    def test_a_start_in_a_missing_folder_is_refused_before_anything_starts(self) -> None:
        # Arrange
        daemon = FakeDaemon([])

        # Act
        outcome = self.harness(daemon).start("x", self.home / "gone", "hi")

        # Assert
        self.assertFalse(outcome.done)
        self.assertIn("isn't there", outcome.says)
        self.assertEqual(daemon.calls, [])

    def test_a_thread_opens_with_codex_resume(self) -> None:
        # Arrange
        harness = self.harness(FakeDaemon([thread("t1", {"type": "idle"})]))

        # Act
        command = harness.open_command(harness.strips()[0])

        # Assert
        self.assertEqual(command, ["codex", "resume", "t1"])

    def test_codex_lists_nothing_for_catch_up(self) -> None:
        # Arrange
        harness = self.harness(FakeDaemon([thread("t1", {"type": "idle"})]))

        # Act
        found = harness.list()

        # Assert
        self.assertIsNone(found)


class FakeServer:
    """A WebSocket server on a Unix socket that answers JSON-RPC like the daemon: each request's
    result is its method and params, sent after a notification, a ping, and in two fragments."""

    def __init__(self, path: Path) -> None:
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(path))
        self.listener.listen(1)
        self.pongs = 0
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self) -> None:
        conn, _ = self.listener.accept()
        with conn:
            data = b""
            while b"\r\n\r\n" not in data:
                data += conn.recv(4096)
            conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                         b"Connection: Upgrade\r\n\r\n")
            data = data.partition(b"\r\n\r\n")[2]
            while True:
                try:
                    opcode, payload, data = self.read(conn, data)
                except ConnectionError:
                    return
                if opcode == 0xA:
                    self.pongs += 1
                    continue
                message = json.loads(payload)
                if "id" not in message:
                    continue
                conn.sendall(self.frame(0x1, json.dumps({"method": "note", "params": {}}).encode()))
                conn.sendall(self.frame(0x9, b"hi"))
                reply = json.dumps({"id": message["id"], "result": {
                    "method": message["method"], "params": message["params"]}}).encode()
                half = len(reply) // 2
                conn.sendall(self.frame(0x1, reply[:half], final=False) + self.frame(0x0, reply[half:]))

    @staticmethod
    def frame(opcode: int, data: bytes, final: bool = True) -> bytes:
        size = len(data)
        length = bytes([size]) if size < 126 else bytes([126]) + struct.pack(">H", size)
        return bytes([(0x80 if final else 0) | opcode]) + length + data

    @staticmethod
    def read(conn: socket.socket, data: bytes) -> tuple[int, bytes, bytes]:
        def take(count: int) -> bytes:
            nonlocal data
            while len(data) < count:
                more = conn.recv(65536)
                if not more:
                    raise ConnectionError
                data += more
            taken, data = data[:count], data[count:]
            return taken

        first, second = take(2)
        size = second & 0x7F
        if size == 126:
            size = struct.unpack(">H", take(2))[0]
        elif size == 127:
            size = struct.unpack(">Q", take(8))[0]
        mask = take(4)
        payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(take(size)))
        return first & 0x0F, payload, data


class DaemonTest(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "control.sock"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_a_request_gets_its_own_answer_past_notifications_pings_and_fragments(self) -> None:
        # Arrange
        server = FakeServer(self.path)

        # Act
        with codex_sessions.Daemon(self.path, timeout=5) as daemon:
            result = daemon.call("thread/list", {"limit": 3, "note": "é" * 200})

        # Assert
        self.assertEqual(result, {"method": "thread/list", "params": {"limit": 3, "note": "é" * 200}})
        server.thread.join(timeout=5)
        server.listener.close()
        self.assertEqual(server.pongs, 2)

    def test_no_daemon_on_the_socket_says_it_didnt_answer(self) -> None:
        # Arrange
        self.path.touch()

        # Act / Assert
        with self.assertRaisesRegex(codex_sessions.NoDaemon, "didn't answer"):
            with codex_sessions.Daemon(self.path, timeout=5):
                pass


if __name__ == "__main__":
    unittest.main()
