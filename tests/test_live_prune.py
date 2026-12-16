import sqlite3
import unittest

import app


class LivePruneTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE content (
                id TEXT PRIMARY KEY,
                content_type TEXT NOT NULL,
                enabled INTEGER NOT NULL
            );
            CREATE TABLE live_probe (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                code TEXT NOT NULL DEFAULT '',
                ts INTEGER NOT NULL DEFAULT 0
            );
        """)

    def tearDown(self):
        self.db.close()

    def test_only_probed_dead_live_rows_are_disabled(self):
        self.db.executemany(
            "INSERT INTO content (id, content_type, enabled) VALUES (?, ?, 1)",
            [("live-ok", "live"), ("live-bad", "live"), ("live-unprobed", "live"),
             ("live-nourl", "live"), ("movie-bad", "movie")],
        )
        self.db.executemany(
            "INSERT INTO live_probe (id, status) VALUES (?, ?)",
            [("live-ok", "ok"), ("live-bad", "bad"), ("live-nourl", "nourl"),
             ("movie-bad", "bad")],
        )
        self.assertEqual(app.prune_dead_live_channels(self.db), (1, 0))
        enabled = {
            row["id"]: row["enabled"]
            for row in self.db.execute("SELECT id, enabled FROM content")
        }
        self.assertEqual(enabled["live-bad"], 0)
        self.assertEqual(enabled["live-ok"], 1)
        self.assertEqual(enabled["live-unprobed"], 1)
        self.assertEqual(enabled["live-nourl"], 1)
        self.assertEqual(enabled["movie-bad"], 1)

    def test_prune_is_idempotent(self):
        self.db.execute("INSERT INTO content (id, content_type, enabled) VALUES ('live-bad', 'live', 1)")
        self.db.execute("INSERT INTO live_probe (id, status) VALUES ('live-bad', 'bad')")
        self.assertEqual(app.prune_dead_live_channels(self.db), (1, 0))
        self.assertEqual(app.prune_dead_live_channels(self.db), (0, 0))

    def test_recovered_channel_is_reenabled(self):
        self.db.execute("INSERT INTO content (id, content_type, enabled) VALUES ('live-x', 'live', 1)")
        self.db.execute("INSERT INTO live_probe (id, status) VALUES ('live-x', 'bad')")
        app.prune_dead_live_channels(self.db)
        self.db.execute("UPDATE live_probe SET status = 'ok' WHERE id = 'live-x'")
        self.assertEqual(app.prune_dead_live_channels(self.db), (0, 1))
        self.assertEqual(
            self.db.execute("SELECT enabled FROM content WHERE id = 'live-x'").fetchone()[0], 1
        )

    def test_restore_leaves_manually_disabled_rows_alone(self):
        self.db.execute("INSERT INTO content (id, content_type, enabled) VALUES ('live-y', 'live', 0)")
        self.db.execute("INSERT INTO live_probe (id, status) VALUES ('live-y', 'ok')")
        self.assertEqual(app.prune_dead_live_channels(self.db), (0, 1))


if __name__ == "__main__":
    unittest.main()
