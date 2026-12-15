#!/usr/bin/env bash
# Turn a USB stick into the Ovara backup security key.
#
# The stick holds two things:
#   1. A LUKS keyfile that unlocks the backup disk without a typed passphrase.
#   2. The passphrase file used to encrypt each backup archive.
#
# The backup disk keeps its typed passphrase as a second slot, so losing the
# stick is recoverable. Losing both is not.
#
# DESTRUCTIVE. Wipes the whole target device.
#
# Usage:
#   sudo ./scripts/setup-security-key.sh /dev/sdX /dev/sdY
#     arg 1 = USB stick
#     arg 2 = backup disk (already prepared by setup-backup-disk.sh)

set -euo pipefail

KEY_DEV="${1:-}"
BACKUP_DEV="${2:-}"
MAPPER="ovara-backup"
KEY_MOUNT="/mnt/ovara-key"

die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ -n "$KEY_DEV" && -n "$BACKUP_DEV" ]] || die "usage: $0 /dev/sdX /dev/sdY"
[[ -b "$KEY_DEV" ]] || die "$KEY_DEV is not a block device"
[[ "$(id -u)" -eq 0 ]] || die "run as root"

TRAN="$(lsblk -dno TRAN "$KEY_DEV")"
# loop devices report an empty TRAN; allow them so the flow can be rehearsed
# against image files.
[[ "$TRAN" == "usb" || "$TRAN" == "loop" || -z "$TRAN" ]] \
  || die "$KEY_DEV is not on the USB bus (TRAN=$TRAN)"

ROOT_DISK="$(lsblk -no PKNAME "$(findmnt -no SOURCE /)" | head -1)"
[[ "/dev/$ROOT_DISK" != "$KEY_DEV" ]] || die "$KEY_DEV holds the root filesystem"

echo "Security key device:"
lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL,MODEL,TRAN "$KEY_DEV"
echo
echo "Everything on $KEY_DEV will be destroyed."
read -r -p "Type the device path again to confirm: " CONFIRM
[[ "$CONFIRM" == "$KEY_DEV" ]] || die "confirmation did not match"

while read -r part; do
  [[ -n "$part" ]] || continue
  umount "/dev/$part" 2>/dev/null || true
done < <(lsblk -lno NAME "$KEY_DEV" | tail -n +2)

echo "==> Formatting key stick"
wipefs -a "$KEY_DEV"
parted -s "$KEY_DEV" mklabel gpt
parted -s "$KEY_DEV" mkpart primary 1MiB 100%
sleep 1
partprobe "$KEY_DEV"
sleep 1

KEY_PART="$(lsblk -lno NAME,TYPE "$KEY_DEV" | awk '$2=="part"{print "/dev/"$1; exit}')"
[[ -n "$KEY_PART" ]] || die "partition did not appear"
mkfs.ext4 -L ovara-key -m 0 "$KEY_PART"

mkdir -p "$KEY_MOUNT"
mount "$KEY_PART" "$KEY_MOUNT"
chmod 700 "$KEY_MOUNT"

echo "==> Generating keyfile"
dd if=/dev/urandom of="$KEY_MOUNT/backup.key" bs=4096 count=1 status=none
chmod 400 "$KEY_MOUNT/backup.key"

echo "==> Adding keyfile to the backup disk LUKS header"
BACKUP_PART="$(lsblk -lno NAME,TYPE "$BACKUP_DEV" | awk '$2=="part"{print "/dev/"$1; exit}')"
[[ -n "$BACKUP_PART" ]] || die "no partition found on $BACKUP_DEV"
cryptsetup luksAddKey "$BACKUP_PART" "$KEY_MOUNT/backup.key"

echo "==> Writing key fingerprint"
sha256sum "$KEY_MOUNT/backup.key" | awk '{print $1}' > "$KEY_MOUNT/backup.key.sha256"
chmod 400 "$KEY_MOUNT/backup.key.sha256"

sync
umount "$KEY_MOUNT"

cat <<EOF

Done. The stick is now the security key.

RECOVERY — do this now, before you unplug anything:

  The backup disk still opens with its typed passphrase, so a lost stick is
  survivable. But if you lose BOTH the stick and the passphrase, the backups
  are gone forever.

  Save the keyfile somewhere off this machine. To print it as text you can
  paste into a password manager:

    mount $KEY_PART $KEY_MOUNT
    base64 -w0 $KEY_MOUNT/backup.key; echo
    umount $KEY_MOUNT

  Store the stick somewhere physically separate from the backup disk.
  A key that lives next to the lock is not a key.
EOF
