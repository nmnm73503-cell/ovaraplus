"""Import internet radio stations from public M3U playlists (e.g. on GitHub)."""
import hashlib
import json
import re

import catalog_sources


def _is_radio_group(group, title):
    group_l = str(group or "").casefold()
    title_l = str(title or "").casefold().strip()
    if re.search(r"\b(?:radio|fm\s*radio|am\s*radio|webradio|netradio)\b", group_l):
        return True
    if group_l.startswith("radio") or group_l in ("music radio", "talk radio", "news radio", "community radio"):
        return True
    if re.search(r"\b(?:radio|webradio)\b", title_l):
        return True
    if re.search(r"\b\d{2,3}\.\d\s*(?:fm|am)\b", title_l):
        return True
    if re.fullmatch(r"\d{2,4}\s*(?:fm|am)", title_l):
        return True
    if re.search(r"\b\d{2,3}\s*(?:fm|am)\b", title_l):
        return True
    return False


def radio_entries_from_iptv_parse(entries):
    """Split IPTV parser output: move radio-like rows into radio-shaped records."""
    live = []
    radio = []
    for entry in entries:
        group = entry.get("category") or ""
        title = entry.get("title") or ""
        if not _is_radio_group(group, title):
            live.append(entry)
            continue
        identity = entry.get("id") or entry.get("url") or title
        digest = hashlib.sha256(str(identity).encode("utf-8")).hexdigest()[:24]
        tag = str(group).replace("Radio", "").strip(" ·")[:50]
        category = ("Radio · " + tag) if tag else "Radio"
        servers = []
        for idx, server in enumerate(entry.get("servers") or [], start=1):
            if not isinstance(server, dict):
                continue
            url = server.get("source_url") or server.get("url")
            if not url:
                continue
            servers.append({"name": f"Server {idx}", "url": url, "headers": server.get("headers") or {}})
        if not servers:
            continue
        radio.append(
            (
                "radio-iptv-" + digest,
                str(title)[:200],
                category[:60],
                "Internet radio from a public M3U playlist.",
                json.dumps(servers[:10]),
                "live",
                entry.get("country") or "Unassigned",
                entry.get("poster_url") or "",
                1,
            )
        )
    return live, radio


def normalized_records_from_m3u_text(playlist_text, parse_iptv_org_playlist):
    if not playlist_text.lstrip("\ufeff \r\n").startswith("#EXTM3U"):
        raise ValueError("Not an M3U playlist.")
    inner, _dupes = parse_iptv_org_playlist(playlist_text)
    # parse returns tuples; convert to dict entries for classifier
    entries = []
    for row in inner:
        content_id, title, category, _desc, servers_json, _ctype, country, poster_url, _enabled = row
        try:
            servers = json.loads(servers_json or "[]")
        except json.JSONDecodeError:
            servers = []
        entries.append(
            {
                "id": content_id,
                "title": title,
                "category": category,
                "country": country,
                "poster_url": poster_url,
                "servers": servers,
            }
        )
    _live, radio_rows = radio_entries_from_iptv_parse(entries)
    return radio_rows


def collect_github_radio_m3u(fetch_text, parse_iptv_org_playlist):
    merged = []
    seen = set()
    for url in catalog_sources.radio_m3u_urls():
        try:
            text = fetch_text(url)
        except ValueError as error:
            print(f"[radio-m3u] skip {url}: {error}", flush=True)
            continue
        try:
            batch = normalized_records_from_m3u_text(text, parse_iptv_org_playlist)
        except ValueError as error:
            print(f"[radio-m3u] skip {url}: {error}", flush=True)
            continue
        for row in batch:
            if row[0] in seen:
                continue
            seen.add(row[0])
            merged.append(row)
    return merged