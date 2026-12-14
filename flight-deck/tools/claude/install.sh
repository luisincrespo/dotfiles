#!/usr/bin/env bash
#
# Link this repo's Claude Code config into ~/.claude.
#
# Symlinks so edits made on any machine land in the repo and can be committed.
# Anything real that would be replaced is moved into a timestamped backup first.
# Machine-specific values are NOT linked: they live in ~/.agents/local/config.json,
# which this script only ever seeds, never overwrites.
#
# Usage:
#   ./tools/claude/install.sh [--dry-run]               link the repo into ~/.claude
#   ./tools/claude/install.sh --uninstall [--dry-run]   drop the symlinks and restore the last backup

set -euo pipefail
# A CDPATH would turn the `cd` that finds this script's folder into a search that prints it.
unset CDPATH

# Two roles that used to be one directory. TOOL_DIR is this adapter — the pieces
# that only mean anything to Claude Code. REPO_ROOT holds the portable content:
# AGENTS.md and skills/, in formats other agents read natively.
TOOL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${TOOL_DIR}/../.." && pwd)"
CLAUDE_DIR="${HOME}/.claude"
# Machine-local skill config. Vendor-neutral on purpose: the values are portable
# (protected branches, verification commands), the skills reading them are portable,
# and only this installer happens to sit in the Claude adapter.
LOCAL_DIR="${HOME}/.agents/local"
# A companion repo mirroring this one's layout, holding content that must not be
# published. Sibling by convention, of the main checkout, so a worktree finds the same one;
# override with DOTFILES_PRIVATE. Absent is fine — everything still installs, just without the
# private half.
MAIN_ROOT="$REPO_ROOT"
if common="$(git -C "$REPO_ROOT" rev-parse --git-common-dir 2>/dev/null)"; then
  MAIN_ROOT="$(cd "$REPO_ROOT" && cd "${common}/.." && pwd)"
fi
# The platform's folder in the main checkout, where an install from there links: the same as
# REPO_ROOT unless this runs from a worktree.
MAIN_PLATFORM="${MAIN_ROOT}/$(git -C "$REPO_ROOT" rev-parse --show-prefix 2>/dev/null || true)"
MAIN_PLATFORM="${MAIN_PLATFORM%/}"
PRIVATE_ROOT="${DOTFILES_PRIVATE:-$(cd "${MAIN_ROOT}/.." && pwd)/dotfiles-private}"
# Links are made from ~/.claude, so a relative DOTFILES_PRIVATE would resolve from there, not from
# where install.sh ran: make it absolute when it exists.
[[ -d "$PRIVATE_ROOT" ]] && PRIVATE_ROOT="$(cd "$PRIVATE_ROOT" && pwd)"
BACKUP_DIR="${CLAUDE_DIR}/.dotfiles-backup/$(date +%Y%m%d-%H%M%S)"
# The rules, joined from this repo's and a companion's additions (below), when it has some.
JOINED_RULES="${HOME}/.agents/AGENTS.md"
DRY_RUN=0
UNINSTALL=0
TILDE='~'
# Every argument is read, in any order: reading only the first once turned
# `--uninstall --dry-run` into a real uninstall.
for arg in "$@"; do
  case "$arg" in
    --dry-run)   DRY_RUN=1 ;;
    --uninstall) UNINSTALL=1 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

log()  { printf '  %s\n' "$*"; }
run()  { if (( DRY_RUN )); then printf '  would: %s\n' "$*"; else "$@"; fi; }

