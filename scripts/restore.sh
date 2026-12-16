#!/usr/bin/env bash
# Restore an Ovara backup archive.
#
# Usage:
#   sudo ./scripts/restore.sh /mnt/ovara-backup/slot-a/ovara-20260101T000000Z.tar.zst.gpg
#   sudo ./scripts/restore.sh --latest
#
# Restores into a staging directory first, verifies the manifest, then swaps
# the database into place. The existing database is kept as .pre-restore.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MAPPER="ovara-backup"
MOUNT_POINT="/mnt/ovara-backup"
KEY_MOUNT="/mnt/ovara-key"

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || die "run as root"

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

BACKUP_PART="$(lsblk -lno NAME,LABEL,TYPE | awk '$2=="ovara-backup" && $3=="part"{print "/dev/"$1; exit}')"
[[ -n "$BACKUP_PART" ]] || die "backup disk not found (label ovara-backup)"
if ! mountpoint -q "$MOUNT_POINT"; then
  mkdir -p "$MOUNT_POINT"
  cryptsetup open --key-file "$KEYFILE" "$BACKUP_PART" "$MAPPER"
  mount "/dev/mapper/$MAPPER" "$MOUNT_POINT"
fi

cleanup() {
  mountpoint -q "$MOUNT_POINT" && umount "$MOUNT_POINT" || true
  cryptsetup status "$MAPPER" >/dev/null 2>&1 && cryptsetup close "$MAPPER" || true
  mountpoint -q "$KEY_MOUNT" && umount "$KEY_MOUNT" || true
}
trap cleanup EXIT

ARCHIVE="${1:-}"
if [[ "$ARCHIVE" == "--latest" ]]; then
  ARCHIVE="$(ls -1t "$MOUNT_POINT"/slot-*/ovara-*.tar.zst.gpg 2>/dev/null | head -1)"
  [[ -n "$ARCHIVE" ]] || die "no archives found"
fi
[[ -f "$ARCHIVE" ]] || die "usage: $0 <archive> | --latest"

log "archive: $ARCHIVE"
if [[ -f "$ARCHIVE.sha256" ]]; then
  log "checking archive hash"
  WANT="$(awk '{print $1}' "$ARCHIVE.sha256")"
  GOT="$(sha256sum "$ARCHIVE" | awk '{print $1}')"
  [[ "$WANT" == "$GOT" ]] || die "archive hash mismatch"
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"; cleanup' EXIT

log "decrypting"
gpg --batch --quiet --decrypt --passphrase-file "$KEYFILE" "$ARCHIVE" \
  | zstd -d --quiet | tar -C "$STAGE" -xf -

log "verifying manifest"
( cd "$STAGE" && sha256sum -c --quiet MANIFEST.sha256 ) || die "manifest mismatch — archive is damaged"

DB="$STAGE/ovara.sqlite3"
[[ -f "$DB" ]] || die "archive has no database"
log "integrity check"
python3 - "$DB" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
r = c.execute("PRAGMA integrity_check").fetchone()[0]
c.close()
if r != "ok":
    raise SystemExit(f"integrity_check: {r}")
PY

if [[ -f "$REPO_DIR/ovara.sqlite3" ]]; then
  if pgrep -f "app.py" > /dev/null 2>&1; then
    log "WARNING: app.py looks like it is running. Stop it first, or the"
    log "         server will keep writing to the old file handle."
    read -r -p "Continue anyway? [y/N] " GO
    [[ "$GO" =~ ^[Yy]$ ]] || die "aborted"
  fi
  log "keeping current database as ovara.sqlite3.pre-restore"
  mv "$REPO_DIR/ovara.sqlite3" "$REPO_DIR/ovara.sqlite3.pre-restore"
  rm -f "$REPO_DIR/ovara.sqlite3-wal" "$REPO_DIR/ovara.sqlite3-shm"
fi

install -m 644 "$DB" "$REPO_DIR/ovara.sqlite3"
# install(1) runs as root; hand the file back to whoever owns the repo so the
# app can still write to it.
REPO_OWNER="$(stat -c '%u:%g' "$REPO_DIR")"
chown "$REPO_OWNER" "$REPO_DIR/ovara.sqlite3"

if [[ -d "$STAGE/secrets" ]]; then
  log "secrets in the archive (not overwriting .env):"
  ls -1A "$STAGE/secrets" | sed 's/^/    /'
fi

log "restored. Restart the app, then delete ovara.sqlite3.pre-restore once happy."
