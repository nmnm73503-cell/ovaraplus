#!/usr/bin/env bash
# Open the backup disk, verify the newest VPS archive restores, then close it.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KEYFILE="$REPO_DIR/secrets/backup.key"
PART="$(lsblk -lno NAME,LABEL,TYPE | awk '$2=="ovara-backup" && $3=="part"{print "/dev/"$1; exit}')"
[[ -n "$PART" ]] || { echo "disk not found"; exit 1; }
mkdir -p /mnt/ovara-backup
cryptsetup open --key-file "$KEYFILE" "$PART" ovara-backup
mount /dev/mapper/ovara-backup /mnt/ovara-backup
trap 'sync; umount /mnt/ovara-backup; cryptsetup close ovara-backup' EXIT

A="$(ls -1t /mnt/ovara-backup/vps/*.gpg | head -1)"
echo "archive: $A"
sha256sum -c "$A.sha256"
echo "--- members ---"
gpg --batch --quiet --decrypt --passphrase-file "$KEYFILE" "$A" | zstd -dc | tar -tf -
rm -rf /tmp/vpsrestore && mkdir -p /tmp/vpsrestore
gpg --batch --quiet --decrypt --passphrase-file "$KEYFILE" "$A" | zstd -dc | tar -xf - -C /tmp/vpsrestore
python3 - <<'PY'
import sqlite3
c = sqlite3.connect("/tmp/vpsrestore/prod.sqlite3")
print("integrity:", c.execute("PRAGMA integrity_check").fetchone()[0])
print("tables:", len(c.execute("select name from sqlite_master where type='table'").fetchall()))
print("content:", c.execute("select count(*) from content").fetchone()[0])
print("users:", c.execute("select count(*) from users").fetchone()[0])
PY
rm -rf /tmp/vpsrestore
