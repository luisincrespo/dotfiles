#!/usr/bin/env python3
"""Refuse a tool call that does what a merge freeze holds.

A hook run before each tool call (Claude Code's PreToolUse, which Grok Build's terminal runs too, and
Codex's, Gemini CLI's and the Grok Build app's equivalents with `--dialect`), so it catches what no
skill does as well. On Bash it refuses a merge
into a frozen branch (a bare `gh pr merge`, turning auto-merge on, the merge API), and, where a
freeze holds them, a push to a frozen repo (`git push`, or the forge's API) and a CI rerun or
dispatch there. On a LaunchDarkly MCP tool it refuses any change while a freeze holds rollouts. For
each such call it finds the PR's target, or the repo a push or rerun acts on, and asks `freeze.py`
whether a freeze holds it. A held call is denied with the freeze's reason, and so is one whose
target it can't find while a freeze holding that kind is in force: guessing wrong would act on a
frozen repo. A command that does none of these always goes through.

What it can't see: a program or script that merges, pushes or reruns by itself; a push an
`insteadOf` rule sends elsewhere, or one to a fork whose PR runs CI in a frozen repo; a submodule a
push recurses into; a `cd` the shell skips (`false && cd`), or `env -C`; a GraphQL body piped in from
a file; a variable an earlier command exported (`GH_REPO`), where the harness keeps one shell for the
session; and how the remote resolves a push's destination, as to a ref only it has (a tag named like
a cleared branch) or through a symbolic ref there. It reads what a command does from its words, so an
odd one (an option given twice) can mislead it.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, ClassVar, Iterator, Optional, Union
from urllib.parse import urlsplit

sys.dont_write_bytecode = True  # runs from the repo on every shell command during a freeze
import freeze  # noqa: E402

FREEZE_SCRIPT = Path(__file__).with_name("freeze.py")
"""The script that reads and writes the record, named in a refusal so the model can run it."""

LOOKUP_TIMEOUT = 20
"""Seconds to wait for the forge CLI to name a PR's target. The hook itself gets far longer: 600 where
it's Claude Code's, which Grok Build's terminal runs too, and 60 in Grok Build's app."""

_HEREDOC_BODY = re.compile(r"<<-?\s*(?:\\|(['\"]))?([\w.-]+)(?(1)\1)([^\n]*)\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)
_REDIRECTION = re.compile(r"(?<=\s)\d*(?:&>>?|>>?|<<?|>&|<&)\s*&?[^\s;&|()]+")
_SEPARATOR = re.compile(r"^[;&|()]+$")
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WRAPPERS = {"env", "command", "exec", "time", "nohup", "if", "then", "else", "elif", "do",
             "while", "until", "!", "{", "timeout", "gtimeout"}
"""Words that run the command after them, shell keywords included."""
_GITHUB_MERGE_PATH = re.compile(r"^/?repos/(.+)/pulls/([^/]+)/merge(?:-async)?/?(?:\?.*)?$")
_GITLAB_MERGE_PATH = re.compile(r"^/?projects/(.+)/merge_requests/([^/]+)/merge/?(?:\?.*)?$")
_MAX_INPUT = 1_000_000
"""Bytes of a file a GraphQL call sends that are read for a merge mutation."""
_GRAPHQL_HOLDS = {
    "push": re.compile(r"\b(?:createCommitOnBranch|createRef|updateRefs?|deleteRef|mergeBranch"
                       r"|updatePullRequestBranch|revertPullRequest)\s*\("),
    "ci": re.compile(r"\brerequestCheckSuite\s*\("),
}
"""The GraphQL mutations a hold covers, by hold. None names its repo in a way this can read."""
_SHELLS = {"bash", "sh", "zsh", "dash"}
_GRAPHQL_MERGE = re.compile(r"\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest)\s*\(")
_QUOTED_OR_COMMENT = re.compile(
    r"""\\.|'[^']*'|"(?:\\.|[^"\\])*"|(?<![^\s;&|()])#[^\n]*""", re.S)
"""What a `#` can be in, quoted text or an escape, and a comment, which opens where a word would."""
_FILE_FIELD = re.compile(r"^[^=]*=@(.+)$")
_LOOKS_LIKE_MERGE = re.compile(
    r"\bgh\s+pr\s+merge\b|\bglab\s+mr\s+merge\b|/pulls/\d+/merge|/merge_requests/\d+/merge\b"
    r"|mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest"
)
_LOOKS_HELD = {
    "merge": _LOOKS_LIKE_MERGE,
    "push": re.compile(r"\bgit\b.*\bpush\b|\bgh\s+pr\s+update-branch\b|\bgh\s+repo\s+sync\b"
                       r"|/update-branch\b|/git/refs\b|/contents/|/merges\b"),
    "ci": re.compile(r"\bgh\s+run\s+rerun\b|\bgh\s+workflow\s+run\b|/rerun|/dispatches\b"),
}
"""What a command looks like when it does what a freeze may hold, for one this can't parse."""
_REMOTE_URL = re.compile(r"^(?:[a-z][a-z0-9+.-]*://|[^/:]+:|[/.~])", re.I)
_GITHUB_RUN = re.compile(r"/actions/runs/(\d+)/rerun")
"""A run's rerun route, with the run it reruns."""
_GITHUB_DISPATCH = re.compile(r"/actions/workflows/[^/]+/dispatches/?$")
"""A workflow dispatch route, the one CI call whose body names the branch it runs on."""
_BRANCH_REF = re.compile(r"^refs/heads/([\w.-]+(?:/[\w.-]+)*)$")
"""A ref that can only be a branch: spelled in full, with no placeholder, file or variable."""
PR_EVENT = 'if .event == "pull_request" then .{} else empty end'
"""A jq filter printing a run's branch only for a PR's own CI, which runs that branch's code. Other
events can run another ref than the branch they report: `pull_request_target` and `workflow_run`
run the default branch's code, and a tag push reports the tag."""
_GITHUB_REPO_PATH = re.compile(r"^/?(?:api/v3/)?repos/([^/]+)/([^/]+)(/.*)$")
_GITHUB_ROUTES = {
    "ci": re.compile(r"/actions/(?:runs/[^/]+/rerun(?:-failed-jobs)?|jobs/[^/]+/rerun"
                     r"|workflows/[^/]+/dispatches)/?(?:\?|$)|/dispatches/?(?:\?|$)"),
    "push": re.compile(r"/pulls/[^/]+/update-branch/?(?:\?|$)|/git/refs(?:/|\?|$)"
                       r"|/contents(?:/|\?|$)|/merges/?(?:\?|$)|/merge-upstream/?(?:\?|$)"),
}
"""The REST routes a hold covers, by hold, wherever they sit in the endpoint."""
_GH_HOLDS = {("run", "rerun"): "ci", ("workflow", "run"): "ci", ("pr", "update-branch"): "push",
             ("repo", "sync"): "push"}
