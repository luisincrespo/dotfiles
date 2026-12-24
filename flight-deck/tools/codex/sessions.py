"""Codex's session operations, for Flight Control: list, open and start.

Codex runs its sessions ("threads") in a local daemon, which outlives the terminal that started
one: `codex app-server daemon start` starts it, and the terminal interface joins it unless told
`--no-daemon`. The daemon answers JSON-RPC over a WebSocket on a Unix socket,
`$CODEX_HOME/app-server-control/app-server-control.sock` (`CODEX_HOME` is `~/.codex` unless set):
`thread/list` has the threads with turns, `thread/loaded/list` the ones in memory, `thread/read`
one of them, and `thread/start`, `thread/name/set` and `turn/start` start one. A thread's `status`
is `notLoaded`, `idle`, `systemError`, or `active` with flags for what it waits on. `codex resume
<id>` opens one in the terminal. Seen on 0.177.4.

It implements no `list`, so `catch-up` and `status`, which list through `on_this_machine`, do
nothing with Codex sessions, as before.
"""

import base64
import json
import os
import socket
import struct
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

_TOOLS = Path(__file__).resolve().parent.parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))
from session_ops import DONE, IDLE, NEEDS_YOU, WORKING, Outcome, Sessions, Strip  # noqa: E402

COMMAND = "codex"
"""The command that says Codex is installed."""

LISTED = 50
"""How many of the most recently updated threads a listing reads."""

WAITS_ON = {"waitingOnApproval": "waiting for an approval", "waitingOnUserInput": "waiting for an answer"}
"""What an active thread's flags say it waits on the user for."""


class DaemonError(RuntimeError):
    """The daemon didn't answer, or answered with an error."""


class NoDaemon(DaemonError):
    """No daemon listens on the socket: one that crashed, or a restart, leaves it behind."""


class Refused(DaemonError):
    """The daemon answered a request with an error."""


class Daemon:
    """A JSON-RPC connection to Codex's daemon, over a WebSocket on its Unix socket."""

    def __init__(self, path: Path, timeout: float = 10) -> None:
        self.path = path
        self.timeout = timeout
        self.sock: Optional[socket.socket] = None
        self.buffer = b""
        self.next_id = 0

    def __enter__(self) -> "Daemon":
        try:
            self.sock = socket.socket(socket.AF_UNIX)
            self.sock.settimeout(self.timeout)
            self.sock.connect(str(self.path))
            key = base64.b64encode(os.urandom(16)).decode()
            self.sock.sendall((f"GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
                               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                               f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
            while b"\r\n\r\n" not in self.buffer:
                self.buffer += self.receive()
            head, _, self.buffer = self.buffer.partition(b"\r\n\r\n")
        except OSError as error:
            self.close()
            kind = NoDaemon if isinstance(error, (ConnectionRefusedError, FileNotFoundError)) else DaemonError
            raise kind(f"Codex's daemon didn't answer: {error}") from error
        if b" 101 " not in head.split(b"\r\n")[0]:
            self.close()
            raise DaemonError("Codex's daemon refused the connection")
        try:
            self.call("initialize", {"clientInfo": {"name": "flight-deck", "version": "0"}})
            self.send({"jsonrpc": "2.0", "method": "initialized"})
        except DaemonError:
            self.close()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        if self.sock:
            self.sock.close()
            self.sock = None

    def call(self, method: str, params: dict) -> dict:
        """@returns the result of a request; notifications that come first are skipped.

        @raises Refused: when it answers with an error.
        @raises DaemonError: when it doesn't answer.
        """
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        try:
            while True:
                message = json.loads(self.frame())
                if message.get("id") != self.next_id or "method" in message:
                    continue
                if "error" in message:
                    raise Refused(f"Codex's daemon refused {method}: "
                                  f"{(message['error'] or {}).get('message', message['error'])}")
                return message.get("result") or {}
        except (OSError, ValueError) as error:
            raise DaemonError(f"Codex's daemon stopped answering {method}: {error}") from error

    def send(self, message: dict) -> None:
        data = json.dumps(message).encode()
        mask = os.urandom(4)
        size = len(data)
        if size < 126:
            length = bytes([0x80 | size])
        elif size < 1 << 16:
            length = bytes([0x80 | 126]) + struct.pack(">H", size)
        else:
            length = bytes([0x80 | 127]) + struct.pack(">Q", size)
        masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))
        try:
            self.sock.sendall(bytes([0x81]) + length + mask + masked)
        except OSError as error:
            raise DaemonError(f"Codex's daemon stopped answering: {error}") from error

    def frame(self) -> bytes:
        """@returns the next text message, answering pings and joining fragments on the way."""
        message = b""
        while True:
            first, second = self.take(2)
            size = second & 0x7F
            if size == 126:
                size = struct.unpack(">H", self.take(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self.take(8))[0]
            mask = self.take(4) if second & 0x80 else b""
            data = self.take(size)
            if mask:
                data = bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))
            opcode = first & 0x0F
            if opcode == 0x8:
                raise OSError("it closed the connection")
            if opcode == 0x9:
                self.sock.sendall(bytes([0x8A, 0x80 | len(data)]) + b"\0\0\0\0" + data)
                continue
            if opcode in (0x0, 0x1, 0x2):
                message += data
                if first & 0x80:
                    return message

    def take(self, count: int) -> bytes:
        while len(self.buffer) < count:
            self.buffer += self.receive()
        taken, self.buffer = self.buffer[:count], self.buffer[count:]
        return taken

    def receive(self) -> bytes:
        data = self.sock.recv(65536)
        if not data:
            raise OSError("it closed the connection")
        return data


