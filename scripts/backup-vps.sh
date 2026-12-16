#!/usr/bin/env bash
# Pull a consistent snapshot of the PRODUCTION database off the VPS and store
# it encrypted on the backup disk.
#
# The VPS disk is the same disk the site runs on, so its own /data/backups is
# not a real backup. This pulls a WAL-safe snapshot over SSH and encrypts it
# locally with the same keyfile the rest of the backup system uses.
#
# Usage:
#   sudo ./scripts/backup-vps.sh            # normal run
#   sudo ./scripts/backup-vps.sh --verify   # also decrypt and integrity-check
#
# Requires: SSH key access to the VPS (see .env.vps), backup disk plugged in.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MAPPER="ovara-backup"
MOUNT_POINT="/mnt/ovara-backup"
KEY_MOUNT="/mnt/ovara-key"
DEST="$MOUNT_POINT/vps"
KEEP=14

VERIFY=0
[[ "${1:-}" == "--verify" ]] && VERIFY=1

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || die "run as root"

# --- VPS connection details ----------------------------------------------
ENV_FILE="$REPO_DIR/.env.vps"
[[ -r "$ENV_FILE" ]] || die "missing $ENV_FILE"
# shellcheck disable=SC1090
set -a; . "$ENV_FILE"; set +a
VPS_HOST="${OVARA_VPS_HOST:?OVARA_VPS_HOST not set}"
VPS_USER="${OVARA_VPS_USER:-root}"
# The env file is sourced under sudo, so ~ has already become /root. Re-resolve
# against the repo owner's home when the literal path is not readable.
OWNER_HOME="$(getent passwd "$(stat -c %u "$REPO_DIR")" | cut -d: -f6)"
VPS_KEY="${OVARA_VPS_KEY/#\~/$OWNER_HOME}"
if [[ ! -r "$VPS_KEY" && "$VPS_KEY" == /root/* ]]; then
  VPS_KEY="$OWNER_HOME/${VPS_KEY#/root/}"
fi
[[ -r "$VPS_KEY" ]] || die "ssh key not readable: $VPS_KEY"
CONTAINER="${OVARA_VPS_CONTAINER:-ovara-ovaraplus-1}"

SSH=(ssh -i "$VPS_KEY" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15
     "$VPS_USER@$VPS_HOST")

# --- locate the keyfile ---------------------------------------------------
KEY_PART="$(lsblk -lno NAME,LABEL,TYPE | awk '$2=="ovara-key" && $3=="part"{print "/dev/"$1; exit}')"
KEYFILE=""
if [[ -n "$KEY_PART" ]]; then
  mkdir -p "$KEY_MOUNT"
  mountpoint -q "$KEY_MOUNT" || mount -o ro "$KEY_PART" "$KEY_MOUNT"
  KEYFILE="$KEY_MOUNT/backup.key"
  [[ -r "$KEYFILE" ]] || die "keyfile missing on the stick"
else
  KEYFILE="$REPO_DIR/secrets/backup.key"
  [[ -r "$KEYFILE" ]] || die "no key stick and no $KEYFILE"
  log "key stick absent, using repo keyfile"
fi

# --- open the backup disk -------------------------------------------------
BACKUP_PART="$(lsblk -lno NAME,LABEL,TYPE | awk '$2=="ovara-backup" && $3=="part"{print "/dev/"$1; exit}')"
[[ -n "$BACKUP_PART" ]] || die "backup disk not found (label ovara-backup). Plug it in."

if ! mountpoint -q "$MOUNT_POINT"; then
  mkdir -p "$MOUNT_POINT"
  cryptsetup open --key-file "$KEYFILE" "$BACKUP_PART" "$MAPPER"
  mount "/dev/mapper/$MAPPER" "$MOUNT_POINT"
fi

STAGE="$(mktemp -d)"
cleanup() {
  rm -rf "$STAGE"
  sync
  mountpoint -q "$MOUNT_POINT" && umount "$MOUNT_POINT" || true
  cryptsetup status "$MAPPER" >/dev/null 2>&1 && cryptsetup close "$MAPPER" || true
  mountpoint -q "$KEY_MOUNT" && umount "$KEY_MOUNT" || true
}
trap cleanup EXIT

mkdir -p "$DEST"

# --- snapshot on the VPS, WAL-safe ---------------------------------------
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
IN_CONTAINER="/data/backups/pull-$STAMP.sqlite3"
REMOTE="/root/pull-$STAMP.sqlite3"
log "snapshotting production database"
"${SSH[@]}" "docker exec $CONTAINER python3 -c \"
import sqlite3
s = sqlite3.connect('/data/ovara.sqlite3')
d = sqlite3.connect('$IN_CONTAINER')
s.backup(d)
d.close(); s.close()
\" && docker cp $CONTAINER:$IN_CONTAINER $REMOTE && docker exec $CONTAINER rm -f $IN_CONTAINER" \
  || die "remote snapshot failed"

# --- pull it down ---------------------------------------------------------
log "pulling snapshot"
scp -q -i "$VPS_KEY" -o StrictHostKeyChecking=accept-new \
  "$VPS_USER@$VPS_HOST:$REMOTE" "$STAGE/prod.sqlite3" || die "scp failed"
"${SSH[@]}" "rm -f $REMOTE" || true

[[ -s "$STAGE/prod.sqlite3" ]] || die "pulled file is empty"

# --- sanity check before encrypting --------------------------------------
log "integrity check"
python3 - "$STAGE/prod.sqlite3" <<'PY' || die "pulled database failed integrity check"
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
verdict = c.execute("PRAGMA integrity_check").fetchone()[0]
if verdict != "ok":
    sys.exit(f"integrity: {verdict}")
print("integrity: ok")
PY

# --- encrypt --------------------------------------------------------------
ARCHIVE="$DEST/ovara-vps-$STAMP.tar.zst.gpg"
log "encrypting"
tar -C "$STAGE" -cf - prod.sqlite3 \
  | zstd -19 -T0 \
  | gpg --batch --quiet --symmetric --cipher-algo AES256 \
        --s2k-digest-algo SHA512 --s2k-count 65011712 \
        --passphrase-file "$KEYFILE" \
  > "$ARCHIVE.partial"
mv "$ARCHIVE.partial" "$ARCHIVE"
sha256sum "$ARCHIVE" > "$ARCHIVE.sha256"

if [[ "$VERIFY" -eq 1 ]]; then
  log "verifying"
  gpg --batch --quiet --decrypt --passphrase-file "$KEYFILE" "$ARCHIVE" \
    | zstd -dc | tar -tf - >/dev/null || die "verify failed"
  log "verify ok"
fi

log "pruning to $KEEP newest"
ls -1t "$DEST"/ovara-vps-*.tar.zst.gpg 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do
  rm -f "$old" "$old.sha256"
done

log "done: $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"
