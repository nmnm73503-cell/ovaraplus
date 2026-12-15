#!/usr/bin/env bash
# Prepare the external backup disk: GPT + LUKS2 + ext4.
#
# DESTRUCTIVE. Wipes the whole target device.
#
# Usage:
#   sudo ./scripts/setup-backup-disk.sh /dev/sdX
#
# Refuses to run unless the device is removable or explicitly confirmed.

set -euo pipefail

DEV="${1:-}"
MAPPER="ovara-backup"
MOUNT_POINT="/mnt/ovara-backup"

die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ -n "$DEV" ]] || die "usage: $0 /dev/sdX"
[[ -b "$DEV" ]] || die "$DEV is not a block device"
[[ "$(id -u)" -eq 0 ]] || die "run as root"

# Never touch the disk the running system lives on.
ROOT_DISK="$(lsblk -no PKNAME "$(findmnt -no SOURCE /)" | head -1)"
if [[ "/dev/$ROOT_DISK" == "$DEV" ]]; then
  die "$DEV holds the running root filesystem"
fi

echo "Target device:"
lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL,MODEL,TRAN "$DEV"
echo
echo "Everything on $DEV will be destroyed."
read -r -p "Type the device path again to confirm: " CONFIRM
[[ "$CONFIRM" == "$DEV" ]] || die "confirmation did not match"

# Unmount anything currently using it.
while read -r part; do
  [[ -n "$part" ]] || continue
  umount "/dev/$part" 2>/dev/null || true
done < <(lsblk -lno NAME "$DEV" | tail -n +2)

echo "==> Writing GPT"
wipefs -a "$DEV"
sgdisk --zap-all "$DEV"
parted -s "$DEV" mklabel gpt
parted -s "$DEV" mkpart primary 1MiB 100%
parted -s "$DEV" set 1 backup-flag on 2>/dev/null || true
sleep 1
partprobe "$DEV"
sleep 1

PART="$(lsblk -lno NAME,TYPE "$DEV" | awk '$2=="part"{print "/dev/"$1; exit}')"
[[ -n "$PART" ]] || die "partition did not appear"

echo "==> Creating LUKS2 container on $PART"
echo "    You will be asked for a passphrase. Use a long one and store it"
echo "    somewhere that is NOT this disk."
cryptsetup luksFormat --type luks2 \
  --cipher aes-xts-plain64 --key-size 512 \
  --pbkdf argon2id --pbkdf-memory 1048576 --pbkdf-parallel 4 \
  --label ovara-backup "$PART"

echo "==> Opening"
cryptsetup open "$PART" "$MAPPER"

echo "==> Creating ext4"
mkfs.ext4 -L ovara-backup -m 1 "/dev/mapper/$MAPPER"

echo "==> Mounting at $MOUNT_POINT"
mkdir -p "$MOUNT_POINT"
mount "/dev/mapper/$MAPPER" "$MOUNT_POINT"
chown "$(id -u):$(id -g)" "$MOUNT_POINT" 2>/dev/null || true

mkdir -p "$MOUNT_POINT/slot-a" "$MOUNT_POINT/slot-b"

cat <<EOF

Done. The disk is mounted at $MOUNT_POINT.

Next:
  1. Run scripts/setup-security-key.sh to create the encryption keyfile
     on the USB stick.
  2. Run scripts/backup.sh once by hand and check the output.
  3. Install the systemd timer.

To mount again after a reboot:
  cryptsetup open $PART $MAPPER && mount /dev/mapper/$MAPPER $MOUNT_POINT
EOF