Connect = Callable[[Path], Daemon]
"""Opens a connection to the daemon listening on the socket: `Daemon` outside tests."""

Runner = Callable[[list[str]], subprocess.CompletedProcess]
"""Runs `codex` with the arguments."""


def run_codex(args: list[str]) -> subprocess.CompletedProcess:
    """Run the `codex` command: the `Runner` outside tests."""
    return subprocess.run(["codex", *args], capture_output=True, text=True, timeout=60)


class Harness(Sessions):
    """Codex's sessions, in its local daemon."""

    harness = "Codex"

    def __init__(self, home: Optional[Path] = None, connect: Connect = Daemon,
                 codex: Runner = run_codex) -> None:
        self.home = Path(os.environ.get("CODEX_HOME") or (home or Path.home()) / ".codex")
        self.socket = self.home / "app-server-control" / "app-server-control.sock"
        self.connect = connect
        self.codex = codex

    def strips(self) -> Optional[list[Strip]]:
        if not self.socket.exists():
            return []  # no daemon, so no session runs; the finished ones wait for it to start
        try:
            with self.connect(self.socket) as daemon:
                threads = {thread["id"]: thread for thread in daemon.call(
                    "thread/list", {"limit": LISTED, "sortKey": "updated_at"}).get("data") or []}
                for loaded in daemon.call("thread/loaded/list", {}).get("data") or []:
                    if loaded not in threads:
                        try:
                            threads[loaded] = daemon.call("thread/read", {"threadId": loaded}).get("thread") or {}
                        except Refused:
                            pass  # it closed since it was listed: the rest still show
        except NoDaemon:
            return []
        except DaemonError as error:
            raise RuntimeError(str(error)) from error
        return [self.strip(thread) for thread in threads.values()
                if thread.get("id") and not thread.get("parentThreadId") and not thread.get("ephemeral")]

    def strip(self, thread: dict) -> Strip:
        """@returns how the board shows a thread."""
        status = thread.get("status") or {}
        waits = [WAITS_ON[flag] for flag in status.get("activeFlags") or [] if flag in WAITS_ON]
        kind = status.get("type")
        if kind == "active":
            shown, asks = (NEEDS_YOU, " and ".join(waits)) if waits else (WORKING, "")
        elif kind == "systemError":
            shown, asks = NEEDS_YOU, "stopped on an error"
        elif kind == "idle":
            shown, asks = IDLE, ""
        else:
            shown, asks = DONE, ""
        preview = " ".join(str(thread.get("preview") or "").split())
        return Strip(self.key, thread["id"], thread.get("name") or preview[:40] or thread["id"][:8],
                     shown, cwd=Path(thread["cwd"]) if thread.get("cwd") else None,
                     asks=asks or preview, updated=thread.get("updatedAt"), mid_turn=kind == "active")

    def open_command(self, strip: Strip) -> Optional[list[str]]:
        return ["codex", "resume", strip.id]

    def start(self, name: str, folder: Path, prompt: str, dry: bool = False) -> Outcome:
        if not folder.is_dir():
            return Outcome(False, f"can't start {name} in {folder}: the folder isn't there")
        if dry:
            return Outcome(True, f"would start {name} in {folder}")
        why: object = ""
        for again in (False, True):
            if again or not self.socket.exists():
                run = self.codex(["app-server", "daemon", "start"])
                if run.returncode != 0:
                    return Outcome(False, f"couldn't start Codex's daemon: {said(run)}")
            try:
                return self.start_thread(name, folder, prompt)
            except NoDaemon as error:
                why = error  # only its socket is left: start one, and try again
            except DaemonError as error:
                why = error
                break
        return Outcome(False, f"couldn't start {name} in {folder}: {why}")

    def start_thread(self, name: str, folder: Path, prompt: str) -> Outcome:
        """Start a thread, and leave none behind that never got its first message.

        @raises DaemonError: when the daemon fails before there's a thread.
        """
        with self.connect(self.socket) as daemon:
            thread = daemon.call("thread/start", {"cwd": str(folder)}).get("thread") or {}
            job = thread.get("id") or ""
            if not job:
                return Outcome(False, f"couldn't start {name}: Codex gave the session no id")
            sent = False
            try:
                daemon.call("thread/name/set", {"threadId": job, "name": name})
                sent = True
                daemon.call("turn/start", {"threadId": job, "input": [{"type": "text", "text": prompt}]})
            except Refused as error:
                left = ""
                try:
                    daemon.call("thread/archive", {"threadId": job})
                except DaemonError:
                    left = f"; an empty session is left behind, {job}"
                return Outcome(False, f"couldn't start {name} in {folder}: {error}{left}")
            except DaemonError as error:
                if not sent:
                    return Outcome(False, f"couldn't start {name} in {folder}: {error}; an empty session is left "
                                          f"behind, {job}")
                # It may have the message, so trying again could start a second one.
                return Outcome(True, f"started {name} ({job}) in {folder}, but Codex didn't confirm its first "
                                     "message: open it to check", job)
        return Outcome(True, f"started {name} ({job}) in {folder}", job)


def said(run: subprocess.CompletedProcess) -> str:
    """@returns the last line a command printed, which says how it went."""
    lines = (run.stdout + "\n" + run.stderr).strip().splitlines()
    return lines[-1].strip() if lines else f"exit code {run.returncode}"
