#!/usr/bin/env python3
"""Match catalog movies to Wikidata by exact English title and release year."""
import argparse
import datetime
import fcntl
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


USER_AGENT = "OvaraPlusMetadata/1.0 (https://ovaraplus.com/)"
GENRES = {
    "action film": ("Action",),
    "action thriller film": ("Action", "Thriller"),
    "adventure film": ("Adventure",),
    "animated film": ("Animation",),
    "comedy film": ("Comedy",),
    "crime film": ("Crime",),
    "detective film": ("Crime", "Mystery"),
    "documentary film": ("Documentary",),
    "drama film": ("Drama",),
    "family film": ("Family",),
    "fantasy film": ("Fantasy",),
    "historical film": ("History",),
    "horror film": ("Horror",),
    "musical film": ("Music",),
    "mystery film": ("Mystery",),
    "romance film": ("Romance",),
    "romantic comedy": ("Romance", "Comedy"),
    "romantic comedy film": ("Romance", "Comedy"),
    "science fiction film": ("Sci-Fi",),
    "thriller film": ("Thriller",),
    "war film": ("War",),
    "western film": ("Western",),
}
SCHEMA = """CREATE TABLE IF NOT EXISTS wikidata_movie_metadata (
    content_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    release_year INTEGER NOT NULL,
    status TEXT NOT NULL,
    wikidata_id TEXT NOT NULL,
    imdb_id TEXT NOT NULL,
    source_genres_json TEXT NOT NULL,
    genres_json TEXT NOT NULL,
    checked_at TEXT NOT NULL
)"""


def clean_title(title, year):
    title = re.sub(r"\s+", " ", title).strip()
    return re.sub(rf"\s*\({int(year)}\)\s*$", "", title).strip()


