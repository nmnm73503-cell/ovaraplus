import os
import unittest
from unittest import mock

import catalog_metadata
import vod_bulk


class CatalogMetadataTests(unittest.TestCase):
    def test_exact_title_and_year_match(self):
        candidates = [
            {"id": 1, "title": "The Example", "release_date": "2021-06-10"},
            {"id": 2, "title": "The Example", "release_date": "1987-01-01"},
        ]
        result = catalog_metadata.match_candidate("The Example", 2021, candidates)
        self.assertEqual(result["id"], 1)
        self.assertGreaterEqual(result["_match_score"], 0.94)

    def test_rejects_wrong_year_and_ambiguous_remake(self):
        candidates = [
            {"id": 1, "title": "The Example", "release_date": "1987-01-01", "popularity": 80},
            {"id": 2, "title": "The Example", "release_date": "2021-01-01", "popularity": 70},
        ]
        self.assertIsNone(catalog_metadata.match_candidate("The Example", 2004, candidates))
        self.assertIsNone(catalog_metadata.match_candidate("The Example", 0, candidates))

    def test_lookup_returns_genres_and_uses_year(self):
        calls = []

        def fake_tmdb_get(path, params):
            calls.append((path, params))
            return {
                "results": [{
                    "id": 42,
                    "title": "Example Feature",
                    "release_date": "2024-02-01",
                    "genre_ids": [28, 18],
                    "vote_average": 7.3,
                    "vote_count": 900,
                    "popularity": 123.4,
                    "overview": "An example plot.",
                    "poster_path": "/poster.jpg",
                }]
            }

        result = catalog_metadata.lookup("Example Feature", 2024, "movie", fake_tmdb_get)
        self.assertEqual(calls[0][0], "/search/movie")
        self.assertEqual(calls[0][1]["year"], 2024)
        self.assertEqual(result["genre_tags"], ["Action", "Drama"])
        self.assertEqual(result["tmdb_id"], "42")
        self.assertEqual(result["poster_url"], "https://image.tmdb.org/t/p/w500/poster.jpg")

    def test_series_composite_genres_match_browse_filters(self):
        tags = catalog_metadata.genre_tags({"genre_ids": [10759, 10765, 10763]}, "series")
        self.assertEqual(tags, ["Action", "Adventure", "Fantasy", "Science-Fiction", "News"])

    def test_verified_tags_are_provenanced_and_deduplicated(self):
        row = {
            "content_type": "series", "metadata_source": "tmdb", "metadata_status": "verified",
            "tmdb_id": "42", "genres_json": '["Action", "Adventure", "Action", "Sensitive", 1]',
        }
        self.assertEqual(catalog_metadata.verified_genre_tags(row), [
            {"category": "genre", "value": "Action", "source": "tmdb"},
            {"category": "genre", "value": "Adventure", "source": "tmdb"},
        ])
        for field, value in (("metadata_source", ""), ("metadata_status", "unmatched"), ("tmdb_id", "")):
            self.assertEqual(catalog_metadata.verified_genre_tags({**row, field: value}), [])
        for bad in ("not json", "{}", "null"):
            self.assertEqual(catalog_metadata.verified_genre_tags({**row, "genres_json": bad}), [])
        self.assertEqual(catalog_metadata.verified_genre_tags({**row, "content_type": "live"}), [])

    def test_metadata_sources_are_not_imported_as_playable_titles(self):
        batches = []
        with mock.patch.dict(os.environ, {"OVARA_INCLUDE_ARCHIVE_MOVIES": "0"}):
            with mock.patch.object(vod_bulk, "collect_tvmaze_series") as tvmaze, \
                    mock.patch.object(vod_bulk, "collect_tmdb_discover") as tmdb:
                stats = vod_bulk.collect_all(on_batch=batches.append)
        tvmaze.assert_not_called()
        tmdb.assert_not_called()
        self.assertEqual(batches, [])
        self.assertEqual(stats["metadata_only_sources_skipped"], ["TMDB", "TVMaze"])

    def test_tmdb_discover_record_has_no_fake_stream_server(self):
        record = vod_bulk._tmdb_record({
            "id": 123,
            "title": "Metadata Title",
            "release_date": "2024-01-01",
            "genre_ids": [28],
            "vote_average": 7.0,
            "vote_count": 700,
            "popularity": 80,
        }, "movie")
        self.assertEqual(record["servers"], [])


if __name__ == "__main__":
    unittest.main()
