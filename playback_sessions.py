"""Atomic, expiring playback leases for an account's concurrent devices."""
import hashlib
import re
import time
from contextlib import closing

LEASE_SECONDS = 90
MAX_CONCURRENT_DEVICES = 4


def _device_hash(device):
    if not isinstance(device, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", device):
        raise ValueError("Invalid playback device identifier.")
    return hashlib.sha256(device.encode("ascii")).hexdigest()


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS playback_leases (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            device_hash TEXT NOT NULL,
            expires_at REAL NOT NULL,
            PRIMARY KEY (user_id, device_hash)
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS playback_leases_expiry ON playback_leases(expires_at)")


def acquire(connect, user_id, device, now=None):
    digest = _device_hash(device)
    now = time.time() if now is None else now
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM playback_leases WHERE expires_at <= ?", (now,))
        existing = db.execute(
            "SELECT 1 FROM playback_leases WHERE user_id = ? AND device_hash = ?", (user_id, digest)
        ).fetchone()
        if not existing:
            count = db.execute(
                "SELECT COUNT(*) FROM playback_leases WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            if count >= MAX_CONCURRENT_DEVICES:
                return False
        db.execute(
            """INSERT INTO playback_leases (user_id, device_hash, expires_at) VALUES (?, ?, ?)
               ON CONFLICT(user_id, device_hash) DO UPDATE SET expires_at = excluded.expires_at""",
            (user_id, digest, now + LEASE_SECONDS),
        )
    return True


def release(connect, user_id, device):
    digest = _device_hash(device)
    with closing(connect()) as db, db:
        db.execute("DELETE FROM playback_leases WHERE user_id = ? AND device_hash = ?", (user_id, digest))
