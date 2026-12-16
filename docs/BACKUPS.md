# Backups

The database is the only irreplaceable thing here. Code lives in git, the
catalog can be re-scraped, but 128k content rows, every user, every
subscription and every payment record exist in exactly one file on one disk.

This is the recovery path for the day the VPS is seized, wiped, or dies.

## What is protected

| Asset | Why it matters |
| --- | --- |
| `ovara.sqlite3` | Users, subscriptions, payments, catalog |
| `.env`, `NP.env` | SMTP and payment credentials |
| `catalog-tags/` | Generated tag data, slow to rebuild |
| git `HEAD` | Code as deployed |
| Production DB on the VPS | The live copy, pulled nightly by `backup-vps.sh` |

## The shape of it

Two physical devices, never stored together:

- **Security key** — a 4 GB USB stick. Holds a LUKS keyfile and the archive
  passphrase. Small enough to carry.
- **Backup disk** — a 1 TB external drive, LUKS2 encrypted, ext4 inside.

The backup disk also keeps its own typed passphrase as a second LUKS slot, so
a lost stick is survivable. Losing both the stick and the passphrase is not.

Archives alternate between `slot-a` and `slot-b`. A run that dies halfway
never overwrites the last good copy. Fourteen archives are kept per slot.

## One-time setup

Both commands are destructive and both ask you to retype the device path.

```bash
sudo ./scripts/setup-backup-disk.sh /dev/sdX      # the 1 TB drive
sudo ./scripts/setup-security-key.sh /dev/sdY /dev/sdX   # the USB stick
```

Confirm the device with `lsblk` before either. The scripts refuse to touch the
disk your root filesystem is on, and the key script refuses anything not on
the USB bus.

### Save the keyfile off-machine

The stick is a single point of failure until you do this. Print the keyfile
and paste it into a password manager:

```bash
sudo mount /dev/sdY1 /mnt/ovara-key
base64 -w0 /mnt/ovara-key/backup.key; echo
sudo umount /mnt/ovara-key
```

## Running a backup

```bash
sudo ./scripts/backup.sh --verify
sudo ./scripts/backup-vps.sh --verify
```

`--verify` decrypts the archive it just wrote and checks it. Use it for every
manual run. The nightly timer uses it too.

The script mounts what it needs and unmounts on exit, including on failure.

### Production data

`backup.sh` only covers the laptop's copy of the database. The live site writes
to a different file on the VPS, so `backup-vps.sh` pulls a snapshot of it over
SSH and encrypts it here. It uses the same keyfile and the same disk, and it
refuses to run if the snapshot fails its integrity check.

The snapshot is taken with SQLite's online backup API inside the container, so
it is consistent even while the site is serving. It is staged in `/root` on the
VPS, pulled, then deleted there — the VPS keeps no copy.

Verify a pulled archive with:

```bash
sudo ./scripts/verify-vps-backup.sh
```

## Restoring

```bash
sudo ./scripts/restore.sh --latest
sudo ./scripts/restore.sh /mnt/ovara-backup/slot-a/ovara-20260101T000000Z.tar.zst.gpg
```

It verifies the archive hash, the file manifest, and `PRAGMA integrity_check`
before touching anything. The current database is moved to
`ovara.sqlite3.pre-restore`, not deleted.

Stop the app first. A running server keeps writing to the old file handle and
the restore will look like it did nothing.

## Nightly timer

```bash
sudo cp deploy/systemd/ovara-backup.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ovara-backup.timer
```

The timer fires at 02:30 with a randomised delay. It only succeeds if the
stick and disk are both plugged in — which is the point. A backup that runs
without the key is not encrypted.

## The off-site rule

A backup in the same room as the server survives a disk failure and nothing
else. Once a week, take the disk somewhere else. Two disks rotating weekly is
the real answer; one disk is the compromise the single-VPS budget forces.

## Rehearsal

Run this before you trust any of it:

```bash
sudo ./scripts/backup.sh --verify
sudo ./scripts/restore.sh --latest
```

Then start the app and log in. If the login works, the backup is real.

The whole flow has been rehearsed end to end against loopback image files
(`/tmp/key.img`, `/tmp/disk.img`) on 2026-12-15: disk prep, key setup, backup
with `--verify`, restore, and a second backup to prove slot rotation. Three
bugs were found and fixed that way — the archive hash file was written in a
format `sha256sum -c` could not read, restore left the database owned by
`nfsnobody` so the app could not write to it, and the secrets listing hid
`.env` because `ls -1` skips dotfiles. Rehearse again on the real hardware
before trusting it.

## Known gaps

- **No off-site copy yet.** One disk, one location.
- **The stick is not a FIDO2 token.** It holds keyfiles; it cannot do WebAuthn.
- **The passphrase is on the same stick as the keyfile.** Convenience over
  separation. The typed LUKS passphrase is the fallback.
- **Nothing backs up the VPS itself.** Only the data. Rebuild from git.
- **The VPS pull is not off-site either.** It lands on the same disk as
  everything else, so it survives a VPS loss but not a house fire.
- **The archive passphrase is the LUKS keyfile.** One secret protects both
  layers, so a leaked keyfile opens the disk *and* the archives. Acceptable
  while the stick stays offline; split them if that changes.