# Symlink $1 -> $2, backing up an existing real file/dir at $2.
link() {
  local src="$1" dest="$2"
  if [[ -L "$dest" ]]; then
    if [[ "$(readlink "$dest")" == "$src" ]]; then
      log "ok        ${dest/#$HOME/$TILDE}"
      return
    fi
    run rm "$dest"
  elif [[ -e "$dest" ]]; then
    run mkdir -p "$BACKUP_DIR/$(dirname "${dest#"$CLAUDE_DIR"/}")"
    run mv "$dest" "$BACKUP_DIR/${dest#"$CLAUDE_DIR"/}"
    log "backed up ${dest/#$HOME/$TILDE}"
  fi
  run mkdir -p "$(dirname "$dest")"
  run ln -s "$src" "$dest"
  log "linked    ${dest/#$HOME/$TILDE}"
}

# Remove what this installer put under ~/.claude, then put the most recent backup back. Leaves
# ~/.agents/local/* itself alone — that is machine state, not repo content.
#
# Ownership is read from where a link points, never from what an entry looks like: a skill
# another tool installed as a symlink, or as a folder of symlinks, is shaped like ours and
# isn't ours to delete.
#
# The places in the main checkout it linked from before the platform moved into a folder of its
# repo count too: a link made then points there, and pruning one renamed since needs to know it.
# The rest of that repo isn't the platform's.
owned() {
  case "$1" in
    "${REPO_ROOT}"/*|"${MAIN_PLATFORM}"/*|"${PRIVATE_ROOT}"/*|"${LOCAL_DIR}/skills"/*) return 0 ;;
    "${JOINED_RULES}") return 0 ;;
    "${MAIN_ROOT}"/skills/*|"${MAIN_ROOT}"/tools/claude/skills/*|"${MAIN_ROOT}"/AGENTS.md) return 0 ;;
  esac
  return 1
}
# An overlaid skill: a real directory holding no real files, and only symlinks into the two repos.
owned_overlay() {
  local dir="$1" entry any=0
  [[ -z "$(find "$dir" -type f -print -quit 2>/dev/null)" ]] || return 1
  while IFS= read -r entry; do
    any=1
    owned "$(readlink "$entry")" || return 1
  done < <(find "$dir" -type l)
  (( any ))
}
# A dry run removes nothing, so the restore below asks this instead of the filesystem whether a
# path is free; otherwise the preview would skip every restore the real run makes.
REMOVED=$'\n'
unlink_owned() {
  run rm -rf "$1"
  REMOVED+="$1"$'\n'
  log "unlinked  ${1/#$HOME/$TILDE}${2:+ $2}"
}
free() { [[ "$REMOVED" == *$'\n'"$1"$'\n'* ]] || [[ ! -e "$1" && ! -L "$1" ]]; }

if (( UNINSTALL )); then
  (( DRY_RUN )) && echo "DRY RUN — nothing will be changed"
  echo "Unlinking Claude config from ${REPO_ROOT}"
  echo
  for target in "${CLAUDE_DIR}/skills/"* "${CLAUDE_DIR}/CLAUDE.md"; do
    if [[ -L "$target" ]]; then
      owned "$(readlink "$target")" && unlink_owned "$target"
    elif [[ -d "$target" ]] && owned_overlay "$target"; then
      unlink_owned "$target" "(overlay)"
    fi
  done

  LATEST="$(ls -1d "${CLAUDE_DIR}/.dotfiles-backup/"*/ 2>/dev/null | sort | tail -1 || true)"
  if [[ -n "$LATEST" && -d "$LATEST" ]]; then
    echo
    echo "Restoring ${LATEST/#$HOME/$TILDE}"
    if [[ -d "${LATEST}skills" ]]; then
      run mkdir -p "${CLAUDE_DIR}/skills"
      for backup in "${LATEST}skills/"*; do
        [[ -e "$backup" ]] || continue
        dest="${CLAUDE_DIR}/skills/$(basename "$backup")"
        free "$dest" || continue
        run cp -R "$backup" "$dest"
        log "restored  ${dest/#$HOME/$TILDE}"
      done
    fi
    for file in CLAUDE.md; do
      [[ -e "${LATEST}${file}" ]] && free "${CLAUDE_DIR}/${file}" || continue
      run cp -R "${LATEST}${file}" "${CLAUDE_DIR}/${file}"
      log "restored  ~/.claude/${file}"
    done
  else
    echo
    log "no backup found — nothing to restore"
  fi
  echo
  echo "Done. Restart Claude Code."
  exit 0
fi

(( DRY_RUN )) && echo "DRY RUN — nothing will be changed"
echo "Linking Claude config from ${REPO_ROOT}"

# A breaking change upstream (a skill renamed, say) comes with a migration that brings this machine's
# own files along: the companion's folders, the config, the paths outside the repos. Installing
# before it runs would link the new names and leave the companion's files under the old ones out.
if [[ -x "${REPO_ROOT}/bin/flight-deck" ]] && command -v python3 >/dev/null 2>&1; then
  if ! pending="$("${REPO_ROOT}/bin/flight-deck" migrate --check 2>&1)"; then
    printf '\n%s\n' "$pending" >&2
    if (( DRY_RUN )); then
      log "(a dry run carries on; a real one stops here)"
    else
      echo "Nothing installed: catch up first." >&2
      exit 1
    fi
  fi
fi

echo
echo "Skills:"
# A skill the private repo also carries is assembled file-by-file, so the private
# half never has to sit inside the public checkout — where one missed .gitignore
# entry would publish it, and no leak check would catch it, the corpus being
# anonymized by design. A public-only skill stays a single directory symlink.
overlay() {
  local root="$1" name="$2" dest="${CLAUDE_DIR}/skills/$2" src rel
  if [[ -L "$dest" ]]; then
    run rm "$dest"
  elif [[ -d "$dest" ]]; then
    if [[ -n "$(find "$dest" -type f -not -type l -print -quit 2>/dev/null)" ]]; then
      run mkdir -p "$BACKUP_DIR/$(dirname "${dest#"$CLAUDE_DIR"/}")"
      run mv "$dest" "$BACKUP_DIR/${dest#"$CLAUDE_DIR"/}"
      log "backed up ${dest/#$HOME/$TILDE} (held real files)"
    else
      run rm -rf "$dest"
    fi
  fi
  for src in "${REPO_ROOT}/${root}/$name" "${PRIVATE_ROOT}/${root}/$name"; do
    [[ -d "$src" ]] || continue
    while IFS= read -r rel; do
      run mkdir -p "$dest/$(dirname "$rel")"
      run ln -sfn "$src/$rel" "$dest/$rel"
    done < <(cd "$src" && find . -type f | sed 's|^\./||')
  done
  log "overlaid  ${dest/#$HOME/$TILDE}"
}

if [[ -d "$PRIVATE_ROOT" ]]; then
  log "private   ${PRIVATE_ROOT/#$HOME/$TILDE}"
else
  log "private   none found — public content only"
  log "          to make it yours: a repo at ${PRIVATE_ROOT/#$HOME/$TILDE} (or DOTFILES_PRIVATE)"
  log "          holding your own personal-layer files, at the paths ${REPO_ROOT/#$HOME/$TILDE}/README.md's \"Make it yours\" lists"
fi

# Two skill roots, installed side by side. skills/ is portable: every harness reads it,
# and the Devin plugin packages it. tools/claude/skills/ holds skills whose whole purpose
# is a Claude Code mechanism, so only this adapter installs them. The private repo mirrors
# both paths. Both land in ~/.claude/skills/, so a name used in both roots would collide.
seen=" "
for root in skills tools/claude/skills; do
  for skill in "$REPO_ROOT/$root"/*/; do
    [[ -d "$skill" ]] || continue
    name="$(basename "$skill")"
    case "$seen" in
      *" $name "*) echo "skill '${name}' exists in more than one skill root; rename one" >&2; exit 1 ;;
    esac
    seen+="$name "
    if [[ -d "${PRIVATE_ROOT}/${root}/${name}" ]]; then
      overlay "$root" "$name"
    else
      link "${skill%/}" "${CLAUDE_DIR}/skills/${name}"
    fi
  done
done

# Employer- and project-specific skills: ~/.agents/local/skills/<project>/<skill>/. They name
# buckets, paths and tickets, so neither repo can hold them: the public one publishes, and the
# private one's leak guard blocks employer terms by design. Machine-local like the rest of
# ~/.agents/local/, and linked in beside the others, under the same no-collision rule.
for skill in "${LOCAL_DIR}"/skills/*/*/; do
  [[ -f "${skill}SKILL.md" ]] || continue
  name="$(basename "$skill")"
  case "$seen" in
    *" $name "*) echo "skill '${name}' exists in more than one skill root; rename one" >&2; exit 1 ;;
  esac
  seen+="$name "
  link "${skill%/}" "${CLAUDE_DIR}/skills/${name}"
done

# What an earlier install linked under a name no root has now: a skill renamed or removed upstream.
# Only what points into the two repos or the project skills goes, so another tool's skills stay.
for target in "${CLAUDE_DIR}/skills/"*; do
  name="$(basename "$target")"
  case "$seen" in *" $name "*) continue ;; esac
  if [[ -L "$target" ]]; then
    owned "$(readlink "$target")" && [[ ! -e "$target" ]] || continue
    run rm "$target"
    log "pruned    ${target/#$HOME/$TILDE} (no longer shipped)"
  elif [[ -d "$target" ]] && owned_overlay "$target"; then
    run rm -rf "$target"
    log "pruned    ${target/#$HOME/$TILDE} (no longer shipped)"
  fi
