"""Running a session's command in this terminal, in front of the user, and coming back to the board."""

import fcntl
import os
import pty
import re
import select
import signal
import subprocess
import sys
import termios
import time
import tty
from pathlib import Path
from typing import Callable, Optional

LEAVE_WAIT = 3
"""How long, in seconds, a session's command gets to end after Ctrl+Z, before it's killed."""

SHOWN = 8192
"""How much of what a watched command showed last, in characters, its watcher reads."""

_SGR = re.compile(r"\x1b\[[0-9;:]*m")
"""A change of colour or weight, which can fall inside a word."""

LEAVE = re.compile(rb"\x1a|\x1b\[122;5(?::\d+)?u")
"""Ctrl+Z, as a terminal sends it: a byte of its own, or the sequence a terminal sends when the
command has asked it to tell keys apart."""

_CONTROL = re.compile(r"\x1b\[[0-9;:?<=>]*[ -/]*[@-~]|\x1b\]8;[^;\x07\x1b]*;|\x1b\\|\x07|\x1b[@-Z^_]")
"""Any other control sequence: a cursor move, which stands between words, and a hyperlink's
markers, around the address it keeps."""


def run_in_front(command: list[str], cwd: Optional[Path], name: str) -> str:
    """Run a session's command in this terminal as a shell runs a job: in a process group of its
    own, which the terminal's keys go to, Ctrl+C and Ctrl+Z included. Ctrl+Z ends the command and
    comes back here; that only leaves the session, which keeps running.

    @returns what to tell the user; "" when the command ended cleanly.
    """
    tty_fd = sys.stdin.fileno()
    group = {"process_group": 0} if sys.version_info >= (3, 11) else {"preexec_fn": os.setpgrp}
    child = subprocess.Popen(command, cwd=cwd, **group)
    give_terminal(tty_fd, child.pid)
    try:
        while True:
            _, status = os.waitpid(child.pid, os.WUNTRACED)
            if not os.WIFSTOPPED(status):
                child.returncode = os.waitstatus_to_exitcode(status)
                return ended(command, child.returncode)
            if os.WSTOPSIG(status) in (signal.SIGTTIN, signal.SIGTTOU):
                give_terminal(tty_fd, child.pid)  # it reached for the terminal before it had it
                os.killpg(child.pid, signal.SIGCONT)
                continue
            give_terminal(tty_fd, os.getpgrp())
            child.returncode = end(child.pid)
            return f"left {name}, which keeps running"
    finally:
        give_terminal(tty_fd, os.getpgrp())


def run_watching(command: list[str], cwd: Optional[Path], name: str, find: Callable[[str], str],
                 keys: Optional[int] = None, out: Optional[int] = None) -> "tuple[str, str]":
    """Run a session's command in front of the user, as `run_in_front` does, but on a terminal of
    its own that this one relays, so the board sees what it shows: `find` reads the last of it,
    without its colours and cursor moves, each time more comes. Ctrl+Z ends the command and comes
    back here: the relay catches it, since a command on a terminal of its own can't be stopped.

    @param keys: where the user's keys come from; standard input when None.
    @param out: where what it shows goes; standard output when None.
    @returns what to tell the user, as `run_in_front` does, and the last thing `find` found in what
        it showed; "" when it found nothing.
    """
    keys = sys.stdin.fileno() if keys is None else keys
    out = sys.stdout.fileno() if out is None else out
    pid, screen = pty.fork()
    if pid == 0:  # the command, on the new terminal
        try:
            if cwd:
                os.chdir(cwd)
            os.execvp(command[0], command)
        except OSError as error:
            os.write(2, f"couldn't run {command[0]}: {error}\n".encode())
        os._exit(127)
    interactive = os.isatty(keys)
    saved = termios.tcgetattr(keys) if interactive else None
    resized = signal.getsignal(signal.SIGWINCH)
    if interactive:
        copy_size(keys, screen)
        signal.signal(signal.SIGWINCH, lambda *_: copy_size(keys, screen))
        tty.setraw(keys)
    shown, found = "", ""
    reading = [screen, keys]
    try:
        while True:
            done, status = os.waitpid(pid, os.WNOHANG | os.WUNTRACED)
            if done and os.WIFSTOPPED(status):
                end(pid)
                return f"left {name}", found
            if done:
                shown, found = relay_rest(screen, out, shown, found, find)
                return ended(command, os.waitstatus_to_exitcode(status)), found
            try:
                ready, _, _ = select.select(reading, [], [], 0.1)
            except InterruptedError:
                continue  # a resize: the handler has passed it on
            if screen in ready:
                data = read(screen)
                if data is None:
                    reading.remove(screen)  # it closed its terminal; its exit comes next
                    continue
                os.write(out, data)
                shown, found = watch(shown, data, found, find)
            if keys in ready:
                data = os.read(keys, 1024)
                if LEAVE.search(data):
                    end(pid)
                    return f"left {name}", found
                if data:
                    os.write(screen, data)
                else:
                    reading.remove(keys)
    finally:
        if interactive:
            termios.tcsetattr(keys, termios.TCSAFLUSH, saved)
            signal.signal(signal.SIGWINCH, resized)
        os.close(screen)


