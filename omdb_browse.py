"""Current-year movie and series shelves via OMDb, the same API used by
https://github.com/njaison/MovieSearch (title lookup + search)."""
import json
import os
import re
import time
import urllib.parse
import urllib.request

# Public key shipped in njaison/MovieSearch. Override with OVARA_OMDB_API_KEY.
DEFAULT_KEY = "2419e5be"
OMDB = "https://www.omdbapi.com/"
_CACHE = {}
_TTL = int(os.environ.get("OVARA_OMDB_CACHE_SECONDS", "1800"))

MOVIE_SEEDS = [
    "Spider-Man", "Toy Story", "Minions", "Avatar", "Superman", "Dune",
    "Wicked", "Minecraft", "Captain America", "Jurassic", "Batman", "Moana",
    "Zootopia", "Mission", "Gladiator", "Snow White",
]
SERIES_SEEDS = [
    "Wednesday", "Fallout", "Shogun", "Severance", "The Boys", "Squid Game",
    "Last of Us", "House of the Dragon", "Stranger Things", "The Penguin",
    "Reacher", "Andor", "The Bear", "Shogun",
]
JUNK = ("podcast", "making of", "interview", "trailer", "review", "behind the scenes")


def _key():
    return os.environ.get("OVARA_OMDB_API_KEY", "").strip() or DEFAULT_KEY


def _get(params):
    query = dict(params)
    query["apikey"] = _key()
    url = OMDB + "?" + urllib.parse.urlencode(query)
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "OvaraPlus/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read(512 * 1024).decode("utf-8", errors="replace"))


def _clean_hit(row, year, kind):
    if not isinstance(row, dict):
        return None
    title = str(row.get("Title") or "").strip()
    imdb = str(row.get("imdbID") or "").strip()
    if not title or not imdb:
        return None
    if str(row.get("Year") or "")[:4] != str(year):
        return None
    lowered = title.casefold()
    if any(bit in lowered for bit in JUNK):
        return None
    poster = str(row.get("Poster") or "")
    if not poster.startswith("http"):
        poster = ""
    return {
        "imdb_id": imdb,
        "title": title[:200],
        "year": str(year),
        "poster_url": poster,
        "kind": kind,
        "search_query": title,
    }


def _seed_score(title, seed):
    text = str(title or "").casefold().strip()
    seed_text = str(seed or "").casefold().strip()
    if not text or not seed_text:
        return 0
    if text.startswith(seed_text):
        return 100 - min(len(text) - len(seed_text), 30)
    stripped = re.sub(r"^(?:a|an|the)\s+", "", text)
    if stripped.startswith(seed_text):
        return 90 - min(len(stripped) - len(seed_text), 30)
    return 0


def _search_year(kind, year, limit):
    found = []
    seen = set()
    seeds = MOVIE_SEEDS if kind == "movie" else SERIES_SEEDS
    omdb_type = "movie" if kind == "movie" else "series"
    for seed in seeds:
        if len(found) >= limit:
            break
        try:
            payload = _get({"s": seed, "y": year, "type": omdb_type})
        except Exception:
            continue
        if str(payload.get("Response")) == "False":
            continue
        best = None
        best_score = 0
        for row in payload.get("Search") or []:
            item = _clean_hit(row, year, kind)
            if not item or item["imdb_id"] in seen:
                continue
            score = _seed_score(item["title"], seed)
            if score > best_score:
                best_score = score
                best = item
        if best and best_score >= 70:
            seen.add(best["imdb_id"])
            found.append(best)
    return found


def about_title(title, year=""):
    """IMDb rating and plot from OMDb. Rating is omitted when OMDb has none."""
    title = str(title or "").strip()
    if not title:
        return {"imdb": None, "plot": ""}
    params = {"t": title, "plot": "short"}
    year = str(year or "")[:4]
    if year.isdigit():
        params["y"] = year
    try:
        payload = _get(params)
    except Exception:
        payload = {"Response": "False"}
    if str(payload.get("Response")) == "False":
        try:
            payload = _get({"t": title, "plot": "short"})
        except Exception:
            return {"imdb": None, "plot": ""}
    if str(payload.get("Response")) == "False":
        return {"imdb": None, "plot": ""}
    rating = str(payload.get("imdbRating") or "").strip()
    if rating in ("", "N/A"):
        rating = None
    plot = str(payload.get("Plot") or "").strip()
    if plot == "N/A":
        plot = ""
    return {"imdb": rating, "plot": plot[:800]}


def detail(imdb_id):
    imdb_id = str(imdb_id or "").strip()
    if not imdb_id.startswith("tt"):
        imdb_id = "tt" + imdb_id.lstrip("t")
    payload = _get({"i": imdb_id, "plot": "short"})
    if str(payload.get("Response")) == "False":
        raise ValueError(payload.get("Error") or "OMDb title not found.")
    poster = str(payload.get("Poster") or "")
    if not poster.startswith("http"):
        poster = ""
    return {
        "imdb_id": imdb_id,
        "title": str(payload.get("Title") or "").strip(),
        "year": str(payload.get("Year") or "")[:4],
        "poster_url": poster,
        "plot": str(payload.get("Plot") or "")[:500],
        "genre": str(payload.get("Genre") or "")[:60],
        "kind": "series" if str(payload.get("Type")) == "series" else "movie",
    }


def catalog_items(kind="movie"):
    """Flat newest-first list for the main Movies/Series grid."""
    shelves = browse_shelves(kind, limit=14)
    items = []
    seen = set()
    ordered = []
    for row in shelves.get("rows") or []:
        ordered.extend(row.get("items") or [])
    for item in ordered:
        if item["imdb_id"] in seen:
            continue
        seen.add(item["imdb_id"])
        content_type = "series" if kind == "series" else "movie"
        items.append({
            "id": "omdb-" + item["imdb_id"],
            "title": item["title"],
            "category": item.get("year") or "New",
            "description": "",
            "content_type": content_type,
            "country": "",
            "poster_url": item.get("poster_url") or "",
            "enabled": 1,
            "servers": [{
                "name": "Server 1",
                "provider": "omdb",
                "ref": item["imdb_id"],
                "title": item["title"],
                "year": item.get("year") or "",
            }],
        })
    return items


def browse_shelves(kind="movie", limit=12):
    kind = "series" if str(kind) == "series" else "movie"
    year = time.gmtime().tm_year
    cache_key = f"{kind}:{year}:{limit}"
    cached = _CACHE.get(cache_key)
    if cached and time.time() - cached["ts"] < _TTL:
        return cached["data"]
    current = _search_year(kind, year, limit)
    previous = _search_year(kind, year - 1, limit)
    label = "Movies" if kind == "movie" else "Series"
    rows = []
    if current:
        rows.append({"id": "new", "title": "New", "items": current})
    if previous:
        rows.append({"id": "trending", "title": "Trending", "items": previous})
    hero = next((item for item in current + previous if item.get("poster_url")), None)
    payload = {
        "source": "omdb",
        "docs": "https://github.com/njaison/MovieSearch",
        "kind": kind,
        "year": year,
        "hero": hero,
        "rows": rows,
        "items": (current or previous)[:limit],
        "note": f"{label} people are watching now, via OMDb (MovieSearch).",
    }
    _CACHE[cache_key] = {"ts": time.time(), "data": payload}
    return payload
