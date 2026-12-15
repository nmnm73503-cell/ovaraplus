import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import playback_sessions


class PlaybackLeaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "leases.sqlite"
        with closing(self.connect()) as db, db:
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
            db.executemany("INSERT INTO users (id) VALUES (?)", [(1,), (2,)])
            playback_sessions.initialize(db)

    def tearDown(self):
        self.temp.cleanup()

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def test_four_devices_refresh_release_and_expiry(self):
        devices = [f"device_identifier_{i:04d}" for i in range(5)]
        for device in devices[:4]:
            self.assertTrue(playback_sessions.acquire(self.connect, 1, device, now=1000))
        self.assertFalse(playback_sessions.acquire(self.connect, 1, devices[4], now=1001))
        self.assertTrue(playback_sessions.acquire(self.connect, 1, devices[0], now=1050))
        self.assertTrue(playback_sessions.acquire(self.connect, 2, devices[4], now=1050))
        playback_sessions.release(self.connect, 2, devices[0])
        self.assertFalse(playback_sessions.acquire(self.connect, 1, devices[4], now=1050))
        playback_sessions.release(self.connect, 1, devices[1])
        self.assertTrue(playback_sessions.acquire(self.connect, 1, devices[4], now=1050))
        self.assertTrue(playback_sessions.acquire(self.connect, 1, devices[1], now=1091))

    def test_simultaneous_acquisitions_never_exceed_four(self):
        barrier = threading.Barrier(8)

        def acquire(index):
            barrier.wait(timeout=5)
            return playback_sessions.acquire(self.connect, 1, f"device_identifier_{index:04d}", now=1000)

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(acquire, range(8)))
        self.assertEqual(sum(results), 4)
        with closing(self.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM playback_leases").fetchone()[0], 4)

    def test_invalid_identifier_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid"):
            playback_sessions.acquire(self.connect, 1, "short", now=1000)


if __name__ == "__main__":
    unittest.main()
