import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from scripts import audit_moviebox_catalog as audit


class MovieboxAuditTests(unittest.TestCase):
    def setUp(self):
        self.record = {
            "content_id": "movie-1", "subject_id": "subject-1", "detail_path": "example-id",
            "catalog_title": "Example", "catalog_type": "movie",
        }
        self.payload = {
            "code": 0, "data": {"subject": {
                "subjectId": "subject-1", "subjectType": 2, "title": "Example S1-S5",
                "releaseDate": "2016-07-15", "genre": "Drama,Fantasy",
                "description": "present",
            }},
        }

    def test_exact_source_and_unique_independent_show_match(self):
        shows = {("example", 2016): {"tt123"}}
        title, kind, year, genres, has_plot, imdb = audit.normalize_subject(self.record, self.payload, shows)
        self.assertEqual((title, kind, year, genres, has_plot, imdb),
                         ("Example S1-S5", "series", 2016, ["Drama", "Fantasy"], 1, "tt123"))
        shows[("example", 2016)].add("tt456")
        self.assertEqual(audit.normalize_subject(self.record, self.payload, shows)[-1], "")

    def test_mismatch_and_invalid_source_are_rejected(self):
        subject = self.payload["data"]["subject"]
        for key, bad in (("subjectId", "other"), ("title", "Different"), ("subjectType", True),
                         ("releaseDate", "2024-99-99")):
            original = subject[key]
            subject[key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit.normalize_subject(self.record, self.payload, {})
            subject[key] = original

    def test_audit_is_resumable_and_does_not_modify_catalog(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "sources": [self.record],
                "shows": [{"title": "Example", "year": 2016, "imdb_id": "tt123"}],
            }))
            destination = root / "audit.db"
            response = mock.MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(self.payload).encode()
            with mock.patch.object(audit.urllib.request, "urlopen", return_value=response) as request, \
                    mock.patch.object(audit.time, "sleep"):
                first = audit.audit(manifest, destination, "http://127.0.0.1:8000", 10, 0.2)
                second = audit.audit(manifest, destination, "http://127.0.0.1:8000", 10, 0.2)
            self.assertEqual(first["checked"], 1)
            self.assertEqual(second["already_checked"], 1)
            request.assert_called_once()
            with closing(sqlite3.connect(destination)) as db:
                self.assertEqual(db.execute("SELECT source_type, imdb_id FROM source_audit").fetchone(),
                                 ("series", "tt123"))
            catalog = root / "catalog.db"
            with closing(sqlite3.connect(catalog)) as db, db:
                db.execute("CREATE TABLE content (id TEXT)")
            with self.assertRaisesRegex(ValueError, "separate"):
                audit.audit(manifest, catalog, "http://127.0.0.1:8000", 10, 0.2)

    def test_only_local_wrapper_is_allowed(self):
        with tempfile.TemporaryDirectory() as temp:
            manifest = Path(temp) / "manifest.json"
            manifest.write_text('{"sources": [], "shows": []}')
            with self.assertRaises(ValueError):
                audit.audit(manifest, Path(temp) / "audit.db", "https://example.com", 10, 0.2)


if __name__ == "__main__":
    unittest.main()
