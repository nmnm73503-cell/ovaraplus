import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from scripts.export_catalog_tags import export_tags


class TagExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database = self.root / "catalog.sqlite"
        self.output = self.root / "private" / "tags.jsonl"
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("""CREATE TABLE content (
                id TEXT, content_type TEXT, genres_json TEXT,
                metadata_source TEXT, metadata_status TEXT, tmdb_id TEXT
            )""")
            db.executemany("INSERT INTO content VALUES (?, ?, ?, ?, ?, ?)", [
                ("one", "movie", '["Action", "Drama"]', "tmdb", "verified", "1"),
                ("two", "movie", '["Horror"]', "tmdb", "unmatched", ""),
                ("three", "series", '["Mystery", "Sensitive"]', "tmdb", "verified", "3"),
                ("four", "live", '["Drama"]', "tmdb", "verified", "4"),
            ])

    def tearDown(self):
        self.temp.cleanup()

    def test_exports_only_verified_genres(self):
        self.assertEqual(export_tags(self.database, self.output), 2)
        records = [json.loads(line) for line in self.output.read_text().splitlines()]
        self.assertEqual([row["content_id"] for row in records], ["one", "three"])
        self.assertEqual(records[0]["tags"][0], {
            "category": "genre", "value": "Action", "source": "tmdb",
        })
        self.assertEqual([tag["value"] for tag in records[1]["tags"]], ["Mystery"])
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)

    def test_refuses_missing_schema_and_preserves_previous_snapshot(self):
        self.output.parent.mkdir()
        self.output.write_text("previous")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DROP TABLE content")
        with self.assertRaisesRegex(ValueError, "lacks tag metadata"):
            export_tags(self.database, self.output)
        self.assertEqual(self.output.read_text(), "previous")

    def test_refuses_database_as_output(self):
        with self.assertRaisesRegex(ValueError, "must not overwrite"):
            export_tags(self.database, self.database)


if __name__ == "__main__":
    unittest.main()
