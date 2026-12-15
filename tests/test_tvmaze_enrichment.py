import json
import sqlite3
import unittest

import catalog_metadata
from scripts import enrich_tvmaze_catalog as sync


class TVMazeEnrichmentTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("""CREATE TABLE content (
            id TEXT PRIMARY KEY, content_type TEXT, servers_json TEXT, release_year INTEGER,
            genres_json TEXT, metadata_source TEXT, metadata_status TEXT,
            metadata_checked_at TEXT, metadata_match_score REAL
        )""")
        self.db.execute(sync.SCHEMA)
        for content_id, ref, source in (
            ("vod-tvmaze-42", "42", ""),
            ("vod-tvmaze-43", "42", ""),
            ("merged-44", "44", ""),
            ("vod-tvmaze-45", "45", "tmdb"),
        ):
            self.db.execute(
                "INSERT INTO content VALUES (?, 'series', ?, 0, '[]', ?, '', NULL, NULL)",
                (content_id, json.dumps([{"provider": "tvmaze", "ref": ref}]), source),
            )
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_exact_identity_import_preserves_other_sources(self):
        ids = sync.exact_ids(self.db)
        self.assertEqual(ids, {42, 45})
        shows = [
            {"id": 42, "premiered": "2021-05-01", "genres": ["Drama", "Mystery"],
             "externals": {"imdb": "tt1234567"}},
            {"id": 44, "premiered": "2020-01-01", "genres": ["Comedy"], "externals": {}},
            {"id": 45, "premiered": "2019-01-01", "genres": ["Drama"], "externals": {}},
        ]
        self.assertEqual(sync.import_page(self.db, shows, ids, "2026-01-01"), 2)
        row = self.db.execute(
            "SELECT release_year, genres_json, metadata_source, metadata_status FROM content WHERE id='vod-tvmaze-42'"
        ).fetchone()
        self.assertEqual(row, (2021, '["Drama", "Mystery"]', "tvmaze", "verified"))
        self.assertEqual(self.db.execute("SELECT metadata_source FROM content WHERE id='vod-tvmaze-45'").fetchone()[0], "tmdb")
        self.assertEqual(self.db.execute("SELECT count(*) FROM tvmaze_metadata").fetchone()[0], 2)
        self.assertEqual(self.db.execute("SELECT imdb_id FROM tvmaze_metadata WHERE tvmaze_id=42").fetchone()[0], "tt1234567")
        tags = catalog_metadata.verified_genre_tags({
            "id": "vod-tvmaze-42", "content_type": "series", "metadata_source": "tvmaze",
            "metadata_status": "verified", "genres_json": row[1],
        })
        self.assertEqual(tags, [
            {"category": "genre", "value": "Drama", "source": "tvmaze"},
            {"category": "genre", "value": "Mystery", "source": "tvmaze"},
        ])

    def test_invalid_page_rolls_back(self):
        shows = [
            {"id": 42, "premiered": "2021-05-01", "genres": [], "externals": {}},
            {"id": 45, "premiered": "not a date", "genres": [], "externals": {}},
        ]
        with self.assertRaises(ValueError):
            sync.import_page(self.db, shows, {42, 45}, "2026-01-01")
        self.assertEqual(self.db.execute("SELECT count(*) FROM tvmaze_metadata").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT release_year FROM content WHERE id='vod-tvmaze-42'").fetchone()[0], 0)

    def test_tvmaze_tags_require_exact_id_and_verified_source(self):
        row = {"id": "vod-tvmaze-42", "content_type": "series", "metadata_source": "tvmaze",
               "metadata_status": "verified", "genres_json": '["Drama", "Other", "Drama"]'}
        self.assertEqual(catalog_metadata.verified_genre_tags(row), [
            {"category": "genre", "value": "Drama", "source": "tvmaze"},
        ])
        self.assertEqual(catalog_metadata.verified_genre_tags({**row, "id": "merged-42"}), [])
        self.assertEqual(catalog_metadata.verified_genre_tags({**row, "metadata_status": ""}), [])


if __name__ == "__main__":
    unittest.main()
