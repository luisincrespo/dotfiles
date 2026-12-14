#!/usr/bin/env bash
#
# Build the plugin bundle for upload to Devin.
#
# Uploading can't be automated — the Devin CLI installs only from a repo, a git
# URL or a local path, and the v3 API has no plugin or upload endpoints at all.
# The zip goes in by hand through Customize → Add plugin → upload. What this
# removes is every step before that one.
#
# Needed because Devin Cloud can't clone a private repo without an org admin
# granting its Git integration access. See README.md.
#
# Usage:
#   ./tools/devin/package-plugin.sh [output.zip]                 public content only
#   ./tools/devin/package-plugin.sh --with-private [output.zip]  + the private overlay
#
# Default output: dist/flight-deck-plugin.zip

set -euo pipefail
# A CDPATH would turn the `cd` that finds this script's folder into a search that prints it.
unset CDPATH

# The platform's folder: the repo itself, or a folder inside one.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

# The upload is a personal-scope plugin, so the private overlay can safely ride
# along — but only on purpose. An org-scoped upload would hand the corpus to
# everyone in the org, so this is opt-in rather than the default.
WITH_PRIVATE=0
if [[ "${1:-}" == "--with-private" ]]; then WITH_PRIVATE=1; shift; fi
# The companion sits beside the main checkout, so a worktree finds the same one.
MAIN_ROOT="$REPO_ROOT"
if common="$(git -C "$REPO_ROOT" rev-parse --git-common-dir 2>/dev/null)"; then
  MAIN_ROOT="$(cd "$REPO_ROOT" && cd "${common}/.." && pwd)"
fi
PRIVATE_ROOT="${DOTFILES_PRIVATE:-$(cd "${MAIN_ROOT}/.." && pwd)/dotfiles-private}"

OUT="${1:-${REPO_ROOT}/dist/flight-deck-plugin.zip}"
mkdir -p "$(dirname "$OUT")"
rm -f "$OUT"

# What the plugin actually needs: the manifest, the always-on rule, and the
# skills the manifest points at. Everything else here — the installer, the
# hooks — is machine setup and has no meaning in a session.
#
# No -y, deliberately: zip follows a symlink and stores what it points at. Stored
# as a link it would dangle once unpacked, since the zip carries nothing for it
# to point at.
zip -rq "$OUT" .devin-plugin AGENTS.md skills \
  -x '*/.DS_Store' '*/.git/*'

# Overlay the private tree by path correspondence, the same way install.sh does.
# Zipped from its own root so each file lands at the path the manifest expects.
if (( WITH_PRIVATE )); then
  if [[ -d "$PRIVATE_ROOT" ]]; then
    ( cd "$PRIVATE_ROOT" && zip -rq "$OUT" skills -x '*/.DS_Store' '*/.git/*' )
  else
    fail_early="no private repo at ${PRIVATE_ROOT}"
  fi
fi

# A bundle that unpacks wrong fails silently in the web UI, so check it here.
# The listing is captured once rather than piped per check: `grep -q` exits on its
# first match, which SIGPIPEs `unzip`, and pipefail then reports the whole pipeline
# as failed even though the content was right there.
fail() { printf '  \033[1;31mFAILED\033[0m %s\n' "$*" >&2; exit 1; }
listing="$(unzip -l "$OUT")"
grep -q '\.devin-plugin/plugin\.json' <<<"$listing" || fail "manifest missing"
agents="$(unzip -p "$OUT" AGENTS.md)"
[[ -n "$agents" ]] || fail "AGENTS.md empty — symlink stored as a link, not followed?"
skills=$(grep -c 'skills/[^/]*/SKILL\.md' <<<"$listing" || true)
declared=$(python3 -c "import json;print(json.load(open('.devin-plugin/plugin.json')).get('skills','skills'))")
[[ "$skills" -gt 0 ]] || fail "no SKILL.md files bundled"

[[ -n "${fail_early:-}" ]] && fail "$fail_early"
printf '\n  \033[1;32mBuilt\033[0m %s\n' "${OUT/#$HOME/~}"
printf '  %s skills from %s, plus AGENTS.md and the manifest (%s)\n' \
  "$skills" "$declared" "$(du -h "$OUT" | cut -f1 | tr -d ' ')"
if (( WITH_PRIVATE )); then
  printf '  \033[1;33mIncludes the private overlay\033[0m — upload at Personal scope only.\n\n'
else
  printf '  Public content only; --with-private adds the overlay.\n\n'
fi
cat <<'NEXT'
  Upload it: Devin → Customize → Add plugin → upload, scope Personal.
  Re-run this and re-upload after changing a skill — an uploaded bundle is a
  snapshot, not a link to this repo. Don't edit it in Devin's web editor, or
  the copy there silently stops matching what's committed here.

NEXT
