"""Gemini CLI, as `flight-deck start` and the installer know it: none of its session operations is written."""

import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent.parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))
from session_ops import Sessions  # noqa: E402

COMMAND = "gemini"
"""The command that says Gemini CLI is installed."""


class Harness(Sessions):
    """Gemini CLI, with nothing of its own."""

    harness = "Gemini CLI"
    folders = (".gemini",)
    rules_file = ".gemini/AGENTS.md"
