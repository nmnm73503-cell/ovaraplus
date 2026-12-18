"""Resolve vidsrc.sh embeds into direct HLS playlists.

The vidsrc.sh player wraps its stream URLs in a ChaCha20 blob that only its
WASM decryptor can open, then gates the playlists behind short-lived JWT
segment tokens. This module replays that whole chain server-side so the app
can hand hls.js a same-origin proxied playlist with no ads and no sandbox.

Chain (proven end to end, ~4s):
  1. https://vidsrc.sh/vs_src.php?type=<t>&id=<tt>  -> {"src": embed url}
  2. embed page -> window.CFG.playerUrl
  3. player page -> window.CONFIG {api, apiToken}
  4. api.php?...&api_token=<CONFIG.apiToken> -> {data.stream_urls (b64 blob),
     vs.wasm_url}
  5. WASM decrypt(blob) -> newline separated /plp/<token> playlist URLs
  6. https://<pool-host>/generate.php?api_token=<CONFIG.apiToken> (Origin
     header required) -> JWT segment token
  7. GET <plp-url>?token=<jwt> with Origin and NO Referer -> master m3u8
"""

import base64
import json
import re
import time
import urllib.parse
import urllib.request

try:
    import wasmtime
except ImportError:  # pragma: no cover - container installs wasmtime
    wasmtime = None

UA = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
}
ORIGIN = "https://ovaraplus.com"
TIMEOUT = 25
CACHE_TTL = 240  # segment tokens and pool playlists live ~5 minutes

_RESOLVE_CACHE = {}
_RESOLVE_LOCK = None


def _lock():
    global _RESOLVE_LOCK
    if _RESOLVE_LOCK is None:
        import threading

        _RESOLVE_LOCK = threading.Lock()
    return _RESOLVE_LOCK


def _get(url, referer=None, extra=None, binary=False):
    headers = dict(UA)
    if referer:
        headers["Referer"] = referer
    if extra:
        headers.update(extra)
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        body = response.read(8 * 1024 * 1024)
        return body if binary else body.decode("utf-8", errors="replace")


def _json_dict(text):
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _wasm_decrypt(wasm_bytes, blob_b64):
    """Decrypt the stream_urls blob with the provider's WASM module.

    Exports ABI: alloc(len)->ptr, write blob at ptr, decrypt(ptr,len)->out
    length; plaintext starts at ptr+12 (first 12 bytes echo the nonce).
    """
    if wasmtime is None:
        raise RuntimeError("wasmtime is not installed; cannot decrypt vidsrc stream list.")
    engine = wasmtime.Engine()
    store = wasmtime.Store(engine)
    instance = wasmtime.Instance(store, wasmtime.Module(engine, wasm_bytes), [])
    exports = instance.exports(store)
    memory = exports["memory"]
    raw = base64.b64decode(blob_b64)
    pointer = exports["alloc"](store, len(raw))
    memory.write(store, raw, pointer)
    length = exports["decrypt"](store, pointer, len(raw))
    return memory.read(store, pointer + 12, pointer + 12 + length).decode("utf-8", errors="replace")


def resolve_vidsrc_stream(imdb_id, content_type, season=0, episode=0):
    """Return the master m3u8 URL plus the headers needed to fetch it.

    Raises ValueError with a short reason when any hop fails so the caller can
    fall through to the next server.
    """
    if not re.fullmatch(r"tt\d{5,}", str(imdb_id or "")):
        raise ValueError("vidsrc.sh needs an IMDb id.")
    kind = "series" if content_type == "series" else "movie"
    cache_key = (str(imdb_id), kind, int(season), int(episode))
    now = time.time()
    with _lock():
        cached = _RESOLVE_CACHE.get(cache_key)
        if cached and now - cached["ts"] < CACHE_TTL:
            return cached["value"]

    try:
        bootstrap = _json_dict(
            _get(
                f"https://vidsrc.sh/vs_src.php?type={kind}&id={imdb_id}",
                referer="https://vidsrc.sh/",
            )
        )
        embed = str(bootstrap.get("src") or "").strip()
        if not embed.startswith("http"):
            raise ValueError("vidsrc.sh did not return an embed url.")

        embed_page = _get(embed, referer="https://vidsrc.sh/")
        cfg_match = re.search(r"window\.CFG\s*=\s*(\{.*?\});", embed_page, re.S)
        cfg = _json_dict(cfg_match.group(1)) if cfg_match else {}
        player_url = urllib.parse.urljoin(embed, str(cfg.get("playerUrl") or ""))
        if not player_url.startswith("http"):
            raise ValueError("vidsrc.sh embed page had no player url.")

        player_page = _get(player_url, referer=embed)
        conf_match = re.search(r"window\.CONFIG\s*=\s*(\{.*?\});", player_page, re.S)
        config = _json_dict(conf_match.group(1)) if conf_match else {}
        api_url = str(config.get("api") or "")
        api_token = str(config.get("apiToken") or "")
        if not api_url or not api_token:
            raise ValueError("vidsrc.sh player page had no api config.")

        separator = "&" if "?" in api_url else "?"
        payload = _json_dict(
            _get(
                api_url + separator + "api_token=" + urllib.parse.quote(api_token),
                referer=player_url,
            )
        )
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        blob = str(data.get("stream_urls") or "")
        wasm_url = str((payload.get("vs") or {}).get("wasm_url") or "")
        if not blob or not wasm_url:
            raise ValueError("vidsrc.sh api returned no stream blob.")

        wasm_bytes = _get(wasm_url, referer=player_url, binary=True)
        playlist_urls = [
            line.strip()
            for line in _wasm_decrypt(wasm_bytes, blob).splitlines()
            if line.strip().startswith("http")
        ]
        if not playlist_urls:
            raise ValueError("vidsrc.sh decrypt produced no playlists.")

        pool_host = urllib.parse.urlparse(playlist_urls[0]).hostname or ""
        if not pool_host:
            raise ValueError("vidsrc.sh playlist host missing.")
        segment_token = _get(
            f"https://{pool_host}/generate.php?api_token=" + urllib.parse.quote(api_token),
            referer="https://vidsrc.sh/",
            extra={"Origin": ORIGIN},
        ).strip()
        if len(segment_token) < 40:
            raise ValueError("vidsrc.sh segment token rejected.")

        master_url = playlist_urls[0] + "?token=" + urllib.parse.quote(segment_token)
        # The pool host 403s when a Referer is present; Origin alone is accepted.
        headers = {"User-Agent": UA["User-Agent"], "Origin": ORIGIN}
        value = {"url": master_url, "headers": headers, "playlist_urls": playlist_urls}
        with _lock():
            _RESOLVE_CACHE[cache_key] = {"ts": now, "value": value}
        return value
    except ValueError:
        raise
    except Exception as error:
        raise ValueError(f"vidsrc.sh resolve failed: {error}") from error


def vidsrc_server(imdb_id, content_type, season=0, episode=0, register_hls_server=None):
    """Resolve and register the stream, returning a playback server dict.

    Returns None when the chain fails so callers can keep their next server.
    ``register_hls_server`` must be passed by the caller: app.py runs as
    ``__main__``, so importing it here would create a second module instance
    whose MEDIA_SOURCES dict is invisible to the request handler.
    """
    if register_hls_server is None:
        raise TypeError("vidsrc_server requires register_hls_server from the caller")

    try:
        resolved = resolve_vidsrc_stream(imdb_id, content_type, season, episode)
    except ValueError:
        return None
    return register_hls_server("Ovara Direct", resolved["url"], resolved["headers"])
