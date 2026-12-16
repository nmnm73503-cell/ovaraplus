#!/usr/bin/env bash
# Pre-flight for the root-encryption reboot: confirm the recovery artifacts on
# the backup disk are current and intact.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KEYFILE="$REPO_DIR/secrets/backup.key"
PART="$(lsblk -lno NAME,LABEL,TYPE | awk '$2=="ovara-backup" && $3=="part"{print "/dev/"$1; exit}')"
[[ -n "$PART" ]] || { echo "backup disk not found"; exit 1; }
mkdir -p /mnt/ovara-backup
if [[ -e /dev/mapper/ovara-backup ]]; then
  echo "volume already open"
else
  cryptsetup open --key-file "$KEYFILE" "$PART" ovara-backup
fi
mountpoint -q /mnt/ovara-backup || mount /dev/mapper/ovara-backup /mnt/ovara-backup
trap 'sync; umount /mnt/ovara-backup; cryptsetup close ovara-backup' EXIT

fail=0
if diff -q "$REPO_DIR/docs/ENCRYPT-ROOT.md" /mnt/ovara-backup/runbook/ENCRYPT-ROOT.md >/dev/null; then
  echo "runbook: current"
else
  echo "runbook: STALE"; fail=1
fi

if [[ "$(sha256sum < /mnt/ovara-backup/runbook/backup.key)" == "$(sha256sum < "$KEYFILE")" ]]; then
  echo "keyfile: matches"
else
  echo "keyfile: MISMATCH"; fail=1
fi

echo "image: $(cat /mnt/ovara-backup/root-image/root.img.zst.sha256)"
echo "actual: $(sha256sum /mnt/ovara-backup/root-image/root.img.zst | cut -d' ' -f1)"
echo "runbook dir: $(ls /mnt/ovara-backup/runbook/ | tr '\n' ' ')"
echo "free on disk: $(df -h /mnt/ovara-backup | tail -1 | awk '{print $4}')"
exit "$fail"
