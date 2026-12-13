"""Internet radio via Radio Browser API (ecosystem: https://github.com/topics/radio-api).

Public directory: https://api.radio-browser.info/ — no API key; User-Agent required.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_MIRRORS = (
    "https://de1.api.radio-browser.info/json",
    "https://de2.api.radio-browser.info/json",
    "https://fr1.api.radio-browser.info/json",
    "https://nl1.api.radio-browser.info/json",
)
USER_AGENT = os.environ.get("OVARA_RADIO_BROWSER_USER_AGENT", "OvaraPlus/1.0 (+https://github.com/ovaraplus/ovaraplus)")
TIMEOUT = int(os.environ.get("OVARA_RADIO_BROWSER_TIMEOUT", "90"))
PAGE_SIZE = min(int(os.environ.get("OVARA_RADIO_BROWSER_PAGE_SIZE", "1000")), 1000)
BATCH_LIMIT = int(os.environ.get("OVARA_RADIO_BROWSER_LIMIT", "0"))  # 0 = full directory
HIDE_BROKEN = os.environ.get("OVARA_RADIO_BROWSER_HIDE_BROKEN", "1") != "0"
ORDER = os.environ.get("OVARA_RADIO_BROWSER_ORDER", "votes")  # votes | clickcount | name | lastchangetime
TAG_FILTER = os.environ.get("OVARA_RADIO_BROWSER_TAGS", "").strip().lower()


def _api_roots():
    custom = os.environ.get("OVARA_RADIO_BROWSER_API", "").strip().rstrip("/")
    if custom:
        return (custom,)
    roots = []
    for mirror in DEFAULT_MIRRORS:
        if mirror not in roots:
            roots.append(mirror)
    extra = os.environ.get("OVARA_RADIO_BROWSER_MIRRORS", "").strip()
    if extra:
        for part in extra.split(","):
            root = part.strip().rstrip("/")
            if root and root not in roots:
                roots.append(root)
    return tuple(roots)


def _get(path, params):
    query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None and v != ""})
    suffix = path + ("?" + query if query else "")
    last_error = None
    for root in _api_roots():
        url = root + suffix
        request = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return json.loads(response.read(16 * 1024 * 1024).decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as error:
            body = error.read(2048).decode("utf-8", errors="replace")
            last_error = ValueError(f"Radio Browser HTTP {error.code}: {body[:300]}")
        except urllib.error.URLError as error:
            last_error = ValueError("Radio Browser unreachable: " + str(getattr(error, "reason", error)))
    if last_error:
        raise last_error
    raise ValueError("Radio Browser API is not configured.")


def _country_name(station):
    return str(station.get("country") or station.get("countrycode") or "").strip()[:80]


def _stream_url(station):
    for key in ("url_resolved", "url"):
        value = str(station.get(key) or "").strip()
        if value.startswith("http"):
            return value[:2048]
    return ""


def _poster(station):
    favicon = str(station.get("favicon") or "").strip()
    if favicon.startswith("http"):
        return favicon[:2048]
    return ""


def _description(station):
    parts = ["Internet radio via Radio Browser."]
    tags = str(station.get("tags") or "").strip()
    if tags:
        parts.append("Tags: " + tags[:400])
    codec = station.get("codec")
    bitrate = station.get("bitrate")
    if codec or bitrate:
        parts.append(f"Format: {codec or '?'} @ {bitrate or '?'} kbps")
    homepage = str(station.get("homepage") or "").strip()
    if homepage.startswith("http"):
        parts.append(homepage[:300])
    return " ".join(parts)[:1000]


def _tag_ok(station):
    if not TAG_FILTER:
        return True
    tags = str(station.get("tags") or "").casefold()
    return TAG_FILTER in tags


def collect_stations():
    """Page through the full Radio Browser station list (60k+ entries)."""
    merged = []
    seen = set()
    offset = 0
    empty_pages = 0
    while True:
        if BATCH_LIMIT > 0 and len(merged) >= BATCH_LIMIT:
            break
        page_limit = PAGE_SIZE
        if BATCH_LIMIT > 0:
            page_limit = min(page_limit, BATCH_LIMIT - len(merged))
        params = {
            "limit": page_limit,
            "offset": offset,
            "hidebroken": "true" if HIDE_BROKEN else "false",
            "order": ORDER,
            "reverse": "true",
        }
        batch = _get("/stations", params)
        if not isinstance(batch, list) or not batch:
            empty_pages += 1
            if empty_pages >= 2:
                break
            offset += page_limit
            continue
        empty_pages = 0
        added = 0
        for station in batch:
            if not isinstance(station, dict):
                continue
            if not _tag_ok(station):
                continue
            uuid = str(station.get("stationuuid") or "").strip()
            name = re.sub(r"\s+", " ", str(station.get("name") or "").strip())[:200]
            url = _stream_url(station)
            if not uuid or not name or not url:
                continue
            if uuid in seen:
                continue
            seen.add(uuid)
            merged.append(station)
            added += 1
            if BATCH_LIMIT > 0 and len(merged) >= BATCH_LIMIT:
                break
        if added == 0 and len(batch) < page_limit:
            break
        if len(batch) < page_limit:
            break
        offset += len(batch)
    return merged


def normalized_records():
    records = []
    skipped = 0
    for station in collect_stations():
        uuid = station["stationuuid"]
        title = re.sub(r"\s+", " ", str(station.get("name") or "").strip())[:200]
        url = _stream_url(station)
        if not url:
            skipped += 1
            continue
        content_id = "radio-" + uuid
        country = _country_name(station) or "Unassigned"
        tag = str(station.get("tags") or "").split(",")[0].strip()
        category = ("Radio · " + tag[:50]) if tag else "Radio"
        servers = json.dumps([{"name": "Server 1", "url": url}])
        records.append(
            (
                content_id,
                title,
                category[:60],
                _description(station),
                servers,
                "live",
                country,
                _poster(station),
                1,
            )
        )
    return records, skipped