"""The gh commands a hold covers, and which hold."""
_READ_ACTIONS = {"get", "list", "search", "find", "query", "preview", "load", "authenticate",
                 "complete"}
"""How the LaunchDarkly tools that change nothing begin their names."""

# Options that take a value, per command, so a value isn't read as the PR it names.
_GH_PR_MERGE_VALUES = {"-b", "--body", "-F", "--body-file", "-t", "--subject", "-R", "--repo",
                       "--match-head-commit", "-A", "--author-email"}
_GLAB_MR_MERGE_VALUES = {"-m", "--message", "--sha", "--squash-message", "-R", "--repo"}
_API_VALUES = {"-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header", "--input",
               "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"}
_API_FIELDS = {"-f", "--raw-field", "-F", "--field", "--input"}
_INPUTS = {"-f", "--raw-field", "-F", "--field", "--json"}
"""The options that give a dispatch its inputs."""
_GH_HOLD_VALUES = {"-R", "--repo", "-j", "--job", "-r", "--ref", "-f", "--raw-field", "-F",
                   "--field", "-b", "--branch", "-s", "--source"}
_GIT_GLOBAL_VALUES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
_GIT_PUSH_VALUES = {"-o", "--push-option", "--repo", "--receive-pack", "--exec",
                    "--recurse-submodules"}
_END_OF_OPTIONS = {"--", "--end-of-options"}
"""The words after which git reads every word as a positional."""
_GIT_PUSH_LONG = ("all", "atomic", "branches", "delete", "dry-run", "exec", "follow-tags", "force",
                  "force-if-includes", "force-with-lease", "ipv4", "ipv6", "mirror", "no-verify",
                  "porcelain", "progress", "prune", "push-option", "quiet", "receive-pack",
                  "recurse-submodules", "repo", "set-upstream", "signed", "tags", "thin", "verbose",
                  "verify")
"""git push's long options, which git also takes by any prefix naming only one (`--mir`)."""
_GIT_PUSH_EVERY = {"--all", "--branches", "--mirror", "--tags", "--follow-tags"}
"""Push options that write refs no refspec names."""
_HEAD = {"HEAD", "@"}
_OTHER_REFS = ("refs/", "heads/", "tags/", "remotes/")
"""How a destination starts when git may resolve it to another ref than the branch of that name:
`heads/main` is `refs/heads/main`, and `tags/v1` a tag."""
_SOURCE_REFS = ("refs/{}", "refs/tags/{}", "refs/heads/{}", "refs/remotes/{}",
                "refs/remotes/{}/HEAD")
"""Where git looks for a refspec's source given by a short name, as `upstream/fix`."""
_SHELL_PATTERN = re.compile(r"[{*?\[]")
"""A character that lets the shell expand a word into others: a brace, or a glob's."""
_WRAPPER_VALUES = {"-u", "--unset", "-C", "--chdir", "-S", "--split-string", "-a", "-k",
                   "--kill-after", "-s", "--signal"}
"""Options of a wrapper like `env` that take a value, so the value isn't read as the command."""


@dataclass(frozen=True)
class MergeCall:
    """A merge found in a command, and how to find the PR it merges."""

    shown: str
    """The merge as written, for the denial."""
    cwd: Optional[str]
    """The directory the merge runs in, which picks the repo when it names none. None when the
    harness doesn't say."""
    lookup: Optional[list[str]] = None
    """The forge CLI command that prints the PR's URL and target branch as JSON; None when the
    merge doesn't say which PR it merges."""
    env: dict[str, str] = field(default_factory=dict)
    """Variables the command sets for the merge, such as `GH_REPO`."""


@dataclass(frozen=True)
class GitPush:
    """A `git push` found in a command, as written."""

    kind: ClassVar[str] = "push"
    shown: str
    """The push as written, for the denial."""
    cwd: Optional[str]
    """The directory it runs in. None when the harness doesn't say."""
    git: tuple[str, ...]
    """`git` and the options before `push`, so a question about the remote goes where the push
    does."""
    remote: Optional[str]
    """The remote it names, by name or URL; None for the current branch's push remote."""
    refspecs: tuple[str, ...]
    """The refspecs it gives, or with `--delete` the branches it deletes."""
    every: bool
    """Whether it also writes refs no refspec names, as `--all` and `--tags` do."""
    env: dict[str, str] = field(default_factory=dict)
    """Variables the command sets for the push."""


@dataclass(frozen=True)
class Destinations:
    """The branches a push's words say it writes, and what can make it write others."""

    branches: list[str]
    """The branches it writes, as its refspecs name them."""
    alone: list[str]
    """The sources given with no destination, as written (`fix`, `HEAD`), or the current branch for
    a push with no refspec: git config, or a ref git matches them to, can send these elsewhere."""
    names: list[str]
    """The short names it gives, as `fix` in `HEAD:fix`, any of which a tag may have instead."""


@dataclass(frozen=True)
class ForgeHold:
    """A forge CLI call a hold may cover: rerunning CI, or pushing through the forge's API."""

    kind: str
    """What it does, `push` or `ci`, as `freeze.HOLDS` names them."""
    shown: str
    """The call as written, for the denial."""
    cwd: Optional[str]
    """The directory it runs in, which picks the repo when it names none. None when the harness
    doesn't say."""
    url: Optional[str] = None
    """The URL of the repo it acts on, when it names one."""
    lookup: Optional[list[str]] = None
    """When it doesn't: the forge CLI command that prints the repo's URL. None when nothing can
    tell, as for a repo given by a shell variable."""
    env: dict[str, str] = field(default_factory=dict)
    """Variables the command sets for the call, such as `GH_HOST`."""
    branch: Optional[str] = None
    """For a CI call, the branch it runs on, when the call names it."""
    branch_lookup: Optional[list[str]] = None
    """When it doesn't: the forge CLI command that prints that branch. Neither means it can't be
    told, as for a rerun the call gives no run for."""


