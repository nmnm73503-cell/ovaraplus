"""Large-scale VOD catalogs: Archive.org films, TVMaze series, TMDB discover (50k+ target)."""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import recommendations as tmdb_api

ARCHIVE_SEARCH = "https://archive.org/advancedsearch.php"
TVMAZE_SHOWS = "https://api.tvmaze.com/shows"
UA = "OvaraPlus/1.0 (+https://github.com/ovaraplus/ovaraplus)"
TIMEOUT = int(os.environ.get("OVARA_VOD_BULK_TIMEOUT", "45"))
PAGE_SLEEP = float(os.environ.get("OVARA_VOD_BULK_SLEEP", "0.12"))
TMDB_MOVIE_GENRES = {
    12: "Adventure", 14: "Fantasy", 16: "Animation", 18: "Drama", 27: "Horror",
    28: "Action", 35: "Comedy", 36: "History", 37: "Western", 53: "Thriller",
    80: "Crime", 99: "Documentary", 10402: "Music", 10749: "Romance", 10751: "Family",
    10752: "War", 878: "Sci-Fi", 9648: "Mystery",
}
TMDB_SERIES_GENRES = {
    16: "Animation", 18: "Drama", 35: "Comedy", 37: "Western", 80: "Crime",
    99: "Documentary", 10751: "Family", 10759: "Action", 10762: "Children",
    10763: "News", 10764: "Reality", 10765: "Sci-Fi", 10766: "Drama",
    10767: "Talk", 10768: "War", 9648: "Mystery",
}


def _target_movies():
    raw = os.environ.get("OVARA_VOD_TARGET_MOVIES", os.environ.get("OVARA_VOD_TARGET_PER_TYPE", "25000")).strip()
    try:
        return max(1000, int(raw))
    except ValueError:
        return 25000


def _target_series():
    raw = os.environ.get("OVARA_VOD_TARGET_SERIES", os.environ.get("OVARA_VOD_TARGET_PER_TYPE", "25000")).strip()
    try:
        return max(1000, int(raw))
    except ValueError:
        return 25000


