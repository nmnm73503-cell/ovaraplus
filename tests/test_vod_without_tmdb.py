import http.client
import json
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import app


class VodWithoutTmdbTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = mock.patch.object(app, "DATABASE", Path(self.temp.name) / "catalog.sqlite")
        self.database.start()
        self.user = mock.patch.object(app.OvaraHandler, "current_user", return_value={
            "id": 1, "email": "user@example.test", "role": "subscriber",
        })
        self.user.start()
        with closing(app.connect_db()) as db, db:
            db.executescript("""
                CREATE TABLE content (
                    id TEXT PRIMARY KEY, title TEXT, category TEXT, description TEXT,
                    servers_json TEXT, content_type TEXT, country TEXT, poster_url TEXT,
                    enabled INTEGER, release_year INTEGER, tmdb_id TEXT,
                    genres_json TEXT, metadata_source TEXT, metadata_status TEXT,
                    imdb_rating REAL, tmdb_rating REAL, rating_votes INTEGER,
                    popularity REAL, added_at TEXT
                );
                CREATE TABLE subscriptions (user_id INTEGER, status TEXT, expires_at TEXT);
                CREATE TABLE wikidata_movie_metadata (
                    content_id TEXT PRIMARY KEY, title TEXT, release_year INTEGER, status TEXT, imdb_id TEXT
                );
                CREATE TABLE tvmaze_metadata (tvmaze_id INTEGER PRIMARY KEY, imdb_id TEXT);
                INSERT INTO subscriptions VALUES (1, 'active', '2999-01-01T00:00:00+00:00');
            """)
            for content_id, kind, servers in (
                ("local-movie", "movie", [{"url": "https://example.test/movie.mp4"}]),
                ("local-series", "series", [{"url": "https://example.test/episode.mp4"}]),
                ("metadata-only", "movie", [{"provider": "tmdb", "ref": "123"}]),
            ):
                db.execute(
                    """INSERT INTO content VALUES (?, ?, 'Drama', '', ?, ?, '', '', 1,
                       0, NULL, '[]', '', '', NULL, NULL, 0, NULL, '')""",
                    (content_id, content_id, json.dumps(servers), kind),
                )
            db.execute("INSERT INTO wikidata_movie_metadata VALUES "
                       "('local-movie', 'local-movie', 0, 'matched', 'tt123')")
            db.execute("UPDATE content SET id='vod-tvmaze-42', metadata_source='tvmaze', "
                       "metadata_status='verified' WHERE id='local-series'")
            db.execute("INSERT INTO tvmaze_metadata VALUES (42, 'tt456')")
        self.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()
        self.user.stop()
        self.database.stop()
        self.temp.cleanup()

    def get(self, path):
        with closing(http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as client:
            client.request("GET", path)
            response = client.getresponse()
            return response.status, json.loads(response.read())

    def test_details_and_play_allow_configured_vod_without_tmdb(self):
        for content_id in ("local-movie", "vod-tvmaze-42"):
            with self.subTest(content_id=content_id):
                status, payload = self.get("/api/content/" + content_id)
                self.assertEqual(status, 200)
                self.assertEqual(payload["id"], content_id)
                with mock.patch.object(app, "resolve_saved_playback_servers", return_value=[
                    {"name": "Server 1", "url": "https://example.test/video.mp4"},
                ]):
                    status, payload = self.get("/api/content/" + content_id + "/play")
                self.assertEqual(status, 200)
                self.assertEqual(len(payload["servers"]), 1)

    def test_metadata_only_item_remains_unavailable(self):
        for suffix in ("", "/play"):
            with self.subTest(suffix=suffix):
                status, _ = self.get("/api/content/metadata-only" + suffix)
                self.assertEqual(status, 404)

    def test_series_uses_only_the_selected_episode_source(self):
        episode_servers = [
            {"url": "https://example.test/one.mp4", "se": 1, "ep": 1},
            {"url": "https://example.test/two.mp4", "se": 1, "ep": 2},
        ]
        with closing(app.connect_db()) as db, db:
            db.execute("UPDATE content SET servers_json=? WHERE id='vod-tvmaze-42'", (json.dumps(episode_servers),))
        with mock.patch.object(app, "resolve_saved_playback_servers", side_effect=lambda rows: rows) as resolve:
            status, payload = self.get("/api/content/vod-tvmaze-42/play?se=1&ep=2")
        self.assertEqual(status, 200)
        self.assertEqual(resolve.call_args.args[0], [episode_servers[1]])
        self.assertEqual(payload["servers"][0]["url"], episode_servers[1]["url"])
        self.assertEqual(self.get("/api/content/vod-tvmaze-42/play?se=0&ep=2")[0], 400)
        self.assertEqual(self.get("/api/content/vod-tvmaze-42/play?se=invalid&ep=2")[0], 400)

    def test_unqualified_series_source_is_not_used_for_every_episode(self):
        with mock.patch.object(app, "resolve_saved_playback_servers", return_value=[]) as resolve, \
                mock.patch.object(app, "resolve_drama_channel", side_effect=ValueError("No source")):
            status, _ = self.get("/api/content/vod-tvmaze-42/play?se=1&ep=2")
        self.assertEqual(status, 502)
        self.assertEqual(resolve.call_args.args[0], [])

    def test_series_requests_strict_moviebox_episode_resolution(self):
        with closing(app.connect_db()) as db, db:
            db.execute("UPDATE content SET servers_json=? WHERE id='vod-tvmaze-42'",
                       (json.dumps([{"provider": "moviebox", "ref": "subject"}]),))
        with mock.patch.object(app.providers, "resolve", return_value=(
            [{"source_url": "https://example.test/two.mp4"}], "detail"
        )) as resolve, mock.patch.object(app, "resolve_saved_playback_servers", side_effect=[
            [], [{"name": "Server 1", "url": "https://example.test/two.mp4"}],
        ]):
            status, _ = self.get("/api/content/vod-tvmaze-42/play?se=1&ep=2")
        self.assertEqual(status, 200)
        self.assertTrue(resolve.call_args.kwargs["strict_episode"])
        self.assertEqual(resolve.call_args.args[:3], ("subject", 1, 2))

    def test_about_uses_verified_imdb_id_instead_of_guessing_by_title(self):
        response = {"Response": "True", "imdbID": "tt123", "Type": "movie",
                    "imdbRating": "8.3", "Plot": "A verified plot."}
        app.omdb_browse._CACHE.clear()
        with mock.patch.object(app.omdb_browse, "_get", return_value=response) as get:
            status, payload = self.get("/api/content/local-movie/about")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"imdb": "8.3", "plot": "A verified plot."})
        get.assert_called_once_with({"i": "tt123", "plot": "short"})
        with closing(app.connect_db()) as db:
            self.assertIsNone(db.execute(
                "SELECT imdb_rating FROM content WHERE id='local-movie'"
            ).fetchone()[0])

    def test_about_rejects_mismatched_metadata_and_hides_unproven_cached_ratings(self):
        with closing(app.connect_db()) as db, db:
            db.execute("UPDATE content SET imdb_rating=9.9 WHERE id='local-movie'")
        status, item = self.get("/api/content/local-movie")
        self.assertEqual(status, 200)
        self.assertIsNone(item["imdb_rating"])
        app.omdb_browse._CACHE.clear()
        with mock.patch.object(app.omdb_browse, "_get", return_value={
            "Response": "True", "imdbID": "tt999", "Type": "movie", "imdbRating": "9.0",
        }):
            self.assertEqual(self.get("/api/content/local-movie/about")[0], 502)
        with mock.patch.object(app.omdb_browse, "_get") as get:
            status, result = self.get("/api/content/metadata-only/about")
        self.assertEqual(status, 200)
        self.assertIsNone(result["imdb"])
        get.assert_not_called()

    def test_about_rejects_wrong_media_type_and_accepts_missing_rating(self):
        app.omdb_browse._CACHE.clear()
        with mock.patch.object(app.omdb_browse, "_get", return_value={
            "Response": "True", "imdbID": "tt456", "Type": "movie", "imdbRating": "8.0",
        }):
            self.assertEqual(self.get("/api/content/vod-tvmaze-42/about")[0], 502)
        with mock.patch.object(app.omdb_browse, "_get", return_value={
            "Response": "True", "imdbID": "tt456", "Type": "series",
            "imdbRating": "N/A", "Plot": "N/A",
        }):
            status, payload = self.get("/api/content/vod-tvmaze-42/about")
        self.assertEqual(status, 200)
        self.assertIsNone(payload["imdb"])


if __name__ == "__main__":
    unittest.main()
