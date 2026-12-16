import sqlite3
import unittest
from unittest import mock

import app


class LiveProbeTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE content (
                id TEXT PRIMARY KEY,
                content_type TEXT NOT NULL,
                enabled INTEGER NOT NULL,
                servers_json TEXT NOT NULL DEFAULT '[]'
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

    def add(self, content_id, url, content_type="live", enabled=1):
        self.db.execute(
            "INSERT INTO content (id, content_type, enabled, servers_json) VALUES (?, ?, ?, ?)",
            (content_id, content_type, enabled, f'[{{"source_url": "{url}"}}]'),
        )

    def probe_with(self, verdicts):
        def fake(url):
            return verdicts.get(url, ("bad", "URLError"))

        return mock.patch.object(app, "_probe_live_url", side_effect=fake)

    def test_only_unprobed_live_rows_are_probed(self):
        self.add("live-new", "http://a/1.m3u8")
        self.add("live-done", "http://a/2.m3u8")
        self.add("live-off", "http://a/3.m3u8", enabled=0)
        self.add("movie-new", "http://a/4.m3u8", content_type="movie")
        self.db.execute("INSERT INTO live_probe (id, status, ts) VALUES ('live-done', 'ok', 9999999999)")

        with self.probe_with({"http://a/1.m3u8": ("ok", "200")}):
            result = app.probe_live_channels(self.db, only_unprobed=True)

        self.assertEqual(result["probed"], 2)
        self.assertEqual(result["ok"], 1)
        self.assertEqual(result["bad"], 1)
        self.assertEqual(
            self.db.execute("SELECT status FROM live_probe WHERE id = 'live-new'").fetchone()[0],
            "ok",
        )

    def test_stale_verdicts_are_rechecked_and_disabled_rows_recover(self):
        self.add("live-off", "http://a/3.m3u8", enabled=0)
        self.db.execute("INSERT INTO live_probe (id, status, code, ts) VALUES ('live-off', 'bad', 'URLError', 1)")

        with self.probe_with({"http://a/3.m3u8": ("ok", "200")}):
            result = app.probe_live_channels(self.db)

        self.assertEqual(result["probed"], 1)
        self.assertEqual(result["restored"], 1)
        self.assertEqual(
            self.db.execute("SELECT enabled FROM content WHERE id = 'live-off'").fetchone()[0], 1
        )

    def test_fresh_verdicts_are_skipped(self):
        self.add("live-fresh", "http://a/fresh.m3u8")
        self.db.execute(
            "INSERT INTO live_probe (id, status, ts) VALUES ('live-fresh', 'ok', ?)",
            (int(app.time.time()),),
        )

        with self.probe_with({}):
            result = app.probe_live_channels(self.db)

        self.assertEqual(result["probed"], 0)

    def test_dead_stream_is_recorded_and_pruned(self):
        self.add("live-dead", "http://a/dead.m3u8")

        with self.probe_with({"http://a/dead.m3u8": ("bad", "URLError")}):
            result = app.probe_live_channels(self.db)

        self.assertEqual(result["bad"], 1)
        self.assertEqual(result["pruned"], 1)
        self.assertEqual(
            self.db.execute("SELECT enabled FROM content WHERE id = 'live-dead'").fetchone()[0], 0
        )

    def test_missing_url_is_recorded_as_bad(self):
        self.db.execute(
            "INSERT INTO content (id, content_type, enabled, servers_json) VALUES ('live-nourl', 'live', 1, '[]')"
        )
        with self.probe_with({}):
            result = app.probe_live_channels(self.db)

        self.assertEqual(result["bad"], 1)
        self.assertEqual(
            self.db.execute("SELECT code FROM live_probe WHERE id = 'live-nourl'").fetchone()[0],
            "nourl",
        )

    def test_limit_bounds_one_batch(self):
        for index in range(5):
            self.add(f"live-{index}", f"http://a/{index}.m3u8")

        with self.probe_with({}):
            result = app.probe_live_channels(self.db, limit=2)

        self.assertEqual(result["probed"], 2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM live_probe").fetchone()[0], 2)

    def test_empty_backlog_is_a_noop(self):
        with self.probe_with({}):
            result = app.probe_live_channels(self.db)

        self.assertEqual(result, {"probed": 0, "ok": 0, "bad": 0, "pruned": 0, "restored": 0})

    def test_reprobe_overwrites_previous_verdict(self):
        self.add("live-flip", "http://a/flip.m3u8")
        self.db.execute("INSERT INTO live_probe (id, status, code) VALUES ('live-flip', 'bad', 'URLError')")
        self.db.execute("UPDATE content SET enabled = 0 WHERE id = 'live-flip'")
        self.db.execute("DELETE FROM live_probe WHERE id = 'live-flip'")

        with self.probe_with({"http://a/flip.m3u8": ("ok", "200")}):
            app.probe_live_channels(self.db)

        row = self.db.execute("SELECT status, code FROM live_probe WHERE id = 'live-flip'").fetchone()
        self.assertEqual((row["status"], row["code"]), ("ok", "200"))


class LiveServerUrlTests(unittest.TestCase):
    def test_prefers_source_url_then_url(self):
        self.assertEqual(app._live_server_url('[{"url": "http://b"}]'), "http://b")
        self.assertEqual(
            app._live_server_url('[{"url": "http://b"}, {"source_url": "http://a"}]'), "http://b"
        )

    def test_handles_garbage(self):
        self.assertEqual(app._live_server_url("not json"), "")
        self.assertEqual(app._live_server_url(""), "")
        self.assertEqual(app._live_server_url('[{"name": "x"}]'), "")


if __name__ == "__main__":
    unittest.main()
