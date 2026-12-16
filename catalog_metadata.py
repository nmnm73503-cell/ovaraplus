"""Conservative title matching and genre normalization for TMDB VOD metadata."""
import json
import re
import unicodedata
from difflib import SequenceMatcher


MOVIE_GENRES = {
    12: "Adventure",
    14: "Fantasy",
    16: "Animation",
    18: "Drama",
    27: "Horror",
    28: "Action",
    35: "Comedy",
    36: "History",
    37: "Western",
    53: "Thriller",
    80: "Crime",
    99: "Documentary",
    10402: "Music",
    10749: "Romance",
    10751: "Family",
    10752: "War",
    878: "Sci-Fi",
    9648: "Mystery",
}

SERIES_GENRES = {
    16: "Animation",
    18: "Drama",
    35: "Comedy",
    37: "Western",
    80: "Crime",
    99: "Documentary",
    10751: "Family",
    10759: "Action",
    10762: "Children",
    10763: "News",
    10764: "Reality",
    10765: "Sci-Fi",
    10766: "Drama",
    10767: "Talk",
    10768: "War",
    9648: "Mystery",
}

SERIES_GENRE_ALIASES = {
    10759: ("Action", "Adventure"),
    10765: ("Fantasy", "Science-Fiction"),
}

CINEMETA_GENRES = {
    "Action", "Adult", "Adventure", "Animation", "Anime", "Biography", "Children",
    "Comedy", "Crime", "Cult", "Documentary", "Drama", "Espionage", "Family",
    "Fantasy", "Film-Noir", "Food", "Game-Show", "History", "Horror", "Legal",
    "Medical", "Music", "Musical", "Mystery", "Nature", "News", "Reality",
    "Romance", "Sci-Fi", "Science-Fiction", "Short", "Sport", "Sports",
    "Supernatural", "Talk", "Thriller", "Travel", "War", "Western",
}

TVMAZE_GENRES = {
    "Action", "Adult", "Adventure", "Anime", "Children", "Comedy", "Crime", "DIY",
    "Drama", "Espionage", "Family", "Fantasy", "Food", "History", "Horror", "Legal",
    "Medical", "Music", "Mystery", "Nature", "Romance", "Science-Fiction", "Sports",
    "Supernatural", "Thriller", "Travel", "War", "Western",
}


def verified_genre_tags(row):
    """Expose source-attributed genres only for verified metadata."""
    source = row.get("metadata_source")
    if row.get("metadata_status") != "verified":
        return []
    if source == "tmdb" and row.get("tmdb_id"):
        allowed = set(MOVIE_GENRES.values()) if row.get("content_type") == "movie" else (
            set(SERIES_GENRES.values()) | {tag for aliases in SERIES_GENRE_ALIASES.values() for tag in aliases}
            if row.get("content_type") == "series" else set()
        )
    elif (
        source == "wikidata" and row.get("content_type") == "movie"
        and isinstance(row.get("metadata_match_score"), (int, float))
        and 0.99 <= row["metadata_match_score"] <= 1.0
    ):
        allowed = set(MOVIE_GENRES.values())
    elif source == "tvmaze" and row.get("content_type") == "series" and re.fullmatch(
        r"vod-tvmaze-\d+", str(row.get("id") or "")
    ):
        allowed = TVMAZE_GENRES
    elif source == "cinemeta" and re.fullmatch(r"(vod-imdb-tt\d+|media-[0-9a-f]+)", str(row.get("id") or "")):
        allowed = CINEMETA_GENRES
    else:
        return []
    try:
        genres = json.loads(row.get("genres_json") or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(genres, list):
        return []
    tags = []
    seen = set()
    for genre in genres:
        if not isinstance(genre, str) or genre not in allowed or genre in seen:
            continue
        seen.add(genre)
        tags.append({"category": "genre", "value": genre, "source": source})
    return tags


def normalize_title(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"\b(?:18|19|20|21)\d{2}\b", " ", text.casefold())
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _year(value):
    match = re.match(r"^\s*((?:18|19|20|21)\d{2})", str(value or ""))
    return int(match.group(1)) if match else 0


def match_candidate(title, release_year, candidates):
    """Return one high-confidence result; reject ambiguous or mismatched remakes."""
    target = normalize_title(title)
    if not target:
        return None

    local_year = _year(release_year)
    matches = []
    for candidate in candidates or []:
        if not isinstance(candidate, dict):
            continue
        candidate_title = candidate.get("title") or candidate.get("name")
        normalized = normalize_title(candidate_title)
        if not normalized:
            continue
        score = SequenceMatcher(None, target, normalized).ratio()
        if score < 0.94:
            continue
        candidate_year = _year(candidate.get("release_date") or candidate.get("first_air_date"))
        if local_year and candidate_year and abs(local_year - candidate_year) > 1:
            continue
        matches.append((score, candidate_year, candidate))

    if not matches:
        return None
    def popularity(result):
        try:
            return float(result[2].get("popularity") or 0)
        except (TypeError, ValueError):
            return 0

    matches.sort(key=lambda result: (-result[0], -popularity(result)))
    best = matches[0]
    equally_plausible = [
        result
        for result in matches[1:]
        if best[0] - result[0] < 0.01
        and (not local_year or result[1] == best[1])
    ]
    if equally_plausible:
        return None
    if not local_year and best[1] and any(
        result[1] and result[1] != best[1] and best[0] - result[0] < 0.06
        for result in matches[1:]
    ):
        return None
    matched = dict(best[2])
    matched["_match_score"] = best[0]
    return matched


def genre_tags(candidate, content_type):
    genre_map = SERIES_GENRES if content_type == "series" else MOVIE_GENRES
    tags = []
    for genre_id in candidate.get("genre_ids") or []:
        aliases = SERIES_GENRE_ALIASES.get(genre_id, ()) if content_type == "series" else ()
        names = aliases or (genre_map.get(genre_id),)
        for tag in names:
            if tag and tag not in tags:
                tags.append(tag)
    return tags


def lookup(title, release_year, content_type, tmdb_get):
    """Search TMDB and return metadata only for an unambiguous title/year match."""
    kind = "series" if content_type == "series" else "movie"
    media = "tv" if kind == "series" else "movie"
    params = {"query": str(title or "")[:200], "include_adult": "false"}
    year = _year(release_year)
    if year:
        params["first_air_date_year" if kind == "series" else "year"] = year
    payload = tmdb_get(f"/search/{media}", params)
    candidate = match_candidate(title, release_year, payload.get("results"))
    if not candidate:
        return None

    tags = genre_tags(candidate, kind)
    release = candidate.get("first_air_date") if kind == "series" else candidate.get("release_date")
    poster_path = candidate.get("poster_path")
    return {
        "tmdb_id": str(candidate["id"]),
        "match_score": candidate["_match_score"],
        "release_year": _year(release),
        "tmdb_rating": candidate.get("vote_average"),
        "rating_votes": candidate.get("vote_count") or 0,
        "popularity": candidate.get("popularity") or 0,
        "overview": str(candidate.get("overview") or "")[:1000],
        "poster_url": (
            "https://image.tmdb.org/t/p/w500" + poster_path
            if isinstance(poster_path, str) and poster_path.startswith("/")
            else ""
        ),
        "genre_tags": tags,
    }
