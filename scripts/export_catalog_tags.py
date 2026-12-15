#!/usr/bin/env python3
"""Export verified catalog genres without copying streams or user data."""

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import catalog_metadata


def export_tags(database, output):
    database = Path(database).resolve(strict=True)
    output = Path(output).resolve()
    if database == output:
        raise ValueError("The output must not overwrite the catalog database.")

    connection = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    temp_name = None
    try:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(content)")}
        required = {"id", "content_type", "genres_json", "metadata_source", "metadata_status", "tmdb_id"}
        missing = required - columns
        if missing:
            raise ValueError(
                "The catalog lacks tag metadata columns: " + ", ".join(sorted(missing))
                + ". Initialize or migrate the catalog before exporting."
            )
        output.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=output.parent, prefix=".tags-", delete=False
        ) as target:
            temp_name = target.name
            rows = connection.execute(
                """SELECT id, content_type, genres_json, metadata_source, metadata_status, tmdb_id
                   FROM content WHERE metadata_source = 'tmdb' AND metadata_status = 'verified'
                   AND tmdb_id IS NOT NULL AND tmdb_id != '' ORDER BY id"""
            )
            for row in rows:
                item = dict(row)
                tags = catalog_metadata.verified_genre_tags(item)
                if tags:
                    target.write(json.dumps({
                        "content_id": item["id"], "content_type": item["content_type"], "tags": tags,
                    }, ensure_ascii=False) + "\n")
                    count += 1
        os.replace(temp_name, output)
        temp_name = None
        return count
    finally:
        connection.close()
        if temp_name is not None:
            os.unlink(temp_name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "ovara.sqlite3")
    parser.add_argument("--output", type=Path, default=ROOT / "catalog-tags" / "verified-genres.jsonl")
    args = parser.parse_args()
    try:
        count = export_tags(args.database, args.output)
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Tag export failed: {error}\n")
    print(f"Exported verified genres for {count} titles to {args.output}.")


if __name__ == "__main__":
    main()
