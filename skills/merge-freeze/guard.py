#!/usr/bin/env python3
"""Refuse a shell command that would merge a PR into a branch a merge freeze holds.

A Claude Code PreToolUse hook on Bash, so it catches the merges no skill makes as well: a bare `gh
pr merge`, turning auto-merge on, the merge API. For each merge in a command it looks up the PR's
target branch and asks `freeze.py` whether a freeze holds it. A held merge is denied with the
freeze's reason, and so is one whose target it can't find while a freeze is in force: guessing
wrong would merge into a frozen branch. A command that merges nothing always goes through.

What it can't see: a program that calls the merge API itself, and a direct push to the branch.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Union

sys.dont_write_bytecode = True  # runs from the repo on every shell command during a freeze
import freeze  # noqa: E402

LOOKUP_TIMEOUT = 20
"""Seconds to wait for the forge CLI to name a PR's target; the hook itself gets 60."""

_HEREDOC_BODY = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)
_REDIRECTION = re.compile(r"(?<=\s)\d*(?:&>>?|>>?|<<?|>&|<&)\s*&?[^\s;&|()]+")
_SEPARATOR = re.compile(r"^[;&|()]+$")
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WRAPPERS = {"env", "command", "exec", "time", "nohup", "if", "then", "else", "elif", "do",
             "while", "until", "!", "{"}
"""Words that run the command after them, shell keywords included."""
_GITHUB_MERGE_PATH = re.compile(r"^/?repos/(.+)/pulls/([^/]+)/merge(?:-async)?/?(?:\?.*)?$")
_GITLAB_MERGE_PATH = re.compile(r"^/?projects/(.+)/merge_requests/([^/]+)/merge/?(?:\?.*)?$")
_MAX_INPUT = 1_000_000
"""Bytes of a file a GraphQL call sends that are read for a merge mutation."""
_GRAPHQL_MERGE = re.compile(r"\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest)\s*\(")
_FILE_FIELD = re.compile(r"^[^=]*=@(.+)$")
_LOOKS_LIKE_MERGE = re.compile(
    r"\bgh\s+pr\s+merge\b|\bglab\s+mr\s+merge\b|/pulls/\d+/merge|/merge_requests/\d+/merge\b"
    r"|mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest"
)

# Options that take a value, per command, so a value isn't read as the PR it names.
_GH_PR_MERGE_VALUES = {"-b", "--body", "-F", "--body-file", "-t", "--subject", "-R", "--repo",
                       "--match-head-commit", "-A", "--author-email"}
_GLAB_MR_MERGE_VALUES = {"-m", "--message", "--sha", "--squash-message", "-R", "--repo"}
_API_VALUES = {"-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header", "--input",
               "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"}
_API_FIELDS = {"-f", "--raw-field", "-F", "--field", "--input"}


@dataclass(frozen=True)
class MergeCall:
    """A merge found in a command, and how to find the PR it merges."""

    shown: str
    """The merge as written, for the denial."""
    cwd: str
    """The directory the merge runs in, which picks the repo when it names none."""
    lookup: Optional[list[str]] = None
    """The forge CLI command that prints the PR's URL and target branch as JSON; None when the
    merge doesn't say which PR it merges."""
    env: dict[str, str] = field(default_factory=dict)
    """Variables the command sets for the merge, such as `GH_REPO`."""


Runner = Callable[[list[str], str, dict[str, str]], str]
"""Runs a command in a directory with extra variables, and returns its output."""


def split_options(args: list[str], takes_value: set[str]) -> tuple[dict[str, str], list[str]]:
    """Separate a command's options from its positional arguments.

    @param args: the arguments after the subcommand.
    @param takes_value: the options that take a value.
    @returns each option given, with its value (empty for a flag), and the positionals in order.
    """
    options: dict[str, str] = {}
    positionals: list[str] = []
    pending: Optional[str] = None
    for arg in args:
        if pending is not None:
            options[pending] = arg
            pending = None
        elif arg.startswith("--") and "=" in arg:
            name, value = arg.split("=", 1)
            options[name] = value
        elif arg in takes_value:
            pending = arg
        elif arg.startswith("-") and len(arg) > 2 and arg[:2] in takes_value:
            options[arg[:2]] = arg[2:]
        elif arg.startswith("-"):
            options[arg] = ""
        else:
            positionals.append(arg)
    return options, positionals


