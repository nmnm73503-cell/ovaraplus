# Root filesystem encryption — live-USB runbook

State when this was written:
- root = /dev/nvme0n1p2, ext4, LABEL=mint-root, UUID=eae635fb-c02c-4338-b973-302a105968c9
- device size == filesystem size (ZERO slack) -> offline shrink required
- /boot lives INSIDE root; only /boot/efi is separate
- GRUB 2.12 luks2.mod has NO argon2 -> GRUB keyslot MUST be pbkdf2
- the 4 GB stick is ALREADY WRITTEN with a verified Mint 22 ISO (sha256 7a04b548...f29b8f)
- the LUKS keyfile is at `secrets/backup.key` in the repo (sha256 d7e4e9f4...21d89b)

## 0. Boot the live USB
Stick is already written with the Mint ISO. Boot it (F12 / Boot0001 entry).
Open a terminal. Become root: `sudo -i`

### 0a. The rollback image is INCOMPLETE
`root-image/root.img.zst` was truncated when the drive fell off the USB bus and
fails `zstd -t`. Before encrypting, either re-take it (step 2a) or accept the risk.
Re-taking is ~1 h and is the only real safety net for a 227 GB in-place rewrite.

### 0b. Stop the drive sleeping mid-write
```
hdparm -B 255 /dev/<BACKUP>
```
Then re-take the image:
```
mkdir -p /mnt/root-image
dd if=/dev/<ROOTPART> bs=8M conv=sparse status=progress \
  | zstd -3 -T6 > /mnt/root-image/root.img.zst
zstd -t /mnt/root-image/root.img.zst && sha256sum /mnt/root-image/root.img.zst
```
Do not continue until `zstd -t` passes.

## 1. Identify devices — RE-CHECK, letters move
```
lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL
```
Root disk is the ~233G nvme. Backup disk is the ~931G one. Confirm before typing.

## 2. Unlock the backup disk (keyfile is on it, passphrase in .luks-pass.tmp)
```
cryptsetup open /dev/<BACKUP> ovara-backup      # passphrase from .luks-pass.tmp
mount /dev/mapper/ovara-backup /mnt
```
If the keyfile is easier: `cryptsetup open --key-file /path/to/backup.key /dev/<BACKUP> ovara-backup`

## 3. Shrink the filesystem by 2 GiB
```
e2fsck -f /dev/<ROOTPART>
resize2fs /dev/<ROOTPART> -2G
```
`resize2fs` refuses if the fs is dirty — that is why e2fsck runs first.

## 4. In-place encrypt, reserving header space
```
cryptsetup reencrypt --encrypt --reduce-device-size 64M \
  --pbkdf pbkdf2 --pbkdf-force-iterations 600000 \
  --cipher aes-xts-plain64 --key-size 512 \
  --resilience journal /dev/<ROOTPART>
```
- `--reduce-device-size 64M` carves the LUKS2 header out of the tail we just freed.
- `--pbkdf pbkdf2` is mandatory: GRUB cannot do argon2.
- Takes a long time on 227 GB. It is resumable — rerun the same command.

## 5. Add an argon2id keyslot for the running system
```
cryptsetup luksAddKey --pbkdf argon2id /dev/<ROOTPART>
```
Use the SAME passphrase. Slot 0 (pbkdf2) is for GRUB, slot 1 (argon2id) for boot.

## 6. Point the system at the encrypted root
```
cryptsetup open /dev/<ROOTPART> cryptroot
mount /dev/mapper/cryptroot /mnt
mount /dev/<EFIPART> /mnt/boot/efi
ROOTUUID=$(blkid -s UUID -o value /dev/<ROOTPART>)
echo "cryptroot UUID=$ROOTUUID none luks,discard" > /mnt/etc/crypttab
sed -i "s|^UUID=.*[[:space:]]/[[:space:]]|/dev/mapper/cryptroot / |" /mnt/etc/fstab
sed -i 's|^GRUB_ENABLE_CRYPTODISK=.*|GRUB_ENABLE_CRYPTODISK=y|' /mnt/etc/default/grub
grep -q GRUB_ENABLE_CRYPTODISK /mnt/etc/default/grub || echo 'GRUB_ENABLE_CRYPTODISK=y' >> /mnt/etc/default/grub
```

## 7. Rebuild initramfs and GRUB inside a chroot
```
for d in dev dev/pts proc sys run; do mount --bind /$d /mnt/$d; done
chroot /mnt update-initramfs -u -k all
chroot /mnt update-grub
chroot /mnt grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=ubuntu
```

## 8. Swap
The 4 GB /swapfile now sits on encrypted root, so it is covered. Nothing to do.

## 9. Reboot
```
umount -R /mnt; cryptsetup close cryptroot; reboot
```
GRUB will ask for the passphrase. If it does not, boot the USB again and redo step 7.

## 10. After boot — restore the key stick
The stick currently holds the ISO. Rewrite it as the key holder:
```
sudo scripts/setup-security-key.sh /dev/<STICK>
```
Then re-add the keyfile to the backup disk and re-run a backup.

## 11. Copy this runbook and the keyfile onto the backup disk
Before rebooting, so they survive:
```
cp docs/ENCRYPT-ROOT.md /mnt/
cp secrets/backup.key /mnt/keys/backup.key
```

## Rollback
Image is at root-image/root.img.zst on the backup disk:
```
zstd -dc root.img.zst | dd of=/dev/<ROOTPART> bs=8M status=progress
```