@dataclass(frozen=True)
class SimpleCommand:
    """One simple command a command line runs."""

    words: list[str]
    """Its words, past any variable assignments and wrappers like `env`."""
    cwd: Optional[str]
    """The directory it runs in. None when the harness doesn't say."""
    env: dict[str, str]
    """Variables the command line sets for it."""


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
    for name, value in option_pairs(args, takes_value):
        if name is None:
            positionals.append(value)
        else:
            options.pop(name, None)  # keep the dict in order of each option's last use
            options[name] = value
    return options, positionals


def option_pairs(args: list[str], takes_value: set[str]) -> Iterator[tuple[Optional[str], str]]:
    """Read a command's arguments as options and positionals, in order, repeats kept.

    @param args: the arguments after the subcommand.
    @param takes_value: the options that take a value.
    @returns each option with its value (empty for a flag), and each positional under None.
    """
    pending: Optional[str] = None
    for arg in args:
        if pending is not None:
            yield pending, arg
            pending = None
        elif arg.startswith("--") and "=" in arg:
            yield tuple(arg.split("=", 1))  # type: ignore[misc]
        elif arg in takes_value:
            pending = arg
        elif arg.startswith("-") and len(arg) > 2 and arg[:2] in takes_value:
            yield arg[:2], arg[2:].removeprefix("=")  # `-f=x`, as the CLIs read it, is `x`
        elif arg.startswith("-") and arg != "-":  # a lone `-` is a positional, to git and pflag
            yield arg, ""
        else:
            yield None, arg


def option(options: dict[str, str], *names: str) -> Optional[str]:
    """Read the value of an option given under any of its names.

    @param options: options as `split_options` returns them.
    @param names: the option's short and long names.
    @returns its value, the last given under any name, or None when it wasn't given.
    """
    return next((options[n] for n in reversed(options) if n in names), None)


def api_method(options: dict[str, str]) -> str:
    """Work out the HTTP method of a `gh api` or `glab api` call.

    @param options: the call's options.
    @returns the method given, else POST when the call sends fields, else GET.
    """
    method = option(options, "-X", "--method")
    if method:
        return method.upper()
    return "POST" if any(name in options for name in _API_FIELDS) else "GET"


def graphql_text(args: list[str], cwd: Optional[str], command: str) -> Optional[str]:
    """Gather the text a `gh api graphql` call may send: the command itself, heredocs included,
    and the files its fields and `--input` read.

    @param args: the arguments after `api`.
    @param cwd: where it runs, or None when that isn't known.
    @param command: the whole command line.
    @returns that text, joined, or None when it sends a file and `cwd` isn't known.
    """
    given = [(name, value) for name, value in option_pairs(args, _API_VALUES) if name]
    # Each argument as written too: a flag bundled before `-F` keeps `option_pairs` from seeing it.
    fields = map(_FILE_FIELD.match, [*args, *(value for _, value in given)])
    paths = [m.group(1) for m in fields if m] + [value for name, value in given if name == "--input"]
    if cwd is None:
        return None if paths else command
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


