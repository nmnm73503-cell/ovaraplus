"""MovieBox provider adapter for Ovara+.

Talks to a self-hosted Moviebox-API wrapper (github.com/faisaljs/Moviebox-API).
Harvests moviebox.ph, 123movies mirrors, and other hosts exposed by the wrapper.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

REFERER = os.environ.get("OVARA_MOVIEBOX_REFERER", "https://mzfi.me/").strip()
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TIMEOUT = int(os.environ.get("OVARA_MOVIEBOX_TIMEOUT", "45"))
MAX_SERVERS = 16
SWEEP = os.environ.get("OVARA_MOVIEBOX_SEARCH_SWEEP", "1") != "0"


def _int_env(name, default):
    raw = os.environ.get(name, "").strip()
    if raw in ("", "0", "none", "unlimited"):
        return 0
    try:
        return int(raw)
    except ValueError:
        return default


MAX_SWEEP_PAGES = _int_env("OVARA_MOVIEBOX_MAX_SWEEP_PAGES", 0)  # 0 = no page cap
COLLECT_LIMIT = _int_env("OVARA_MOVIEBOX_COLLECT_LIMIT", 0)  # 0 = no title cap
MIN_PAGE_ITEMS = int(os.environ.get("OVARA_MOVIEBOX_MIN_PAGE_ITEMS", "3"))

JUNK = re.compile(r"[\[\](){}]")
QUALITY = re.compile(
    r"\b(?:4k|uhd|fhd|hd|sd|480p|720p|1080p|2160p|cam|hdcam|webrip|web-dl|bluray|brrip|dvdrip|x264|x265|hevc)\b",
    re.I,
)
YEAR = re.compile(r"(?:^|[\[(.\s])((?:19|20)\d{2})(?:[\])}.\s]|$)")
SERIES_TITLE_RE = re.compile(
    r"(?i)\bS\d{1,2}\s*E\d{1,3}\b|\bseason\s*\d+\b|\bseries\s*\d+\b"
)
VOD_JUNK_TERMS = (
    "podcast",
    "audiobook",
    "webinar",
    "lecture",
    "ks1 ",
    "ks2 ",
    "ks3 ",
    " gcse ",
    " igcse ",
    "a-level",
    "revision guide",
    "phonics",
    "storytime",
    "bedtime stories",
    "asmr ",
    "tiktok",
    "youtube short",
    "music video only",
    "official music video",
    "official audio",
    "lyrics video",
    "lyric video",
    "full album",
    "nonstop music",
    "music playlist",
    "song playlist",
    "music mix",
    "music compilation",
    "compilation of music",
    "compilation of songs",
    "dance practice",
    "fan cam",
    "youtube video",
    "youtube videos",
    "music awards",
    "music factory -",
    "rap songs",
    "latest nigerian music",
    "quarter 3",
    "trailer only",
    "behind the scenes only",
)
VOD_JUNK_PATTERNS = (
    re.compile(r"\b(?:(?:official\s+)?music\s+video|official\s+video)\b", re.I),
    re.compile(r"\b(?:lyrics?|visuali[sz]er)\s+(?:video|official)\b", re.I),
    re.compile(r"\b(?:playlist|mixtape|full\s+album|nonstop\s+(?:music|songs?))\b", re.I),
    re.compile(r"\b(?:best\s+of|non[-\s]?stop)\b.*\b(?:compilation|mix|music|songs?|audio)\b", re.I),
    re.compile(r"\bdj\b.*\b(?:ft\.?|feat\.?|featuring)\b", re.I),
    re.compile(r"\b(?:reaction|recap|review)\s+video\b", re.I),
    re.compile(r"\b(?:episode|lesson)\s+\d+\s*[-:|]\s*(?:quarter|class|grade)\b", re.I),
)

DEFAULT_HOSTS = (
    "moviebox.ph,123moviesfree.club,movie-box.co,movieboxonline.net,"
    "movieboxhd.net,sflix.film,netnaija.film"
)
CATALOG_PATHS = (
    ("/movies", "movie"),
    ("/tv-series", "series"),
    ("/animation", "series"),
)
CATALOG_SORTS = ("RECOMMEND", "NEWEST", "HOT", "RATING")


def _api_bases():
    bases = []
    configured = os.environ.get("OVARA_MOVIEBOX_APIS", "")
    values = [value.strip() for value in configured.split(",")]
    values.extend(
        os.environ.get(key, "").strip()
        for key in ("OVARA_MOVIEBOX_API", "OVARA_123MOVIE_API")
    )
    for value in values:
        value = value.rstrip("/")
        if value and value not in bases:
            bases.append(value)
    return bases


def api_bases():
    """Return configured wrapper bases in priority order."""
    return _api_bases()


def _upstream_hosts():
    raw = os.environ.get("OVARA_MOVIEBOX_HOSTS", DEFAULT_HOSTS)
    hosts = [h.strip() for h in raw.split(",") if h.strip()]
    return hosts or ["moviebox.ph", "123moviesfree.club"]


def _provider_label(host):
    host = (host or "").lower()
    if "123movie" in host or host.startswith("123"):
        return "123Movies"
    return "MovieBox"


def _get(path, params=None, base=""):
    if not base:
        raise ValueError("OVARA_MOVIEBOX_API is not set.")
    url = base + path
    if params:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read(32 * 1024 * 1024).decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as error:
        body = error.read(4096).decode("utf-8", errors="replace")
        message = body
        try:
            payload = json.loads(body)
            if isinstance(payload, dict) and payload.get("detail"):
                message = json.dumps(payload["detail"])[:400]
        except json.JSONDecodeError:
            message = body[:400] or error.reason
        raise ValueError(f"MovieBox API HTTP {error.code}: {message}") from error
    except urllib.error.URLError as error:
        raise ValueError("MovieBox wrapper unreachable: " + str(getattr(error, "reason", error))) from error


def _items(payload):
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in ("items", "results", "data", "subjects"):
        if isinstance(payload.get(key), list):
            return payload[key]
    flat = []
    for section in payload.get("sections") or []:
        if isinstance(section, dict) and isinstance(section.get("items"), list):
            flat.extend(section["items"])
    return flat


def _clean_title(value):
    text = JUNK.sub(" ", str(value or ""))
    text = QUALITY.sub(" ", text)
    text = YEAR.sub(" ", text)
    return " ".join(text.split())[:200]


def _year(title):
    match = YEAR.search(str(title or ""))
    return match.group(1) if match else ""


def is_vod_junk_title(title):
    """Drop obvious non-film uploads without rejecting narrative musical films."""
    text = str(title or "").casefold().strip()
    if len(text) < 2:
        return True
    if any(term in text for term in VOD_JUNK_TERMS):
        return True
    if any(pattern.search(text) for pattern in VOD_JUNK_PATTERNS):
        return True
    if re.search(r"\bmusic\s+\d+\s*[-:|]\s*(?:quarter|term|unit)\b", text):
        return True
    if "podcast" in text or text.startswith("ep ") and "minute" in text:
        return True
    if SERIES_TITLE_RE.search(text) or re.search(r"\bseason\s+\d+\s+episode\s+\d+", text):
        if any(
            cue in text
            for cue in (
                "english",
                "math",
                "maths",
                "science",
                "history",
                "geography",
                "lesson",
                "classroom",
                "primary school",
                "nursery",
                "phonics",
            )
        ):
            return True
    return False


def is_vod_junk_item(item):
    """Reject explicit non-film types/tags before a source can default them to movies."""
    if not isinstance(item, dict):
        return is_vod_junk_title(item)
    title = item.get("name") or item.get("title") or ""
    if is_vod_junk_title(title):
        return True
    labels = " ".join(
        str(item.get(key) or "")
        for key in ("type", "content_type", "section", "badge", "genre", "category", "video_type")
    ).casefold()
    if re.search(r"\b(?:music\s*video|song|playlist|podcast|clip|shorts?|trailer|reaction)\b", labels):
        return True
    return False


def infer_vod_content_type(title, current=None):
    text = str(title or "")
    if SERIES_TITLE_RE.search(text) or re.search(r"(?i)\bseason\s+\d+\s+episode\b", text):
        return "series"
    if re.search(r"(?i)\bmini\s*series\b|limited\s+series", text):
        return "series"
    return current


def _type_of(item, forced_type=""):
    if forced_type:
        return forced_type
    title = str(item.get("name") or item.get("title") or "")
    if infer_vod_content_type(title) == "series":
        return "series"
    label = " ".join(
        str(item.get(key) or "") for key in ("type", "content_type", "section", "badge", "genre", "corner")
    ).lower()
    path = str(item.get("detailPath") or item.get("detail_path") or item.get("slug") or "").lower()
    if "/tv" in path or "tv-series" in path:
        return "series"
    if any(term in label for term in ("tv", "series", "season", "episode", "anime", "animation", "drama series")):
        return "series"
    return "movie"


def _category(item, content_type):
    raw = str(item.get("genre") or item.get("category") or "").strip()
    if raw:
        return raw[:60]
    return "Series" if content_type == "series" else "Movies"


def _poster(item):
    for key in ("poster_url", "poster", "cover", "image", "thumbnail"):
        value = item.get(key)
        if isinstance(value, dict):
            value = value.get("url") or value.get("src")
        if isinstance(value, str) and value.startswith("http"):
            return value[:2048]
    return ""


def _detail_slug(item):
    for key in ("slug", "detailPath", "detail_path"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:500]
    return ""


def _make_server(subject_id, base, host, item, year=""):
    return {
        "name": "Server 1",
        "provider": "moviebox",
        "ref": str(subject_id),
        "api_base": base,
        "host": host,
        "detail": _detail_slug(item),
        "year": year,
        "se": 0,
        "ep": 0,
    }


def _search_terms():
    terms = list("abcdefghijklmnopqrstuvwxyz0123456789")
    terms.extend(
        [
            "the", "love", "star", "man", "girl", "boy", "war", "dark", "night", "dead",
            "king", "life", "world", "blood", "fire", "house", "city", "angel", "dragon",
            "anime", "marvel", "batman", "horror", "comedy", "action", "drama", "korean",
        ]
    )
    for a in "etaoinshrdlucmbwfgpvky":
        for b in "aeiou":
            terms.append(a + b)
    deep = os.environ.get("OVARA_MOVIEBOX_DEEP_SWEEP", "0").strip() not in ("0", "false", "off")
    if deep:
        consonants = "bcdfghjklmnpqrstvwxyz"
        vowels = "aeiou"
        for c1 in consonants[:12]:
            for v in vowels:
                for c2 in consonants[:10]:
                    terms.append(c1 + v + c2)
    seen = set()
    ordered = []
    for term in terms:
        key = term.casefold()
        if key not in seen:
            seen.add(key)
            ordered.append(term)
    return ordered


def collect_series_subject_ids(max_pages=0):
    """Subject IDs listed on upstream /tv-series and /animation catalogs."""
    bases = _api_bases()
    if not bases:
        return set()
    hosts = _upstream_hosts()
    ids = set()
    paths = ("/tv-series", "/animation")
    for base in bases:
        for host in hosts:
            for path in paths:
                page = 1
                empty_streak = 0
                while True:
                    if max_pages > 0 and page > max_pages:
                        break
                    try:
                        payload = _get(path, {"page": page, "host": host}, base=base)
                    except ValueError:
                        break
                    found = _items(payload)
                    before = len(ids)
                    for item in found:
                        if not isinstance(item, dict):
                            continue
                        sid = str(item.get("subject_id") or item.get("subjectId") or item.get("id") or "").strip()
                        if sid:
                            ids.add(sid)
                    if len(found) < MIN_PAGE_ITEMS or len(ids) == before:
                        empty_streak += 1
                        if empty_streak >= 2:
                            break
                    else:
                        empty_streak = 0
                    page += 1
    return ids


def collect(limit=None, on_batch=None, batch_size=250):
    """Harvest titles from every Moviebox-API route we can reach."""
    if limit is None:
        limit = COLLECT_LIMIT
    unlimited = limit <= 0
    bases = _api_bases()
    if not bases:
        return []
    hosts = _upstream_hosts()
    merged = {}
    pending = []
    pending_ids = set()

    def queue_pending(record):
        marker = id(record)
        if marker not in pending_ids:
            pending.append(record)
            pending_ids.add(marker)

    def flush_pending():
        if not on_batch or not pending:
            pending.clear()
            pending_ids.clear()
            return
        on_batch(pending)
        pending.clear()
        pending_ids.clear()

    def at_capacity():
        return not unlimited and len(merged) >= limit

    def absorb(items, forced_type="", base="", host=""):
        host = host or "moviebox.ph"
        for item in items:
            if at_capacity():
                flush_pending()
                return
            if not isinstance(item, dict):
                continue
            sid = str(item.get("subject_id") or item.get("subjectId") or item.get("id") or "").strip()
            raw_title = item.get("name") or item.get("title")
            if not sid or not raw_title:
                continue
            if is_vod_junk_item(item):
                continue
            content_type = _type_of(item, forced_type)
            year = str(item.get("year") or "")[:4] or _year(raw_title)
            server = _make_server(sid, base, host, item, year)
            title = _clean_title(raw_title)
            title_key = re.sub(r"[^\w]+", " ", title.casefold(), flags=re.UNICODE)
            title_key = " ".join(title_key.split())
            identity = (content_type, title_key, year)
            if identity in merged:
                record = merged[identity]
                current = record["servers"]
                seen = {(s.get("api_base"), s.get("host"), s.get("ref")) for s in current}
                key = (server.get("api_base"), server.get("host"), server.get("ref"))
                if key not in seen and len(current) < MAX_SERVERS:
                    current.append(server)
                    queue_pending(record)
                if not record.get("poster_url"):
                    record["poster_url"] = _poster(item)
                if not record.get("description"):
                    record["description"] = str(item.get("description") or item.get("overview") or "")[:1000]
                continue
            merged[identity] = {
                "title": title,
                "year": year,
                "content_type": content_type,
                "category": _category(item, content_type),
                "description": str(item.get("description") or item.get("overview") or "Synced from MovieBox.")[:1000],
                "country": str(item.get("country") or item.get("country_name") or "")[:80],
                "poster_url": _poster(item),
                "servers": [server],
            }
            queue_pending(merged[identity])
            if len(pending) >= batch_size:
                flush_pending()

    def paginate_catalog(path, forced_type, base, host):
        for sort in CATALOG_SORTS:
            if at_capacity():
                break
            page = 1
            empty_streak = 0
            while True:
                if MAX_SWEEP_PAGES > 0 and page > MAX_SWEEP_PAGES:
                    break
                if at_capacity():
                    break
                params = {"page": page, "host": host}
                if sort != "RECOMMEND":
                    params["sort"] = sort
                try:
                    payload = _get(path, params, base=base)
                except ValueError:
                    break
                found = _items(payload)
                before = len(merged)
                absorb(found, forced_type, base, host)
                if len(found) < MIN_PAGE_ITEMS or len(merged) == before:
                    empty_streak += 1
                    if empty_streak >= 2:
                        break
                else:
                    empty_streak = 0
                page += 1

    def paginate_browse(section_name, base, host):
        page = 1
        empty_streak = 0
        while True:
            if MAX_SWEEP_PAGES > 0 and page > MAX_SWEEP_PAGES:
                break
            if at_capacity():
                break
            try:
                payload = _get(
                    "/browse/" + urllib.parse.quote(str(section_name)),
                    {"page": page, "host": host},
                    base=base,
                )
            except ValueError:
                break
            found = _items(payload)
            before = len(merged)
            absorb(found, "", base, host)
            if len(found) < MIN_PAGE_ITEMS or len(merged) == before:
                empty_streak += 1
                if empty_streak >= 2:
                    break
            else:
                empty_streak = 0
            page += 1

    for base in bases:
        base_hosts = hosts[:]
        default_host = os.environ.get("MOVIEBOX_HOST", "").strip()
        if len(bases) > 1 and base == os.environ.get("OVARA_123MOVIE_API", "").strip().rstrip("/"):
            if "123moviesfree.club" not in base_hosts:
                base_hosts = ["123moviesfree.club"] + base_hosts
        for host in base_hosts:
            if at_capacity():
                break
            try:
                absorb(_items(_get("/home/all", {"host": host}, base=base)), "", base, host)
            except ValueError:
                pass

            for path, forced in CATALOG_PATHS:
                if at_capacity():
                    break
                paginate_catalog(path, forced, base, host)

            try:
                home = _get("/home", {"host": host}, base=base)
                for section in home.get("sections") or []:
                    if isinstance(section, dict):
                        absorb(section.get("items") or [], "", base, host)
            except ValueError:
                pass

            try:
                sections = _get("/sections", {"host": host}, base=base)
                names = [
                    s if isinstance(s, str) else (s.get("section") or s.get("name") or "")
                    for s in _items(sections)
                ]
                if not names and isinstance(sections, dict):
                    names = [r.get("section") or "" for r in sections.get("sections") or []]
                for name in [n for n in names if n]:
                    if at_capacity():
                        break
                    paginate_browse(name, base, host)
            except ValueError:
                pass

            if SWEEP:
                for term in _search_terms():
                    if at_capacity():
                        break
                    page = 1
                    empty_streak = 0
                    while True:
                        if MAX_SWEEP_PAGES > 0 and page > MAX_SWEEP_PAGES:
                            break
                        if at_capacity():
                            break
                        try:
                            payload = _get("/search", {"q": term, "page": page, "host": host}, base=base)
                        except ValueError:
                            break
                        found = _items(payload)
                        before = len(merged)
                        absorb(found, "", base, host)
                        if len(found) < MIN_PAGE_ITEMS or len(merged) == before:
                            empty_streak += 1
                            if empty_streak >= 2:
                                break
                        else:
                            empty_streak = 0
                        page += 1

    flush_pending()
    return list(merged.values())


def _rank(item):
    digits = re.sub(r"\D", "", str((item or {}).get("resolution") or ""))
    return int(digits) if digits else 0


def _slug_from_catalog_item(item):
    slug = _detail_slug(item)
    if slug:
        return slug
    sid = str(item.get("subject_id") or item.get("subjectId") or item.get("id") or "").strip()
    return sid


def lookup_detail_path(subject_id, base, host=None, title=None):
    subject_id = str(subject_id or "").strip()
    if not subject_id or not base:
        return ""
    host = (host or "moviebox.ph").strip() or "moviebox.ph"
    title = str(title or "").strip()

    def scan_items(items):
        for item in items:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("subject_id") or item.get("subjectId") or item.get("id") or "").strip()
            if sid == subject_id:
                slug = _slug_from_catalog_item(item)
                if slug and slug != subject_id:
                    return slug
                if slug:
                    return slug
        return ""

    for path in ("/home/all", "/movies", "/tv-series"):
        try:
            payload = _get(path, {"page": 1, "host": host}, base=base)
            hit = scan_items(_items(payload))
            if hit:
                return hit
        except ValueError:
            continue

    queries = []
    if title:
        queries.append(title)
        short = _clean_title(title)
        if short and short.casefold() != title.casefold():
            queries.append(short)
    queries.append(subject_id)

    seen_q = set()
    for query in queries:
        key = query.casefold()
        if not query or key in seen_q:
            continue
        seen_q.add(key)
        try:
            payload = _get("/search", {"q": query, "page": 1, "host": host}, base=base)
        except ValueError:
            continue
        hit = scan_items(_items(payload))
        if hit:
            return hit
        if title and len(_items(payload)) == 1:
            only = _items(payload)[0]
            if isinstance(only, dict):
                slug = _slug_from_catalog_item(only)
                if slug:
                    return slug
    return ""


def resolve(subject_id, se=0, ep=0, api_base=None, detail=None, host=None, title=None,
            strict_episode=False):
    bases = _api_bases()
    if not bases:
        raise ValueError("OVARA_MOVIEBOX_API is not set.")
    if api_base and api_base in bases:
        ordered = [api_base] + [b for b in bases if b != api_base]
    else:
        ordered = bases
    detail_path = str(detail or "").strip()
    if not detail_path:
        for base in ordered:
            detail_path = lookup_detail_path(
                subject_id,
                base,
                host=host,
                title=title,
            )
            if detail_path:
                break
    if not detail_path:
        raise ValueError(
            "Could not resolve detail_path for this MovieBox title. "
            "Run Studio → Sync MovieBox, then try again."
        )
    params = {
        "se": max(int(se or 0), 1),
        "ep": max(int(ep or 0), 1),
        "detail_path": detail_path,
    }
    errors = []
    payload = None
    for base in ordered:
        try:
            payload = _get("/api/stream/" + urllib.parse.quote(str(subject_id)), params, base=base)
            break
        except ValueError as error:
            errors.append(str(error))
    if payload is None:
        raise ValueError(errors[-1] if errors else "MovieBox wrapper unreachable.")
    if strict_episode:
        try:
            resolved_se = int(payload["se"])
            resolved_ep = int(payload["ep"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("MovieBox did not confirm the requested episode.") from None
        if payload.get("fell_back_to_movie") or (resolved_se, resolved_ep) != (params["se"], params["ep"]):
            raise ValueError("MovieBox returned a different episode than requested.")
    servers = []

    def add(value):
        if len(servers) >= MAX_SERVERS:
            return
        url = str((value.get("url") if isinstance(value, dict) else value) or "").strip()
        if not url.startswith("http"):
            return
        servers.append({
            "name": "Server " + str(len(servers) + 1),
            "source_url": url,
            "headers": {"Referer": REFERER, "User-Agent": UA},
        })

    for bucket in ("hls", "dash"):
        for entry in payload.get(bucket) or []:
            add(entry)
    for entry in sorted(payload.get("sources") or [], key=_rank, reverse=True):
        add(entry)
    return servers, detail_path


def _title_score(want, candidate):
    want = str(want or "").casefold().strip()
    cand = _clean_title(candidate).casefold()
    if not want or not cand:
        return 0
    if want == cand:
        return 100
    if want in cand or cand in want:
        return 70
    want_tokens = set(want.split())
    cand_tokens = set(cand.split())
    if not want_tokens:
        return 0
    overlap = len(want_tokens & cand_tokens) / len(want_tokens)
    return int(overlap * 60)


def find_moviebox_subject(title, year=""):
    bases = _api_bases()
    if not bases:
        return None
    title = str(title or "").strip()
    if not title:
        return None
    hosts = _upstream_hosts()
    queries = [title, _clean_title(title)]
    if year:
        queries.append(f"{title} {year}")
    seen_q = set()
    best = None
    best_score = 0
    for base in bases:
        for host in hosts:
            for query in queries:
                key = query.casefold()
                if not query or key in seen_q:
                    continue
                seen_q.add(key)
                try:
                    payload = _get("/search", {"q": query, "page": 1, "host": host}, base=base)
                except ValueError:
                    continue
                for item in _items(payload):
                    if not isinstance(item, dict):
                        continue
                    sid = str(item.get("subject_id") or item.get("subjectId") or item.get("id") or "").strip()
                    name = item.get("name") or item.get("title")
                    if not sid or not name:
                        continue
                    score = _title_score(title, name)
                    if year and year in str(item.get("year") or "") + str(name):
                        score += 5
                    if score > best_score:
                        best_score = score
                        best = {
                            "subject_id": sid,
                            "title": str(name),
                            "base": base,
                            "host": host,
                            "item": item,
                        }
    if best and best_score >= 45:
        return best
    return None


def resolve_via_moviebox_search(title, year=""):
    match = find_moviebox_subject(title, year=year)
    if not match:
        raise ValueError("No MovieBox stream was found for this title.")
    item = match["item"]
    slug = _detail_slug(item)
    servers, _detail = resolve(
        match["subject_id"],
        api_base=match["base"],
        detail=slug,
        host=match["host"],
        title=match["title"],
    )
    if not servers:
        raise ValueError("No MovieBox stream was found for this title.")
    def url_rank(server):
        url = str(server.get("source_url") or "")
        if "/convert-h264/" in url or "/resource/" in url:
            return 0
        if "tran-audio" in url or "/extto/" in url:
            return 2
        return 1
    servers.sort(key=url_rank)
    return servers


def resolve_archive(ref):
    identifier = str(ref or "").strip()
    if not identifier:
        raise ValueError("Archive identifier is missing.")
    url = f"https://archive.org/metadata/{urllib.parse.quote(identifier)}"
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            payload = json.loads(response.read(8 * 1024 * 1024).decode("utf-8", errors="replace"))
    except urllib.error.URLError as error:
        raise ValueError("Could not reach Internet Archive.") from error
    files = payload.get("files") or []
    ranked = []
    for entry in files:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "")
        lower = name.lower()
        if not lower.endswith((".mp4", ".m4v", ".webm", ".ogv", ".mkv")):
            continue
        if "sample" in lower or "trailer" in lower:
            continue
        size = int(entry.get("size") or 0)
        ranked.append((size, name))
    if not ranked:
        raise ValueError("No playable video file on Internet Archive for this title.")
    ranked.sort(reverse=True)
    servers = []
    for index, (_size, filename) in enumerate(ranked[:5], start=1):
        source = f"https://archive.org/download/{urllib.parse.quote(identifier)}/{urllib.parse.quote(filename)}"
        servers.append({
            "name": f"Archive {index}",
            "source_url": source,
            "headers": {"Referer": "https://archive.org/", "User-Agent": UA},
        })
    return servers


def resolve_catalog_server(server, fallback_title=""):
    if not isinstance(server, dict):
        raise ValueError("Invalid server entry.")
    provider = str(server.get("provider") or "").lower()
    if provider == "moviebox" and server.get("ref"):
        servers, _detail = resolve(
            server["ref"],
            server.get("se", 0),
            server.get("ep", 0),
            api_base=server.get("api_base"),
            detail=server.get("detail"),
            host=server.get("host"),
            title=fallback_title or server.get("title"),
        )
        return servers
    if provider == "archive":
        return resolve_archive(server.get("ref"))
    if provider == "embed":
        ref = str(server.get("ref") or "").strip()
        host = str(server.get("host") or "").strip()
        if not ref or not host:
            raise ValueError("Embed server is missing its id or host.")
        try:
            season = int(server.get("se") or 0)
            episode = int(server.get("ep") or 0)
        except (TypeError, ValueError):
            season = episode = 0
        kind = "series" if season or episode else "movie"
        url = str(server.get("url") or "").strip()
        if not url:
            from vod_catalog import embed_url
            url = embed_url(host, ref, kind, season, episode)
        return [{"name": server.get("name") or "Embed", "url": url}]
    if provider == "omdb":
        title = str(server.get("title") or fallback_title or "").strip()
        year = str(server.get("year") or "")[:4]
        return resolve_via_moviebox_search(title, year=year)
    title = str(server.get("title") or fallback_title or "").strip()
    year = str(server.get("year") or "")[:4]
    if provider in ("tmdb", "tvmaze", "imdb", "streamx", ""):
        return resolve_via_moviebox_search(title, year=year)
    raise ValueError(f"Unsupported provider: {provider or 'unknown'}")