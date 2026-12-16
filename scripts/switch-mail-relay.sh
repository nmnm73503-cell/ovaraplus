#!/usr/bin/env bash
# Switch the app's outbound mail between direct Gmail and the local Postfix
# relay. The local relay keeps From: no-reply@ovaraplus.com, so the Gmail
# address stops leaking. It only works once DKIM is published in DNS.
#
#   scripts/switch-mail-relay.sh local   # via Postfix (hides Gmail)
#   scripts/switch-mail-relay.sh gmail   # direct Gmail (always works)
#   scripts/switch-mail-relay.sh status
set -euo pipefail

ENV_FILE="/opt/ovara-git/.env"
CONTAINER="ovara-ovaraplus-1"
# The live container is built from the release dir, whose .env symlinks to
# ENV_FILE. /opt/ovara is a stale stub, so always compose from the release.
PROJECT_DIR="/opt/ovara-releases/release-20261216-csp-btcpay"

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
[[ "$(id -u)" -eq 0 ]] || die "run as root on the VPS"
[[ -f "$ENV_FILE" ]] || die "env file not found: $ENV_FILE"

# Drop every SMTP key, then re-add the ones the chosen mode needs.
strip_smtp() {
    sed -i -E '/^OVARA_SMTP_(HOST|PORT|SECURITY|USER|PASSWORD|FROM)=/d' "$ENV_FILE"
}

restart_app() {
    cd "$PROJECT_DIR"
    docker compose -p ovara up -d >/dev/null
    for _ in $(seq 1 30); do
        if curl -fsS -o /dev/null http://127.0.0.1:8768/ 2>/dev/null; then
            echo "app healthy"
            return 0
        fi
        sleep 2
    done
    die "app did not come back healthy"
}

case "${1:-status}" in
    local)
        strip_smtp
        {
            echo "OVARA_SMTP_HOST=172.18.0.1"
            echo "OVARA_SMTP_PORT=25"
            echo "OVARA_SMTP_SECURITY=plain"
            echo "OVARA_SMTP_FROM=no-reply@ovaraplus.com"
        } >> "$ENV_FILE"
        # Postfix on 25 does not advertise AUTH; a login attempt would fail.
        restart_app
        echo "mail now relays through local Postfix as no-reply@ovaraplus.com"
        echo "check DKIM: dig +short TXT mail._domainkey.ovaraplus.com"
        ;;
    gmail)
        strip_smtp
        {
            echo "OVARA_SMTP_HOST=smtp.gmail.com"
            echo "OVARA_SMTP_PORT=587"
            echo "OVARA_SMTP_SECURITY=starttls"
            echo "OVARA_SMTP_USER=ovaraplus@gmail.com"
            echo "OVARA_SMTP_PASSWORD=bqxu zcvu rvvz uflt"
            echo "OVARA_SMTP_FROM=no-reply@ovaraplus.com"
        } >> "$ENV_FILE"
        restart_app
        echo "mail now goes direct to Gmail (From is rewritten to the Gmail address)"
        ;;
    status)
        grep -E '^OVARA_SMTP_' "$ENV_FILE" | sed -E 's/(PASSWORD=).*/\1<redacted>/' || echo "no SMTP keys set"
        ;;
    *)
        die "usage: $0 {local|gmail|status}"
        ;;
esac