def relay_rest(screen: int, out: int, shown: str, found: str,
               find: Callable[[str], str]) -> "tuple[str, str]":
    """Show and watch what an ended command left on its terminal."""
    while select.select([screen], [], [], 0)[0]:
        data = read(screen)
        if not data:
            break
        os.write(out, data)
        shown, found = watch(shown, data, found, find)
    return shown, found


def read(screen: int) -> Optional[bytes]:
    """@returns what the command showed next; None once its terminal has closed."""
    try:
        return os.read(screen, 65536) or None
    except OSError:  # Linux says EIO once nothing has the terminal open
        return None


def watch(shown: str, data: bytes, found: str, find: Callable[[str], str]) -> "tuple[str, str]":
    """@returns the last of what was shown, with `data` added, and what `find` finds in it, or what
    it found before when it finds nothing now."""
    shown = plain(shown + data.decode("utf-8", "replace"))[-SHOWN:]
    return shown, find(shown) or found


def plain(text: str) -> str:
    """@returns what a terminal would show as text: colours and weights dropped, other control
    sequences a space."""
    return _CONTROL.sub(" ", _SGR.sub("", text))


def copy_size(source: int, target: int) -> None:
    """Give a terminal the size of another."""
    try:
        fcntl.ioctl(target, termios.TIOCSWINSZ, fcntl.ioctl(source, termios.TIOCGWINSZ, b"\0" * 8))
    except OSError:
        pass  # a terminal that won't say its size leaves the other's as it was


def ended(command: list[str], code: int) -> str:
    """@returns what to tell the user when a session's command ends."""
    return "" if code in (0, -signal.SIGINT) else f"{' '.join(command)} ended with exit code {code}"


def give_terminal(tty_fd: int, group: int) -> None:
    """Make a process group the terminal's foreground, whose keys it gets. The board may be in the
    background when it takes the terminal back, which would stop it but for SIGTTOU ignored."""
    ignored = signal.signal(signal.SIGTTOU, signal.SIG_IGN)
    try:
        os.tcsetpgrp(tty_fd, group)
    except OSError:
        pass  # the group has already gone
    finally:
        signal.signal(signal.SIGTTOU, ignored)


def end(pid: int) -> int:
    """End a stopped session's command, as closing its terminal would, and kill it if it won't.

    @returns its exit code.
    """
    send(pid, signal.SIGHUP)
    send(pid, signal.SIGCONT)
    deadline = time.monotonic() + LEAVE_WAIT
    while time.monotonic() < deadline:
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            return os.waitstatus_to_exitcode(status)
        time.sleep(0.05)
    send(pid, signal.SIGKILL)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def send(pid: int, sig: int) -> None:
    """Signal a session's command and whatever it started: its process group, or the command alone
    when it has yet to make one, as one on a terminal of its own does just after it starts."""
    try:
        os.killpg(pid, sig)
    except ProcessLookupError:
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass  # it has gone
