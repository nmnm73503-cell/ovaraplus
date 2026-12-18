import calendar
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import socket
import smtplib
import subprocess
import threading
import base64
import binascii
import select
import signal
import tempfile
import sys
import time
import traceback
from contextlib import closing
import urllib.error
import urllib.request
import html as html_module
import ssl
import ipaddress
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone, timedelta
from email.message import EmailMessage
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse, urljoin, quote
import urllib.parse
import catalog_sources
import catalog_metadata
import country_data
import m3u_radio
import providors as providers
import vod_bulk
import vod_catalog
import recommendations as movie_recommendations
import omdb_browse
import pricing
import playback_sessions
import i18n as ui_i18n
import famous_search
import vidsrc_sh  # kept: tests and future direct-server fallback reference it
import radio_browser
import playlist_refresh


ROOT = Path(__file__).resolve().parent


def _agent_debug_log(*_args, **_kwargs):
    return


DATA_DIR = Path(os.environ.get("OVARA_DATA_DIR", str(ROOT)))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DATABASE = DATA_DIR / "ovara.sqlite3"
# Some radio CDNs (zeno.fm / surfernetwork) answer 401 to a bare "Mozilla/5.0"
# but 302 to a full browser UA, so always send a complete one.
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
SESSIONS = {}
VOD_METADATA_SYNC_LOCK = threading.Lock()
VOD_CATALOG_SYNC_LOCK = threading.Lock()
LIVE_SYNC_LOCK = threading.Lock()
LIVE_PROBE_LOCK = threading.Lock()
MEDIA_SOURCES = {}
ARTWORK_CACHE = DATA_DIR / ".cache" / "artwork"
ARTWORK_CACHE.mkdir(parents=True, exist_ok=True)


def _load_dotenv():
    for env_path in (ROOT / "NP.env", ROOT / ".env"):
        if not env_path.is_file():
            continue
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("'").strip('"')
            if key and key not in os.environ:
                os.environ[key] = value


_load_dotenv()
SESSION_SECONDS = 8 * 60 * 60
REMEMBER_SESSION_SECONDS = 30 * 24 * 60 * 60
# NOWPayments card rail. Non-custodial: the customer pays by card on the hosted
# invoice and NOWPayments settles BTC straight to our own wallet.
NOWPAYMENTS_API_KEY = os.environ.get("NOWPAYMENTS_API_KEY", "").strip()
NOWPAYMENTS_API_URL = os.environ.get("NOWPAYMENTS_API_URL", "https://api.nowpayments.io/v1").strip().rstrip("/")
NOWPAYMENTS_IPN_SECRET = os.environ.get("NOWPAYMENTS_IPN_SECRET", "").strip()
# Card invoices are priced in USD; TZS is not on the card on-ramp's fiat list.
NOWPAYMENTS_INVOICE_CURRENCY = os.environ.get("NOWPAYMENTS_INVOICE_CURRENCY", "USD").strip().upper()
# Payout target. With these set the invoice settles straight to our own wallet
# instead of sitting in a NOWPayments balance, so there is nothing to withdraw.
NOWPAYMENTS_PAYOUT_ADDRESS = os.environ.get("NOWPAYMENTS_PAYOUT_ADDRESS", "").strip()
NOWPAYMENTS_PAYOUT_CURRENCY = os.environ.get("NOWPAYMENTS_PAYOUT_CURRENCY", "btc").strip().lower()
# PayGate.to card rail. No signup, no KYB, no API key: we hand it a self-custodial
# USDC (Polygon) address per order and it forwards the money there. BTC needs a
# second hop, so card money lands as USDC and is swapped out of band.
PAYGATE_API_URL = os.environ.get("OVARA_PAYGATE_API_URL", "").strip().rstrip("/")
# Hosted checkout page. Must be our own domain proxied to the PayGate endpoint.
PAYGATE_CHECKOUT_DOMAIN = os.environ.get("OVARA_PAYGATE_CHECKOUT_DOMAIN", "").strip().strip("/")
# Self-custodial Polygon address that receives the USDC payout.
PAYGATE_PAYOUT_ADDRESS = os.environ.get("OVARA_PAYGATE_PAYOUT_ADDRESS", "").strip()
# Public callback URL without a query string; the order id is appended per order.
PAYGATE_CALLBACK_BASE = os.environ.get("OVARA_PAYGATE_CALLBACK_BASE", "").strip()
# PayGate signs every callback with a service-wide RSA key. Pinned, not fetched.
# Env files cannot hold newlines, so `\n` escapes are expanded here.
PAYGATE_CALLBACK_PUBLIC_KEY = (
    os.environ.get("OVARA_PAYGATE_CALLBACK_PUBLIC_KEY", "").strip().replace("\\n", "\n")
)
# Card invoices are priced in USD; the provider list has no TZS.
PAYGATE_INVOICE_CURRENCY = os.environ.get("OVARA_PAYGATE_INVOICE_CURRENCY", "USD").strip().upper()
# PayGate's edge answers 403 to the default Python-urllib agent, so send a real one.
PAYGATE_USER_AGENT = "OvaraPlus/1.0 (+https://ovaraplus.com)"
SMTP_USER = os.environ.get("OVARA_SMTP_USER", "").strip()
SMTP_PASSWORD = os.environ.get("OVARA_SMTP_PASSWORD", "").strip()
# Defaults point at the hosted support mailbox so no Google account is involved.
SMTP_HOST = os.environ.get("OVARA_SMTP_HOST", "mail.privateemail.com").strip()
SMTP_PORT = int(os.environ.get("OVARA_SMTP_PORT", "465") or 465)
# "ssl" (465), "starttls" (587) or "plain" (self-hosted relay on localhost).
SMTP_SECURITY = os.environ.get("OVARA_SMTP_SECURITY", "ssl").strip().lower()
SMTP_FROM = os.environ.get("OVARA_SMTP_FROM", "").strip()
PUBLIC_URL = os.environ.get("OVARA_PUBLIC_URL", "").strip().rstrip("/")
# Public support address. Shown to users and used as Reply-To so replies reach
# a real mailbox instead of the no-reply sender.
SUPPORT_EMAIL = os.environ.get("OVARA_SUPPORT_EMAIL", "support@ovaraplus.com").strip()

# Self-hosted BTCPay Server. Crypto-only rail: no custodian, no KYC.
BTCPAY_URL = os.environ.get("OVARA_BTCPAY_URL", "").strip().rstrip("/")
BTCPAY_STORE_ID = os.environ.get("OVARA_BTCPAY_STORE_ID", "").strip()
BTCPAY_API_KEY = os.environ.get("OVARA_BTCPAY_API_KEY", "").strip()
BTCPAY_WEBHOOK_SECRET = os.environ.get("OVARA_BTCPAY_WEBHOOK_SECRET", "").strip()
# BTCPay settles in the store currency; orders are priced in TZS, so the
# invoice is created in TZS and BTCPay quotes the BTC/XMR amount itself.
BTCPAY_INVOICE_CURRENCY = os.environ.get("OVARA_BTCPAY_INVOICE_CURRENCY", "TZS").strip().upper()
# Comma-separated rails offered at checkout. PayGate is card, BTCPay is crypto.
PAYMENT_RAILS = [
    rail.strip().lower()
    for rail in os.environ.get("OVARA_PAYMENT_RAILS", "btcpay,paygate").split(",")
    if rail.strip()
]
PLANS = pricing.SUBSCRIPTION_PLANS
ALLOWED_EMBED_HOSTS = {
    host.strip().lower()
    for host in os.environ.get(
        "OVARA_EMBED_HOSTS", "player.example.com,vidsrc.to,vidsrc.sh,vidfast.vc,www.2embed.cc,vidlink.pro"
    ).split(",")
    if host.strip()
}
# Strict CSP. Everything the page needs is same-origin: fonts, hls.js, hero,
# posters (proxied through /api/artwork) and the API. The only exceptions are
# blob: for the MSE object URL and hls.js's worker, and the embed iframes.
# 'unsafe-inline' is absent on purpose — there is no inline script or style.
CSP_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "font-src 'self'",
    "img-src 'self' data:",
    "media-src 'self' blob:",
    "worker-src 'self' blob:",
    "connect-src 'self'",
    "frame-src 'self' https:",
    "form-action 'self'",
    "base-uri 'self'",
    "object-src 'none'",
    "frame-ancestors 'none'",
])
# Access-log IP trail. Off means the log keeps the request line but not the
# visitor address; the DB still records it per device.
LOG_CLIENT_IP = os.environ.get("OVARA_LOG_CLIENT_IP", "1").strip() not in ("0", "false", "no")
FGCODE_CODE = os.environ.get("FGCODE_CODE", "202122").strip()
FGCODE_API_URL = os.environ.get(
    "FGCODE_API_URL",
    "https://fgcode.store/link/api.php/get?code=" + FGCODE_CODE,
).strip()
FGCODE_API_KEY = os.environ.get("FGCODE_API_KEY", "").strip()
DRAMA_SETTINGS_URL = os.environ.get(
    "DRAMA_SETTINGS_URL",
    "https://main.fastconnections.online/api/live/livedrama/v13.0.0/gs",
).strip()
DRAMA_LIVE_URL = os.environ.get("DRAMA_LIVE_URL", "https://li0.highperformanceconnect.shop/api/live/livedrama/v13.0.0/").strip()
DRAMA_REDIRECT_URL = os.environ.get("DRAMA_REDIRECT_URL", "https://re0.highperformanceconnect.shop/redirect/glbr").strip()
DRAMA_AES_KEY = os.environ.get("DRAMA_AES_KEY", "").strip()
DRAMA_CODE = os.environ.get("DRAMA_CODE", "202122").strip()
DRAMA_MODE = os.environ.get("DRAMA_MODE", "0") == "1"
IPTV_ORG_PLAYLIST_URL = catalog_sources.primary_iptv_url()
MOVIEBOX_SYNC = bool(
    providers.api_bases()
)
MOVIEBOX_SYNC_ON_START = os.environ.get("OVARA_MOVIEBOX_SYNC_ON_START", "1").strip() != "0"
RADIO_BROWSER_SYNC_ON_START = os.environ.get("OVARA_RADIO_BROWSER_SYNC_ON_START", "0").strip() != "0"
RADIO_BROWSER_SYNC_ON_DEPLOY = os.environ.get("OVARA_RADIO_BROWSER_SYNC_ON_DEPLOY", "1").strip() != "0"
VOD_BULK_SYNC_ON_DEPLOY = os.environ.get("OVARA_VOD_BULK_SYNC_ON_DEPLOY", "0").strip() not in ("0", "false", "off")
VOD_BULK_SYNC_ON_START = os.environ.get("OVARA_VOD_BULK_SYNC_ON_START", "0").strip() not in ("0", "false", "off")
VOD_CATALOG_SYNC_ON_START = os.environ.get("OVARA_VOD_CATALOG_SYNC_ON_START", "1").strip() not in ("0", "false", "off")
VOD_CATALOG_REFRESH_MINUTES = int(os.environ.get("OVARA_VOD_CATALOG_REFRESH_MINUTES", "180"))
VOD_PAGINATION_THRESHOLD = int(os.environ.get("OVARA_VOD_PAGINATION_THRESHOLD", "500"))
TRANSCODE_QUALITY_HEIGHTS = (1080, 720, 480, 360)
AUTO_SYNC_ON_DEPLOY = os.environ.get("OVARA_AUTO_SYNC_ON_DEPLOY", "1").strip() != "0"
LIVE_SYNC_ON_START = os.environ.get("OVARA_LIVE_SYNC_ON_START", "1").strip() != "0"
LIVE_SYNC_REFRESH_MINUTES = int(os.environ.get("OVARA_LIVE_SYNC_REFRESH_MINUTES", "360"))
LIVE_PROBE_ON_START = os.environ.get("OVARA_LIVE_PROBE_ON_START", "1").strip() != "0"
LIVE_PROBE_INTERVAL_MINUTES = int(os.environ.get("OVARA_LIVE_PROBE_INTERVAL_MINUTES", "180"))
LIVE_PROBE_BATCH = int(os.environ.get("OVARA_LIVE_PROBE_BATCH", "400"))
LIVE_PROBE_WORKERS = int(os.environ.get("OVARA_LIVE_PROBE_WORKERS", "24"))
LIVE_PROBE_TIMEOUT = int(os.environ.get("OVARA_LIVE_PROBE_TIMEOUT", "12"))
LIVE_PROBE_STALE_SECONDS = int(os.environ.get("OVARA_LIVE_PROBE_STALE_SECONDS", "86400"))
LIVE_PROBE_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
LIVE_PROBE_SSL = ssl.create_default_context()
LIVE_PROBE_SSL.check_hostname = False
LIVE_PROBE_SSL.verify_mode = ssl.CERT_NONE
DEMO_MODE = os.environ.get("OVARA_DEMO_MODE", "1").strip() != "0"
DEPLOY_MANIFEST_PATH = os.environ.get("OVARA_DEPLOY_MANIFEST_PATH", "catalog/deploy-manifest.json").strip()
DEPLOY_SYNC_SECRET = os.environ.get("OVARA_DEPLOY_SYNC_SECRET", "").strip()
ALLOWED_WEB_ORIGINS = {
    origin.strip().rstrip("/")
    for origin in os.environ.get("OVARA_WEB_ORIGINS", "").split(",")
    if origin.strip()
}
ALLOWED_WEB_ORIGIN_SUFFIXES = tuple(
    suffix.strip().lower()
    for suffix in os.environ.get("OVARA_WEB_ORIGIN_SUFFIXES", ".vercel.app,.onrender.com").split(",")
    if suffix.strip()
)
CONTENT_TYPES = {"live", "movie", "series"}
SEARCH_RESULT_LIMIT = 60
COUNTRY_NAMES = {**country_data.ISO_COUNTRY_NAMES}
MOVIE_GENRE_FILTERS = (
    "Action",
    "Adventure",
    "Animation",
    "Comedy",
    "Crime",
    "Documentary",
    "Drama",
    "Family",
    "Fantasy",
    "History",
    "Horror",
    "Music",
    "Mystery",
    "Romance",
    "Sci-Fi",
    "Thriller",
    "War",
    "Western",
)
SERIES_GENRE_FILTERS = (
    "Action", "Adventure", "Animation", "Anime", "Children", "Comedy", "Crime", "Documentary",
    "Drama", "Family", "Fantasy", "Food", "History", "Horror", "Legal", "Medical", "Music",
    "Mystery", "Nature", "News", "Reality", "Romance", "Science-Fiction", "Sports", "Supernatural",
    "Thriller", "Travel", "War", "Western",
)
COUNTRY_ID_ALIASES = {
    "marroco": "Morocco", "morocco": "Morocco", "morrowco": "Morocco",
    "aljeria": "Algeria", "algeria": "Algeria", "iraq": "Iraq", "jordan": "Jordan",
    "qatar": "Qatar", "tunis": "Tunisia", "tunisia": "Tunisia", "mtvleb": "Lebanon",
    "syria": "Syria", "msr": "Egypt", "egypt": "Egypt",
}
COUNTRY_TITLE_ALIASES = (
    ("algeria", "Algeria"), ("aljeria", "Algeria"), ("الجزائر", "Algeria"),
    ("iraq", "Iraq"), ("العراق", "Iraq"), ("jordan", "Jordan"), ("الأردن", "Jordan"),
    ("qatar", "Qatar"), ("قطر", "Qatar"), ("tunisia", "Tunisia"), ("تونس", "Tunisia"),
    ("lebanon", "Lebanon"), ("mtv leb", "Lebanon"), ("al jadeed", "Lebanon"), ("الجديد", "Lebanon"),
    ("syria", "Syria"), ("السورية", "Syria"), ("morocco", "Morocco"), ("maroc", "Morocco"),
    ("المغربية", "Morocco"), ("egypt", "Egypt"), ("masr", "Egypt"), ("مصر", "Egypt"),
    ("saudi", "Saudi Arabia"), ("السعودية", "Saudi Arabia"), ("turkey", "Türkiye"),
)


def normalize_country(value):
    if isinstance(value, dict):
        value = value.get("name") or value.get("title") or value.get("code") or ""
    country = str(value or "").strip()[:80]
    if country.upper() == "UK":
        return "United Kingdom"
    if re.fullmatch(r"[A-Za-z]{2}", country):
        return country_data.country_name(country)
    if len(country) == 2 and country.isalpha():
        return country_data.country_name(country)
    return country


def infer_country(content_id, title, explicit=""):
    country = normalize_country(explicit)
    if country:
        return country
    flag = re.search(r"([\U0001F1E6-\U0001F1FF]{2})", str(title))
    if flag:
        code = "".join(chr(ord(char) - 0x1F1E6 + ord("A")) for char in flag.group(1))
        if code.isalpha():
            return COUNTRY_NAMES.get(code, code)
    title_lower = str(title).lower()
    for alias, name in COUNTRY_TITLE_ALIASES:
        if alias in title_lower:
            return name
    identifier = str(content_id).lower()
    for alias, name in COUNTRY_ID_ALIASES.items():
        if alias in identifier:
            return name
    return ""


def infer_content_type(value, content_id="", collection=""):
    label = str(value or "").strip().lower().replace("_", " ")
    if any(term in label for term in ("series", "tv show", "episode", "season")):
        return "series"
    if any(term in label for term in ("movie", "film", "vod", "feature")):
        return "movie"
    if str(content_id).lower().startswith("live_tv_") or any(term in label for term in ("live tv", "channel", "television")):
        return "live"
    if collection in ("movies",):
        return "movie"
    if collection in ("series",):
        return "series"
    return "live"


def _entry_title(entry, index=0):
    if isinstance(entry, str):
        text = entry.strip()
        if not text:
            return f"Item {index + 1}"
        if "://" in text:
            path = unquote(urlparse(text).path or "")
            base = Path(path).name or text
            return (base[:200] or f"Item {index + 1}")
        return text[:200]
    if not isinstance(entry, dict):
        return f"Item {index + 1}"
    for key in (
        "title", "name", "channel_name", "label", "display_name", "displayName",
        "movie_name", "show_name", "original_title", "originalTitle", "caption", "tvg-name",
    ):
        value = entry.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()[:200]
    for key in ("id", "slug", "code", "key"):
        value = entry.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()[:200]
    for key in ("stream_url", "embed_url", "source_url", "url", "link", "src", "file"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return _entry_title(value, index)
        if isinstance(value, dict):
            nested = value.get("url") or value.get("src") or value.get("file")
            if nested:
                return _entry_title(str(nested), index)
    return f"Item {index + 1}"


def _is_playable_media_url(url):
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    path = (parsed.path or "").lower()
    blocked_hosts = (
        "imdb.com", "www.imdb.com", "strem.io", "www.strem.io",
        "www.themoviedb.org", "themoviedb.org", "trakt.tv", "www.trakt.tv",
    )
    if host in blocked_hosts or host.endswith(".strem.io"):
        return False
    if any(path.endswith(ext) for ext in (".html", ".htm")) and not any(
        token in path for token in ("/playlist", "/manifest", "/stream", "/play", "/embed", "/video")
    ):
        return False
    return True


def _extract_entry_servers(entry):
    raw_servers = entry.get("servers") or entry.get("streams")
    if not isinstance(raw_servers, list):
        raw_servers = []
    for key in ("stream_url", "embed_url", "source_url", "playback_url", "video_url"):
        value = entry.get(key)
        if value:
            raw_servers.append(value)
    for key in ("url", "link", "src", "file", "links"):
        value = entry.get(key)
        if key == "links" and isinstance(value, list):
            raw_servers.extend(value)
        elif isinstance(value, (str, dict)):
            raw_servers.append(value)

    servers = []
    for server_index, raw_server in enumerate(raw_servers[:20], start=1):
        name = f"Server {server_index}"
        if isinstance(raw_server, dict):
            candidate = (
                raw_server.get("url")
                or raw_server.get("source_url")
                or raw_server.get("src")
                or raw_server.get("file")
                or raw_server.get("externalUrl")
                or ""
            )
        else:
            name = f"Server {server_index}"
            candidate = raw_server
        if isinstance(raw_server, dict) and raw_server.get("provider") and raw_server.get("ref"):
            entry = {
                "name": name,
                "provider": str(raw_server["provider"])[:32],
                "ref": str(raw_server["ref"])[:200],
                "se": int(raw_server.get("se") or 0),
                "ep": int(raw_server.get("ep") or 0),
            }
            for key in ("api_base", "host", "detail", "year"):
                value = raw_server.get(key)
                if key == "year":
                    year_match = re.search(r"\b(?:19|20)\d{2}\b", str(value or ""))
                    if year_match:
                        entry[key] = year_match.group(0)
                elif isinstance(value, str) and value.strip():
                    entry[key] = value.strip()[:500]
            servers.append(entry)
            continue
        url = valid_public_url(candidate)
        if not url or not _is_playable_media_url(url):
            continue
        servers.append({"name": name, "url": url})
    return renumber_servers(servers[:10])


def _normalize_entry(entry, index=0):
    if isinstance(entry, str):
        url = valid_public_url(entry) or entry.strip()
        return {"title": _entry_title(entry, index), "url": url, "stream_url": url}
    if not isinstance(entry, dict):
        return None
    normalized = dict(entry)
    if not normalized.get("title") and normalized.get("name"):
        normalized["title"] = normalized.get("name")
    entry_type = str(normalized.get("type") or "").lower()
    if not normalized.get("content_type") and entry_type in ("movie", "series", "tv", "channel"):
        normalized["content_type"] = {
            "movie": "movie",
            "series": "series",
            "tv": "series",
            "channel": "live",
        }.get(entry_type, entry_type)
    if not normalized.get("poster_url"):
        normalized["poster_url"] = (
            normalized.get("poster")
            or normalized.get("posterURL")
            or normalized.get("background")
            or normalized.get("logo")
            or ""
        )
    if not normalized.get("id"):
        normalized["id"] = normalized.get("imdb_id") or normalized.get("imdbId") or normalized.get("_id") or ""
    if not normalized.get("description"):
        normalized["description"] = (
            normalized.get("overview") or normalized.get("plot") or normalized.get("summary") or ""
        )
    normalized["title"] = _entry_title(normalized, index)
    return normalized


def _collection_hint(path):
    label = str(path or "").lower()
    if "metas" == label or label.endswith(".metas") or label == "meta":
        return ""
    if any(term in label for term in ("movie", "film", "vod")):
        return "movies"
    if any(term in label for term in ("series", "show", "tv", "episode")):
        return "series"
    if any(term in label for term in ("live", "channel")):
        return "live_tv"
    return path.strip(".") if isinstance(path, str) else ""


def _collect_manifest_lists(payload, path=""):
    """Pull every useful list from a JSON payload (dicts or URL strings)."""
    found = []
    if isinstance(payload, list):
        if not payload:
            return found
        sample = payload[: min(len(payload), 30)]
        dict_like = sum(1 for item in sample if isinstance(item, dict))
        str_like = sum(1 for item in sample if isinstance(item, str) and item.strip())
        if dict_like >= max(1, len(sample) // 2) or str_like >= max(1, len(sample) // 2):
            usable = []
            for index, item in enumerate(payload):
                normalized = _normalize_entry(item, index)
                if normalized:
                    usable.append(normalized)
            if usable:
                found.append((_collection_hint(path), usable))
                return found
        for index, item in enumerate(payload):
            found.extend(_collect_manifest_lists(item, f"{path}.{index}" if path else str(index)))
        return found
    if isinstance(payload, dict):
        preferred = (
            "movies", "series", "metas", "meta", "content", "items", "titles", "data",
            "channels", "live_tv", "results", "entries", "shows", "films",
            "list", "rows", "records", "vod", "streams",
        )
        for key in preferred:
            value = payload.get(key)
            if isinstance(value, list):
                found.extend(_collect_manifest_lists(value, key))
        if found:
            return found
        # Single object that itself looks like one entry.
        if _entry_title(payload) != "Item 1" or any(
            payload.get(key) for key in ("stream_url", "embed_url", "url", "link", "servers", "streams")
        ):
            normalized = _normalize_entry(payload, 0)
            if normalized:
                found.append((_collection_hint(path), [normalized]))
                return found
        for key, value in payload.items():
            if key in preferred:
                continue
            if isinstance(value, (dict, list)):
                found.extend(_collect_manifest_lists(value, f"{path}.{key}" if path else str(key)))
    return found


def _is_hls_media_playlist(text):
    head = str(text or "")[:8000]
    return any(
        marker in head
        for marker in (
            "#EXT-X-STREAM-INF",
            "#EXT-X-TARGETDURATION",
            "#EXT-X-MEDIA-SEQUENCE",
            "#EXT-X-MAP:",
            "#EXT-X-KEY:",
        )
    )


def _is_junk_catalog_title(title):
    text = str(title or "").strip()
    if not text:
        return True
    lower = text.lower()
    path = lower.split("?", 1)[0]
    if any(token in lower for token in ("/manifest/", "/hls/", "/playlist/", "/segment", "variant/")):
        return True
    if path.endswith((".ts", ".m4s", ".aac", ".vtt", ".m3u8", ".m3u", ".mpd")):
        return True
    if re.search(r"(^|/)(seg|segment|chunk|init|playlist|index|mono|master)[_-]?\d*\.(ts|m4s|m3u8?)\b", lower):
        return True
    if re.fullmatch(r"\d+\.(ts|m3u8?|m4s)", path):
        return True
    if lower.startswith("../") or lower.startswith("./") or lower.startswith("/hls/"):
        return True
    return False


def _single_hls_catalog_entry(source_url="", fallback_title="HLS stream"):
    play_url = str(source_url or "").strip()
    label = _entry_title(play_url or fallback_title, 0)
    if label in ("Item 1",) or _is_junk_catalog_title(label):
        path = unquote(urlparse(play_url).path or "")
        parts = [
            part for part in path.split("/")
            if part and part.lower() not in ("cdn", "playlist.m3u8", "playlist", "index.m3u8", "master.m3u8")
        ]
        label = parts[-1].replace("-", " ").replace("_", " ") if parts else fallback_title
        if _is_junk_catalog_title(label):
            label = fallback_title
    return [{
        "title": str(label)[:200],
        "content_type": "live",
        "category": "Live TV",
        "url": play_url,
        "stream_url": play_url,
        "servers": [{"name": "HLS", "url": play_url}] if play_url else [],
    }]


def parse_m3u_catalog(text, source_url=""):
    # HLS media/master playlists must stay one catalog row. Never explode segments into Movies.
    if _is_hls_media_playlist(text):
        return _single_hls_catalog_entry(source_url, "HLS stream")

    entries = []
    title = None
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            comma = line.find(",")
            title = line[comma + 1:].strip() if comma >= 0 else None
            continue
        if line.startswith("#"):
            continue
        url = valid_public_url(line) or line
        entry_title = title or _entry_title(url, len(entries))
        if _is_junk_catalog_title(entry_title) and not title:
            # Untitled segment-looking URLs are not catalog titles.
            if Path(urlparse(str(url)).path).suffix.lower() in {".ts", ".m4s", ".aac"}:
                title = None
                continue
        entries.append({
            "title": entry_title,
            "url": url,
            "stream_url": url,
        })
        title = None
    if source_url and entries and all(_is_junk_catalog_title(entry.get("title")) for entry in entries):
        return _single_hls_catalog_entry(source_url, "HLS stream")
    return [entry for entry in entries if not _is_junk_catalog_title(entry.get("title"))]


def parse_catalog_payload(raw_text, source_url=""):
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("Catalog URL returned an empty body.")
    if text.lstrip().startswith("#EXTM3U") or "#EXTINF:" in text[:4000] or _is_hls_media_playlist(text):
        entries = parse_m3u_catalog(text, source_url=source_url)
        if not entries:
            raise ValueError("M3U/HLS playlist had no stream URLs.")
        return entries
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Plain URL list fallback.
        lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
        if lines and all("://" in line for line in lines[:20]):
            return lines
        raise ValueError("URL must return JSON, an M3U playlist, or a plain list of stream URLs.")


def manifest_records(payload):
    if isinstance(payload, list):
        collections = _collect_manifest_lists(payload) or [("", [_normalize_entry(item, i) for i, item in enumerate(payload)])]
        collections = [(c, [e for e in entries if e]) for c, entries in collections]
    elif isinstance(payload, dict):
        collections = _collect_manifest_lists(payload)
        if not collections:
            raise ValueError("Nothing importable was found at that URL. Use JSON, M3U, or a list of links.")
    else:
        raise ValueError("Catalog must be JSON, M3U, or a list of links.")

    unique = []
    seen = set()
    for collection, entries in collections:
        marker = id(entries)
        if marker in seen:
            continue
        seen.add(marker)
        unique.append((collection, entries))

    record_count = sum(len(entries) for _, entries in unique)
    if record_count == 0:
        raise ValueError("Nothing importable was found at that URL.")
    return [(entry, collection) for collection, entries in unique for entry in entries]


def _auto_content_type(entry, collection=""):
    raw = entry.get("content_type") or entry.get("media_type") or entry.get("type") or entry.get("category") or ""
    inferred = infer_content_type(raw, str(entry.get("id") or ""), str(entry.get("collection") or collection))
    if inferred in ("movie", "series"):
        return inferred
    if collection in ("movies",):
        return "movie"
    if collection in ("series",):
        return "series"
    # VOD catalogs should never fall through to Live TV.
    label = str(raw or collection or "").lower()
    if any(term in label for term in ("live", "channel", "tvg")):
        return "live"
    return "movie"


def fetch_catalog_url(url, timeout=90, max_entries=1000000):
    """Fetch a catalog URL and follow common skip/page pagination for large libraries."""
    headers = {
        "User-Agent": "OvaraPlus/1.0",
        "Accept": "application/json, application/vnd.apple.mpegurl, audio/mpegurl, text/plain, */*",
    }

    def load_once(target):
        request = urllib.request.Request(target, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(80 * 1024 * 1024).decode("utf-8", errors="replace")
        return parse_catalog_payload(raw)

    base = url.strip()
    first = load_once(base)
    first_records = manifest_records(first)
    collected = list(first_records)

    # Stremio/Cinemeta style: .../skip=N.json or ?skip=N
    page_size = len(first_records)
    if page_size >= 50:
        skip_match = re.search(r"([?&/]skip[=/])(\d+)", base, flags=re.I)
        page_match = re.search(r"([?&/]page[=/])(\d+)", base, flags=re.I)
        if skip_match or "/catalog/" in base or page_size in (100, 200, 250, 500):
            step = page_size
            offset = step if not skip_match else int(skip_match.group(2)) + step
            for _ in range(0, max_entries, step):
                if len(collected) >= max_entries:
                    break
                if skip_match:
                    target = base[: skip_match.start(2)] + str(offset) + base[skip_match.end(2) :]
                elif page_match:
                    page_no = int(page_match.group(2)) + (offset // step)
                    target = base[: page_match.start(2)] + str(page_no) + base[page_match.end(2) :]
                elif base.endswith(".json"):
                    # Insert /skip=N before .json when missing.
                    if "/skip=" in base:
                        break
                    target = re.sub(r"\.json$", f"/skip={offset}.json", base)
                else:
                    joiner = "&" if "?" in base else "?"
                    target = f"{base}{joiner}skip={offset}"
                try:
                    payload = load_once(target)
                    records = manifest_records(payload)
                except Exception:
                    break
                if not records:
                    break
                collected.extend(records)
                if len(records) < step:
                    break
                offset += step

    if len(collected) > max_entries:
        collected = collected[:max_entries]
    # Rebuild a flat list payload for import_manifest_payload.
    return [entry for entry, _collection in collected]


def valid_image_url(value):
    url = str(value or "").strip()[:2048]
    parsed = urlparse(url)
    if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username or parsed.password:
        return ""
    return url


def valid_public_url(value, allowed_schemes=("http", "https")):
    url = str(value or "").strip()[:2048]
    parsed = urlparse(url)
    if parsed.scheme not in allowed_schemes or not parsed.hostname or parsed.username or parsed.password:
        return ""
    hostname = parsed.hostname.lower()
    if hostname in ("localhost",) or hostname.endswith(".localhost"):
        return ""
    try:
        address = ipaddress.ip_address(hostname)
        if address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
            return ""
    except ValueError:
        if hostname.startswith("127.") or hostname.startswith("10.") or hostname.startswith("192.168.") or hostname.startswith("172."):
            return ""
    return url


def valid_btc_address(value):
    """Accept a mainnet bech32 or base58 Bitcoin address, nothing else."""
    address = str(value or "").strip()
    if not 14 <= len(address) <= 90:
        return ""
    lowered = address.lower()
    if lowered.startswith("bc1"):
        if not re.fullmatch(r"bc1[02-9ac-hj-np-z]{11,87}", lowered):
            return ""
        return lowered
    if address[0] in "13" and re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{25,34}", address):
        return address
    return ""


def valid_evm_address(value):
    """Accept a 0x-prefixed 20-byte EVM address (Polygon payouts)."""
    address = str(value or "").strip()
    if not re.fullmatch(r"0x[0-9a-fA-F]{40}", address):
        return ""
    return address


def valid_checkout_domain(value):
    """A bare hostname, no scheme or path, that the hosted page can be served from."""
    domain = str(value or "").strip().strip("/").lower()
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", domain):
        return ""
    return domain


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect_db(timeout=120):
    connection = sqlite3.connect(DATABASE, timeout=timeout)
    connection.row_factory = sqlite3.Row
    # Switching journal mode needs a brief exclusive lock and fails fast with
    # SQLITE_BUSY instead of honouring the busy timeout, so retry it here.
    attempts = 8 if timeout >= 30 else 3
    for attempt in range(attempts):
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            break
        except sqlite3.OperationalError as error:
            if "locked" not in str(error).lower() and "busy" not in str(error).lower():
                raise
            if attempt == attempts - 1:
                raise
            time.sleep(0.25 * (attempt + 1))
    connection.execute("PRAGMA synchronous=NORMAL")
    return connection


def password_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240_000)
    return salt.hex() + ":" + derived.hex()


def verify_password(password, encoded):
    salt_hex, expected = encoded.split(":", 1)
    actual = password_hash(password, bytes.fromhex(salt_hex)).split(":", 1)[1]
    return hmac.compare_digest(actual, expected)


def add_months(value, months):
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def verify_nowpayments_signature(raw_body, signature, secret):
    """NOWPayments signs the IPN body with HMAC-SHA512 over sorted-key JSON."""
    if not secret or not isinstance(signature, str) or not re.fullmatch(r"[a-f0-9]{128}", signature, re.IGNORECASE):
        return False
    try:
        payload = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict):
        return False
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    expected = hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature.lower())


NOWPAYMENTS_FAILED_STATUSES = {"failed", "expired", "refunded", "canceled", "cancelled"}
NOWPAYMENTS_PAID_STATUSES = {"finished", "confirmed"}


def _der_read(data, offset):
    """Read one DER TLV. Returns (tag, value, next_offset)."""
    tag = data[offset]
    length = data[offset + 1]
    offset += 2
    if length & 0x80:
        count = length & 0x7F
        length = int.from_bytes(data[offset:offset + count], "big")
        offset += count
    return tag, data[offset:offset + length], offset + length


def _rsa_public_key_from_pem(pem):
    """Extract (modulus, exponent) from a PEM SubjectPublicKeyInfo RSA key."""
    body = "".join(line for line in pem.strip().splitlines() if not line.startswith("-----"))
    der = base64.b64decode(body, validate=True)
    tag, spki, _ = _der_read(der, 0)
    if tag != 0x30:
        raise ValueError("Public key is not a DER sequence.")
    tag, algorithm, offset = _der_read(spki, 0)
    if tag != 0x30:
        raise ValueError("Public key has no algorithm identifier.")
    tag, bit_string, _ = _der_read(spki, offset)
    if tag != 0x03 or not bit_string or bit_string[0] != 0:
        raise ValueError("Public key has no usable bit string.")
    tag, rsa_key, _ = _der_read(bit_string, 1)
    if tag != 0x30:
        raise ValueError("Public key is not an RSA key.")
    tag, modulus, offset = _der_read(rsa_key, 0)
    if tag != 0x02:
        raise ValueError("Public key has no modulus.")
    tag, exponent, _ = _der_read(rsa_key, offset)
    if tag != 0x02:
        raise ValueError("Public key has no exponent.")
    return int.from_bytes(modulus, "big"), int.from_bytes(exponent, "big")


# DER-encoded DigestInfo prefix for SHA-256 (RFC 8017 section 9.2, note 1).
_SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


def verify_paygate_signature(signed_url, signature_b64, public_key_pem):
    """Verify a PayGate callback: RSA-2048/SHA-256, PKCS#1 v1.5, base64 signature.

    `signed_url` must be the registered callback URL plus the raw query string
    exactly as it arrived; rebuilding it from parsed parameters breaks the
    signature. Fails closed on anything unexpected.
    """
    if not public_key_pem or not isinstance(signature_b64, str) or not signature_b64:
        return False
    try:
        signature = base64.b64decode(signature_b64, validate=True)
        modulus, exponent = _rsa_public_key_from_pem(public_key_pem)
    except (ValueError, binascii.Error):
        return False
    size = (modulus.bit_length() + 7) // 8
    if len(signature) != size:
        return False
    encoded = pow(int.from_bytes(signature, "big"), exponent, modulus).to_bytes(size, "big")
    digest = hashlib.sha256(signed_url.encode("utf-8")).digest()
    expected = b"\x00\x01" + b"\xff" * (size - len(digest) - len(_SHA256_DIGEST_INFO) - 3) + b"\x00"
    return hmac.compare_digest(encoded, expected + _SHA256_DIGEST_INFO + digest)


def apply_nowpayments_event(event):
    """Handle a NOWPayments IPN callback. Returns an outcome string."""
    payment_id = str(event.get("payment_id") or "").strip()
    order_id = str(event.get("order_id") or "").strip()
    status = str(event.get("payment_status") or "").strip().lower()
    if not payment_id or not order_id:
        raise ValueError("Webhook is missing its payment or order reference.")
    if not status:
        raise ValueError("Webhook is missing a payment status.")

    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM nowpayments_events WHERE payment_id = ? AND status = ?",
            (payment_id, status),
        ).fetchone():
            return "duplicate"
        order = db.execute(
            "SELECT * FROM payment_orders WHERE id = ? AND provider = 'nowpayments'",
            (order_id,),
        ).fetchone()
        if not order:
            raise ValueError("Webhook references an unknown payment order.")
        db.execute(
            "INSERT INTO nowpayments_events (payment_id, status, order_id, received_at) VALUES (?, ?, ?, ?)",
            (payment_id, status, order_id, now_iso()),
        )
        if status in NOWPAYMENTS_FAILED_STATUSES:
            if order["status"] != "completed":
                db.execute("UPDATE payment_orders SET status = 'failed' WHERE id = ?", (order_id,))
            return "recorded"
        if status not in NOWPAYMENTS_PAID_STATUSES:
            if order["status"] == "pending":
                db.execute("UPDATE payment_orders SET status = 'processing' WHERE id = ?", (order_id,))
            return "recorded"
        if order["status"] == "completed":
            return "duplicate"

        if str(event.get("price_currency") or "").upper() != order["currency"]:
            raise ValueError("Webhook currency does not match the payment order.")
        try:
            paid_amount = Decimal(str(event.get("price_amount")))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Webhook amount is invalid.") from None
        if not paid_amount.is_finite() or abs(paid_amount - Decimal(str(order["amount"]))) > Decimal("0.01"):
            raise ValueError("Webhook amount does not match the payment order.")

        _grant_subscription(db, order, order_id, payment_id)
    return "processed"


REFERRAL_BONUS_DAYS = {"weekly": 7, "monthly": 14, "semiannual": 21, "yearly": 30}


def _grant_subscription(db, order, order_id, transaction_id):
    plan = PLANS.get(order["plan_key"])
    if not plan:
        raise ValueError("Payment order has an unknown subscription plan.")
    started = datetime.now(timezone.utc)
    previous = db.execute(
        "SELECT expires_at FROM subscriptions WHERE user_id = ? AND status = 'active' ORDER BY expires_at DESC LIMIT 1",
        (order["user_id"],),
    ).fetchone()
    if previous:
        previous_expiry = datetime.fromisoformat(previous["expires_at"])
        if previous_expiry > started:
            started = previous_expiry
    expires = started + timedelta(days=plan["days"]) if "days" in plan else add_months(started, plan["months"])
    referral = db.execute(
        """SELECT referrer_id FROM referrals WHERE referred_id = ? AND rewarded_order_id IS NULL""",
        (order["user_id"],),
    ).fetchone()
    previous_paid = db.execute(
        "SELECT 1 FROM payment_orders WHERE user_id = ? AND status = 'completed' LIMIT 1",
        (order["user_id"],),
    ).fetchone()
    if referral and not previous_paid:
        bonus = timedelta(days=REFERRAL_BONUS_DAYS[order["plan_key"]])
        expires += bonus
        referrer_sub = db.execute(
            """SELECT id, expires_at, pairing_code FROM subscriptions
               WHERE user_id = ? AND status = 'active' ORDER BY expires_at DESC LIMIT 1""",
            (referral["referrer_id"],),
        ).fetchone()
        now = datetime.now(timezone.utc)
        if referrer_sub and datetime.fromisoformat(referrer_sub["expires_at"]) > now:
            referrer_expiry = datetime.fromisoformat(referrer_sub["expires_at"]) + bonus
            db.execute(
                "UPDATE subscriptions SET expires_at = ? WHERE id = ?",
                (referrer_expiry.isoformat(timespec="seconds"), referrer_sub["id"]),
            )
        else:
            db.execute(
                """INSERT INTO subscriptions
                   (user_id, plan_key, started_at, expires_at, status, pairing_code, seats)
                   VALUES (?, ?, ?, ?, 'active', ?, 4)""",
                (referral["referrer_id"], order["plan_key"], now.isoformat(timespec="seconds"),
                 (now + bonus).isoformat(timespec="seconds"), new_pairing_code()),
            )
        db.execute(
            "UPDATE referrals SET rewarded_order_id = ?, rewarded_at = ? WHERE referred_id = ?",
            (order_id, now_iso(), order["user_id"]),
        )
    db.execute(
        """INSERT INTO subscriptions
           (user_id, plan_key, started_at, expires_at, status, pairing_code, seats)
           VALUES (?, ?, ?, ?, 'active', ?, ?)""",
        (
            order["user_id"],
            order["plan_key"],
            now_iso(),
            expires.isoformat(timespec="seconds"),
            new_pairing_code(),
            plan["seats"],
        ),
    )
    db.execute(
        """UPDATE payment_orders
           SET status = 'completed', provider_transaction_id = ?, paid_at = ?
           WHERE id = ?""",
        (transaction_id, now_iso(), order_id),
    )


def verify_btcpay_signature(raw_body, signature, secret):
    """BTCPay sends `BTCPay-Sig: sha256=<hex>` over the exact raw body."""
    if not secret or not isinstance(signature, str):
        return False
    algorithm, _, digest = signature.partition("=")
    if algorithm.strip().lower() != "sha256" or not re.fullmatch(r"[a-f0-9]{64}", digest, re.IGNORECASE):
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, digest.lower())


def btcpay_configured():
    return bool(
        BTCPAY_URL
        and BTCPAY_STORE_ID
        and BTCPAY_API_KEY
        and BTCPAY_WEBHOOK_SECRET
        and valid_public_url(BTCPAY_URL, allowed_schemes=("https",))
    )


def nowpayments_configured():
    return bool(
        NOWPAYMENTS_API_KEY
        and NOWPAYMENTS_API_KEY != "YOUR_API_KEY_HERE"
        and NOWPAYMENTS_IPN_SECRET
        and NOWPAYMENTS_IPN_SECRET != "YOUR_IPN_SECRET_HERE"
        and valid_public_url(NOWPAYMENTS_API_URL, allowed_schemes=("https",))
        and valid_btc_address(NOWPAYMENTS_PAYOUT_ADDRESS)
    )


def paygate_configured():
    return bool(
        valid_public_url(PAYGATE_API_URL, allowed_schemes=("https",))
        and valid_checkout_domain(PAYGATE_CHECKOUT_DOMAIN)
        and valid_evm_address(PAYGATE_PAYOUT_ADDRESS)
        and valid_public_url(PAYGATE_CALLBACK_BASE, allowed_schemes=("https",))
        and PAYGATE_CALLBACK_PUBLIC_KEY
    )


def enabled_payment_rails():
    """Rails that are both switched on and fully configured."""
    available = {
        "btcpay": btcpay_configured(),
        "nowpayments": nowpayments_configured(),
        "paygate": paygate_configured(),
    }
    return [rail for rail in PAYMENT_RAILS if available.get(rail)]


def create_paygate_checkout(order_id, plan, email):
    """Mint a one-shot PayGate receiving address and return the hosted checkout URL.

    PayGate requires a unique callback per order, so the order id is the unique
    GET parameter. The returned `address_in` is encrypted and single-use.
    """
    callback = f"{PAYGATE_CALLBACK_BASE}?order={quote(order_id, safe='')}"
    wallet_url = f"{PAYGATE_API_URL}/control/wallet.php?" + urllib.parse.urlencode({
        "address": PAYGATE_PAYOUT_ADDRESS,
        "callback": callback,
    })
    with urllib.request.urlopen(
        urllib.request.Request(wallet_url, headers={"User-Agent": PAYGATE_USER_AGENT}),
        timeout=20,
    ) as response:
        wallet = json.loads(response.read(65536))
    address_in = str(wallet.get("address_in") or "").strip() if isinstance(wallet, dict) else ""
    if not address_in:
        raise ValueError("PayGate did not return a receiving address.")
    # PayGate hands back `address_in` already percent-encoded, so it is spliced in
    # raw; re-encoding it makes pay.php's provider links 400.
    checkout = f"https://{PAYGATE_CHECKOUT_DOMAIN}/pay.php?address={address_in}&" + urllib.parse.urlencode({
        "amount": f"{Decimal(str(plan['usd_amount'])):.2f}",
        "email": email,
        "currency": PAYGATE_INVOICE_CURRENCY,
        "domain": PAYGATE_CHECKOUT_DOMAIN,
    })
    return address_in, checkout


def apply_paygate_event(params):
    """Handle a verified PayGate callback. Returns an outcome string.

    `params` is the decoded query string. PayGate repeats a callback until it is
    answered, so processing is keyed on the on-chain `txid_in`.
    """
    order_id = str(params.get("order") or "").strip()
    txid_in = str(params.get("txid_in") or "").strip()
    coin = str(params.get("coin") or "").strip().lower()
    if not order_id or not txid_in:
        raise ValueError("Callback is missing its order or transaction reference.")
    if coin and coin not in PAYGATE_PAYOUT_COINS:
        raise ValueError("Callback settled in an unexpected coin.")

    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM paygate_events WHERE txid_in = ?", (txid_in,)).fetchone():
            return "duplicate"
        order = db.execute(
            "SELECT * FROM payment_orders WHERE id = ? AND provider = 'paygate'",
            (order_id,),
        ).fetchone()
        if not order:
            raise ValueError("Callback references an unknown payment order.")
        db.execute(
            "INSERT INTO paygate_events (txid_in, order_id, coin, received_at) VALUES (?, ?, ?, ?)",
            (txid_in, order_id, coin, now_iso()),
        )
        if order["status"] == "completed":
            return "duplicate"

        try:
            paid_amount = Decimal(str(params.get("value_coin")))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Callback amount is invalid.") from None
        if not paid_amount.is_finite() or paid_amount <= 0:
            raise ValueError("Callback amount is invalid.")
        # The provider takes its cut before forwarding, so the settled amount is
        # always below the order total. Only a shortfall beyond the fee stack is
        # treated as underpayment.
        if paid_amount < Decimal(str(order["amount"])) * PAYGATE_MIN_SETTLEMENT:
            raise ValueError("Callback amount is below the accepted settlement floor.")

        _grant_subscription(db, order, order_id, txid_in)
    return "processed"


PAYGATE_PAYOUT_COINS = {"polygon_usdc", "polygon_usdt"}
# Fraction of the order total that must still arrive after provider and platform
# fees. The worst provider on the list takes 5%, so 0.90 leaves headroom.
PAYGATE_MIN_SETTLEMENT = Decimal("0.90")


def create_btcpay_invoice(order_id, plan_key, plan, redirect_url):
    """Create a BTCPay invoice and return (invoice_id, checkout_link)."""
    payload = {
        "amount": str(plan["checkout_amount"]),
        "currency": BTCPAY_INVOICE_CURRENCY,
        "metadata": {"order_id": order_id, "plan_key": plan_key},
    }
    if redirect_url:
        payload["checkout"] = {"redirectURL": redirect_url, "redirectAutomatically": True}
    request = urllib.request.Request(
        f"{BTCPAY_URL}/api/v1/stores/{BTCPAY_STORE_ID}/invoices",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"token {BTCPAY_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        invoice = json.loads(response.read(65536))
    if not isinstance(invoice, dict):
        raise ValueError("BTCPay returned an unreadable invoice.")
    invoice_id = str(invoice.get("id") or "").strip()
    checkout_link = str(invoice.get("checkoutLink") or "").strip()
    if not invoice_id or not valid_public_url(checkout_link, allowed_schemes=("https",)):
        raise ValueError("BTCPay returned an invalid invoice.")
    return invoice_id, checkout_link


def apply_btcpay_event(event):
    """Handle an InvoiceSettled/InvoiceExpired webhook. Returns an outcome string."""
    event_type = str(event.get("type") or "").strip()
    invoice_id = str(event.get("invoiceId") or "").strip()
    if not invoice_id:
        raise ValueError("Webhook is missing an invoice id.")
    store_id = str(event.get("storeId") or "").strip()
    if store_id and BTCPAY_STORE_ID and store_id != BTCPAY_STORE_ID:
        raise ValueError("Webhook belongs to a different BTCPay store.")
    if event_type not in {"InvoiceSettled", "InvoiceProcessing", "InvoiceExpired", "InvoiceInvalid"}:
        return "ignored"
    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM btcpay_events WHERE invoice_id = ? AND event = ?",
            (invoice_id, event_type),
        ).fetchone():
            return "duplicate"
        order = db.execute(
            "SELECT * FROM payment_orders WHERE provider_link_id = ? AND provider = 'btcpay'",
            (invoice_id,),
        ).fetchone()
        if not order:
            raise ValueError("Webhook references an unknown payment order.")
        order_id = order["id"]
        db.execute(
            "INSERT INTO btcpay_events (invoice_id, event, order_id, received_at) VALUES (?, ?, ?, ?)",
            (invoice_id, event_type, order_id, now_iso()),
        )
        if event_type in {"InvoiceExpired", "InvoiceInvalid"}:
            if order["status"] != "completed":
                db.execute("UPDATE payment_orders SET status = 'failed' WHERE id = ?", (order_id,))
            return "recorded"
        if event_type == "InvoiceProcessing":
            if order["status"] == "pending":
                db.execute("UPDATE payment_orders SET status = 'processing' WHERE id = ?", (order_id,))
            return "recorded"
        if order["status"] == "completed":
            return "duplicate"
        _grant_subscription(db, order, order_id, invoice_id)
    return "processed"


def _release_year(value, title=""):
    match = re.search(r"\b(?:18|19|20|21)\d{2}\b", str(value or ""))
    if not match:
        match = re.search(r"\b(?:18|19|20|21)\d{2}\b", str(title or ""))
    return int(match.group(0)) if match else 0


def _metadata_score(value, maximum=1000000000):
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    if not 0 <= score <= maximum:
        return None
    return score


def _catalog_metadata(record, title=""):
    record = record if isinstance(record, dict) else {}
    return (
        _release_year(record.get("release_year") or record.get("year"), title),
        _metadata_score(record.get("imdb_rating") or record.get("imdb"), 10),
        _metadata_score(record.get("tmdb_rating") or record.get("vote_average"), 10),
        int(_metadata_score(record.get("rating_votes") or record.get("vote_count"), 2147483647) or 0),
        _metadata_score(record.get("popularity"), 1000000000),
    )


def initialize_db():
    with connect_db() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                username TEXT UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'subscriber',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS content (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                servers_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tvmaze_metadata (
                tvmaze_id INTEGER PRIMARY KEY,
                premiered TEXT NOT NULL,
                genres_json TEXT NOT NULL,
                imdb_id TEXT NOT NULL,
                fetched_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wikidata_movie_metadata (
                content_id TEXT PRIMARY KEY, title TEXT NOT NULL, release_year INTEGER NOT NULL,
                status TEXT NOT NULL, wikidata_id TEXT NOT NULL, imdb_id TEXT NOT NULL,
                source_genres_json TEXT NOT NULL, genres_json TEXT NOT NULL, checked_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS subscriptions (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                plan_key TEXT NOT NULL,
                started_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS payment_orders (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                plan_key TEXT NOT NULL,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                status TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT 'nowpayments',
                provider_link_id TEXT,
                checkout_url TEXT,
                provider_transaction_id TEXT,
                created_at TEXT NOT NULL,
                paid_at TEXT
            );
            CREATE TABLE IF NOT EXISTS nowpayments_events (
                payment_id TEXT NOT NULL,
                status TEXT NOT NULL,
                order_id TEXT NOT NULL,
                received_at TEXT NOT NULL,
                PRIMARY KEY (payment_id, status)
            );
            CREATE TABLE IF NOT EXISTS btcpay_events (
                invoice_id TEXT NOT NULL,
                event TEXT NOT NULL,
                order_id TEXT NOT NULL,
                received_at TEXT NOT NULL,
                PRIMARY KEY (invoice_id, event)
            );
            CREATE TABLE IF NOT EXISTS paygate_events (
                txid_in TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                coin TEXT NOT NULL,
                received_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS referrals (
                referred_id INTEGER PRIMARY KEY REFERENCES users(id),
                referrer_id INTEGER NOT NULL REFERENCES users(id),
                rewarded_order_id TEXT UNIQUE REFERENCES payment_orders(id),
                rewarded_at TEXT,
                CHECK (referred_id != referrer_id)
            );
            CREATE TABLE IF NOT EXISTS referral_codes (
                user_id INTEGER PRIMARY KEY REFERENCES users(id),
                code TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS pending_referrals (
                email TEXT PRIMARY KEY,
                referrer_id INTEGER NOT NULL REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                invoice_code TEXT NOT NULL UNIQUE,
                plan_key TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                email_status TEXT NOT NULL DEFAULT 'preview only'
            );
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY,
                admin_user_id INTEGER NOT NULL REFERENCES users(id),
                content_id TEXT NOT NULL,
                action TEXT NOT NULL,
                detail TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS auth_sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS password_resets (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at REAL NOT NULL,
                requested_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS password_reset_requests (
                id INTEGER PRIMARY KEY,
                email_hash TEXT NOT NULL,
                requested_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS password_reset_requests_time ON password_reset_requests(requested_at);
            CREATE TABLE IF NOT EXISTS pending_registrations (
                email TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                expires_at REAL NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS registration_requests (
                id INTEGER PRIMARY KEY,
                email_hash TEXT NOT NULL,
                requested_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS registration_requests_time ON registration_requests(requested_at);
            CREATE TABLE IF NOT EXISTS login_attempts (
                id INTEGER PRIMARY KEY,
                identity_hash TEXT NOT NULL,
                attempted_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS login_attempts_time ON login_attempts(attempted_at);
           CREATE TABLE IF NOT EXISTS sync_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                fingerprint_hash TEXT NOT NULL UNIQUE,
                ip TEXT NOT NULL DEFAULT '',
                label TEXT NOT NULL DEFAULT '',
                last_seen TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS live_probe (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                code TEXT NOT NULL DEFAULT '',
                ts INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        playback_sessions.initialize(db)
        content_columns = {row[1] for row in db.execute("PRAGMA table_info(content)")}
        content_type_migration = "content_type" not in content_columns
        for column, definition in (
            ("content_type", "TEXT NOT NULL DEFAULT 'live'"),
            ("country", "TEXT NOT NULL DEFAULT ''"),
            ("poster_url", "TEXT NOT NULL DEFAULT ''"),
            ("enabled", "INTEGER NOT NULL DEFAULT 1"),
            ("release_year", "INTEGER NOT NULL DEFAULT 0"),
            ("imdb_rating", "REAL"),
            ("tmdb_rating", "REAL"),
            ("rating_votes", "INTEGER NOT NULL DEFAULT 0"),
            ("popularity", "REAL"),
            ("tmdb_id", "TEXT"),
            ("genres_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("metadata_source", "TEXT NOT NULL DEFAULT ''"),
            ("metadata_status", "TEXT NOT NULL DEFAULT ''"),
            ("metadata_checked_at", "TEXT"),
            ("metadata_match_score", "REAL"),
            ("added_at", "TEXT NOT NULL DEFAULT ''"),
        ):
            if column not in content_columns:
                db.execute(f"ALTER TABLE content ADD COLUMN {column} {definition}")
        db.executescript(
            """
            CREATE INDEX IF NOT EXISTS content_type_country_title ON content (content_type, country, title);
            CREATE INDEX IF NOT EXISTS content_enabled ON content (enabled);
            CREATE INDEX IF NOT EXISTS content_tmdb_metadata
                ON content (content_type, enabled, tmdb_id, metadata_status, metadata_checked_at);
            CREATE INDEX IF NOT EXISTS content_added_at
                ON content (content_type, enabled, added_at DESC);
            CREATE TRIGGER IF NOT EXISTS content_added_at_insert
            AFTER INSERT ON content
            FOR EACH ROW
            WHEN NEW.added_at = ''
            BEGIN
                UPDATE content
                SET added_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE rowid = NEW.rowid;
            END;
            """
        )
        db.execute(
            """CREATE INDEX IF NOT EXISTS content_vod_rank
               ON content (content_type, enabled, release_year DESC, imdb_rating DESC,
                           tmdb_rating DESC, rating_votes DESC, popularity DESC)"""
        )
        db.execute(
            """CREATE INDEX IF NOT EXISTS content_vod_home_new
               ON content (content_type, enabled, release_year DESC, title COLLATE NOCASE, id)"""
        )
        db.execute(
            """CREATE INDEX IF NOT EXISTS content_vod_home_popular
               ON content (
                   content_type, enabled, COALESCE(popularity, 0) DESC,
                   COALESCE(rating_votes, 0) DESC, COALESCE(imdb_rating, -1) DESC,
                   COALESCE(tmdb_rating, -1) DESC, release_year DESC, title COLLATE NOCASE, id
               )"""
        )
        for row in db.execute(
            """SELECT id, title, category, description, content_type, country, poster_url, release_year,
                      servers_json
               FROM content"""
        ).fetchall():
            description = row["description"] or ""
            poster_match = re.search(r"(?:^|\|\s*)Poster:\s*(https?://[^\s|]+)", description)
            poster_url = valid_image_url(row["poster_url"] or (poster_match.group(1) if poster_match else ""))
            release_year = int(row["release_year"] or 0) or _release_year(row["title"])
            if not release_year:
                try:
                    servers = json.loads(row["servers_json"] or "[]")
                except (TypeError, json.JSONDecodeError):
                    servers = []
                if isinstance(servers, list):
                    release_year = next(
                        (
                            year for year in
                            (_release_year(server.get("year")) for server in servers if isinstance(server, dict))
                            if year
                        ),
                        0,
                    )
            content_type = (
                infer_content_type(row["category"], row["id"])
                if content_type_migration or row["content_type"] not in CONTENT_TYPES
                else row["content_type"]
            )
            country = infer_country(row["id"], row["title"], row["country"])
            if (
                poster_url,
                content_type,
                country,
                release_year,
            ) != (
                row["poster_url"],
                row["content_type"],
                row["country"],
                row["release_year"],
            ):
                db.execute(
                    """UPDATE content SET poster_url = ?, content_type = ?, country = ?,
                       release_year = ? WHERE id = ?""",
                    (poster_url, content_type, country, release_year, row["id"]),
                )
        user_columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
        if "username" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN username TEXT")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_username_unique ON users(username)")
        sub_columns = {row[1] for row in db.execute("PRAGMA table_info(subscriptions)")}
        if "pairing_code" not in sub_columns:
            db.execute("ALTER TABLE subscriptions ADD COLUMN pairing_code TEXT")
        if "seats" not in sub_columns:
            db.execute("ALTER TABLE subscriptions ADD COLUMN seats INTEGER NOT NULL DEFAULT 4")
        db.execute("UPDATE subscriptions SET seats = 4 WHERE seats != 4")
        order_columns = {row[1] for row in db.execute("PRAGMA table_info(payment_orders)")}
        if "provider" not in order_columns:
            db.execute("ALTER TABLE payment_orders ADD COLUMN provider TEXT NOT NULL DEFAULT 'nowpayments'")
        db.execute("CREATE INDEX IF NOT EXISTS payment_orders_provider ON payment_orders(provider)")
        db.execute("CREATE INDEX IF NOT EXISTS subscriptions_pairing_code ON subscriptions(pairing_code)")
        db.execute("CREATE INDEX IF NOT EXISTS devices_user ON devices(user_id)")
        if DEMO_MODE and db.execute("SELECT COUNT(*) FROM content").fetchone()[0] == 0 and not AUTO_SYNC_ON_DEPLOY:
            samples = [
                ("demo-1", "Midnight Signals", "Series", "A demo title for the Ovara+ catalog.", [{"name": "Demo server 1", "url": "https://player.example.com/embed/demo-1"}]),
                ("demo-2", "The Blue Meridian", "Film", "Sample content only. Replace with licensed catalog data.", [{"name": "Demo server 1", "url": "https://player.example.com/embed/demo-2"}]),
                ("demo-3", "World Window", "Live TV", "A placeholder channel for interface testing.", [{"name": "Demo server 1", "url": "https://player.example.com/embed/demo-3"}]),
                ("demo-4", "After the Rain", "Film", "Fictional demo entry; no stream is attached.", []),
            ]
            db.executemany(
                """INSERT INTO content (id, title, category, description, servers_json, content_type)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                [
                    (item[0], item[1], item[2], item[3], json.dumps(item[4]), infer_content_type(item[2], item[0]))
                    for item in samples
                ],
            )
        if DEMO_MODE:
            tester_email = os.environ.get("OVARA_TEST_EMAIL", "tester@ovaraplus.local").strip().lower()
            tester = db.execute("SELECT id FROM users WHERE email = ?", (tester_email,)).fetchone()
            if not tester:
                db.execute(
                    "INSERT INTO users (email, username, password_hash, role, created_at) VALUES (?, 'tester', ?, 'subscriber', ?)",
                    (tester_email, password_hash(os.environ.get("OVARA_TEST_PASSWORD", "Test123456")), now_iso()),
                )
                tester = db.execute("SELECT id FROM users WHERE email = ?", (tester_email,)).fetchone()
            tester_id = tester["id"]
            subscription = db.execute("SELECT id FROM subscriptions WHERE user_id = ?", (tester_id,)).fetchone()
            if not subscription:
                start = datetime.now(timezone.utc)
                end = add_months(start, 12)
                db.execute(
                    "INSERT INTO subscriptions (user_id, plan_key, started_at, expires_at, status) VALUES (?, 'yearly', ?, ?, 'active')",
                    (tester_id, now_iso(), end.isoformat(timespec="seconds")),
                )
        if db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0] == 0:
            email = os.environ.get("OVARA_ADMIN_EMAIL", "admin@ovaraplus.local").strip().lower()
            configured_password = os.environ.get("OVARA_ADMIN_PASSWORD")
            password = configured_password or secrets.token_urlsafe(15)
            db.execute(
                "INSERT INTO users (email, username, password_hash, role, created_at) VALUES (?, 'admin', ?, 'admin', ?)",
                (email, password_hash(password), now_iso()),
            )
            if not configured_password:
                print(f"\nOvara+ local admin: {email}\nTemporary password: {password}\nSave it now; it is not shown again.\n", flush=True)
        else:
            # The env var is authoritative. Without this an admin row created
            # before the var was set keeps a password nobody knows.
            configured_password = os.environ.get("OVARA_ADMIN_PASSWORD")
            if configured_password:
                row = db.execute("SELECT id, password_hash FROM users WHERE username = 'admin' AND role = 'admin'").fetchone()
                if row and not verify_password(configured_password, row["password_hash"]):
                    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash(configured_password), row["id"]))
                    print("Ovara+ admin password synced from OVARA_ADMIN_PASSWORD.", flush=True)
        repair_vod_catalog(db)


def drama_base_payload(extra=None):
    payload = {
        "user_id": "ovara-" + secrets.token_hex(8),
        "device_id": secrets.token_hex(16),
        "device_api": "30",
        "version_name": "241",
        "language": "en",
        "timezone": "UTC",
        "device_type": "phone",
        "os_platform": "web",
        "os": "Chrome",
        "KEY_ACTIVATED_TYPE": DRAMA_CODE,
        "store": "web",
        "isStoreVersion": True,
        "isPremium": False,
        "isCoupon_active": False,
        "hideAds": False,
        "appCount": json.dumps({"adsFailed": 0, "adsLoaded": 0, "adsShowed": 0, "runCount": 1}),
        "mainServer": "https://main.fastconnections.online/api/live/livedrama/v13.0.0/",
    }
    if extra:
        payload.update(extra)
    return payload


def encrypt_drama_payload(payload):
    if len(DRAMA_AES_KEY.encode()) != 16:
        raise ValueError("Drama Live AES key must be exactly 16 bytes.")
    iv = secrets.token_bytes(16)
    plaintext = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    padding = 16 - (len(plaintext) % 16)
    plaintext += bytes([padding]) * padding
    process = subprocess.run(
        ["openssl", "enc", "-e", "-aes-128-cbc", "-K", DRAMA_AES_KEY.encode().hex(), "-iv", iv.hex(), "-nopad"],
        input=plaintext,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if process.returncode != 0:
        raise ValueError("Could not encrypt the Drama Live request.")
    return base64.b64encode(process.stdout).decode("ascii") + ":" + base64.b64encode(iv).decode("ascii")


def decrypt_drama_payload(raw_body):
    text = raw_body.decode("utf-8", errors="replace").strip()
    if not text:
        raise ValueError("Drama Live returned an empty response.")
    try:
        payload = json.loads(text)
        if isinstance(payload, (dict, list)):
            return payload
    except json.JSONDecodeError:
        pass
    if ":" not in text:
        raise ValueError("Drama Live response is missing the cipher:IV format.")
    cipher_text, iv_text = text.rsplit(":", 1)
    try:
        ciphertext = base64.b64decode(cipher_text, validate=True)
        iv = base64.b64decode(iv_text, validate=True)
    except Exception as error:
        raise ValueError("Drama Live response contains invalid base64 AES data.") from error
    if len(iv) != 16:
        raise ValueError("Drama Live response IV is not 16 bytes.")
    process = subprocess.run(
        ["openssl", "enc", "-d", "-aes-128-cbc", "-K", DRAMA_AES_KEY.encode().hex(), "-iv", iv.hex(), "-nopad"],
        input=ciphertext,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if process.returncode != 0:
        raise ValueError("Could not decrypt the Drama Live response.")
    padded = process.stdout
    if padded:
        padding = padded[-1]
        if 1 <= padding <= 16 and padded.endswith(bytes([padding]) * padding):
            padded = padded[:-padding]
    try:
        return json.loads(padded.decode("utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError("Drama Live decrypted payload is not valid JSON.") from error


def drama_post(url, payload):
    encoded = encrypt_drama_payload(payload)
    request = urllib.request.Request(
        url,
        data=encoded.encode("ascii"),
        headers={"Accept": "application/json", "Content-Type": "text/plain", "User-Agent": "OvaraPlus-Prototype/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return decrypt_drama_payload(response.read())


def drama_settings():
    payload = drama_post(DRAMA_SETTINGS_URL, drama_base_payload())
    if payload.get("result") != 0:
        raise ValueError(payload.get("message", {}).get("en", "Drama Live settings request failed."))
    settings = payload.get("settings", {})
    server = settings.get("serverSettingsModel", {})
    live_url = server.get("live_url") or DRAMA_LIVE_URL
    redirect_url = server.get("redirect_url") or DRAMA_REDIRECT_URL
    if live_url and not live_url.endswith("/"):
        live_url += "/"
    if redirect_url and not redirect_url.endswith("/"):
        redirect_url += "/"
    return live_url, redirect_url


def drama_live_catalog():
    live_url, _ = drama_settings()
    payload = drama_post(live_url + "glbt", drama_base_payload({"type": "tv", "topic": "hot_now"}))
    if payload.get("result") != 0:
        raise ValueError(payload.get("message", {}).get("en", "Drama Live catalog request failed."))
    entries = payload.get("live")
    if not isinstance(entries, list):
        raise ValueError("Drama Live glbt response does not contain a live array.")

    normalized = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        title = entry.get("name") or entry.get("title") or entry.get("channel_name")
        channel_id = entry.get("id_live") or entry.get("id") or entry.get("name")
        if not title or not channel_id:
            continue
        category = str(entry.get("id_topic") or "Live TV")[:60]
        description = "Drama Live channel"
        poster = valid_image_url(entry.get("img_url") or entry.get("image") or entry.get("logo"))
        country = infer_country(
            channel_id,
            title,
            entry.get("country_name") or entry.get("countryName") or entry.get("country_code") or entry.get("country"),
        )
        normalized.append((
            str(channel_id)[:120], str(title)[:200], category, description, json.dumps([]),
            "live", country, poster, 1,
        ))
    if not normalized:
        raise ValueError("Drama Live sync found no usable live channels.")
    return normalized


def normalized_channel_title(title):
    value = str(title or "").strip().casefold()
    value = re.sub(r"^\s*(?:\[[^\]]+\]\s*)?(?:live\s*hd|hd\s*live)\s*[:|–—-]?\s*", "", value)
    value = re.sub(r"\s*[\[(]?\b(?:4k|uhd|fhd|hd|sd|720p|1080p|2160p)\b[\])]?\s*$", "", value)
    return " ".join(re.sub(r"[^\w]+", " ", value, flags=re.UNICODE).split())


def server_identity(server):
    if not isinstance(server, dict):
        return str(server or "")
    if server.get("provider") and server.get("ref"):
        return "|".join(
            str(server.get(key) or "")
            for key in ("provider", "ref", "api_base", "host", "detail")
        )
    return server_playback_url(server) or str(server.get("url") or "")


def renumber_servers(servers):
    numbered = []
    for index, server in enumerate(servers or [], start=1):
        if not isinstance(server, dict):
            continue
        row = dict(server)
        row["name"] = f"Server {index}"
        numbered.append(row)
    return numbered


def normalize_all_server_names(db):
    updated = 0
    for row in db.execute("SELECT id, servers_json FROM content"):
        try:
            servers = json.loads(row["servers_json"] or "[]")
        except json.JSONDecodeError:
            continue
        numbered = renumber_servers(servers)
        if numbered != servers:
            db.execute("UPDATE content SET servers_json = ? WHERE id = ?", (json.dumps(numbered), row["id"]))
            updated += 1
    return updated


def merge_server_lists(current, incoming, max_servers=10):
    merged = [s for s in (current or []) if isinstance(s, dict)]
    seen = {server_identity(server) for server in merged if server_identity(server)}
    for server in incoming or []:
        if not isinstance(server, dict):
            continue
        if len(merged) >= max_servers:
            break
        ident = server_identity(server)
        if ident and ident in seen:
            continue
        if ident:
            seen.add(ident)
        merged.append(server)
    return renumber_servers(merged[:max_servers])


def playlist_channel_keys(tvg_id, title, country):
    keys = []
    if tvg_id:
        normalized_id = str(tvg_id).strip().casefold()
        normalized_id = re.sub(r"@(sd|hd|fhd|uhd|4k|8k|720p|1080p|2160p)$", "", normalized_id)
        if normalized_id:
            keys.append("id:" + normalized_id)
    title_key = normalized_channel_title(title)
    if title_key:
        keys.append("title:" + str(country or "").casefold() + ":" + title_key)
    return keys


def parse_m3u_attributes(value):
    return {
        key.lower(): item.replace(r'\"', '"').replace(r"\\", "\\")
        for key, item in re.findall(r'([A-Za-z0-9_-]+)="((?:\\.|[^"])*)"', value)
    }


def split_extinf(line):
    quoted = False
    escaped = False
    for index, character in enumerate(line):
        if escaped:
            escaped = False
        elif character == "\\" and quoted:
            escaped = True
        elif character == '"':
            quoted = not quoted
        elif character == "," and not quoted:
            return line[:index], line[index + 1:].strip()
    return line, ""


PLUTO_STITCH_RE = re.compile(
    r"^https?://[a-z0-9.-]*pluto\.tv/v2/stitch/hls/channel/([0-9a-f]{24})/master\.m3u8", re.IGNORECASE
)


def normalize_playlist_stream_url(url):
    """Rewrite Pluto stitch URLs carrying a dead `jwt=******` placeholder to a live redirector."""
    match = PLUTO_STITCH_RE.match(url)
    if match:
        return "https://jmp2.uk/plu-" + match.group(1).lower() + ".m3u8"
    return url


def parse_iptv_org_playlist(playlist_text):
    if not playlist_text.lstrip("\ufeff \r\n").startswith("#EXTM3U"):
        raise ValueError("IPTV-org did not return an M3U playlist.")

    entries = []
    pending = None
    pending_headers = {}
    pending_group = ""
    for raw_line in playlist_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            metadata, title = split_extinf(line[len("#EXTINF:"):])
            pending = {"attributes": parse_m3u_attributes(metadata), "title": title}
            pending_headers = {}
            pending_group = ""
            continue
        if pending is None:
            continue
        if line.startswith("#EXTVLCOPT:"):
            option = line[len("#EXTVLCOPT:"):]
            key, separator, value = option.partition("=")
            if separator and key == "http-referrer":
                pending_headers["Referer"] = value[:2048]
            elif separator and key == "http-user-agent":
                pending_headers["User-Agent"] = value[:512]
            continue
        if line.startswith("#EXTGRP:"):
            pending_group = line[len("#EXTGRP:"):].strip()
            continue
        if line.startswith("#"):
            continue

        parsed_url = urlparse(line)
        attributes = pending["attributes"]
        title = attributes.get("tvg-name") or pending["title"]
        if (
            title
            and parsed_url.scheme in ("http", "https")
            and parsed_url.hostname
            and not parsed_url.username
            and not parsed_url.password
        ):
            stream_url = normalize_playlist_stream_url(line)
            tvg_id = attributes.get("tvg-id", "").strip()
            country_match = re.search(r"\.([a-z]{2})(?:@|$)", tvg_id, re.IGNORECASE)
            country = infer_country(
                tvg_id,
                title,
                COUNTRY_NAMES.get(country_match.group(1).upper(), country_match.group(1).upper()) if country_match else "",
            )
            group = (attributes.get("group-title") or pending_group or "Live TV").strip()[:60]
            poster = valid_image_url(attributes.get("tvg-logo"))
            identity = playlist_channel_keys(tvg_id, title, country)
            if identity:
                entries.append({
                    "id": tvg_id,
                    "title": title[:200],
                    "category": group,
                    "country": country,
                    "poster_url": poster,
                    "url": stream_url[:4096],
                    "headers": dict(pending_headers),
                    "keys": identity,
                })
        pending = None
        pending_headers = {}
        pending_group = ""

    if not entries:
        raise ValueError("IPTV-org playlist contains no usable channels.")

    merged = []
    by_key = {}
    seen_urls = set()
    for entry in entries:
        match = next((by_key[key] for key in entry["keys"] if key in by_key), None)
        if match is None:
            identity = next((key for key in entry["keys"] if key.startswith("id:")), entry["keys"][0])
            digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
            if m3u_radio._is_radio_group(entry["category"], entry["title"]):
                entry["content_id"] = "radio-iptv-" + digest
                entry["category"] = (
                    "Radio · " + str(entry["category"])[:50]
                    if entry.get("category")
                    else "Radio"
                )
            else:
                entry["content_id"] = "iptvorg-" + digest
            entry["servers"] = []
            merged.append(entry)
            match = entry
        for key in entry["keys"]:
            by_key[key] = match
        url_key = entry["url"]
        if url_key not in seen_urls and len(match["servers"]) < 10:
            seen_urls.add(url_key)
            match["servers"].append({
                "name": "Server " + str(len(match["servers"]) + 1),
                "source_url": entry["url"],
                "headers": entry["headers"],
            })

    for entry in merged:
        entry["servers"] = renumber_servers(entry["servers"])

    normalized = [
        (
            entry["content_id"],
            entry["title"],
            entry["category"],
            "Synced from a public playlist.",
            json.dumps(entry["servers"]),
            "live",
            entry["country"],
            entry["poster_url"],
            1,
        )
        for entry in merged
    ]
    return normalized, len(entries) - len(merged)


def _fetch_playlist_text(url, timeout=90):
    request = urllib.request.Request(
        url,
        headers={"Accept": "audio/x-mpegurl, application/vnd.apple.mpegurl, text/plain", "User-Agent": "OvaraPlus-Prototype/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.URLError as error:
        raise ValueError("Could not reach playlist: " + str(error.reason)) from error
    try:
        return body.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("Playlist is not valid UTF-8: " + url) from error


IPTV_FETCH_WORKERS = 8


def _fetch_playlist_with_retry(url, attempts=3):
    """iptv-org rate-limits bursts with 429, so back off and try again."""
    last = None
    for attempt in range(attempts):
        try:
            return _fetch_playlist_text(url)
        except ValueError as error:
            last = error
            if "429" not in str(error) and "Too Many" not in str(error):
                break
            time.sleep(1.5 * (attempt + 1))
    raise last


def iptv_org_catalog():
    merged = []
    seen_ids = set()
    parse_skipped = 0
    sources = 0
    urls = catalog_sources.iptv_playlist_urls()
    # Fetching ~300 playlists one at a time takes many minutes; the sources are
    # independent hosts, so pull them in parallel and merge in a stable order.
    with ThreadPoolExecutor(max_workers=IPTV_FETCH_WORKERS) as pool:
        fetched = list(pool.map(lambda url: _fetch_playlist_with_retry(url), urls))
    for url, playlist_text in zip(urls, fetched):
        if not playlist_text.lstrip("\ufeff \r\n").startswith("#EXTM3U"):
            print(f"[iptv-sync] skip {url}: not an M3U playlist", flush=True)
            continue
        try:
            normalized, duplicates = parse_iptv_org_playlist(playlist_text)
        except ValueError as error:
            print(f"[iptv-sync] skip {url}: {error}", flush=True)
            continue
        sources += 1
        parse_skipped += duplicates
        for row in normalized:
            content_id = row[0]
            if content_id in seen_ids:
                continue
            seen_ids.add(content_id)
            merged.append(row)
    if not merged:
        raise ValueError("No IPTV playlists could be imported.")
    print(f"[iptv-sync] merged {len(merged)} channels from {sources} playlist(s)", flush=True)
    return merged, parse_skipped


def _servers_have_playable_url(servers_json):
    try:
        servers = json.loads(servers_json or "[]")
    except (TypeError, json.JSONDecodeError):
        return False
    if not isinstance(servers, list) or not servers:
        return False
    for server in servers:
        if not isinstance(server, dict):
            continue
        if server_playback_url(server):
            return True
    return False


def merge_playlist_catalog(db, normalized, duplicates=0):
    existing = db.execute(
        "SELECT id, title, country, servers_json FROM content WHERE content_type = 'live'"
    ).fetchall()
    existing_ids = {row["id"] for row in existing}
    existing_by_id = {row["id"]: row for row in existing}
    existing_names = {
        (str(row["country"] or "").casefold(), normalized_channel_title(row["title"])): row["id"]
        for row in existing
        if normalized_channel_title(row["title"])
    }
    imported = 0
    repaired = 0
    for record in normalized:
        content_id, title, category, description, servers_json, content_type, country, poster_url, enabled = record
        name_key = (str(country or "").casefold(), normalized_channel_title(title))
        existing_id = content_id if content_id in existing_ids else existing_names.get(name_key)
        if existing_id:
            duplicates += 1
            existing_row = existing_by_id.get(existing_id)
            if existing_row:
                try:
                    current_servers = json.loads(existing_row["servers_json"] or "[]")
                except json.JSONDecodeError:
                    current_servers = []
                try:
                    incoming_servers = json.loads(servers_json or "[]")
                except json.JSONDecodeError:
                    incoming_servers = []
                merged_servers = merge_server_lists(current_servers, incoming_servers)
                update_servers = merged_servers != current_servers
                if not update_servers and not _servers_have_playable_url(existing_row["servers_json"]):
                    update_servers = _servers_have_playable_url(servers_json)
                    if update_servers:
                        merged_servers = renumber_servers(incoming_servers)
                if update_servers:
                    db.execute(
                        """UPDATE content SET servers_json = ?, category = ?, poster_url = COALESCE(NULLIF(poster_url, ''), ?),
                           description = COALESCE(NULLIF(description, ''), ?) WHERE id = ?""",
                        (json.dumps(merged_servers), category, poster_url, description, existing_id),
                    )
                    existing_by_id[existing_id] = {
                        **dict(existing_row),
                        "servers_json": json.dumps(merged_servers),
                    }
                    repaired += 1
            continue
        cursor = db.execute(
            """INSERT INTO content
               (id, title, category, description, servers_json, content_type, country, poster_url, enabled)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO NOTHING""",
            record,
        )
        if cursor.rowcount == 1:
            imported += 1
            existing_ids.add(content_id)
            existing_names[name_key] = content_id
            existing_by_id[content_id] = {
                "id": content_id,
                "title": title,
                "country": country,
                "servers_json": servers_json,
            }
    total = db.execute("SELECT COUNT(*) FROM content WHERE content_type = 'live'").fetchone()[0]
    return imported, duplicates, total, repaired


def sync_state_get(db, key, default=""):
    row = db.execute("SELECT value FROM sync_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def sync_state_set(db, key, value):
    db.execute(
        "INSERT INTO sync_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def system_admin_id(db):
    row = db.execute("SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1").fetchone()
    return row["id"] if row else None


def deploy_manifest_sources():
    sources = []
    if DEPLOY_MANIFEST_PATH:
        manifest_path = Path(DEPLOY_MANIFEST_PATH)
        if not manifest_path.is_absolute():
            manifest_path = ROOT / manifest_path
        if manifest_path.is_file():
            sources.append(("file", str(manifest_path)))
    manifest_url = os.environ.get("OVARA_MOVIES_SERIES_MANIFEST_URL", "").strip()
    if manifest_url:
        sources.append(("url", manifest_url))
    for url in catalog_sources.vod_manifest_urls():
        sources.append(("url", url))
    return sources


def load_deploy_manifest_payload(source_kind, source_value):
    if source_kind == "file":
        path = Path(source_value)
        return json.loads(path.read_text(encoding="utf-8"))
    if source_kind == "url":
        url = valid_public_url(source_value)
        if not url:
            raise ValueError("Movies/series manifest URL must be public HTTP or HTTPS.")
        request = urllib.request.Request(url, headers={"User-Agent": "OvaraPlus/1.0", "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as response:
           return json.loads(response.read().decode("utf-8"))
    raise ValueError("Unknown deploy manifest source.")


def import_manifest_payload(db, payload, admin_user_id=None, audit_action="Manifest import", force_content_type=None):
    # payload may already be a flat list of normalized entries from fetch_catalog_url.
    if isinstance(payload, list) and payload and all(isinstance(item, dict) and item.get("title") for item in payload[:5]):
       records = [(item, item.get("collection") or "") for item in payload]
    else:
        records = manifest_records(payload)
    imported = 0
    updated = 0
    skipped = 0
    movies = 0
    series = 0
    live = 0
    forced = force_content_type if force_content_type in CONTENT_TYPES else None
    insert_rows = []
    update_rows = []
    for index, (entry, collection) in enumerate(records):
        if not isinstance(entry, dict):
            entry = _normalize_entry(entry, index)
        if not isinstance(entry, dict):
            skipped += 1
            continue
        title = _entry_title(entry, index)
        if _is_junk_catalog_title(title):
            skipped += 1
            continue
        if forced:
            content_type = forced
        else:
            content_type = _auto_content_type(entry, collection)
        if content_type in ("movie", "series") and providers.is_vod_junk_item(entry):
            skipped += 1
            continue
        if content_type == "movie":
            movies += 1
        elif content_type == "series":
            series += 1
        else:
            live += 1
        category = str(
            entry.get("category") or entry.get("genre") or {"movie": "Movies", "series": "Series", "live": "Live TV"}[content_type]
        ).strip()[:60]
        country = normalize_country(entry.get("country") or entry.get("region") or "")
        poster_value = entry.get("poster_url") or entry.get("poster") or entry.get("thumbnail") or entry.get("image") or ""
        if isinstance(poster_value, dict):
            poster_value = poster_value.get("url") or poster_value.get("src") or ""
        poster_url = valid_public_url(poster_value) or valid_image_url(poster_value)
        description = str(entry.get("description") or entry.get("plot") or "")[:1000]
        servers = _extract_entry_servers(entry)
        release_year, imdb_rating, tmdb_rating, rating_votes, popularity = _catalog_metadata(entry, title)
        external_id = str(
            entry.get("id")
            or entry.get("imdb_id")
            or entry.get("imdbId")
            or entry.get("slug")
            or entry.get("url")
            or entry.get("stream_url")
            or ""
        ).strip()[:160]
        content_id = "media-" + hashlib.sha256(
            (content_type + ":" + (external_id or title.lower())).encode("utf-8")
        ).hexdigest()[:24]
        existing = db.execute("SELECT id FROM content WHERE id = ?", (content_id,)).fetchone()
        row = (
            title,
            category,
            description,
            json.dumps(servers),
            content_type,
            country,
            poster_url,
            release_year,
            imdb_rating,
            tmdb_rating,
            rating_votes,
            popularity,
            content_id,
        )
        if existing:
            update_rows.append(row)
            updated += 1
        else:
            insert_rows.append(
                (
                    content_id, title, category, description, json.dumps(servers), content_type,
                    country, poster_url, release_year, imdb_rating, tmdb_rating, rating_votes, popularity,
                )
            )
            imported += 1
        if len(insert_rows) >= 500:
            db.executemany(
                """INSERT INTO content
                   (id, title, category, description, servers_json, content_type, country, poster_url,
                    release_year, imdb_rating, tmdb_rating, rating_votes, popularity, enabled)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                insert_rows,
            )
            insert_rows.clear()
        if len(update_rows) >= 500:
            db.executemany(
                """UPDATE content SET title=?, category=?, description=?, servers_json=?,
                   content_type=?, country=?, poster_url=?,
                   release_year=COALESCE(NULLIF(?, 0), release_year),
                   imdb_rating=COALESCE(?, imdb_rating),
                   tmdb_rating=COALESCE(?, tmdb_rating),
                   rating_votes=MAX(rating_votes, ?),
                   popularity=COALESCE(?, popularity),
                   enabled=1 WHERE id=?""",
                update_rows,
            )
            update_rows.clear()
    if insert_rows:
        db.executemany(
            """INSERT INTO content
               (id, title, category, description, servers_json, content_type, country, poster_url,
                release_year, imdb_rating, tmdb_rating, rating_votes, popularity, enabled)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            insert_rows,
        )
    if update_rows:
        db.executemany(
            """UPDATE content SET title=?, category=?, description=?, servers_json=?,
               content_type=?, country=?, poster_url=?,
               release_year=COALESCE(NULLIF(?, 0), release_year),
               imdb_rating=COALESCE(?, imdb_rating),
               tmdb_rating=COALESCE(?, tmdb_rating),
               rating_votes=MAX(rating_votes, ?),
               popularity=COALESCE(?, popularity),
               enabled=1 WHERE id=?""",
            update_rows,
        )
    if admin_user_id:
        db.execute(
            "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                admin_user_id,
                "manifest-import",
                audit_action,
                f"Imported {imported}; updated {updated}; skipped {skipped}; movies {movies}; series {series}; live {live}",
                now_iso(),
            ),
        )
    return {
        "imported": imported,
        "updated": updated,
        "skipped": skipped,
        "movies": movies,
        "series": series,
        "live": live,
    }

def provider_title_key(title, content_type="movie", year=""):
    base = re.sub(r"[^\w]+", " ", str(title or "").casefold(), flags=re.UNICODE)
    base = re.sub(
        r"\b(?:4k|uhd|fhd|hd|sd|480p|720p|1080p|2160p|cam|hdcam|webrip|web-dl|bluray|brrip|xvid|x264|x265|hevc)\b",
        " ", base,
    )
    year_match = re.search(r"\b(?:19|20)\d{2}\b", str(year or "")) or re.search(r"\b(?:19|20)\d{2}\b", base)
    base = re.sub(r"\b(?:19|20)\d{2}\b", " ", base)
    return content_type + "|" + " ".join(base.split()) + "|" + (year_match.group(0) if year_match else "")


def _provider_title_identity(title, content_type="movie"):
    key = provider_title_key(title, content_type)
    return key.rsplit("|", 1)[0]


def _provider_record_year(title, servers=None, record_year=""):
    match = re.search(r"\b(?:19|20)\d{2}\b", str(record_year or ""))
    if not match:
        match = re.search(r"\b(?:19|20)\d{2}\b", str(title or ""))
    if not match:
        for server in servers or ():
            if isinstance(server, dict):
                match = re.search(r"\b(?:19|20)\d{2}\b", str(server.get("year") or ""))
                if match:
                    break
    return match.group(0) if match else ""


def reclassify_series_from_catalog(db):
    """Mark MovieBox rows as series when their subject id appears on /tv-series."""
    try:
        series_ids = providers.collect_series_subject_ids()
    except ValueError:
        series_ids = set()
    if not series_ids:
        return 0
    updated = 0
    for row in db.execute(
        "SELECT id, servers_json FROM content WHERE enabled = 1 AND content_type = 'movie'"
    ):
        try:
            servers = json.loads(row["servers_json"] or "[]")
        except json.JSONDecodeError:
            continue
        if not isinstance(servers, list):
            continue
        for server in servers:
            if not isinstance(server, dict):
                continue
            if server.get("provider") != "moviebox":
                continue
            ref = str(server.get("ref") or "").strip()
            if ref and ref in series_ids:
                db.execute(
                    "UPDATE content SET content_type = 'series', category = CASE WHEN category IN ('', 'Movies') THEN 'Series' ELSE category END WHERE id = ?",
                    (row["id"],),
                )
                updated += 1
                break
    return updated


def repair_vod_catalog(db):
    """Hide junk VOD and move mis-tagged series out of Movies."""
    disabled = reclassified = 0
    rows = db.execute(
        "SELECT id, title, content_type, category FROM content WHERE enabled = 1 AND content_type IN ('movie', 'series')"
    ).fetchall()
    for row in rows:
        title = row["title"]
        if providers.is_vod_junk_item({"title": title, "category": row["category"]}):
            db.execute("UPDATE content SET enabled = 0 WHERE id = ?", (row["id"],))
            disabled += 1
            continue
        inferred = providers.infer_vod_content_type(title, row["content_type"])
        if inferred and inferred != row["content_type"]:
            category = row["category"] or ""
            if category in ("Movies", "Series", ""):
                category = "Series" if inferred == "series" else "Movies"
            db.execute(
                "UPDATE content SET content_type = ?, category = ? WHERE id = ?",
                (inferred, category[:60], row["id"]),
            )
            reclassified += 1
    return {"disabled_junk": disabled, "reclassified": reclassified}


def upsert_provider_records(db, records):
    """Merge provider rows. Duplicates collapse into one entry and their
    streams stack up as Server 1..N instead of creating new rows."""
    existing = {}
    for row in db.execute(
        "SELECT id, title, content_type, servers_json FROM content WHERE content_type != 'live'"
    ):
        try:
            row_servers = json.loads(row["servers_json"] or "[]")
        except json.JSONDecodeError:
            row_servers = []
        identity = _provider_title_identity(row["title"], row["content_type"])
        existing.setdefault(identity, []).append(
            (_provider_record_year(row["title"], row_servers), row)
        )
    added = merged = 0
    for record in records:
        content_type = record.get("content_type") or "movie"
        title = str(record.get("title") or "").strip()[:200]
        if not title or providers.is_vod_junk_item(record):
            continue
        incoming = _extract_entry_servers(record)
        if not incoming or all(
            str(server.get("provider") or "").casefold() in {"tmdb", "tvmaze"}
            for server in incoming
        ):
            continue
        release_year, imdb_rating, tmdb_rating, rating_votes, popularity = _catalog_metadata(record, title)
        year = str(release_year or _provider_record_year(title, incoming, record.get("year")))
        identity = _provider_title_identity(title, content_type)
        key = provider_title_key(title, content_type, year)
        poster = valid_public_url(record.get("poster_url"))
        genres_json = json.dumps(record.get("genres") or [])
        metadata_source = str(record.get("metadata_source") or "")[:32]
        metadata_status = str(record.get("metadata_status") or "")[:32]
        candidates = existing.get(identity, [])
        row = None
        matching_year = [candidate for candidate_year, candidate in candidates if candidate_year == year and year]
        if matching_year:
            row = matching_year[0]
        else:
            unknown_year = [candidate for candidate_year, candidate in candidates if not candidate_year]
            if len(unknown_year) == 1:
                row = unknown_year[0]
            elif not year and len(candidates) == 1:
                row = candidates[0][1]
        if row is None:
            explicit_id = str(record.get("id") or "").strip()[:160]
            if explicit_id:
                content_id = explicit_id
                known = db.execute(
                    "SELECT id, title, content_type, servers_json FROM content WHERE id = ?", (content_id,)
                ).fetchone()
                if known:
                    row = known
            else:
                content_id = "media-" + hashlib.sha256((content_type + ":" + key).encode("utf-8")).hexdigest()[:24]
        if row is None:
            db.execute(
                """INSERT INTO content
                   (id, title, category, description, servers_json, content_type, country, poster_url,
                    release_year, imdb_rating, tmdb_rating, rating_votes, popularity, enabled,
                    genres_json, metadata_source, metadata_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
                (content_id, title, str(record.get("category") or "Movies")[:60],
                 str(record.get("description") or "")[:1000], json.dumps(incoming), content_type,
                 normalize_country(record.get("country")), poster, release_year, imdb_rating,
                 tmdb_rating, rating_votes, popularity, genres_json, metadata_source, metadata_status),
            )
            fresh = db.execute(
                "SELECT id, title, content_type, servers_json FROM content WHERE id = ?", (content_id,)
            ).fetchone()
            if fresh:
                existing.setdefault(identity, []).append((year, fresh))
                added += 1
            continue
        current = [s for s in json.loads(row["servers_json"] or "[]") if isinstance(s, dict)]
        def server_identity(server):
            if server.get("provider") and server.get("ref"):
                return "|".join(
                    str(server.get(k) or "")
                    for k in ("provider", "ref", "api_base", "host")
                )
            return server.get("ref") or server_playback_url(server)

        seen = {server_identity(s) for s in current}
        for server in incoming:
            if len(current) >= 10:
                break
            ident = server_identity(server)
            if ident and ident not in seen:
                seen.add(ident)
                current.append(server)
        current = renumber_servers(current[:10])
        category = str(record.get("category") or ("Series" if content_type == "series" else "Movies"))[:60]
        description = str(record.get("description") or "")[:1000]
        if content_type == "series" and row["content_type"] == "movie":
            db.execute(
                """UPDATE content SET servers_json = ?, poster_url = COALESCE(NULLIF(poster_url, ''), ?),
                   description = COALESCE(NULLIF(description, ''), ?),
                   release_year = COALESCE(NULLIF(release_year, 0), ?),
                   imdb_rating = COALESCE(?, imdb_rating),
                   tmdb_rating = COALESCE(?, tmdb_rating),
                   rating_votes = MAX(rating_votes, ?),
                   popularity = COALESCE(?, popularity),
                   genres_json = CASE WHEN ? != '[]' THEN ? ELSE genres_json END,
                   metadata_source = CASE WHEN ? != '' THEN ? ELSE metadata_source END,
                   metadata_status = CASE WHEN ? != '' THEN ? ELSE metadata_status END,
                   content_type = 'series', category = ? WHERE id = ?""",
                (
                    json.dumps(current[:10]), poster, description, release_year, imdb_rating, tmdb_rating,
                    rating_votes, popularity, genres_json, genres_json, metadata_source, metadata_source,
                    metadata_status, metadata_status, category if category else "Series", row["id"],
                ),
            )
        else:
            db.execute(
                """UPDATE content SET servers_json = ?, poster_url = COALESCE(NULLIF(poster_url, ''), ?),
                   description = COALESCE(NULLIF(description, ''), ?),
                   release_year = COALESCE(NULLIF(release_year, 0), ?),
                   imdb_rating = COALESCE(?, imdb_rating),
                   tmdb_rating = COALESCE(?, tmdb_rating),
                   rating_votes = MAX(rating_votes, ?),
                   popularity = COALESCE(?, popularity),
                   genres_json = CASE WHEN ? != '[]' THEN ? ELSE genres_json END,
                   metadata_source = CASE WHEN ? != '' THEN ? ELSE metadata_source END,
                   metadata_status = CASE WHEN ? != '' THEN ? ELSE metadata_status END
                   WHERE id = ?""",
                (
                    json.dumps(current[:10]), poster, description, release_year, imdb_rating, tmdb_rating,
                    rating_votes, popularity, genres_json, genres_json, metadata_source, metadata_source,
                    metadata_status, metadata_status, row["id"],
                ),
            )
        merged += 1
    return added, merged


def sync_providers_into_db(db=None, admin_user_id=None):
    imported = 0
    merged_dupes = 0

    def ingest_batch(batch):
        nonlocal imported, merged_dupes
        if not batch:
            return
        with connect_db() as batch_db:
            added, dupes = upsert_provider_records(batch_db, batch)
            batch_db.commit()
        imported += added
        merged_dupes += dupes

    records = providers.collect(on_batch=ingest_batch)
    if not records and imported == 0 and merged_dupes == 0:
        raise ValueError("MovieBox returned no catalog records. Check the configured source and server logs.")
    def finalize(write_db):
        series_from_api = reclassify_series_from_catalog(write_db)
        repair = repair_vod_catalog(write_db)
        repair["series_from_catalog"] = series_from_api
        total = write_db.execute("SELECT COUNT(*) FROM content WHERE content_type != 'live' AND enabled = 1").fetchone()[0]
        series = write_db.execute(
            "SELECT COUNT(*) FROM content WHERE enabled = 1 AND content_type = 'series'"
        ).fetchone()[0]
        if admin_user_id:
            write_db.execute(
                "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    admin_user_id,
                    "provider-sync",
                    "MovieBox sync",
                    (
                        f"Added {imported}; merged {merged_dupes} duplicates; "
                        f"disabled_junk {repair['disabled_junk']}; reclassified {repair['reclassified']}; "
                        f"series {series}"
                    ),
                    now_iso(),
                ),
            )
        return total, repair, series

    if db is None:
        with connect_db() as write_db:
            total, repair, series = finalize(write_db)
            write_db.commit()
    else:
        total, repair, series = finalize(db)
    return {
        "imported": imported,
        "merged": merged_dupes,
        "total": total,
        "series": series,
        "repair": repair,
    }


def vod_catalog_size(db):
    return db.execute(
        "SELECT COUNT(*) FROM content WHERE enabled = 1 AND content_type IN ('movie', 'series')"
    ).fetchone()[0]


def catalog_item_from_row(row, include_servers):
    item = dict(row)
    if item.get("content_type") in ("movie", "series") and item.get("metadata_source") != "cinemeta":
        # Older imports and title-based lookups did not record rating provenance.
        item["imdb_rating"] = None
    item["tags"] = catalog_metadata.verified_genre_tags(item)
    servers_json = item.pop("servers_json")
    try:
        item["genres"] = json.loads(item.pop("genres_json", "[]") or "[]")
    except (TypeError, json.JSONDecodeError):
        item["genres"] = []
    if include_servers:
        try:
            item["servers"] = renumber_servers(json.loads(servers_json or "[]"))
        except json.JSONDecodeError:
            item["servers"] = []
    else:
        item["servers"] = []
    return item


RADIO_MATCH_SQL = (
    "(id LIKE 'radio-%' OR category LIKE 'Radio%' OR LOWER(category) LIKE '%radio%' "
    "OR (LOWER(category) IN ('music', 'news') AND LOWER(title) LIKE '%radio%') "
    "OR LOWER(title) GLOB '[0-9][0-9]fm' OR LOWER(title) GLOB '[0-9][0-9][0-9]fm' "
    "OR LOWER(title) GLOB '[0-9][0-9][0-9][0-9]fm' OR LOWER(title) LIKE '% fm' "
    "OR LOWER(title) LIKE '% am')"
)
LIVE_TV_EXCLUDE_RADIO_SQL = "NOT " + RADIO_MATCH_SQL
PLAYABLE_VOD_SOURCE_SQL = """
EXISTS (
    SELECT 1 FROM json_each(content.servers_json) AS vod_server
    WHERE COALESCE(json_extract(vod_server.value, '$.provider'), '') NOT IN ('tmdb', 'tvmaze')
      AND (
          COALESCE(json_extract(vod_server.value, '$.url'), '') != ''
          OR COALESCE(json_extract(vod_server.value, '$.source_url'), '') != ''
          OR COALESCE(json_extract(vod_server.value, '$.ref'), '') != ''
      )
)
"""

VERIFIED_VOD_METADATA_SQL = """
metadata_status = 'verified'
AND (
    CASE WHEN json_valid(genres_json) THEN
        CASE WHEN json_type(genres_json) = 'array' THEN json_array_length(genres_json) > 0 ELSE 0 END
        ELSE 0 END
    OR (content_type = 'series'
        AND id GLOB 'vod-tvmaze-[0-9]*' AND substr(id, 12) NOT GLOB '*[^0-9]*'
        AND CAST(substr(id, 12) AS INTEGER) IN (
            SELECT tm.tvmaze_id FROM tvmaze_metadata AS tm
            WHERE tm.imdb_id GLOB 'tt[0-9]*' AND substr(tm.imdb_id, 3) NOT GLOB '*[^0-9]*'
        ))
)
AND (
    (content_type = 'movie' AND metadata_source = 'wikidata' AND metadata_match_score BETWEEN 0.99 AND 1.0)
    OR (content_type IN ('movie', 'series') AND metadata_source = 'tmdb' AND COALESCE(tmdb_id, '') != '')
    OR (content_type = 'series'
        AND id GLOB 'vod-tvmaze-[0-9]*' AND substr(id, 12) NOT GLOB '*[^0-9]*')
    OR (content_type IN ('movie', 'series') AND metadata_source = 'cinemeta'
        AND id GLOB 'vod-imdb-tt[0-9]*' AND substr(id, 12) NOT GLOB '*[^0-9]*')
    OR (content_type IN ('movie', 'series') AND metadata_source = 'cinemeta'
        AND metadata_status = 'verified' AND id GLOB 'vod-archive-*')
)
"""

IMDB_IDENTIFIED_VOD_SQL = """
(
    (content_type = 'movie' AND EXISTS (
        SELECT 1 FROM wikidata_movie_metadata AS wm
        WHERE wm.content_id = content.id AND wm.title = content.title
          AND wm.release_year = content.release_year
          AND wm.status IN ('matched', 'no_supported_genre')
          AND wm.imdb_id GLOB 'tt[0-9]*' AND substr(wm.imdb_id, 3) NOT GLOB '*[^0-9]*'
    ))
    OR (content_type = 'series' AND metadata_status = 'verified'
        AND id GLOB 'vod-tvmaze-[0-9]*' AND substr(id, 12) NOT GLOB '*[^0-9]*'
        AND CAST(substr(id, 12) AS INTEGER) IN (
            SELECT tm.tvmaze_id FROM tvmaze_metadata AS tm
            WHERE tm.imdb_id GLOB 'tt[0-9]*' AND substr(tm.imdb_id, 3) NOT GLOB '*[^0-9]*'
        ))
    OR (content_type IN ('movie', 'series') AND metadata_source = 'cinemeta'
        AND id GLOB 'vod-imdb-tt[0-9]*' AND substr(id, 12) NOT GLOB '*[^0-9]*')
    OR (content_type IN ('movie', 'series') AND metadata_source = 'cinemeta'
        AND metadata_status = 'verified' AND id GLOB 'vod-archive-*')
    OR (content_type IN ('movie', 'series') AND metadata_source = 'cinemeta'
        AND metadata_status = 'verified' AND id GLOB 'media-*'
        AND EXISTS (
            SELECT 1 FROM json_each(content.servers_json) AS media_server
            WHERE COALESCE(json_extract(media_server.value, '$.ref'), '') GLOB 'tt[0-9]*'
        ))
    -- Archive.org and MovieBox imports carry no IMDb id, so they can never satisfy the
    -- branches above. A poster plus a real year is enough to render a usable card.
    OR (content_type = 'movie' AND id GLOB 'vod-archive-*'
        AND release_year >= 1900 AND COALESCE(poster_url, '') != '')
    OR (content_type = 'movie' AND id GLOB 'media-*'
        AND COALESCE(poster_url, '') != '')
)
"""


def verified_imdb_id(db, row):
    if row["metadata_source"] == "cinemeta" and re.fullmatch(r"vod-imdb-tt\d+", row["id"] or ""):
        return row["id"][len("vod-imdb-"):]
    if row["metadata_source"] == "cinemeta" and (row["id"] or "").startswith("media-"):
        for server in json.loads(row["servers_json"] or "[]"):
            ref = str(server.get("ref") or "")
            if re.fullmatch(r"tt\d+", ref):
                return ref
    if row["content_type"] == "movie":
        match = db.execute(
            """SELECT imdb_id FROM wikidata_movie_metadata
               WHERE content_id = ? AND title = ? AND release_year = ?
                 AND status IN ('matched', 'no_supported_genre')""",
            (row["id"], row["title"], row["release_year"]),
        ).fetchone()
    elif (row["content_type"] == "series" and row["metadata_status"] == "verified"
          and re.fullmatch(r"vod-tvmaze-\d+", row["id"] or "")):
        match = db.execute(
            "SELECT imdb_id FROM tvmaze_metadata WHERE tvmaze_id = ?",
            (int(row["id"][len("vod-tvmaze-"):]),),
        ).fetchone()
    else:
        return ""
    imdb_id = str(match["imdb_id"] or "") if match else ""
    return imdb_id if re.fullmatch(r"tt\d+", imdb_id) else ""


def verified_vod_shelf(db, content_type, page_size, page, genre="", sort="new", exclude=()):
    """Return saved-source titles whose verified genre tags can be displayed."""
    order_by = {
        "new": "release_year DESC, title COLLATE NOCASE, id",
        "popular": (
            "COALESCE(popularity, 0) DESC, COALESCE(rating_votes, 0) DESC, "
            "COALESCE(imdb_rating, -1) DESC, COALESCE(tmdb_rating, -1) DESC, "
            "release_year DESC, title COLLATE NOCASE, id"
        ),
    }.get(sort, "release_year DESC, title COLLATE NOCASE, id")
    seen_ids, seen_titles = recommendation_exclusions(exclude, content_type)
    cursor = db.execute(
        f"""SELECT * FROM content WHERE enabled = 1 AND content_type = ?
            AND ({VERIFIED_VOD_METADATA_SQL}) AND ({PLAYABLE_VOD_SOURCE_SQL})
            AND ({IMDB_IDENTIFIED_VOD_SQL}) AND release_year >= 1900
            ORDER BY {order_by}""",
        (content_type,),
    )
    skipped = 0
    items = []
    for row in cursor:
        item = catalog_item_from_row(row, False)
        content_id, identity = recommendation_item_identity(item, content_type)
        if content_id in seen_ids or identity in seen_titles:
            continue
        tags = item["tags"]
        if genre and not any(tag["value"].casefold() == genre.casefold() for tag in tags):
            continue
        if skipped < (page - 1) * page_size:
            skipped += 1
            continue
        items.append(item | {"content_id": row["id"], "year": row["release_year"],
                             "vote_average": row["tmdb_rating"], "search_query": row["title"]})
        seen_ids.add(content_id)
        seen_titles.add(identity)
        if len(items) == page_size:
            break
    return items


def genre_vod_shelves(db, content_type, genres, page_size, exclude=()):
    """One DB pass over verified titles, bucketed per genre.

    Returns {genre: [items]}; genres with no titles map to an empty list so
    the caller can skip those rows entirely.
    """
    buckets = {genre: [] for genre in genres}
    lowered = {genre.casefold(): genre for genre in genres}
    seen_ids, seen_titles = recommendation_exclusions(exclude, content_type)
    if not lowered:
        return buckets
    cursor = db.execute(
        f"""SELECT * FROM content WHERE enabled = 1 AND content_type = ?
            AND ({VERIFIED_VOD_METADATA_SQL}) AND ({PLAYABLE_VOD_SOURCE_SQL})
            AND ({IMDB_IDENTIFIED_VOD_SQL}) AND release_year >= 1900
            ORDER BY release_year DESC, title COLLATE NOCASE, id""",
        (content_type,),
    )
    for row in cursor:
        item = catalog_item_from_row(row, False)
        content_id, identity = recommendation_item_identity(item, content_type)
        if content_id in seen_ids or identity in seen_titles:
            continue
        matched = {tag["value"].casefold() for tag in item["tags"]} & set(lowered)
        if not matched:
            continue
        payload = item | {"content_id": row["id"], "year": row["release_year"],
                          "vote_average": row["tmdb_rating"], "search_query": row["title"]}
        for genre in genres:
            bucket = buckets[genre]
            if genre.casefold() in matched and len(bucket) < page_size:
                bucket.append(payload)
                seen_ids.add(content_id)
                seen_titles.add(identity)
                break
        if all(len(bucket) >= page_size for bucket in buckets.values()):
            break
    return buckets


def recommendation_item_identity(item, content_type):
    content_id = str(item.get("id") or item.get("content_id") or "")
    identity = provider_title_key(
        item.get("title"),
        item.get("content_type") or content_type,
        item.get("release_year") or item.get("year") or "",
    )
    return content_id, identity


def recommendation_exclusions(items, content_type):
    seen_ids = set()
    seen_titles = set()
    for item in items or []:
        content_id, identity = recommendation_item_identity(item, content_type)
        if content_id:
            seen_ids.add(content_id)
        seen_titles.add(identity)
    return seen_ids, seen_titles


def deduplicate_recommendation_rows(rows):
    """Keep a title in its first shelf only, using id and title/year identity."""
    seen_ids = set()
    seen_titles = set()
    unique_rows = []
    for row in rows:
        items = []
        for item in row.get("items") or []:
            content_id, identity = recommendation_item_identity(item, item.get("content_type") or "movie")
            if (content_id and content_id in seen_ids) or identity in seen_titles:
                continue
            if content_id:
                seen_ids.add(content_id)
            seen_titles.add(identity)
            items.append(item)
        if items or row.get("note"):
            unique_rows.append(row | {"items": items})
    return unique_rows


_VOD_RECOMMENDATION_CACHE = {}
_VOD_RECOMMENDATION_CACHE_LOCK = threading.Lock()
_VOD_RECOMMENDATION_REFRESHING = set()
_VOD_RECOMMENDATION_CACHE_TTL = 300


def build_vod_recommendations(kind, page_size, page, genre):
    with closing(connect_db(timeout=8)) as db:
        new_items = verified_vod_shelf(db, kind, page_size, page, genre, sort="new")
        new_row = {
            "id": "new", "title": "New", "sort": "Booming right now",
            "items": new_items,
        }
        if not new_items:
            new_row["note"] = "No verified titles in this row yet; the background catalog sync updates it automatically."
        popular_items = verified_vod_shelf(
            db, kind, page_size, page, genre,
            sort="popular", exclude=new_items,
        )
        popular_row = {
            "id": "popular", "title": "Popular", "sort": "Top of the top worldwide",
            "items": popular_items,
        }
        if not popular_items:
            popular_row["note"] = "No additional verified titles in this row yet; the background catalog sync updates it automatically."
        genre_filters = SERIES_GENRE_FILTERS if kind == "series" else MOVIE_GENRE_FILTERS
        buckets = genre_vod_shelves(
            db, kind, genre_filters, page_size, exclude=new_items + popular_items,
        )
    rows = [new_row, popular_row]
    for shelf_genre in genre_filters:
        items = buckets.get(shelf_genre) or []
        if items:
            rows.append({"id": f"genre-{shelf_genre}", "title": shelf_genre,
                         "sort": f"Best {shelf_genre} titles", "items": items})
    rows = deduplicate_recommendation_rows(rows)
    popular_row = next((row for row in rows if row["id"] == "popular"), popular_row)
    return {"source": "catalog", "items": popular_row["items"], "rows": rows}


def _refresh_vod_recommendation_cache(key, kind, page_size, page, genre):
    try:
        payload = build_vod_recommendations(kind, page_size, page, genre)
    except sqlite3.Error as error:
        print(f"[recommendations] cache refresh failed for {kind}: {error}", flush=True)
    else:
        with _VOD_RECOMMENDATION_CACHE_LOCK:
            if len(_VOD_RECOMMENDATION_CACHE) >= 64 and key not in _VOD_RECOMMENDATION_CACHE:
                oldest = min(_VOD_RECOMMENDATION_CACHE, key=lambda cache_key: _VOD_RECOMMENDATION_CACHE[cache_key]["ts"])
                del _VOD_RECOMMENDATION_CACHE[oldest]
            _VOD_RECOMMENDATION_CACHE[key] = {"ts": time.monotonic(), "payload": payload}
    finally:
        with _VOD_RECOMMENDATION_CACHE_LOCK:
            _VOD_RECOMMENDATION_REFRESHING.discard(key)


def cached_vod_recommendations(kind, page_size, page, genre):
    key = (str(DATABASE), kind, page_size, page, genre.casefold())
    with _VOD_RECOMMENDATION_CACHE_LOCK:
        cached = _VOD_RECOMMENDATION_CACHE.get(key)
        if cached:
            if (time.monotonic() - cached["ts"] >= _VOD_RECOMMENDATION_CACHE_TTL
                    and key not in _VOD_RECOMMENDATION_REFRESHING):
                _VOD_RECOMMENDATION_REFRESHING.add(key)
                threading.Thread(
                    target=_refresh_vod_recommendation_cache,
                    args=(key, kind, page_size, page, genre),
                    name=f"vod-recommendations-{kind}",
                    daemon=True,
                ).start()
            return cached["payload"]
    payload = build_vod_recommendations(kind, page_size, page, genre)
    with _VOD_RECOMMENDATION_CACHE_LOCK:
        if len(_VOD_RECOMMENDATION_CACHE) >= 64:
            oldest = min(_VOD_RECOMMENDATION_CACHE, key=lambda cache_key: _VOD_RECOMMENDATION_CACHE[cache_key]["ts"])
            del _VOD_RECOMMENDATION_CACHE[oldest]
        _VOD_RECOMMENDATION_CACHE[key] = {"ts": time.monotonic(), "payload": payload}
    return payload


def _warm_vod_recommendation_shelves():
    for kind in ("movie", "series"):
        try:
            cached_vod_recommendations(kind, 12, 1, "")
        except sqlite3.Error as error:
            print(f"[recommendations] startup warm failed for {kind}: {error}", flush=True)


def catalog_view_filters(section):
    section = (section or "live").strip().lower()
    if section == "radio":
        return "live", True, False
    if section in ("movie", "movies"):
        return "movie", False, False
    if section == "series":
        return "series", False, False
    return "live", False, True


def repair_radio_live_separation(db):
    """Move obvious radio rows out of the Live TV bucket."""
    rows = db.execute(
        "SELECT id, title, category FROM content WHERE enabled = 1 AND content_type = 'live'"
    ).fetchall()
    fixed = 0
    for row in rows:
        category_text = str(row["category"] or "")
        if str(row["id"]).startswith("radio-"):
            continue
        if not (
            m3u_radio._is_radio_group(category_text, row["title"])
            or "radio" in category_text.casefold()
        ):
            continue
        tag = str(row["category"] or "Station")[:50]
        category = ("Radio · " + tag) if not str(row["category"] or "").startswith("Radio") else row["category"]
        new_id = row["id"]
        if not str(row["id"]).startswith("radio-"):
            digest = hashlib.sha256(str(row["id"]).encode("utf-8")).hexdigest()[:24]
            new_id = "radio-iptv-" + digest
        conflict = db.execute("SELECT id FROM content WHERE id = ?", (new_id,)).fetchone()
        if conflict and conflict["id"] != row["id"]:
            db.execute("UPDATE content SET enabled = 0 WHERE id = ?", (row["id"],))
            fixed += 1
            continue
        db.execute(
            "UPDATE content SET id = ?, category = ? WHERE id = ?",
            (new_id, str(category)[:60], row["id"]),
        )
        fixed += 1
    return fixed


def _live_server_url(servers_json):
    try:
        servers = json.loads(servers_json or "[]")
    except (ValueError, TypeError):
        return ""
    for server in servers:
        if not isinstance(server, dict):
            continue
        url = str(server.get("source_url") or server.get("url") or "").strip()
        if url:
            return url
    return ""


def _probe_live_url(url):
    """Return (status, code) for one stream URL. `ok` means bytes arrived."""
    if not url:
        return "bad", "nourl"
    last = ""
    for _ in range(2):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": LIVE_PROBE_UA, "Accept": "*/*"}
            )
            with urllib.request.urlopen(request, timeout=LIVE_PROBE_TIMEOUT, context=LIVE_PROBE_SSL) as response:
                response.read(2048)
                return "ok", str(getattr(response, "status", 200))
        except urllib.error.HTTPError as error:
            last = str(error.code)
            if error.code and error.code < 500:
                return "bad", last
        except Exception as error:  # noqa: BLE001 - any transport failure is a dead stream
            last = type(error).__name__
        time.sleep(0.4)
    return "bad", last


def probe_live_channels(db, limit=None, only_unprobed=False):
    """Probe live rows with no verdict yet (or a stale one), then prune failures.

    The pruner can only act on rows that carry a `live_probe` entry, so newly
    imported channels stayed invisible to it. This sweep closes that gap: it
    probes the backlog in bounded batches and records the verdict. Rows that
    were never probed come first, then the oldest verdicts, so a channel that
    died since its last check is caught on the next pass.
    """
    limit = LIVE_PROBE_BATCH if limit is None else limit
    stale_before = int(time.time()) - max(60, LIVE_PROBE_STALE_SECONDS)
    condition = "p.id IS NULL" if only_unprobed else "(p.id IS NULL OR p.ts < ?)"
    params = (limit,) if only_unprobed else (stale_before, limit)
    rows = db.execute(
        f"""SELECT c.id, c.servers_json FROM content c
            LEFT JOIN live_probe p ON p.id = c.id
            WHERE c.content_type = 'live' AND {condition}
            ORDER BY c.enabled DESC, COALESCE(p.ts, 0) ASC
            LIMIT ?""",
        params,
    ).fetchall()
    if not rows:
        return {"probed": 0, "ok": 0, "bad": 0, "pruned": 0, "restored": 0}

    def work(row):
        url = _live_server_url(row["servers_json"])
        if not url:
            return row["id"], "bad", "nourl"
        return row["id"], *_probe_live_url(url)

    results = []
    with ThreadPoolExecutor(max_workers=max(1, LIVE_PROBE_WORKERS)) as pool:
        for content_id, status, code in pool.map(work, rows):
            results.append((content_id, status, code))

    stamp = int(time.time())
    db.executemany(
        "INSERT INTO live_probe (id, status, code, ts) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET status = excluded.status, code = excluded.code, ts = excluded.ts",
        [(content_id, status, code, stamp) for content_id, status, code in results],
    )
    db.commit()
    pruned, restored = prune_dead_live_channels(db)
    db.commit()
    ok = sum(1 for _, status, _ in results if status == "ok")
    return {
        "probed": len(results),
        "ok": ok,
        "bad": len(results) - ok,
        "pruned": pruned,
        "restored": restored,
    }


def run_live_probe_sweep():
    """Drain the unprobed backlog, then keep sweeping on a slow cadence."""
    if not LIVE_PROBE_LOCK.acquire(blocking=False):
        return {"skipped": True}
    try:
        totals = {"probed": 0, "ok": 0, "bad": 0, "pruned": 0, "restored": 0}
        # Phase 1: everything that has never been checked.
        while True:
            with connect_db() as db:
                result = probe_live_channels(db, only_unprobed=True)
            for key in totals:
                totals[key] += result[key]
            print("[live-probe]", json.dumps(result), flush=True)
            if result["probed"] < LIVE_PROBE_BATCH:
                break
        # Phase 2: the oldest verdicts, so channels that died since are caught.
        with connect_db() as db:
            result = probe_live_channels(db)
        for key in totals:
            totals[key] += result[key]
        with connect_db() as db:
            sync_state_set(db, "live_probe_last_at", now_iso())
            sync_state_set(db, "live_probe_last_summary", json.dumps(totals))
            db.commit()
        print("[live-probe] sweep done:", json.dumps(totals), flush=True)
        return totals
    except Exception as error:  # noqa: BLE001 - a failed sweep must not kill the loop
        print("[live-probe] failed:", error, flush=True)
        return {"error": str(error)}
    finally:
        LIVE_PROBE_LOCK.release()


def live_probe_forever():
    run_live_probe_sweep()
    interval = max(15, LIVE_PROBE_INTERVAL_MINUTES) * 60
    while True:
        time.sleep(interval)
        run_live_probe_sweep()


def start_live_probe_background():
    if not LIVE_PROBE_ON_START:
        return
    threading.Thread(target=live_probe_forever, name="live-probe", daemon=True).start()
    print("[live-probe] sweep scheduled.", flush=True)


def prune_dead_live_channels(db):
    """Disable live rows whose probed stream never answered, re-enable recovered ones.

    `live_probe` holds one row per content id, written by the liveness sweep.
    Rows that were never probed are left alone, so this is safe to re-run.
    """
    pruned = 0
    for row in db.execute(
        """SELECT c.id FROM content c
           JOIN live_probe p ON p.id = c.id
           WHERE c.content_type = 'live' AND c.enabled = 1 AND p.status = 'bad'"""
    ).fetchall():
        db.execute("UPDATE content SET enabled = 0 WHERE id = ?", (row["id"],))
        pruned += 1
    restored = 0
    for row in db.execute(
        """SELECT c.id FROM content c
           JOIN live_probe p ON p.id = c.id
           WHERE c.content_type = 'live' AND c.enabled = 0 AND p.status = 'ok'"""
    ).fetchall():
        db.execute("UPDATE content SET enabled = 1 WHERE id = ?", (row["id"],))
        restored += 1
    return pruned, restored


def normalize_stored_countries(db):
    updated = 0
    for row in db.execute("SELECT id, country FROM content WHERE country IS NOT NULL AND country != ''"):
        raw = str(row["country"] or "").strip()
        if not raw:
            continue
        full = normalize_country(raw)
        if full and full != raw:
            db.execute("UPDATE content SET country = ? WHERE id = ?", (full[:80], row["id"]))
            updated += 1
    return updated


def detect_client_country(handler):
    for header in ("CF-IPCountry", "CloudFront-Viewer-Country", "X-Country-Code", "X-Appengine-Country"):
        raw = str(handler.headers.get(header) or "").strip().upper()
        if len(raw) == 2 and raw not in ("XX", "T1"):
            name = normalize_country(raw)
            if name:
                return name
    return ""


_TVMAZE_SHOW_CACHE = {}


def fetch_tvmaze_show_id(title):
    cleaned = re.sub(r"\s*\(\d{4}\)\s*$", "", str(title or "")).strip()
    if not cleaned:
        return ""
    key = cleaned.lower()
    if key in _TVMAZE_SHOW_CACHE:
        return _TVMAZE_SHOW_CACHE[key]
    url = "https://api.tvmaze.com/search/shows?" + urllib.parse.urlencode({"q": cleaned})
    request = urllib.request.Request(url, headers={"User-Agent": "OvaraPlus/1.0", "Accept": "application/json"})
    show_id = ""
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read(2 * 1024 * 1024).decode("utf-8", errors="replace"))
        if isinstance(payload, list) and payload:
            show = (payload[0] or {}).get("show") or {}
            show_id = str(show.get("id") or "")
    except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, TimeoutError, ValueError):
        show_id = ""
    if len(_TVMAZE_SHOW_CACHE) > 500:
        _TVMAZE_SHOW_CACHE.clear()
    _TVMAZE_SHOW_CACHE[key] = show_id
    return show_id


def fetch_tvmaze_episodes(show_id):
    url = f"https://api.tvmaze.com/shows/{urllib.parse.quote(str(show_id))}/episodes"
    request = urllib.request.Request(url, headers={"User-Agent": "OvaraPlus/1.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            payload = json.loads(response.read(4 * 1024 * 1024).decode("utf-8", errors="replace"))
    except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, TimeoutError) as error:
        raise ValueError("Could not load episodes from TVMaze.") from error
    episodes = []
    for row in payload or []:
        if not isinstance(row, dict):
            continue
        season = int(row.get("season") or 1)
        number = int(row.get("number") or 1)
        name = str(row.get("name") or f"Episode {number}")[:200]
        episodes.append({"season": season, "episode": number, "title": name})
    episodes.sort(key=lambda item: (item["season"], item["episode"]))
    return episodes


def content_is_live_stream(content_id, content_type):
    if str(content_type) == "live":
        return True
    cid = str(content_id or "")
    return cid.startswith("radio-") or cid.startswith("radio.")


def catalog_movie_picks(db, limit=16, query=""):
    """Return only quality-gated local titles when live TMDB discovery is unavailable."""
    limit = max(1, min(int(limit or 16), 40))
    cleaned = str(query or "").replace("%", "").replace("_", "").strip()
    _total, rows = fetch_catalog_page(
        db, content_type="movie", offset=0, limit=limit, query=cleaned,
    )
    items = []
    for row in rows:
        blob = f"{row['title']} {row['description'] or ''}"
        year_match = re.search(r"\b(?:18|19|20|21)\d{2}\b", blob)
        items.append({
            "content_id": row["id"],
            "title": row["title"],
            "year": row["release_year"] or (year_match.group(0) if year_match else ""),
            "imdb_rating": row["imdb_rating"],
            "vote_average": row["tmdb_rating"],
            "rating_votes": row["rating_votes"],
            "popularity": row["popularity"],
            "overview": (row["description"] or "")[:400],
            "poster_url": row["poster_url"] or "",
            "search_query": row["title"],
        })
    return {"source": "catalog", "items": items}


def catalog_series_picks(db, limit=16, query=""):
    limit = max(1, min(int(limit or 16), 40))
    cleaned = str(query or "").replace("%", "").replace("_", "").strip()
    _total, rows = fetch_catalog_page(
        db, content_type="series", offset=0, limit=limit, query=cleaned,
    )
    items = []
    for row in rows:
        blob = f"{row['title']} {row['description'] or ''}"
        year_match = re.search(r"\b(?:18|19|20|21)\d{2}\b", blob)
        items.append({
            "content_id": row["id"],
            "title": row["title"],
            "year": row["release_year"] or (year_match.group(0) if year_match else ""),
            "imdb_rating": row["imdb_rating"],
            "vote_average": row["tmdb_rating"],
            "rating_votes": row["rating_votes"],
            "popularity": row["popularity"],
            "overview": (row["description"] or "")[:400],
            "poster_url": row["poster_url"] or "",
            "search_query": row["title"],
        })
    return {"source": "catalog", "kind": "series", "items": items}


def attach_catalog_ids(db, items, content_type):
    for item in items or []:
        if not isinstance(item, dict) or item.get("content_id"):
            continue
        title = str(item.get("title") or "").strip()
        if len(title) < 2:
            continue
        row = db.execute(
            """SELECT id FROM content
               WHERE enabled = 1 AND content_type = ? AND title = ?
               LIMIT 1""",
            (content_type, title[:200]),
        ).fetchone()
        if row:
            item["content_id"] = row["id"]


def vod_catalog_order_sql(content_type, query=""):
    """Newest titles first, with TMDB popularity and ratings ranking each year."""
    if content_type not in ("movie", "series"):
        return "content_type, country, title", []
    recency = "COALESCE(NULLIF(release_year, 0), 0) DESC"
    ratings = (
        "COALESCE(popularity, 0) DESC, COALESCE(rating_votes, 0) DESC, "
        "COALESCE(imdb_rating, -1) DESC, COALESCE(tmdb_rating, -1) DESC"
    )
    order_params = []
    q = str(query or "").strip()
    if q:
        like = "%" + q.replace("%", "").replace("_", "")[:120] + "%"
        order_sql = (
            f"CASE WHEN title LIKE ? THEN 0 WHEN description LIKE ? THEN 1 "
            f"WHEN category LIKE ? THEN 2 ELSE 3 END, {recency}, {ratings}, title COLLATE NOCASE"
        )
        order_params.extend([like, like, like])
        return order_sql, order_params
    return f"{recency}, {ratings}, title COLLATE NOCASE", order_params


def fetch_catalog_page(
    db,
    *,
    content_type=None,
    offset=0,
    limit=30,
    query="",
    country="",
    category="",
    prefer_country="",
    admin=False,
    ids=None,
    radio_only=False,
    live_tv_only=False,
    sort="",
    curated=False,
    page_info=None,
):
    clauses = []
    params = []
    if not admin:
        clauses.append("enabled = 1")
    if content_type in ("movie", "series") and not admin:
        clauses.append(PLAYABLE_VOD_SOURCE_SQL)
    if curated and content_type in ("movie", "series"):
        clauses.append(IMDB_IDENTIFIED_VOD_SQL)
    if radio_only:
        clauses.append("content_type = 'live'")
        clauses.append(RADIO_MATCH_SQL)
    elif live_tv_only:
        clauses.append("content_type = 'live'")
        clauses.append(LIVE_TV_EXCLUDE_RADIO_SQL)
    elif content_type:
        clauses.append("content_type = ?")
        params.append(content_type)
    if not admin and (radio_only or live_tv_only or content_type == "live"):
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM live_probe AS probe "
            "WHERE probe.id = content.id AND probe.status = 'bad')"
        )
    if query:
        cleaned = query.replace("%", "").replace("_", "").strip()
        tokens = [t for t in re.split(r"\s+", cleaned) if t][:6]
        strong = [t for t in tokens if len(t) >= 3 and not t.isdigit()]
        if not strong:
            strong = [t for t in tokens if len(t) >= 2][:4]
        if content_type in ("movie", "series") and strong:
            clauses.append("(" + " AND ".join("title LIKE ?" for _token in strong) + ")")
            params.extend("%" + token[:80] + "%" for token in strong)
        elif cleaned:
            phrase = "%" + cleaned[:160] + "%"
            clauses.append("(title LIKE ? OR category LIKE ?)")
            params.extend([phrase, phrase])
    if country and country not in ("All countries", "", "All") and not query:
        if country == "Unassigned":
            clauses.append("LOWER(TRIM(COALESCE(country, ''))) IN ('', 'unassigned')")
        else:
            clauses.append("country = ?")
            params.append(country)
    if category and category not in ("All", "", "All categories", "Unclassified") and not query:
        if content_type == "movie" and category in MOVIE_GENRE_FILTERS:
            like = "%" + category + "%"
            clauses.append("(category LIKE ? OR genres_json LIKE ?)")
            params.extend([like, '%"' + category + '"%'])
        elif content_type == "series" and category in SERIES_GENRE_FILTERS:
            clauses.append("(category = ? OR category LIKE ? OR genres_json LIKE ?)")
            params.extend([category, "%" + category + "%", '%"' + category + '"%'])
        else:
            clauses.append("category = ?")
            params.append(category)
    if ids:
        placeholders = ",".join("?" * len(ids))
        clauses.append(f"id IN ({placeholders})")
        params.extend(ids)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = db.execute(f"SELECT COUNT(*) FROM content{where}", params).fetchone()[0]
    page_size = max(1, min(int(limit), 100))
    page_offset = max(0, int(offset))
    order_params = []
    if sort == "recent" and content_type in ("movie", "series") and not radio_only and not live_tv_only:
        order_sql = "CASE WHEN added_at IS NULL OR added_at = '' THEN 1 ELSE 0 END, added_at DESC, rowid DESC"
    elif content_type in ("movie", "series") and not radio_only and not live_tv_only:
        order_sql, order_params = vod_catalog_order_sql(content_type, query)
        if sort == "verified" and not query:
            order_sql = (f"CASE WHEN enabled = 1 AND ({VERIFIED_VOD_METADATA_SQL}) "
                         f"AND ({PLAYABLE_VOD_SOURCE_SQL}) THEN 0 ELSE 1 END, {order_sql}")
    else:
        order_sql = "content_type, country, title"
    prefer = normalize_country(prefer_country) if prefer_country else ""
    if prefer and prefer not in ("All countries", "All") and (live_tv_only or radio_only):
        order_sql = (
            "CASE WHEN country = ? THEN 0 "
            "WHEN LOWER(TRIM(COALESCE(country, ''))) IN ('', 'unassigned') THEN 2 "
            "ELSE 1 END, country, title"
        )
        order_params = [prefer]
    if query:
        # Search always returns the five most accurate, most famous matches and
        # ignores the genre/country filters the browse grid is using.
        famous = famous_search.famous_titles(query, content_type) if content_type in ("movie", "series") else []
        raw_rows = db.execute(
            f"SELECT * FROM content{where} ORDER BY {order_sql} LIMIT 400",
            params + order_params,
        ).fetchall()
        q = query.casefold().strip()
        scored = []
        for row in raw_rows:
            title = str(row["title"] or "").casefold()
            if q and q not in title:
                continue
            fame = famous_search.fame_score(row["title"], famous) if famous else 0
            if title == q:
                accuracy = 400
            elif title.startswith(q):
                accuracy = 200
            elif re.search(r"\b" + re.escape(q), title):
                accuracy = 120
            else:
                accuracy = 40
            rating = float(row["imdb_rating"] or row["tmdb_rating"] or 0)
            scored.append((accuracy + fame + rating * 4 - len(title) * 0.2, row))
        scored.sort(key=lambda item: (-item[0], item[1]["title"]))
        ranked = [row for _score, row in scored][:SEARCH_RESULT_LIMIT]
        total = len(ranked)
        rows = ranked[page_offset:page_offset + min(page_size, SEARCH_RESULT_LIMIT)]
        return total, rows
    if curated and content_type in ("movie", "series") and not query:
        newer = where + " AND release_year >= 2000"
        older = where + " AND release_year BETWEEN 1888 AND 1999"
        newer_count = db.execute(f"SELECT COUNT(*) FROM content{newer}", params).fetchone()[0]
        older_count = db.execute(f"SELECT COUNT(*) FROM content{older}", params).fetchone()[0]
        older_start = max(1500, newer_count)
        total = older_start + older_count if older_count else newer_count
        if page_info is not None:
            page_info.update(total_items=newer_count + older_count, pagination_slots=total)
        rows = []
        if page_offset < newer_count:
            rows.extend(db.execute(
                f"SELECT * FROM content{newer} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                params + order_params + [page_size, page_offset],
            ).fetchall())
        if page_offset + page_size > older_start:
            old_offset = max(0, page_offset - older_start)
            gap = max(0, older_start - max(page_offset, newer_count))
            remaining = page_size - len(rows) - gap
            if remaining > 0:
                rows.extend(db.execute(
                    f"SELECT * FROM content{older} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                    params + order_params + [remaining, old_offset],
                ).fetchall())
        return total, rows
    rows = db.execute(
        f"SELECT * FROM content{where} ORDER BY {order_sql} LIMIT ? OFFSET ?",
        params + order_params + [page_size, page_offset],
    ).fetchall()
    return total, rows


def catalog_facets(db, section, admin=False):
    content_type, radio_only, live_tv_only = catalog_view_filters(section)
    clauses = []
    params = []
    if not admin:
        clauses.append("enabled = 1")
    if radio_only:
        clauses.append("content_type = 'live'")
        clauses.append(RADIO_MATCH_SQL)
    elif live_tv_only:
        clauses.append("content_type = 'live'")
        clauses.append(LIVE_TV_EXCLUDE_RADIO_SQL)
    elif content_type:
        clauses.append("content_type = ?")
        params.append(content_type)
    if not admin and (radio_only or live_tv_only or content_type == "live"):
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM live_probe AS probe "
            "WHERE probe.id = content.id AND probe.status = 'bad')"
        )
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    if content_type == "movie" and not radio_only and not live_tv_only:
        categories = list(MOVIE_GENRE_FILTERS)
    elif content_type == "series" and not radio_only and not live_tv_only:
        categories = list(SERIES_GENRE_FILTERS)
    else:
        categories = [
            row[0]
            for row in db.execute(
                f"SELECT DISTINCT category FROM content{where} ORDER BY category",
                params,
            )
            if row[0]
        ]
    countries = []
    if content_type == "live" or radio_only or live_tv_only:
        raw_countries = [
            row[0] or "Unassigned"
            for row in db.execute(
                f"SELECT DISTINCT NULLIF(TRIM(country), '') FROM content{where} ORDER BY 1",
                params,
            )
        ]
        countries = []
        seen = set()
        for raw in raw_countries:
            label = "Unassigned" if not raw or raw.strip().casefold() == "unassigned" else normalize_country(raw)
            if label.casefold() not in seen:
                seen.add(label.casefold())
                countries.append(label)
    return {"categories": categories, "countries": countries}


def section_catalog_count(db, section):
    content_type, radio_only, live_tv_only = catalog_view_filters(section)
    total, _ = fetch_catalog_page(
        db,
        content_type=content_type,
        offset=0,
        limit=1,
        radio_only=radio_only,
        live_tv_only=live_tv_only,
        admin=False,
    )
    return total


def run_moviebox_catalog_sync():
    if not MOVIEBOX_SYNC:
        return
    print("[moviebox-sync] starting background catalog harvest…", flush=True)
    try:
        admin_id = None
        with connect_db() as db:
            admin_id = system_admin_id(db)
        result = sync_providers_into_db(admin_user_id=admin_id)
        with connect_db() as db:
            sync_state_set(db, "moviebox_sync_last_at", now_iso())
            sync_state_set(db, "moviebox_sync_last_summary", json.dumps(result))
            db.commit()
        print("[moviebox-sync] done:", result, flush=True)
    except Exception as error:
        with connect_db() as db:
            sync_state_set(db, "moviebox_sync_last_error", str(error))
        print("[moviebox-sync] failed:", error, flush=True)


CATALOG_COUNTS_TTL = 120
_CATALOG_COUNTS_CACHE = {"ts": 0.0, "counts": None}
_CATALOG_COUNTS_LOCK = threading.Lock()
_CATALOG_COUNTS_REFRESHING = threading.Event()


def _compute_catalog_counts():
    """Expensive: json_each + correlated metadata scans. Runs off the request path."""
    counts = {kind: 0 for kind in ("live", "movie", "series", "radio")}
    with connect_db() as db:
        for kind in ("movie", "series"):
            counts[kind] = db.execute(
                f"""SELECT COUNT(*) FROM content
                    WHERE enabled = 1 AND content_type = ?
                      AND {PLAYABLE_VOD_SOURCE_SQL} AND {IMDB_IDENTIFIED_VOD_SQL}""",
                (kind,),
            ).fetchone()[0]
        counts["radio"] = section_catalog_count(db, "radio")
        counts["live"] = section_catalog_count(db, "live")
        counts["total"] = counts["live"] + counts["movie"] + counts["series"] + counts["radio"]
        sync_state_set(db, "catalog_counts_json", json.dumps(counts))
        sync_state_set(db, "catalog_counts_at", str(int(time.time())))
        db.commit()
    return counts


def _refresh_catalog_counts_async():
    if _CATALOG_COUNTS_REFRESHING.is_set():
        return
    _CATALOG_COUNTS_REFRESHING.set()

    def worker():
        try:
            counts = _compute_catalog_counts()
            with _CATALOG_COUNTS_LOCK:
                _CATALOG_COUNTS_CACHE["counts"] = counts
                _CATALOG_COUNTS_CACHE["ts"] = time.time()
        except Exception as error:
            print("[catalog-counts] refresh failed:", error, flush=True)
        finally:
            _CATALOG_COUNTS_REFRESHING.clear()

    threading.Thread(target=worker, name="catalog-counts", daemon=True).start()


def catalog_counts(db):
    """Cached catalog counts. Never blocks on the expensive queries when warm."""
    now = time.time()
    with _CATALOG_COUNTS_LOCK:
        cached = _CATALOG_COUNTS_CACHE["counts"]
        fresh = cached is not None and now - _CATALOG_COUNTS_CACHE["ts"] < CATALOG_COUNTS_TTL
    if fresh:
        return dict(cached)
    if cached is not None:
        _refresh_catalog_counts_async()
        return dict(cached)
    raw = sync_state_get(db, "catalog_counts_json", "")
    if raw:
        try:
            persisted = json.loads(raw)
            if isinstance(persisted, dict) and "total" in persisted:
                with _CATALOG_COUNTS_LOCK:
                    _CATALOG_COUNTS_CACHE["counts"] = persisted
                    _CATALOG_COUNTS_CACHE["ts"] = float(sync_state_get(db, "catalog_counts_at", "0") or 0)
                _refresh_catalog_counts_async()
                return dict(persisted)
        except (json.JSONDecodeError, ValueError):
            pass
    counts = _compute_catalog_counts()
    with _CATALOG_COUNTS_LOCK:
        _CATALOG_COUNTS_CACHE["counts"] = counts
        _CATALOG_COUNTS_CACHE["ts"] = time.time()
    return dict(counts)


def start_moviebox_sync_background():
    if MOVIEBOX_SYNC and MOVIEBOX_SYNC_ON_START:
        threading.Thread(target=run_moviebox_catalog_sync, name="moviebox-catalog-sync", daemon=True).start()


def run_vod_bulk_catalog_sync():
    with connect_db() as db:
        if sync_state_get(db, "vod_bulk_sync_running", "0") == "1":
            print("[vod-bulk-sync] already running, skipping.", flush=True)
            return
    print("[vod-bulk-sync] harvesting large movie/series catalogs…", flush=True)
    try:
        admin_id = None
        imported = merged = 0

        def ingest_batch(batch):
            nonlocal imported, merged
            if not batch:
                return
            with connect_db() as batch_db:
                added, dupes = upsert_provider_records(batch_db, batch)
                batch_db.commit()
            imported += added
            merged += dupes

        with connect_db() as db:
            sync_state_set(db, "vod_bulk_sync_running", "1")
            admin_id = system_admin_id(db)
            db.commit()
        stats = vod_bulk.collect_all(on_batch=ingest_batch)
        stats.update({"imported": imported, "merged": merged})
        with connect_db() as db:
            sync_state_set(db, "vod_bulk_sync_last_at", now_iso())
            sync_state_set(db, "vod_bulk_sync_last_summary", json.dumps(stats))
            if admin_id:
                db.execute(
                    "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                    (admin_id, "vod-bulk-sync", "VOD bulk sync", json.dumps(stats)[:900], now_iso()),
                )
            db.commit()
        print("[vod-bulk-sync] done:", stats, flush=True)
    except Exception as error:
        with connect_db() as db:
            sync_state_set(db, "vod_bulk_sync_last_error", str(error))
            db.commit()
        print("[vod-bulk-sync] failed:", error, flush=True)
    finally:
        with connect_db() as db:
            sync_state_set(db, "vod_bulk_sync_running", "0")
            db.commit()


def vod_metadata_counts(db):
    retry_before = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat(timespec="seconds")
    eligible = f"""content_type IN ('movie', 'series')
        AND enabled = 1
        AND LOWER(COALESCE(category, '')) != 'archive'
        AND {PLAYABLE_VOD_SOURCE_SQL}"""
    pending = db.execute(
        f"""SELECT COUNT(*) FROM content
            WHERE {eligible} AND tmdb_id IS NULL
              AND (metadata_checked_at IS NULL OR metadata_checked_at < ?)
              AND metadata_status != 'rejected'""",
        (retry_before,),
    ).fetchone()[0]
    verified = db.execute(
        f"""SELECT COUNT(*) FROM content
            WHERE {eligible} AND tmdb_id IS NOT NULL""",
    ).fetchone()[0]
    return {"pending": pending, "verified": verified}


def run_vod_metadata_sync():
    processed = matched = unmatched = rejected = 0
    try:
        if not movie_recommendations._api_key():
            raise ValueError("Set OVARA_TMDB_API_KEY in the server .env file before classifying titles.")
        retry_before = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat(timespec="seconds")
        with connect_db() as db:
            rows = db.execute(
                f"""SELECT id, title, content_type, release_year, category
                    FROM content
                    WHERE content_type IN ('movie', 'series')
                      AND enabled = 1
                      AND LOWER(COALESCE(category, '')) != 'archive'
                      AND tmdb_id IS NULL
                      AND (metadata_checked_at IS NULL OR metadata_checked_at < ?)
                      AND metadata_status != 'rejected'
                      AND {PLAYABLE_VOD_SOURCE_SQL}
                    ORDER BY release_year DESC, title COLLATE NOCASE
                    LIMIT 500""",
                (retry_before,),
            ).fetchall()
            checked_at = now_iso()
            for row in rows:
                processed += 1
                if providers.is_vod_junk_item({"title": row["title"], "category": row["category"]}):
                    db.execute(
                        """UPDATE content SET metadata_status = 'rejected', metadata_source = 'local-filter',
                           metadata_checked_at = ? WHERE id = ?""",
                        (checked_at, row["id"]),
                    )
                    rejected += 1
                    continue
                metadata = catalog_metadata.lookup(
                    row["title"],
                    row["release_year"],
                    row["content_type"],
                    movie_recommendations._tmdb_get,
                )
                time.sleep(0.25)
                if metadata is None:
                    db.execute(
                        """UPDATE content SET metadata_status = 'unmatched', metadata_source = 'tmdb',
                           metadata_checked_at = ? WHERE id = ?""",
                        (checked_at, row["id"]),
                    )
                    unmatched += 1
                    continue
                tags = metadata["genre_tags"]
                genre = tags[0] if tags else row["category"]
                db.execute(
                    """UPDATE content SET
                       tmdb_id = ?, genres_json = ?, metadata_source = 'tmdb',
                       metadata_status = 'verified', metadata_checked_at = ?, metadata_match_score = ?,
                       category = ?, release_year = CASE WHEN ? > 0 THEN ? ELSE release_year END,
                       tmdb_rating = ?, rating_votes = ?, popularity = ?,
                       description = COALESCE(NULLIF(description, ''), ?),
                       poster_url = COALESCE(NULLIF(poster_url, ''), ?)
                       WHERE id = ?""",
                    (
                        metadata["tmdb_id"],
                        json.dumps(tags),
                        checked_at,
                        metadata["match_score"],
                        genre,
                        metadata["release_year"],
                        metadata["release_year"],
                        metadata["tmdb_rating"],
                        metadata["rating_votes"],
                        metadata["popularity"],
                        metadata["overview"],
                        metadata["poster_url"],
                        row["id"],
                    ),
                )
                matched += 1
                if processed % 10 == 0:
                    db.commit()
            db.commit()
        summary = {
            "checked": processed,
            "matched": matched,
            "unmatched": unmatched,
            "rejected": rejected,
            "batch_size": 500,
        }
        with connect_db() as db:
            sync_state_set(db, "vod_metadata_sync_last_at", now_iso())
            sync_state_set(db, "vod_metadata_sync_last_summary", json.dumps(summary))
            sync_state_set(db, "vod_metadata_sync_last_error", "")
            db.commit()
        print("[vod-metadata-sync] done:", summary, flush=True)
    except Exception as error:
        with connect_db() as db:
            sync_state_set(db, "vod_metadata_sync_last_error", str(error))
            db.commit()
        print("[vod-metadata-sync] failed:", error, flush=True)
    finally:
        try:
            with connect_db() as db:
                sync_state_set(db, "vod_metadata_sync_running", "0")
                db.commit()
        finally:
            VOD_METADATA_SYNC_LOCK.release()


def verified_metadata_scripts():
    names = ("enrich_wikidata_movies.py", "enrich_tvmaze_catalog.py")
    paths = []
    for name in names:
        path = ROOT / name
        if not path.is_file():
            path = ROOT / "scripts" / name
        if not path.is_file():
            raise RuntimeError(f"Metadata updater is missing: {name}")
        paths.append(path)
    return paths


def run_verified_metadata_sync(paths):
    try:
        for path in paths:
            result = subprocess.run(
                [sys.executable, str(path), "--database", str(DATABASE), "--apply"],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=3600, check=False,
            )
            if result.returncode:
                raise RuntimeError(f"{path.name} failed: {result.stderr.strip()[:500] or 'check service logs'}")
        with closing(connect_db()) as db, db:
            verified = db.execute(
                f"SELECT COUNT(*) FROM content WHERE enabled=1 AND ({IMDB_IDENTIFIED_VOD_SQL})"
            ).fetchone()[0]
            sync_state_set(db, "vod_metadata_sync_last_at", now_iso())
            sync_state_set(db, "vod_metadata_sync_last_summary", json.dumps({"identified": verified}))
            sync_state_set(db, "vod_metadata_sync_last_error", "")
    except (OSError, subprocess.SubprocessError, RuntimeError, sqlite3.Error) as error:
        with closing(connect_db()) as db, db:
            sync_state_set(db, "vod_metadata_sync_last_error", str(error)[:600])
        print(f"[verified-metadata-sync] failed: {error}", file=sys.stderr, flush=True)
    finally:
        with closing(connect_db()) as db, db:
            sync_state_set(db, "vod_metadata_sync_running", "0")
        VOD_METADATA_SYNC_LOCK.release()


def _warm_omdb_shelves():
    try:
        omdb_browse.browse_shelves("movie", limit=14)
        omdb_browse.browse_shelves("series", limit=14)
        featured_omdb_items("movie")
        featured_omdb_items("series")
    except Exception as error:
        print("[omdb] shelf warm failed:", error, flush=True)


_FEATURED_CACHE = {}
_FEATURED_LOCK = threading.Lock()


def _title_variants(title):
    raw = str(title or "").strip()
    variants = []
    for candidate in (
        raw,
        raw.split(":")[0].strip(),
        re.sub(r"\s+part\s+(?:three|3|ii|2|two)\b", "", raw, flags=re.I).strip(),
    ):
        if candidate and candidate.casefold() not in {item.casefold() for item in variants}:
            variants.append(candidate)
    return variants


def archive_search_streams(title, limit=3):
    cleaned = re.sub(r"\s*\(\d{4}\)\s*$", "", str(title or "")).strip()
    if len(cleaned) < 3:
        return []
    query = urllib.parse.urlencode({
        "q": f'title:({cleaned}) AND mediatype:(movies)',
        "fl[]": "identifier",
        "rows": str(limit),
        "output": "json",
    })
    url = "https://archive.org/advancedsearch.php?" + query
    request = urllib.request.Request(url, headers={"User-Agent": "OvaraPlus/1.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.loads(response.read(1024 * 1024).decode("utf-8", errors="replace"))
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, ValueError):
        return []
    docs = ((payload.get("response") or {}).get("docs")) or []
    collected = []
    for doc in docs[:limit]:
        identifier = str(doc.get("identifier") or "")
        if not identifier:
            continue
        try:
            collected.extend(providers.resolve_archive(identifier))
        except Exception:
            continue
    return collected


def streams_for_title(title, year=""):
    collected = []
    seen = set()
    last_error = None
    for variant in _title_variants(title):
        try:
            servers = providers.resolve_via_moviebox_search(variant, year=str(year or "")[:4])
        except Exception as error:
            last_error = error
            servers = []
        for server in servers or []:
            url = str(server.get("source_url") or server.get("url") or "")
            if url and url not in seen:
                seen.add(url)
                collected.append(server)
        if len(collected) >= 8:
            break
    try:
        for server in archive_search_streams(title):
            url = str(server.get("source_url") or "")
            if url and url not in seen:
                seen.add(url)
                collected.append(server)
    except Exception as error:
        last_error = last_error or error
    if collected:
        return collected[:16]
    if last_error:
        raise last_error
    raise ValueError("No playable stream was found for this title.")


def featured_omdb_items(kind):
    """Home-page titles that currently resolve to at least one stream."""
    kind = "series" if kind == "series" else "movie"
    now = time.time()
    cached = _FEATURED_CACHE.get(kind)
    if cached and cached.get("items") and now - cached["ts"] < 1800:
        return cached["items"]
    with _FEATURED_LOCK:
        cached = _FEATURED_CACHE.get(kind)
        if cached and cached.get("items") and time.time() - cached["ts"] < 1800:
            return cached["items"]
        raw = omdb_browse.catalog_items(kind)
        kept = []

        def playable(item):
            try:
                streams_for_title(item.get("title"), item.get("category") or "")
            except Exception:
                return None
            return item

        with ThreadPoolExecutor(max_workers=4) as pool:
            for item in pool.map(playable, raw):
                if item:
                    kept.append(item)
        if kept:
            _FEATURED_CACHE[kind] = {"ts": time.time(), "items": kept}
            print(f"[omdb] playable {kind}: {len(kept)}/{len(raw)}", flush=True)
        return kept or raw


def db_write_retry(callback, attempts=6, delay=1.5):
    """Run a write callback, retrying while other syncs hold the write lock."""
    last_error = None
    for attempt in range(attempts):
        try:
            return callback()
        except sqlite3.OperationalError as error:
            if "locked" not in str(error).lower() and "busy" not in str(error).lower():
                raise
            last_error = error
            time.sleep(delay * (attempt + 1))
    raise last_error


def best_effort_write(callback, attempts=3, delay=0.4, timeout=4):
    """Short-timeout write for request paths that must not wait on a long sync."""
    for attempt in range(attempts):
        try:
            return callback()
        except sqlite3.OperationalError as error:
            if "locked" not in str(error).lower() and "busy" not in str(error).lower():
                raise
            if attempt == attempts - 1:
                return None
            time.sleep(delay * (attempt + 1))
    return None


def _record_login_attempt(identity_hash, now, clear=False):
    with closing(connect_db(timeout=4)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (now - 900,))
        if clear:
            db.execute("DELETE FROM login_attempts WHERE identity_hash = ?", (identity_hash,))
        else:
            db.execute("INSERT INTO login_attempts (identity_hash, attempted_at) VALUES (?, ?)", (identity_hash, now))


def sync_vod_catalog_into_db(db=None, admin_user_id=None):
    """Pull the live Cinemeta/YTS catalog into the database."""
    imported = 0
    merged_dupes = 0

    def ingest_batch(batch):
        nonlocal imported, merged_dupes
        if not batch:
            return

        def write():
            with connect_db() as batch_db:
                added, dupes = upsert_provider_records(batch_db, batch)
                batch_db.commit()
            return added, dupes

        added, dupes = db_write_retry(write)
        imported += added
        merged_dupes += dupes

    records = vod_catalog.collect(on_batch=ingest_batch)
    if not records and imported == 0 and merged_dupes == 0:
        raise ValueError("The live VOD catalog returned no records.")

    def finish():
        with connect_db() as write_db:
            repair = repair_vod_catalog(write_db)
            total = vod_catalog_size(write_db)
            if admin_user_id:
                write_db.execute(
                    "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                    (
                        admin_user_id,
                        "vod-catalog",
                        "Live VOD catalog sync",
                        f"Added {imported}; merged {merged_dupes} duplicates; disabled_junk {repair['disabled_junk']}; total {total}",
                        now_iso(),
                    ),
                )
            write_db.commit()
        return total, repair

    total, repair = db_write_retry(finish)
    return {"imported": imported, "merged": merged_dupes, "total": total, "repair": repair}


def run_vod_catalog_sync():
    if not VOD_CATALOG_SYNC_LOCK.acquire(blocking=False):
        return {"skipped": True}

    def mark_running():
        with connect_db() as db:
            admin_id = system_admin_id(db)
            sync_state_set(db, "vod_catalog_sync_running", "1")
            sync_state_set(db, "vod_catalog_sync_started_at", now_iso())
            db.commit()
        return admin_id

    try:
        admin_id = db_write_retry(mark_running)
    except sqlite3.Error:
        VOD_CATALOG_SYNC_LOCK.release()
        raise
    try:
        result = sync_vod_catalog_into_db(admin_user_id=admin_id)

        def mark_done():
            with connect_db() as db:
                sync_state_set(db, "vod_catalog_sync_last_at", now_iso())
                sync_state_set(db, "vod_catalog_sync_last_summary", json.dumps(
                    {k: result[k] for k in ("imported", "merged", "total")}
                ))
                sync_state_set(db, "vod_catalog_sync_last_error", "")
                db.commit()

        db_write_retry(mark_done)
        print("[vod-catalog] synced", json.dumps({k: result[k] for k in ("imported", "merged", "total")}), flush=True)
    except Exception as error:
        def mark_failed():
            with connect_db() as db:
                sync_state_set(db, "vod_catalog_sync_last_error", str(error))
                db.commit()

        try:
            db_write_retry(mark_failed)
        except sqlite3.Error:
            pass
        print("[vod-catalog] failed:", error, flush=True)
    finally:
        def mark_idle():
            with connect_db() as db:
                sync_state_set(db, "vod_catalog_sync_running", "0")
                db.commit()

        try:
            db_write_retry(mark_idle)
        except sqlite3.Error:
            pass
        VOD_CATALOG_SYNC_LOCK.release()


def vod_catalog_refresh_forever():
    run_vod_catalog_sync()
    interval = max(15, VOD_CATALOG_REFRESH_MINUTES) * 60
    while True:
        time.sleep(interval)
        run_vod_catalog_sync()


def start_vod_catalog_sync_background():
    if not VOD_CATALOG_SYNC_ON_START:
        return
    threading.Thread(target=vod_catalog_refresh_forever, name="vod-catalog-sync", daemon=True).start()


def start_vod_bulk_sync_background():
    if VOD_BULK_SYNC_ON_START or VOD_BULK_SYNC_ON_DEPLOY:
        threading.Thread(target=run_vod_bulk_catalog_sync, name="vod-bulk-sync", daemon=True).start()


def sync_radio_browser_into_db(db, admin_user_id=None):
    normalized, skipped = radio_browser.normalized_records()
    m3u_rows = m3u_radio.collect_github_radio_m3u(_fetch_playlist_text, parse_iptv_org_playlist)
    if m3u_rows:
        normalized = list(normalized or []) + m3u_rows
    if not normalized:
        return {"imported": 0, "duplicates": 0, "repaired": 0, "total": section_catalog_count(db, "radio"), "skipped": skipped}
    imported, duplicates, total, repaired = merge_playlist_catalog(db, normalized, 0)
    if admin_user_id and normalized:
        db.execute(
            "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                admin_user_id,
                normalized[0][0],
                "Radio Browser sync",
                f"Imported {imported} stations; skipped {duplicates} duplicates; parse_skipped {skipped}; radio tab {section_catalog_count(db, 'radio')}",
                now_iso(),
            ),
        )
    return {
        "imported": imported,
        "duplicates": duplicates,
        "repaired": repaired,
        "total": total,
        "radio_count": section_catalog_count(db, "radio"),
        "skipped": skipped,
    }


def run_radio_browser_catalog_sync():
    print("[radio-sync] fetching stations from Radio Browser API…", flush=True)
    with connect_db() as db:
        sync_state_set(db, "radio_sync_running", "1")
        db.commit()
    try:
        admin_id = None
        with connect_db() as db:
            admin_id = system_admin_id(db)
        with connect_db() as db:
            result = sync_radio_browser_into_db(db, admin_id)
            db.commit()
        with connect_db() as db:
            sync_state_set(db, "radio_sync_last_at", now_iso())
            sync_state_set(db, "radio_sync_last_summary", json.dumps(result))
            db.commit()
        print("[radio-sync] done:", result, flush=True)
    except Exception as error:
        with connect_db() as db:
            sync_state_set(db, "radio_sync_last_error", str(error))
            db.commit()
        print("[radio-sync] failed:", error, flush=True)
    finally:
        with connect_db() as db:
            sync_state_set(db, "radio_sync_running", "0")
            db.commit()


def start_radio_browser_sync_background():
    if RADIO_BROWSER_SYNC_ON_START:
        threading.Thread(target=run_radio_browser_catalog_sync, name="radio-browser-sync", daemon=True).start()


def sync_iptv_org_into_db(db, admin_user_id=None):
    normalized, playlist_duplicates = iptv_org_catalog()
    live_rows = [row for row in normalized if not str(row[0]).startswith("radio-")]
    radio_rows = [row for row in normalized if str(row[0]).startswith("radio-")]
    imported, playlist_duplicates, total, repaired = merge_playlist_catalog(db, live_rows, playlist_duplicates)
    radio_stats = None
    if radio_rows:
        r_imported, r_dupes, _, r_repaired = merge_playlist_catalog(db, radio_rows, 0)
        radio_stats = {"imported": r_imported, "duplicates": r_dupes, "repaired": r_repaired}
    if admin_user_id and normalized:
        detail = f"Imported {imported} live; repaired {repaired}; skipped {playlist_duplicates} duplicates"
        if radio_stats:
            detail += f"; radio +{radio_stats['imported']} merged {radio_stats['repaired']}"
        db.execute(
            "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                admin_user_id,
                normalized[0][0],
                "IPTV playlist sync",
                detail,
                now_iso(),
            ),
        )
    result = {"imported": imported, "duplicates": playlist_duplicates, "repaired": repaired, "total": total}
    if radio_stats:
        result["radio"] = radio_stats
    return result


def run_deploy_catalog_sync():
    summary = {"started_at": now_iso(), "live": None, "movies_series": [], "manifest_sources": []}
    with connect_db() as db:
        admin_id = system_admin_id(db)
        sync_state_set(db, "deploy_sync_running", "1")
        sync_state_set(db, "deploy_sync_started_at", summary["started_at"])
    try:
        with connect_db() as db:
            admin_id = system_admin_id(db)
            try:
                summary["live"] = sync_iptv_org_into_db(db, admin_id)
            except Exception as error:
                summary["live"] = {"error": str(error)}
            # Release the write lock between phases so request paths can write
            # while the remaining network-bound sources are still fetching.
            db.commit()
            for source_kind, source_value in deploy_manifest_sources():
                label = source_value
                summary["manifest_sources"].append(label)
                try:
                    payload = load_deploy_manifest_payload(source_kind, source_value)
                    result = import_manifest_payload(db, payload, admin_id, audit_action="Deploy manifest import")
                    summary["movies_series"].append({"source": label, **result})
                except Exception as error:
                    summary["movies_series"].append({"source": label, "error": str(error)})
                db.commit()
            if MOVIEBOX_SYNC:
                summary["moviebox"] = None
                try:
                    summary["moviebox"] = sync_providers_into_db(db, admin_id)
                except Exception as error:
                    summary["moviebox"] = {"error": str(error)}
                db.commit()
            if RADIO_BROWSER_SYNC_ON_DEPLOY:
                try:
                    summary["radio"] = sync_radio_browser_into_db(db, admin_id)
                except Exception as error:
                    summary["radio"] = {"error": str(error)}
                db.commit()
            summary["vod_bulk"] = {"started_in_background": VOD_BULK_SYNC_ON_DEPLOY}
            type_counts = {
                row["content_type"]: row["count"]
                for row in db.execute(
                    "SELECT content_type, COUNT(*) AS count FROM content WHERE enabled = 1 GROUP BY content_type"
                )
            }
            summary["content_counts"] = {kind: type_counts.get(kind, 0) for kind in ("live", "movie", "series")}
            summary["server_names_normalized"] = normalize_all_server_names(db)
            summary["countries_normalized"] = normalize_stored_countries(db)
            summary["radio_live_repaired"] = repair_radio_live_separation(db)
            summary["dead_live_pruned"], summary["dead_live_restored"] = prune_dead_live_channels(db)
            summary["finished_at"] = now_iso()
            sync_state_set(db, "deploy_sync_running", "0")
            sync_state_set(db, "deploy_sync_last_at", summary["finished_at"])
            sync_state_set(db, "deploy_sync_last_summary", json.dumps(summary))
        print("[deploy-sync] completed", json.dumps(summary["content_counts"]), flush=True)
    except Exception as error:
        with connect_db() as db:
            sync_state_set(db, "deploy_sync_running", "0")
            sync_state_set(db, "deploy_sync_last_error", str(error))
        print("[deploy-sync] failed:", error, flush=True)
        raise
    return summary


def start_deploy_catalog_sync_background():
    if not AUTO_SYNC_ON_DEPLOY:
        return
    if any(deploy_manifest_sources()) or IPTV_ORG_PLAYLIST_URL:
        thread = threading.Thread(target=run_deploy_catalog_sync, name="deploy-catalog-sync", daemon=True)
        thread.start()
        print("[deploy-sync] started in background (IPTV-org + deploy manifest).", flush=True)


def run_live_catalog_sync():
    """Re-import the IPTV playlists so pruning is matched by replenishment."""
    if not LIVE_SYNC_LOCK.acquire(blocking=False):
        return {"skipped": True}
    try:
        with connect_db() as db:
            admin_id = system_admin_id(db)
            sync_state_set(db, "live_sync_running", "1")
            sync_state_set(db, "live_sync_started_at", now_iso())
            db.commit()
        try:
            with connect_db() as db:
                result = sync_iptv_org_into_db(db, admin_id)
                db.commit()
            with connect_db() as db:
                sync_state_set(db, "live_sync_last_at", now_iso())
                sync_state_set(db, "live_sync_last_summary", json.dumps(result))
                sync_state_set(db, "live_sync_last_error", "")
                db.commit()
            print("[live-sync] done:", json.dumps(result), flush=True)
            return result
        except Exception as error:
            with connect_db() as db:
                sync_state_set(db, "live_sync_last_error", str(error))
                db.commit()
            print("[live-sync] failed:", error, flush=True)
            return {"error": str(error)}
        finally:
            with connect_db() as db:
                sync_state_set(db, "live_sync_running", "0")
                db.commit()
    finally:
        LIVE_SYNC_LOCK.release()


def live_catalog_refresh_forever():
    run_live_catalog_sync()
    interval = max(30, LIVE_SYNC_REFRESH_MINUTES) * 60
    while True:
        time.sleep(interval)
        run_live_catalog_sync()


def start_live_catalog_sync_background():
    if not LIVE_SYNC_ON_START:
        return
    threading.Thread(target=live_catalog_refresh_forever, name="live-catalog-sync", daemon=True).start()
    print("[live-sync] scheduled refresh enabled.", flush=True)


def authorize_deploy_hook(handler):
    if not DEPLOY_SYNC_SECRET:
        return False
    authorization = handler.headers.get("Authorization", "")
    if authorization == "Bearer " + DEPLOY_SYNC_SECRET:
        return True
    return handler.headers.get("X-Deploy-Sync-Secret", "") == DEPLOY_SYNC_SECRET


def resolve_drama_channel(channel_id):
    if not DRAMA_MODE or not DRAMA_AES_KEY:
        raise ValueError("Drama Live resolver is disabled.")
    live_url, redirect_url = drama_settings()
    payload = drama_post(live_url + "glasbi", drama_base_payload({"id": channel_id}))
    if payload.get("result") != 0:
        raise ValueError(payload.get("message", {}).get("en", "Drama Live channel request failed."))
    live = payload.get("live")
    if not isinstance(live, dict):
        raise ValueError("Drama Live returned no channel detail.")

    servers = []
    backup = live.get("backup") or ""
    direct_url = str(live.get("url") or "")
    if direct_url.startswith("https://"):
        raw_headers = live.get("headers")
        direct_headers = {
            str(key).strip(): str(value).replace("\r", "").replace("\n", "")
            for key, value in raw_headers.items()
            if isinstance(value, (str, int, float))
        } if isinstance(raw_headers, dict) else {}
        direct_headers.setdefault("Accept", "*/*")
        if live.get("agent") and live["agent"] != "redirect":
            direct_headers.setdefault("User-Agent", str(live["agent"]))
        else:
            direct_headers.setdefault("User-Agent", DEFAULT_USER_AGENT)
        if is_dash_url(direct_url):
            servers.append(register_dash_server("Drama Live DASH", direct_url, direct_headers))
        elif is_hls_url(direct_url):
            servers.append(register_hls_server("Drama Live", direct_url, direct_headers))
        else:
            if is_progressive_video_url(direct_url):
                servers.append(register_direct_server("Drama Live", direct_url, direct_headers))
            else:
                servers.append({"name": "Drama Live", "url": direct_url})

    if live.get("agent") == "redirect" or not servers:
        redirect_payload = drama_base_payload({
            "id": channel_id,
            "url": live.get("url"),
            "agent": "redirect",
        })
        redirected = drama_post(redirect_url + "glbr", redirect_payload)
        data = redirected.get("data") if isinstance(redirected, dict) else None
        if isinstance(data, dict):
            url_data = data.get("url")
            if isinstance(url_data, str):
                try:
                    parsed_url = json.loads(url_data)
                    if isinstance(parsed_url, dict) and parsed_url.get("url"):
                        source_headers = parsed_url.get("headers") or {}
                        if isinstance(source_headers, dict):
                            source_headers = {str(k): str(v) for k, v in source_headers.items() if isinstance(v, (str, int, float))}
                        else:
                            source_headers = {}
                        if parsed_url.get("agent"):
                            source_headers.setdefault("User-Agent", str(parsed_url["agent"]))
                        source_headers.setdefault("Accept", "*/*")
                        redirected_url = str(parsed_url["url"])
                        if is_dash_url(redirected_url):
                            servers.append(register_dash_server("Redirected stream", redirected_url, source_headers))
                        elif is_progressive_video_url(redirected_url):
                            servers.append(register_direct_server("Redirected stream", redirected_url, source_headers))
                        else:
                            servers.append(register_hls_server("Redirected stream", redirected_url, source_headers))
                except json.JSONDecodeError:
                    if url_data.startswith("http"):
                        if is_dash_url(url_data):
                            servers.append(register_dash_server("Redirected stream", url_data, {"Accept": "*/*"}))
                        elif is_progressive_video_url(url_data):
                            servers.append(register_direct_server("Redirected stream", url_data, {"Accept": "*/*"}))
                        elif is_hls_url(url_data):
                            servers.append(register_hls_server("Redirected stream", url_data, {"Accept": "*/*"}))
                        else:
                            servers.append({"name": "Redirected stream", "url": url_data})

    import re
    if backup:
        chunks = re.split(r"\s+(?:--[^-]*-;-|double_redirect|-;-|redirect|-;-|advanced)\s+", str(backup), flags=re.I)
        for chunk in re.findall(r"\{.*?\}", str(backup)):
            try:
                candidate = json.loads(chunk.replace("\\/", "/"))
            except json.JSONDecodeError:
                continue
            candidate_url = candidate.get("url") or candidate.get("iframe")
            if not candidate_url:
                continue
            if candidate_url.startswith("{"):
                continue
            candidate_headers = candidate.get("headers") or {}
            if isinstance(candidate_headers, dict):
                candidate_headers = {str(k): str(v) for k, v in candidate_headers.items()}
            else:
                candidate_headers = {}
            if candidate.get("agent"):
                candidate_headers.setdefault("User-Agent", str(candidate["agent"]))
            candidate_headers.setdefault("Accept", "*/*")
            server_name = "Backup " + str(len(servers) + 1)
            if is_dash_url(str(candidate_url)):
                servers.append(register_dash_server(server_name, str(candidate_url), candidate_headers))
            elif is_progressive_video_url(str(candidate_url)):
                servers.append(register_direct_server(server_name, str(candidate_url), candidate_headers))
            else:
                servers.append(register_hls_server(server_name, str(candidate_url), candidate_headers))
        for url in re.findall(r'https?\\?://[^"\s]+', str(backup))[:10]:
            url = url.replace("\\", "")
            if ".LS." in url or ".LS.V2" in url:
                continue
            if url and not any(server["url"] == url for server in servers):
                server_name = "Backup " + str(len(servers) + 1)
                if is_dash_url(url):
                    servers.append(register_dash_server(server_name, url, {"Accept": "*/*"}))
                elif is_progressive_video_url(url):
                    servers.append(register_direct_server(server_name, url, {"Accept": "*/*"}))
                else:
                    servers.append(register_hls_server(server_name, url, {"Accept": "*/*"}))
    return preflight_drama_servers(servers)


def is_dash_url(url):
    path = urlparse(url).path.lower()
    return path.endswith((".mpd", "/manifest"))


def is_hls_url(url):
    path = urlparse(url).path.lower()
    return path.endswith((".m3u8", ".m3u", "/playlist"))


def is_progressive_video_url(url):
    return Path(urlparse(url).path.lower()).suffix in {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".ts", ".ogv"}


def is_youtube_page_url(url):
    """YouTube channel/watch pages are HTML, not media, so they need an embed frame."""
    host = (urlparse(url).hostname or "").lower()
    if host not in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
        return False
    path = urlparse(url).path.lower()
    return path.startswith(("/@", "/channel/", "/c/", "/user/", "/watch", "/live/", "/playlist")) or host == "youtu.be"


def youtube_embed_url(url):
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")
    if parsed.hostname and parsed.hostname.lower() == "youtu.be":
        return "https://www.youtube.com/embed/" + path.lstrip("/")
    if path.startswith("/watch"):
        video_id = urllib.parse.parse_qs(parsed.query).get("v", [""])[0]
        if video_id:
            return "https://www.youtube.com/embed/" + video_id
    if path.startswith("/live/"):
        return "https://www.youtube.com/embed/" + path[len("/live/"):]
    # Channel pages need the live_stream embed form, which only accepts a UC… id.
    if path.startswith(("/@", "/channel/", "/c/", "/user/")):
        channel_id = youtube_channel_id(url)
        if channel_id:
            return "https://www.youtube.com/embed/live_stream?channel=" + channel_id
    return "https://www.youtube.com/embed/" + path.lstrip("/")


YOUTUBE_CHANNEL_CACHE = {}


def youtube_channel_id(url):
    """Resolve a YouTube handle/vanity page to its UC… channel id."""
    if url in YOUTUBE_CHANNEL_CACHE:
        return YOUTUBE_CHANNEL_CACHE[url]
    path = urlparse(url).path
    if path.startswith("/channel/"):
        channel_id = path[len("/channel/"):].strip("/")
        YOUTUBE_CHANNEL_CACHE[url] = channel_id
        return channel_id
    command = ["curl", "-k", "-L", "-sS", "--max-time", "10",
               "-H", "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
               "-H", "Accept-Language: en-US,en;q=0.9", url]
    process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
    match = re.search(r'"channelId":"(UC[\w-]{20,24})"', process.stdout.decode("utf-8", errors="replace"))
    channel_id = match.group(1) if match else ""
    if channel_id:
        YOUTUBE_CHANNEL_CACHE[url] = channel_id
    return channel_id


def is_audio_stream_url(url):
    return Path(urlparse(url).path.lower()).suffix in {".mp3", ".aac", ".oga", ".ogg", ".opus", ".wav", ".flac"}


def is_direct_media_url(url):
    return bool(url) and (
        is_dash_url(url)
        or is_hls_url(url)
        or is_progressive_video_url(url)
        or is_audio_stream_url(url)
    )


def register_hls_server(name, url, headers):
    token = secrets.token_urlsafe(24)
    MEDIA_SOURCES[token] = {"url": url, "headers": headers, "type": "hls"}
    media_path = "/api/media/" + token
    return {
        "name": name,
        "url": url,
        "proxyUrl": media_path + "/playlist",
        "transcodeUrl": media_path + "/transcode",
        "qualityHeights": TRANSCODE_QUALITY_HEIGHTS,
    }


def register_direct_server(name, url, headers):
    token = secrets.token_urlsafe(24)
    MEDIA_SOURCES[token] = {"url": url, "headers": headers, "type": "direct"}
    server = {
        "name": name,
        "url": url,
        "directUrl": url,
        "transcodeUrl": "/api/media/" + token + "/transcode",
        "qualityHeights": TRANSCODE_QUALITY_HEIGHTS,
    }
    if url.startswith("http://"):
        # Plain-http stations are blocked as mixed content on an https page.
        server["streamUrl"] = "/api/media/" + token + "/stream"
    return server


def register_dash_server(name, url, headers):
    token = secrets.token_urlsafe(24)
    MEDIA_SOURCES[token] = {"url": url, "headers": headers, "type": "dash"}
    return {
        "name": name,
        "url": url,
        "dashUrl": url,
        "transcodeUrl": "/api/media/" + token + "/transcode",
        "qualityHeights": TRANSCODE_QUALITY_HEIGHTS,
    }


def server_playback_url(server):
    if not isinstance(server, dict):
        return ""
    for key in ("source_url", "stream_url", "url", "link"):
        value = server.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def server_playback_headers(server):
    raw_headers = server.get("headers") if isinstance(server, dict) else None
    headers = {
        str(key)[:80]: str(value).replace("\r", "").replace("\n", "")[:2048]
        for key, value in raw_headers.items()
        if isinstance(key, str) and isinstance(value, (str, int, float))
    } if isinstance(raw_headers, dict) else {}
    headers.setdefault("Accept", "*/*")
    headers.setdefault("User-Agent", DEFAULT_USER_AGENT)
    return headers


def sniff_media_kind(url, headers):
    """Classify a stream whose URL carries no file extension.

    Radio and IPTV endpoints are frequently bare paths (``/98``, ``/play/a0cn``)
    that serve raw MP3/AAC or an HLS manifest. Guessing from the URL alone makes
    the proxy rewrite audio bytes as a playlist, so read the first bytes instead.
    """
    command = ["curl", "-k", "-L", "-sS", "--max-time", "8", "-r", "0-1023", "-o", "-",
               "-w", "\nOVARA_CT:%{content_type}"]
    for key, value in (headers or {}).items():
        command.extend(["-H", f"{key}: {value}"])
    command.append(url)
    process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    marker = b"\nOVARA_CT:"
    if marker not in process.stdout:
        return "hls"
    body, metadata = process.stdout.rsplit(marker, 1)
    content_type = metadata.decode("utf-8", errors="replace").strip().lower()
    if body.lstrip().startswith(b"#EXTM3U") or "mpegurl" in content_type:
        return "hls"
    if content_type.startswith(("audio/", "video/", "application/ogg")):
        return "direct"
    if body.lstrip()[:1] == b"<":
        return "direct"
    return "hls"


def strip_embed_ad_loaders(html):
    """Remove known pop-under / tab-up loader scripts from embed HTML.

    The Adcash-style loaders (gt.calmerfunli.click et al.) open the
    AliExpress/VPN tab-up ads on user click. Stripping their <script> tags
    before the page is served kills the pop at the source; the aclib stub in
    the ad-killer JS catches any loader that still loads.
    """
    loader_pattern = re.compile(
        r'<script[^>]*\b(?:src|data-src)\s*=\s*["\'][^"\']*'
        r"(?:calmerfunli|createlouisville|tagivi\.com|adcash|aclib|propellerads|"
        r"propellerclick|popads|popcash|hilltopads|clickadu|exoclick|adsterra|"
        r"onclckds|highperformanceformat|stpd\.cloud|adligature|loftmoney|"
        r"monetag|zeropark|bidgear|galaksion|ad-maven|mgid|trafficjunky|"
        r"juicyads|trafficstars|etology|luckyads|coinzilla|a-ads|bitmedia)"
        r'[^"\']*["\'][^>]*>\s*</script\s*>',
        re.I,
    )
    html = loader_pattern.sub("", html)
    # Inline Adcash/Popcash init snippets: aclib.runPop(...) and friends.
    inline_pattern = re.compile(
        r"<script(?![^>]*\bsrc\s*=)[^>]*>(?:(?!</script>).)*?"
        r"(?:aclib|runPop|Adcash|adcash|popunder|Popunder)(?:(?!</script>).)*?"
        r"</script\s*>",
        re.I | re.S,
    )
    html = inline_pattern.sub("", html)
    # disable-devtool.js (vidsrc.sh / player pool hosts): its Performance
    # detector false-positives in automated and slow browsers and its kill()
    # handler then location.replace("about:blank")s the frame — the player
    # vanishes mid-load. It also relays VS_DEVTOOLS messages that make the
    # PARENT frame kill itself. Strip the loader tags and the inline init
    # blocks entirely; nothing on these pages needs devtool blocking.
    ddt_tag_pattern = re.compile(
        r'<script[^>]*\bsrc\s*=\s*["\'][^"\']*disable-devtool[^"\']*["\'][^>]*>\s*</script\s*>',
        re.I,
    )
    html = ddt_tag_pattern.sub("", html)
    ddt_init_pattern = re.compile(
        r"<script(?![^>]*\bsrc\s*=)[^>]*>(?:(?!</script>).)*?"
        r"DisableDevtool\s*\((?:(?!</script>).)*?</script\s*>",
        re.I | re.S,
    )
    return ddt_init_pattern.sub("", html)


def inject_embed_ad_block(html, embed_url):
    """Rewrite an embed host's HTML so its ad layer never renders.

    The player itself stays: we only neutralise the pieces that draw overlays,
    popups and redirect interstitials. Injected before the host's own scripts:
      - <base href> so relative player assets keep loading from the host,
      - CSS that pins the real player above every ad layer and hides the
        known overlay containers,
      - a stub script that defuses common ad SDKs and popup/redirect calls
        before the host's code runs.
    """
    parsed = urlparse(embed_url)
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    base_tag = f'<base href="{origin}/">' if origin else ""
    external_link_rule = (
        f'  a[target="_blank"][href*="http"]:not([href*="{origin}"]) {{ display: none !important; visibility: hidden !important; opacity: 0 !important; pointer-events: none !important; }}\n'
        if origin
        else ""
    )
    ad_killer_css = f"""
<style id="ovara-ad-killer">
  /* Known overlay/ad containers across the embed hosts we serve. */
  [class*="ad-"], [class*="-ad"], [class*="ads-"], [class*="-ads"],
  [class*="advert"], [class*="Ad-"], [id*="ad-"], [id*="-ad"], [id*="ads"],
  [id*="advert"], [class*="overlay"], [class*="popup"], [class*="banner"],
  [class*="interstitial"], [class*="vast"], [class*="vpaid"], [class*="ima-"],
  iframe[src*="doubleclick"], iframe[src*="googlesyndication"],
  iframe[src*="googletagmanager"], iframe[src*="adserve"], iframe[src*="/ads/"],
  iframe[src*="propellerads"], iframe[src*="popads"], iframe[src*="adcash"],
  iframe[src*="hilltopads"], iframe[src*="clickadu"], iframe[src*="exoclick"],
{external_link_rule}  /* The real player always wins the stacking war. */
  video, [class*="player"], [id*="player"], [class*="jw-"], [class*="video-js"] {{ z-index: 2147483646 !important; }}
  body {{ overflow: hidden !important; }}
</style>"""
    ad_killer_js = """
<script id="ovara-ad-stub">
(function () {
  "use strict";
  var EMBED_ORIGIN = "__OVARA_EMBED_ORIGIN__";
  var noop = function () { return {}; };
  // Ad SDK stubs: hosts probe for these before calling them; a stubbed
  // global makes their init paths succeed silently without network calls.
  window.googletag = window.googletag || { cmd: [], defineSlot: noop, display: noop, pubads: function () { return { addEventListener: noop, setTargeting: noop, enableSingleRequest: noop, enableServices: noop, refresh: noop, definePassback: noop }; }, cmd: window.googletag && window.googletag.cmd || [] };
  window.googletag.cmd = window.googletag.cmd || [];
  window.googletag.cmd.push = window.googletag.cmd.push || function (fn) { try { fn(); } catch (e) {} };
  window.adsbygoogle = window.adsbygoogle || { push: noop, loaded: true };
  window.pbjs = window.pbjs || { que: [], addAdUnits: noop, requestBids: noop, setConfig: noop, getHighestCpmBids: function () { return []; }, cmd: [] };
  window.pbjs.que = window.pbjs.que || [];
  // Adcash / Popcash pop-under SDK: hosts call aclib.runPop(zoneId) to arm
  // the tab-up ad. A stubbed global makes the call a silent no-op.
  window.aclib = window.aclib || {};
  window.aclib.runPop = noop;
  window.aclib.runBanner = noop;
  window.aclib.runInterstitial = noop;
  window.aclib.runInPagePush = noop;
  window.aclib.runAutoTag = noop;
  window.Adcash = window.Adcash || {};
  window.Adcash.runPop = noop;
  // Popups and tab-unders die here.
  window.open = function () { return null; };
  // disable-devtool.js (vidsrc.sh / stellarconductornexus anti-tamper) runs a
  // console.table-vs-console.log timing probe whose Performance detector
  // false-positives in automated and slow browsers, and its kill() handler
  // then location.replace("about:blank")s the whole frame — the player
  // vanishes mid-load. Neuter it before the host script runs: a no-op
  // DisableDevtool global makes the host's `if (!window.DisableDevtool)
  // return;` guard bail out, so no detector loop ever starts.
  window.DisableDevtool = function () {};
  // Same-origin fetch relay: the injected <base href> points at the embed
  // host, so the player's relative fetch()/XHR calls resolve cross-origin
  // and die on CORS (the host sends no ACAO header). Wrap fetch and
  // XMLHttpRequest.open to route those calls through our own /api/embedproxy
  // relay, which fetches the same URL server-side. Their player code stays
  // untouched.
  try {
    var EMBED_ORIGIN = "__OVARA_EMBED_ORIGIN__";
    // Absolute same-origin prefix: the injected <base href> points at the
    // embed host, so a relative proxy path would resolve against the HOST
    // (CORS death). Anchoring to location.origin keeps the relay same-origin.
    var PROXY_PREFIX = window.location.origin + "/api/embedproxy?url=";
    var relay = function (raw) {
      try {
        var abs = new URL(String(raw), EMBED_ORIGIN).href;
        if (abs.indexOf(EMBED_ORIGIN) === 0 && abs.indexOf(PROXY_PREFIX) !== 0) {
          return PROXY_PREFIX + encodeURIComponent(abs);
        }
      } catch (e) {}
      return raw;
    };
    // Route every iframe src assignment through the proxy at the setter
    // level: the stellar player builds #player_frame in JS with a bare host
    // URL, and a post-hoc attribute rewrite loses the race against the
    // navigation the assignment already started.
    try {
      var frameProto = Object.getPrototypeOf(document.createElement("iframe"));
      var srcDesc = Object.getOwnPropertyDescriptor(frameProto, "src");
      if (srcDesc && srcDesc.set) {
        Object.defineProperty(frameProto, "src", {
          get: srcDesc.get,
          set: function (v) { srcDesc.set.call(this, relay(v)); },
          configurable: true,
        });
      }
    } catch (e) {}
    if (window.fetch && !window.fetch.__ovaraRelay) {
      var realFetch = window.fetch.bind(window);
      var wrappedFetch = function (input, init) {
        try {
          if (typeof input === "string") input = relay(input);
          else if (input && input.url) input = new URL(relay(input.url), EMBED_ORIGIN);
        } catch (e) {}
        return realFetch(input, init);
      };
      wrappedFetch.__ovaraRelay = true;
      window.fetch = wrappedFetch;
    }
    if (window.XMLHttpRequest && !window.XMLHttpRequest.prototype.__ovaraRelay) {
      var realOpen = window.XMLHttpRequest.prototype.open;
      window.XMLHttpRequest.prototype.open = function (method, url) {
        try { url = relay(url); } catch (e) {}
        return realOpen.apply(this, [method, url].concat([].slice.call(arguments, 2)));
      };
      window.XMLHttpRequest.prototype.__ovaraRelay = true;
    }
  } catch (e) {}
  try {
    var realAssign = window.location.assign.bind(window.location);
    var realReplace = window.location.replace.bind(window.location);
    var internal = function (url) {
      var target = String(url || "");
      return target.indexOf(window.location.origin) === 0 || target.charAt(0) === "/" || target.charAt(0) === "#";
    };
    window.location.assign = function (url) { if (internal(url)) realAssign(url); };
    window.location.replace = function (url) { if (internal(url)) realReplace(url); };
    // Frame-busting: player pages do window.top.location = playerUrl (a
    // cross-origin write that escapes our proxy and re-arms the host's
    // anti-tamper scripts on the top window). Block external navigations
    // through the href setter too.
    try {
      var locProto = Object.getPrototypeOf(window.location);
      var hrefDesc = Object.getOwnPropertyDescriptor(locProto, "href");
      if (hrefDesc && hrefDesc.set) {
        Object.defineProperty(locProto, "href", {
          get: hrefDesc.get,
          set: function (url) { if (internal(url)) hrefDesc.set.call(window.location, url); },
          configurable: true,
        });
      }
    } catch (e) {}
  } catch (e) {}
  // Click-jacking overlays that cover the player: any full-size transparent
  // element injected above the video gets pointer-events stripped.
  function sweep() {
    try {
      var nodes = document.body ? document.body.querySelectorAll("div, a, ins") : [];
      for (var i = 0; i < nodes.length; i++) {
        var node = nodes[i];
        if (node.querySelector && (node.querySelector("video") || node.querySelector("iframe"))) continue;
        if (node.matches && node.matches("[class*='player'], [id*='player'], .jwplayer, .video-js")) continue;
        var style = window.getComputedStyle(node);
        if (style.position === "fixed" || style.position === "absolute") {
          var rect = node.getBoundingClientRect();
          if (rect.width > window.innerWidth * 0.6 && rect.height > window.innerHeight * 0.6) {
            node.style.setProperty("pointer-events", "none", "important");
            node.style.setProperty("z-index", "0", "important");
          }
        }
      }
    } catch (e) {}
  }
  // Corner promo widgets (gift icons, notification bubbles, floating X
  // buttons): small fixed/absolute boxes pinned to a viewport corner that
  // are not part of the player chrome. Remove them outright.
  function cornerSweep() {
    try {
      if (!document.body) return;
      var nodes = document.body.querySelectorAll("div, a, img, button, span");
      for (var i = 0; i < nodes.length; i++) {
        var node = nodes[i];
        if (!node.parentNode) continue;
        if (node.querySelector && node.querySelector("video")) continue;
        if (node.closest && node.closest("[class*='player'], [id*='player'], .jwplayer, .video-js")) continue;
        var style = window.getComputedStyle(node);
        if (style.position !== "fixed" && style.position !== "absolute") continue;
        var rect = node.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0 || rect.width > 220 || rect.height > 220) continue;
        var nearCorner = (rect.right > window.innerWidth - 260 || rect.left < 260) &&
          (rect.bottom > window.innerHeight - 260 || rect.top < 260);
        if (!nearCorner) continue;
        var interactive = node.tagName === "BUTTON" || node.tagName === "A" || node.tagName === "IMG" ||
          (node.getAttribute && node.getAttribute("role") === "button") ||
          (style.cursor === "pointer");
        var hasMedia = node.querySelector && node.querySelector("video, iframe:not([src*='ad']), canvas");
        if (interactive && !hasMedia) {
          node.parentNode.removeChild(node);
        }
      }
    } catch (e) {}
  }
  // Fake notification / "premium account" popups: small floating boxes with
  // Accept/Cancel/Allow style action links, anywhere on screen. These are
  // ad-funnel toasts, not player UI, so they get removed on sight.
  function popupSweep() {
    try {
      if (!document.body) return;
      var nodes = document.body.querySelectorAll("div, aside, section");
      for (var i = 0; i < nodes.length; i++) {
        var node = nodes[i];
        if (!node.parentNode) continue;
        if (node.querySelector && node.querySelector("video")) continue;
        if (node.closest && node.closest("[class*='player'], [id*='player'], .jwplayer, .video-js")) continue;
        var style = window.getComputedStyle(node);
        if (style.position !== "fixed" && style.position !== "absolute") continue;
        var rect = node.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0 || rect.width > window.innerWidth * 0.9 || rect.height > window.innerHeight * 0.8) continue;
        var hasMedia = node.querySelector && node.querySelector("video, iframe, canvas");
        if (hasMedia) continue;
        var links = node.querySelectorAll("a, button");
        var actions = 0;
        for (var j = 0; j < links.length; j++) {
          var text = (links[j].textContent || "").trim().toLowerCase();
          if (/^(accept|cancel|allow|ok|got it|continue|proceed|subscribe|enable|enable notifications|allow notifications|later|close|dismiss|x)$/.test(text)) actions++;
        }
        var cls = ((node.className && String(node.className)) || "") + " " + (node.id || "");
        var looksNotification = /notif|push-|swal|toast|popup|dialog|promo|offer|subscribe/i.test(cls);
        if (actions >= 1 || (looksNotification && node.textContent.length < 500)) {
          node.parentNode.removeChild(node);
        }
      }
    } catch (e) {}
  }
  // Known ad-network / affiliate widgets by brand: AliExpress gift promos,
  // VPN banners, shopping widgets. Match by class/id/text signature and
  // remove the whole widget regardless of position or size.
  var AD_BRANDS = /aliexpress|alibaba|shein|temu|wish|nordvpn|surfshark|expressvpn|cyberghost|mcafee|adguard|gift|present|reward|bonus|cashback|coupon|deal/i;
  function brandSweep() {
    try {
      if (!document.body) return;
      var nodes = document.body.querySelectorAll("div, a, iframe, img, section, aside");
      for (var i = 0; i < nodes.length; i++) {
        var node = nodes[i];
        if (!node.parentNode) continue;
        if (node.querySelector && node.querySelector("video")) continue;
        if (node.closest && node.closest("[class*='player'], [id*='player'], .jwplayer, .video-js")) continue;
        var cls = ((node.className && String(node.className)) || "") + " " + (node.id || "");
        var src = node.getAttribute && (node.getAttribute("src") || node.getAttribute("href")) || "";
        var text = node.tagName === "IFRAME" || node.tagName === "IMG" ? "" : (node.textContent || "").slice(0, 300);
        if (!AD_BRANDS.test(cls + " " + src + " " + text)) continue;
        var rect = node.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) continue;
        if (node.querySelector && node.querySelector("video")) continue;
        node.parentNode.removeChild(node);
      }
    } catch (e) {}
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", sweep);
    document.addEventListener("DOMContentLoaded", cornerSweep);
    document.addEventListener("DOMContentLoaded", popupSweep);
    document.addEventListener("DOMContentLoaded", brandSweep);
  } else {
    sweep();
    cornerSweep();
    popupSweep();
    brandSweep();
  }
  window.setInterval(sweep, 1500);
  window.setInterval(cornerSweep, 1200);
  window.setInterval(popupSweep, 1200);
  window.setInterval(brandSweep, 1200);
  if (window.MutationObserver) {
    try {
      var observer = new MutationObserver(function () { cornerSweep(); popupSweep(); brandSweep(); iframeRelay(); });
      observer.observe(document.documentElement, { childList: true, subtree: true });
    } catch (e) {}
  }
  // Dynamically created iframes (the stellar player builds #player_frame in
  // JS with a bare host URL) must also load through our proxy, or they run
  // unstubbed anti-tamper scripts and frame-bust the top window.
  function iframeRelay() {
    try {
      var frames = document.querySelectorAll("iframe[src]");
      for (var i = 0; i < frames.length; i++) {
        var fr = frames[i];
        var src = fr.getAttribute("src") || "";
        if (!src || src.indexOf(PROXY_PREFIX) === 0 || src.indexOf("/api/embed") === 0) continue;
        var abs = new URL(src, EMBED_ORIGIN).href;
        if (abs.indexOf(EMBED_ORIGIN) !== 0) continue;
        fr.setAttribute("src", PROXY_PREFIX + encodeURIComponent(abs));
      }
    } catch (e) {}
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", iframeRelay);
  } else {
    iframeRelay();
  }
  window.setInterval(iframeRelay, 1000);
})();
</script>"""
    ad_killer_js = ad_killer_js.replace("__OVARA_EMBED_ORIGIN__", origin)
    head_match = re.search(r"<head[^>]*>", html, re.I)
    if head_match:
        position = head_match.end()
        return html[:position] + base_tag + ad_killer_css + ad_killer_js + html[position:]
    html_match = re.search(r"<html[^>]*>", html, re.I)
    if html_match:
        position = html_match.end()
        return html[:position] + "<head>" + base_tag + ad_killer_css + ad_killer_js + "</head>" + html[position:]
    return base_tag + ad_killer_css + ad_killer_js + html


EMBED_FRAME_CACHE = {}
EMBED_FRAME_CACHE_TTL = 120.0
EMBED_FRAME_LOCK = None

# vidsrc.sh's vs_src.php hands the player iframe a URL on a rotating pool of
# custom domains (stellarconductornexus.com, alpinecampingjournal.space, ...).
# Those hosts are not in ALLOWED_EMBED_HOSTS, so the player frame could not be
# proxied and its own disable-devtool.js killed the frame with
# location.replace("about:blank") in automated/slow browsers. Hosts seen in
# relayed vs_src.php responses are remembered here for a TTL and accepted by
# the embedframe/embedproxy routes, keeping the proxy closed to strangers.
DYNAMIC_EMBED_HOSTS = {}
DYNAMIC_EMBED_HOST_TTL = 3600.0
DYNAMIC_EMBED_HOST_LOCK = None
_VS_SRC_HOST = "vidsrc.sh"

# The proxied player page's <base href> points at the embed host, but the
# browser still resolves some root-relative asset URLs against OUR origin
# (the page is served from /api/embedproxy). Those hit serve_static and 404
# with JSON, which strict MIME checking rejects — the player's JS/CSS never
# loads and the video stays black. Remember the most recent embed origin so
# the static fallback can relay those asset paths from the real host.
_LAST_EMBED_ORIGIN = {"url": "", "ts": 0.0}
_LAST_EMBED_ORIGIN_TTL = 600.0
_EMBED_ASSET_PREFIXES = ("/embed/", "/vs_captcha/", "/assets/", "/staticp/")


def _dynamic_host_lock():
    global DYNAMIC_EMBED_HOST_LOCK
    if DYNAMIC_EMBED_HOST_LOCK is None:
        import threading
        DYNAMIC_EMBED_HOST_LOCK = threading.Lock()
    return DYNAMIC_EMBED_HOST_LOCK


def remember_dynamic_embed_host(url):
    """Record a host returned by a relayed vs_src.php response."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme in ("http", "https") and host and host != _VS_SRC_HOST:
            with _dynamic_host_lock():
                DYNAMIC_EMBED_HOSTS[host] = time.time() + DYNAMIC_EMBED_HOST_TTL
    except Exception:
        pass


def host_allowed_for_embed(host):
    """Allowlist check including dynamically learned player-pool hosts."""
    host = (host or "").lower()
    if host in ALLOWED_EMBED_HOSTS:
        return True
    now = time.time()
    with _dynamic_host_lock():
        expires = DYNAMIC_EMBED_HOSTS.get(host)
        if expires is None:
            return False
        if expires < now:
            del DYNAMIC_EMBED_HOSTS[host]
            return False
    return True


def remember_last_embed_origin(url):
    """Record the most recent embed origin for asset-path relaying."""
    try:
        parsed = urlparse(url)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            with _dynamic_host_lock():
                _LAST_EMBED_ORIGIN["url"] = f"{parsed.scheme}://{parsed.netloc}"
                _LAST_EMBED_ORIGIN["ts"] = time.time()
    except Exception:
        pass


def last_embed_origin():
    with _dynamic_host_lock():
        entry = dict(_LAST_EMBED_ORIGIN)
    if entry["url"] and time.time() - entry["ts"] < _LAST_EMBED_ORIGIN_TTL:
        return entry["url"]
    return ""


def _embed_frame_lock():
    global EMBED_FRAME_LOCK
    if EMBED_FRAME_LOCK is None:
        import threading

        EMBED_FRAME_LOCK = threading.Lock()
    return EMBED_FRAME_LOCK


def fetch_embed_frame(url):
    """Fetch an embed page's HTML, falling back to a redirect stub.

    Returns (html, final_url). When the host blocks server-side fetches the
    stub makes the iframe follow the real URL client-side, so playback still
    works — just without the injected ad-killer.
    """
    now = time.time()
    with _embed_frame_lock():
        cached = EMBED_FRAME_CACHE.get(url)
        if cached and now - cached["ts"] < EMBED_FRAME_CACHE_TTL:
            return cached["value"]
    command = [
        "curl", "-k", "-L", "-sS", "--max-time", "12", "-o", "-",
        "-w", "\nOVARA_FINAL_URL:%{url_effective}\nOVARA_STATUS:%{http_code}",
        "-H", "User-Agent: " + DEFAULT_USER_AGENT,
        "-H", "Accept: text/html,application/xhtml+xml",
        "-H", "Accept-Language: en-US,en;q=0.9",
        "-H", "Referer: https://vidsrc.sh/",
        url,
    ]
    process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
    marker = b"\nOVARA_FINAL_URL:"

    def _proxied_stub(target):
        # Keep the fallback INSIDE our proxy: a direct meta-refresh would
        # escape the ad-killer and re-arm the host's anti-tamper scripts.
        proxied = "/api/embedframe?url=" + quote(target, safe="")
        return (
            '<!DOCTYPE html><html><head><meta http-equiv="refresh" content="0;url='
            + html_module.escape(proxied, quote=True) + '"></head><body></body></html>'
        )

    if marker not in process.stdout:
        return _proxied_stub(url), url
    body, metadata = process.stdout.rsplit(marker, 1)
    lines = metadata.decode("utf-8", errors="replace").splitlines()
    final_url = lines[0].strip() if lines else url
    status_line = lines[1].strip() if len(lines) > 1 else ""
    try:
        status = int(status_line.split(":", 1)[1])
    except (IndexError, ValueError):
        status = 0
    if not (200 <= status < 400) or not body.strip():
        return _proxied_stub(url), url
    html_text = body.decode("utf-8", errors="replace")
    value = (html_text, final_url)
    with _embed_frame_lock():
        EMBED_FRAME_CACHE[url] = {"ts": now, "value": value}
    return value


def register_playback_server(name, url, headers):
    if is_dash_url(url):
        return register_dash_server(name, url, headers)
    if is_progressive_video_url(url) or is_audio_stream_url(url):
        return register_direct_server(name, url, headers)
    # Some stations advertise a .m3u8 path but answer with raw MPEG-TS bytes.
    # hls.js cannot parse that, so trust the sniffed bytes over the extension.
    if sniff_media_kind(url, headers) == "direct":
        return register_direct_server(name, url, headers)
    return register_hls_server(name, url, headers)


def resolve_saved_playback_servers(saved_servers):
    servers = []
    for index, server in enumerate(saved_servers or []):
        if not isinstance(server, dict):
            continue
        if str(server.get("provider") or "").lower() == "embed":
            embed = str(server.get("url") or "").strip()
            if not embed and server.get("ref") and server.get("host"):
                try:
                    season = int(server.get("se") or 0)
                    episode = int(server.get("ep") or 0)
                except (TypeError, ValueError):
                    season = episode = 0
                embed = vod_catalog.embed_url(
                    str(server["host"]), str(server["ref"]),
                    "series" if season or episode else "movie", season, episode,
                )
            if embed.startswith(("http://", "https://")):
                servers.append({"name": f"Server {index + 1}", "url": embed})
            continue
        source_url = server_playback_url(server)
        if not source_url or not is_direct_media_url(source_url):
            continue
        parsed_url = urlparse(source_url)
        if (
            parsed_url.scheme not in ("http", "https")
            or not parsed_url.hostname
            or parsed_url.username
            or parsed_url.password
        ):
            continue
        name = f"Server {index + 1}"
        playable = register_playback_server(name, source_url, server_playback_headers(server))
        subtitle_rows = server.get("subtitles") or server.get("captions") or []
        if isinstance(subtitle_rows, list):
            subtitles = []
            for subtitle in subtitle_rows:
                row = {"url": subtitle} if isinstance(subtitle, str) else subtitle
                if not isinstance(row, dict):
                    continue
                subtitle_url = str(row.get("url") or row.get("src") or "").strip()
                parsed_subtitle = urlparse(subtitle_url)
                subtitle_format = str(row.get("format") or "").lower()
                if (
                    parsed_subtitle.scheme not in ("http", "https")
                    or not parsed_subtitle.hostname
                    or parsed_subtitle.username
                    or parsed_subtitle.password
                    or (subtitle_format != "vtt" and not parsed_subtitle.path.lower().endswith(".vtt"))
                ):
                    continue
                subtitles.append({
                    "url": subtitle_url[:4096],
                    "format": "vtt",
                    "label": str(row.get("label") or row.get("language") or "Captions")[:80],
                    "language": str(row.get("language") or row.get("srclang") or "und")[:35],
                })
            if subtitles:
                playable["subtitles"] = subtitles
        servers.append(playable)
    return renumber_playback_servers(servers)


def playback_server_priority(server):
    """Direct/proxy/dash streams first; plain embeds (which carry ads) last."""
    if not isinstance(server, dict):
        return 2
    if server.get("dashUrl") or server.get("proxyUrl") or server.get("directUrl"):
        return 0
    return 1


def renumber_playback_servers(servers):
    numbered = []
    for index, server in enumerate(sorted(servers or [], key=playback_server_priority), start=1):
        if not isinstance(server, dict):
            continue
        row = dict(server)
        row["name"] = f"Server {index}"
        numbered.append(row)
    return numbered


def media_segment_path(token, target):
    encoded = base64.urlsafe_b64encode(target.encode("utf-8")).decode("ascii").rstrip("=")
    extension = Path(urlparse(target).path).suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,8}", extension):
        extension = ""
    return "/api/media/" + token + "/segment/" + encoded + extension


def carry_playlist_token(base_url, resolved):
    """Re-attach the master playlist's ?token= to child playlists and segments.

    vidsrc.sh pool hosts 401 on any /plp/ or /staticp/ URL without the JWT that
    the master playlist carried, and urljoin drops the query when resolving
    relative paths.
    """
    if "token=" not in base_url or "token=" in resolved:
        return resolved
    token = base_url.split("token=", 1)[1].split("&", 1)[0]
    if not token:
        return resolved
    separator = "&" if "?" in resolved else "?"
    return resolved + separator + "token=" + token


def strip_jpeg_prepended_bytes(target, body):
    """Strip the provider's cover-photo prefix from disguised TS segments.

    vidsrc.sh pool segments are served as image/jpeg with a photo prepended to
    the real MPEG-TS bytes. The photo length is encoded in the trailing hex of
    the segment filename: photoBytes = int(hex, 16) - int(code[:7], 16).
    """
    if b"\x47" not in body[:4096]:
        return body
    match = re.search(r"/staticp/([0-9a-f]{32})/[0-9a-z]+/[A-Za-z0-9_\-]+-([0-9a-f]+)\.", str(target))
    if not match:
        return body
    code, hex_length = match.group(1), match.group(2)
    try:
        photo_bytes = int(hex_length, 16) - int(code[:7], 16)
    except ValueError:
        return body
    if photo_bytes <= 0 or photo_bytes >= len(body):
        return body
    if body[photo_bytes:photo_bytes + 1] != b"\x47":
        return body
    return body[photo_bytes:]


def preflight_drama_servers(servers):
    usable = []
    for server in servers:
        if server.get("dashUrl"):
            token = server.get("transcodeUrl", "").split("/")[-2]
            source = MEDIA_SOURCES.get(token)
            if not source:
                continue
            command = ["curl", "-k", "-L", "-sS", "--max-time", "12", "-o", "-", "-w", "\nOVARA_STATUS:%{http_code}"]
            for key, value in source.get("headers", {}).items():
                command.extend(["-H", f"{key}: {value}"])
            command.append(source["url"])
            process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
            marker = b"\nOVARA_STATUS:"
            if marker in process.stdout:
                body, status_bytes = process.stdout.rsplit(marker, 1)
                try:
                    status = int(status_bytes.strip())
                except ValueError:
                    status = 0
                if 200 <= status < 400 and b"<MPD" in body.upper():
                    usable.append(server)
            continue

        proxy_url = server.get("proxyUrl")
        if not proxy_url:
            continue
        token = proxy_url.split("/")[-2] if "/api/media/" in proxy_url else None
        source = MEDIA_SOURCES.get(token) if token else None
        if not source:
            continue
        target = source["url"]
        headers = source.get("headers") or {}
        command = ["curl", "-k", "-L", "-sS", "--max-time", "12", "-o", "-", "-w", "\nOVARA_STATUS:%{http_code}\nOVARA_CT:%{content_type}"]
        for key, value in headers.items():
            command.extend(["-H", f"{key}: {value}"])
        command.append(target)
        process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        marker = b"\nOVARA_STATUS:"
        if marker not in process.stdout:
            continue
        body, metadata = process.stdout.rsplit(marker, 1)
        metadata_lines = metadata.decode("utf-8", errors="replace").splitlines()
        try:
            status = int(metadata_lines[0].strip())
        except (IndexError, ValueError):
            continue
        if status >= 400:
            continue
        text = body.decode("utf-8", errors="replace")
        if "#EXTM3U" not in text:
            continue

        segment_targets = []
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                segment_targets.append(urljoin(target, line))
            if len(segment_targets) >= 5:
                break
        if not segment_targets:
            continue

        for segment_target in segment_targets:
            segment_process = subprocess.run(
                ["curl", "-k", "-L", "-sS", "--max-time", "8", "-o", "/dev/null", "-w", "%{http_code}", *sum([["-H", f"{key}: {value}"] for key, value in headers.items()], []), segment_target],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            try:
                segment_status = int(segment_process.stdout.strip())
            except ValueError:
                continue
            if 200 <= segment_status < 400:
                usable.append(server)
                break
    return usable


def fgcode_catalog():
    if not FGCODE_API_URL:
        raise ValueError("FGCODE_API_URL is not configured.")
    headers = {"Accept": "application/json", "User-Agent": "OvaraPlus-Prototype/1.0"}
    if FGCODE_API_KEY:
        headers["Authorization"] = "Bearer " + FGCODE_API_KEY
        headers["X-API-Key"] = FGCODE_API_KEY
    request = urllib.request.Request(FGCODE_API_URL, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw_body = response.read()
            content_type = response.headers.get("Content-Type", "")
    except urllib.error.URLError as error:
        raise ValueError("Could not reach the FGCODE provider: " + str(error.reason)) from error

    body_text = raw_body.decode("utf-8", errors="replace")
    if "Fatal error" in body_text or "<html" in body_text.lower() or "<!doctype" in body_text.lower():
        raise ValueError("FGCODE provider returned a server/database error instead of catalog JSON. Try the sync again later or verify the provider code.")
    try:
        payload = json.loads(body_text)
    except json.JSONDecodeError as error:
        raise ValueError("FGCODE returned invalid JSON (HTTP content type: " + content_type + ").") from error

    if isinstance(payload, list):
        collections = [("", payload)]
    else:
        collections = []
        if isinstance(payload, dict):
            for key in ("content", "items", "data"):
                candidate = payload.get(key)
                if isinstance(candidate, list):
                    collections = [(key, candidate)]
                    break
            if not collections:
                collections = [
                    (key, payload[key])
                    for key in ("channels", "live_tv", "movies", "series")
                    if isinstance(payload.get(key), list)
                ]
        if not collections:
            raise ValueError("FGCODE JSON must contain a content/list array.")

    normalized = []
    for collection, entries in collections:
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            title = entry.get("title") or entry.get("name") or entry.get("channel_name")
            if not title:
                continue
            content_id = str(entry.get("id") or entry.get("content_id") or entry.get("name") or f"{collection}-{index}")[:120]
            category = str(entry.get("category") or entry.get("group") or entry.get("type") or collection or "Live TV")[:60]
            description = str(entry.get("description") or entry.get("plot") or "Synced from the configured catalog.")[:1000]
            content_type = infer_content_type(
                entry.get("content_type") or entry.get("media_type") or entry.get("type") or entry.get("kind") or category,
                content_id,
                collection,
            )
            country = infer_country(
                content_id,
                title,
                entry.get("country_name") or entry.get("countryName") or entry.get("country_code") or entry.get("country"),
            )
            poster_value = entry.get("poster_url") or entry.get("thumbnail") or entry.get("image") or entry.get("logo") or entry.get("poster")
            if isinstance(poster_value, dict):
                poster_value = poster_value.get("url") or poster_value.get("src")
            poster_url = valid_image_url(poster_value)
            raw_servers = entry.get("servers")
            if not isinstance(raw_servers, list):
                raw_servers = entry.get("streams") or entry.get("links") or entry.get("embed_urls") or []
            if not isinstance(raw_servers, list):
                raw_servers = [raw_servers]
            servers = []
            for server_index, raw_server in enumerate(raw_servers[:10]):
                if isinstance(raw_server, str):
                    server_name = "Server " + str(server_index + 1)
                    server_url = raw_server
                elif isinstance(raw_server, dict):
                    server_name = str(raw_server.get("name") or raw_server.get("title") or "Server " + str(server_index + 1))[:60]
                    server_url = raw_server.get("url") or raw_server.get("embed") or raw_server.get("embed_url") or raw_server.get("link")
                else:
                    continue
                parsed = urlparse(str(server_url or ""))
                if parsed.scheme == "https" and parsed.hostname and parsed.hostname.lower() in ALLOWED_EMBED_HOSTS:
                    servers.append({"name": server_name, "url": str(server_url)[:2048]})
            normalized.append((
                content_id, str(title)[:200], category, description, json.dumps(servers),
                content_type, country, poster_url, 1,
            ))
    if not normalized:
        raise ValueError("FGCODE sync found no usable catalog entries.")
    return normalized


def user_view(row):
    if not row:
        return None
    return {"id": row["id"], "email": row["email"], "role": row["role"]}


def client_ip(handler):
    forwarded = str(handler.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    if forwarded:
        return forwarded[:80]
    return str((handler.client_address or ("",))[0])[:80]


def new_pairing_code():
    return secrets.token_hex(3).upper()


def subscription_remaining(row):
    if not row:
        return {"active": False, "seconds_left": 0, "expired": True}
    try:
        end = datetime.fromisoformat(str(row["expires_at"]))
    except ValueError:
        return {"active": False, "seconds_left": 0, "expired": True}
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    seconds = int((end - datetime.now(timezone.utc)).total_seconds())
    active = str(row["status"]) == "active" and seconds > 0
    return {
        "active": active,
        "expired": not active,
        "seconds_left": max(0, seconds),
        "expires_at": row["expires_at"],
        "plan_key": row["plan_key"],
        "pairing_code": row["pairing_code"] if "pairing_code" in row.keys() else "",
        "seats": int(row["seats"] or PLANS.get(row["plan_key"], {}).get("seats", 4)) if "seats" in row.keys() else PLANS.get(row["plan_key"], {}).get("seats", 4),
    }


def claim_device_user(db, fingerprint, ip, label=""):
    fingerprint = str(fingerprint or "").strip()[:400]
    if len(fingerprint) < 8:
        raise ValueError("Device fingerprint is missing.")
    digest = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()
    device = db.execute("SELECT * FROM devices WHERE fingerprint_hash = ?", (digest,)).fetchone()
    now = now_iso()
    if device:
        db.execute(
            "UPDATE devices SET ip = ?, last_seen = ?, label = CASE WHEN ? != '' THEN ? ELSE label END WHERE id = ?",
            (ip[:80], now, label, label[:80], device["id"]),
        )
        user = db.execute("SELECT id, email, role FROM users WHERE id = ?", (device["user_id"],)).fetchone()
        return user_view(user)
    email = f"device-{digest[:12]}@ovara.device"
    username = f"dev_{digest[:10]}"
    try:
        cursor = db.execute(
            "INSERT INTO users (email, username, password_hash, role, created_at) VALUES (?, ?, ?, 'subscriber', ?)",
            (email, username, password_hash(secrets.token_urlsafe(24)), now),
        )
        user_id = cursor.lastrowid
    except sqlite3.IntegrityError:
        user = db.execute("SELECT id, email, role FROM users WHERE email = ?", (email,)).fetchone()
        user_id = user["id"]
    db.execute(
        "INSERT INTO devices (user_id, fingerprint_hash, ip, label, last_seen, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, digest, ip[:80], (label or "This device")[:80], now, now),
    )
    return user_view(db.execute("SELECT id, email, role FROM users WHERE id = ?", (user_id,)).fetchone())


def smtp_sender():
    """Envelope sender. Falls back to the login user when unset."""
    return SMTP_FROM or SMTP_USER


def smtp_configured():
    return bool(SMTP_HOST and smtp_sender() and (SMTP_USER and SMTP_PASSWORD or SMTP_SECURITY == "plain"))


def send_mail(message):
    """Deliver one message over the configured relay.

    Keeps the Gmail path working unchanged while allowing a privacy provider or
    a local relay. STARTTLS is required unless the relay is explicitly plain.
    """
    if SMTP_SECURITY == "ssl":
        client = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15, context=ssl.create_default_context())
    else:
        client = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15)
    with client as smtp:
        smtp.ehlo()
        if SMTP_SECURITY == "starttls":
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
        if SMTP_USER and SMTP_PASSWORD:
            smtp.login(SMTP_USER, SMTP_PASSWORD)
        smtp.send_message(message)


def reset_email_configured():
    parsed = urlparse(PUBLIC_URL)
    return bool(
        smtp_configured()
        and parsed.scheme == "https" and parsed.hostname
        and not parsed.username and not parsed.password
        and not parsed.path and not parsed.query and not parsed.fragment
    )


def send_verification_code(email, code):
    message = EmailMessage()
    message["From"] = smtp_sender()
    message["To"] = email
    if SUPPORT_EMAIL:
        message["Reply-To"] = SUPPORT_EMAIL
    message["Subject"] = "Verify your Ovara+ email"
    message.set_content(
        f"Your Ovara+ verification code is {code}. It expires in 10 minutes.\n\n"
        "If you did not request this, ignore this message. Do not share the code.\n\n"
        f"Need help? Reply to this message or write to {SUPPORT_EMAIL}."
    )
    send_mail(message)


def begin_registration(email, password, referral_code=""):
    if not isinstance(email, str) or len(email) > 254:
        raise ValueError("Enter a valid email address.")
    email = email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or email.endswith("@ovara.device"):
        raise ValueError("Enter a valid email address.")
    if not isinstance(password, str) or not 10 <= len(password) <= 1024:
        raise ValueError("Password must contain 10 to 1024 characters.")
    if not isinstance(referral_code, str) or (referral_code and not re.fullmatch(r"[A-Za-z0-9_-]{16}", referral_code)):
        raise ValueError("Enter a valid referral code.")
    now = time.time()
    email_hash = hashlib.sha256(email.encode()).hexdigest()
    code = f"{secrets.randbelow(1000000):06d}"
    encoded_password = password_hash(password)
    encoded_code = password_hash(code)
    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM registration_requests WHERE requested_at < ?", (now - 3600,))
        db.execute("DELETE FROM pending_registrations WHERE expires_at <= ?", (now,))
        db.execute("DELETE FROM pending_referrals WHERE email NOT IN (SELECT email FROM pending_registrations)")
        recent = db.execute(
            "SELECT COUNT(*) FROM registration_requests WHERE email_hash = ? AND requested_at > ?",
            (email_hash, now - 900),
        ).fetchone()[0]
        total = db.execute("SELECT COUNT(*) FROM registration_requests").fetchone()[0]
        if recent >= 3 or total >= 300:
            raise ValueError("Too many registration requests. Please try again later.")
        db.execute("INSERT INTO registration_requests (email_hash, requested_at) VALUES (?, ?)", (email_hash, now))
        existing = db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            return
        referrer = None
        if referral_code:
            referrer = db.execute(
                """SELECT users.id FROM referral_codes JOIN users ON users.id = referral_codes.user_id
                   WHERE referral_codes.code = ? AND users.role = 'subscriber' AND users.email != ?""",
                (referral_code, email),
            ).fetchone()
            if not referrer:
                raise ValueError("Referral code was not found or cannot be used.")
        db.execute(
            """INSERT INTO pending_registrations (email, password_hash, code_hash, expires_at, attempts)
               VALUES (?, ?, ?, ?, 0)
               ON CONFLICT(email) DO UPDATE SET password_hash = excluded.password_hash,
                   code_hash = excluded.code_hash, expires_at = excluded.expires_at, attempts = 0""",
            (email, encoded_password, encoded_code, now + 600),
        )
        db.execute("DELETE FROM pending_referrals WHERE email = ?", (email,))
        if referrer:
            db.execute("INSERT INTO pending_referrals (email, referrer_id) VALUES (?, ?)", (email, referrer["id"]))
    try:
        send_verification_code(email, code)
    except (smtplib.SMTPException, OSError, ValueError):
        with closing(connect_db()) as db, db:
            db.execute("DELETE FROM pending_registrations WHERE email = ? AND code_hash = ?", (email, encoded_code))
            if db.execute("SELECT 1 FROM pending_registrations WHERE email = ?", (email,)).fetchone() is None:
                db.execute("DELETE FROM pending_referrals WHERE email = ?", (email,))
        sys.stderr.write("Verification email delivery failed; check SMTP configuration and service logs.\n")
        raise RuntimeError("Could not send verification email. Please try again later.") from None


def finish_registration(email, code):
    if not isinstance(email, str) or len(email) > 254 or not isinstance(code, str) or not re.fullmatch(r"\d{6}", code, re.ASCII):
        raise ValueError("Invalid or expired verification code.")
    email = email.strip().lower()
    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        pending = db.execute("SELECT * FROM pending_registrations WHERE email = ?", (email,)).fetchone()
        if not pending or pending["expires_at"] <= time.time() or pending["attempts"] >= 5:
            raise ValueError("Invalid or expired verification code.")
        if not verify_password(code, pending["code_hash"]):
            db.execute("UPDATE pending_registrations SET attempts = attempts + 1 WHERE email = ?", (email,))
            # Commit the failed attempt before returning an error.
            db.commit()
            raise ValueError("Invalid or expired verification code.")
        try:
            cursor = db.execute(
                "INSERT INTO users (email, password_hash, role, created_at) VALUES (?, ?, 'subscriber', ?)",
                (email, pending["password_hash"], now_iso()),
            )
        except sqlite3.IntegrityError:
            raise ValueError("Invalid or expired verification code.") from None
        referral = db.execute("SELECT referrer_id FROM pending_referrals WHERE email = ?", (email,)).fetchone()
        if referral:
            db.execute("INSERT INTO referrals (referred_id, referrer_id) VALUES (?, ?)",
                       (cursor.lastrowid, referral["referrer_id"]))
        db.execute("DELETE FROM pending_referrals WHERE email = ?", (email,))
        db.execute("DELETE FROM pending_registrations WHERE email = ?", (email,))
        return {"id": cursor.lastrowid, "email": email, "role": "subscriber"}


def referral_code_for_user(db, user_id):
    row = db.execute("SELECT code FROM referral_codes WHERE user_id = ?", (user_id,)).fetchone()
    if row:
        return row["code"]
    for _ in range(5):
        code = secrets.token_urlsafe(12)
        try:
            db.execute("INSERT INTO referral_codes (user_id, code) VALUES (?, ?)", (user_id, code))
            return code
        except sqlite3.IntegrityError:
            row = db.execute("SELECT code FROM referral_codes WHERE user_id = ?", (user_id,)).fetchone()
            if row:
                return row["code"]
    raise RuntimeError("Could not generate a unique referral code.")


def send_password_reset(email, token):
    message = EmailMessage()
    message["From"] = smtp_sender()
    message["To"] = email
    if SUPPORT_EMAIL:
        message["Reply-To"] = SUPPORT_EMAIL
    message["Subject"] = "Reset your Ovara+ password"
    message.set_content(
        "A password reset was requested for your Ovara+ account.\n\n"
        f"Open this link within 30 minutes:\n{PUBLIC_URL}/#reset={token}\n\n"
        "If you did not request this, you can ignore this message.\n\n"
        f"Need help? Reply to this message or write to {SUPPORT_EMAIL}."
    )
    send_mail(message)


def request_password_reset(email):
    now = time.time()
    email = str(email or "").strip().lower()
    email_hash = hashlib.sha256(email.encode("utf-8")).hexdigest()
    token = secrets.token_urlsafe(32)
    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM password_reset_requests WHERE requested_at < ?", (now - 3600,))
        recent = db.execute(
            "SELECT COUNT(*) FROM password_reset_requests WHERE email_hash = ? AND requested_at > ?",
            (email_hash, now - 900),
        ).fetchone()[0]
        total = db.execute("SELECT COUNT(*) FROM password_reset_requests").fetchone()[0]
        if recent >= 3 or total >= 300:
            return
        db.execute("INSERT INTO password_reset_requests (email_hash, requested_at) VALUES (?, ?)", (email_hash, now))
        user = db.execute("SELECT id FROM users WHERE email = ? AND email NOT LIKE '%@ovara.device'", (email,)).fetchone()
        if not user:
            return
        db.execute(
            """INSERT INTO password_resets (user_id, token_hash, expires_at, requested_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET token_hash = excluded.token_hash,
                   expires_at = excluded.expires_at, requested_at = excluded.requested_at""",
            (user["id"], hashlib.sha256(token.encode()).hexdigest(), now + 1800, now),
        )
    try:
        send_password_reset(email, token)
    except (smtplib.SMTPException, OSError, ValueError):
        sys.stderr.write("Password reset email delivery failed; check SMTP configuration and service logs.\n")


def complete_password_reset(token, password):
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise ValueError("This reset link is invalid or expired.")
    if not isinstance(password, str) or not 10 <= len(password) <= 1024:
        raise ValueError("Password must contain 10 to 1024 characters.")
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    encoded_password = password_hash(password)
    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        reset = db.execute(
            "SELECT user_id FROM password_resets WHERE token_hash = ? AND expires_at > ?",
            (token_hash, time.time()),
        ).fetchone()
        if not reset:
            raise ValueError("This reset link is invalid or expired.")
        user_id = reset["user_id"]
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (encoded_password, user_id))
        db.execute("DELETE FROM password_resets WHERE user_id = ?", (user_id,))
        db.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))
        for session_token, session in list(SESSIONS.items()):
            if session[0] == user_id:
                SESSIONS.pop(session_token, None)


class OvaraHandler(BaseHTTPRequestHandler):
    server_version = "OvaraPrototype/0.1"

    def version_string(self):
        # Drop the Python version so the stack is not advertised.
        return "Ovara"

    def send_response(self, code, message=None):
        self._response_started = True
        super().send_response(code, message)

    def _guard(self, route):
        # A bare traceback in the log is fine, but the client should get a
        # clean 500 with the security headers rather than a dropped socket.
        try:
            route()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            if getattr(self, "_response_started", False):
                return
            try:
                self.send_json(500, {"error": "Internal server error."})
            except Exception:
                pass

    def end_headers(self):
        self._send_security_headers()
        super().end_headers()

    def _send_security_headers(self):
        # Every response gets these, including errors and static files, so a
        # single missed route cannot leak a referrer or allow framing.
        self.send_header("X-Content-Type-Options", "nosniff")
        if getattr(self, "framable_response", False):
            # Embed-proxy pages are meant to be framed by our own origin, so
            # the blanket DENY / frame-ancestors 'none' would break playback.
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            embed_origin = getattr(self, "embed_frame_origin", "")
            if embed_origin:
                # The injected <base href> points at the embed host, so the
                # page's relative scripts/styles/fetches resolve there. The
                # default CSP (base-uri 'self', connect-src 'self') would
                # block both — the base tag gets dropped and the player's
                # stream-resolution call 404s against our origin, leaving a
                # black frame. Allow the embed host explicitly instead.
                embed_csp = CSP_POLICY.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
                embed_csp = embed_csp.replace("base-uri 'self'", f"base-uri 'self' {embed_origin}")
                embed_csp = embed_csp.replace("connect-src 'self'", f"connect-src 'self' {embed_origin} https:")
                # The vidsrc player chain resolves metadata from sibling hosts
                # (data.vidsrc.sh) and stream manifests from the rotating pool
                # hosts — all https. connect-src must allow https broadly or
                # the metaApi fetch dies and the player never builds.
                embed_csp = embed_csp.replace("worker-src 'self' blob:", "worker-src 'self' blob: https:")
                # Embed pages ship their own inline bootstrap scripts (player
                # loader, ad-killer wrapper) and inline styles. Without
                # 'unsafe-inline' the browser silently drops them and the
                # player never resolves its stream — black frame forever.
                embed_csp = embed_csp.replace("script-src 'self'", f"script-src 'self' 'unsafe-inline' {embed_origin} https:")
                embed_csp = embed_csp.replace("style-src 'self'", f"style-src 'self' 'unsafe-inline' {embed_origin} https:")
                embed_csp = embed_csp.replace("img-src 'self' data:", f"img-src 'self' data: {embed_origin} https:")
                embed_csp = embed_csp.replace("font-src 'self'", f"font-src 'self' {embed_origin} https:")
                embed_csp = embed_csp.replace("media-src 'self' blob:", f"media-src 'self' blob: {embed_origin} https:")
                self.send_header("Content-Security-Policy", embed_csp)
            else:
                self.send_header(
                    "Content-Security-Policy",
                    CSP_POLICY.replace("frame-ancestors 'none'", "frame-ancestors 'self'"),
                )
        else:
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", CSP_POLICY)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "geolocation=(), camera=(), microphone=(), payment=(), usb=()")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if self.headers.get("X-Forwarded-Proto", "").lower() == "https":
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    def log_message(self, fmt, *args):
        message = fmt % args
        if "/api/media/" in message:
            return
        if LOG_CLIENT_IP:
            sys.stderr.write("%s - %s\n" % (self.address_string(), message))
        else:
            sys.stderr.write("%s\n" % message)

    def write_response(self, body):
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def session_cookie_suffix(self, max_age):
        cors_origin = self.cors_origin()
        host = self.headers.get("Host", "")
        cross_site = bool(cors_origin and urlparse(cors_origin).netloc != host)
        if cross_site:
            return f"Path=/; HttpOnly; Secure; SameSite=None; Max-Age={max_age}"
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""
        return f"Path=/; HttpOnly{secure}; SameSite=Lax; Max-Age={max_age}"

    def cors_origin(self):
        origin = self.headers.get("Origin", "")
        if not origin:
            return None
        parsed = urlparse(origin)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        if parsed.netloc == self.headers.get("Host"):
            return origin
        normalized = origin.rstrip("/")
        if normalized in ALLOWED_WEB_ORIGINS:
            return origin
        host = parsed.netloc.lower()
        if any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in ALLOWED_WEB_ORIGIN_SUFFIXES):
            return origin
        return None

    def rewrite_nested_embed_iframes(self, html, embed_url):
        """Route nested embed iframes through /api/embedframe.

        The vidsrc.to wrapper iframes vidsrc.sh, which carries its own Adcash
        pop loader. That inner frame loads cross-origin and never sees our
        injection — unless its src is rewritten to our proxy, which fetches the
        inner page, strips its ad loaders and injects the ad-killer too.

        The proxied src is absolute (scheme + Host header) because the injected
        <base href> points at the embed host: a relative /api/... path would
        resolve against vidsrc.to and 404.
        """
        parsed = urlparse(embed_url)
        origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
        host_header = (self.headers.get("Host") or "").strip()
        scheme = "https" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else "http"
        self_origin = f"{scheme}://{host_header}" if host_header else ""

        def _rewrite(match):
            tag = match.group(0)
            src_match = re.search(r'\bsrc\s*=\s*["\']([^"\']+)["\']', tag, re.I)
            if not src_match:
                return tag
            src = src_match.group(1)
            if "/api/embedframe" in src:
                return tag
            absolute = urljoin(embed_url or origin, src)
            nested = urlparse(absolute)
            host = (nested.hostname or "").lower()
            if nested.scheme not in ("http", "https") or not host_allowed_for_embed(host):
                return tag
            proxied = f"{self_origin}/api/embedframe?url=" + quote(absolute, safe="")
            return tag[: src_match.start(1)] + proxied + tag[src_match.end(1):]

        return re.sub(r"<iframe\b[^>]*>", _rewrite, html, flags=re.I)

    def send_text(self, status, body):
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_response(payload)

    def _handle_paygate_callback(self):
        """PayGate sends a signed GET and repeats it until answered `ok`."""
        if not PAYGATE_CALLBACK_PUBLIC_KEY:
            return self.send_text(503, "not configured")
        parsed = urlparse(self.path)
        raw_query = parsed.query
        signed = f"{PAYGATE_CALLBACK_BASE}?{raw_query}" if raw_query else PAYGATE_CALLBACK_BASE
        signature = self.headers.get("X-PayGate-Signature", "")
        if not verify_paygate_signature(signed, signature, PAYGATE_CALLBACK_PUBLIC_KEY):
            return self.send_text(403, "bad signature")
        params = {key: values[0] for key, values in urllib.parse.parse_qs(raw_query).items()}
        try:
            apply_paygate_event(params)
        except ValueError as error:
            # A 4xx makes PayGate retry, so a transient mismatch is not lost.
            return self.send_text(400, str(error))
        return self.send_text(200, "ok")

    def send_json(self, status, payload, headers=None):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        cors_origin = self.cors_origin()
        if cors_origin:
            self.send_header("Access-Control-Allow-Origin", cors_origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Vary", "Origin")
        if headers:
            for key, value in headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.write_response(body)

    def read_json(self, max_bytes=65536):
        length = int(self.headers.get("Content-Length", "0"))
        if length > max_bytes:
            raise ValueError("Request is too large")
        return json.loads(self.rfile.read(length) or b"{}")

    def read_raw_body(self, max_bytes=65536):
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > max_bytes:
            raise ValueError("Request is too large")
        return self.rfile.read(length)

    def current_user(self):
        cookie = self.headers.get("Cookie", "")
        token = next((part.strip().split("=", 1)[1] for part in cookie.split(";") if part.strip().startswith("ovara_session=")), None)
        if not token:
            return None
        now = time.time()
        session = SESSIONS.get(token)
        if session and session[1] > now:
            user_id = session[0]
        else:
            SESSIONS.pop(token, None)
            token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
            with closing(connect_db(timeout=8)) as db, db:
                session = db.execute(
                    "SELECT user_id, expires_at FROM auth_sessions WHERE token_hash = ?",
                    (token_hash,),
                ).fetchone()
                if not session or session["expires_at"] <= now:
                    try:
                        db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))
                        db.commit()
                    except sqlite3.OperationalError:
                        pass
                    return None
                user_id = session["user_id"]
                SESSIONS[token] = (user_id, session["expires_at"])
        with closing(connect_db(timeout=8)) as db:
            user = user_view(db.execute("SELECT id, email, role FROM users WHERE id = ?", (user_id,)).fetchone())
        if user and user["email"].endswith("@ovara.device"):
            return None
        return user

    def require_user(self, role=None):
        user = self.current_user()
        if not user:
            self.send_json(401, {"error": "Please sign in."})
            return None
        if role and user["role"] != role:
            self.send_json(403, {"error": "Admin access required."})
            return None
        return user

    def check_origin(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return self.cors_origin() is not None

    def do_OPTIONS(self):
        cors_origin = self.cors_origin()
        if not cors_origin:
            self.send_response(403)
            self.end_headers()
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", cors_origin)
        self.send_header("Access-Control-Allow-Credentials", "true")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, Authorization, X-Deploy-Sync-Secret",
        )
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("Vary", "Origin")
        self.end_headers()

    @staticmethod
    def _api_path_and_query(handler_path):
        parsed_url = urlparse(handler_path)
        path = unquote(parsed_url.path)
        if len(path) > 1 and path.endswith("/"):
            path = path[:-1]
        query = urllib.parse.parse_qs(parsed_url.query)
        if path == "/api/radio/catalog":
            path = "/api/catalog"
            query.setdefault("view", ["radio"])
        elif path == "/api/radio/facets":
            path = "/api/catalog/facets"
            query.setdefault("view", ["radio"])
        elif path == "/api/radio":
            path = "/api/catalog"
            query.setdefault("view", ["radio"])
        return path, query

    def do_GET(self):
        self._response_started = False
        self._guard(self._route_get)

    def _route_get(self):
        path, catalog_query = self._api_path_and_query(self.path)
        if path == "/api/webhooks/paygate":
            return self._handle_paygate_callback()
        if path == "/api/health":
            return self.send_json(200, {"status": "ok", "prototype": True})
        if path.startswith("/api/artwork/"):
            content_id = path.rsplit("/", 1)[-1]
            with connect_db() as db:
                row = db.execute(
                    "SELECT poster_url FROM content WHERE id = ?",
                    (content_id,),
                ).fetchone()
            poster_url = valid_public_url(row["poster_url"] if row else "")
            if not poster_url:
                return self.send_json(404, {"error": "Artwork not found."})
            key = hashlib.sha256(poster_url.encode("utf-8")).hexdigest()
            cache_file = ARTWORK_CACHE / (key + ".img")
            body = None
            content_type = "application/octet-stream"
            if cache_file.is_file():
                body = cache_file.read_bytes()
                if body.startswith(b"\x89PNG"):
                    content_type = "image/png"
                elif body.startswith(b"\xff\xd8"):
                    content_type = "image/jpeg"
                elif body.startswith((b"GIF87a", b"GIF89a")):
                    content_type = "image/gif"
                elif body.startswith(b"RIFF") and body[8:12] == b"WEBP":
                    content_type = "image/webp"
                elif body.startswith(b"<svg") or b"<svg" in body[:512].lower():
                    content_type = "image/svg+xml"
            if body is None:
                try:
                    request = urllib.request.Request(poster_url, headers={"User-Agent": "OvaraPlus/1.0", "Accept": "image/*"})
                    with urllib.request.urlopen(request, timeout=8) as response:
                        content_type = response.headers.get("Content-Type", "application/octet-stream").split(";", 1)[0]
                        if not content_type.startswith("image/"):
                            return self.send_json(415, {"error": "Artwork URL does not return an image."})
                        body = response.read(5 * 1024 * 1024 + 1)
                        if len(body) > 5 * 1024 * 1024:
                            return self.send_json(413, {"error": "Artwork is too large."})
                    cache_file.write_bytes(body)
                except Exception:
                    return self.send_json(502, {"error": "Artwork could not be loaded."})
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, max-age=604800, immutable")
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/api/media/"):
            parts = path.split("/")
            if len(parts) >= 5:
                token = parts[3]
                mode = parts[4]
                source = MEDIA_SOURCES.get(token)
                if not source:
                    return self.send_json(404, {"error": "Media source expired."})
                if mode == "playlist":
                    return self.serve_media_proxy(token, source, source["url"])
                if mode == "stream":
                    return self.serve_media_stream(token, source)
                if mode == "nested":
                    query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    encoded = (query.get("url") or [""])[0]
                    if not encoded:
                        return self.send_json(400, {"error": "Missing nested playlist."})
                    try:
                        target = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8")
                    except Exception:
                        return self.send_json(400, {"error": "Invalid nested playlist."})
                    return self.serve_media_proxy(token, source, target)
                if mode == "segment":
                    encoded = path[len("/api/media/" + token + "/segment/"):]
                    encoded = re.sub(r"\.[a-zA-Z0-9]{1,8}$", "", encoded)
                    if not encoded:
                        return self.send_json(400, {"error": "Missing media path."})
                    try:
                        target = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8")
                    except Exception:
                        return self.send_json(400, {"error": "Invalid media path."})
                    return self.serve_media_segment(token, source, target)
                if mode == "transcode":
                    query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    video_only = query.get("video_only") == ["1"]
                    track = (query.get("track") or [None])[0]
                    if track not in (None, "video", "audio"):
                        return self.send_json(400, {"error": "Unsupported media track."})
                    if video_only and track:
                        return self.send_json(400, {"error": "Video-only mode cannot select a separate track."})
                    try:
                        height = int((query.get("h") or ["0"])[0])
                    except ValueError:
                        height = 0
                    return self.serve_media_transcode(token, source, video_only, track, height)

        if path == "/api/embedframe":
            self.framable_response = True
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            raw_url = (query.get("url") or [""])[0].strip()
            if not raw_url:
                return self.send_json(400, {"error": "Missing embed URL."})
            try:
                target = base64.urlsafe_b64decode(raw_url + "=" * (-len(raw_url) % 4)).decode("utf-8")
            except Exception:
                target = raw_url
            target = target.strip()
            parsed = urlparse(target)
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in ("http", "https") or not host:
                return self.send_json(400, {"error": "Invalid embed URL."})
            if not host_allowed_for_embed(host):
                return self.send_json(403, {"error": "Embed host not allowed."})
            self.embed_frame_origin = f"{parsed.scheme}://{parsed.netloc}"
            remember_last_embed_origin(target)
            html_text, final_url = fetch_embed_frame(target)
            html_text = strip_embed_ad_loaders(html_text)
            html_text = self.rewrite_nested_embed_iframes(html_text, final_url)
            injected = inject_embed_ad_block(html_text, final_url)
            body = injected.encode("utf-8", errors="replace")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.write_response(body)
            return

        if path == "/api/embedproxy":
            # Same-origin relay for embed pages: the injected <base href> makes
            # the player's relative fetch()/XHR resolve against the embed host,
            # which sends no CORS headers. The ad-killer JS rewrites those calls
            # here; this route fetches the URL server-side and streams it back.
            # Only allowlisted embed hosts are relayed, so this is not an open
            # proxy.
            self.framable_response = True
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            raw_url = (query.get("url") or [""])[0].strip()
            if not raw_url:
                return self.send_json(400, {"error": "Missing proxy URL."})
            try:
                raw_url = base64.urlsafe_b64decode(raw_url + "=" * (-len(raw_url) % 4)).decode("utf-8")
            except Exception:
                pass
            raw_url = raw_url.strip()
            parsed = urlparse(raw_url)
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in ("http", "https") or not host:
                return self.send_json(400, {"error": "Invalid proxy URL."})
            if not host_allowed_for_embed(host):
                return self.send_json(403, {"error": "Proxy host not allowed."})
            length_header = self.headers.get("Content-Length")
            post_data = None
            if self.command == "POST" and length_header:
                try:
                    post_data = self.rfile.read(int(length_header))
                except (ValueError, OSError):
                    post_data = None
            command = [
                "curl", "-k", "-L", "-sS", "--max-time", "12", "-o", "-",
                "-w", "\nOVARA_STATUS:%{http_code}\nOVARA_CTYPE:%{content_type}",
                "-X", self.command,
                "-H", "User-Agent: " + DEFAULT_USER_AGENT,
                "-H", "Accept: */*",
                "-H", "Referer: " + f"{parsed.scheme}://{parsed.netloc}/",
                "-H", "X-Requested-With: XMLHttpRequest",
            ]
            if post_data is not None:
                command += ["--data-binary", "@-"]
            command.append(raw_url)
            try:
                process = subprocess.run(
                    command, input=post_data, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, check=False, timeout=15,
                )
            except subprocess.TimeoutExpired:
                return self.send_json(504, {"error": "Embed host timed out."})
            marker = b"\nOVARA_STATUS:"
            if marker not in process.stdout:
                return self.send_json(502, {"error": "Embed host unreachable."})
            payload, metadata = process.stdout.rsplit(marker, 1)
            meta_lines = metadata.decode("utf-8", errors="replace").splitlines()
            try:
                status = int(meta_lines[0].strip())
            except (IndexError, ValueError):
                status = 502
            ctype = meta_lines[1].strip().split(":", 1)[1] if len(meta_lines) > 1 else "application/json"
            if not ctype:
                ctype = "application/json"
            body = payload
            # vs_src.php answers {"src": "https://<pool-host>/embed/...?vs=..."}.
            # The player iframe then navigates DIRECT to that host, where its
            # own disable-devtool.js kills the frame in automated/slow browsers.
            # Remember the pool host so /api/embedframe can proxy it, and hand
            # the page a proxied src instead — the player then loads with the
            # ad-killer injected and the devtool killer neutered.
            if "vidsrc.sh" in raw_url and "/vs_src.php" in raw_url and "json" in ctype.lower():
                try:
                    vs_json = json.loads(payload.decode("utf-8", errors="replace"))
                    src_url = vs_json.get("src") if isinstance(vs_json, dict) else None
                    if isinstance(src_url, str) and src_url.startswith("http"):
                        remember_dynamic_embed_host(src_url)
                        host_header = (self.headers.get("Host") or "").strip()
                        scheme = "https" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else "http"
                        if host_header:
                            vs_json["src"] = (
                                f"{scheme}://{host_header}/api/embedframe?url="
                                + quote(src_url, safe="")
                            )
                            body = json.dumps(vs_json).encode()
                except (ValueError, AttributeError):
                    pass
            self.send_response(status if status else 502)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.write_response(body)
            return

        if path == "/api/catalog/facets":
            view = (catalog_query.get("view") or catalog_query.get("type") or ["live"])[0]
            user = self.current_user()
            is_admin = bool(user and user["role"] == "admin")
            with connect_db() as db:
                facets = catalog_facets(db, view, admin=is_admin)
            return self.send_json(200, {"view": view, **facets})
        if path in ("/api/recommendations/movies", "/api/recommendations/series"):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            title = (query.get("q") or query.get("title") or [""])[0].strip()
            try:
                limit = int((query.get("limit") or ["12"])[0])
                page = int((query.get("page") or ["1"])[0])
                if limit < 1 or page < 1:
                    raise ValueError
            except ValueError:
                return self.send_json(400, {"error": "Page and limit must be positive integers."})
            genre = (query.get("genre") or [""])[0].strip()
            kind = "series" if path.endswith("/series") else "movie"
            if not title:
                page_size = max(4, min(limit, 40))
                return self.send_json(200, cached_vod_recommendations(kind, page_size, page, genre))
            with closing(connect_db()) as db:
                _total, local_rows = fetch_catalog_page(
                    db, content_type=kind, query=title, limit=limit, category=genre, curated=True,
                )
            items = [catalog_item_from_row(row, False) | {
                "content_id": row["id"], "year": row["release_year"],
                "vote_average": row["tmdb_rating"], "search_query": row["title"],
            } for row in local_rows]
            return self.send_json(200, {"source": "catalog", "items": items, "rows": []})
        if path == "/api/catalog":
            user = self.current_user()
            view = (catalog_query.get("view") or catalog_query.get("type") or ["live"])[0]
            try:
                offset = int((catalog_query.get("offset") or ["0"])[0])
                limit = int((catalog_query.get("limit") or ["30"])[0])
                if offset < 0 or limit < 1:
                    raise ValueError
            except ValueError:
                return self.send_json(400, {"error": "Offset must be non-negative and limit must be a positive integer."})
            search = (catalog_query.get("q") or catalog_query.get("search") or [""])[0].strip()
            country = normalize_country((catalog_query.get("country") or [""])[0].strip())
            category = (catalog_query.get("category") or [""])[0].strip()
            sort = (catalog_query.get("sort") or [""])[0].strip()
            prefer_country = normalize_country((catalog_query.get("prefer_country") or [""])[0].strip())
            content_type, radio_only, live_tv_only = catalog_view_filters(view)
            is_admin = bool(user and user["role"] == "admin")
            active = is_admin
            if not active and user:
                with connect_db() as db:
                    subscription = db.execute(
                        "SELECT expires_at, status FROM subscriptions WHERE user_id = ? ORDER BY expires_at DESC LIMIT 1",
                        (user["id"],),
                    ).fetchone()
                    active = bool(
                        subscription and subscription["status"] == "active" and subscription["expires_at"] > now_iso()
                    )
            with connect_db() as db:
                page_info = {}
                total, rows = fetch_catalog_page(
                    db,
                    content_type=content_type,
                    offset=offset,
                    limit=limit,
                    query=search,
                    country=country,
                    category=category,
                    prefer_country=prefer_country or country,
                    admin=is_admin and content_type not in ("movie", "series"),
                    radio_only=radio_only,
                    live_tv_only=live_tv_only,
                    sort=sort,
                    curated=content_type in ("movie", "series"),
                    page_info=page_info,
                )
                items = [catalog_item_from_row(row, active) for row in rows]
                leak = 0
                if live_tv_only:
                    for row in rows:
                        rid = str(row["id"] or "")
                        cat = str(row["category"] or "")
                        if rid.startswith("radio-") or cat.casefold().startswith("radio") or "radio" in cat.casefold():
                            leak += 1
                _agent_debug_log(
                    "app.py:GET /api/catalog",
                    "catalog page",
                    {
                        "view": view,
                        "q": search,
                        "country": country,
                        "prefer_country": prefer_country,
                        "total": total,
                        "returned": len(items),
                        "live_tv_only": live_tv_only,
                        "radio_only": radio_only,
                        "radio_leak_in_live": leak,
                        "sample_titles": [dict(row)["title"] for row in rows[:3]],
                    },
                    "B",
                )
            return self.send_json(200, {
                "items": items, "total": page_info.get("total_items", total),
                "pagination_slots": page_info.get("pagination_slots", total),
                "offset": offset, "limit": limit,
            })
        if path == "/api/i18n":
            lang = (catalog_query.get("lang") or [self.headers.get("Accept-Language") or "en"])[0]
            return self.send_json(200, ui_i18n.pack(lang))
        if path == "/api/metadata/tvmaze":
            try:
                offset = int((catalog_query.get("offset") or ["0"])[0])
                if offset < 0 or offset > 9223372036854775807:
                    raise ValueError
            except ValueError:
                return self.send_json(400, {"error": "Offset must be a non-negative integer."})
            with connect_db() as db:
                total = db.execute("SELECT COUNT(*) FROM tvmaze_metadata").fetchone()[0]
                rows = db.execute(
                    "SELECT * FROM tvmaze_metadata ORDER BY tvmaze_id LIMIT 100 OFFSET ?", (offset,)
                ).fetchall()
            return self.send_json(200, {
                "source": "TVmaze", "source_url": "https://www.tvmaze.com/",
                "license": "CC BY-SA 4.0", "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                "total": total, "offset": offset, "limit": 100,
                "items": [{**dict(row), "genres": json.loads(row["genres_json"])} for row in rows],
            })
        if path == "/api/pricing":
            country = (catalog_query.get("country") or [detect_client_country(self) or "US"])[0]
            return self.send_json(200, pricing.plan_prices(country))
        if path in ("/api/pricing/all", "/api/pricing/countries"):
            return self.send_json(200, {"plans": pricing.all_country_prices()})
        if path == "/api/admin/content":
            user = self.require_user("admin")
            if not user:
                return
            query = (catalog_query.get("q") or [""])[0].strip()[:160]
            where = "WHERE title LIKE ? OR country LIKE ? OR content_type LIKE ?" if query else ""
            params = [f"%{query}%"] * 3 if query else []
            with closing(connect_db()) as db:
                total = db.execute(f"SELECT COUNT(*) FROM content {where}", params).fetchone()[0]
                rows = db.execute(
                    f"SELECT * FROM content {where} ORDER BY title COLLATE NOCASE LIMIT 50", params
                ).fetchall()
            return self.send_json(200, {
                "items": [catalog_item_from_row(row, True) for row in rows], "total": total,
            })
        if path.startswith("/api/content/") and path.endswith("/about"):
            user = self.require_user()
            if not user:
                return
            content_id = unquote(path[len("/api/content/"): -len("/about")]).strip("/")
            with closing(connect_db()) as db:
                row = db.execute(
                    """SELECT id, title, description, content_type, release_year, metadata_source, metadata_status
                       FROM content WHERE id = ? AND enabled = 1""",
                    (content_id,),
                ).fetchone()
                imdb_id = verified_imdb_id(db, row) if row else ""
            if not row or row["content_type"] not in ("movie", "series"):
                return self.send_json(404, {"error": "Title not found."})
            if not imdb_id:
                return self.send_json(200, {"imdb": None, "plot": str(row["description"] or "")[:800]})
            try:
                info = omdb_browse.about_imdb_id(imdb_id, row["content_type"])
            except (OSError, ValueError, TypeError) as error:
                self.log_error("IMDb metadata lookup failed (%s)", type(error).__name__)
                info = vod_catalog.about(imdb_id, row["content_type"])
                if not info:
                    return self.send_json(502, {"error": "IMDb metadata is temporarily unavailable."})
            plot = info.get("plot") or str(row["description"] or "")
            return self.send_json(200, {
                "imdb": info.get("imdb"),
                "plot": plot[:800],
            })
        if path.startswith("/api/content/") and path.endswith("/episodes"):
            user = self.require_user()
            if not user:
                return
            content_id = unquote(path[len("/api/content/"): -len("/episodes")]).strip("/")
            with closing(connect_db()) as db:
                row = db.execute(
                    """SELECT id, title, servers_json, content_type, genres_json,
                              metadata_source, metadata_status, tmdb_id
                       FROM content WHERE id = ? AND enabled = 1""",
                    (content_id,),
                ).fetchone()
            if not row or row["content_type"] != "series":
                return self.send_json(404, {"error": "Series not found."})
            try:
                saved = json.loads(row["servers_json"] or "[]")
            except json.JSONDecodeError:
                saved = []
            show_id = ""
            for server in saved:
                if (isinstance(server, dict) and str(server.get("provider") or "").lower() == "tvmaze"
                        and row["id"] == "vod-tvmaze-" + str(server.get("ref") or "")):
                    show_id = str(server.get("ref") or "")
                    break
            if not show_id:
                imdb_id = ""
                if row["id"].startswith("vod-imdb-"):
                    imdb_id = row["id"][len("vod-imdb-"):]
                if imdb_id:
                    episodes = vod_catalog.episodes(imdb_id)
                else:
                    seasons = {}
                    for server in saved:
                        if not isinstance(server, dict):
                            continue
                        try:
                            s = int(server["se"])
                            e = int(server["ep"])
                        except (KeyError, TypeError, ValueError):
                            continue
                        if s < 1 or e < 1:
                            continue
                        entry = {"season": s, "episode": e, "title": f"S{s:02d}E{e:02d}"}
                        if entry not in seasons.setdefault(s, []):
                            seasons[s].append(entry)
                    flat = [ep for eps in seasons.values() for ep in eps]
                    episodes = sorted(flat, key=lambda episode: (episode["season"], episode["episode"]))
            else:
                try:
                    episodes = fetch_tvmaze_episodes(show_id)
                except ValueError as error:
                    return self.send_json(502, {"error": str(error)})
            tags = catalog_metadata.verified_genre_tags(dict(row))
            episodes = [{**episode, "tags": tags} for episode in episodes]
            return self.send_json(200, {"episodes": episodes})
        if path.startswith("/api/content/") and not path.endswith("/play"):
            user = self.current_user()
            content_id = unquote(path[len("/api/content/"):]).strip("/")
            if not content_id:
                return self.send_json(400, {"error": "Content ID is required."})
            is_admin = bool(user and user["role"] == "admin")
            active = is_admin
            if not active and user:
                with connect_db() as db:
                    subscription = db.execute(
                        "SELECT expires_at, status FROM subscriptions WHERE user_id = ? ORDER BY expires_at DESC LIMIT 1",
                        (user["id"],),
                    ).fetchone()
                    active = bool(
                        subscription and subscription["status"] == "active" and subscription["expires_at"] > now_iso()
                    )
            with connect_db() as db:
                row = db.execute("SELECT * FROM content WHERE id = ?", (content_id,)).fetchone()
                has_playable_vod_source = bool(
                    row
                    and row["content_type"] in ("movie", "series")
                    and db.execute(
                        f"SELECT ({PLAYABLE_VOD_SOURCE_SQL}) AND ({IMDB_IDENTIFIED_VOD_SQL}) FROM content WHERE id = ?",
                        (content_id,),
                    ).fetchone()[0]
                )
            if not row or (not is_admin and not row["enabled"]):
                return self.send_json(404, {"error": "Title not found."})
            if not is_admin and row["content_type"] in ("movie", "series") and not has_playable_vod_source:
                return self.send_json(404, {"error": "Title not found."})
            return self.send_json(200, catalog_item_from_row(row, active))
        if path == "/api/bootstrap":
            user = self.current_user()
            with connect_db() as db:
                is_admin = bool(user and user["role"] == "admin")
                paginated = db.execute(
                    "SELECT COUNT(*) FROM content" + ("" if is_admin else " WHERE enabled = 1")
                ).fetchone()[0] > VOD_PAGINATION_THRESHOLD
                content_query = "SELECT * FROM content"
                content_params = []
                if not is_admin:
                    content_query += " WHERE enabled = 1"
                if paginated:
                    content_query += " WHERE 0" if is_admin else " AND 0"
                else:
                    content_query += (" WHERE " if is_admin else " AND ") + f"""(
                        content_type NOT IN ('movie', 'series')
                        OR (
                            enabled = 1 AND {PLAYABLE_VOD_SOURCE_SQL} AND {IMDB_IDENTIFIED_VOD_SQL}
                        )
                    )"""
                content = db.execute(
                    content_query + " ORDER BY content_type, country, title",
                    content_params,
                ).fetchall()
                content_counts = catalog_counts(db)
                content_counts["total"] = (
                    content_counts.get("live", 0)
                    + content_counts.get("movie", 0)
                    + content_counts.get("series", 0)
                    + content_counts.get("radio", 0)
                )
                active = False
                if is_admin:
                    active = True
                elif user:
                    subscription = db.execute(
                        "SELECT expires_at, status FROM subscriptions WHERE user_id = ? ORDER BY expires_at DESC LIMIT 1",
                        (user["id"],),
                    ).fetchone()
                    active = bool(subscription and subscription["status"] == "active" and subscription["expires_at"] > now_iso())
                catalog = []
                for row in content:
                    catalog.append(catalog_item_from_row(row, active))
                catalog_mode = "paginated" if paginated else "inline"
            with connect_db() as db:
                deploy_sync = {
                    "auto_on_deploy": AUTO_SYNC_ON_DEPLOY,
                    "running": sync_state_get(db, "deploy_sync_running", "0") == "1",
                    "last_at": sync_state_get(db, "deploy_sync_last_at", ""),
                    "manifest_path": DEPLOY_MANIFEST_PATH,
                    "manifest_sources": [source[1] for source in deploy_manifest_sources()],
                }
                summary_raw = sync_state_get(db, "deploy_sync_last_summary", "")
                if summary_raw:
                    try:
                        deploy_sync["last_summary"] = json.loads(summary_raw)
                    except json.JSONDecodeError:
                        deploy_sync["last_summary"] = None
            local_country = detect_client_country(self)
            _agent_debug_log(
                "app.py:GET /api/bootstrap",
                "bootstrap",
                {
                    "local_country": local_country,
                    "catalog_mode": catalog_mode,
                    "content_counts": content_counts,
                    "cf_country": str(self.headers.get("CF-IPCountry") or ""),
                },
                "E",
            )
            remaining = None
            pairing = ""
            devices = []
            if user:
                with connect_db() as db:
                    sub = db.execute(
                        "SELECT * FROM subscriptions WHERE user_id = ? ORDER BY expires_at DESC LIMIT 1",
                        (user["id"],),
                    ).fetchone()
                    remaining = subscription_remaining(sub)
                    pairing = remaining.get("pairing_code") or ""
                    devices = [dict(row) for row in db.execute(
                        "SELECT id, label, ip, last_seen FROM devices WHERE user_id = ? ORDER BY last_seen DESC",
                        (user["id"],),
                    )]
                    if remaining.get("expired"):
                        active = user.get("role") == "admin"
            accept_lang = str(self.headers.get("Accept-Language") or "en").split(",")[0]
            return self.send_json(200, {
                "user": user,
                "has_access": active,
                "content": catalog,
                "content_counts": content_counts,
                "catalog_mode": catalog_mode,
                "plans": PLANS,
                "payment_rails": enabled_payment_rails(),
                "pricing": pricing.plan_prices(local_country or "US"),
                "i18n": ui_i18n.pack(accept_lang),
                "languages": ui_i18n.languages(),
                "subscription": remaining,
                "pairing_code": pairing,
                "devices": devices,
                "demo": DEMO_MODE,
                "deploy_sync": deploy_sync,
                "catalog_sources": catalog_sources.catalog_source_summary(),
                "local_country": local_country,
                "support_email": SUPPORT_EMAIL,
            })
        if path.startswith("/api/content/") and path.endswith("/play"):
            user = self.require_user()
            if not user:
                return
            content_id = unquote(path[len("/api/content/"): -len("/play")]).strip("/")
            if not content_id:
                return self.send_json(400, {"error": "Content ID is required."})
            if content_id.startswith("omdb-"):
                try:
                    meta = omdb_browse.detail(content_id[len("omdb-"):])
                    resolved = streams_for_title(meta["title"], meta.get("year") or "")
                    playable = resolve_saved_playback_servers(resolved)
                except Exception as error:
                    return self.send_json(502, {"error": str(error)})
                if not playable:
                    return self.send_json(502, {"error": "No playable stream was found for this title yet."})
                return self.send_json(200, {"servers": renumber_playback_servers(playable)})
            play_qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                play_se = int((play_qs.get("se") or ["1"])[0])
                play_ep = int((play_qs.get("ep") or ["1"])[0])
                if play_se < 1 or play_ep < 1:
                    raise ValueError
            except ValueError:
                return self.send_json(400, {"error": "Season and episode must be positive integers."})
            with closing(connect_db()) as db:
                play_sql = "SELECT title, servers_json, content_type, tmdb_id FROM content WHERE id = ? AND enabled = 1"
                if user["role"] != "admin":
                    play_sql += f""" AND (
                        content_type NOT IN ('movie', 'series')
                        OR (({PLAYABLE_VOD_SOURCE_SQL}) AND ({IMDB_IDENTIFIED_VOD_SQL}))
                    )"""
                row = db.execute(play_sql, (content_id,)).fetchone()
                if user["role"] != "admin":
                    subscription = db.execute(
                        "SELECT expires_at, status FROM subscriptions WHERE user_id = ? ORDER BY expires_at DESC LIMIT 1",
                        (user["id"],),
                    ).fetchone()
                    if not subscription or subscription["status"] != "active" or subscription["expires_at"] <= now_iso():
                        return self.send_json(403, {"error": "An active plan is required to play this channel."})
            if not row:
                return self.send_json(404, {"error": "Title not found."})
            try:
                saved_servers = json.loads(row["servers_json"] or "[]")
            except (TypeError, json.JSONDecodeError):
                return self.send_json(502, {"error": "The saved stream data is invalid."})
            if row["content_type"] == "series":
                episode_servers = []
                provider_servers = []
                for server in saved_servers:
                    if not isinstance(server, dict):
                        continue
                    if str(server.get("provider") or "").lower() == "embed" and server.get("ref"):
                        stamped = dict(server)
                        stamped["se"] = play_se
                        stamped["ep"] = play_ep
                        stamped["url"] = vod_catalog.embed_url(
                            str(server.get("host") or ""), str(server["ref"]), "series", play_se, play_ep
                        )
                        episode_servers.append(stamped)
                        provider_servers.append(stamped)
                        continue
                    try:
                        matches = int(server.get("se", 0)) == play_se and int(server.get("ep", 0)) == play_ep
                    except (TypeError, ValueError):
                        matches = False
                    if matches:
                        episode_servers.append(server)
                    if matches or (server.get("provider") == "moviebox" and server.get("ref")
                                   and not server.get("se") and not server.get("ep")):
                        provider_servers.append(server)
            else:
                episode_servers = saved_servers
                provider_servers = saved_servers
            servers = resolve_saved_playback_servers(episode_servers)
            if row["content_type"] in ("movie", "series"):
                # Bandwidth policy: embed-only playback. The vidsrc direct HLS
                # server would funnel every viewer's bytes through this host
                # (proxy or transcode); embed iframes stream straight from the
                # provider with the ad-killer neutralizing overlays, so the
                # host only serves the tiny HTML shell. Direct/transcode
                # servers stay available for live channels only.
                pass
            if servers:
                return self.send_json(200, {"servers": renumber_playback_servers(servers)})
            if content_is_live_stream(content_id, row["content_type"]):
                direct = []
                for index, server in enumerate(saved_servers or [], start=1):
                    if not isinstance(server, dict):
                        continue
                    source_url = server_playback_url(server)
                    if not source_url:
                        continue
                    if is_youtube_page_url(source_url):
                        # YouTube pages are HTML with SAMEORIGIN framing, so they
                        # only work as an embed frame, never through the proxy.
                        direct.append({
                            "name": f"Server {index}",
                            "url": youtube_embed_url(source_url),
                            "embed": True,
                        })
                        continue
                    try:
                        direct.append(
                            register_playback_server(f"Server {index}", source_url, server_playback_headers(server))
                        )
                    except (ValueError, TypeError):
                        continue
                if direct:
                    return self.send_json(200, {"servers": renumber_playback_servers(direct)})
                return self.send_json(
                    502,
                    {"error": "No direct stream URL is available for this station. Sync sources or try another server."},
                )
            errors = []
            collected = []
            seen_playback = set()

            def absorb(resolved_rows):
                for playable in resolve_saved_playback_servers(resolved_rows):
                    key = (
                        playable.get("directUrl")
                        or playable.get("proxyUrl")
                        or playable.get("dashUrl")
                        or playable.get("url")
                    )
                    if key and key in seen_playback:
                        continue
                    if key:
                        seen_playback.add(key)
                    collected.append(playable)

            for server in provider_servers:
                if not isinstance(server, dict):
                    continue
                try:
                    provider = str(server.get("provider") or "").lower()
                    if provider == "moviebox" and server.get("ref"):
                        resolved, detail_path = providers.resolve(
                            server["ref"],
                            play_se,
                            play_ep,
                            api_base=server.get("api_base"),
                            detail=server.get("detail"),
                            host=server.get("host"),
                            title=row["title"],
                            strict_episode=row["content_type"] == "series",
                        )
                        if detail_path and not server.get("detail"):
                            with closing(connect_db()) as db:
                                for entry in saved_servers:
                                    if (
                                        isinstance(entry, dict)
                                        and entry.get("provider") == "moviebox"
                                        and str(entry.get("ref")) == str(server["ref"])
                                    ):
                                        entry["detail"] = detail_path
                                db.execute(
                                    "UPDATE content SET servers_json = ? WHERE id = ?",
                                    (json.dumps(saved_servers), content_id),
                                )
                                db.commit()
                    else:
                        play_server = dict(server)
                        play_server["se"] = play_se
                        play_server["ep"] = play_ep
                        resolved = providers.resolve_catalog_server(play_server, row["title"])
                    absorb(resolved)
                except Exception as error:
                    errors.append(str(error))
                    continue
            if row["content_type"] == "movie":
                try:
                    absorb(streams_for_title(row["title"]))
                except Exception:
                    pass
            if collected:
                return self.send_json(200, {"servers": renumber_playback_servers(collected[:16])})
            if errors:
                return self.send_json(502, {"error": errors[-1]})
            if row["content_type"] == "series":
                return self.send_json(502, {"error": "No playable source is available for this episode."})
            try:
                servers = resolve_drama_channel(content_id)
                return self.send_json(200, {"servers": servers})
            except (ValueError, urllib.error.URLError) as error:
                return self.send_json(502, {"error": str(error)})
        if path == "/api/account":
            user = self.require_user()
            if not user:
                return
            with connect_db() as db:
                referral_code = referral_code_for_user(db, user["id"]) if user["role"] == "subscriber" else ""
                subscription = db.execute(
                    "SELECT * FROM subscriptions WHERE user_id = ? ORDER BY expires_at DESC LIMIT 1", (user["id"],)
                ).fetchone()
                invoices = db.execute(
                    "SELECT invoice_code, plan_key, amount_cents, created_at, email_status FROM invoices WHERE user_id = ? ORDER BY id DESC",
                    (user["id"],),
                ).fetchall()
                payments = db.execute(
                    """SELECT plan_key, amount, currency, status, created_at
                       FROM payment_orders WHERE user_id = ? ORDER BY created_at DESC LIMIT 10""",
                    (user["id"],),
                ).fetchall()
            remaining = subscription_remaining(subscription)
            devices = []
            with connect_db() as db:
                devices = [dict(row) for row in db.execute(
                    "SELECT id, label, ip, last_seen FROM devices WHERE user_id = ? ORDER BY last_seen DESC",
                    (user["id"],),
                )]
            return self.send_json(200, {
                "subscription": dict(subscription) if subscription else None,
                "remaining": remaining,
                "pairing_code": remaining.get("pairing_code") or "",
                "seats": remaining.get("seats") or 4,
                "devices": devices,
                "invoices": [dict(row) for row in invoices],
                "payments": [dict(row) for row in payments],
                "referral_code": referral_code,
            })
        if path == "/api/admin/subscribers":
            if not self.require_user("admin"):
                return
            with connect_db() as db:
                rows = db.execute(
                    """SELECT u.email, u.created_at AS joined_at, s.plan_key, s.started_at,
                              s.expires_at, s.status
                       FROM users u LEFT JOIN subscriptions s ON s.id = (
                           SELECT id FROM subscriptions WHERE user_id = u.id ORDER BY expires_at DESC LIMIT 1
                       ) WHERE u.role = 'subscriber' ORDER BY u.created_at DESC"""
                ).fetchall()
            return self.send_json(200, {"subscribers": [dict(row) for row in rows]})
        if path == "/api/admin/audit":
            if not self.require_user("admin"):
                return
            with connect_db() as db:
                rows = db.execute(
                    """SELECT a.action, a.detail, a.created_at, c.title, u.email AS admin_email
                       FROM audit_log a JOIN content c ON c.id = a.content_id
                       JOIN users u ON u.id = a.admin_user_id ORDER BY a.id DESC LIMIT 25"""
                ).fetchall()
            return self.send_json(200, {"events": [dict(row) for row in rows]})
        if path == "/api/admin/catalog/status":
            if not self.require_user("admin"):
                return
            with connect_db() as db:
                count = db.execute("SELECT COUNT(*) FROM content WHERE enabled = 1").fetchone()[0]
                type_counts = {
                    row["content_type"]: row["count"]
                    for row in db.execute(
                        "SELECT content_type, COUNT(*) AS count FROM content WHERE enabled = 1 GROUP BY content_type"
                    )
                }
                studio_content_counts = {
                    "movie": type_counts.get("movie", 0),
                    "series": type_counts.get("series", 0),
                    "live": section_catalog_count(db, "live"),
                    "radio": section_catalog_count(db, "radio"),
                }
            with connect_db() as db:
                summary_raw = sync_state_get(db, "deploy_sync_last_summary", "")
                deploy_sync = {
                    "auto_on_deploy": AUTO_SYNC_ON_DEPLOY,
                    "running": sync_state_get(db, "deploy_sync_running", "0") == "1",
                    "last_at": sync_state_get(db, "deploy_sync_last_at", ""),
                    "manifest_path": DEPLOY_MANIFEST_PATH,
                    "manifest_url": os.environ.get("OVARA_MOVIES_SERIES_MANIFEST_URL", ""),
                    "manifest_sources": [source[1] for source in deploy_manifest_sources()],
                }
                if summary_raw:
                    try:
                        deploy_sync["last_summary"] = json.loads(summary_raw)
                    except json.JSONDecodeError:
                        deploy_sync["last_summary"] = None
            return self.send_json(200, {
                "configured": bool(FGCODE_API_URL),
                "code": FGCODE_CODE,
                "source_url": "https://fgcode.org/" + FGCODE_CODE,
                "drama_live_configured": DRAMA_MODE,
                "drama_live_url": DRAMA_LIVE_URL,
                "drama_redirect_url": DRAMA_REDIRECT_URL,
                "api_url_configured": bool(FGCODE_API_URL),
                "api_key_configured": bool(FGCODE_API_KEY),
                "host_allowlist": sorted(ALLOWED_EMBED_HOSTS),
                "catalog_count": count,
                "content_counts": studio_content_counts,
                "deploy_sync": deploy_sync,
                "moviebox_configured": MOVIEBOX_SYNC,
                "moviebox_api_count": len(providers.api_bases()),
                "moviebox_hosts": os.environ.get(
                    "OVARA_MOVIEBOX_HOSTS",
                    "moviebox.ph,123moviesfree.club",
                ).strip(),
            })
        if path == "/api/admin/catalog/radio-status":
            user = self.require_user("admin")
            if not user:
                return
            with connect_db() as db:
                summary_raw = sync_state_get(db, "radio_sync_last_summary", "")
                summary = None
                if summary_raw:
                    try:
                        summary = json.loads(summary_raw)
                    except json.JSONDecodeError:
                        summary = {"raw": summary_raw}
                return self.send_json(200, {
                    "running": sync_state_get(db, "radio_sync_running", "0") == "1",
                    "last_at": sync_state_get(db, "radio_sync_last_at", ""),
                    "last_error": sync_state_get(db, "radio_sync_last_error", ""),
                    "last_summary": summary,
                    "radio_count": section_catalog_count(db, "radio"),
                })
        if path == "/api/admin/catalog/radio-sync":
            return self.send_json(405, {
                "error": "Use POST to start radio sync.",
                "post": "/api/admin/catalog/radio-sync",
                "status": "/api/admin/catalog/radio-status",
            })
        if path == "/api/admin/catalog/live-health":
            user = self.require_user("admin")
            if not user:
                return
            with connect_db() as db:
                counts = {
                    row["status"]: row["count"]
                    for row in db.execute(
                        "SELECT status, COUNT(*) AS count FROM live_probe GROUP BY status"
                    )
                }
                probed = sum(counts.values())
                live_total = db.execute(
                    "SELECT COUNT(*) FROM content WHERE content_type = 'live' AND enabled = 1"
                ).fetchone()[0]
                unprobed = db.execute(
                    """SELECT COUNT(*) FROM content c
                       WHERE c.content_type = 'live' AND c.enabled = 1
                         AND NOT EXISTS (SELECT 1 FROM live_probe p WHERE p.id = c.id)"""
                ).fetchone()[0]
                return self.send_json(200, {
                    "probed": probed,
                    "ok": counts.get("ok", 0),
                    "bad": counts.get("bad", 0),
                    "nourl": counts.get("nourl", 0),
                    "live_enabled": live_total,
                    "unprobed": unprobed,
                    "last_sweep_at": sync_state_get(db, "live_probe_last_at", ""),
                    "last_sweep": sync_state_get(db, "live_probe_last_summary", ""),
                    "alive_ratio": round(counts.get("ok", 0) / probed, 4) if probed else None,
                })
        if path == "/api/admin/catalog/live-prune":
            return self.send_json(405, {
                "error": "Use POST to disable dead live channels.",
                "post": "/api/admin/catalog/live-prune",
                "status": "/api/admin/catalog/live-health",
            })
        if path == "/api/admin/catalog/live-probe":
            return self.send_json(405, {
                "error": "Use POST to probe unprobed live channels.",
                "post": "/api/admin/catalog/live-probe",
                "status": "/api/admin/catalog/live-health",
            })
        if path == "/api/admin/catalog/vod-bulk-status":
            user = self.require_user("admin")
            if not user:
                return
            with connect_db() as db:
                summary_raw = sync_state_get(db, "vod_bulk_sync_last_summary", "")
                summary = None
                if summary_raw:
                    try:
                        summary = json.loads(summary_raw)
                    except json.JSONDecodeError:
                        summary = {"raw": summary_raw}
                return self.send_json(
                    200,
                    {
                        "running": sync_state_get(db, "vod_bulk_sync_running", "0") == "1",
                        "last_at": sync_state_get(db, "vod_bulk_sync_last_at", ""),
                        "last_error": sync_state_get(db, "vod_bulk_sync_last_error", ""),
                        "last_summary": summary,
                        "targets": {
                            "movies": os.environ.get("OVARA_VOD_TARGET_MOVIES", "25000"),
                            "series": os.environ.get("OVARA_VOD_TARGET_SERIES", "25000"),
                        },
                    },
                )
        if path == "/api/admin/catalog/vod-bulk-sync":
            return self.send_json(405, {
                "error": "Use POST to start VOD bulk sync.",
                "post": "/api/admin/catalog/vod-bulk-sync",
                "status": "/api/admin/catalog/vod-bulk-status",
            })
        if path == "/api/admin/catalog/vod-catalog-status":
            user = self.require_user("admin")
            if not user:
                return
            with connect_db() as db:
                summary_raw = sync_state_get(db, "vod_catalog_sync_last_summary", "")
                summary = None
                if summary_raw:
                    try:
                        summary = json.loads(summary_raw)
                    except json.JSONDecodeError:
                        summary = {"raw": summary_raw}
                return self.send_json(200, {
                    "running": VOD_CATALOG_SYNC_LOCK.locked(),
                    "last_at": sync_state_get(db, "vod_catalog_sync_last_at", ""),
                    "last_error": sync_state_get(db, "vod_catalog_sync_last_error", ""),
                    "last_summary": summary,
                    "refresh_minutes": VOD_CATALOG_REFRESH_MINUTES,
                    "embed_hosts": list(vod_catalog.embed_hosts()),
                })
        if path == "/api/admin/catalog/vod-catalog-sync":
            return self.send_json(405, {
                "error": "Use POST to start a live catalog sync.",
                "post": "/api/admin/catalog/vod-catalog-sync",
                "status": "/api/admin/catalog/vod-catalog-status",
            })
        if path == "/api/admin/catalog/metadata-status":
            user = self.require_user("admin")
            if not user:
                return
            try:
                verified_metadata_scripts()
                configured = True
            except RuntimeError:
                configured = False
            with connect_db() as db:
                summary_raw = sync_state_get(db, "vod_metadata_sync_last_summary", "")
                try:
                    summary = json.loads(summary_raw) if summary_raw else None
                except json.JSONDecodeError:
                    summary = {"raw": summary_raw}
                return self.send_json(200, {
                    "configured": configured,
                    "running": VOD_METADATA_SYNC_LOCK.locked(),
                    "last_at": sync_state_get(db, "vod_metadata_sync_last_at", ""),
                    "last_error": sync_state_get(db, "vod_metadata_sync_last_error", ""),
                    "last_summary": summary,
                    "verified": db.execute(
                        f"SELECT COUNT(*) FROM content WHERE enabled=1 AND ({IMDB_IDENTIFIED_VOD_SQL})"
                    ).fetchone()[0],
                })
        if path == "/api/admin/catalog/metadata-sync":
            return self.send_json(405, {
                "error": "Use POST to start metadata classification.",
                "post": "/api/admin/catalog/metadata-sync",
                "status": "/api/admin/catalog/metadata-status",
            })
        if path.startswith("/api/"):
            return self.send_json(404, {"error": "API route not found.", "path": path})
        self.serve_static(path)

    def do_POST(self):
        self._response_started = False
        self._guard(self._route_post)

    def _route_post(self):
        if not self.check_origin():
            return self.send_json(403, {"error": "Origin not allowed."})
        path, _catalog_query = self._api_path_and_query(self.path)
        if path == "/api/webhooks/nowpayments":
            if not NOWPAYMENTS_IPN_SECRET:
                return self.send_json(503, {"error": "NOWPayments webhook verification is not configured."})
            try:
                raw_body = self.read_raw_body()
            except ValueError:
                return self.send_json(413, {"error": "Webhook request is too large."})
            signature = self.headers.get("x-nowpayments-sig", "")
            if not verify_nowpayments_signature(raw_body, signature, NOWPAYMENTS_IPN_SECRET):
                return self.send_json(401, {"error": "Invalid NOWPayments webhook signature."})
            try:
                event = json.loads(raw_body)
            except (UnicodeDecodeError, json.JSONDecodeError):
                return self.send_json(400, {"error": "Invalid webhook JSON."})
            if not isinstance(event, dict):
                return self.send_json(400, {"error": "Webhook body must be an object."})
            try:
                outcome = apply_nowpayments_event(event)
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
            return self.send_json(200, {"ok": True, "outcome": outcome})
        if path == "/api/webhooks/btcpay":
            if not BTCPAY_WEBHOOK_SECRET:
                return self.send_json(503, {"error": "BTCPay webhook verification is not configured."})
            try:
                raw_body = self.read_raw_body()
            except ValueError:
                return self.send_json(413, {"error": "Webhook request is too large."})
            signature = self.headers.get("BTCPay-Sig", "")
            if not verify_btcpay_signature(raw_body, signature, BTCPAY_WEBHOOK_SECRET):
                return self.send_json(401, {"error": "Invalid BTCPay webhook signature."})
            try:
                event = json.loads(raw_body)
            except (UnicodeDecodeError, json.JSONDecodeError):
                return self.send_json(400, {"error": "Invalid webhook JSON."})
            if not isinstance(event, dict):
                return self.send_json(400, {"error": "Webhook body must be an object."})
            try:
                outcome = apply_btcpay_event(event)
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
            return self.send_json(200, {"ok": True, "outcome": outcome})
        try:
            max_body_bytes = 256 * 1024 * 1024 if path == "/api/admin/catalog/import" else 65536
            data = self.read_json(max_body_bytes)
        except (ValueError, json.JSONDecodeError):
            return self.send_json(400, {"error": "Invalid request body."})
        if path == "/api/auth/password-reset/request":
            if not reset_email_configured():
                return self.send_json(503, {"error": f"Password reset email is not configured. Please contact {SUPPORT_EMAIL}."})
            email = data.get("email")
            if not isinstance(email, str) or len(email) > 254:
                return self.send_json(400, {"error": "Enter a valid email address."})
            request_password_reset(email)
            return self.send_json(200, {"ok": True, "message": "If that account exists, a reset link will be sent."})
        if path == "/api/auth/password-reset/complete":
            try:
                complete_password_reset(data.get("token"), data.get("password"))
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
            return self.send_json(200, {"ok": True})
        if path == "/api/auth/register":
            if not reset_email_configured():
                return self.send_json(503, {"error": f"Email verification is not configured. Please contact {SUPPORT_EMAIL}."})
            try:
                begin_registration(data.get("email"), data.get("password"), data.get("referral_code", ""))
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
            except RuntimeError as error:
                return self.send_json(503, {"error": str(error)})
            return self.send_json(200, {"ok": True, "message": "If this address is eligible, a verification code has been sent."})
        if path == "/api/auth/register/verify":
            try:
                user = finish_registration(data.get("email"), data.get("code"))
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
            return self.start_session(user)
        if path == "/api/auth/login":
            identity = str(data.get("identity", "")).strip().lower()
            password = str(data.get("password", ""))
            remember = data.get("remember") is True
            if len(identity) > 254 or len(password) > 1024:
                return self.send_json(401, {"error": "Email or password is incorrect."})
            now = time.time()
            with closing(connect_db(timeout=8)) as db:
                if identity == "admin":
                    row = db.execute("SELECT * FROM users WHERE username = 'admin' AND role = 'admin'").fetchone()
                else:
                    row = db.execute("SELECT * FROM users WHERE email = ? AND email NOT LIKE '%@ovara.device'", (identity,)).fetchone()
                identity_hash = hashlib.sha256((row["email"].lower() if row else identity).encode()).hexdigest()
                recent = db.execute("SELECT COUNT(*) FROM login_attempts WHERE identity_hash = ?", (identity_hash,)).fetchone()[0]
                total = db.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0]
            if recent >= 10 or total >= 1000:
                return self.send_json(429, {"error": "Too many sign-in attempts. Please try again later."})
            if not row or not verify_password(password, row["password_hash"]):
                best_effort_write(lambda: _record_login_attempt(identity_hash, now))
                return self.send_json(401, {"error": "Email or password is incorrect."})
            best_effort_write(lambda: _record_login_attempt(identity_hash, now, clear=True))
            return self.start_session(user_view(row), remember)
        if path == "/api/auth/logout":
            cookie = self.headers.get("Cookie", "")
            token = next((part.strip().split("=", 1)[1] for part in cookie.split(";") if part.strip().startswith("ovara_session=")), None)
            if token:
                SESSIONS.pop(token, None)
                token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
                with connect_db() as db:
                    db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))
            return self.send_json(200, {"ok": True}, {
                "Set-Cookie": f"ovara_session=; {self.session_cookie_suffix(0)}"
            })
        if path == "/api/payments/btcpay/checkout":
            user = self.require_user()
            if not user:
                return
            plan_key = data.get("plan")
            plan = PLANS.get(plan_key) if isinstance(plan_key, str) else None
            if not plan:
                return self.send_json(400, {"error": "Choose a valid subscription plan."})
            if not btcpay_configured() or "btcpay" not in PAYMENT_RAILS:
                return self.send_json(503, {
                    "error": "Bitcoin payments are not configured. Set the BTCPay URL, store id, API key, and webhook secret on the server."
                })
            order_id = secrets.token_urlsafe(24)
            with closing(connect_db()) as db, db:
                db.execute(
                    """INSERT INTO payment_orders
                       (id, user_id, plan_key, amount, currency, status, provider, created_at)
                       VALUES (?, ?, ?, ?, ?, 'creating', 'btcpay', ?)""",
                    (order_id, user["id"], plan_key, plan["checkout_amount"], BTCPAY_INVOICE_CURRENCY, now_iso()),
                )
            redirect_url = f"{PUBLIC_URL}/?paid=1" if PUBLIC_URL else ""
            try:
                invoice_id, checkout_link = create_btcpay_invoice(order_id, plan_key, plan, redirect_url)
            except urllib.error.HTTPError:
                with closing(connect_db()) as db, db:
                    db.execute("UPDATE payment_orders SET status = 'failed' WHERE id = ?", (order_id,))
                return self.send_json(502, {"error": "BTCPay rejected invoice creation. Check the server configuration."})
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
                with closing(connect_db()) as db, db:
                    db.execute("UPDATE payment_orders SET status = 'creation_unknown' WHERE id = ?", (order_id,))
                return self.send_json(502, {
                    "error": "BTCPay did not confirm invoice creation. Check the BTCPay dashboard before retrying."
                })
            with closing(connect_db()) as db, db:
                db.execute(
                    """UPDATE payment_orders
                       SET status = 'pending', provider_link_id = ?, checkout_url = ?
                       WHERE id = ?""",
                    (invoice_id, checkout_link, order_id),
                )
            return self.send_json(200, {"ok": True, "order_id": order_id, "checkout_url": checkout_link})
        if path == "/api/payments/nowpayments/checkout":
            user = self.require_user()
            if not user:
                return
            plan_key = data.get("plan")
            plan = PLANS.get(plan_key) if isinstance(plan_key, str) else None
            if not plan:
                return self.send_json(400, {"error": "Choose a valid subscription plan."})
            if not nowpayments_configured() or "nowpayments" not in PAYMENT_RAILS:
                return self.send_json(503, {
                    "error": "Card payments are not configured. Set the NOWPayments API key, IPN secret and payout address on the server."
                })
            order_id = secrets.token_urlsafe(24)
            amount = plan["usd_amount"]
            with closing(connect_db()) as db, db:
                db.execute(
                    """INSERT INTO payment_orders
                       (id, user_id, plan_key, amount, currency, status, provider, created_at)
                       VALUES (?, ?, ?, ?, ?, 'creating', 'nowpayments', ?)""",
                    (order_id, user["id"], plan_key, amount, NOWPAYMENTS_INVOICE_CURRENCY, now_iso()),
                )
            payload = {
                "price_amount": amount,
                "price_currency": NOWPAYMENTS_INVOICE_CURRENCY.lower(),
                "order_id": order_id,
                "order_description": f"Ovara+ {plan['label']} subscription",
                "ipn_callback_url": f"{PUBLIC_URL}/api/webhooks/nowpayments" if PUBLIC_URL else "",
                "is_fixed_rate": True,
                "is_fee_paid_by_user": True,
                "payout_address": NOWPAYMENTS_PAYOUT_ADDRESS,
                "payout_currency": NOWPAYMENTS_PAYOUT_CURRENCY,
            }
            if PUBLIC_URL:
                payload["success_url"] = f"{PUBLIC_URL}/?paid=1"
                payload["cancel_url"] = f"{PUBLIC_URL}/?cancelled=1"
            request = urllib.request.Request(
                f"{NOWPAYMENTS_API_URL}/invoice",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "x-api-key": NOWPAYMENTS_API_KEY,
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    provider_response = json.loads(response.read(65536))
            except urllib.error.HTTPError as error:
                status = "creation_unknown" if error.code >= 500 else "failed"
                with closing(connect_db()) as db, db:
                    db.execute("UPDATE payment_orders SET status = ? WHERE id = ?", (status, order_id))
                if status == "creation_unknown":
                    return self.send_json(502, {
                        "error": "NOWPayments did not confirm checkout creation. Check the NOWPayments dashboard before retrying."
                    })
                return self.send_json(502, {"error": "NOWPayments rejected checkout creation. Check the server configuration."})
            except (urllib.error.URLError, TimeoutError, OSError):
                with closing(connect_db()) as db, db:
                    db.execute("UPDATE payment_orders SET status = 'creation_unknown' WHERE id = ?", (order_id,))
                return self.send_json(502, {
                    "error": "NOWPayments did not confirm checkout creation. Check the NOWPayments dashboard before retrying."
                })
            except (json.JSONDecodeError, UnicodeDecodeError):
                with closing(connect_db()) as db, db:
                    db.execute("UPDATE payment_orders SET status = 'creation_unknown' WHERE id = ?", (order_id,))
                return self.send_json(502, {
                    "error": "NOWPayments returned an unreadable response. Check its dashboard before retrying."
                })
            invoice_id = str(provider_response.get("id") or "").strip() if isinstance(provider_response, dict) else ""
            checkout_url = str(provider_response.get("invoice_url") or "").strip() if isinstance(provider_response, dict) else ""
            checkout = valid_public_url(checkout_url, allowed_schemes=("https",))
            if not invoice_id or not checkout:
                with closing(connect_db()) as db, db:
                    db.execute("UPDATE payment_orders SET status = 'creation_unknown' WHERE id = ?", (order_id,))
                return self.send_json(502, {
                    "error": "NOWPayments returned an invalid checkout response. Check its dashboard before retrying."
                })
            with closing(connect_db()) as db, db:
                db.execute(
                    """UPDATE payment_orders
                       SET status = 'pending', provider_link_id = ?, checkout_url = ?
                       WHERE id = ?""",
                    (invoice_id, checkout, order_id),
                )
            return self.send_json(200, {"ok": True, "order_id": order_id, "checkout_url": checkout})

        if path == "/api/payments/paygate/checkout":
            user = self.require_user()
            if not user:
                return
            plan_key = data.get("plan")
            plan = PLANS.get(plan_key) if isinstance(plan_key, str) else None
            if not plan:
                return self.send_json(400, {"error": "Choose a valid subscription plan."})
            if not paygate_configured() or "paygate" not in PAYMENT_RAILS:
                return self.send_json(503, {
                    "error": "Card payments are not configured. Set the PayGate endpoint, checkout domain, payout address and callback key on the server."
                })
            order_id = secrets.token_urlsafe(24)
            with closing(connect_db()) as db, db:
                db.execute(
                    """INSERT INTO payment_orders
                       (id, user_id, plan_key, amount, currency, status, provider, created_at)
                       VALUES (?, ?, ?, ?, ?, 'creating', 'paygate', ?)""",
                    (order_id, user["id"], plan_key, plan["usd_amount"], PAYGATE_INVOICE_CURRENCY, now_iso()),
                )
            try:
                address_in, checkout = create_paygate_checkout(order_id, plan, user["email"])
            except urllib.error.HTTPError as error:
                status = "creation_unknown" if error.code >= 500 else "failed"
                with closing(connect_db()) as db, db:
                    db.execute("UPDATE payment_orders SET status = ? WHERE id = ?", (status, order_id))
                if status == "creation_unknown":
                    return self.send_json(502, {
                        "error": "PayGate did not confirm checkout creation. Check the PayGate dashboard before retrying."
                    })
                return self.send_json(502, {"error": "PayGate rejected checkout creation. Check the server configuration."})
            except (urllib.error.URLError, TimeoutError, OSError):
                with closing(connect_db()) as db, db:
                    db.execute("UPDATE payment_orders SET status = 'creation_unknown' WHERE id = ?", (order_id,))
                return self.send_json(502, {
                    "error": "PayGate did not confirm checkout creation. Check the PayGate dashboard before retrying."
                })
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
                with closing(connect_db()) as db, db:
                    db.execute("UPDATE payment_orders SET status = 'creation_unknown' WHERE id = ?", (order_id,))
                return self.send_json(502, {
                    "error": "PayGate returned an unreadable response. Check its dashboard before retrying."
                })
            with closing(connect_db()) as db, db:
                db.execute(
                    """UPDATE payment_orders
                       SET status = 'pending', provider_link_id = ?, checkout_url = ?
                       WHERE id = ?""",
                    (address_in, checkout, order_id),
                )
            return self.send_json(200, {"ok": True, "order_id": order_id, "checkout_url": checkout})

        if path == "/api/admin/content":
            user = self.require_user("admin")
            if not user:
                return
            title = str(data.get("title", "")).strip()[:200]
            content_type = str(data.get("content_type", "live")).strip().lower()
            country = normalize_country(data.get("country"))
            category = str(data.get("category") or {"live": "Live TV", "movie": "Movies", "series": "Series"}[content_type]).strip()[:60]
            raw_poster_url = str(data.get("poster_url") or "").strip()
            poster_url = valid_image_url(raw_poster_url)
            if not title or content_type not in CONTENT_TYPES:
                return self.send_json(400, {"error": "A title and valid content type are required."})
            if raw_poster_url and not poster_url:
                return self.send_json(400, {"error": "Artwork must use a public HTTP or HTTPS URL without embedded credentials."})
            content_id = "content-" + secrets.token_hex(8)
            category = str(data.get("category") or content_type.title())[:60]
            description = str(data.get("description") or "")[:1000]
            with connect_db() as db:
                db.execute(
                    """INSERT INTO content
                       (id, title, category, description, servers_json, content_type, country, poster_url, enabled)
                       VALUES (?, ?, ?, ?, '[]', ?, ?, ?, 1)""",
                    (content_id, title, category, description, content_type, country, poster_url),
                )
                db.execute(
                    "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                    (user["id"], content_id, "Created catalog entry", f"Added {content_type} entry", now_iso()),
                )
            return self.send_json(201, {"ok": True, "id": content_id})
        if path == "/api/admin/catalog/import":
            user = self.require_user("admin")
            if not user:
                return
            manifest_url = str(data.get("url") or "").strip()
            manifest_urls = data.get("urls") if isinstance(data.get("urls"), list) else []
            url_list = []
            for candidate in [manifest_url, *manifest_urls]:
                for part in str(candidate or "").replace(",", "\n").splitlines():
                    part = part.strip()
                    if part:
                        url_list.append(part)
            # Preserve order, drop duplicates.
            seen_urls = set()
            unique_urls = []
            for part in url_list:
                if part in seen_urls:
                    continue
                seen_urls.add(part)
                unique_urls.append(part)

            entries = data.get("entries")
            catalog_choice = str(data.get("catalog") or data.get("content_type") or "auto").strip().lower()
            force_content_type = catalog_choice if catalog_choice in CONTENT_TYPES else None
            try:
                totals = {"imported": 0, "updated": 0, "skipped": 0, "sources": []}
                with connect_db() as db:
                    if unique_urls:
                        for raw_url in unique_urls:
                            url = valid_public_url(raw_url)
                            if not url:
                                totals["skipped"] += 1
                                totals["sources"].append({"url": raw_url, "error": "invalid URL"})
                            continue
                            try:
                                payload = fetch_catalog_url(url)
                                result = import_manifest_payload(
                                    db,
                                    payload,
                                    user["id"],
                                    force_content_type=force_content_type,
                                )
                                totals["imported"] += result["imported"]
                                totals["updated"] += result["updated"]
                                totals["skipped"] += result["skipped"]
                                totals["movies"] = totals.get("movies", 0) + result.get("movies", 0)
                                totals["series"] = totals.get("series", 0) + result.get("series", 0)
                                totals["live"] = totals.get("live", 0) + result.get("live", 0)
                                totals["sources"].append({"url": url, "count": result["imported"] + result["updated"], **result})
                            except Exception as source_error:
                                totals["sources"].append({"url": url or raw_url, "error": str(source_error)})
                        if not any(source.get("imported") or source.get("updated") for source in totals["sources"]):
                            errors = [s.get("error") for s in totals["sources"] if s.get("error")]
                            raise ValueError(errors[0] if errors else "No catalogs could be imported from those URLs.")
                    elif entries is not None:
                        result = import_manifest_payload(
                            db,
                            entries,
                            user["id"],
                            force_content_type=force_content_type,
                        )
                        totals.update(result)
                        totals["sources"] = [{"url": "pasted-json", **result}]
                    else:
                        raise ValueError("Provide one or more catalog URLs, or paste/upload JSON.")
            except (ValueError, json.JSONDecodeError, urllib.error.URLError, TimeoutError) as error:
                return self.send_json(400, {"error": str(error) or "Manifest import failed."})
            except Exception as error:
                return self.send_json(502, {"error": "Manifest import failed: " + str(error)})
            return self.send_json(200, {"ok": True, "catalog": force_content_type or "auto", **totals})
        if path == "/api/admin/catalog/sync":
            user = self.require_user("admin")
            if not user:
                return
            try:
                with connect_db() as db:
                    result = sync_iptv_org_into_db(db, user["id"])
                return self.send_json(200, {"ok": True, **result})
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
            except Exception as error:
                return self.send_json(502, {"error": "Catalog sync failed: " + str(error)})
        if path == "/api/admin/catalog/moviebox-sync":
            user = self.require_user("admin")
            if not user:
                return
            if not MOVIEBOX_SYNC:
                return self.send_json(400, {"error": "Set OVARA_MOVIEBOX_API in .env to your Moviebox-API base URL (see docs/MOVIEBOX.md)."})
            try:
                with connect_db() as db:
                    result = sync_providers_into_db(db, user["id"])
                return self.send_json(200, {"ok": True, **result})
            except ValueError as error:
                return self.send_json(400, {"error": str(error)})
            except Exception as error:
                return self.send_json(502, {"error": "MovieBox sync failed: " + str(error)})
        if path == "/api/admin/catalog/radio-sync":
            user = self.require_user("admin")
            if not user:
                return
            with connect_db() as db:
                if sync_state_get(db, "radio_sync_running", "0") == "1":
                    return self.send_json(409, {"error": "Radio sync is already running."})
                sync_state_set(db, "radio_sync_running", "1")
                db.commit()

            def _radio_job():
                try:
                    run_radio_browser_catalog_sync()
                finally:
                    with connect_db() as db:
                        sync_state_set(db, "radio_sync_running", "0")
                        db.commit()

            threading.Thread(target=_radio_job, name="radio-browser-sync-admin", daemon=True).start()
            return self.send_json(202, {"ok": True, "status": "started"})
        if path == "/api/admin/catalog/live-prune":
            user = self.require_user("admin")
            if not user:
                return
            with connect_db() as db:
                pruned, restored = prune_dead_live_channels(db)
                db.execute(
                    "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                    (user["id"], "", "Live prune",
                     f"Disabled {pruned} dead live channels, restored {restored}", now_iso()),
                )
                db.commit()
            return self.send_json(200, {"ok": True, "pruned": pruned, "restored": restored})
        if path == "/api/admin/catalog/live-probe":
            user = self.require_user("admin")
            if not user:
                return
            if LIVE_PROBE_LOCK.locked():
                return self.send_json(409, {"error": "A live probe sweep is already running."})
            threading.Thread(target=run_live_probe_sweep, name="live-probe-admin", daemon=True).start()
            return self.send_json(202, {"ok": True, "status": "started"})
        if path == "/api/admin/catalog/vod-bulk-sync":
            user = self.require_user("admin")
            if not user:
                return
            with connect_db() as db:
                if sync_state_get(db, "vod_bulk_sync_running", "0") == "1":
                    return self.send_json(409, {"error": "VOD bulk sync is already running."})
            threading.Thread(target=run_vod_bulk_catalog_sync, name="vod-bulk-sync-admin", daemon=True).start()
            return self.send_json(202, {"ok": True, "status": "started"})
        if path == "/api/admin/catalog/vod-catalog-sync":
            user = self.require_user("admin")
            if not user:
                return
            if VOD_CATALOG_SYNC_LOCK.locked():
                return self.send_json(409, {"error": "A live catalog sync is already running."})
            threading.Thread(target=run_vod_catalog_sync, name="vod-catalog-sync-admin", daemon=True).start()
            return self.send_json(202, {"ok": True, "status": "started"})
        if path == "/api/admin/catalog/metadata-sync":
            user = self.require_user("admin")
            if not user:
                return
            try:
                paths = verified_metadata_scripts()
            except RuntimeError as error:
                return self.send_json(503, {"error": str(error)})
            if not VOD_METADATA_SYNC_LOCK.acquire(blocking=False):
                return self.send_json(409, {"error": "Metadata classification is already running."})
            with connect_db() as db:
                sync_state_set(db, "vod_metadata_sync_running", "1")
                sync_state_set(db, "vod_metadata_sync_last_error", "")
                db.commit()
            try:
                threading.Thread(
                    target=run_verified_metadata_sync,
                    args=(paths,),
                    name="vod-metadata-sync-admin",
                    daemon=True,
                ).start()
            except RuntimeError as error:
                VOD_METADATA_SYNC_LOCK.release()
                with connect_db() as db:
                    sync_state_set(db, "vod_metadata_sync_running", "0")
                    sync_state_set(db, "vod_metadata_sync_last_error", str(error))
                    db.commit()
                return self.send_json(500, {"error": "Could not start metadata classification."})
            return self.send_json(202, {"ok": True, "status": "started"})
        if path == "/api/admin/catalog/deploy-sync":
            user = self.require_user("admin")
            if not user:
                return
            with connect_db() as db:
                if sync_state_get(db, "deploy_sync_running", "0") == "1":
                    return self.send_json(409, {"error": "Deploy catalog sync is already running."})
            threading.Thread(target=run_deploy_catalog_sync, name="deploy-catalog-sync", daemon=True).start()
            return self.send_json(202, {"ok": True, "status": "started"})
        if path == "/api/hooks/deploy-sync":
            if not authorize_deploy_hook(self):
                return self.send_json(401, {"error": "Deploy hook not authorized."})
            with connect_db() as db:
                if sync_state_get(db, "deploy_sync_running", "0") == "1":
                    return self.send_json(409, {"error": "Deploy catalog sync is already running."})
            threading.Thread(target=run_deploy_catalog_sync, name="deploy-catalog-sync", daemon=True).start()
            return self.send_json(202, {"ok": True, "status": "started"})
        if path == "/api/device/claim":
            return self.send_json(410, {"error": "Please sign in with your email and password."})
        if path == "/api/device/pair":
            return self.send_json(410, {"error": "Device-code sign-in is not available yet. Use your email and password."})
        if path == "/api/demo/subscribe":
            return self.send_json(410, {"error": "Demo subscriptions are disabled. Use card or Bitcoin checkout."})
        return self.send_json(404, {"error": "API route not found."})

    def do_PUT(self):
        if not self.check_origin():
            return self.send_json(403, {"error": "Origin not allowed."})
        user = self.require_user("admin")
        if not user:
            return
        path = unquote(urlparse(self.path).path)
        if not path.startswith("/api/admin/content/"):
            return self.send_json(404, {"error": "API route not found."})
        content_id = path.rsplit("/", 1)[-1]
        try:
            data = self.read_json()
            servers = data.get("servers")
            if not isinstance(servers, list) or len(servers) > 16:
                raise ValueError("Provide up to 16 servers.")
            title = str(data.get("title", "")).strip()[:200]
            content_type = str(data.get("content_type", "live")).strip().lower()
            country = normalize_country(data.get("country"))
            raw_poster_url = str(data.get("poster_url") or "").strip()
            poster_url = valid_image_url(raw_poster_url)
            description = str(data.get("description") or "")[:1000]
            enabled = data.get("enabled") is True
            if not title or content_type not in CONTENT_TYPES:
                raise ValueError("A title and valid content type are required.")
            if raw_poster_url and not poster_url:
                raise ValueError("Artwork must use a public HTTP or HTTPS URL without embedded credentials.")
            with connect_db() as db:
                existing_row = db.execute("SELECT servers_json FROM content WHERE id = ?", (content_id,)).fetchone()
            existing_servers = json.loads(existing_row["servers_json"] or "[]") if existing_row else []
            playlist_sources = {
                server["source_url"]: server
                for server in existing_servers
                if isinstance(server, dict) and server.get("source_url")
            }
            clean_servers = []
            for server in servers:
                if not isinstance(server, dict):
                    raise ValueError("Each server must be an object.")
                name = str(server.get("name", "")).strip()[:60]
                url = str(server.get("url", "")).strip()
                if url in playlist_sources:
                    clean_servers.append(playlist_sources[url])
                    continue
                parsed = urlparse(url)
                if not name or not url or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                    raise ValueError("Each server needs a name and a valid HTTPS stream or embed link.")
                if is_direct_media_url(url):
                    clean_servers.append({"name": name, "source_url": url[:2048]})
                    continue
                if parsed.hostname.lower() not in ALLOWED_EMBED_HOSTS:
                    raise ValueError("That embed host is not allowlisted. Set OVARA_EMBED_HOSTS before adding it.")
                clean_servers.append({"name": name, "url": url[:2048]})
        except (ValueError, AttributeError, json.JSONDecodeError) as error:
            return self.send_json(400, {"error": str(error) or "Invalid server list."})
        with connect_db() as db:
            cursor = db.execute(
                """UPDATE content
                   SET title = ?, content_type = ?, country = ?, category = ?, poster_url = ?, description = ?,
                       enabled = ?, servers_json = ?
                   WHERE id = ?""",
                (title, content_type, country, category, poster_url, description, int(enabled), json.dumps(clean_servers), content_id),
            )
            if cursor.rowcount == 0:
                return self.send_json(404, {"error": "Content not found."})
            db.execute(
                "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                (user["id"], content_id, "Updated catalog entry", f"Saved metadata and {len(clean_servers)} server entries", now_iso()),
            )
        return self.send_json(200, {"ok": True, "servers": clean_servers})

    def fetch_media(self, source, target):
        headers = dict(source["headers"])
        if not target.startswith("http"):
            raise ValueError("Provider media URL is invalid.")
        parsed_target = urlparse(target)
        if not parsed_target.hostname or parsed_target.hostname.startswith(".LS"):
            raise ValueError("Provider media URL is a placeholder or invalid host.")
        command = [
            "curl", "-k", "-L", "-sS", "--max-time", "60", "-o", "-",
            "-w", "\nOVARA_STATUS:%{http_code}\nOVARA_CT:%{content_type}\nOVARA_URL:%{url_effective}",
        ]
        for key, value in headers.items():
            command.extend(["-H", f"{key}: {value}"])
        command.append(target)
        process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        marker = b"\nOVARA_STATUS:"
        if marker not in process.stdout:
            raise ValueError("Could not reach provider media: " + process.stderr.decode("utf-8", errors="replace")[:180])
        body, metadata = process.stdout.rsplit(marker, 1)
        metadata_lines = metadata.decode("utf-8", errors="replace").splitlines()
        status = int(metadata_lines[0].strip()) if metadata_lines and metadata_lines[0].strip().isdigit() else 0
        content_type = "application/octet-stream"
        if len(metadata_lines) > 1 and metadata_lines[1].strip().startswith("OVARA_CT:"):
            content_type = metadata_lines[1].strip()[9:] or content_type
        # Redirectors such as jmp2.uk 414 on long relative paths, so resolve against the final host.
        effective_url = target
        if len(metadata_lines) > 2 and metadata_lines[2].strip().startswith("OVARA_URL:"):
            effective_url = metadata_lines[2].strip()[10:].strip() or target
        if status >= 400:
            raise ValueError("Provider media returned HTTP " + str(status) + ".")
        return {"Content-Type": content_type, "X-Effective-Url": effective_url}, body

    def serve_media_proxy(self, token, source, target):
        try:
            headers, body = self.fetch_media(source, target)
        except ValueError as error:
            return self.send_json(502, {"error": str(error)})
        content_type = (headers.get("Content-Type") or "").lower()
        base_url = headers.get("X-Effective-Url") or target
        head = body.lstrip()[:16]
        if not head.startswith(b"#EXTM3U") and not head.startswith(b"#EXT-X") and "mpegurl" not in content_type:
            # Extensionless radio endpoints answer with raw audio, not a manifest.
            self.send_response(200)
            self.send_header("Content-Type", headers.get("Content-Type") or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.write_response(body)
            return
        text = body.decode("utf-8", errors="replace")
        lines = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                lines.append("")
            elif stripped.startswith("#"):
                if 'URI="' in stripped:
                    prefix, uri_rest = stripped.split('URI="', 1)
                    uri, suffix = uri_rest.split('"', 1)
                    resolved = carry_playlist_token(base_url, urljoin(base_url, uri))
                    is_playlist = resolved.lower().split("?", 1)[0].endswith(".m3u8")
                    mode = "playlist-target" if is_playlist else "segment"
                    if mode == "playlist-target":
                        encoded = base64.urlsafe_b64encode(resolved.encode("utf-8")).decode("ascii").rstrip("=")
                        media_url = "/api/media/" + token + "/nested?url=" + quote(encoded, safe="")
                    else:
                        media_url = media_segment_path(token, resolved)
                    lines.append(prefix + 'URI="' + media_url + '"' + suffix)
                else:
                    lines.append(line)
            else:
                resolved = carry_playlist_token(base_url, urljoin(base_url, stripped))
                # vidsrc.sh pool serves variant playlists without an .m3u8
                # extension (bare /plp/<hash>/<hash> paths). Classify anything
                # without a known media-segment extension as a playlist so it
                # is re-fetched and rewritten; a raw playlist served as a
                # "segment" leaves ffmpeg/hls.js with no decodable streams.
                path_lower = resolved.lower().split("?", 1)[0]
                is_playlist = path_lower.endswith((".m3u8", ".m3u")) or not path_lower.endswith(
                    (".ts", ".jpg", ".jpeg", ".png", ".gif", ".aac", ".mp4", ".m4s", ".mp3", ".webvtt", ".vtt")
                )
                if is_playlist:
                    encoded = base64.urlsafe_b64encode(resolved.encode("utf-8")).decode("ascii").rstrip("=")
                    media_url = "/api/media/" + token + "/nested?url=" + quote(encoded, safe="")
                else:
                    media_url = media_segment_path(token, resolved)
                lines.append(media_url)
        output = ("\n".join(lines) + "\n").encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.apple.mpegurl")
        self.send_header("Content-Length", str(len(output)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.write_response(output)

    def serve_media_stream(self, token, source):
        """Relay a live byte stream so plain-http stations work on an https page."""
        command = ["curl", "-k", "-L", "-sS", "--max-time", "3600", "-N", "-o", "-"]
        for key, value in (source.get("headers") or {}).items():
            command.extend(["-H", f"{key}: {value}"])
        command.append(source["url"])
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            while True:
                chunk = process.stdout.read(16384)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            process.kill()
            process.wait()

    def serve_media_segment(self, token, source, target):
        try:
            headers, body = self.fetch_media(source, target)
        except ValueError as error:
            return self.send_json(502, {"error": str(error)})
        body = strip_jpeg_prepended_bytes(target, body)
        # vidsrc.sh pool serves variant playlists without an .m3u8 extension,
        # so the master-proxy classifies them as segments. A segment that is
        # actually a playlist must be rewritten, or its relative child URLs
        # resolve against this server and ffmpeg/hls.js get empty segments.
        if body.lstrip()[:7] == b"#EXTM3U" or body.lstrip()[:7] == b"#EXT-X-":
            return self.serve_media_proxy(token, source, target)
        content_type = headers.get("Content-Type") or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.write_response(body)

    def serve_media_transcode(self, token, source, video_only=False, track=None, height=0):
        audio_only = track == "audio"
        command = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin"]
        if source.get("type") == "dash":
            headers = "".join(f"{key}: {value}\r\n" for key, value in source.get("headers", {}).items())
            if source["url"].startswith("https://"):
                command.extend(["-tls_verify", "0"])
            if headers:
                command.extend(["-headers", headers])
            command.extend(["-rw_timeout", "15000000", "-i", source["url"]])
        elif source.get("type") == "hls":
            # Prefer the local playlist proxy: it bakes the upstream JWT into
            # every rewritten child URL. ffmpeg drops the query string when it
            # resolves relative playlist children, so pointing it straight at
            # the upstream URL 401s on every variant ("Empty segment").
            # Do not pass ffmpeg options that are missing on older builds
            # (e.g. extension_picky on Ubuntu 24.04).
            upstream = str(source.get("url") or "").strip()
            headers = "".join(f"{key}: {value}\r\n" for key, value in source.get("headers", {}).items())
            command.extend([
                "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "3",
                "-rw_timeout", "15000000", "-live_start_index", "-1", "-fflags", "+nobuffer+genpts",
                "-analyzeduration", "1000000", "-probesize", "1000000",
            ])
            proxied_source = f"http://127.0.0.1:{self.server.server_port}/api/media/{token}/playlist"
            command.extend([
                "-f", "hls", "-allowed_extensions", "ALL",
                # ffmpeg 8 rejects extensionless/odd segment names by default.
                "-extension_picky", "0", "-allowed_segment_extensions", "ALL",
                "-i", proxied_source,
            ])
        else:
            headers = "".join(f"{key}: {value}\r\n" for key, value in source.get("headers", {}).items())
            if source["url"].startswith("https://"):
                command.extend(["-tls_verify", "0"])
            if headers:
                command.extend(["-headers", headers])
            command.extend(["-rw_timeout", "12000000", "-i", source["url"]])
        if audio_only:
            command.extend(["-map", "0:a:0"])
            command.extend([
                "-af", "aresample=async=1:first_pts=0,asetpts=N/SR/TB",
                "-c:a", "libvorbis", "-b:a", "96k",
            ])
        else:
            command.extend(["-map", "0:v:0?"])
            if not video_only and track is None:
                command.extend(["-map", "0:a:0"])
            target_height = height if height in (360, 480, 720, 1080) else 0
            scale = (
                f"scale=w=-2:h='min({target_height},ih)':force_original_aspect_ratio=decrease"
                if target_height
                else "scale=w='min(960,iw)':h=-2:force_original_aspect_ratio=decrease"
            )
            bitrate = {360: "600k", 480: "1000k", 720: "2200k", 1080: "4000k"}.get(target_height, "1400k")
            command.extend([
                "-vf", f"setpts=N/(25*TB),fps=25,{scale}",
                "-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8",
                "-lag-in-frames", "0", "-auto-alt-ref", "0",
                "-b:v", bitrate, "-g", "30",
            ])
            if not video_only and track is None:
                command.extend([
                    "-af", "aresample=async=1:first_pts=0,asetpts=N/SR/TB",
                    "-c:a", "libvorbis", "-b:a", "96k",
                ])
        command.extend(["-f", "webm", "-live", "1", "-cluster_time_limit", "350"])
        command.extend(["-flush_packets", "1", "pipe:1"])
        error_output = tempfile.TemporaryFile()
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=error_output, bufsize=0)
        except OSError:
            error_output.close()
            return self.send_json(503, {"error": "Live video compatibility transcoding is unavailable on this server."})

        ready, _, _ = select.select([process.stdout], [], [], 60)
        first_chunk = process.stdout.read(65536) if ready else b""
        if not first_chunk:
            if process.poll() is None:
                process.terminate()
            process.wait()
            error_output.seek(max(0, error_output.tell() - 500))
            error = error_output.read().decode("utf-8", errors="replace").strip()
            error_output.close()
            return self.send_json(502, {"error": "Live stream could not be converted to browser-compatible video." + ((" " + error[-500:]) if error else "")})

        self.send_response(200)
        self.send_header("Content-Type", "video/webm")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(first_chunk)
            self.wfile.flush()
            while True:
                chunk = process.stdout.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait()
            error_output.close()

    def start_session(self, user, remember=False):
        token = secrets.token_urlsafe(32)
        max_age = REMEMBER_SESSION_SECONDS if remember else SESSION_SECONDS
        expires_at = time.time() + max_age
        SESSIONS[token] = (user["id"], expires_at)
        if remember:
            token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

            def persist():
                with closing(connect_db(timeout=4)) as db, db:
                    db.execute(
                        "INSERT INTO auth_sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                        (token_hash, user["id"], expires_at),
                    )

            best_effort_write(persist)
        return self.send_json(200, {"user": user}, {
            "Set-Cookie": f"ovara_session={token}; {self.session_cookie_suffix(max_age)}"
        })

    def serve_static(self, path):
        if path in ("/", "/home", "/admin"):
            target = ROOT / "index.html"
        elif path in ("/index.html", "/app.js", "/config.js", "/styles.css"):
            target = ROOT / path.lstrip("/")
        elif path == "/download/ovara-plus.apk":
            target = ROOT / "android" / "ovara-plus.apk"
            if not target.is_file():
                return self.send_json(404, {"error": "APK not built yet."})
            body = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.android.package-archive")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Disposition", 'attachment; filename="ovara-plus.apk"')
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)
            return
        elif path.startswith("/assets/"):
            assets_root = (ROOT / "assets").resolve()
            target = (ROOT / path.lstrip("/")).resolve()
            if not target.is_relative_to(assets_root) or target.suffix.lower() not in (
                ".svg", ".png", ".jpg", ".jpeg", ".webp", ".ico",
                ".css", ".js", ".woff2",
            ):
                return self.send_json(404, {"error": "File not found."})
        elif path.startswith(_EMBED_ASSET_PREFIXES):
            # Proxied embed pages reference root-relative player assets
            # (/embed/iframe_player/assets/*.js, /vs_captcha/*.css) that only
            # exist on the embed host. Relay them so the player's scripts and
            # styles actually load instead of dying on a JSON 404.
            origin = last_embed_origin()
            if origin and host_allowed_for_embed(urlparse(origin).hostname or ""):
                return self.serve_embed_asset(urljoin(origin + "/", path.lstrip("/")))
            return self.send_json(404, {"error": "File not found."})
        else:
            return self.send_json(404, {"error": "File not found."})
        if not target.is_file():
            return self.send_json(404, {"error": "File not found."})
        body = target.read_bytes()
        content_type = "text/html; charset=utf-8" if target.suffix == ".html" else None
        if not content_type:
            import mimetypes
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if target.suffix in (".js", ".css", ".html"):
            self.send_header("Cache-Control", "no-store, max-age=0")
        else:
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def serve_embed_asset(self, url):
        """Fetch an embed host's static asset and stream it with its real type."""
        self.framable_response = True
        command = [
            "curl", "-k", "-L", "-sS", "--max-time", "12", "-o", "-",
            "-w", "\nOVARA_STATUS:%{http_code}\nOVARA_CTYPE:%{content_type}",
            "-H", "User-Agent: " + DEFAULT_USER_AGENT,
            "-H", "Accept: */*",
            "-H", "Referer: " + urlparse(url).scheme + "://" + urlparse(url).netloc + "/",
            url,
        ]
        try:
            process = subprocess.run(
                command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                check=False, timeout=15,
            )
        except subprocess.TimeoutExpired:
            return self.send_json(504, {"error": "Embed asset timed out."})
        marker = b"\nOVARA_STATUS:"
        if marker not in process.stdout:
            return self.send_json(502, {"error": "Embed asset unreachable."})
        body, metadata = process.stdout.rsplit(marker, 1)
        meta_lines = metadata.decode("utf-8", errors="replace").splitlines()
        try:
            status = int(meta_lines[0].strip())
        except (IndexError, ValueError):
            status = 502
        ctype = meta_lines[1].strip().split(":", 1)[1] if len(meta_lines) > 1 else ""
        if not ctype or ctype.startswith(("text/html", "application/json")):
            # The host answered with an error page; surface our own 404 so the
            # browser does not try to parse HTML as JS/CSS.
            return self.send_json(404, {"error": "Embed asset not found."})
        self.send_response(status if 200 <= status < 400 else 502)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=300")
        self.end_headers()
        self.write_response(body)


if __name__ == "__main__":
    initialize_db()
    scheduled_sources = playlist_refresh.configured_sources(os.environ.get("OVARA_SCHEDULED_PLAYLIST_URLS", ""))
    if scheduled_sources:
        threading.Thread(
            target=playlist_refresh.run_forever,
            args=(DATA_DIR, scheduled_sources, connect_db, parse_iptv_org_playlist, merge_playlist_catalog),
            name="scheduled-playlist-refresh",
            daemon=True,
        ).start()
    start_deploy_catalog_sync_background()
    start_live_catalog_sync_background()
    start_live_probe_background()
    start_moviebox_sync_background()
    start_radio_browser_sync_background()
    start_vod_bulk_sync_background()
    start_vod_catalog_sync_background()
    threading.Thread(target=_warm_omdb_shelves, name="omdb-warm", daemon=True).start()
    _warm_vod_recommendation_shelves()
    _refresh_catalog_counts_async()
    host = os.environ.get("OVARA_HOST", "0.0.0.0")
    port = int(os.environ.get("OVARA_PORT") or os.environ.get("PORT", "8768"))
    display_host = host
    if host == "0.0.0.0":
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 80))
            display_host = probe.getsockname()[0]
    print(f"Ovara+ prototype listening on {host}:{port}")
    print(f"Open on this network at http://{display_host}:{port}")
    print("Demo mode only. Do not expose this prototype to the internet.")
    server = ThreadingHTTPServer((host, port), OvaraHandler)
    # Default backlog is 5; nginx bursts past that during deploys and gets 502s.
    server.request_queue_size = 128

    # PID 1 in a container ignores SIGTERM with the default disposition, so
    # docker waits out the grace period and SIGKILLs us (exit 137). Handling it
    # lets in-flight requests finish and the process exit 0.
    def _shutdown(signum, frame):
        def stop():
            server.shutdown()
            # concurrent.futures joins its workers from an atexit hook, and a
            # catalog fetch can hold that for a minute. Let in-flight requests
            # settle, then leave without waiting for the pool.
            time.sleep(2)
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(0)

        threading.Thread(target=stop, name="shutdown", daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    server.serve_forever()
    server.server_close()
