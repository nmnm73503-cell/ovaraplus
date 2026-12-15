import json
import sqlite3
import unittest
import urllib.parse
from unittest import mock

import catalog_metadata
from scripts import enrich_wikidata_movies as sync


def binding(title, year, entity, genre, imdb=""):
    result = {
        "name": {"value": title}, "year": {"value": str(year)},
        "film": {"value": f"http://www.wikidata.org/entity/{entity}"},
        "genreLabel": {"value": genre},
    }
    if imdb:
        result["imdb"] = {"value": imdb}
    return result


class WikidataMovieEnrichmentTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("""CREATE TABLE content (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, content_type TEXT NOT NULL,
            enabled INTEGER NOT NULL, release_year INTEGER NOT NULL,
            genres_json TEXT NOT NULL, metadata_source TEXT NOT NULL, metadata_status TEXT,
            metadata_checked_at TEXT, metadata_match_score REAL
        )""")
        self.db.execute(sync.SCHEMA)
        self.db.executemany(
            "INSERT INTO content VALUES (?, ?, 'movie', 1, ?, '[]', ?, '', NULL, NULL)",
            [("a", "Film (2021)", 2021, ""), ("b", "Film (2021)", 2021, "tmdb"),
             ("c", "Ambiguous", 2021, ""), ("d", "Unknown", 2021, "")],
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_exact_match_and_ambiguous_titles(self):
        pairs = [("Film", 2021), ("Ambiguous", 2021), ("Unknown", 2021)]
        resolved = sync.resolve_matches(pairs, [
            binding("Film", 2021, "Q12", "drama film", "tt123"),
            binding("Film", 2021, "Q12", "romantic comedy", "tt123"),
            binding("Ambiguous", 2021, "Q10", "horror film"),
            binding("Ambiguous", 2021, "Q11", "comedy film"),
        ])
        self.assertEqual(resolved[("Film", 2021)][0:3], ("matched", "Q12", "tt123"))
        self.assertEqual(resolved[("Film", 2021)][4], ["Comedy", "Drama", "Romance"])
        self.assertEqual(resolved[("Ambiguous", 2021)][0], "ambiguous")
        self.assertEqual(resolved[("Unknown", 2021)][0], "no_match")

        rows = [("a", "Film (2021)", 2021), ("b", "Film (2021)", 2021),
                ("c", "Ambiguous", 2021), ("d", "Unknown", 2021)]
        counts = sync.apply_batch(self.db, rows, resolved, "2026-01-01")
        self.assertEqual(counts, {"matched": 1, "matched_preserved_existing": 1, "ambiguous": 1, "no_match": 1})
        row = self.db.execute(
            "SELECT genres_json, metadata_source, metadata_status, metadata_match_score FROM content WHERE id='a'"
        ).fetchone()
        self.assertEqual(json.loads(row[0]), ["Comedy", "Drama", "Romance"])
        self.assertEqual(row[1:], ("wikidata", "verified", 0.99))
        tags = catalog_metadata.verified_genre_tags({
            "content_type": "movie", "genres_json": row[0], "metadata_source": row[1],
            "metadata_status": row[2], "metadata_match_score": row[3],
        })
        self.assertEqual(len(tags), 3)
        self.assertTrue(all(tag["source"] == "wikidata" for tag in tags))
        self.assertEqual(self.db.execute("SELECT metadata_source FROM content WHERE id='b'").fetchone()[0], "tmdb")
        self.assertEqual(self.db.execute("SELECT metadata_source FROM content WHERE id='c'").fetchone()[0], "")

    def test_ignores_record_changed_during_fetch(self):
        rows = [("a", "Film (2021)", 2021)]
        resolved = sync.resolve_matches([("Film", 2021)], [binding("Film", 2021, "Q12", "drama film")])
        self.db.execute("UPDATE content SET title='Changed' WHERE id='a'")
        self.db.commit()
        self.assertEqual(sync.apply_batch(self.db, rows, resolved, "2026-01-01"), {"changed_during_sync": 1})
        self.assertEqual(self.db.execute("SELECT count(*) FROM wikidata_movie_metadata").fetchone()[0], 0)

    def test_candidate_without_genres_still_makes_match_ambiguous(self):
        other = binding("Film", 2021, "Q13", "drama film")
        del other["genreLabel"]
        resolved = sync.resolve_matches([("Film", 2021)], [
            binding("Film", 2021, "Q12", "drama film"), other,
        ])
        self.assertEqual(resolved[("Film", 2021)][0], "ambiguous")
        self.db.execute(
            "UPDATE content SET genres_json='[\"Drama\"]', metadata_source='wikidata', "
            "metadata_status='verified', metadata_match_score=0.99 WHERE id='a'"
        )
        sync.apply_batch(self.db, [("a", "Film (2021)", 2021)], resolved, "2026-01-01")
        self.assertEqual(
            self.db.execute("SELECT genres_json, metadata_source, metadata_match_score FROM content "
                            "WHERE id='a'").fetchone(),
            ("[]", "", None),
        )

    def test_single_candidate_without_genres_is_not_no_match(self):
        candidate = binding("Film", 2021, "Q12", "drama film")
        del candidate["genreLabel"]
        self.assertEqual(sync.resolve_matches([("Film", 2021)], [candidate])[("Film", 2021)][0],
                         "no_supported_genre")

    def test_rejects_unexpected_or_invalid_results(self):
        with self.assertRaises(ValueError):
            sync.resolve_matches([("Film", 2021)], [binding("Different", 2021, "Q12", "drama film")])
        with self.assertRaises(ValueError):
            sync.resolve_matches([("Film", 2021)], [binding("Film", 2021, "Q12", "drama film", "not-an-imdb-id")])

    def test_query_uses_english_and_language_neutral_labels(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b'{"results":{"bindings":[]}}'
        with mock.patch.object(sync.urllib.request, "urlopen", return_value=response) as urlopen:
            self.assertEqual(sync.fetch_matches([("Film", 2021)]), [])
        request = urlopen.call_args.args[0]
        query = urllib.parse.parse_qs(request.data.decode())["query"][0]
        self.assertIn('"Film"@en', query)
        self.assertIn('"Film"@mul', query)
        self.assertIn("OPTIONAL { ?film wdt:P136", query)


if __name__ == "__main__":
    unittest.main()