done

# A companion folder for a skill no root ships is never installed: an override of a skill since
# renamed or removed, most likely, which would otherwise go quietly unread.
for root in skills tools/claude/skills; do
  for skill in "${PRIVATE_ROOT}/${root}"/*/; do
    [[ -d "$skill" ]] || continue
    name="$(basename "$skill")"
    [[ -d "${REPO_ROOT}/${root}/${name}" ]] && continue
    log "SKIPPED   ${PRIVATE_ROOT/#$HOME/$TILDE}/${root}/${name}: no such skill here (renamed? \`flight-deck changes\`)"
  done
done

echo
echo "Config:"
# A companion adds to this repo's rules; it can't replace them, since the skills lean on them and
# cite some by number. Its AGENTS.yours.md is joined after them into ~/.agents/AGENTS.md, so this
# repo's later rules still arrive. An AGENTS.md of its own isn't read (migration 0009).
rules="${REPO_ROOT}/AGENTS.md"
if [[ -f "${PRIVATE_ROOT}/AGENTS.md" ]]; then
  log "SKIPPED   ${PRIVATE_ROOT/#$HOME/$TILDE}/AGENTS.md: rules of yours go in AGENTS.yours.md, after these"
fi
if [[ -f "${PRIVATE_ROOT}/AGENTS.yours.md" ]]; then
  rules="${JOINED_RULES}"
  if (( DRY_RUN )); then
    log "would: join AGENTS.md and the companion's AGENTS.yours.md into ${JOINED_RULES/#$HOME/$TILDE}"
  else
    mkdir -p "$(dirname "$JOINED_RULES")"
    {
      printf '<!-- Joined by tools/claude/install.sh from %s and %s, on every install.\n' \
        "${REPO_ROOT}/AGENTS.md" "${PRIVATE_ROOT}/AGENTS.yours.md"
      printf '     Edit those, not this: this file is rebuilt from them. -->\n\n'
      cat "${REPO_ROOT}/AGENTS.md"
      printf '\n'
      cat "${PRIVATE_ROOT}/AGENTS.yours.md"
    } > "${JOINED_RULES}.tmp"
    mv "${JOINED_RULES}.tmp" "$JOINED_RULES"
    log "joined    ${JOINED_RULES/#$HOME/$TILDE}: this repo's rules, then the companion's"
  fi
fi
link "$rules" "${CLAUDE_DIR}/CLAUDE.md"

# settings.json is NOT linked — Claude Code rewrites it at runtime, so the machine
# owns the file. The repo's durable preferences are merged into it key-by-key;
# volatile keys (model, modelSettings) are never touched. See settings.stable.json.
# A symlink here is legacy, from an install before settings became machine-owned.
# Replace it with a real file, preserving the content it currently resolves to.
if [[ -L "${CLAUDE_DIR}/settings.json" ]]; then
  legacy="$(cat "${CLAUDE_DIR}/settings.json")"
  run rm "${CLAUDE_DIR}/settings.json"
  (( DRY_RUN )) || printf '%s\n' "$legacy" > "${CLAUDE_DIR}/settings.json"
  log "unlinked  ~/.claude/settings.json — now machine-owned, content preserved"
fi

# Each preference file is merged in layers: this repo's, then a private companion's on top, key
# by key, so the companion only names the keys it wants different. A dry run previews each layer
# against the result of the ones before it, as the real run applies them.
merge_layers() {
  local file="$1" target="$2" layer tmp
  local layers=("${TOOL_DIR}/${file}")
  [[ -f "${PRIVATE_ROOT}/tools/claude/${file}" ]] && layers+=("${PRIVATE_ROOT}/tools/claude/${file}")
  if (( DRY_RUN )); then
    tmp="$(mktemp)"
    cp "$target" "$tmp" 2>/dev/null || printf '{}\n' > "$tmp"
    for layer in "${layers[@]}"; do
      python3 "${TOOL_DIR}/merge-settings.py" "$layer" "$tmp" --dry-run
      python3 "${TOOL_DIR}/merge-settings.py" "$layer" "$tmp" >/dev/null
    done
    rm -f "$tmp"
  else
    for layer in "${layers[@]}"; do
      python3 "${TOOL_DIR}/merge-settings.py" "$layer" "$target"
    done
  fi
  (( ${#layers[@]} > 1 )) && log "          with the private companion's ${file} on top"
  return 0
}

if command -v python3 >/dev/null 2>&1; then
  log "merging   durable preferences into ~/.claude/settings.json"
  merge_layers settings.stable.json "${CLAUDE_DIR}/settings.json"

  # Global config is Claude Code's own state file, so it's merged only once Claude Code has
  # created it: seeding it here with a lone key would come before onboarding ever ran.
  if [[ -f "${HOME}/.claude.json" ]]; then
    log "merging   durable global preferences into ~/.claude.json"
    merge_layers global.stable.json "${HOME}/.claude.json"
  else
    log "SKIPPED   global merge — no ~/.claude.json until Claude Code's first run; re-run after it"
  fi
else
  log "SKIPPED   settings merge — python3 not found; copy settings.stable.json and global.stable.json by hand"
fi

echo
echo "Machine-local overrides:"
run mkdir -p "${LOCAL_DIR}"
run cp "${REPO_ROOT}/local/config.example.json" "${LOCAL_DIR}/config.example.json"
log "copied    ~/.agents/local/config.example.json"
if [[ -e "${LOCAL_DIR}/config.json" ]]; then
  log "kept      ~/.agents/local/config.json (already present, left untouched)"
else
  run cp "${REPO_ROOT}/local/config.example.json" "${LOCAL_DIR}/config.json"
  log "seeded    ~/.agents/local/config.json — fill in this machine's values"
fi

run cp "${REPO_ROOT}/local/commit-denylist.example.txt" "${LOCAL_DIR}/commit-denylist.example.txt"
log "copied    ~/.agents/local/commit-denylist.example.txt"
if [[ -e "${LOCAL_DIR}/commit-denylist.txt" ]]; then
  log "kept      ~/.agents/local/commit-denylist.txt (already present, left untouched)"
else
  run cp "${REPO_ROOT}/local/commit-denylist.example.txt" "${LOCAL_DIR}/commit-denylist.txt"
  log "seeded    ~/.agents/local/commit-denylist.txt — add this employer's terms"
fi

run cp "${REPO_ROOT}/local/placeholder-roster.example.txt" "${LOCAL_DIR}/placeholder-roster.example.txt"
log "copied    ~/.agents/local/placeholder-roster.example.txt"
if [[ -e "${LOCAL_DIR}/placeholder-roster.txt" ]]; then
  log "kept      ~/.agents/local/placeholder-roster.txt (already present, left untouched)"
else
  run cp "${REPO_ROOT}/local/placeholder-roster.example.txt" "${LOCAL_DIR}/placeholder-roster.txt"
  log "seeded    ~/.agents/local/placeholder-roster.txt — add your own name"
fi

echo
echo "Leak guard:"
# Git reads a relative hooks path from the top of the repo, and the platform may be a folder of it.
# Then a `.githooks` at the top that leads to the platform's is the path to set: checked out there, a
# commit from before the platform had a folder has its own hooks at that path.
HOOKS_PATH="$(git -C "${REPO_ROOT}" rev-parse --show-prefix 2>/dev/null || true).githooks"
HOOKS_TOP="$(git -C "${REPO_ROOT}" rev-parse --show-toplevel 2>/dev/null || true)"
OWN_HOOKS="$(cd "${REPO_ROOT}/.githooks" 2>/dev/null && pwd -P || true)"
if [[ -n "$HOOKS_TOP" && -n "$OWN_HOOKS" \
      && "$(cd "${HOOKS_TOP}/.githooks" 2>/dev/null && pwd -P)" == "$OWN_HOOKS" ]]; then
  HOOKS_PATH=".githooks"
fi
if [[ "$(git -C "${REPO_ROOT}" config --get core.hooksPath 2>/dev/null || true)" == "$HOOKS_PATH" ]]; then
  log "ok        core.hooksPath already set to ${HOOKS_PATH}"
else
  run git -C "${REPO_ROOT}" config core.hooksPath "$HOOKS_PATH"
  log "enabled   pre-commit leak guard (core.hooksPath = ${HOOKS_PATH})"
fi

# Commits here travel, so the identity must too. A work address in a commit header
# is published with the repo and can only be removed by rewriting every sha after
# it, so this repo gets GitHub's no-reply address. The global identity is left
# alone — work repos should keep committing as you.
echo
echo "Commit identity:"
if [[ -n "$(git -C "${REPO_ROOT}" config --local --get user.email 2>/dev/null || true)" ]]; then
  log "ok        repo-local identity already set"
elif command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
  NOREPLY="$(gh api user --jq '"\(.id)+\(.login)@users.noreply.github.com"' 2>/dev/null || true)"
  if [[ -n "$NOREPLY" ]]; then
    run git -C "${REPO_ROOT}" config user.email "$NOREPLY"
    log "set       repo-local identity to ${NOREPLY}"
  else
    log "SKIPPED   repo-local identity — could not read the GitHub account"
  fi
else
  log "SKIPPED   repo-local identity — gh not authenticated; set user.email by hand"
fi

# The private repo holds the voice corpus — precisely what the person check exists
# for — so it needs the same guard. Rather than maintain two copies, the public
# repo's hooks are authoritative and copied in on every install, so they can't drift.
#
# A repo of its own is asked of git, not read off a .git directory: in a worktree or a submodule
# .git is a file, and that test skipped this whole block without a word, guard and identity both.
# The toplevel check keeps a plain directory that happens to sit inside another repo out.
private_repo() {
  local top
  top="$(git -C "$PRIVATE_ROOT" rev-parse --show-toplevel 2>/dev/null)" || return 1
  [[ "$top" == "$(cd "$PRIVATE_ROOT" && pwd -P)" ]]
}
if [[ -d "$PRIVATE_ROOT" ]]; then
  echo
  echo "Private repo:"
fi
if [[ -d "$PRIVATE_ROOT" ]] && private_repo; then
  run mkdir -p "${PRIVATE_ROOT}/.githooks"
  run cp "${REPO_ROOT}/.githooks/"* "${PRIVATE_ROOT}/.githooks/"
  run git -C "$PRIVATE_ROOT" config core.hooksPath .githooks
  log "synced    hooks from this repo (authoritative copy)"
  # The one thing the shared hooks treat differently: voice examples are refused in any repo
  # that doesn't carry this mark, so only the companion may hold them.
  run git -C "$PRIVATE_ROOT" config flight-deck.role private
  log "marked    as the private companion (flight-deck.role = private)"
  # The mark's old name. The hooks copied above read both, so it can go.
  if git -C "$PRIVATE_ROOT" config --local --get dotfiles.role >/dev/null 2>&1; then
    run git -C "$PRIVATE_ROOT" config --local --unset dotfiles.role
    log "removed   the mark's old name, dotfiles.role"
  fi
  if [[ -z "$(git -C "$PRIVATE_ROOT" config --local --get user.email 2>/dev/null || true)" ]]; then
    EMAIL="$(git -C "$REPO_ROOT" config --local --get user.email 2>/dev/null || true)"
    if [[ -n "$EMAIL" ]]; then
      run git -C "$PRIVATE_ROOT" config user.email "$EMAIL"
      log "set       repo-local identity to match this repo"
    fi
  else
    log "ok        repo-local identity already set"
  fi
elif [[ -d "$PRIVATE_ROOT" ]]; then
  log "SKIPPED   ${PRIVATE_ROOT/#$HOME/$TILDE} isn't a git checkout of its own — no leak guard set up"
fi

echo
if [[ -d "$BACKUP_DIR" ]]; then
  echo "Replaced files are in ${BACKUP_DIR/#$HOME/$TILDE}"
fi
echo "Done. Restart Claude Code to pick up the skills."
