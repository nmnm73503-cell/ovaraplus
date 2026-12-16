#!/usr/bin/env bash
# Encrypted, rotating backup of the Ovara database and secrets.
#
# Writes to the LUKS backup disk, alternating between slot-a and slot-b so a
# corrupt run never destroys the previous good copy.
#
# Usage:
#   sudo ./scripts/backup.sh            # normal run
#   sudo ./scripts/backup.sh --verify   # also decrypt and integrity-check
#
# Requires the security key stick to be plugged in.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MAPPER="ovara-backup"
MOUNT_POINT="/mnt/ovara-backup"
KEY_MOUNT="/mnt/ovara-key"
KEEP=14

VERIFY=0
[[ "${1:-}" == "--verify" ]] && VERIFY=1

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || die "run as root"

# --- locate the keyfile ---------------------------------------------------
# Preferred: the key stick. Fallback: the repo copy, so backups keep working
# while the stick is repurposed (e.g. holding a live ISO during encryption).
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

cleanup() {
  sync
  mountpoint -q "$MOUNT_POINT" && umount "$MOUNT_POINT" || true
  cryptsetup status "$MAPPER" >/dev/null 2>&1 && cryptsetup close "$MAPPER" || true
  mountpoint -q "$KEY_MOUNT" && umount "$KEY_MOUNT" || true
}
trap cleanup EXIT

# --- pick the slot that is NOT the newest ---------------------------------
if [[ -f "$MOUNT_POINT/.last-slot" ]] && [[ "$(cat "$MOUNT_POINT/.last-slot")" == "a" ]]; then
  SLOT="b"
else
  SLOT="a"
fi
DEST="$MOUNT_POINT/slot-$SLOT"
log "writing to slot-$SLOT"

# --- stage ----------------------------------------------------------------
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"; cleanup' EXIT
chmod 700 "$STAGE"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

log "dumping database (online backup, WAL-safe)"
python3 - "$REPO_DIR/ovara.sqlite3" "$STAGE/ovara.sqlite3" <<'PY'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
d = sqlite3.connect(dst)
with d:
    s.backup(d)
d.execute("PRAGMA journal_mode=DELETE")
d.execute("PRAGMA integrity_check").fetchone()
d.close(); s.close()
PY

log "collecting secrets and code"
mkdir -p "$STAGE/secrets"
for f in .env NP.env; do
  [[ -f "$REPO_DIR/$f" ]] && cp -p "$REPO_DIR/$f" "$STAGE/secrets/$f"
done
git -C "$REPO_DIR" archive --format=tar HEAD 2>/dev/null | tar -xf - -C "$STAGE" --one-top-level=code 2>/dev/null || true
[[ -d "$REPO_DIR/catalog-tags" ]] && cp -rp "$REPO_DIR/catalog-tags" "$STAGE/catalog-tags"

log "hashing"
( cd "$STAGE" && find . -type f ! -name MANIFEST.sha256 -print0 | sort -z | xargs -0 sha256sum > MANIFEST.sha256 )

ARCHIVE="$DEST/ovara-$STAMP.tar.zst.gpg"
log "encrypting"
tar -C "$STAGE" -cf - . \
  | zstd -19 -T0 --quiet \
  | gpg --batch --yes --quiet --symmetric --cipher-algo AES256 \
        --s2k-digest-algo SHA512 --s2k-count 65011712 \
        --passphrase-file "$KEYFILE" \
        -o "$ARCHIVE.partial"

mv "$ARCHIVE.partial" "$ARCHIVE"
chmod 400 "$ARCHIVE"
( cd "$DEST" && sha256sum "$(basename "$ARCHIVE")" > "$(basename "$ARCHIVE").sha256" )

if [[ "$VERIFY" -eq 1 ]]; then
  log "verifying"
  gpg --batch --quiet --decrypt --passphrase-file "$KEYFILE" "$ARCHIVE" \
    | zstd -d --quiet \
    | tar -tf - > /dev/null || die "verify failed: archive will not decrypt"
  log "verify ok"
fi

echo "$SLOT" > "$MOUNT_POINT/.last-slot"

log "pruning to $KEEP newest per slot"
for s in a b; do
  ls -1t "$MOUNT_POINT/slot-$s"/ovara-*.tar.zst.gpg 2>/dev/null \
    | tail -n +$((KEEP + 1)) \
    | while read -r old; do rm -f "$old" "$old.sha256"; done
done

SIZE="$(du -h "$ARCHIVE" | cut -f1)"
log "done: $ARCHIVE ($SIZE)"
log "slot-$SLOT now holds $(ls -1 "$DEST"/ovara-*.tar.zst.gpg 2>/dev/null | wc -l) archive(s)"
