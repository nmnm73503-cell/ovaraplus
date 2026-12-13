#!/usr/bin/env bash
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
if [[ -n "${VENICE_MODEL:-}" && -z "${VENICE_DEFAULT_CHAT_MODEL:-}" ]]; then
  export VENICE_DEFAULT_CHAT_MODEL="$VENICE_MODEL"
fi
cd "$ROOT"
exec npx -y @veniceai/mcp-server@0.3.2