#!/usr/bin/env bash
# Run a command on the VPS using credentials from .env.vps.
#
# Usage:
#   ./scripts/vps.sh 'docker ps'
#   ./scripts/vps.sh            # interactive shell
#
# The password never appears in the process list: sshpass reads it from a
# file descriptor, not from -p.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$REPO_DIR/.env.vps"

die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ -f "$ENV_FILE" ]] || die "$ENV_FILE missing"
# shellcheck disable=SC1090
set -a; . "$ENV_FILE"; set +a

: "${OVARA_VPS_HOST:?OVARA_VPS_HOST not set in .env.vps}"
: "${OVARA_VPS_USER:?OVARA_VPS_USER not set in .env.vps}"
PORT="${OVARA_VPS_PORT:-22}"

SSH_OPTS=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 -p "$PORT")

# Inside the VS Code Flatpak sandbox sshpass is absent; the host has it.
# Re-exec through flatpak-spawn so the same script works either way.
if [[ -n "${OVARA_VPS_PASSWORD:-}" ]] && ! command -v sshpass >/dev/null && command -v flatpak-spawn >/dev/null; then
  exec flatpak-spawn --host -- env \
    OVARA_VPS_HOST="$OVARA_VPS_HOST" \
    OVARA_VPS_USER="$OVARA_VPS_USER" \
    OVARA_VPS_PORT="$PORT" \
    OVARA_VPS_PASSWORD="${OVARA_VPS_PASSWORD:-}" \
    bash "$REPO_DIR/scripts/vps.sh" "$@"
fi

# With no arguments, open an interactive shell instead of running "".
if [[ $# -eq 0 ]]; then
  set -- 
fi

if [[ -n "${OVARA_VPS_PASSWORD:-}" ]]; then
  command -v sshpass >/dev/null || die "sshpass not installed"
  # -e reads the password from the environment, so it stays out of argv.
  export SSHPASS="$OVARA_VPS_PASSWORD"
  exec sshpass -e ssh "${SSH_OPTS[@]}" "$OVARA_VPS_USER@$OVARA_VPS_HOST" "$@"
fi

exec ssh "${SSH_OPTS[@]}" "$OVARA_VPS_USER@$OVARA_VPS_HOST" "$@"
