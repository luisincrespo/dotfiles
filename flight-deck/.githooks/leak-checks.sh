#!/usr/bin/env bash
#
# Patterns shared by the two leak-guard hooks. Sourced, never executed.
#
#   pre-commit  scans what a commit CHANGES (its added lines)
#   commit-msg  scans what a commit SAYS about it (the message)
#
# Both are equally public once pushed, so both get the same checks. They live
# here so the pattern list can't drift between the two.
#
# Callers: set FOUND=0, call `scan_common "<text>"`, then on FOUND call
# `leak_blocked "<noun>"` and exit 1.
#
# Two levels, by the repo's role. Credentials, secret files, real addresses and
# internal hosts are refused in every repo. The private companion holds personal
# examples, so what is only a problem in public (home paths, ticket ids, dated
# stories, the denylist) is refused in the public repo alone.

DENYLIST="${HOME}/.agents/local/commit-denylist.txt"

# install.sh marks the companion with `flight-deck.role = private`. Any repo without
# the mark counts as public, so a lost mark refuses more, never publishes more. Its
# old name, `dotfiles.role`, still counts: a pull can bring these hooks to the
# companion before the install that renames its mark.
MARK="$(git config --local --get flight-deck.role 2>/dev/null \
  || git config --local --get dotfiles.role 2>/dev/null || true)"
if [[ "$MARK" == "private" ]]; then
  ROLE=private
else
  ROLE=public
fi

report() {
  local label="$1" hits="$2"
  printf '\n  \033[1;31m%s\033[0m\n' "$label"
  printf '%s\n' "$hits" | sed 's/^/    /' | head -10
  FOUND=1
}

# check <label> <pattern> [exclude-pattern] [case]
#   case = "cs" for case-sensitive (default is case-insensitive).
# POSIX ERE only (macOS grep has no -P), so exclusions are a second pass.
# Reads $SCAN, set by scan_common.
check() {
  local label="$1" pattern="$2" exclude="${3:-}" case="${4:-ci}"
  local flags="-E" vflags="-vE"
  if [[ "$case" != "cs" ]]; then flags="-iE"; vflags="-ivE"; fi
  local hits
  hits="$(printf '%s\n' "$SCAN" | grep $flags "$pattern" || true)"
  [[ -n "$hits" && -n "$exclude" ]] && hits="$(printf '%s\n' "$hits" | grep $vflags "$exclude" || true)"
  [[ -n "$hits" ]] && report "$label" "$hits"
}

# `git@host.tld`, with or without a trailing `:path`, is an SSH remote rather than an
# address — `git clone git@github.com:owner/repo` and `ssh -T git@github.com` both. Blank
# it out rather than excluding the whole line, so a real address beside one still gets
# caught. The leading-character guard keeps `build-git@vendor.com` a real address.
normalize_ssh_remotes() {
  sed -E \
    -e 's|^git@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|<ssh-remote>|g' \
    -e 's|([^A-Za-z0-9._%+-])git@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\1<ssh-remote>|g'
}

# Everything that must not travel between machines or employers, regardless of
# whether it appears in a diff or in a message.
scan_common() {
  SCAN="$1"
  [[ -z "$SCAN" ]] && return 0

  check "Credential or token" \
    '(ghp|gho|ghs|ghu)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{15,}|sk-ant-[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY|Authorization: *Bearer +[A-Za-z0-9._-]{20,}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|hooks\.slack\.com/services/[A-Za-z0-9/]{20,}|AIza[0-9A-Za-z_-]{35}|(sk|rk)_live_[0-9A-Za-z]{16,}|npm_[A-Za-z0-9]{36}'

  # A password written into a URL. Placeholders (`<password>`, `${VAR}`, `****`, `password`) are
  # blanked out first, as ticket ids are below, so a real one beside one still gets caught.
  local scan_all="$SCAN"
  SCAN="$(printf '%s\n' "$SCAN" | sed -E 's#(://[^/[:space:]:@]+):(<[^>[:space:]]*>|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\*+|x+|X+|password|pass|secret|token)@#\1:<placeholder>@#g')"
  check "Password in a URL" \
    '[A-Za-z][A-Za-z0-9+.-]*://[^/[:space:]:@]+:[^/[:space:]@<]+@'
  SCAN="$scan_all"

  check "Real email address" \
    '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' \
    '@(example\.(com|org|net)|acme-org)|noreply@|@users\.noreply\.github\.com'

  check "Internal hostname" \
    '[A-Za-z0-9-]+\.(internal|corp|intranet|lan)\b|(sonar|sonarqube|gitlab|jira|jenkins|artifactory|grafana|confluence)\.[A-Za-z0-9-]+\.[A-Za-z]{2,}'

  check_denylist

  # The rest is only a problem in public: the companion's personal examples may name both.
  [[ "$ROLE" == "public" ]] || return 0

  check "Absolute home path" \
    '/(Users|home)/[A-Za-z0-9._-]+/'

  # Ticket ids: ABC- is the documented placeholder prefix. Standard names share the
  # shape (UTF-16, ISO-8601, SHA-256, CVE-…, RFC-…), so they're blanked out first
  # rather than excluded by line, which would let a real id beside one through.
  local scan_all="$SCAN"
  SCAN="$(printf '%s\n' "$SCAN" | sed -E 's/(^|[^A-Za-z0-9])(UTF|ISO|SHA|CVE|RFC)-[0-9]+/\1<standard>/g')"
  check "Real-looking ticket id (use ABC-1234 as the placeholder)" \
    '(^|[^A-Za-z0-9])[A-Z]{2,}-[0-9]+' \
    '(^|[^A-Za-z0-9])ABC-[0-9]+' \
    cs
  SCAN="$scan_all"
}

