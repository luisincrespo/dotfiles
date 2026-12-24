"""Claude Code's cloud sessions, for Flight Control: the ones the board started or was given a link to.

Claude Code has no supported way to list a user's cloud sessions or read what they're doing: they
show in the sidebar at claude.ai/code. So the board keeps its own record of the ones it starts, and
of any it's given a link to (`CloudSessions`), and shows them without a status. Starting one is
interactive only (`claude --cloud "<request>"`): the board runs it in front of the user and catches
the session's link as it goes by on the screen, or asks for it when it doesn't. What it then does
with one uses documented commands only:

- open its page in the browser, where it stays a cloud session;
- queue a message into it, `claude -p "<message>" --cloud <id>`, which returns at once;
- teleport it, `claude --teleport <id>`, into a checkout of its repo: one way, so its work goes on
  here and no longer in the cloud.

Its sessions run Flight Deck's skills in an environment whose setup script installs them, so the
board starts tasks there as on this machine.

Seen on 2.1.347: a new cloud session refuses `--print`, and takes `-n` for its name.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

_TOOLS = Path(__file__).resolve().parent.parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))
from session_ops import CloudSessions, CloudSetup, Outcome, Strip  # noqa: E402

COMMAND = "claude"
"""The command that says Claude Code is installed."""

PAGE = "https://claude.ai/code/"
"""Where a cloud session's page is, by its id."""

TYPED = re.compile(r"(?<![\w-])((?:session|cse)_[A-Za-z0-9]{6,})(?![\w-])")
"""A cloud session's id, alone or at the end of its link, as the user types or pastes it."""

SHOWN = re.compile(r"(?:claude\.ai/code/|(?i:cloud session):?\s+)((?:session|cse)_[A-Za-z0-9]{16,})"
                   r"(?![\w-]|\Z|\x1b(?:\[[0-9;:?<=>]*[ -/]*|[()]|\][^\x07\x1b\n]*\x1b?)?\Z)")
"""A cloud session's id as Claude Code shows it on starting one: in its link, or right after
"cloud session". Only there: what else the screen shows, the user's request included, can hold
words that look like one, such as `session_handler`. Something has to follow it, more than the start
of a control sequence: what's shown is read as it comes, and can stop in the middle of an id."""

ENVIRONMENTS = "https://claude.ai/settings/claude-code#cloud-environments"
"""Where a personal cloud environment is made, with its setup script and network."""

FLIGHT_DECK = _TOOLS.parent
"""This checkout of Flight Deck, whose repo the setup script clones."""

MANAGED = {"darwin": Path("/Library/Application Support/ClaudeCode/managed-settings.json")}
"""An organization's settings for Claude Code, by platform; on any other, the Linux path."""

LINUX_MANAGED = Path("/etc/claude-code/managed-settings.json")

Runner = Callable[[list[str], Optional[Path]], subprocess.CompletedProcess]
"""Runs `claude` with the arguments, in the folder when one's given."""


def run_claude(args: list[str], cwd: Optional[Path]) -> subprocess.CompletedProcess:
    """Run the `claude` command: the `Runner` outside tests."""
    return subprocess.run(["claude", *args], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=60)


