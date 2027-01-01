#!/usr/bin/env python3
"""Merge the repo's durable preferences into one of a machine's Claude Code JSON files.

Additive and key-by-key: a key named in the stable file is set, one that isn't
is left untouched, so machine-owned settings (model, modelSettings) and
anything Claude Code writes at runtime survive. Nested objects merge one level
deep, so `permissions.allow` is preserved while `permissions.defaultMode` is set.
Hooks are the exception, as each event holds a list the machine adds to: an
event's list keeps the machine's own entries and takes the stable file's in
place of those it shipped before. What it shipped is recorded beside the target
(`<target>.shipped-hooks.json`), so changing or removing a shipped hook carries
over, even out of an event the stable file no longer names, and a hook the
machine set up itself stays.

Several stable files (the repo's, then the private companion's) are merged as
one: a later file's keys win, and every file's hooks are shipped. They share that
record, so merging them one at a time would take out the hooks of the one before.

The target is replaced atomically, keeping its permissions: a running Claude
Code session reads these files at any moment, and must see the old version or
the new one, never half of one.

Usage: merge-settings.py <stable.json>... <target.json> [--dry-run]
"""
import json, sys, collections, io, os, tempfile

def copy(value):
    return json.loads(json.dumps(value))

def layered(paths):
    """Read the stable files as one: a later file's keys over an earlier one's, objects merged one
    level down, and every file's hooks."""
    merged, hooks = {}, {}
    for path in paths:
        for key, value in json.load(io.open(path, encoding='utf-8')).items():
            if key.startswith('//'):
                continue
            if key == "hooks":
                for event, entries in value.items():
                    have = hooks.setdefault(event, [])
                    have += [entry for entry in entries if entry not in have]
            elif isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = {**merged[key], **value}
            else:
                merged[key] = value
    return merged, hooks

def merge_hooks(target, want, shipped, changes):
    """Put the stable hooks in the target in place of those shipped before, keeping the rest.

    want and shipped map each event to its hook entries: the stable files' now, and those
    the last merge shipped. Changes are appended to changes, as lines to print.
    """
    hooks = target.get("hooks") if isinstance(target.get("hooks"), dict) else {}
    for event in dict.fromkeys([*shipped, *want]):
        have = hooks.get(event, [])
        kept = [e for e in have if e in want.get(event, []) or e not in shipped.get(event, [])]
        merged = kept + [copy(e) for e in want.get(event, []) if e not in kept]
        if merged != have:
            changes.append(f"hooks.{event}: {have!r} -> {merged!r}")
            if merged:
                hooks[event] = merged
            else:
                hooks.pop(event, None)
            target["hooks"] = hooks

def write_atomically(path, data):
    mode = os.stat(path).st_mode & 0o7777 if os.path.exists(path) else None
    fd, tmp = tempfile.mkstemp(prefix=f"{os.path.basename(path)}.merge-", dir=os.path.dirname(path) or ".")
    try:  # mkstemp's file is the owner's alone: the target can hold account details
        with io.open(fd, 'w', encoding='utf-8') as f:
            f.write(json.dumps(data, indent=2) + "\n")
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        os.remove(tmp)
        raise

def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    dry = '--dry-run' in sys.argv
    if len(args) < 2:
        print(__doc__); return 2
    *stable_paths, target_path = args

    stable, want_hooks = layered(stable_paths)
    if os.path.exists(target_path):
        target = json.load(io.open(target_path, encoding='utf-8'),
                           object_pairs_hook=collections.OrderedDict)
    else:
        target = collections.OrderedDict()

    shipped_path = f"{target_path}.shipped-hooks.json"
    shipped = (json.load(io.open(shipped_path, encoding='utf-8')).get("hooks", {})
               if os.path.exists(shipped_path) else {})

    changes = []
    merge_hooks(target, want_hooks, shipped, changes)
    for key, want in stable.items():
        have = target.get(key)
        if isinstance(want, dict) and isinstance(have, dict):
            for sub, subwant in want.items():          # merge one level down
                if have.get(sub) != subwant:
                    changes.append(f"{key}.{sub}: {have.get(sub)!r} -> {subwant!r}")
                    have[sub] = subwant
        elif have != want:
            changes.append(f"{key}: {have!r} -> {want!r}")
            target[key] = json.loads(json.dumps(want))  # deep copy

    if not changes:
        print("      already matches the repo's durable preferences")
    for c in changes:
        print(f"      {'would set' if dry else 'set'} {c}")
    if not dry:
        if changes:
            write_atomically(target_path, target)
        if want_hooks != shipped:
            if want_hooks:
                write_atomically(shipped_path, {"hooks": want_hooks})
            else:
                os.remove(shipped_path)
    return 0

if __name__ == '__main__':
    sys.exit(main())
