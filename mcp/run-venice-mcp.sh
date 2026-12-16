#!/usr/bin/env bash
# Launch the Venice MCP server with credentials from .env.
# Keeps the key out of mcp.json and works from the Flatpak sandbox by
# re-execing on the host when node is not on the sandbox PATH.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/.env"

if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

if [[ -z "${VENICE_API_KEY:-}" ]]; then
  echo "VENICE_API_KEY is missing. Copy .env.example to .env and add your key from https://venice.ai/settings/api" >&2
  exit 1
fi

export VENICE_BASE_URL="${VENICE_BASE_URL:-https://api.venice.ai/api/v1}"
export VENICE_DEFAULT_CHAT_MODEL="${VENICE_DEFAULT_CHAT_MODEL:-${VENICE_MODEL:-glm-5-3-flash-uncensored}}"

if ! command -v npx >/dev/null 2>&1; then
  if command -v flatpak-spawn >/dev/null 2>&1; then
    exec flatpak-spawn --host -- env \
      VENICE_API_KEY="$VENICE_API_KEY" \
      VENICE_BASE_URL="$VENICE_BASE_URL" \
      VENICE_DEFAULT_CHAT_MODEL="$VENICE_DEFAULT_CHAT_MODEL" \
      bash "$ROOT/mcp/run-venice-mcp.sh"
  fi
  echo "npx not found. Install Node.js 18+." >&2
  exit 1
fi

cd "$ROOT"
exec npx -y @veniceai/mcp-server@0.3.2