def run_git(args: list[str], cwd: Path) -> str:
    """@returns what `git` prints in a folder, the way `Cloud` reads this checkout; "" when it fails."""
    try:
        run = subprocess.run(["git", "-C", str(cwd), *args], stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return run.stdout.strip() if run.returncode == 0 else ""


def public_url(remote: str) -> str:
    """@returns the address that clones a repo over HTTPS, signed out, from its remote's: any
    credentials in that are left out. "" when it isn't a repo's address."""
    remote = remote.strip()
    found = (re.fullmatch(r"https?://(?P<user>[^@/]+@)?(?P<host>[\w.-]+(:\d+)?)/(?P<path>.+?)(\.git)?/?", remote)
             or re.fullmatch(r"ssh://(?P<user>[^@/]+@)?(?P<host>[\w.-]+)(:\d+)?/(?P<path>.+?)(\.git)?/?", remote)
             or re.fullmatch(r"[\w.-]+@(?P<host>[\w.-]+):(?P<path>.+?)(\.git)?/?", remote))
    return f"https://{found.group('host')}/{found.group('path')}" if found else ""


def setup_script(url: str, inside: str) -> str:
    """@returns a cloud environment's setup script that installs Flight Deck into `~/.claude` from
    the repo at `url`, where it's in the folder `inside` ("" at the top): one that can't install it
    still lets the session start."""
    name = re.sub(r"[^\w.-]", "", url.rstrip("/").rsplit("/", 1)[-1]) or "flight-deck"
    return ("# Flight Deck's public skills and rules, into ~/.claude.\n"
            "# Without them a session still starts.\n"
            f"repo={shlex.quote(url)}\n"
            f"here=~/code/{name}\n"
            '{ [ -d "$here" ] || git clone -q --depth 1 "$repo" "$here"; } \\\n'
            f'  && "$here"/{shlex.quote(inside + "tools/claude/install.sh")} \\\n'
            "  || echo \"Flight Deck wasn't installed: sessions start without it\"\n")


def shown(folder: Path) -> str:
    """@returns a folder as the user would write it, with ~ for their home."""
    try:
        return "~/" + folder.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(folder)


def picked_in(paths: "list[Path]") -> str:
    """@returns the cloud environment the first of these settings files picks for `claude --cloud`,
    in `remote.defaultEnvironmentId` as `/remote-env` saves it; "" when none does."""
    for path in paths:
        try:
            settings = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        remote = settings.get("remote") if isinstance(settings, dict) else None
        found = remote.get("defaultEnvironmentId") if isinstance(remote, dict) else None
        if isinstance(found, str) and found:
            return found
    return ""


class Cloud(CloudSessions):
    """Claude Code's cloud sessions, on the board's record."""

    harness = "Claude Code's cloud"
    runs_skills = True
    """In an environment whose setup script installs Flight Deck: see Cloud sessions in
    `tools/claude/README.md`. In another, a task's session won't find `fd-deliver`."""

    def __init__(self, record: Path, claude: Runner = run_claude, config: Optional[Path] = None,
                 root: Path = FLIGHT_DECK, git: Callable[[list[str], Path], str] = run_git,
                 managed: Optional[Path] = None) -> None:
        super().__init__(record)
        self.claude = claude
        self.config = config or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        """Claude Code's own folder, where the user's settings are."""
        self.root, self.git = root, git
        self.managed = managed or MANAGED.get(sys.platform, LINUX_MANAGED)

    def session_id(self, text: str) -> str:
        found = TYPED.search(text)
        return found.group(1) if found else ""

    def link_in(self, shown: str, besides: str = "") -> str:
        mentioned = set(TYPED.findall(besides))
        return next((found for found in SHOWN.findall(shown) if found not in mentioned), "")

    def page(self, strip: Strip) -> str:
        return PAGE + strip.id

    def start_command(self, name: str, prompt: str) -> "list[str]":
        return ["claude", "-n", name, "--cloud", prompt]

    def teleport_command(self, strip: Strip) -> "list[str]":
        return ["claude", "--teleport", strip.id]

    def message(self, strip: Strip, text: str) -> Outcome:
        try:
            run = self.claude(["-p", text, "--cloud", strip.id],
                              strip.cwd if strip.cwd and strip.cwd.is_dir() else None)
        except (OSError, subprocess.SubprocessError) as error:
            return Outcome(False, f"couldn't send it to {strip.name}: {error}")
        if run.returncode != 0:
            said = (run.stderr or run.stdout).strip().splitlines()
            return Outcome(False, f"couldn't send it to {strip.name}: "
                                  f"{said[-1] if said else f'exit code {run.returncode}'}")
        return Outcome(True, f"sent to {strip.name}: it answers on its page")

    def cant_start_in(self, folder: Optional[Path]) -> str:
        """Claude Code's cloud clones a session's repo from GitHub, at the branch the folder's on:
        from anywhere else it takes a copy of it, which its work can't be pushed back from. A name for
        GitHub in the user's SSH config counts as anywhere else: its docs say it can't tell the host
        from one."""
        if not folder:
            return ""
        only = "Claude Code's cloud clones only from GitHub, and"
        if self.git(["rev-parse", "--is-inside-work-tree"], folder) != "true":
            return f"{only} {shown(folder)} isn't in a git checkout"
        upstream = self.git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], folder)
        names = [upstream.split("/", 1)[0]] if upstream else []
        names += ["origin", *self.git(["remote"], folder).split()]
        remote = next((url for url in (self.git(["remote", "get-url", name], folder) for name in names) if url), "")
        if not remote:
            return f"{only} {shown(folder)} has no remote"
        host = public_url(remote).split("/")[2] if public_url(remote) else remote
        return "" if host.lower() == "github.com" else f"{only} {shown(folder)}'s remote is {host}"

    def setup(self, folder: Optional[Path]) -> CloudSetup:
        url = public_url(self.git(["remote", "get-url", "origin"], self.root)) or "https://<host>/<you>/dotfiles"
        return CloudSetup(
            why="Its sessions run Flight Deck's skills in an environment that installs them, and only claude.ai "
                "makes those:",
            add=f"claude.ai's environment settings: add one with this setup script, on your clipboard, and "
                f"{url.split('/')[2]} allowed in its network",
            page=ENVIRONMENTS,
            script=setup_script(url, self.inside()),
            pick="/remote-env here: pick that environment, then /exit comes back",
            picker="/remote-env",
            pick_command=["claude", "/remote-env"],
            picking="Opening /remote-env: pick the environment you added. If no picker shows, type /remote-env. "
                    "/exit comes back to the board.",
            picked=picked_in(self.settings(folder)))

    def inside(self) -> str:
        """@returns the folder of its repo this checkout of Flight Deck is in, as a path ending in /;
        "" at its top. Should git not say, a folder with no .git of its own is taken to be one down."""
        top = self.git(["rev-parse", "--show-toplevel"], self.root)
        try:
            found = self.root.resolve().relative_to(Path(top).resolve()).as_posix() if top else None
        except ValueError:
            found = None
        if found is None:
            found = "." if (self.root / ".git").exists() else self.root.name
        return "" if found == "." else found + "/"

    def settings(self, folder: Optional[Path]) -> "list[Path]":
        """@returns the settings files that can pick a cloud environment for a session started in
        `folder`, the one Claude Code heeds first: the organization's, the folder's own, then the
        user's."""
        local = [folder / ".claude" / "settings.local.json", folder / ".claude" / "settings.json"] if folder else []
        return [self.managed, *local, self.config / "settings.json"]
