import json
import sqlite3
import time
import unittest
from unittest import mock

import app


class CatalogCountsCacheTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE sync_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        self.saved = dict(app._CATALOG_COUNTS_CACHE)
        app._CATALOG_COUNTS_CACHE.update({"ts": 0.0, "counts": None})
        app._CATALOG_COUNTS_REFRESHING.clear()

    def tearDown(self):
        app._CATALOG_COUNTS_CACHE.update(self.saved)
        app._CATALOG_COUNTS_REFRESHING.clear()
        self.db.close()

    def test_warm_cache_skips_the_expensive_queries(self):
        counts = {"live": 1, "movie": 2, "series": 3, "radio": 4, "total": 10}
        app._CATALOG_COUNTS_CACHE.update({"ts": time.time(), "counts": counts})
        with mock.patch.object(app, "_compute_catalog_counts") as compute:
            self.assertEqual(app.catalog_counts(self.db), counts)
        compute.assert_not_called()

    def test_stale_cache_returns_old_value_and_refreshes_in_background(self):
        counts = {"live": 1, "movie": 2, "series": 3, "radio": 4, "total": 10}
        app._CATALOG_COUNTS_CACHE.update({"ts": time.time() - 10_000, "counts": counts})
        with mock.patch.object(app, "_refresh_catalog_counts_async") as refresh:
            self.assertEqual(app.catalog_counts(self.db), counts)
        refresh.assert_called_once()

    def test_cold_start_uses_persisted_counts(self):
        counts = {"live": 5, "movie": 6, "series": 7, "radio": 8, "total": 26}
        self.db.execute(
            "INSERT INTO sync_state (key, value) VALUES ('catalog_counts_json', ?)",
            (json.dumps(counts),),
        )
        self.db.execute(
            "INSERT INTO sync_state (key, value) VALUES ('catalog_counts_at', ?)",
            (str(int(time.time())),),
        )
        with mock.patch.object(app, "_compute_catalog_counts") as compute, \
                mock.patch.object(app, "_refresh_catalog_counts_async"):
            self.assertEqual(app.catalog_counts(self.db), counts)
        compute.assert_not_called()

    def test_cold_start_without_persisted_counts_computes_once(self):
        counts = {"live": 0, "movie": 0, "series": 0, "radio": 0, "total": 0}
        with mock.patch.object(app, "_compute_catalog_counts", return_value=counts) as compute:
            self.assertEqual(app.catalog_counts(self.db), counts)
        compute.assert_called_once()

    def test_returned_dict_is_a_copy(self):
        counts = {"live": 1, "movie": 2, "series": 3, "radio": 4, "total": 10}
        app._CATALOG_COUNTS_CACHE.update({"ts": time.time(), "counts": counts})
        app.catalog_counts(self.db)["movie"] = 999
        self.assertEqual(app._CATALOG_COUNTS_CACHE["counts"]["movie"], 2)


class LiveSyncTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE sync_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        app.LIVE_SYNC_LOCK.acquire()

    def tearDown(self):
        if app.LIVE_SYNC_LOCK.locked():
            app.LIVE_SYNC_LOCK.release()
        self.db.close()

    def test_success_records_summary_and_clears_running_flag(self):
        app.LIVE_SYNC_LOCK.release()
        result = {"imported": 3, "duplicates": 1, "repaired": 0, "total": 9}
        with mock.patch.object(app, "connect_db", return_value=self.db), \
                mock.patch.object(app, "system_admin_id", return_value=1), \
                mock.patch.object(app, "sync_iptv_org_into_db", return_value=result):
            self.assertEqual(app.run_live_catalog_sync(), result)
        state = dict(self.db.execute("SELECT key, value FROM sync_state").fetchall())
        self.assertEqual(state["live_sync_running"], "0")
        self.assertEqual(json.loads(state["live_sync_last_summary"]), result)
        self.assertEqual(state["live_sync_last_error"], "")

    def test_failure_is_recorded_and_lock_released(self):
        app.LIVE_SYNC_LOCK.release()
        with mock.patch.object(app, "connect_db", return_value=self.db), \
                mock.patch.object(app, "system_admin_id", return_value=1), \
                mock.patch.object(app, "sync_iptv_org_into_db", side_effect=ValueError("boom")):
            self.assertEqual(app.run_live_catalog_sync(), {"error": "boom"})
        state = dict(self.db.execute("SELECT key, value FROM sync_state").fetchall())
        self.assertEqual(state["live_sync_last_error"], "boom")
        self.assertEqual(state["live_sync_running"], "0")
        self.assertFalse(app.LIVE_SYNC_LOCK.locked())

    def test_concurrent_run_is_skipped(self):
        with mock.patch.object(app, "sync_iptv_org_into_db") as sync:
            self.assertEqual(app.run_live_catalog_sync(), {"skipped": True})
        sync.assert_not_called()


if __name__ == "__main__":
    unittest.main()
