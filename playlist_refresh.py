"""Scheduled, non-destructive refresh of explicitly configured M3U sources."""

import fcntl
import hashlib
import os
import time
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path
from urllib.parse import urlparse


INTERVAL_SECONDS = 24 * 60 * 60
MAX_PLAYLIST_BYTES = 16 * 1024 * 1024


def configured_sources(raw):
    sources = []
    for source in raw.split(","):
        source = source.strip()
        if not source or source in sources:
            continue
        parsed = urlparse(source)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Scheduled playlist sources must be HTTPS URLs without embedded credentials.")
        sources.append(source)
    return sources


def download_playlist(url):
    request = urllib.request.Request(url, headers={
        "User-Agent": "OvaraPlus-Catalog-Sync/1.0",
        "Accept": "audio/x-mpegurl, application/vnd.apple.mpegurl, text/plain",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read(MAX_PLAYLIST_BYTES + 1)
    if len(body) > MAX_PLAYLIST_BYTES:
        raise ValueError("Playlist exceeds the size limit.")
    return body.decode("utf-8-sig")


def refresh_due_sources(data_dir, sources, connect_db, parse_playlist, merge_playlist, now=None):
    """Run each due source at most once per day across workers sharing data_dir."""
    now = time.time() if now is None else now
    lock_path = Path(data_dir) / ".playlist-refresh.lock"
    results = []
    with open(lock_path, "a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return results
        for source in sources:
            source_id = hashlib.sha256(source.encode("utf-8")).hexdigest()
            key = "playlist_refresh:" + source_id
            with closing(connect_db()) as db:
                row = db.execute("SELECT value FROM sync_state WHERE key = ?", (key,)).fetchone()
                if row and now - float(row["value"]) < INTERVAL_SECONDS:
                    continue
            try:
                normalized, duplicates = parse_playlist(download_playlist(source))
                with closing(connect_db()) as db, db:
                    result = merge_playlist(db, normalized, duplicates)
                    db.execute(
                        "INSERT INTO sync_state(key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, str(now)),
                    )
                    db.execute("DELETE FROM sync_state WHERE key = ?", (key + ":error",))
                results.append((source_id, "ok", result))
            except (OSError, ValueError, UnicodeError, urllib.error.URLError) as error:
                with closing(connect_db()) as db, db:
                    for suffix, value in (("", str(now)), (":error", type(error).__name__)):
                        db.execute(
                            "INSERT INTO sync_state(key, value) VALUES (?, ?) "
                            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                            (key + suffix, value),
                        )
                results.append((source_id, "error", type(error).__name__))
    return results


def run_forever(data_dir, sources, connect_db, parse_playlist, merge_playlist):
    while True:
        try:
            for source_id, status, result in refresh_due_sources(
                data_dir, sources, connect_db, parse_playlist, merge_playlist
            ):
                print(f"[playlist-refresh] source={source_id[:12]} status={status} result={result}", flush=True)
        except Exception as error:
            print(f"[playlist-refresh] scheduler failure: {type(error).__name__}: {error}", flush=True)
        time.sleep(3600)
