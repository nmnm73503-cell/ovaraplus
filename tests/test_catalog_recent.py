import json
import sqlite3
import unittest

import app
import providors


class RecentCatalogTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute(
            """CREATE TABLE content (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                servers_json TEXT NOT NULL,
                content_type TEXT NOT NULL,
                enabled INTEGER NOT NULL,
                release_year INTEGER NOT NULL,
                tmdb_id TEXT,
                rating_votes INTEGER NOT NULL,
                tmdb_rating REAL,
                imdb_rating REAL,
                popularity REAL,
                genres_json TEXT NOT NULL DEFAULT '[]',
                added_at TEXT NOT NULL DEFAULT ''
            )"""
        )
        rows = [
            ("z-old-add", "Zulu Newer Release", 2026, "2026-01-01T10:00:00.000Z"),
            ("a-new-add", "Alpha Older Release", 1985, "2026-02-01T10:00:00.000Z"),
            ("m-middle", "Middle Release", 2024, "2026-01-15T10:00:00.000Z"),
        ]
        self.db.executemany(
            """INSERT INTO content
               (id, title, category, description, servers_json, content_type, enabled,
                release_year, tmdb_id, rating_votes, tmdb_rating, popularity, added_at)
               VALUES (?, ?, 'Drama', '', ?, 'movie', 1, ?, ?, 1000, 7.5, 50, ?)""",
            [
                (content_id, title, json.dumps([{"url": "https://media.example/movie.mp4"}]),
                 year, f"tmdb-{content_id}", added_at)
                for content_id, title, year, added_at in rows
            ],
        )
        self.db.execute("UPDATE content SET category = 'Mystery' WHERE id = 'a-new-add'")
        self.db.execute(
            """INSERT INTO content
               (id, title, category, description, servers_json, content_type, enabled,
                release_year, tmdb_id, rating_votes, tmdb_rating, popularity, added_at)
               VALUES ('before-cutoff', 'Pre-1985 Mystery', 'Mystery', '', ?, 'movie', 1,
                       1984, 'tmdb-old', 5000, 9.0, 100, '2026-03-01T10:00:00.000Z')""",
            (json.dumps([{"url": "https://media.example/old.mp4"}]),),
        )

    def tearDown(self):
        self.db.close()

    def test_recent_sort_uses_catalog_added_timestamp_not_title_or_release_year(self):
        _total, rows = app.fetch_catalog_page(
            self.db,
            content_type="movie",
            limit=10,
            sort="recent",
        )

        self.assertEqual(
            [row["id"] for row in rows],
            ["before-cutoff", "a-new-add", "m-middle", "z-old-add"],
        )
        self.assertEqual(rows[1]["release_year"], 1985)

    def test_genre_catalog_includes_older_titles(self):
        _total, rows = app.fetch_catalog_page(
            self.db,
            content_type="movie",
            limit=10,
            category="Mystery",
        )

        self.assertEqual([row["id"] for row in rows], ["a-new-add", "before-cutoff"])

    def test_older_titles_are_available_in_search(self):
        _total, rows = app.fetch_catalog_page(
            self.db,
            content_type="movie",
            query="Pre-1985 Mystery",
            limit=10,
        )

        self.assertEqual([row["id"] for row in rows], ["before-cutoff"])

    def test_older_series_are_available(self):
        self.db.execute(
            """INSERT INTO content
               (id, title, category, description, servers_json, content_type, enabled,
                release_year, tmdb_id, rating_votes, tmdb_rating, popularity, added_at)
               VALUES ('old-series', 'Older Mystery Series', 'Mystery', '', ?, 'series', 1,
                       1984, 'tmdb-old-series', 5000, 9.0, 100, '2026-03-01T10:00:00.000Z')""",
            (json.dumps([{"url": "https://media.example/old-series.mp4"}]),),
        )
        self.db.execute(
            """INSERT INTO content
               (id, title, category, description, servers_json, content_type, enabled,
                release_year, tmdb_id, rating_votes, tmdb_rating, popularity, added_at)
               VALUES ('new-series', 'Newer Mystery Series', 'Mystery', '', ?, 'series', 1,
                       1985, 'tmdb-new-series', 5000, 9.0, 100, '2026-03-02T10:00:00.000Z')""",
            (json.dumps([{"url": "https://media.example/new-series.mp4"}]),),
        )

        _total, rows = app.fetch_catalog_page(
            self.db,
            content_type="series",
            limit=10,
            category="Mystery",
            sort="recent",
        )

        self.assertEqual([row["id"] for row in rows], ["new-series", "old-series"])

    def test_uploaded_titles_are_not_filtered_by_title_heuristics(self):
        music_titles = [
            ("music-compilation", "Audio Espoir 2000 - Best Of Non-Stop Compilation"),
            ("dj-collab", "DJ Skapter FT Shimza"),
        ]
        for content_id, title in music_titles:
            self.db.execute(
                """INSERT INTO content
                   (id, title, category, description, servers_json, content_type, enabled,
                    release_year, tmdb_id, rating_votes, tmdb_rating, popularity, added_at)
                   VALUES (?, ?, 'Action', '', ?, 'movie', 1, 2024, ?, 5000, 9.0, 100, ?)""",
                (
                    content_id,
                    title,
                    json.dumps([{"url": "https://media.example/music.mp4"}]),
                    f"tmdb-{content_id}",
                    "2026-03-03T10:00:00.000Z",
                ),
            )

        for selected_category in ("", "Action"):
            _total, rows = app.fetch_catalog_page(
                self.db,
                content_type="movie",
                limit=10,
                category=selected_category,
                sort="recent",
            )

            visible_titles = {row["title"] for row in rows}
            self.assertIn(music_titles[0][1], visible_titles)
            self.assertIn(music_titles[1][1], visible_titles)

    def test_playable_title_needs_no_metadata_but_metadata_only_is_hidden(self):
        for content_id, content_type, servers in (
            ("local-movie", "movie", [{"url": "https://media.example/local.mp4"}]),
            ("local-series", "series", [{"url": "https://media.example/episode.mp4"}]),
            ("no-stream", "movie", [{"provider": "tmdb", "ref": "123"}]),
        ):
            self.db.execute(
                """INSERT INTO content
                   (id, title, category, description, servers_json, content_type, enabled,
                    release_year, tmdb_id, rating_votes)
                   VALUES (?, ?, 'Drama', '', ?, ?, 1, 0, NULL, 0)""",
                (content_id, "A " + content_id, json.dumps(servers), content_type),
            )
        for kind, expected in (("movie", "local-movie"), ("series", "local-series")):
            _total, rows = app.fetch_catalog_page(self.db, content_type=kind, limit=30)
            ids = {row["id"] for row in rows}
            self.assertIn(expected, ids)
            self.assertNotIn("no-stream", ids)

    def test_music_album_patterns_are_rejected_during_import_classification(self):
        self.assertTrue(providors.is_vod_junk_item({
            "title": "Audio Espoir 2000 - Best Of Non-Stop Compilation",
            "content_type": "movie",
        }))
        self.assertTrue(providors.is_vod_junk_item({
            "title": "DJ Skapter FT Shimza",
            "content_type": "movie",
        }))

    def test_legacy_rows_without_added_timestamp_follow_timestamped_rows(self):
        self.db.execute(
            """INSERT INTO content
               (id, title, category, description, servers_json, content_type, enabled,
                release_year, tmdb_id, rating_votes, tmdb_rating, popularity, added_at)
               VALUES ('legacy', 'Legacy Row', 'Drama', '', ?, 'movie', 1,
                       2025, 'tmdb-legacy', 1000, 7.5, 50, '')""",
            (json.dumps([{"url": "https://media.example/legacy.mp4"}]),),
        )

        _total, rows = app.fetch_catalog_page(
            self.db,
            content_type="movie",
            limit=10,
            sort="recent",
        )

        self.assertEqual(rows[-1]["id"], "legacy")


if __name__ == "__main__":
    unittest.main()
