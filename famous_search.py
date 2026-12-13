"""Rank movie/series search by well-known catalogs (iTunes + TVMaze + OMDb)."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

UA = "OvaraPlus/1.0"


def _get(url, timeout=8):
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(2 * 1024 * 1024).decode("utf-8", errors="replace"))


def itunes_titles(query, kind):
    entity = "tvSeason" if kind == "series" else "movie"
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
        "term": query, "media": "movie" if kind != "series" else "tvShow",
        "entity": entity, "limit": 30,
    })
    try:
        payload = _get(url)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError):
        return []
    rows = []
    for item in payload.get("results") or []:
        title = str(item.get("trackName") or item.get("collectionName") or "").strip()
        if not title:
            continue
        rows.append({
            "title": title,
            "year": str(item.get("releaseDate") or "")[:4],
            "score": int(item.get("trackCount") or 0) + 80,
        })
    return rows


def tvmaze_titles(query):
    url = "https://api.tvmaze.com/search/shows?" + urllib.parse.urlencode({"q": query})
    try:
        payload = _get(url)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError):
        return []
    rows = []
    for entry in payload or []:
        show = (entry or {}).get("show") or {}
        title = str(show.get("name") or "").strip()
        if not title:
            continue
        score = int(float((entry or {}).get("score") or 0) * 100) + int(show.get("weight") or 0)
        rows.append({"title": title, "year": str((show.get("premiered") or ""))[:4], "score": score})
    return rows


def omdb_titles(query, kind):
    try:
        import omdb_browse
        payload = omdb_browse._get({"s": query, "type": "series" if kind == "series" else "movie"})
    except Exception:
        return []
    rows = []
    for item in payload.get("Search") or []:
        title = str(item.get("Title") or "").strip()
        if not title:
            continue
        rows.append({"title": title, "year": str(item.get("Year") or "")[:4], "score": 50})
    return rows


def famous_titles(query, kind="movie"):
    query = str(query or "").strip()
    if len(query) < 2:
        return []
    kind = "series" if kind == "series" else "movie"
    merged = {}
    sources = itunes_titles(query, kind)
    if kind == "series":
        sources = tvmaze_titles(query) + sources
    sources += omdb_titles(query, kind)
    for item in sources:
        key = item["title"].casefold()
        prev = merged.get(key)
        if not prev or item["score"] > prev["score"]:
            merged[key] = item
    ranked = sorted(merged.values(), key=lambda row: (-row["score"], row["title"]))
    return ranked[:30]


def fame_score(title, famous):
    hay = str(title or "").casefold()
    best = 0
    for index, item in enumerate(famous):
        needle = item["title"].casefold()
        if hay == needle:
            return 1000 - index
        if needle and needle in hay:
            best = max(best, 700 - index)
        if hay and hay in needle:
            best = max(best, 500 - index)
    return best