def _http_get_json(url, timeout=None):
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout or TIMEOUT) as response:
            return json.loads(response.read(8 * 1024 * 1024).decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise ValueError(f"HTTP {error.code} for {url}") from error
    except urllib.error.URLError as error:
        raise ValueError(str(getattr(error, "reason", error))) from error


def _archive_query(query, offset, rows):
    params = {
        "q": query,
        "fl[]": ["identifier", "title", "description", "year"],
        "rows": rows,
        "page": (offset // rows) + 1,
        "output": "json",
    }
    url = ARCHIVE_SEARCH + "?" + urllib.parse.urlencode(params, doseq=True)
    payload = _http_get_json(url)
    if not payload:
        return [], 0
    response = payload.get("response") or {}
    docs = response.get("docs") or []
    return docs, int(response.get("numFound") or 0)


def _archive_record(doc):
    identifier = str(doc.get("identifier") or "").strip()
    title = doc.get("title")
    if isinstance(title, list):
        title = title[0] if title else ""
    title = re.sub(r"\s+", " ", str(title or identifier)).strip()[:200]
    if not identifier or not title:
        return None
    year = str(doc.get("year") or "")[:4]
    desc = doc.get("description")
    if isinstance(desc, list):
        desc = desc[0] if desc else ""
    description = re.sub(r"\s+", " ", str(desc or "Public-domain film on Internet Archive."))[:1000]
    poster = f"https://archive.org/services/img/{urllib.parse.quote(identifier)}"
    content_id = "vod-archive-" + identifier[:120]
    server = {
        "name": "Server 1",
        "provider": "archive",
        "ref": identifier,
        "title": title,
        "year": year,
    }
    return {
        "id": content_id,
        "title": title,
        "year": year,
        "content_type": "movie",
        "category": "Archive",
        "description": description,
        "country": "",
        "poster_url": poster,
        "servers": [server],
    }


def collect_archive_movies(limit=None, on_batch=None, batch_size=200, start_offset=0):
    if limit is None:
        limit = _target_movies()
    queries = [
        "collection:feature_films AND mediatype:movies",
        "collection:short_films AND mediatype:movies",
    ]
    merged = {}
    pending = []

    def flush():
        if on_batch and pending:
            on_batch(pending)
        pending.clear()

    for query in queries:
        offset = max(0, int(start_offset or 0))
        rows = 100
        skips = 0
        while len(merged) < limit and skips < 40:
            try:
                docs, _total = _archive_query(query, offset, rows)
            except ValueError as error:
                message = str(error)
                if any(code in message for code in ("507", "429", "503", "502")):
                    if rows > 25:
                        rows = max(25, rows // 2)
                        time.sleep(1.5)
                        continue
                    offset += rows
                    skips += 1
                    rows = 50
                    time.sleep(2)
                    continue
                break
            skips = 0
            if not docs:
                break
            for doc in docs:
                if len(merged) >= limit:
                    break
                record = _archive_record(doc)
                if not record:
                    continue
                key = record["id"]
                if key in merged:
                    continue
                merged[key] = record
                pending.append(record)
                if len(pending) >= batch_size:
                    flush()
            if len(docs) < rows:
                break
            offset += len(docs)
            time.sleep(PAGE_SLEEP)
        if len(merged) >= limit:
            break
    flush()
    return list(merged.values())


def _tvmaze_country(show):
    for key in ("network", "webChannel"):
        node = show.get(key)
        if not isinstance(node, dict):
            continue
        country = node.get("country")
        if isinstance(country, dict) and country.get("name"):
            return str(country["name"])[:80]
        if isinstance(country, str):
            return country[:80]
    return ""


def _tvmaze_record(show):
    if not isinstance(show, dict):
        return None
    sid = show.get("id")
    title = re.sub(r"\s+", " ", str(show.get("name") or "")).strip()[:200]
    if sid is None or not title:
        return None
    premiered = str(show.get("premiered") or "")[:4]
    summary = show.get("summary") or ""
    summary = re.sub(r"<[^>]+>", "", str(summary))
    summary = re.sub(r"\s+", " ", summary).strip()[:1000]
    genres = show.get("genres") or []
    category = (genres[0] if genres else "Series")[:60]
    image = show.get("image") or {}
    poster = ""
    if isinstance(image, dict):
        poster = str(image.get("medium") or image.get("original") or "")[:2048]
    content_id = f"vod-tvmaze-{sid}"
    server = {
        "name": "Server 1",
        "provider": "tvmaze",
        "ref": str(sid),
        "title": title,
        "year": premiered,
    }
    return {
        "id": content_id,
        "title": title,
        "year": premiered,
        "content_type": "series",
        "category": category,
        "description": summary or "TV series metadata from TVMaze.",
        "country": _tvmaze_country(show),
        "poster_url": poster,
        "servers": [server],
    }


def collect_tvmaze_series(limit=None, on_batch=None, batch_size=200, start_page=0):
    if limit is None:
        limit = _target_series()
    merged = {}
    pending = []
    page = max(0, int(start_page or 0))

    def flush():
        if on_batch and pending:
            on_batch(pending)
        pending.clear()

    while len(merged) < limit:
        url = f"{TVMAZE_SHOWS}?page={page}"
        batch = _http_get_json(url)
        if not batch or not isinstance(batch, list):
            break
        for show in batch:
            if len(merged) >= limit:
                break
            record = _tvmaze_record(show)
            if not record:
                continue
            if record["id"] in merged:
                continue
            merged[record["id"]] = record
            pending.append(record)
            if len(pending) >= batch_size:
                flush()
        if len(batch) < 100:
            break
        page += 1
        time.sleep(PAGE_SLEEP)
    flush()
    return list(merged.values())


def _tmdb_record(row, content_type):
    item = tmdb_api._normalize_movie(row)
    if not item:
        return None
    tmdb_id = row.get("id")
    if tmdb_id is None:
        return None
    title = item["title"]
    year = item.get("year") or ""
    poster = item.get("poster_url") or ""
    genre_ids = row.get("genre_ids") or []
    category = "Movies" if content_type == "movie" else "Series"
    if genre_ids:
        genre_map = TMDB_MOVIE_GENRES if content_type == "movie" else TMDB_SERIES_GENRES
        category = genre_map.get(genre_ids[0], category)
    prefix = "movie" if content_type == "movie" else "series"
    content_id = f"vod-tmdb-{prefix}-{tmdb_id}"
    return {
        "id": content_id,
        "title": title,
        "year": year,
        "release_year": year,
        "tmdb_rating": row.get("vote_average"),
        "rating_votes": row.get("vote_count") or 0,
        "popularity": row.get("popularity") or 0,
        "content_type": content_type,
        "category": category,
        "description": (item.get("overview") or "From TMDB.")[:1000],
        "country": "",
        "poster_url": poster,
        "servers": [],
    }


def collect_tmdb_discover(content_type="movie", limit=None, on_batch=None, batch_size=400):
    if not tmdb_api._api_key():
        return []
    if limit is None:
        limit = _target_movies() if content_type == "movie" else _target_series()
    path = "/discover/movie" if content_type == "movie" else "/discover/tv"
    merged = {}
    pending = []

    def flush():
        if on_batch and pending:
            on_batch(pending)
        pending.clear()

    for year in range(2027, 1879, -1):
        if len(merged) >= limit:
            break
        page = 1
        while len(merged) < limit and page <= 500:
            params = {"page": page, "sort_by": "popularity.desc"}
            if content_type == "movie":
                params["primary_release_year"] = year
            else:
                params["first_air_date_year"] = year
            try:
                payload = tmdb_api._tmdb_get(path, params)
            except ValueError:
                break
            rows = payload.get("results") or []
            if not rows:
                break
            for row in rows:
                if len(merged) >= limit:
                    break
                record = _tmdb_record(row, content_type)
                if not record or record["id"] in merged:
                    continue
                merged[record["id"]] = record
                pending.append(record)
                if len(pending) >= batch_size:
                    flush()
            if page >= int(payload.get("total_pages") or page):
                break
            page += 1
            time.sleep(PAGE_SLEEP)
    flush()
    return list(merged.values())


def collect_all(on_batch=None):
    """Import playable sources only; metadata APIs are not playback providers."""
    stats = {"archive_movies": 0, "tvmaze_series": 0, "tmdb_movies": 0, "tmdb_series": 0}

    def wrap(label):
        def ingest(batch):
            stats[label] += len(batch)
            if on_batch:
                on_batch(batch)
        return ingest

    include_archive = os.environ.get("OVARA_INCLUDE_ARCHIVE_MOVIES", "").strip().lower() in ("1", "true", "yes")
    if include_archive:
        archive_cap = min(_target_movies(), int(os.environ.get("OVARA_ARCHIVE_MOVIE_CAP", "36000")))
        try:
            collect_archive_movies(archive_cap, on_batch=wrap("archive_movies"))
        except ValueError as error:
            stats["archive_error"] = str(error)[:240]
    stats["metadata_only_sources_skipped"] = ["TMDB", "TVMaze"]

    return stats