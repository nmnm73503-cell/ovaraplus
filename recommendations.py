"""Movie recommendations via TMDB (same approach as GitHub Flask recommenders, e.g.
https://github.com/harshjain318/movie-recommendation-platform)."""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

TMDB_BASE = "https://api.themoviedb.org/3"
POSTER_BASE = "https://image.tmdb.org/t/p/w342"
_CACHE = {}
_CACHE_TTL = int(os.environ.get("OVARA_TMDB_CACHE_SECONDS", "3600"))
MOVIE_GENRES = {
    "action": 28, "adventure": 12, "animation": 16, "comedy": 35, "crime": 80,
    "documentary": 99, "drama": 18, "family": 10751, "fantasy": 14, "history": 36,
    "horror": 27, "music": 10402, "mystery": 9648, "romance": 10749, "sci-fi": 878,
    "thriller": 53, "war": 10752, "western": 37,
}
SERIES_GENRES = {
    "action": 10759, "adventure": 10759, "anime": 16, "animation": 16, "children": 10762,
    "comedy": 35, "crime": 80, "documentary": 99, "drama": 18, "family": 10751,
    "fantasy": 10765, "food": 10764, "history": 18, "horror": 10765, "legal": 18,
    "medical": 18, "music": 10402, "mystery": 9648, "nature": 99, "romance": 18,
    "science-fiction": 10765, "sci-fi": 10765, "sports": 99, "supernatural": 10765,
    "thriller": 80, "travel": 10764, "war": 10768, "western": 37,
}


def _api_key():
    return (
        os.environ.get("OVARA_TMDB_API_KEY", "").strip()
        or os.environ.get("TMDB_API_KEY", "").strip()
    )


def _cached(key):
    entry = _CACHE.get(key)
    if not entry:
        return None
    if time.time() - entry["ts"] > _CACHE_TTL:
        return None
    return entry["data"]


def _store(key, data):
    _CACHE[key] = {"ts": time.time(), "data": data}


def _tmdb_get(path, params=None):
    api_key = _api_key()
    if not api_key:
        raise ValueError(
            "Set OVARA_TMDB_API_KEY (free key at https://www.themoviedb.org/settings/api)."
        )
    query = dict(params or {})
    query["api_key"] = api_key
    url = TMDB_BASE + path + "?" + urllib.parse.urlencode(query)
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "OvaraPlus/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            return json.loads(response.read(1024 * 1024).decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as error:
        body = error.read(512).decode("utf-8", errors="replace")
        raise ValueError(f"TMDB error ({error.code}): {body[:200]}") from error
    except urllib.error.URLError as error:
        raise ValueError("Could not reach TMDB: " + str(getattr(error, "reason", error))) from error


def _normalize_movie(row):
    if not isinstance(row, dict):
        return None
    title = str(row.get("title") or row.get("name") or "").strip()
    if not title:
        return None
    year = ""
    release = str(row.get("release_date") or row.get("first_air_date") or "")
    if len(release) >= 4:
        year = release[:4]
    poster_path = row.get("poster_path")
    poster = POSTER_BASE + poster_path if isinstance(poster_path, str) and poster_path.startswith("/") else ""
    return {
        "tmdb_id": row.get("id"),
        "title": title[:200],
        "year": year,
        "overview": str(row.get("overview") or "")[:500],
        "vote_average": row.get("vote_average"),
        "rating_votes": row.get("vote_count") or 0,
        "popularity": row.get("popularity") or 0,
        "poster_url": poster,
        "search_query": title,
    }