def option(options: dict[str, str], *names: str) -> Optional[str]:
    """Read the value of an option given under any of its names.

    @param options: options as `split_options` returns them.
    @param names: the option's short and long names.
    @returns its value, or None when it wasn't given.
    """
    return next((options[n] for n in names if n in options), None)


def api_method(options: dict[str, str]) -> str:
    """Work out the HTTP method of a `gh api` or `glab api` call.

    @param options: the call's options.
    @returns the method given, else POST when the call sends fields, else GET.
    """
    method = option(options, "-X", "--method")
    if method:
        return method.upper()
    return "POST" if any(name in options for name in _API_FIELDS) else "GET"


def graphql_text(args: list[str], cwd: str, command: str) -> str:
    """Gather the text a `gh api graphql` call may send: the command itself, heredocs included,
    and the files its fields and `--input` read.

    @param args: the arguments after `api`.
    @param cwd: where it runs.
    @param command: the whole command line.
    @returns that text, joined.
    """
    paths = [m.group(1) for m in map(_FILE_FIELD.match, args) if m]
    paths += [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "--input"]
    paths += [arg.split("=", 1)[1] for arg in args if arg.startswith("--input=")]
    texts = [command]
    for path in paths:
        file = Path(cwd, os.path.expanduser(path))
        if not file.is_file():  # a pipe would block the hook
            continue
        try:
            with open(file, "rb") as body:
                texts.append(body.read(_MAX_INPUT).decode(errors="replace"))
        except OSError:
            continue
    return "\n".join(texts)


def unresolved(*parts: str) -> bool:
    """Tell whether any part of an endpoint is still a shell expansion, which this can't evaluate.

    @param parts: the endpoint's owner, repo, project or number.
    @returns whether one holds a `$` or a backtick.
    """
    return any("$" in part or "`" in part for part in parts)


def gh_merge(args: list[str], shown: str, cwd: str, env: dict[str, str],
             command: str) -> Optional[MergeCall]:
    """Find a merge in a `gh` command.

    @param args: the arguments after `gh`.
    @param shown: the command as written.
    @param cwd: where it runs.
    @param env: variables it sets.
    @param command: the whole command line it's part of.
    @returns the merge, or None when the command merges nothing.
    """
    if args[:2] == ["pr", "merge"]:
        options, positionals = split_options(args[2:], _GH_PR_MERGE_VALUES)
        if options.get("--disable-auto") in {"", "true"} or {"-h", "--help"} & options.keys():
            return None
        repo = option(options, "-R", "--repo")
        lookup = ["gh", "pr", "view", *positionals[:1], *(["-R", repo] if repo else []),
                  "--json", "url,baseRefName"]
        return MergeCall(shown, cwd, lookup, env)
    if args[:1] == ["api"]:
        options, positionals = split_options(args[1:], _API_VALUES)
        endpoint = positionals[0] if positionals else ""
        host = option(options, "--hostname")
        env = {**env, **({"GH_HOST": host} if host else {})}
        if endpoint == "graphql":
            sent = graphql_text(args[1:], cwd, command)
            return MergeCall(shown, cwd, None, env) if _GRAPHQL_MERGE.search(sent) else None
        path = _GITHUB_MERGE_PATH.match(endpoint)
        if path and api_method(options) in {"PUT", "POST"}:
            slug, number = path.groups()
            owner, _, repo = slug.partition("/")
            if unresolved(slug, number) or "/" in repo or not repo or not number.isdigit():
                return MergeCall(shown, cwd, None, env)
            named = not (owner.startswith("{") or repo.startswith("{"))
            lookup = ["gh", "pr", "view", number, *(["-R", f"{owner}/{repo}"] if named else []),
                      "--json", "url,baseRefName"]
            return MergeCall(shown, cwd, lookup, env)
    return None


