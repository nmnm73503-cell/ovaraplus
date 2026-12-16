# Root filesystem encryption — live-USB runbook

State when this was written:
- root = /dev/nvme0n1p2, ext4, LABEL=mint-root, UUID=eae635fb-c02c-4338-b973-302a105968c9
- device size == filesystem size (ZERO slack) -> offline shrink required
- /boot lives INSIDE root; only /boot/efi is separate
- GRUB 2.12 luks2.mod has NO argon2 -> GRUB keyslot MUST be pbkdf2
- the 4 GB stick is ALREADY WRITTEN with a verified Mint 22 ISO (sha256 7a04b548...f29b8f)
- the LUKS keyfile is at `secrets/backup.key` in the repo (sha256 d7e4e9f4...21d89b)
- the rollback image is COMPLETE and verified (see 0a)
- recovery artifacts are on the backup disk under `runbook/`

## 0. Boot the live USB
Stick is already written with the Mint ISO. Boot it (F12 / Boot0001 entry).
Open a terminal. Become root: `sudo -i`

### 0a. The rollback image is READY
`root-image/root.img.zst` is a full 244,544,700,416-byte image of the root
partition. It passes `zstd -t` and its sha256 is recorded in
`root-image/root.img.zst.sha256`. Nothing to re-take — go to step 1.

### 0b. Stop the drive sleeping mid-write
```
hdparm -B 255 /dev/<BACKUP>
```
The drive drops off the USB bus under sustained load when APM is on. Do this
before any long write, including the rollback in the last section.

## 1. Identify devices — RE-CHECK, letters move
```
lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL
```
Root disk is the ~233G nvme. Backup disk is the ~931G one. Confirm before typing.

## 2. Unlock the backup disk
The keyfile is on the disk itself, so use the passphrase:
```
cryptsetup open /dev/<BACKUP> ovara-backup      # passphrase in runbook/luks-passphrase.txt
mkdir -p /backup
mount /dev/mapper/ovara-backup /backup
```
Mount it at `/backup`, NOT anywhere under `/mnt` — step 6 mounts the encrypted
root at `/mnt`, which shadows every subdirectory of `/mnt`.
If you have the repo or the stick instead:
`cryptsetup open --key-file /path/to/backup.key /dev/<BACKUP> ovara-backup`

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
```
Reclaim the space we over-shrank in step 3 (2 GiB freed, 64 MiB used):
```
e2fsck -f /dev/mapper/cryptroot
resize2fs /dev/mapper/cryptroot
```
Now the boot config:
```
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

### 7a. Avoid a second passphrase prompt at boot
Without this, GRUB asks for the passphrase and then initramfs asks again.
The keyfile must be ENROLLED as a keyslot first, or crypttab cannot use it:
```
cryptsetup luksAddKey /dev/<ROOTPART> /backup/runbook/backup.key
mkdir -p /mnt/etc/luks-keys
cp /backup/runbook/backup.key /mnt/etc/luks-keys/cryptroot.key
chmod 400 /mnt/etc/luks-keys/cryptroot.key
sed -i 's|^cryptroot .*|cryptroot UUID='"$ROOTUUID"' /etc/luks-keys/cryptroot.key luks,discard|' /mnt/etc/crypttab
chroot /mnt update-initramfs -u -k all
```
The keyfile is already on the disk, so this costs nothing. Keep the passphrase
as the fallback — it still opens slot 0 and slot 1.

## 8. Swap
The 4 GB /swapfile now sits on encrypted root, so it is covered. Nothing to do.

## 9. Reboot
```
umount -R /mnt; umount /backup; cryptsetup close cryptroot; reboot
```
GRUB will ask for the passphrase. If it does not, boot the USB again and redo step 7.

### 9a. If GRUB cannot unlock
GRUB tries keyslots in priority order and skips ones it cannot parse, but if it
picks the argon2id slot first it will fail. Boot the USB, open the volume, and
drop the argon2id slot so only pbkdf2 remains:
```
cryptsetup luksDump /dev/<ROOTPART>          # note which slot is argon2id
cryptsetup luksKillSlot /dev/<ROOTPART> <N>  # N = the argon2id slot
```
Then redo step 7. Do NOT kill slot 0 — that is the pbkdf2 one GRUB needs.

### 9b. If it drops to an initramfs prompt
The crypttab entry is wrong. At the prompt:
```
cryptsetup open /dev/<ROOTPART> cryptroot    # passphrase
exit
```
Then boot the USB and redo 7a, checking that `luksDump` shows the keyfile slot.

## 10. After boot — restore the key stick
The stick currently holds the ISO. Rewrite it as the key holder:
```
sudo scripts/setup-security-key.sh /dev/<STICK>
```
Then re-add the keyfile to the backup disk and re-run a backup.

## 11. Recovery artifacts already on the disk
`runbook/` on the backup disk (mounted at `/backup`) holds this runbook,
`backup.key` and `luks-passphrase.txt`. Nothing to copy — they are already there.

## Rollback
Image is at `root-image/root.img.zst` on the backup disk. Verify before writing:
```
cd /backup/root-image
sha256sum -c root.img.zst.sha256
zstd -dc root.img.zst | dd of=/dev/<ROOTPART> bs=8M status=progress
```
