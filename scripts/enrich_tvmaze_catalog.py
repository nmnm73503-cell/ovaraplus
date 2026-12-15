#!/usr/bin/env python3
"""Refresh exact-ID TVMaze metadata without changing playback sources."""
import argparse
import datetime
import fcntl
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


USER_AGENT = "OvaraPlus/1.0 (TVmaze metadata sync)"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
SCHEMA = """CREATE TABLE IF NOT EXISTS tvmaze_metadata (
    tvmaze_id INTEGER PRIMARY KEY,
    premiered TEXT NOT NULL,
    genres_json TEXT NOT NULL,
    imdb_id TEXT NOT NULL,
    fetched_at TEXT NOT NULL
)"""


def fetch_page(page):
    request = urllib.request.Request(
        f"https://api.tvmaze.com/shows?page={page}",
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError(f"TVMaze page {page} exceeded size limit")
            value = json.loads(body)
            if not isinstance(value, list):
                raise ValueError(f"TVMaze page {page} was not an array")
            return value
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
            time.sleep(2 ** (attempt + 1))
        except urllib.error.URLError:
            if attempt == 3:
                raise
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"Could not fetch TVMaze page {page}")


def exact_ids(db):
    result = set()
    for content_id, raw in db.execute(
        "SELECT id, servers_json FROM content WHERE content_type = 'series' AND id LIKE 'vod-tvmaze-%'"
    ):
        match = re.fullmatch(r"vod-tvmaze-(\d+)", content_id)
        if not match:
            continue
        try:
            servers = json.loads(raw)
        except (ValueError, TypeError) as error:
            print(f"Skipping {content_id}: invalid saved source data ({error})", file=sys.stderr, flush=True)
            continue
        if not isinstance(servers, list):
            print(f"Skipping {content_id}: saved sources are not a list", file=sys.stderr, flush=True)
            continue
        identifier = int(match.group(1))
        if any(isinstance(s, dict) and s.get("provider") == "tvmaze"
               and str(s.get("ref")) == str(identifier) for s in servers):
            result.add(identifier)
    return result


def normalize(show):
    if not isinstance(show, dict) or type(show.get("id")) is not int or show["id"] <= 0:
        raise ValueError("Invalid TVMaze show ID")
    premiere = show.get("premiered") or ""
    if premiere:
        try:
            datetime.date.fromisoformat(premiere)
        except (ValueError, TypeError) as error:
            raise ValueError(f"Invalid premiere date for TVMaze ID {show['id']}") from error
    genres = show.get("genres") or []
    if not isinstance(genres, list) or not all(isinstance(item, str) and len(item) <= 60 for item in genres):
        raise ValueError(f"Invalid genres for TVMaze ID {show['id']}")
    external = show.get("externals") or {}
    if not isinstance(external, dict):
        raise ValueError(f"Invalid external IDs for TVMaze ID {show['id']}")
    imdb_id = external.get("imdb") or ""
    if not isinstance(imdb_id, str) or (imdb_id and not re.fullmatch(r"tt\d+", imdb_id)):
        raise ValueError(f"Invalid IMDb ID for TVMaze ID {show['id']}")
    return premiere, list(dict.fromkeys(genres)), imdb_id


def import_page(db, shows, identifiers, fetched_at):
    matched = 0
    with db:
        for show in shows:
            if not isinstance(show, dict) or show.get("id") not in identifiers:
                continue
            identifier = show["id"]
            premiere, genres, imdb_id = normalize(show)
            genre_json = json.dumps(genres, ensure_ascii=False)
            db.execute(
                """INSERT INTO tvmaze_metadata VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(tvmaze_id) DO UPDATE SET premiered=excluded.premiered,
                   genres_json=excluded.genres_json, imdb_id=excluded.imdb_id, fetched_at=excluded.fetched_at""",
                (identifier, premiere, genre_json, imdb_id, fetched_at),
            )
            db.execute(
                """UPDATE content SET release_year = CASE WHEN release_year = 0 AND ? != ''
                         THEN CAST(substr(?, 1, 4) AS INTEGER) ELSE release_year END,
                       genres_json = ?, metadata_source = 'tvmaze', metadata_status = 'verified',
                       metadata_checked_at = ?, metadata_match_score = 1.0
                   WHERE id = ? AND content_type = 'series'
                     AND (metadata_source = 'tvmaze'
                          OR ((metadata_source IS NULL OR metadata_source = '')
                              AND genres_json IN ('', '[]')))""",
                (premiere, premiere, genre_json, fetched_at, f"vod-tvmaze-{identifier}"),
            )
            matched += 1
    return matched


def run(database, apply, start_page=0, max_pages=0):
    connection = sqlite3.connect(database, timeout=60)
    connection.execute("PRAGMA busy_timeout = 60000")
    try:
        ids = exact_ids(connection)
        pages = sorted({identifier // 250 for identifier in ids if identifier // 250 >= start_page})
        if max_pages:
            pages = pages[:max_pages]
        print(f"Exact TVMaze IDs: {len(ids)}; pages selected: {len(pages)}", flush=True)
        if not apply:
            return
        connection.execute(SCHEMA)
        connection.commit()
        total = 0
        for page in pages:
            shows = fetch_page(page)
            now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            count = import_page(connection, shows, ids, now)
            total += count
            expected = sum(identifier // 250 == page for identifier in ids)
            print(f"Page {page}: {count} matched, {expected - count} missing; total {total}", flush=True)
            time.sleep(0.6)
        print(f"Finished: {total} exact-ID records refreshed.", flush=True)
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--start-page", type=int, default=0)
    parser.add_argument("--max-pages", type=int, default=0)
    args = parser.parse_args()
    if not args.database.is_file() or args.start_page < 0 or args.max_pages < 0:
        parser.error("Database must exist and page options must be non-negative")
    with open(str(args.database) + ".tvmaze.lock", "a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("TVMaze metadata sync is already running.", file=sys.stderr)
            return 1
        run(args.database, args.apply, args.start_page, args.max_pages)
    return 0


if __name__ == "__main__":
    sys.exit(main())
