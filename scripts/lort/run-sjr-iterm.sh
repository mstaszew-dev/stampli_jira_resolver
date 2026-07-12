#!/usr/bin/env bash
# Open iTerm2 and run sjr with --execute (read/write). Full zsh login + venv in iTerm.
#
# Usage: ./scripts/run-sjr-iterm.sh [TICKET]
# Default: DEV-80477

set -euo pipefail
TICKET="${1:-DEV-80477}"
SJR_HOME="${HOME}/stampli-jira-resolver"
CTX="${HOME}/.stampli-jira-resolver/sjr-extra-context-${TICKET}.md"
RUNNER="/tmp/sjr-iterm-run-${TICKET}.sh"

cat > "${RUNNER}" <<EOF
#!/usr/bin/env bash
set -euo pipefail
cd "${SJR_HOME}"
source .venv/bin/activate
echo "=== Optional extra context: ${CTX} ==="
if [[ -f "${CTX}" ]]; then cat "${CTX}"; else echo "(file missing — ok)"; fi
echo ""
echo "=== sjr config ==="
sjr config
echo ""
echo "=== sjr --execute run --ticket ${TICKET} ==="
sjr --verbose --execute run --ticket ${TICKET}
EOF
chmod 700 "${RUNNER}"

osascript -e "tell application \"iTerm\"
  activate
  create window with default profile
  tell current session of current window
    write text \"bash \" & quoted form of \"${RUNNER}\"
  end tell
end tell"
