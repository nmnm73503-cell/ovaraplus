import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import app
import playlist_refresh


class PlaylistRefreshTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.database = self.path / "catalog.sqlite"
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE sync_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE content (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, category TEXT NOT NULL,
                    description TEXT NOT NULL, servers_json TEXT NOT NULL,
                    content_type TEXT NOT NULL, country TEXT NOT NULL,
                    poster_url TEXT NOT NULL, enabled INTEGER NOT NULL
                );
            """)
        self.url = "https://example.test/playlist"
        self.m3u = '#EXTM3U\n#EXTINF:-1 tvg-id="Example.us" group-title="News",Example\nhttps://media.example.test/live.m3u8\n'

    def tearDown(self):
        self.temp.cleanup()

    def connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def refresh(self, now):
        return playlist_refresh.refresh_due_sources(
            self.path, [self.url], self.connect, app.parse_iptv_org_playlist,
            app.merge_playlist_catalog, now=now,
        )

    def test_scheduled_refresh_is_daily_and_keeps_source_group(self):
        with mock.patch.object(playlist_refresh, "download_playlist", return_value=self.m3u) as download:
            self.assertEqual(self.refresh(100000)[0][1], "ok")
            self.assertEqual(self.refresh(100001), [])
            self.assertEqual(self.refresh(100000 + 86400)[0][1], "ok")
        self.assertEqual(download.call_count, 2)
        with closing(self.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM content").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT category FROM content").fetchone()[0], "News")

    def test_failed_or_invalid_feed_preserves_existing_content_and_records_error(self):
        with mock.patch.object(playlist_refresh, "download_playlist", return_value=self.m3u):
            self.refresh(100000)
        with mock.patch.object(playlist_refresh, "download_playlist", return_value="<html>error</html>"):
            result = self.refresh(100000 + 86400)
        self.assertEqual(result[0][1:], ("error", "ValueError"))
        with closing(self.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM content").fetchone()[0], 1)
            error = db.execute("SELECT value FROM sync_state WHERE key LIKE '%:error'").fetchone()
            self.assertEqual(error["value"], "ValueError")

    def test_only_explicit_https_sources_are_accepted(self):
        self.assertEqual(playlist_refresh.configured_sources(""), [])
        self.assertEqual(playlist_refresh.configured_sources(self.url + "," + self.url), [self.url])
        for value in ("http://example.test/list", "https://user:pass@example.test/list"):
            with self.assertRaises(ValueError):
                playlist_refresh.configured_sources(value)

    def test_channel_does_not_merge_into_movie_with_same_name(self):
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO content VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("movie", "Example", "Drama", "", "[]", "movie", "United States", "", 1),
            )
        with mock.patch.object(playlist_refresh, "download_playlist", return_value=self.m3u):
            self.refresh(100000)
        with closing(self.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM content").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT servers_json FROM content WHERE id='movie'").fetchone()[0], "[]")


if __name__ == "__main__":
    unittest.main()
