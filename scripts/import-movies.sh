#!/usr/bin/env bash
# Import one or more catalog URLs into the Movies tab.
# 1) Replace each x below with a real catalog URL (JSON / M3U you are allowed to use).
# 2) Replace YOUR_SESSION_COOKIE with your admin ovara_session cookie from the browser.
# 3) Run:  bash scripts/import-movies.sh

set -euo pipefail

API="${OVARA_API:-http://127.0.0.1:8768}"
COOKIE="${OVARA_SESSION:-YOUR_SESSION_COOKIE}"

LINKS=(
  "x"
  # "x"
  # "x"
)

payload='{"catalog":"movie","urls":['
first=1
for link in "${LINKS[@]}"; do
  if [[ "$link" == "x" || -z "$link" ]]; then
    echo "Replace x with your catalog URL(s) in scripts/import-movies.sh" >&2
    exit 1
  fi
  if [[ $first -eq 0 ]]; then
    payload+=','
  fi
  # Escape quotes in URL for JSON
  escaped=${link//\\/\\\\}
  escaped=${escaped//\"/\\\"}
  payload+="\"$escaped\""
  first=0
done
payload+=']}'

curl -sS -X POST "$API/api/admin/catalog/import" \
  -H 'Content-Type: application/json' \
  -H "Origin: $API" \
  -b "ovara_session=$COOKIE" \
  --data-binary "$payload"
echo