def glab_merge(args: list[str], shown: str, cwd: str, env: dict[str, str],
               command: str) -> Optional[MergeCall]:
    """Find a merge in a `glab` command.

    @param args: the arguments after `glab`.
    @param shown: the command as written.
    @param cwd: where it runs.
    @param env: variables it sets.
    @param command: the whole command line it's part of.
    @returns the merge, or None when the command merges nothing.
    """
    if args[:2] == ["mr", "merge"]:
        options, positionals = split_options(args[2:], _GLAB_MR_MERGE_VALUES)
        if {"-h", "--help"} & options.keys():
            return None
        repo = option(options, "-R", "--repo")
        lookup = ["glab", "mr", "view", *positionals[:1], *(["-R", repo] if repo else []),
                  "--output", "json"]
        return MergeCall(shown, cwd, lookup, env)
    if args[:1] == ["api"]:
        options, positionals = split_options(args[1:], _API_VALUES)
        path = _GITLAB_MERGE_PATH.match(positionals[0] if positionals else "")
        if path and api_method(options) in {"PUT", "POST"}:
            project, iid = path.groups()
            host = option(options, "--hostname")
            env = {**env, **({"GITLAB_HOST": host} if host else {})}
            if unresolved(project, iid) or not iid.isdigit():
                return MergeCall(shown, cwd, None, env)
            return MergeCall(shown, cwd, ["glab", "api", f"projects/{project}/merge_requests/{iid}"],
                             env)
    return None


def segments(command: str) -> list[Union[list[str], str]]:
    """Split a shell command into the simple commands it runs, as words, and its subshells.

    Heredoc bodies and redirections are dropped first: a body is text, not commands, and a
    redirection's `2` would read as a PR number.

    @param command: the command line.
    @returns each simple command's words, and `(` or `)` where a subshell opens or closes, in order.
    @raises ValueError: when the command's quoting doesn't parse.
    """
    text = _HEREDOC_BODY.sub(r"\3", command)
    text = _REDIRECTION.sub(" ", " " + text.replace("\n", " ; "))
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    found: list[Union[list[str], str]] = [[]]
    for token in lexer:
        if _SEPARATOR.match(token):
            found.extend(char for char in token if char in "()")
            found.append([])
        elif not set(token) <= set("<>"):
            found[-1].append(token)
    return [item for item in found if item]


def merge_calls(command: str, cwd: str) -> list[MergeCall]:
    """Find every merge a shell command makes.

    @param command: the command line.
    @param cwd: the directory it starts in; a `cd` in the command moves the merges after it.
    @returns the merges, in order.
    @raises ValueError: when the command's quoting doesn't parse.
    """
    calls: list[MergeCall] = []
    outer: list[str] = []
    for words in segments(command):
        if words == "(":
            outer.append(cwd)
            continue
        if words == ")":
            cwd = outer.pop() if outer else cwd
            continue
        env: dict[str, str] = {}
        while words and (_ASSIGNMENT.match(words[0]) or words[0] in _WRAPPERS):
            if _ASSIGNMENT.match(words[0]):
                name, value = words[0].split("=", 1)
                env[name] = value
            words = words[1:]
        if not words:
            continue
        program = os.path.basename(words[0])
        if program in {"cd", "pushd"}:
            target = os.path.expandvars(os.path.expanduser(words[1] if len(words) > 1 else "~"))
            cwd = os.path.normpath(os.path.join(cwd, target))
            continue
        shown = " ".join(words)[:160]
        finder = {"gh": gh_merge, "glab": glab_merge}.get(program)
        call = finder(words[1:], shown, cwd, env, command) if finder else None
        if call:
            calls.append(call)
    return calls