def gh_merge(args: list[str], shown: str, cwd: Optional[str], env: dict[str, str],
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
            merges = sent is None or _GRAPHQL_MERGE.search(sent)
            return MergeCall(shown, cwd, None, env) if merges else None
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


def glab_merge(args: list[str], shown: str, cwd: Optional[str], env: dict[str, str],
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


def gh_hold(args: list[str], shown: str, cwd: Optional[str], env: dict[str, str],
            command: str) -> Optional[ForgeHold]:
    """Find a push or a CI rerun in a `gh` command.

    @param args: the arguments after `gh`.
    @param shown: the command as written.
    @param cwd: where it runs.
    @param env: variables it sets.
    @param command: the whole command line it's part of.
    @returns the call, or None when the command does neither.
    """
    kind = _GH_HOLDS.get(tuple(args[:2]))
    if kind:
        options, positionals = split_options(args[2:], _GH_HOLD_VALUES)
        if asks_for_help(options):
            return None
        if args[:2] == ["repo", "sync"]:  # without a destination it syncs only the local clone
            return forge_hold(kind, shown, cwd, env, positionals[0]) if positionals else None
        url = next((arg for arg in positionals if "://" in arg), None)  # a PR named by its URL
        named = url or option(options, "-R", "--repo") or env.get("GH_REPO")
        call = forge_hold(kind, shown, cwd, env, named)
        if args[:2] == ["workflow", "run"]:  # without --ref it runs on the default branch
            ref = option(options, "-r", "--ref")
            inputs = _INPUTS & options.keys()  # an input can pick another ref or environment
            return replace(call, branch=None if inputs else branch_ref(ref))
        rerun = positionals[0] if args[:2] == ["run", "rerun"] and positionals else ""
        if rerun.isdigit() and option(options, "-j", "--job") is None:  # `--job` wins over the run
            repo = ["-R", named] if named else []
            lookup = ["gh", "run", "view", rerun, *repo, "--json", "event,headBranch", "--jq",
                      PR_EVENT.format("headBranch")]
            return replace(call, branch_lookup=lookup)
        return call
    if args[:1] == ["api"]:
        options, positionals = split_options(args[1:], _API_VALUES)
        if asks_for_help(options):
            return None
        if positionals[:1] == ["graphql"]:
            sent = graphql_text(args[1:], cwd, command)
            if sent is None:  # `gh_merge` takes it for a merge, which every freeze holds
                return None
            kind = next((k for k, found in _GRAPHQL_HOLDS.items() if found.search(sent)), None)
            return ForgeHold(kind, shown, cwd, None, None, env) if kind else None
        endpoint = positionals[0] if positionals else ""
        if "://" in endpoint:  # an absolute URL: its host is the forge's
            parts = urlsplit(endpoint)
            host = None if parts.hostname == "api.github.com" else parts.hostname
            endpoint = parts.path
        else:
            host = option(options, "--hostname")
        slug = _GITHUB_REPO_PATH.match(endpoint)
        parts = slug.groups()[:2] if slug else ("$", "$")  # no literal repo: nothing can tell
        route = slug.group(3) if slug and not unresolved(*parts) else endpoint
        kind = next((k for k, held in _GITHUB_ROUTES.items() if held.search(route)), None)
        if kind is None or api_method(options) in {"GET", "HEAD"}:
            return None
        env = {**env, **({"GH_HOST": host} if host else {})}
        placeholders = [part.startswith(("{", ":")) for part in parts]
        if all(placeholders):
            return forge_hold(kind, shown, cwd, env, None)
        if any(placeholders) or unresolved(*parts):
            return ForgeHold(kind, shown, cwd, None, None, env)
        call = forge_hold(kind, shown, cwd, env, "/".join(parts))
        if kind == "ci":
            return replace(call, **ci_branch("/".join(parts), route, args[1:]))
        return call
    return None


def ci_branch(repo: str, route: str, args: list[str]) -> dict:
    """Find the branch a CI call through the API runs on, or the call that prints it.

    @param repo: the repo it calls, as `<owner>/<name>`.
    @param route: its REST path after the repo.
    @param args: the arguments after `gh api`.
    @returns `branch` when a dispatch's body plainly names it, `branch_lookup` when a rerun names
        its run, else nothing.
    """
    route = route.split("?", 1)[0]
    rerun = _GITHUB_RUN.search(route)
    if rerun:
        return {"branch_lookup": ["gh", "api", f"repos/{repo}/actions/runs/{rerun.group(1)}",
                                  "--jq", PR_EVENT.format("head_branch")]}
    pairs = list(option_pairs(args, _API_VALUES))
    if not _GITHUB_DISPATCH.search(route) or any(name == "--input" for name, _ in pairs):
        return {}  # with --input the body comes from a file, and the fields go to the query
    fields = [value for name, value in pairs if name in _INPUTS]
    if any(not value.startswith("ref=") for value in fields):
        return {}  # an input can pick another ref or environment
    refs = {value.split("=", 1)[1] for value in fields}
    branch = branch_ref(refs.pop()) if len(refs) == 1 else None
    return {"branch": branch} if branch else {}


def branch_ref(ref: Optional[str]) -> Optional[str]:
    """Read the branch a ref names, when it can only name a branch.

    @param ref: a ref as a command gives it, like `refs/heads/fix`.
    @returns the branch; None for no ref, a short name (a tag's, maybe), a tag, a placeholder, a
        file or a variable.
    """
    found = _BRANCH_REF.match(ref or "")
    return found.group(1) if found else None


def asks_for_help(options: dict[str, str]) -> bool:
    """Tell whether a command only prints its help.

    @param options: the command's options.
    @returns whether `-h` or `--help` is given, and not as `--help=false`.
    """
    return any(options[name] in {"", "true"} for name in ("-h", "--help") if name in options)


def forge_hold(kind: str, shown: str, cwd: Optional[str], env: dict[str, str],
               named: Optional[str]) -> ForgeHold:
    """Describe a gh call a hold may cover, from the repo it names, if any.

    @param kind: `push` or `ci`.
    @param shown: the call as written.
    @param cwd: where it runs.
    @param env: variables it sets.
    @param named: the repo it names, as `owner/repo`, `host/owner/repo` or a URL; None for the
        directory's repo.
    @returns the call, with the repo's URL or the lookup that finds it.
    """
    if named is None:
        lookup = ["gh", "repo", "view", "--json", "url", "--jq", ".url"]
        return ForgeHold(kind, shown, cwd, None, lookup, env)
    if unresolved(named):
        return ForgeHold(kind, shown, cwd, None, None, env)
    host = env.get("GH_HOST") or os.environ.get("GH_HOST") or "github.com"
    if "://" not in named:
        named = f"https://{named if named.count('/') >= 2 else f'{host}/{named}'}"
    return ForgeHold(kind, shown, cwd, named, None, env)


def git_push(args: list[str], shown: str, cwd: Optional[str], env: dict[str, str]) -> Optional[GitPush]:
    """Find a push in a `git` command.

    @param args: the arguments after `git`.
    @param shown: the command as written.
    @param cwd: where it runs.
    @param env: variables it sets.
    @returns the push, or None when the command pushes nothing.
    """
    before: list[str] = []
    while args and args[0].startswith("-"):
        width = 2 if args[0] in _GIT_GLOBAL_VALUES else 1
        if args[0] == "-C" and len(args) > 1:  # expanded as `cd`'s target is
            args = ["-C", os.path.expandvars(os.path.expanduser(args[1])), *args[2:]]
        before, args = before + args[:width], args[width:]
    if args[:1] != ["push"]:
        return None
    spelled, after = spelled_out(args[1:])
    options, positionals = split_options(spelled, _GIT_PUSH_VALUES)
    positionals += after
    dry = "--dry-run" in options or "-n" in options
    if (dry and "--no-dry-run" not in options) or asks_for_help(options):
        return None
    remote = positionals[0] if positionals else option(options, "--repo", "--no-repo") or None
    return GitPush(shown, cwd, ("git", *before), remote, tuple(positionals[1:]),
                   bool(_GIT_PUSH_EVERY & options.keys()), env)


def spelled_out(args: list[str]) -> tuple[list[str], list[str]]:
    """Spell a push's options out as git reads them: an abbreviated long one (`--mir`) in full, and
    a bundle of short ones (`-fo x`) one by one. Option values stay as given.

    @param args: the arguments after `push`.
    @returns the arguments up to the end of its options, each option spelled out, and the words
        after `--` or `--end-of-options`, which are all positionals.
    """
    spelled: list[str] = []
    value_next = False
    for at, arg in enumerate(args):
        if value_next or not arg.startswith("-") or arg == "-":
            spelled.append(arg)
            value_next = False
        elif arg in _END_OF_OPTIONS:
            return spelled, args[at + 1:]
        elif arg.startswith("--"):
            name, equals, value = arg[2:].partition("=")
            spelled.append(f"--{long_option(name)}{equals}{value}")
            value_next = not equals and spelled[-1] in _GIT_PUSH_VALUES
        else:  # a short option taking a value takes the rest of its bundle, or else the next word
            flags = arg[1:]
            cut = next((i + 1 for i, flag in enumerate(flags) if f"-{flag}" in _GIT_PUSH_VALUES),
                       len(flags))
            spelled += [f"-{flag}" for flag in flags[:cut]] + ([flags[cut:]] if flags[cut:] else [])
            value_next = spelled[-1] in _GIT_PUSH_VALUES and not flags[cut:]
    return spelled, []


def long_option(name: str) -> str:
    """Name the git push option a long option's spelling picks, as git does: in full or by a prefix
    naming only one, either negated with `no-`.

    @param name: the option as given, without its dashes or value.
    @returns its full name; the name as given when it names no option, or several.
    """
    negated = name.startswith("no-") and name not in _GIT_PUSH_LONG  # `--no-verify` is its own
    base = name[3:] if negated else name
    found = [base] if base in _GIT_PUSH_LONG else [o for o in _GIT_PUSH_LONG if o.startswith(base)]
    return f"{'no-' if negated else ''}{found[0]}" if len(found) == 1 else name


def segments(command: str) -> list[Union[list[str], str]]:
    """Split a shell command into the simple commands it runs, as words, and its subshells.

    Heredoc bodies, comments and redirections are dropped first: the first two are text, not
    commands, and a redirection's `2` would read as a PR number.

    @param command: the command line.
    @returns each simple command's words, and `(` or `)` where a subshell opens or closes, in order.
    @raises ValueError: when the command's quoting doesn't parse.
    """
    text = _HEREDOC_BODY.sub(r"\3", command)
    text = _QUOTED_OR_COMMENT.sub(lambda m: "" if m[0].startswith("#") else m[0], text)
    text = text.replace("\\\n", "")  # a `\` line continuation joins
    text = _REDIRECTION.sub(" ", " " + text.replace("\n", " ; "))
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""  # its own reading of `#` would drop the rest of the joined lines
    found: list[Union[list[str], str]] = [[]]
    for token in lexer:
        if _SEPARATOR.match(token):
            found.extend(char for char in token if char in "()")
            found.append([])
        elif not set(token) <= set("<>"):
            found[-1].append(token)
    return [item for item in found if item]


def simple_commands(command: str, cwd: Optional[str]) -> list[SimpleCommand]:
    """Find every simple command a shell command line runs, and where it runs.

    @param command: the command line.
    @param cwd: the directory it starts in; a `cd` in the command moves the commands after it. None
        when it isn't known, and then a `cd` doesn't settle it: one in a pipe or the background, or
        that a `popd` undoes, would leave the commands after it somewhere else.
    @returns the commands, in order.
    @raises ValueError: when the command's quoting doesn't parse.
    """
    found: list[SimpleCommand] = []
    outer: list[tuple[Optional[str], dict[str, str]]] = []
    exported: dict[str, str] = {}
    for words in segments(command):
        if words == "(":
            outer.append((cwd, dict(exported)))
            continue
        if words == ")":
            cwd, exported = outer.pop() if outer else (cwd, exported)
            continue
        env = dict(exported)
        while words and (_ASSIGNMENT.match(words[0]) or words[0] in _WRAPPERS):
            if _ASSIGNMENT.match(words[0]):
                name, value = words[0].split("=", 1)
                env[name] = value
                words = words[1:]
                continue
            wrapper, words = words[0], words[1:]
            if wrapper == "command" and words[:1] in (["-v"], ["-V"]):  # it only looks names up
                words = []
            while words and words[0].startswith("-"):  # the wrapper's own options, `--` included
                words = words[2 if words[0] in _WRAPPER_VALUES else 1:]
            if wrapper.endswith("timeout"):  # how long it waits
                words = words[1:]
        if not words:
            continue
        program = os.path.basename(words[0])
        if program == "export":  # it sets them for every command after it
            exported.update(word.split("=", 1) for word in words[1:] if _ASSIGNMENT.match(word))
            continue
        if program in {"cd", "pushd"}:
            target = os.path.expandvars(os.path.expanduser(words[1] if len(words) > 1 else "~"))
            cwd = cwd and os.path.normpath(os.path.join(cwd, target))
            continue
        script = shell_script(words)
        if script is not None:  # what `bash -c` or `eval` runs is commands too
            found += [SimpleCommand(inner.words, inner.cwd, {**env, **inner.env})
                      for inner in simple_commands(script, cwd)]
            continue
        found.append(SimpleCommand(words, cwd, env))
    return found


def shell_script(words: list[str]) -> Optional[str]:
    """Read the command line a shell is handed to run, as `bash -c '…'` and `eval '…'` hand it.

    @param words: a simple command's words.
    @returns that command line, or None when the command hands none.
    """
    program = os.path.basename(words[0])
    if program == "eval":
        return " ".join(words[1:])
    if program not in _SHELLS:
        return None
    rest, runs = words[1:], False
    while rest and rest[0][:1] in {"-", "+"} and rest[0] != "--":
        runs = runs or (rest[0][0] == "-" and not rest[0].startswith("--") and "c" in rest[0])
        rest = rest[2:] if rest[0] in {"-o", "+o", "-O", "+O"} else rest[1:]
    return rest[0] if runs and rest else None


def merge_calls(command: str, cwd: Optional[str]) -> list[MergeCall]:
    """Find every merge a shell command makes.

    @param command: the command line.
    @param cwd: the directory it starts in, as in `simple_commands`.
    @returns the merges, in order.
    @raises ValueError: when the command's quoting doesn't parse.
    """
    calls: list[MergeCall] = []
    for simple in simple_commands(command, cwd):
        finder = {"gh": gh_merge, "glab": glab_merge}.get(os.path.basename(simple.words[0]))
        shown = " ".join(simple.words)[:160]
        call = finder(simple.words[1:], shown, simple.cwd, simple.env, command) if finder else None
        if call:
            calls.append(call)
    return calls


def hold_calls(command: str, cwd: Optional[str]) -> list[Union[GitPush, ForgeHold]]:
    """Find every push and CI rerun a shell command makes.

    @param command: the command line.
    @param cwd: the directory it starts in, as in `simple_commands`.
    @returns the pushes and reruns, in order.
    @raises ValueError: when the command's quoting doesn't parse.
    """
    calls: list[Union[GitPush, ForgeHold]] = []
    for simple in simple_commands(command, cwd):
        program = os.path.basename(simple.words[0])
        shown = " ".join(simple.words)[:160]
        args = (simple.words[1:], shown, simple.cwd, simple.env)
        call = (git_push(*args) if program == "git"
                else gh_hold(*args, command) if program == "gh" else None)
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
        own = {k: v for k, v in env.items() if k != "PATH"}  # a lookup runs this machine's tools
        done = subprocess.run(command, cwd=cwd, env={**os.environ, **own}, capture_output=True,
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


def git_lines(push: GitPush, run: Runner, *args: str) -> list[str]:
    """Ask git for a list where a push runs, an item a line.

    @param push: the push.
    @param run: runs git.
    @param args: the git subcommand and its arguments.
    @returns the lines git printed, each as printed; none when it failed.
    """
    try:
        return [line for line in run([*push.git, *args], push.cwd, push.env).split("\n") if line]
    except RuntimeError:
        return []


def git_config(push: GitPush, run: Runner, key: str, boolean: bool = False) -> str:
    """Read a git config value where a push runs.

    @param push: the push.
    @param run: runs git.
    @param key: the key.
    @param boolean: whether to read it as `true` or `false`.
    @returns its value as set (the last, for a key set more than once); empty, or `false`, when
        unset.
    @raises RuntimeError: when git can't read it, which must not pass for unset, or `GIT_CONFIG` is
        set: `git config` reads that file in place of the repo's config, and `git push` doesn't.
    """
    if "GIT_CONFIG" in os.environ or "GIT_CONFIG" in push.env:
        raise RuntimeError("GIT_CONFIG is set, which `git config` reads and `git push` doesn't")
    default = ["--type=bool", "--default=false"] if boolean else ["--default="]
    found = run([*push.git, "config", *default, "--get", key], push.cwd, push.env)
    return found.removesuffix("\n")


def push_target(push: GitPush, run: Runner) -> tuple[list[str], Optional[list[str]]]:
    """Find the repos a push writes to, and the branches it writes there.

    @param push: the push.
    @param run: runs the git commands that find its remote, its config and the repo's refs.
    @returns the repos, as `<platform>/<path>` (a remote can push to several), and the branches;
        None when they can't be told, as when git config or the repo's refs can make it write
        others.
    @raises RuntimeError: when its remote has no URL, or what picks it (HEAD, its config) or the git
        directory can't be read.
    @raises freeze.FreezeError: when a URL isn't a GitHub or GitLab repo's.
    """
    try:  # as git reads it to pick the remote: through symbolic refs, to a branch born or not
        shown = run([*push.git, "branch", "--show-current"], push.cwd, push.env)
    except RuntimeError as error:  # a failure isn't a detached HEAD
        if push.remote is None:
            raise RuntimeError("HEAD, which picks the remote, can't be read") from error
        shown = ""
    current = shown.removesuffix("\n") or None  # detached, it prints nothing
    remote = push.remote
    if remote is None:  # git's own order for the remote a bare push goes to
        keys = [f"branch.{current}.pushRemote", "remote.pushDefault", f"branch.{current}.remote"]
        keys = keys if current else keys[1:2]
        found = next(filter(None, (git_config(push, run, key) for key in keys)), None)
        remotes = [] if found else git_lines(push, run, "remote")
        remote = found or (remotes[0] if len(remotes) == 1 else "origin")
    if unresolved(remote):
        raise RuntimeError(f"the remote {remote!r} is a shell expansion")
    named = not _REMOTE_URL.match(remote) or any(  # git looks a word up as a remote's name first
        git_config(push, run, f"remote.{remote}.{key}") for key in ("url", "pushurl"))
    urls = (git_lines(push, run, "remote", "get-url", "--push", "--all", remote) if named
            else [remote])
    if not urls:
        raise RuntimeError(f"the remote {remote!r} has no URL")
    found = destinations(push, current)
    nick = "/" not in remote  # git reads a legacy remote file only for a name with no slash
    moved = (found is None or (nick and legacy_remote(push, run, remote))
             or config_moves(push, run, remote, named, found.alone) or refs_move(push, run, found))
    return [freeze.repo_identity(url) for url in urls], None if moved else found.branches


def destinations(push: GitPush, current: Optional[str]) -> Optional[Destinations]:
    """Name the branches a push writes, as its words say.

    @param push: the push.
    @param current: the branch checked out where it runs, if any.
    @returns the branches, with what git config or a tag can change; None when they can't all be
        told, as for `--all`, `tag v1`, a ref outside `refs/heads/` or a name the shell expands.
    """
    if push.every or "tag" in push.refspecs:  # `tag v1` pushes refs/tags/v1
        return None
    if not push.refspecs:  # push.default decides, from the current branch
        return Destinations([current], [current], []) if current else None
    branches: list[str] = []
    alone: list[str] = []
    names: list[str] = []
    for spec in push.refspecs:
        source, colon, target = spec.removeprefix("+").rpartition(":")  # `++fix` pushes `+fix`
        if not colon and target in _HEAD:  # the current branch, unless a ref matches the word
            if not current:
                return None
            branches.append(current)
            alone.append(target)
            continue
        branch = branch_named(target)
        if branch is None:
            return None
        branches.append(branch)
        if not colon:
            alone.append(branch)
        if branch == target:  # a short name, which a tag can have too
            if unresolved(source) or source.startswith(("refs/tags/", "tags/")):
                return None  # a destination the remote lacks takes its source's kind
            names.append(target)
            if source and source not in _HEAD and not source.startswith("refs/"):
                names.append(source)
    return Destinations(branches, alone, names)


def branch_named(name: str) -> Optional[str]:
    """Read the branch a refspec's destination writes, when its words alone tell.

    @param name: the destination, like `fix` or `refs/heads/fix`.
    @returns the branch; None for nothing, HEAD, another ref (`refs/tags/v1`), a name git may
        resolve elsewhere (`heads/main`), or one the shell expands or hasn't yet.
    """
    branch = name.removeprefix("refs/heads/")
    if (not branch or branch in _HEAD or branch.startswith(_OTHER_REFS)
            or _SHELL_PATTERN.search(branch) or unresolved(branch)):
        return None
    return branch


def config_moves(push: GitPush, run: Runner, remote: str, named: bool, alone: list[str]) -> bool:
    """Tell whether git config can make a push write refs its refspecs don't name.

    @param push: the push.
    @param run: runs git.
    @param remote: the remote it goes to, by name or URL.
    @param named: whether the remote is named, so its own config applies.
    @param alone: the sources it gives with no destination.
    @returns whether it can: a mirror remote, `push.followTags`, `remote.<name>.push`,
        `push.default=matching` for a push with no refspec, or an upstream of another name; or
        whether the config can't be read.
    """
    def config(key: str, boolean: bool = False) -> str:
        return git_config(push, run, key, boolean)

    bare = not push.refspecs
    try:
        if ((named and config(f"remote.{remote}.mirror", boolean=True) == "true")
                or config("push.followTags", boolean=True) == "true"
                or (named and alone and config(f"remote.{remote}.push"))):
            return True
        default = config("push.default")
        if bare and default == "matching":
            return True
        if not bare and default not in {"upstream", "tracking"}:
            return False  # only these send a branch given alone to its upstream
        return any(config(f"branch.{branch}.merge") not in {"", f"refs/heads/{branch}"}
                   for branch in alone)
    except RuntimeError:
        return True


def legacy_remote(push: GitPush, run: Runner, name: str) -> bool:
    """Tell whether a remote has a file in git's legacy layout, whose `Push:` lines or branch can
    send a push to other refs than its words name.

    @param push: the push.
    @param run: runs git.
    @param name: the remote's name.
    @returns whether `remotes/<name>` or `branches/<name>` is in the repo's git directory.
    @raises RuntimeError: when the git directory can't be found.
    """
    found = run([*push.git, "rev-parse", "--path-format=absolute", "--git-common-dir"], push.cwd,
                push.env).removesuffix("\n")
    return any(Path(found, layout, name).exists() for layout in ("remotes", "branches"))


def refs_move(push: GitPush, run: Runner, found: Destinations) -> bool:
    """Tell whether the repo's own refs can make a push write others than its words name: a tag
    with a short name it gives, or a source it gives alone that git pushes as another ref.

    @param push: the push.
    @param run: runs git.
    @param found: what its words say it writes.
    @returns whether they can, or can't be read. A ref only the remote has goes unseen.
    """
    alone = found.alone if push.refspecs else []  # HEAD was read through any symbolic ref
    tags = [f"refs/tags/{name}" for name in found.names]
    try:
        if tags and run([*push.git, "for-each-ref", "--format=%(refname)", *tags], push.cwd,
                        push.env).strip():
            return True
        return not all(pushed_as_written(push, run, source) for source in alone)
    except RuntimeError:
        return True


def pushed_as_written(push: GitPush, run: Runner, source: str) -> bool:
    """Tell whether git pushes a source given alone as its words say: a name as the branch of that
    name, and HEAD or `@` as the current branch. Git matches the source to a local ref first, and
    pushes to the ref that one resolves to: `upstream/fix` can be a symbolic ref to `main`.

    @param push: the push.
    @param run: runs git.
    @param source: the source, as `fix` or `HEAD`.
    @returns whether it does: the branch is a plain one, or no ref matches HEAD or `@` as a name.
    @raises RuntimeError: when the repo's refs can't be read.
    """
    matched = run([*push.git, "for-each-ref", "--format=%(refname) %(symref)",
                   *(where.format(source) for where in _SOURCE_REFS)], push.cwd, push.env)
    if source in _HEAD:
        return not matched.strip()
    return f"refs/heads/{source} " in matched.split("\n")  # a symbolic ref's line names its target


def forge_repo(call: ForgeHold, run: Runner) -> str:
    """Find the repo a forge call acts on.

    @param call: the call.
    @param run: runs the lookup, when the call names no repo.
    @returns the repo, as `<platform>/<path>`.
    @raises RuntimeError: when nothing can tell, or the lookup fails.
    @raises freeze.FreezeError: when the URL isn't a GitHub or GitLab repo's.
    """
    url = call.url or (run(call.lookup, call.cwd, call.env).strip() if call.lookup else None)
    if not url:
        raise RuntimeError("it doesn't name the repo it acts on")
    return freeze.repo_identity(url)


def ci_scoped(freezes: list[dict]) -> bool:
    """Tell whether any freeze holds CI only on some branches.

    @param freezes: the freezes in force.
    @returns whether one holding CI names `hold_branches`, so a CI call's branch decides it.
    """
    return any(f.get("hold_branches") for f in freezes if "ci" in f.get("holds", []))


def run_branch(call: ForgeHold, run: Runner) -> Optional[list[str]]:
    """Find the branch a CI call runs on.

    @param call: the call.
    @param run: runs the lookup, when the call doesn't name the branch.
    @returns the branch; None when it can't be told, which a branch-scoped hold still holds.
    """
    if call.branch:
        return [call.branch]
    try:
        found = run(call.branch_lookup, call.cwd, call.env).strip() if call.branch_lookup else ""
    except RuntimeError:
        return None
    return [found] if found and found != "null" else None


_HELD_ACTION = {"push": "push to", "ci": "rerun CI in"}
_HELD_ADVICE = {
    "push": "Keep the work local (local commits are fine), and report it as held by the freeze. "
            "Only the user can clear a branch during a freeze (the fd-merge-freeze skill's "
            "allow-push).",
    "ci": "Leave the run as it is, and report it as held by the freeze. Only the user lifts it.",
}


def denial(command: str, cwd: Optional[str], read_freezes: Callable[[], list[dict]],
           run: Runner) -> Optional[str]:
    """Decide whether a shell command does something a freeze holds.

    @param command: the command line.
    @param cwd: the directory it starts in, or None when that isn't known.
    @param read_freezes: returns the freezes in force.
    @param run: runs the lookups that find a PR's target or the repo a call acts on.
    @returns why the command is refused, or None to let it run.
    """
    try:
        merges, holds = merge_calls(command, cwd), hold_calls(command, cwd)
    except Exception:  # an unparseable command is held only if it looks like what a freeze holds
        shown = command[:160]
        merges = [MergeCall(shown, cwd)] if _LOOKS_HELD["merge"].search(command) else []
        holds = [ForgeHold(k, shown, cwd) for k in ("push", "ci") if _LOOKS_HELD[k].search(command)]
    if not merges and not holds:
        return None
    try:
        freezes = read_freezes()
    except freeze.FreezeError as error:
        return (f"Merge freeze: the freeze record can't be read ({error}), so "
                f"`{(merges or holds)[0].shown}` is held. Ask the user before going on.")
    unplaced = [call for call in (*(merges if freezes else []),
                                  *(call for call in holds if freeze.holding(freezes, call.kind)))
                if call.cwd is None]
    if unplaced:
        return (f"Merge freeze: a freeze is in force, and `{unplaced[0].shown}` is held because the "
                "harness doesn't say which folder it runs in. Run it again with the call's "
                "`working_directory` set to the checkout's absolute path, and it can be checked.")
    for call in merges if freezes else []:
        try:
            url, branch = target_of(call, run)
            held = freeze.holding_freeze(freezes, url, branch)
        except (RuntimeError, freeze.FreezeError) as error:
            return (f"Merge freeze: a merge freeze is in force, and `{call.shown}` is held because "
                    f"this couldn't tell which branch it merges into ({error}). See "
                    f"`{FREEZE_SCRIPT} list`, and ask the user before merging.")
        if held:
            return (f"Merge freeze: `{call.shown}` would merge {url} into {branch}, held by the "
                    f"merge freeze on {freeze.describe(held)}. Don't merge it or turn on its "
                    "auto-merge; report the PR as held by the freeze. Only the user can clear a PR "
                    "during a freeze (the fd-merge-freeze skill's allow).")
    for call in holds:
        if not freeze.holding(freezes, call.kind):
            continue
        try:
            repos, branches = (push_target(call, run) if isinstance(call, GitPush)
                               else ([forge_repo(call, run)], None))
            if isinstance(call, ForgeHold) and call.kind == "ci" and ci_scoped(freezes):
                branches = run_branch(call, run)
            repo, held = next(((r, h) for r in repos
                               if (h := freeze.holding(freezes, call.kind, r, branches))),
                              (repos[0], None))
        except (RuntimeError, freeze.FreezeError) as error:
            return (f"Merge freeze: a freeze holds {freeze.HOLDS[call.kind]}, and "
                    f"`{call.shown}` is held because this couldn't tell which repo it acts on "
                    f"({error}). See `{FREEZE_SCRIPT} list`, and ask the user before going on.")
        if held:
            return (f"Merge freeze: `{call.shown}` would {_HELD_ACTION[call.kind]} {repo}, held by "
                    f"the merge freeze on {freeze.describe(held)}. {_HELD_ADVICE[call.kind]}")
    return None


def rollout_denial(tool: str, read_freezes: Callable[[], list[dict]]) -> Optional[str]:
    """Decide whether an MCP tool call changes LaunchDarkly while a freeze holds rollouts.

    @param tool: the tool's name, as `mcp__<server>__<action>`, or `<server>__<action>` in Grok
        Build.
    @param read_freezes: returns the freezes in force.
    @returns why the call is refused, or None to let it run.
    """
    server, _, action = tool.removeprefix("mcp__").partition("__")
    if ("launchdarkly" not in server.lower()
            or re.split(r"[-_]", action)[0] in _READ_ACTIONS):
        return None
    try:
        held = freeze.holding(read_freezes(), "rollout")
    except freeze.FreezeError as error:
        return (f"Merge freeze: the freeze record can't be read ({error}), so `{tool}` is held. "
                "Ask the user before changing LaunchDarkly.")
    if held:
        return (f"Merge freeze: `{tool}` changes LaunchDarkly, held by the merge freeze on "
                f"{freeze.describe(held)}. Don't make the change; report it as held by the freeze. "
                "Only the user lifts it.")
    return None


def crash_denial(command: str, error: Exception,
                 read_freezes: Callable[[], list[dict]]) -> Optional[str]:
    """Decide what happens to a shell command the guard failed on: it's held when it looks like
    something a freeze in force holds, since a fault here must not let that through.

    @param command: the command line.
    @param error: what the guard raised.
    @param read_freezes: returns the freezes in force.
    @returns why the command is refused, or None to let it run.
    """
    looks = [kind for kind, pattern in _LOOKS_HELD.items() if pattern.search(command)]
    if not looks:
        return None
    if "merge" not in looks:  # every freeze holds merges; pushes and reruns only where it says so
        try:
            if not any(freeze.holding(read_freezes(), kind) for kind in looks):
                return None
        except Exception:  # noqa: BLE001 - a hook that raises lets the command run
            pass
    return (f"Merge freeze: the freeze guard failed on this command ({error!r}), so it's held. "
            "Ask the user before going on.")


SHELL_TOOLS = {"Bash", "shell", "local_shell", "exec_command", "run_shell_command",
               "run_terminal_command", "Shell"}
"""What each harness calls its shell tool: Claude Code's, Codex's, Gemini CLI's and Grok Build's,
which is `Shell` in the tools it has from Cursor."""


def shell_command(payload: dict, dialect: str) -> Optional[str]:
    """Find the shell command a hook payload is about to run.

    @param payload: the hook's input.
    @param dialect: the harness that sent it.
    @returns the command line, or None when the call isn't a shell command.
    """
    if dialect == "cursor":
        command = payload.get("command")
    elif (payload.get("tool_name") or "") in SHELL_TOOLS:
        command = (payload.get("tool_input") or {}).get("command")
    else:
        return None
    if isinstance(command, list):  # an argv, as Codex can send
        command = shlex.join(str(word) for word in command)
    return command if isinstance(command, str) else ""


def shell_folder(payload: dict, dialect: str) -> Optional[str]:
    """Find the folder a shell command starts in.

    @param payload: the hook's input, for a shell command.
    @param dialect: the harness that sent it.
    @returns the folder, or None when the harness doesn't say. Grok Build's `Shell` keeps one shell
        for the whole session, so an earlier `cd` still counts, yet its `cwd` is the session's folder.
    """
    if payload.get("tool_name") == "Shell":
        call = payload.get("tool_input") or {}
        folder = call.get("working_directory") or call.get("cwd")
    elif dialect == "cursor":
        folder = payload.get("cwd")
    else:
        return payload.get("cwd") or os.getcwd()
    return folder if isinstance(folder, str) and os.path.isabs(folder) else None


def verdict(reason: str, dialect: str) -> tuple[dict, int]:
    """Say no in the form the harness reads.

    @param reason: why the call is held.
    @param dialect: the harness to answer.
    @returns the JSON to print and the exit code: always 0, since Grok Build's app drops what a hook
        says on any other, the reason with it.
    """
    if dialect == "gemini":
        return {"decision": "deny", "reason": reason}, 0
    if dialect == "cursor":
        return {"permission": "deny", "user_message": reason, "agent_message": reason}, 0
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}, 0


def main(argv: Optional[list[str]] = None) -> int:
    """Read one hook call from stdin and refuse it when a freeze holds it.

    @param argv: `--dialect claude|codex|gemini|cursor`, the harness calling; Claude Code's by
        default. Codex reads Claude Code's answer.
    @returns the exit code.
    """
    args = (sys.argv[1:] if argv is None else argv)
    dialect = args[args.index("--dialect") + 1] if "--dialect" in args[:-1] else "claude"
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    tool = payload.get("tool_name") or ""
    read_freezes = lambda: freeze.load(freeze.FREEZE_FILE)  # noqa: E731
    command = shell_command(payload, dialect)
    if command is not None:
        try:
            reason = denial(command, shell_folder(payload, dialect), read_freezes, run_cli)
        except Exception as error:
            reason = crash_denial(command, error, read_freezes)
    else:
        try:
            reason = rollout_denial(tool, read_freezes)
        except Exception as error:  # a fault here must not let a change through
            reason = (f"Merge freeze: the freeze guard failed on `{tool}` ({error!r}), so it's "
                      "held. Ask the user before changing LaunchDarkly.")
    if not reason:
        return 0
    answer, code = verdict(reason, dialect)
    print(json.dumps(answer))
    return code


if __name__ == "__main__":
    sys.exit(main())
