#!/usr/bin/env python3
"""Audit saved MovieBox references individually without changing the catalog."""
import argparse
import datetime
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS source_audit (
    content_id TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    detail_path TEXT NOT NULL,
    catalog_title TEXT NOT NULL,
    catalog_type TEXT NOT NULL,
    source_title TEXT NOT NULL,
    source_type TEXT NOT NULL,
    release_year INTEGER NOT NULL,
    genres_json TEXT NOT NULL,
    description_available INTEGER NOT NULL,
    imdb_id TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    PRIMARY KEY (content_id, subject_id, detail_path)
)
"""
FAILURE_SCHEMA = """
CREATE TABLE IF NOT EXISTS source_failures (
    content_id TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    detail_path TEXT NOT NULL,
    error_type TEXT NOT NULL,
    retry_after REAL NOT NULL,
    PRIMARY KEY (content_id, subject_id, detail_path)
)
"""


def title_key(title):
    text = re.sub(r"\s+S\d{1,2}(?:\s*[-–]\s*S\d{1,2})?\s*$", "", str(title or ""), flags=re.I)
    return " ".join(text.casefold().split())


def normalize_subject(record, payload, shows):
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise ValueError("Source detail response was not successful")
    data = payload.get("data")
    subject = data.get("subject") if isinstance(data, dict) else None
    if not isinstance(subject, dict) or str(subject.get("subjectId") or "") != record["subject_id"]:
        raise ValueError("Source subject identifier did not match")
    title = str(subject.get("title") or "").strip()
    if not title or title_key(title) != title_key(record["catalog_title"]):
        raise ValueError("Source title did not match the catalog title")
    subject_type = subject.get("subjectType")
    kind = {1: "movie", 2: "series"}.get(subject_type) if type(subject_type) is int else None
    if not kind:
        raise ValueError("Source did not identify a movie or series")
    date = str(subject.get("releaseDate") or "")
    try:
        year = datetime.date.fromisoformat(date).year if date else 0
    except ValueError:
        raise ValueError("Source release date was invalid") from None
    if year and not 1888 <= year <= 2099:
        raise ValueError("Source release year was invalid")
    raw_genres = subject.get("genre") or ""
    if not isinstance(raw_genres, str):
        raise ValueError("Source genres were invalid")
    genres = list(dict.fromkeys(part.strip() for part in raw_genres.split(",") if part.strip()))
    candidates = shows.get((title_key(title), year), set()) if kind == "series" and year else set()
    imdb_id = next(iter(candidates)) if len(candidates) == 1 else ""
    return title, kind, year, genres, int(bool(subject.get("description"))), imdb_id


def read_manifest(path):
    with path.open(encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict) or not isinstance(value.get("sources"), list) or not isinstance(value.get("shows"), list):
        raise ValueError("Manifest must contain source and show arrays")
    shows = {}
    for row in value["shows"]:
        imdb_id = str(row.get("imdb_id") or "")
        year = row.get("year")
        if re.fullmatch(r"tt\d+", imdb_id) and isinstance(year, int) and not isinstance(year, bool):
            shows.setdefault((title_key(row.get("title")), year), set()).add(imdb_id)
    return value["sources"], shows


def audit(manifest, database, base, limit, delay):
    sources, shows = read_manifest(manifest)
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not parsed.port or parsed.path not in ("", "/"):
        raise ValueError("Wrapper URL must be an explicit localhost HTTP port")
    db = sqlite3.connect(database)
    counts = {"checked": 0, "failed": 0, "already_checked": 0, "deferred": 0}
    try:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name IN ('content','users')").fetchone():
            raise ValueError("Audit database must be separate from the application database")
        db.execute(SCHEMA)
        db.execute(FAILURE_SCHEMA)
        db.commit()
        for record in sources:
            if counts["checked"] + counts["failed"] >= limit:
                break
            if not isinstance(record, dict):
                raise ValueError("Invalid source entry in manifest")
            fields = ("content_id", "subject_id", "detail_path", "catalog_title", "catalog_type")
            if any(not isinstance(record.get(key), str) or not record[key] for key in fields):
                raise ValueError("Source entry is missing required fields")
            key = (record["content_id"], record["subject_id"], record["detail_path"])
            if db.execute(
                "SELECT 1 FROM source_audit WHERE content_id=? AND subject_id=? AND detail_path=?", key
            ).fetchone():
                counts["already_checked"] += 1
                continue
            if db.execute(
                "SELECT 1 FROM source_failures WHERE content_id=? AND subject_id=? AND detail_path=? AND retry_after>?",
                (*key, time.time()),
            ).fetchone():
                counts["deferred"] += 1
                continue
            slug = record["detail_path"].strip("/")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,299}", slug):
                counts["failed"] += 1
                print("Skipped source with unsupported detail path", file=sys.stderr)
                with db:
                    db.execute("INSERT OR REPLACE INTO source_failures VALUES (?, ?, ?, ?, ?)",
                               (*key, "unsupported_path", time.time() + 86400))
                continue
            url = base.rstrip("/") + "/detail/" + urllib.parse.quote(slug, safe="")
            try:
                with urllib.request.urlopen(url, timeout=60) as response:
                    body = response.read(2_000_001)
                if len(body) > 2_000_000:
                    raise ValueError("Source detail exceeded the size limit")
                result = normalize_subject(record, json.loads(body), shows)
            except (urllib.error.URLError, TimeoutError, ValueError, UnicodeDecodeError) as error:
                counts["failed"] += 1
                print(f"Source audit failed ({type(error).__name__}): {error}", file=sys.stderr)
                reason = str(error)[:200] if type(error) is ValueError else type(error).__name__
                with db:
                    db.execute("INSERT OR REPLACE INTO source_failures VALUES (?, ?, ?, ?, ?)",
                               (*key, reason, time.time() + 3600))
            else:
                title, kind, year, genres, has_description, imdb_id = result
                with db:
                    db.execute(
                        "INSERT INTO source_audit VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (*key, record["catalog_title"], record["catalog_type"], title, kind, year,
                         json.dumps(genres, ensure_ascii=False), has_description, imdb_id,
                         datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")),
                    )
                    db.execute("DELETE FROM source_failures WHERE content_id=? AND subject_id=? AND detail_path=?",
                               key)
                counts["checked"] += 1
            time.sleep(delay)
    finally:
        db.close()
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--audit-db", type=Path, required=True)
    parser.add_argument("--api-base", required=True)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--delay", type=float, default=1.0)
    args = parser.parse_args()
    if args.limit < 1 or args.delay < 0.2 or not args.manifest.is_file():
        parser.error("A manifest, positive limit, and delay of at least 0.2 seconds are required")
    if args.manifest.resolve() == args.audit_db.resolve():
        parser.error("Audit database must not overwrite the manifest")
    try:
        print(json.dumps(audit(args.manifest, args.audit_db, args.api_base, args.limit, args.delay)))
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Audit stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