def fetch_matches(pairs):
    values = " ".join(
        f"({json.dumps(title, ensure_ascii=False)}@{language} {year})"
        for title, year in pairs for language in ("en", "mul")
    )
    query = (
        "SELECT DISTINCT ?name ?year ?film ?genreLabel ?imdb WHERE { "
        f"VALUES (?name ?year) {{ {values} }} "
        "?film rdfs:label ?name; wdt:P31 wd:Q11424; wdt:P577 ?released. "
        "FILTER(YEAR(?released) = ?year) "
        'OPTIONAL { ?film wdt:P136 ?genre. ?genre rdfs:label ?genreLabel. '
        'FILTER(LANG(?genreLabel)="en") } '
        "OPTIONAL { ?film wdt:P345 ?imdb } } LIMIT 10000"
    )
    body = urllib.parse.urlencode({"query": query, "format": "json"}).encode()
    request = urllib.request.Request(
        "https://query.wikidata.org/sparql", data=body,
        headers={"Accept": "application/sparql-results+json", "User-Agent": USER_AGENT},
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = response.read(4 * 1024 * 1024 + 1)
            if len(body) > 4 * 1024 * 1024:
                raise ValueError("Wikidata response exceeded size limit")
            payload = json.loads(body)
            bindings = payload["results"]["bindings"]
            if not isinstance(bindings, list) or len(bindings) >= 10000:
                raise ValueError("Wikidata result is invalid or truncated")
            return bindings
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
            time.sleep(10 * (attempt + 1))
        except urllib.error.URLError:
            if attempt == 3:
                raise
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("Wikidata request failed")


def resolve_matches(pairs, bindings):
    found = {pair: {} for pair in pairs}
    for binding in bindings:
        try:
            pair = (binding["name"]["value"], int(binding["year"]["value"]))
            film = binding["film"]["value"]
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("Invalid Wikidata result") from error
        if pair not in found or not re.fullmatch(r"https?://www\.wikidata\.org/entity/Q\d+", film):
            raise ValueError("Unexpected Wikidata result")
        entry = found[pair].setdefault(film.rsplit("/", 1)[-1], {"genres": set(), "imdb": set()})
        if "genreLabel" in binding:
            try:
                genre = binding["genreLabel"]["value"]
            except (KeyError, TypeError) as error:
                raise ValueError("Invalid Wikidata genre") from error
            if not isinstance(genre, str) or len(genre) > 200:
                raise ValueError("Invalid Wikidata genre")
            entry["genres"].add(genre)
        imdb = binding.get("imdb", {}).get("value", "")
        if imdb:
            if not isinstance(imdb, str) or not re.fullmatch(r"tt\d+", imdb):
                raise ValueError("Invalid Wikidata IMDb ID")
            entry["imdb"].add(imdb)
    resolved = {}
    for pair, candidates in found.items():
        if not candidates:
            resolved[pair] = ("no_match", "", "", [], [])
        elif len(candidates) != 1:
            resolved[pair] = ("ambiguous", "", "", [], [])
        else:
            identifier, entry = next(iter(candidates.items()))
            source_genres = sorted(entry["genres"])
            genres = sorted({tag for genre in source_genres for tag in GENRES.get(genre.casefold(), ())})
            imdb = next(iter(entry["imdb"])) if len(entry["imdb"]) == 1 else ""
            resolved[pair] = ("matched" if genres else "no_supported_genre",
                              identifier, imdb, source_genres, genres)
    return resolved


def apply_batch(db, rows, resolved, checked_at):
    counts = {}
    with db:
        for content_id, original_title, year in rows:
            title = clean_title(original_title, year)
            status, wikidata_id, imdb_id, source_genres, genres = resolved[(title, year)]
            current = db.execute(
                "SELECT title, release_year, metadata_source, genres_json FROM content "
                "WHERE id = ? AND content_type = 'movie' AND enabled = 1", (content_id,)
            ).fetchone()
            if not current or current[0] != original_title or current[1] != year:
                counts["changed_during_sync"] = counts.get("changed_during_sync", 0) + 1
                continue
            source_json = json.dumps(source_genres, ensure_ascii=False)
            genre_json = json.dumps(genres, ensure_ascii=False)
            db.execute(
                """INSERT INTO wikidata_movie_metadata VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(content_id) DO UPDATE SET title=excluded.title,
                   release_year=excluded.release_year, status=excluded.status,
                   wikidata_id=excluded.wikidata_id, imdb_id=excluded.imdb_id,
                   source_genres_json=excluded.source_genres_json, genres_json=excluded.genres_json,
                   checked_at=excluded.checked_at""",
                (content_id, original_title, year, status, wikidata_id, imdb_id,
                 source_json, genre_json, checked_at),
            )
            if status == "matched":
                updated = db.execute(
                    """UPDATE content SET genres_json=?, metadata_source='wikidata',
                              metadata_status='verified', metadata_checked_at=?, metadata_match_score=0.99
                       WHERE id=? AND (metadata_source='wikidata'
                         OR ((metadata_source IS NULL OR metadata_source='') AND genres_json IN ('', '[]')))""",
                    (genre_json, checked_at, content_id),
                )
                if updated.rowcount == 0:
                    status = "matched_preserved_existing"
            else:
                db.execute(
                    """UPDATE content SET genres_json='[]', metadata_source='',
                              metadata_status='', metadata_checked_at=NULL, metadata_match_score=NULL
                       WHERE id=? AND metadata_source='wikidata'""",
                    (content_id,),
                )
            counts[status] = counts.get(status, 0) + 1
    return counts


def run(database, apply, limit, refresh_days):
    db = sqlite3.connect(database, timeout=60)
    db.execute("PRAGMA busy_timeout = 60000")
    try:
        columns = {row[1] for row in db.execute("PRAGMA table_info(content)")}
        required = {"id", "title", "content_type", "enabled", "release_year", "genres_json",
                    "metadata_source", "metadata_status", "metadata_checked_at", "metadata_match_score"}
        missing = sorted(required - columns)
        if missing:
            raise RuntimeError("Catalog schema is missing required columns: " + ", ".join(missing))
        if apply:
            db.execute(SCHEMA)
            db.commit()
        else:
            present = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='wikidata_movie_metadata'"
            ).fetchone()
            if not present:
                print("Eligible movies:", db.execute(
                    "SELECT count(*) FROM content WHERE enabled=1 AND content_type='movie' "
                    "AND release_year BETWEEN 1888 AND 2100"
                ).fetchone()[0])
                return
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=refresh_days)).isoformat()
        rows = db.execute(
            """SELECT c.id, c.title, c.release_year FROM content c
               LEFT JOIN wikidata_movie_metadata m ON m.content_id=c.id
               WHERE c.enabled=1 AND c.content_type='movie' AND c.release_year BETWEEN 1888 AND 2100
                 AND (c.metadata_source IN ('', 'wikidata') OR c.metadata_source IS NULL)
                 AND (m.content_id IS NULL OR m.title != c.title OR m.release_year != c.release_year
                      OR m.checked_at < ?)
               ORDER BY c.id LIMIT ?""", (cutoff, limit)
        ).fetchall()
        print(f"Eligible records selected: {len(rows)}", flush=True)
        if not apply:
            return
        totals = {}
        for offset in range(0, len(rows), 30):
            batch = rows[offset:offset + 30]
            pairs = list(dict.fromkeys((clean_title(title, year), year) for _, title, year in batch))
            if any(not title for title, _ in pairs):
                raise ValueError("Empty catalog title after normalization")
            matches = resolve_matches(pairs, fetch_matches(pairs))
            now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            counts = apply_batch(db, batch, matches, now)
            for key, value in counts.items():
                totals[key] = totals.get(key, 0) + value
            print(f"Processed {offset + len(batch)}/{len(rows)}: {totals}", flush=True)
            time.sleep(1)
        print(f"Finished: {totals}", flush=True)
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=10000)
    parser.add_argument("--refresh-days", type=int, default=30)
    args = parser.parse_args()
    if not args.database.is_file() or args.limit < 1 or args.refresh_days < 1:
        parser.error("Database must exist, and limit and refresh-days must be positive")
    with open(str(args.database) + ".wikidata.lock", "a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Wikidata movie metadata sync is already running.", file=sys.stderr)
            return 1
        run(args.database, args.apply, args.limit, args.refresh_days)
    return 0


if __name__ == "__main__":
    sys.exit(main())
