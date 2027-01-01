"""Cursor is Grok Build now, and so is its folder in Flight Deck: tools/grok/.

Cursor became Grok Build on Nov 30, 2026, so tools/cursor/ is tools/grok/. Your config's
`pass_models`, the models you chose for review passes, goes by those folders' names, and one name it
doesn't know turns off the model trials in every harness.

On this machine it renames a `cursor` entry in `pass_models` to `grok`. Where you already have both,
what `grok` says wins. Running sessions need no catch-up, since the skills read your config each time.
"""

import json


def renamed(text: str) -> str:
    """@returns the config with `pass_models`' `cursor` entry under `grok`, or as it was when it has
    none or can't be read."""
    try:
        config = json.loads(text)
    except ValueError:
        return text
    models = config.get("pass_models") if isinstance(config, dict) else None
    if not isinstance(models, dict) or not isinstance(models.get("cursor"), dict) \
            or not isinstance(models.get("grok", {}), dict):
        return text
    config["pass_models"] = {
        **{name: passes for name, passes in models.items() if name != "cursor"},
        "grok": {**models["cursor"], **models.get("grok", {})}}
    return json.dumps(config, indent=2, ensure_ascii=False) + "\n"


def plan(ctx) -> list:
    """@returns the step that renames the entry, when the config has one."""
    config = ctx.local / "config.json"
    return ctx.rewrite(config, renamed, "`pass_models`, whose `cursor` is `grok` now") \
        if config.is_file() else []