# Machine-local company terms — employer, product and service names. Optional: with no list, the
# checks above still run. A term is refused in the public repo; one written as `!term` is refused
# in the private companion too, for what mustn't leave work even into a private repo.
check_denylist() {
  [[ -r "$DENYLIST" ]] || return 0
  local terms term hits
  terms="$(grep -vE '^\s*(#|$)' "$DENYLIST" | sed 's/[[:space:]]*$//' || true)"
  [[ -n "$terms" ]] || return 0
  while IFS= read -r term; do
    if [[ "$term" == '!'* ]]; then
      term="$(printf '%s' "${term#!}" | sed 's/^[[:space:]]*//')"
    elif [[ "$ROLE" != "public" ]]; then
      continue
    fi
    [[ -z "$term" ]] && continue
    hits="$(printf '%s\n' "$SCAN" | grep -iF -- "$term" || true)"
    [[ -n "$hits" ]] && report "Denylisted term: ${term}" "$hits"
  done <<< "$terms"
}

# Commit author and committer identities.
#
# These are published with the repo and no content scan reaches them — they live in
# commit headers, not in any file — so they need their own pass. The blanket email
# rule is deliberately NOT applied: an identity is an address by construction, so it
# would flag every commit ever made and mean nothing. What matters is an address that
# carries an employer name or an internal host.
scan_identity() {
  SCAN="$1"
  [[ -z "$SCAN" ]] && return 0

  check "Internal hostname in a commit identity" \
    '[A-Za-z0-9-]+\.(internal|corp|intranet|lan)\b'

  check_denylist
}

# A month and day with no year, the way a story of what happened dates itself. Public files state
# rules and their reasons, never stories, so the shape alone is enough. A full date (a fact's
# provenance, "checked on Dec 10, 2026") passes. Files only: `pre-commit` runs it, the public repo
# alone.
scan_dates() {
  [[ "$ROLE" == "public" ]] || return 0
  SCAN="$1"
  [[ -z "$SCAN" ]] && return 0
  local months='(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?'
  SCAN="$(printf '%s\n' "$SCAN" | sed -E "s/${months} [0-9]{1,2},? [0-9]{4}/<dated>/g")"
  check "Date without a year" \
    "(^|[^A-Za-z])${months} [0-9]{1,2}([^0-9]|\$)" '' cs
}

# Files that hold secrets or raw work data by what they are, whatever lines they add: env files,
# private keys, browser captures, logs and data dumps. Refused in every repo, the companion too.
# Takes the staged paths, one a line.
scan_secret_files() {
  local hits
  hits="$(printf '%s\n' "$1" \
    | grep -E '(^|/)(\.env(\.[^/]*)?|id_(rsa|dsa|ecdsa|ed25519)(_[^/]*)?|[^/]*\.(pem|key|p12|pfx|jks|keystore|kdbx|har|log|csv|tsv|sql|dump|db|sqlite|sqlite3))$' \
    | grep -vE '(^|/)\.env\.(example|sample|template)$' || true)"
  [[ -n "$hits" ]] && report "Secret or raw-data file" "$hits"
}

leak_blocked() {
  local what="${1:-lines}"
  cat <<MSG

  ────────────────────────────────────────────────────────────────
  Commit blocked: this repo is portable, so the ${what} above would
  follow you to another machine or employer.

  Fix the content, or if it is a false positive:
      git commit --no-verify

  Company-specific terms are read from:
      ~/.agents/local/commit-denylist.txt
  ────────────────────────────────────────────────────────────────

MSG
}
