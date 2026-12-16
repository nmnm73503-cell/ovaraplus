"""Self-updating movie/series catalog from public, key-free sources.

Cinemeta (Stremio's public catalog) supplies the titles, IMDb identities,
genres, ratings and episode lists. YTS supplies a second copy of movie rows so
duplicates stack up as extra servers. Playback is delegated to embed hosts,
one server per host, so a dead host only costs the viewer a server switch.

Only `movie` and `series` records are emitted; anything without a valid IMDb
identifier or without a genre is dropped before it reaches the database.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

CINEMETA = os.environ.get("OVARA_CINEMETA_BASE", "https://v3-cinemeta.strem.io").strip().rstrip("/")
YTS = os.environ.get("OVARA_YTS_BASE", "https://movies-api.accel.li").strip().rstrip("/")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
TIMEOUT = int(os.environ.get("OVARA_VOD_CATALOG_TIMEOUT", "25"))
PAGE_DELAY = float(os.environ.get("OVARA_VOD_CATALOG_DELAY", "0.12"))
MAX_PAGES = int(os.environ.get("OVARA_VOD_CATALOG_MAX_PAGES", "600"))
GENRE_PAGES = int(os.environ.get("OVARA_VOD_CATALOG_GENRE_PAGES", "1"))
YEAR_PAGES = int(os.environ.get("OVARA_VOD_CATALOG_YEAR_PAGES", "900"))
COLLECT_LIMIT = int(os.environ.get("OVARA_VOD_CATALOG_LIMIT", "90000"))
# Cinemeta serves 50 records per page and accepts an arbitrary `skip` offset.
PAGE_SIZE = 50
# Pages are fetched in concurrent windows; the API tolerates this fine and it
# turns a 10 minute walk into a ~1 minute one.
PAGE_WORKERS = int(os.environ.get("OVARA_VOD_CATALOG_WORKERS", "8"))
YEAR_FLOOR = int(os.environ.get("OVARA_VOD_CATALOG_YEAR_FLOOR", "1900"))
YTS_ENABLED = os.environ.get("OVARA_YTS_ENABLED", "1").strip() not in ("0", "false", "off")

DEFAULT_EMBED_HOSTS = ("vidsrc.to", "vidfast.vc", "www.2embed.cc", "vidlink.pro")

GENRES = {
    "Action", "Adult", "Adventure", "Animation", "Anime", "Biography", "Children",
    "Comedy", "Crime", "Cult", "Documentary", "Drama", "Espionage", "Family",
    "Fantasy", "Film-Noir", "Food", "Game-Show", "History", "Horror", "Legal",
    "Medical", "Music", "Musical", "Mystery", "Nature", "News", "Reality",
    "Romance", "Sci-Fi", "Science-Fiction", "Short", "Sport", "Sports",
    "Supernatural", "Talk", "Thriller", "Travel", "War", "Western",
}
GENRE_ALIASES = {
    "sci fi": "Sci-Fi", "science fiction": "Sci-Fi", "science-fiction": "Sci-Fi",
    "film noir": "Film-Noir", "game show": "Game-Show", "sport": "Sport",
    "sports": "Sports", "kids": "Children", "anime": "Anime",
}
GENRE_RAILS = (
    "Action", "Adventure", "Animation", "Comedy", "Crime", "Documentary", "Drama",
    "Family", "Fantasy", "History", "Horror", "Mystery", "Romance", "Sci-Fi",
    "Thriller", "War", "Western",
)
_CACHE = {}
_TTL = int(os.environ.get("OVARA_VOD_CATALOG_CACHE_SECONDS", "1800"))


def embed_hosts():
    raw = os.environ.get("OVARA_EMBED_HOSTS", "").strip()
    hosts = [host.strip().lower() for host in raw.split(",") if host.strip()]
    return tuple(hosts) or DEFAULT_EMBED_HOSTS


def _get(url):
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read(4 * 1024 * 1024).decode("utf-8", errors="replace"))


def _cached(key, loader):
    entry = _CACHE.get(key)
    if entry and time.time() - entry["ts"] < _TTL:
        return entry["data"]
    data = loader()
    _CACHE[key] = {"ts": time.time(), "data": data}
    return data


def _year(value):
    match = re.search(r"\b(?:18|19|20|21)\d{2}\b", str(value or ""))
    return int(match.group(0)) if match else 0


def _clean_genres(values):
    cleaned = []
    for value in values or []:
        text = str(value or "").strip()
        if not text:
            continue
        canonical = GENRE_ALIASES.get(text.casefold(), text)
        if canonical in GENRES and canonical not in cleaned:
            cleaned.append(canonical)
    return cleaned


def _rating(value):
    try:
        score = float(str(value or "").strip())
    except (TypeError, ValueError):
        return None
    return score if 0 < score <= 10 else None


def _popularity(meta):
    scores = meta.get("popularities") if isinstance(meta.get("popularities"), dict) else {}
    for key in ("moviedb", "trakt", "stremio"):
        try:
            value = float(scores.get(key) or 0)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return 0.0


def _poster(meta):
    poster = str(meta.get("poster") or "").strip()
    if poster.startswith("http"):
        return poster
    imdb_id = str(meta.get("imdb_id") or "")
    return f"https://images.metahub.space/poster/small/{imdb_id}/img" if imdb_id else ""


def embed_url(host, imdb_id, content_type, season=0, episode=0):
    if host == "vidsrc.to":
        if content_type == "series":
            return f"https://vidsrc.to/embed/tv/{imdb_id}/{season}/{episode}"
        return f"https://vidsrc.to/embed/movie/{imdb_id}"
    if host == "vidfast.vc":
        if content_type == "series":
            return f"https://vidfast.vc/tv/{imdb_id}/{season}/{episode}"
        return f"https://vidfast.vc/movie/{imdb_id}"
    if host == "www.2embed.cc":
        if content_type == "series":
            return f"https://www.2embed.cc/embedtv/{imdb_id}&s={season}&e={episode}"
        return f"https://www.2embed.cc/embed/{imdb_id}"
    if host == "vidlink.pro":
        if content_type == "series":
            return f"https://vidlink.pro/tv/{imdb_id}/{season}/{episode}"
        return f"https://vidlink.pro/movie/{imdb_id}"
    if content_type == "series":
        return f"https://{host}/embed/tv/{imdb_id}/{season}/{episode}"
    return f"https://{host}/embed/movie/{imdb_id}"


def _servers(imdb_id, content_type):
    servers = []
    for index, host in enumerate(embed_hosts(), start=1):
        servers.append({
            "name": f"Server {index}",
            "provider": "embed",
            "ref": imdb_id,
            "host": host,
            "url": embed_url(host, imdb_id, content_type),
        })
    return servers


def record_from_meta(meta, content_type):
    """Turn one catalog entry into a provider record, or None when unusable."""
    if not isinstance(meta, dict):
        return None
    imdb_id = str(meta.get("imdb_id") or meta.get("id") or "").strip()
    if not re.fullmatch(r"tt\d{5,}", imdb_id):
        return None
    title = str(meta.get("name") or meta.get("title") or "").strip()
    if len(title) < 2:
        return None
    genres = _clean_genres(meta.get("genre") or meta.get("genres"))
    if not genres:
        return None
    year = _year(meta.get("year") or meta.get("releaseInfo") or meta.get("released"))
    if not year:
        return None
    return {
        "id": "vod-imdb-" + imdb_id,
        "title": title[:200],
        "category": "Series" if content_type == "series" else "Movies",
        "description": str(meta.get("description") or "")[:1000],
        "content_type": content_type,
        "country": str(meta.get("country") or "")[:80],
        "poster_url": _poster(meta),
        "release_year": year,
        "imdb_rating": _rating(meta.get("imdbRating")),
        "popularity": _popularity(meta),
        "genres": genres,
        "imdb_id": imdb_id,
        "metadata_source": "cinemeta",
        "metadata_status": "verified",
        "servers": _servers(imdb_id, content_type),
    }


def _catalog(kind, catalog, genre="", skip=0):
    path = f"/catalog/{kind}/{catalog}"
    if genre:
        path += "/genre=" + urllib.parse.quote(genre)
    if skip:
        path += f"/skip={skip}"
    url = f"{CINEMETA}{path}.json"
    try:
        payload = _get(url)
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError):
        return []
    metas = payload.get("metas") if isinstance(payload, dict) else None
    return metas if isinstance(metas, list) else []


def _paged(kind, catalog, genre, pages, sink, seen, budget=0, flush=None):
    """Walk a rail page by page, fetching a window of pages at a time.

    Pages are consumed strictly in order so the newest-first ordering survives,
    and the walk stops at the first empty page (that is how Cinemeta signals the
    end of a rail).
    """
    start = len(sink)
    if genre:
        # Cinemeta only serves the first page of a genre rail.
        pages = min(pages, 1)
    page = 0
    barren = 0
    while page < pages:
        if budget and len(sink) - start >= budget:
            return
        window = range(page, min(page + PAGE_WORKERS, pages))
        with ThreadPoolExecutor(max_workers=PAGE_WORKERS) as pool:
            results = list(pool.map(
                lambda p: _catalog(kind, catalog, genre, skip=p * PAGE_SIZE), window))
        exhausted = False
        for metas in results:
            if not metas:
                exhausted = True
                break
            fresh = 0
            for meta in metas:
                imdb_id = str(meta.get("imdb_id") or "")
                if not imdb_id or imdb_id in seen:
                    continue
                seen.add(imdb_id)
                record = record_from_meta(meta, kind)
                if record:
                    sink.append(record)
                    fresh += 1
            if fresh:
                barren = 0
            else:
                # Rails overlap heavily (the year rail starts with the same
                # newest titles as `top`), so a barren window is normal. Only
                # give up after several in a row.
                barren += 1
                if barren >= 20:
                    exhausted = True
                    break
            if flush:
                flush()
        if exhausted:
            return
        page += PAGE_WORKERS
        if PAGE_DELAY:
            time.sleep(PAGE_DELAY)


def collect(limit=None, on_batch=None, batch_size=200):
    """Harvest movie and series records from every catalog route.

    The `year` rail is the deep one: it is a single global newest-first list and
    Cinemeta keeps serving fresh pages for any `skip` offset, so one long walk
    reaches tens of thousands of distinct titles. `top` and the genre rails are
    shallow (they stop around 20k and 50 records) and only top the pile up.

    The budget is split per content type so a long movie walk can never starve
    the series walk (and the other way round).
    """
    limit = COLLECT_LIMIT if limit is None else limit
    unlimited = limit <= 0
    records = []
    seen = set()
    per_kind = 0 if unlimited else max(50, limit // 2)
    flushed = 0

    def full():
        return not unlimited and len(records) >= limit

    def flush():
        """Hand finished records to the caller as we go, so a long walk still
        writes to the database instead of buffering everything in memory."""
        nonlocal flushed
        if not on_batch:
            return
        while len(records) - flushed >= batch_size:
            on_batch(records[flushed:flushed + batch_size])
            flushed += batch_size

    for kind in ("movie", "series"):
        if full():
            break
        start = len(records)

        def spent():
            return per_kind and len(records) - start >= per_kind

        # The `year` rail is one global newest-first list (~34k movies, ~10k
        # series) and `skip` is a plain offset into it, so a single deep walk
        # reaches everything. Passing a year name would just re-read page 1.
        # It runs first because `top` starts with the same newest titles and
        # would otherwise leave the year walk with nothing but overlap.
        _paged(kind, "year", "", YEAR_PAGES, records, seen, per_kind, flush)
        _paged(kind, "top", "", MAX_PAGES, records, seen, per_kind, flush)
        flush()
        for genre in GENRE_RAILS:
            if spent() or full():
                break
            _paged(kind, "top", genre, GENRE_PAGES, records, seen, per_kind, flush)

    if YTS_ENABLED and not full():
        records.extend(_yts_records(seen, limit, unlimited))

    if on_batch and flushed < len(records):
        on_batch(records[flushed:])
    return records


def _yts_records(seen, limit, unlimited):
    """Second movie source so duplicates become extra servers."""
    found = []
    for page in range(1, 6):
        if not unlimited and len(found) >= limit:
            break
        url = f"{YTS}/api/v2/list_movies.json?limit=50&page={page}&sort_by=year"
        try:
            payload = _get(url)
        except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError):
            break
        movies = ((payload.get("data") or {}).get("movies")) or []
        if not movies:
            break
        for movie in movies:
            imdb_id = str(movie.get("imdb_code") or "").strip()
            if not re.fullmatch(r"tt\d{5,}", imdb_id) or imdb_id in seen:
                continue
            seen.add(imdb_id)
            genres = _clean_genres(movie.get("genres"))
            year = _year(movie.get("year"))
            title = str(movie.get("title") or "").strip()
            if not genres or not year or len(title) < 2:
                continue
            found.append({
                "id": "vod-imdb-" + imdb_id,
                "title": title[:200],
                "category": "Movies",
                "description": str(movie.get("summary") or "")[:1000],
                "content_type": "movie",
                "country": "",
                "poster_url": str(movie.get("large_cover_image") or movie.get("medium_cover_image") or ""),
                "release_year": year,
                "imdb_rating": _rating(movie.get("rating")),
                "popularity": 0.0,
                "genres": genres,
                "imdb_id": imdb_id,
                "metadata_source": "cinemeta",
                "metadata_status": "verified",
                "servers": _servers(imdb_id, "movie"),
            })
        time.sleep(PAGE_DELAY)
    return found


def episodes(imdb_id):
    """Episode list for a series, from the same catalog that supplied the title."""
    imdb_id = str(imdb_id or "").strip()
    if not re.fullmatch(r"tt\d{5,}", imdb_id):
        return []

    def load():
        try:
            payload = _get(f"{CINEMETA}/meta/series/{imdb_id}.json")
        except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError):
            return []
        meta = payload.get("meta") if isinstance(payload, dict) else None
        videos = (meta or {}).get("videos") or []
        rows = []
        for video in videos:
            try:
                season = int(video.get("season") or 0)
                episode = int(video.get("number") or video.get("episode") or 0)
            except (TypeError, ValueError):
                continue
            if season < 1 or episode < 1:
                continue
            rows.append({
                "season": season,
                "episode": episode,
                "title": str(video.get("name") or f"S{season:02d}E{episode:02d}")[:120],
                "overview": str(video.get("overview") or video.get("description") or "")[:400],
                "airdate": str(video.get("firstAired") or video.get("released") or "")[:10],
            })
        rows.sort(key=lambda row: (row["season"], row["episode"]))
        return rows

    return _cached(("episodes", imdb_id), load)


def about(imdb_id, content_type):
    """Rating and plot for a verified title, used when the OMDb key is rate limited."""
    imdb_id = str(imdb_id or "").strip()
    kind = "series" if content_type == "series" else "movie"
    if not re.fullmatch(r"tt\d{5,}", imdb_id):
        return {}

    def load():
        try:
            payload = _get(f"{CINEMETA}/meta/{kind}/{imdb_id}.json")
        except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError):
            return {}
        meta = payload.get("meta") if isinstance(payload, dict) else None
        if not isinstance(meta, dict):
            return {}
        return {
            "imdb": _rating(meta.get("imdbRating")),
            "plot": str(meta.get("description") or "")[:800],
        }

    return _cached(("about", imdb_id, kind), load)


def _slice(kind, catalog, genre, limit, page):
    """Genre rails are single-page, so slice them locally instead of paging."""
    genre = str(genre or "").strip()
    if genre:
        metas = _catalog(kind, catalog, genre)
        start = (page - 1) * limit
        metas = metas[start:start + limit]
    else:
        metas = _catalog(kind, catalog, "", skip=(page - 1) * limit)
    items = []
    for meta in metas:
        record = record_from_meta(meta, kind)
        if record:
            items.append(record)
        if len(items) >= limit:
            break
    return items


def trending(kind, limit=18, page=1, genre=""):
    """Ordered catalog slice used by the home-page Trending row."""
    kind = "series" if str(kind) == "series" else "movie"
    limit = max(1, min(int(limit or 18), 40))
    page = max(1, int(page or 1))
    return _slice(kind, "top", genre, limit, page)


def new_releases(kind, limit=18, page=1, genre=""):
    """Current-year catalog slice used by the home-page New row."""
    kind = "series" if str(kind) == "series" else "movie"
    limit = max(1, min(int(limit or 18), 40))
    page = max(1, int(page or 1))
    genre = str(genre or "").strip()
    if genre:
        # Year + genre is not a served route; filter the year rail instead.
        wanted = page * limit
        items = []
        for skip in range(0, max(3, page) * 50, 50):
            for meta in _catalog(kind, "year", "", skip=skip):
                record = record_from_meta(meta, kind)
                if record and genre in record["genres"]:
                    items.append(record)
            if len(items) >= wanted:
                break
        start = (page - 1) * limit
        return items[start:start + limit]
    return _slice(kind, "year", "", limit, page)