def browse_shelves(kind="movie", limit=18, page=1, genre=""):
    kind = "series" if str(kind) == "series" else "movie"
    limit = max(1, min(int(limit), 40))
    page = max(1, min(int(page), 500))
    genre = str(genre or "").strip().casefold()
    media = "tv" if kind == "series" else "movie"
    cache_key = f"shelves:{kind}:{genre}:{limit}:{page}"
    cached = _cached(cache_key)
    if cached is not None:
        return cached
    current_year = datetime.now().year
    genre_map = SERIES_GENRES if kind == "series" else MOVIE_GENRES
    genre_id = genre_map.get(genre)
    year_key = "first_air_date_year" if kind == "series" else "primary_release_year"

    def discover(year, sort):
        minimum_votes = 100 if year == current_year else 500
        params = {
            year_key: year,
            "sort_by": sort,
            "vote_count.gte": minimum_votes,
            "vote_average.gte": 6,
            "page": page,
        }
        if genre_id:
            params["with_genres"] = genre_id
        return _tmdb_get(f"/discover/{media}", params)

    latest = discover(current_year, "vote_average.desc")
    trending = discover(current_year - 1, "popularity.desc")

    def normalize_rows(payload, minimum_votes):
        rows = []
        seen = set()
        for raw in payload.get("results") or []:
            item = _normalize_movie(raw)
            if (
                not item
                or not item["year"]
                or item["title"].casefold() in seen
                or int(raw.get("vote_count") or 0) < minimum_votes
            ):
                continue
            seen.add(item["title"].casefold())
            rows.append(item)
            if len(rows) >= limit:
                break
        return rows

    rows = [
        {
            "id": "new",
            "title": "New",
            "year": current_year,
            "sort": "Top rated · 100+ votes",
            "items": normalize_rows(latest, 100),
        },
        {
            "id": "trending",
            "title": "Trending",
            "year": current_year - 1,
            "sort": "TMDB popularity · 500+ votes",
            "items": normalize_rows(trending, 500),
        },
    ]
    result = {
        "source": "tmdb",
        "kind": kind,
        "genre": genre,
        "page": page,
        "rows": rows,
        "items": rows[0]["items"],
    }
    _store(cache_key, result)
    return result


def movie_recommendations(limit=16):
    limit = max(1, min(int(limit), 40))
    cache_key = f"rec:{limit}"
    cached = _cached(cache_key)
    if cached is not None:
        return cached
    merged = []
    seen = set()
    for path in ("/trending/movie/week", "/movie/popular", "/movie/top_rated"):
        payload = _tmdb_get(path)
        for row in payload.get("results") or []:
            item = _normalize_movie(row)
            if not item:
                continue
            key = item["title"].casefold()
            if key in seen:
                continue
            seen.add(key)
            merged.append(item)
            if len(merged) >= limit:
                break
        if len(merged) >= limit:
            break
    result = {
        "source": "tmdb",
        "docs": "https://github.com/harshjain318/movie-recommendation-platform",
        "items": merged[:limit],
    }
    _store(cache_key, result)
    return result


def discover_genre(genre, kind="movie", year=None, page=1, limit=30):
    """Discover a year's popular titles in a TMDB genre; ratings are TMDB, not IMDb."""
    kind = "series" if str(kind) == "series" else "movie"
    genre = str(genre or "").strip().casefold()
    genre_id = (SERIES_GENRES if kind == "series" else MOVIE_GENRES).get(genre)
    if not genre_id:
        raise ValueError("Choose a supported movie or series genre.")
    year = int(year or datetime.now().year)
    if year < 1888 or year > datetime.now().year + 1:
        raise ValueError("Release year is out of range.")
    page = max(1, min(int(page), 500))
    limit = max(1, min(int(limit), 40))
    media = "tv" if kind == "series" else "movie"
    year_key = "first_air_date_year" if kind == "series" else "primary_release_year"
    payload = _tmdb_get(f"/discover/{media}", {
        year_key: year,
        "with_genres": genre_id,
        "sort_by": "vote_average.desc",
        "vote_count.gte": 100,
        "vote_average.gte": 6,
        "page": page,
    })
    items = []
    for row in payload.get("results") or []:
        item = _normalize_movie(row)
        if item and int(row.get("vote_count") or 0) >= 100 and float(row.get("vote_average") or 0) >= 6:
            items.append(item)
        if len(items) >= limit:
            break
    return {
        "source": "tmdb",
        "kind": kind,
        "genre": genre,
        "year": year,
        "sort": "TMDB rating with at least 100 votes",
        "items": items,
    }


def similar_movies(query="", limit=12):
    query = str(query or "").strip()
    if not query:
        raise ValueError("Query title is required.")
    limit = max(1, min(int(limit), 24))
    cache_key = f"sim:{query.casefold()}:{limit}"
    cached = _cached(cache_key)
    if cached is not None:
        return cached
    search = _tmdb_get("/search/movie", {"query": query, "page": 1})
    hit = next((row for row in search.get("results") or [] if row.get("id")), None)
    if not hit:
        raise ValueError("No TMDB match for that title.")
    similar = _tmdb_get(f"/movie/{hit['id']}/similar", {"page": 1})
    items = []
    for row in similar.get("results") or []:
        item = _normalize_movie(row)
        if item:
            items.append(item)
        if len(items) >= limit:
            break
    result = {
        "source": "tmdb",
        "seed": _normalize_movie(hit),
        "items": items,
    }
    _store(cache_key, result)
    return result