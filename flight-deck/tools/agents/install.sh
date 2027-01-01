#!/usr/bin/env bash
#
# Expose what the Claude installer assembled to the harnesses that read the cross-vendor
# locations: Codex, Gemini CLI and Grok Build.
#
#   ~/.agents/skills/<name>  -> ~/.claude/skills/<name>   Codex, Gemini CLI, Grok Build
#   ~/.codex/AGENTS.md       -> ~/.claude/CLAUDE.md       Codex, when ~/.codex exists
#   ~/.gemini/AGENTS.md      -> ~/.claude/CLAUDE.md       Gemini CLI, when ~/.gemini exists
#                                                         and so on, for each `rules_file` a
#                                                         tools/<harness>/sessions.py names
#   ~/.gemini/settings.json  merged from tools/gemini/settings.stable.json
#
# Run tools/claude/install.sh first. It assembles the skills (the private overlay and project
# skills included) and picks the rules file; this links to what it made, so one install serves
# every harness and an edit through any of them lands back in the repo.
#
# Usage:
#   ./tools/agents/install.sh [--dry-run]               link
#   ./tools/agents/install.sh --uninstall [--dry-run]   remove those links, restore the last backup

set -euo pipefail
# A CDPATH would turn the `cd` that finds this script's folder into a search that prints it.
unset CDPATH

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# The companion sits beside the main checkout, so a worktree finds the same one.
MAIN_ROOT="$REPO_ROOT"
if common="$(git -C "$REPO_ROOT" rev-parse --git-common-dir 2>/dev/null)"; then
  MAIN_ROOT="$(cd "$REPO_ROOT" && cd "${common}/.." && pwd)"
fi
PRIVATE_ROOT="${DOTFILES_PRIVATE:-$(cd "${MAIN_ROOT}/.." && pwd)/dotfiles-private}"
[[ -d "$PRIVATE_ROOT" ]] && PRIVATE_ROOT="$(cd "$PRIVATE_ROOT" && pwd)"
CLAUDE_DIR="${HOME}/.claude"
AGENTS_DIR="${HOME}/.agents"
LOCAL_DIR="${AGENTS_DIR}/local"
BACKUP_DIR="${AGENTS_DIR}/.dotfiles-backup/$(date +%Y%m%d-%H%M%S)"
TILDE='~'
DRY_RUN=0
UNINSTALL=0
for arg in "$@"; do
  case "$arg" in
    --dry-run)   DRY_RUN=1 ;;
    --uninstall) UNINSTALL=1 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

log() { printf '  %s\n' "$*"; }
run() { if (( DRY_RUN )); then printf '  would: %s\n' "$*"; else "$@"; fi; }
short() { printf '%s' "${1/#$HOME/$TILDE}"; }

# A skill in ~/.claude/skills is ours when it, or its SKILL.md in an overlaid one, points into
# the repos or the project skills. Another tool's skill there is left out.
ours() {
  local entry="$1" target
  if [[ -L "$entry" ]]; then
    target="$(readlink "$entry")"
  elif [[ -L "$entry/SKILL.md" ]]; then
    target="$(readlink "$entry/SKILL.md")"
  elif [[ -L "$entry/harness.md" ]]; then  # the shared files, overlaid
    target="$(readlink "$entry/harness.md")"
  else
    return 1
  fi
  case "$target" in
    # Claude Code mechanisms (fd-respawn, fd-eod): nothing for another harness to fall back to.
    "${REPO_ROOT}"/tools/claude/*|"${PRIVATE_ROOT}"/tools/claude/*) return 1 ;;
    "${REPO_ROOT}"/*|"${PRIVATE_ROOT}"/*|"${LOCAL_DIR}/skills"/*) return 0 ;;
  esac
  return 1
}

# A link this installer made points into ~/.claude, by construction.
made_here() { [[ -L "$1" && "$(readlink "$1")" == "${CLAUDE_DIR}/"* ]]; }

# Link $1 -> $2. A real file in the way is backed up; a link someone else made is left alone.
link() {
  local src="$1" dest="$2" name
  if [[ -L "$dest" ]]; then
    if [[ "$(readlink "$dest")" == "$src" ]]; then
      log "ok        $(short "$dest")"
      return
    fi
    if ! made_here "$dest"; then
      log "SKIPPED   $(short "$dest"): another tool's link is there"
      return
    fi
    run rm "$dest"
  elif [[ -d "$dest" ]]; then
    log "SKIPPED   $(short "$dest"): a real folder is there; move it to install this one"
    return
  elif [[ -e "$dest" ]]; then
    name="${dest#"$HOME"/}"
    run mkdir -p "$BACKUP_DIR/$(dirname "$name")"
    run mv "$dest" "$BACKUP_DIR/$name"
    log "backed up $(short "$dest")"
  fi
  run mkdir -p "$(dirname "$dest")"
  run ln -s "$src" "$dest"
  log "linked    $(short "$dest")"
}

# Where each harness reads its rules, as its tools/<harness>/sessions.py says.
RULES=()
while IFS= read -r rules; do
  RULES+=("$rules")
done < <(sed -n 's/^ *rules_file = "\(..*\)"$/\1/p' "${REPO_ROOT}"/tools/*/sessions.py)

