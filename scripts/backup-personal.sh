#!/usr/bin/env bash
# Copy the owner's important personal files onto the encrypted backup disk.
#
# This is the "grab the disk and run" copy: it is a plain directory tree, not
# an archive, so it can be read on any machine once the disk is unlocked.
# It is still encrypted at rest because the whole volume is LUKS.
#
# Usage:
#   sudo ./scripts/backup-personal.sh

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MAPPER="ovara-backup"
MOUNT_POINT="/mnt/ovara-backup"
KEY_MOUNT="/mnt/ovara-key"
DEST="$MOUNT_POINT/personal"

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || die "run as root"

KEY_PART="$(lsblk -lno NAME,LABEL,TYPE | awk '$2=="ovara-key" && $3=="part"{print "/dev/"$1; exit}')"
[[ -n "$KEY_PART" ]] || die "security key stick not found (label ovara-key). Plug it in."
mkdir -p "$KEY_MOUNT"
mountpoint -q "$KEY_MOUNT" || mount -o ro "$KEY_PART" "$KEY_MOUNT"
KEYFILE="$KEY_MOUNT/backup.key"
[[ -r "$KEYFILE" ]] || die "keyfile missing on the stick"

BACKUP_PART="$(lsblk -lno NAME,LABEL,TYPE | awk '$2=="ovara-backup" && $3=="part"{print "/dev/"$1; exit}')"
[[ -n "$BACKUP_PART" ]] || die "backup disk not found (label ovara-backup). Plug it in."
if ! mountpoint -q "$MOUNT_POINT"; then
  mkdir -p "$MOUNT_POINT"
  cryptsetup open --key-file "$KEYFILE" "$BACKUP_PART" "$MAPPER"
  mount "/dev/mapper/$MAPPER" "$MOUNT_POINT"
fi

cleanup() {
  sync
  mountpoint -q "$MOUNT_POINT" && umount "$MOUNT_POINT" || true
  cryptsetup status "$MAPPER" >/dev/null 2>&1 && cryptsetup close "$MAPPER" || true
  mountpoint -q "$KEY_MOUNT" && umount "$KEY_MOUNT" || true
}
trap cleanup EXIT

OWNER_HOME="$(getent passwd 1000 | cut -d: -f6)"
[[ -d "$OWNER_HOME" ]] || die "cannot resolve the owner's home directory"

mkdir -p "$DEST"
chown 1000:1000 "$DEST"

# Only what cannot be re-downloaded. Caches, node_modules, build output and
# media libraries are deliberately excluded.
copy() {
  local src="$1" name="$2"
  [[ -e "$src" ]] || { log "skip $name (absent)"; return 0; }
  log "copying $name"
  rsync -a --delete \
    --exclude '.git/objects/pack/tmp_*' \
    --exclude 'node_modules/' \
    --exclude '__pycache__/' \
    --exclude '*.pyc' \
    --exclude '.venv/' \
    "$src/" "$DEST/$name/"
}

copy "$REPO_DIR" ovara-repo
copy "$OWNER_HOME/Desktop" Desktop
copy "$OWNER_HOME/.ssh" ssh-keys
copy "$OWNER_HOME/.mozilla/firefox" firefox-profiles

# The repo copy above includes the live database; make sure the WAL is folded
# in so the copy is self-contained.
if [[ -f "$DEST/ovara-repo/ovara.sqlite3" ]]; then
  log "folding WAL into the copied database"
  python3 - "$DEST/ovara-repo/ovara.sqlite3" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
c.execute("PRAGMA journal_mode=DELETE")
c.execute("PRAGMA integrity_check").fetchone()
c.close()
PY
  rm -f "$DEST/ovara-repo/ovara.sqlite3-wal" "$DEST/ovara-repo/ovara.sqlite3-shm"
fi

chown -R 1000:1000 "$DEST"
log "done: $(du -sh "$DEST" | cut -f1) in $DEST"
