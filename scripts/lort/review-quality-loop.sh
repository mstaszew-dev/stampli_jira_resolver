#!/usr/bin/env bash
# Review changed code with local Claude CLI (uses ~/.zshrc `claude` function).
# Optional: start reviewer-hub with Claude-only after local pass.
#
# Usage:
#   ./scripts/review-quality-loop.sh [--hub] [--pr-url URL] [--repo-path PATH] [--since REV]
#
# If the working tree is clean, pass e.g. --since HEAD~1 to diff that range.
#
# Loop manually: run script → fix issues → run again until output contains NO_ISSUES.
#
# Environment:
#   REVIEWER_HUB_URL  default http://127.0.0.1:3000
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

USE_HUB=false
PR_URL=""
SINCE_REV=""
REPO_PATH="${REPO_PATH:-$ROOT}"
HUB="${REVIEWER_HUB_URL:-http://127.0.0.1:3000}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --hub) USE_HUB=true; shift ;;
    --pr-url) PR_URL="${2:-}"; shift 2 ;;
    --repo-path) REPO_PATH="${2:-}"; shift 2 ;;
    --since) SINCE_REV="${2:-}"; shift 2 ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

if ! command -v zsh >/dev/null 2>&1; then
  echo "zsh is required for the claude wrapper" >&2
  exit 1
fi

if [[ -n "$SINCE_REV" ]]; then
  DIFF="$(git diff "${SINCE_REV}"...HEAD 2>/dev/null || git diff "${SINCE_REV}" HEAD)"
else
  DIFF="$(git diff; git diff --cached 2>/dev/null || true)"
fi
if [[ -z "${DIFF// }" ]]; then
  echo "No diff — nothing to review. (try --since HEAD~1)"
  exit 0
fi

PROMPT_FILE="$(mktemp)"
{
  printf '%s\n' "You are a strict code reviewer. Review the following git diff only."
  printf '%s\n' "List concrete issues (bugs, security, style, missing tests)."
  printf '%s\n' "If there are no material issues, respond with exactly: NO_ISSUES"
  printf '%s\n' ""
  printf '%s\n' "Git diff:"
  printf '%s\n' "$DIFF"
} >"$PROMPT_FILE"

echo "=== Local Claude CLI review (Bedrock via ~/.zshrc) ==="
OUT_FILE="$(mktemp)"
if ! zsh -ilc "claude -p \"$(cat $(printf %q "$PROMPT_FILE"))\"" 2>&1 | tee "$OUT_FILE"; then
  rm -f "$PROMPT_FILE" "$OUT_FILE"
  echo "claude -p failed" >&2
  exit 1
fi
BODY="$(cat "$OUT_FILE")"
rm -f "$PROMPT_FILE" "$OUT_FILE"

if echo "$BODY" | grep -q 'NO_ISSUES'; then
  echo "OK: NO_ISSUES"
else
  echo "Issues reported — fix and re-run this script until you see NO_ISSUES."
  exit 1
fi

if [[ "$USE_HUB" == true ]]; then
  if [[ -z "$PR_URL" ]]; then
    echo "--pr-url is required for --hub" >&2
    exit 2
  fi
  echo "=== Starting reviewer-hub (Claude only) ==="
  JSON="$(jq -n \
    --arg url "$PR_URL" \
    --arg path "$REPO_PATH" \
    '{prUrl:$url, repoPath:$path, enabledReviewers:["claude"]}')"
  RID="$(curl -sS -X POST "$HUB/api/reviews" \
    -H 'Content-Type: application/json' \
    -d "$JSON" | jq -r '.reviewId // empty')"
  if [[ -z "$RID" ]]; then
    echo "Failed to start review on $HUB" >&2
    exit 1
  fi
  echo "Review ID: $RID — open $HUB for progress."
fi

exit 0
