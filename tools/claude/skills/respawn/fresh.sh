#!/usr/bin/env bash
#
# Continue a background Claude Code session as a fresh copy: a new session that resumes the same
# conversation (`claude --bg --resume <id> --fork-session`), so the agents list shows it as active
# again. The copy starts with a prompt to take over, as fresh.md's Pickup says: it copies the
# handoff note, stops and removes the old session, takes its name and re-arms its work.
#
# Forks from the session's launch folder when Claude Code trusts it, else from its current
# folder; a fork from an untrusted folder is refused.
#
# Usage:
#   fresh.sh                 the session running this script ($CLAUDE_JOB_DIR)
#   fresh.sh <id or name>    another background session
# The last line says how it went:
#   FRESH STARTED <new id> ...  the copy is up, with its pickup prompt
#   FRESH UNCONFIRMED ...       it started, but didn't show in `claude agents` in time
#   FRESH FAILED: <why>         nothing was started

set -uo pipefail

target="${1:-}"
if [[ -z "${target}" ]]; then
  if [[ -z "${CLAUDE_JOB_DIR:-}" ]]; then
    echo "FRESH FAILED: no session given, and CLAUDE_JOB_DIR is unset"
    exit 1
  fi
  target="$(basename "${CLAUDE_JOB_DIR}")"
fi

# id, session id, name and a trusted folder to fork from, tab-separated, for the one background
# session whose id or name is $target.
info="$(claude agents --json --all 2>/dev/null | python3 -I -c '
import json, os, sys
target = sys.argv[1]
rows = [r for r in json.load(sys.stdin)
        if r.get("kind") == "background" and target in (r.get("id"), r.get("name"))]
if len(rows) != 1:
    sys.exit(0)
row = rows[0]
projects = json.load(open(os.path.expanduser("~/.claude.json"))).get("projects", {})
def trusted(folder):
    return bool(folder) and projects.get(folder, {}).get("hasTrustDialogAccepted") is True
launch = ""
try:
    with open(os.path.expanduser("~/.claude/jobs/%s/state.json" % row["id"])) as f:
        launch = json.load(f).get("cwd", "")
except OSError:
    pass
folder = next((d for d in (launch, row.get("cwd")) if trusted(d)), "-")
print("\t".join([row["id"], row["sessionId"], row.get("name") or row["id"], folder]))
' "${target}")"

if [[ -z "${info}" ]]; then
  echo "FRESH FAILED: no single background session has the id or name '${target}'"
  exit 1
fi
IFS=$'\t' read -r id sid name folder <<<"${info}"
if [[ "${folder}" == "-" ]]; then
  echo "FRESH FAILED: Claude Code trusts neither session ${id}'s launch folder nor its current one. From a terminal in a trusted folder, run: claude --bg --resume ${sid} --fork-session"
  exit 1
fi

note="${HOME}/.claude/jobs/${id}/tmp/respawn-handoff.md"
if [[ -f "${note}" ]]; then
  about_note="Its handoff note is ${note}."
else
  about_note="It left no handoff note, so rebuild what to re-arm from your own history."
fi
prompt="You are a fresh copy of background session ${name} (${id}), started by the respawn skill's --fresh mode because the agents list showed it as completed. ${about_note} Follow that skill's fresh.md, Pickup, with ${id} as the old session."

if ! out="$(cd "${folder}" && claude --bg --resume "${sid}" --fork-session "${prompt}" 2>&1)"; then
  echo "FRESH FAILED: ${out}"
  exit 1
fi
new="$(grep -oE 'claude stop [0-9a-f]+' <<<"${out}" | awk '{print $3}' | head -1)"
if [[ -z "${new}" ]]; then
  echo "FRESH FAILED: no session id in the fork's output: ${out}"
  exit 1
fi

for _ in $(seq 1 30); do
  if claude agents --json --all 2>/dev/null | python3 -I -c '
import json, sys
sys.exit(0 if any(r.get("id") == sys.argv[1] for r in json.load(sys.stdin)) else 1)
' "${new}"; then
    echo "FRESH STARTED ${new}: a copy of ${name} (${id}), forked from ${folder}"
    exit 0
  fi
  sleep 2
done
echo "FRESH UNCONFIRMED: started ${new} from ${folder}, but it isn't in \`claude agents\` yet"
exit 1
