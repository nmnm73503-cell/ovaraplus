import http.client
import json
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import app


class ContentTagTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = mock.patch.object(app, "DATABASE", Path(self.temp.name) / "tags.sqlite")
        self.database.start()
        self.sessions = mock.patch.object(app, "SESSIONS", {"test-token": (1, time.time() + 300)})
        self.sessions.start()
        with closing(app.connect_db()) as db, db:
            db.executescript("""
                CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, role TEXT);
                CREATE TABLE content (
                    id TEXT PRIMARY KEY, title TEXT, servers_json TEXT, content_type TEXT,
                    enabled INTEGER, genres_json TEXT, metadata_source TEXT,
                    metadata_status TEXT, tmdb_id TEXT
                );
                INSERT INTO users VALUES (1, 'user@example.test', 'subscriber');
                INSERT INTO content VALUES (
                    'series-1', 'A series', '[{"se": 2, "ep": 3}]', 'series',
                    1, '["Drama","Mystery"]', 'tmdb', 'verified', '123'
                );
            """)
        self.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()
        self.sessions.stop()
        self.database.stop()
        self.temp.cleanup()

    def get_episodes(self, authenticated=True):
        with closing(http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)) as client:
            headers = {"Cookie": "ovara_session=test-token"} if authenticated else {}
            client.request("GET", "/api/content/series-1/episodes", headers=headers)
            response = client.getresponse()
            return response.status, json.loads(response.read())

    def test_native_fallback_and_external_episodes_inherit_tags(self):
        expected = [
            {"category": "genre", "value": "Drama", "source": "tmdb"},
            {"category": "genre", "value": "Mystery", "source": "tmdb"},
        ]
        with mock.patch.object(app, "fetch_tvmaze_show_id", return_value=""):
            status, payload = self.get_episodes()
        self.assertEqual(status, 200)
        self.assertEqual(payload["episodes"], [{
            "season": 2, "episode": 3, "title": "S02E03", "tags": expected,
        }])
        with mock.patch.object(app, "fetch_tvmaze_show_id", return_value="42"), \
                mock.patch.object(app, "fetch_tvmaze_episodes", return_value=[
                    {"season": 1, "episode": 1, "title": "Pilot"},
                ]):
            status, payload = self.get_episodes()
        self.assertEqual(status, 200)
        self.assertEqual(payload["episodes"][0]["tags"], expected)

    def test_no_tags_for_unverified_series_and_auth_still_required(self):
        status, _ = self.get_episodes(authenticated=False)
        self.assertEqual(status, 401)
        with closing(app.connect_db()) as db, db:
            db.execute("UPDATE content SET metadata_status = 'unmatched'")
        with mock.patch.object(app, "fetch_tvmaze_show_id", return_value=""):
            status, payload = self.get_episodes()
        self.assertEqual(status, 200)
        self.assertEqual(payload["episodes"][0]["tags"], [])

    def test_catalog_tags_do_not_change_existing_genres(self):
        item = app.catalog_item_from_row({
            "content_type": "movie", "genres_json": '["Action", "Drama"]',
            "metadata_source": "tmdb", "metadata_status": "verified",
            "tmdb_id": "42", "servers_json": "[]",
        }, False)
        self.assertEqual(item["genres"], ["Action", "Drama"])
        self.assertEqual([tag["value"] for tag in item["tags"]], ["Action", "Drama"])


if __name__ == "__main__":
    unittest.main()
