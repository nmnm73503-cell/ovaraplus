import http.client
import json
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import app


class LargeCatalogBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(app, "DATABASE", Path(self.temp.name) / "catalog.sqlite"),
            mock.patch.object(app, "VOD_PAGINATION_THRESHOLD", 5),
            mock.patch.object(app, "DEMO_MODE", False),
            mock.patch.dict("os.environ", {"OVARA_ADMIN_PASSWORD": "test-password"}),
            # Keep the live Cinemeta shelves out of the assertions.
            mock.patch.object(app.vod_catalog, "trending", return_value=[]),
            mock.patch.object(app.vod_catalog, "new_releases", return_value=[]),
        ]
        for patch in self.patches:
            patch.start()
        app._VOD_RECOMMENDATION_CACHE.clear()
        app.initialize_db()
        with closing(app.connect_db()) as db, db:
            db.executemany(
                """INSERT INTO content (id, title, category, description, servers_json, content_type, country, enabled)
                   VALUES (?, ?, 'News', '', '[]', 'live', '', 1)""",
                [(f"channel-{n}", f"Channel {n}") for n in range(10)],
            )
        self.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def get(self, path):
        with closing(http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as client:
            client.request("GET", path)
            response = client.getresponse()
            body = response.read()
            return response.status, json.loads(body), len(body)

    def test_large_live_catalog_does_not_bulk_load_on_bootstrap(self):
        status, payload, length = self.get("/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(payload["catalog_mode"], "paginated")
        self.assertEqual(payload["content"], [])
        self.assertEqual(payload["content_counts"]["live"], 10)
        self.assertLess(length, 50000)
        status, page, _ = self.get("/api/catalog?view=live&limit=3")
        self.assertEqual(status, 200)
        self.assertEqual(page["total"], 10)
        self.assertEqual(len(page["items"]), 3)

    def test_admin_search_is_protected_and_includes_disabled_items(self):
        with closing(app.connect_db()) as db, db:
            db.execute("UPDATE content SET enabled = 0 WHERE id = 'channel-1'")
        self.assertEqual(self.get("/api/admin/content?q=Channel%201")[0], 401)
        with mock.patch.object(app.OvaraHandler, "current_user", return_value={"id": 1, "role": "admin"}):
            status, payload, _ = self.get("/api/admin/content?q=Channel%201")
        self.assertEqual(status, 200)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["enabled"], 0)

    def test_catalog_fallback_does_not_claim_unverified_trending(self):
        with closing(app.connect_db()) as db, db:
            db.execute(
                """INSERT INTO content
                   (id, title, category, description, servers_json, content_type, country, enabled)
                   VALUES ('movie-one', 'Example Movie', 'Movies', '',
                           '[{"url":"https://example.test/video.mp4"}]', 'movie', '', 1)"""
            )
        with mock.patch.object(app.movie_recommendations, "browse_shelves", side_effect=ValueError("not configured")):
            with mock.patch.object(app, "verified_vod_shelf", wraps=app.verified_vod_shelf) as shelf_builder:
                status, payload, _ = self.get("/api/recommendations/movies?limit=4")
                self.assertEqual(shelf_builder.call_count, 2)
                status, cached_payload, _ = self.get("/api/recommendations/movies?limit=4")
                self.assertEqual(shelf_builder.call_count, 2)
            self.assertEqual(status, 200)
            self.assertEqual(cached_payload, payload)
        self.assertEqual(payload["source"], "catalog")
        self.assertEqual(payload["items"], [])
        self.assertEqual([row["id"] for row in payload["rows"]], ["new", "popular"])
        self.assertTrue(all(not row["items"] and row["note"] for row in payload["rows"]))

    def test_recommendation_shelves_deduplicate_title_year_across_ids(self):
        rows = app.deduplicate_recommendation_rows([
            {"id": "new", "items": [
                {"id": "provider-a", "title": "Shared Film", "content_type": "movie", "year": 2024},
            ]},
            {"id": "popular", "items": [
                {"id": "provider-b", "title": "Shared Film", "content_type": "movie", "year": 2024},
                {"id": "provider-c", "title": "Shared Film", "content_type": "movie", "year": 2025},
            ]},
        ])
        self.assertEqual([item["id"] for item in rows[0]["items"]], ["provider-a"])
        self.assertEqual([item["id"] for item in rows[1]["items"]], ["provider-c"])

    def test_home_recommendations_use_local_catalog_without_provider_requests(self):
        with closing(app.connect_db()) as db, db:
            for n in range(10):
                content_id = f"verified-local-{n}"
                db.execute(
                    """INSERT INTO content
                       (id, title, category, description, servers_json, content_type, country,
                        enabled, release_year, genres_json, metadata_source, metadata_status,
                        metadata_match_score, popularity)
                       VALUES (?, ?, 'Movies', '', '[{"url":"https://example.test/video.mp4"}]',
                               'movie', '', 1, ?, '["Drama"]', 'wikidata', 'verified', 0.99, ?)""",
                    (content_id, f"Local movie {n}", 2020 + n, 100 - n),
                )
                db.execute(
                    """INSERT INTO wikidata_movie_metadata
                       VALUES (?, ?, ?, 'matched', ?, ?, '[]', '["Drama"]', '2026-01-01')""",
                    (content_id, f"Local movie {n}", 2020 + n, f"Q{n + 1}", f"tt{n + 100}"),
                )

        status, payload, _ = self.get("/api/recommendations/movies?limit=4")
        self.assertEqual(status, 200)
        rows = {row["id"]: row for row in payload["rows"]}
        self.assertEqual([item["title"] for item in rows["new"]["items"]], [
            "Local movie 9", "Local movie 8", "Local movie 7", "Local movie 6",
        ])
        self.assertEqual([item["title"] for item in rows["popular"]["items"]], [
            "Local movie 0", "Local movie 1", "Local movie 2", "Local movie 3",
        ])
        self.assertEqual([item["title"] for item in rows["genre-Drama"]["items"]], [
            "Local movie 5", "Local movie 4",
        ])
        row_titles = [
            item["title"]
            for row in payload["rows"]
            for item in row["items"]
        ]
        self.assertEqual(len(row_titles), len(set(row_titles)))
        app.vod_catalog.trending.assert_not_called()
        app.vod_catalog.new_releases.assert_not_called()

    def test_home_shelf_rankings_use_covering_order_indexes(self):
        orderings = {
            "content_vod_home_new": "release_year DESC, title COLLATE NOCASE, id",
            "content_vod_home_popular": (
                "COALESCE(popularity, 0) DESC, COALESCE(rating_votes, 0) DESC, "
                "COALESCE(imdb_rating, -1) DESC, COALESCE(tmdb_rating, -1) DESC, "
                "release_year DESC, title COLLATE NOCASE, id"
            ),
        }
        with closing(app.connect_db()) as db:
            for index_name, ordering in orderings.items():
                plan = db.execute(
                    f"""EXPLAIN QUERY PLAN SELECT id FROM content
                        WHERE content_type = ? AND enabled = 1
                          AND ({app.VERIFIED_VOD_METADATA_SQL})
                          AND ({app.PLAYABLE_VOD_SOURCE_SQL})
                          AND ({app.IMDB_IDENTIFIED_VOD_SQL})
                          AND release_year >= 1900
                        ORDER BY {ordering}""",
                    ("movie",),
                ).fetchall()
                details = [row["detail"] for row in plan]
                self.assertTrue(any(index_name in detail for detail in details), details)
                self.assertFalse(any("USE TEMP B-TREE FOR ORDER BY" in detail for detail in details), details)

    def test_startup_warms_default_movie_and_series_recommendations(self):
        app._warm_vod_recommendation_shelves()
        for kind in ("movie", "series"):
            key = (str(app.DATABASE), kind, 12, 1, "")
            self.assertIn(key, app._VOD_RECOMMENDATION_CACHE)
            self.assertEqual(app._VOD_RECOMMENDATION_CACHE[key]["payload"]["source"], "catalog")

    def test_verified_genres_appear_on_home_shelves_and_first_in_grid(self):
        with closing(app.connect_db()) as db, db:
            for n in range(5):
                db.execute(
                    """INSERT INTO content
                       (id, title, category, description, servers_json, content_type, country, enabled,
                        release_year, genres_json, metadata_source, metadata_status, metadata_match_score)
                       VALUES (?, ?, 'Movies', '', '[{"url":"https://example.test/video.mp4"}]',
                               'movie', '', 1, ?, ?, 'wikidata', 'verified', 0.99)""",
                    (f"verified-{n}", f"Verified {n}", 2020 + n,
                     '["Drama", "Comedy"]' if n == 0 else '["Drama"]' if n < 4 else '["Comedy"]'),
                )
                db.execute(
                    """INSERT INTO wikidata_movie_metadata VALUES (?, ?, ?, 'matched', 'Q1', ?,
                       '["drama film"]', '["Drama"]', '2026-01-01')""",
                    (f"verified-{n}", f"Verified {n}", 2020 + n, f"tt{n + 100}"),
                )
            db.execute(
                """INSERT INTO content (id, title, category, description, servers_json, content_type, country,
                                        enabled, release_year)
                   VALUES ('junk', 'Unverified', 'Movies', '', '[{"url":"https://example.test/clip.mp4"}]',
                           'movie', '', 1, 2099)"""
            )
            db.execute(
                """INSERT INTO content (id, title, category, description, servers_json, content_type, country,
                                        enabled, release_year, genres_json, metadata_source, metadata_status)
                   VALUES ('vod-tvmaze-42', 'Example series', 'Series', '',
                           '[{"provider":"moviebox","ref":"series-42"}]',
                           'series', '', 1, 2022, '["Drama"]', 'tvmaze', 'verified')"""
            )
            db.execute("INSERT INTO tvmaze_metadata VALUES (42, '2022-01-01', '[\"Drama\"]', 'tt123', '2026-01-01')")
            db.execute(
                """INSERT INTO content (id, title, category, description, servers_json, content_type, country,
                                        enabled, release_year, genres_json, metadata_source, metadata_status)
                   VALUES ('vod-tvmaze-43', 'Metadata only', 'Series', '',
                           '[{"provider":"tvmaze","ref":"43"}]',
                           'series', '', 1, 2023, '["Drama"]', 'tvmaze', 'verified')"""
            )
        with mock.patch.object(app.movie_recommendations, "browse_shelves", side_effect=ValueError("not configured")):
            _, movies, _ = self.get("/api/recommendations/movies?limit=4")
            _, next_movies, _ = self.get("/api/recommendations/movies?limit=4&page=2")
            _, dramas, _ = self.get("/api/recommendations/movies?limit=4&genre=Drama")
            _, series, _ = self.get("/api/recommendations/series?limit=4")
        first = next(row for row in movies["rows"] if row["id"] == "new")
        self.assertEqual(len(first["items"]), 4)
        self.assertTrue(all(item["tags"] and item["tags"][0]["value"] == "Drama"
                            for item in first["items"] if item["id"] != "verified-4"))
        row_ids = [
            item["id"]
            for row in movies["rows"]
            for item in row["items"]
        ]
        self.assertEqual(len(row_ids), len(set(row_ids)))
        self.assertIn("verified-4", row_ids)
        self.assertFalse(any(row["id"].startswith("genre-") for row in movies["rows"]))
        filtered_new = next(row for row in dramas["rows"] if row["id"] == "new")
        self.assertTrue(all(item["tags"][0]["value"] == "Drama" for item in filtered_new["items"]))
        series_new = next(row for row in series["rows"] if row["id"] == "new")
        self.assertEqual([item["id"] for item in series_new["items"]], ["vod-tvmaze-42"])
        self.assertFalse(any(row["id"].startswith("genre-") for row in series["rows"]))
        self.assertTrue(all(len({item["id"] for row in payload["rows"] for item in row["items"]})
                            == sum(len(row["items"]) for row in payload["rows"])
                            for payload in (next_movies, dramas, series)))
        _, grid, _ = self.get("/api/catalog?view=movie&limit=6&sort=verified")
        self.assertEqual(grid["total"], 5)
        self.assertNotIn("junk", [item["id"] for item in grid["items"]])

    def test_old_titles_start_on_page_51_and_unmatched_are_hidden(self):
        with closing(app.connect_db()) as db, db:
            for content_id, year in (("new", 2024), ("old", 1999), ("unmatched", 2023)):
                db.execute(
                    """INSERT INTO content (id,title,category,description,servers_json,content_type,
                           country,enabled,release_year,genres_json,metadata_source,metadata_status,metadata_match_score)
                       VALUES (?, ?, 'Movies', '', '[{"url":"https://example.test/film.mp4"}]',
                               'movie', '', 1, ?, '["Drama"]', 'wikidata', 'verified', 0.99)""",
                    (content_id, f"Film {content_id}", year),
                )
                if content_id != "unmatched":
                    db.execute("INSERT INTO wikidata_movie_metadata VALUES (?, ?, ?, 'matched', 'Q1', 'tt123', "
                               "'[]', '[\"Drama\"]', '2026-01-01')", (content_id, f"Film {content_id}", year))
        _, first, _ = self.get("/api/catalog?view=movie&offset=0&limit=30")
        _, gap, _ = self.get("/api/catalog?view=movie&offset=1470&limit=30")
        _, old, _ = self.get("/api/catalog?view=movie&offset=1500&limit=30")
        self.assertEqual(first["total"], 2)
        self.assertEqual(first["pagination_slots"], 1501)
        self.assertEqual([item["id"] for item in first["items"]], ["new"])
        self.assertEqual(gap["items"], [])
        self.assertEqual([item["id"] for item in old["items"]], ["old"])

    def test_tvmaze_metadata_has_attribution_and_bounded_pages(self):
        with closing(app.connect_db()) as db, db:
            db.execute("INSERT INTO tvmaze_metadata VALUES (42, '2021-05-01', '[\"Drama\"]', 'tt123', '2026-01-01')")
        status, payload, _ = self.get("/api/metadata/tvmaze")
        self.assertEqual(status, 200)
        self.assertEqual(payload["license"], "CC BY-SA 4.0")
        self.assertEqual(payload["items"][0]["genres"], ["Drama"])
        self.assertEqual(self.get("/api/metadata/tvmaze?offset=-1")[0], 400)
        self.assertEqual(self.get("/api/metadata/tvmaze?offset=999999999999999999999999")[0], 400)

    def test_metadata_sync_uses_installed_updaters_without_tmdb_key(self):
        with mock.patch.object(app.OvaraHandler, "current_user", return_value={"id": 1, "role": "admin"}), \
                mock.patch.object(app, "verified_metadata_scripts",
                                  return_value=[Path("/test/wikidata.py"), Path("/test/tvmaze.py")]), \
                mock.patch.object(app.subprocess, "run", return_value=SimpleNamespace(returncode=0, stderr="")) as run:
            with closing(http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as client:
                client.request("POST", "/api/admin/catalog/metadata-sync", body="{}")
                response = client.getresponse()
                self.assertEqual(response.status, 202)
                response.read()
            for _ in range(50):
                status, payload, _ = self.get("/api/admin/catalog/metadata-status")
                if not payload["running"]:
                    break
                time.sleep(0.02)
        self.assertEqual(status, 200)
        self.assertTrue(payload["configured"])
        self.assertFalse(payload["running"])
        self.assertEqual(payload["last_summary"]["identified"], 0)
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