def run_cli(command: list[str], cwd: str, env: dict[str, str]) -> str:
    """Run a forge CLI command and return what it printed.

    @param command: the command.
    @param cwd: where to run it.
    @param env: variables to set on top of this process's.
    @returns its output.
    @raises RuntimeError: when it fails or runs past LOOKUP_TIMEOUT.
    """
    try:
        done = subprocess.run(command, cwd=cwd, env={**os.environ, **env}, capture_output=True,
                              text=True, timeout=LOOKUP_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"`{' '.join(command)}` failed: {error}") from error
    if done.returncode != 0:
        raise RuntimeError(f"`{' '.join(command)}` failed: {done.stderr.strip()[:300]}")
    return done.stdout


def target_of(call: MergeCall, run: Runner) -> tuple[str, str]:
    """Look up the PR a merge merges, and the branch it merges into.

    @param call: the merge.
    @param run: runs the lookup.
    @returns the PR's URL and its target branch.
    @raises RuntimeError: when the merge doesn't say which PR, or the lookup fails.
    """
    if call.lookup is None:
        raise RuntimeError("it doesn't name the PR it merges")
    try:
        pr = json.loads(run(call.lookup, call.cwd, call.env))
    except ValueError as error:
        raise RuntimeError(f"`{' '.join(call.lookup)}` printed no PR: {error}") from error
    url = pr.get("url") or pr.get("web_url")
    branch = pr.get("baseRefName") or pr.get("target_branch")
    if not url or not branch:
        raise RuntimeError(f"`{' '.join(call.lookup)}` didn't give the PR's URL and target")
    return url, branch


def denial(command: str, cwd: str, read_freezes: Callable[[], list[dict]],
           run: Runner) -> Optional[str]:
    """Decide whether a shell command merges a PR a freeze holds.

    @param command: the command line.
    @param cwd: the directory it starts in.
    @param read_freezes: returns the freezes in force.
    @param run: runs the lookups that find a PR's target.
    @returns why the command is refused, or None to let it run.
    """
    try:
        calls = merge_calls(command, cwd)
    except Exception:  # an unparseable command is held only if it looks like a merge
        calls = [MergeCall(command[:160], cwd)] if _LOOKS_LIKE_MERGE.search(command) else []
    if not calls:
        return None
    try:
        freezes = read_freezes()
    except freeze.FreezeError as error:
        return (f"Merge freeze: the freeze record can't be read ({error}), so `{calls[0].shown}` "
                "is held. Ask the user before merging.")
    for call in calls if freezes else []:
        try:
            url, branch = target_of(call, run)
            held = freeze.holding_freeze(freezes, url, branch)
        except (RuntimeError, freeze.FreezeError) as error:
            return (f"Merge freeze: a merge freeze is in force, and `{call.shown}` is held because "
                    f"this couldn't tell which branch it merges into ({error}). See "
                    "`~/.claude/skills/merge-freeze/freeze.py list`, and ask the user before "
                    "merging.")
        if held:
            return (f"Merge freeze: `{call.shown}` would merge {url} into {branch}, held by the "
                    f"merge freeze on {freeze.describe(held)}. Don't merge it or turn on its "
                    "auto-merge; report the PR as held by the freeze. Only the user can clear a PR "
                    "during a freeze (the merge-freeze skill's allow).")
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    if payload.get("tool_name") != "Bash":
        return 0
    command = (payload.get("tool_input") or {}).get("command") or ""
    cwd = payload.get("cwd") or os.getcwd()
    try:
        reason = denial(command, cwd, lambda: freeze.load(freeze.FREEZE_FILE), run_cli)
    except Exception as error:  # a fault here must not let a merge through
        if not _LOOKS_LIKE_MERGE.search(command):
            return 0
        reason = (f"Merge freeze: the freeze guard failed on this merge ({error!r}), so it's held. "
                  "Ask the user before merging.")
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