if (( UNINSTALL )); then
  (( DRY_RUN )) && echo "DRY RUN — nothing will be changed"
  for entry in "${AGENTS_DIR}/skills/"* "${RULES[@]/#/${HOME}/}"; do
    if made_here "$entry"; then
      run rm "$entry"
      log "unlinked  $(short "$entry")"
    fi
  done
  LATEST="$(ls -1d "${AGENTS_DIR}/.dotfiles-backup/"*/ 2>/dev/null | sort | tail -1 || true)"
  for rules in "${RULES[@]}"; do
    [[ -n "$LATEST" && -e "${LATEST}${rules}" && ! -e "${HOME}/${rules}" ]] || continue
    run cp "${LATEST}${rules}" "${HOME}/${rules}"
    log "restored  ~/${rules}"
  done
  log "~/.gemini/settings.json keeps context.fileName and the freeze hook: remove them by hand"
  echo
  echo "Done. Restart each harness."
  exit 0
fi

[[ -d "${CLAUDE_DIR}/skills" && -e "${CLAUDE_DIR}/CLAUDE.md" ]] || {
  echo "Run tools/claude/install.sh first: this links to what it assembles." >&2
  exit 1
}

(( DRY_RUN )) && echo "DRY RUN — nothing will be changed"
echo "Skills, in ~/.agents/skills, which harnesses other than Claude Code read:"
for entry in "${CLAUDE_DIR}/skills/"*; do
  # fd-refs is no skill: it holds the files the skills share, which they read beside their own folder.
  [[ -f "$entry/SKILL.md" || "${entry##*/}" == fd-refs ]] && ours "$entry" || continue
  link "$entry" "${AGENTS_DIR}/skills/$(basename "$entry")"
done
# A skill renamed or removed since the last install leaves a link to nothing.
for entry in "${AGENTS_DIR}/skills/"*; do
  if made_here "$entry" && [[ ! -e "$entry" ]]; then
    run rm "$entry"
    log "pruned    $(short "$entry")"
  fi
done

echo
echo "Rules:"
for rules in "${RULES[@]}"; do
  harness_dir="${HOME}/${rules%/*}"
  if [[ -d "$harness_dir" ]]; then
    link "${CLAUDE_DIR}/CLAUDE.md" "${HOME}/${rules}"
  else
    log "skipped   ~/${rules}: $(short "$harness_dir") doesn't exist, so that harness isn't installed"
  fi
done

if [[ -d "${HOME}/.gemini" ]]; then
  echo
  echo "Gemini CLI settings:"
  if command -v python3 >/dev/null; then
    python3 "${REPO_ROOT}/tools/claude/merge-settings.py" "${REPO_ROOT}/tools/gemini/settings.stable.json" \
      "${HOME}/.gemini/settings.json" $( (( DRY_RUN )) && echo --dry-run )
  else
    log "SKIPPED   no python3: copy tools/gemini/settings.stable.json's keys by hand"
  fi
fi

echo
echo "Done. Codex and Grok Build's app take a hook by hand (tools/codex/README.md, tools/grok/README.md)."
