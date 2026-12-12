import calendar
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import socket
import subprocess
import threading
import base64
import select
import tempfile
import sys
import time
import urllib.error
import urllib.request
import ssl
import ipaddress
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse, urljoin, quote
import urllib.parse


ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("OVARA_DATA_DIR", str(ROOT)))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DATABASE = DATA_DIR / "ovara.sqlite3"
SESSIONS = {}
MEDIA_SOURCES = {}
ARTWORK_CACHE = DATA_DIR / ".cache" / "artwork"
ARTWORK_CACHE.mkdir(parents=True, exist_ok=True)
SESSION_SECONDS = 8 * 60 * 60
REMEMBER_SESSION_SECONDS = 30 * 24 * 60 * 60
PLANS = {
    "monthly": {"label": "Monthly", "price_cents": 300, "months": 1},
    "six_months": {"label": "6 months", "price_cents": 1300, "months": 6},
    "yearly": {"label": "Yearly", "price_cents": 2500, "months": 12},
}
ALLOWED_EMBED_HOSTS = {
    host.strip().lower()
    for host in os.environ.get("OVARA_EMBED_HOSTS", "player.example.com").split(",")
    if host.strip()
}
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
DRAMA_AES_KEY = os.environ.get("DRAMA_AES_KEY", "43fc9b1a3f854049").strip()
DRAMA_CODE = os.environ.get("DRAMA_CODE", "202122").strip()
DRAMA_MODE = os.environ.get("DRAMA_MODE", "1") == "1"
IPTV_ORG_PLAYLIST_URL = "https://iptv-org.github.io/iptv/index.m3u"
AUTO_SYNC_ON_DEPLOY = os.environ.get("OVARA_AUTO_SYNC_ON_DEPLOY", "1").strip() != "0"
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
COUNTRY_NAMES = {
    "AE": "United Arab Emirates", "BH": "Bahrain", "DZ": "Algeria", "EG": "Egypt",
    "IQ": "Iraq", "JO": "Jordan", "KW": "Kuwait", "LB": "Lebanon", "MA": "Morocco",
    "MM": "Myanmar", "OM": "Oman", "PS": "Palestine", "QA": "Qatar", "SA": "Saudi Arabia",
    "SY": "Syria", "TN": "Tunisia", "TR": "Türkiye", "YE": "Yemen",
}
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
    if re.fullmatch(r"[A-Za-z]{2}", country):
        return COUNTRY_NAMES.get(country.upper(), country.upper())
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


def manifest_records(payload):
    if isinstance(payload, list):
        collections = [("", payload)]
    elif isinstance(payload, dict):
        collections = [
            (key, payload[key])
            for key in ("movies", "series")
            if isinstance(payload.get(key), list)
        ]
        if not collections:
            collection = next(
                (
                    (key, payload[key])
                    for key in ("content", "items", "titles", "data")
                    if isinstance(payload.get(key), list)
                ),
                None,
            )
            if collection is None:
                raise ValueError("Manifest object must contain content, items, titles, data, movies, or series.")
            collections = [collection]
    else:
        raise ValueError("Manifest must be a JSON array or object.")

    record_count = sum(len(entries) for _, entries in collections)
    if record_count > 5000:
        raise ValueError("Manifest must contain at most 5,000 entries.")
    return [(entry, collection) for collection, entries in collections for entry in entries]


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


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect_db():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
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
            CREATE TABLE IF NOT EXISTS subscriptions (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                plan_key TEXT NOT NULL,
                started_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                status TEXT NOT NULL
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
            CREATE TABLE IF NOT EXISTS sync_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        content_columns = {row[1] for row in db.execute("PRAGMA table_info(content)")}
        content_type_migration = "content_type" not in content_columns
        for column, definition in (
            ("content_type", "TEXT NOT NULL DEFAULT 'live'"),
            ("country", "TEXT NOT NULL DEFAULT ''"),
            ("poster_url", "TEXT NOT NULL DEFAULT ''"),
            ("enabled", "INTEGER NOT NULL DEFAULT 1"),
        ):
            if column not in content_columns:
                db.execute(f"ALTER TABLE content ADD COLUMN {column} {definition}")
        for row in db.execute("SELECT id, title, category, description, content_type, country, poster_url FROM content").fetchall():
            description = row["description"] or ""
            poster_match = re.search(r"(?:^|\|\s*)Poster:\s*(https?://[^\s|]+)", description)
            poster_url = valid_image_url(row["poster_url"] or (poster_match.group(1) if poster_match else ""))
            content_type = (
                infer_content_type(row["category"], row["id"])
                if content_type_migration or row["content_type"] not in CONTENT_TYPES
                else row["content_type"]
            )
            country = infer_country(row["id"], row["title"], row["country"])
            if (poster_url, content_type, country) != (row["poster_url"], row["content_type"], row["country"]):
                db.execute(
                    "UPDATE content SET poster_url = ?, content_type = ?, country = ? WHERE id = ?",
                    (poster_url, content_type, country, row["id"]),
                )
        user_columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
        if "username" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN username TEXT")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_username_unique ON users(username)")
        if db.execute("SELECT COUNT(*) FROM content").fetchone()[0] == 0 and not AUTO_SYNC_ON_DEPLOY:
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
            password = os.environ.get("OVARA_ADMIN_PASSWORD") or secrets.token_urlsafe(15)
            db.execute(
                "INSERT INTO users (email, username, password_hash, role, created_at) VALUES (?, 'admin', ?, 'admin', ?)",
                (email, password_hash(password), now_iso()),
            )
            print(f"\nOvara+ local admin: {email}\nTemporary password: {password}\nSave it now; it is not shown again.\n", flush=True)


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
                    "url": line[:4096],
                    "headers": dict(pending_headers),
                    "keys": identity,
                })
        pending = None
        pending_headers = {}
        pending_group = ""
        if len(entries) >= 30000:
            raise ValueError("IPTV-org playlist exceeded the 30,000-channel safety limit.")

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
                "name": "IPTV-org " + str(len(match["servers"]) + 1),
                "source_url": entry["url"],
                "headers": entry["headers"],
            })

    normalized = [
        (
            entry["content_id"],
            entry["title"],
            entry["category"],
            "Imported from the IPTV-org public playlist.",
            json.dumps(entry["servers"]),
            "live",
            entry["country"],
            entry["poster_url"],
            1,
        )
        for entry in merged
    ]
    return normalized, len(entries) - len(merged)


def iptv_org_catalog():
    request = urllib.request.Request(
        IPTV_ORG_PLAYLIST_URL,
        headers={"Accept": "audio/x-mpegurl, application/vnd.apple.mpegurl, text/plain", "User-Agent": "OvaraPlus-Prototype/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read(20 * 1024 * 1024 + 1)
    except urllib.error.URLError as error:
        raise ValueError("Could not reach the IPTV-org playlist: " + str(error.reason)) from error
    if len(body) > 20 * 1024 * 1024:
        raise ValueError("IPTV-org playlist exceeded the 20 MB import limit.")
    try:
        playlist_text = body.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("IPTV-org playlist is not valid UTF-8.") from error
    return parse_iptv_org_playlist(playlist_text)


def merge_playlist_catalog(db, normalized, duplicates=0):
    existing = db.execute("SELECT id, title, country FROM content").fetchall()
    existing_ids = {row["id"] for row in existing}
    existing_names = {
        (str(row["country"] or "").casefold(), normalized_channel_title(row["title"]))
        for row in existing
        if normalized_channel_title(row["title"])
    }
    imported = 0
    for record in normalized:
        content_id, title, _, _, _, _, country, _, _ = record
        name_key = (str(country or "").casefold(), normalized_channel_title(title))
        if content_id in existing_ids or name_key in existing_names:
            duplicates += 1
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
            existing_names.add(name_key)
    total = db.execute("SELECT COUNT(*) FROM content WHERE content_type = 'live'").fetchone()[0]
    return imported, duplicates, total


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
            return json.loads(response.read(10 * 1024 * 1024).decode("utf-8"))
    raise ValueError("Unknown deploy manifest source.")


def import_manifest_payload(db, payload, admin_user_id=None, audit_action="Manifest import"):
    records = manifest_records(payload)
    imported = 0
    updated = 0
    skipped = 0
    for entry, collection in records:
        if not isinstance(entry, dict):
            skipped += 1
            continue
        title = str(entry.get("title") or entry.get("name") or "").strip()[:200]
        content_type = infer_content_type(
            entry.get("content_type") or entry.get("media_type") or entry.get("type") or entry.get("category"),
            str(entry.get("id") or ""),
            str(entry.get("collection") or collection),
        )
        if content_type == "live" and not any(
            key in entry
            for key in ("content_type", "type", "collection", "servers", "links", "stream_url", "embed_url", "url")
        ):
            skipped += 1
            continue
        if not title:
            skipped += 1
            continue
        category = str(
            entry.get("category") or entry.get("genre") or {"movie": "Movies", "series": "Series", "live": "Live TV"}[content_type]
        ).strip()[:60]
        country = normalize_country(entry.get("country") or entry.get("region") or "")
        poster_value = entry.get("poster_url") or entry.get("poster") or entry.get("thumbnail") or entry.get("image") or ""
        if isinstance(poster_value, dict):
            poster_value = poster_value.get("url") or poster_value.get("src") or ""
        poster_url = valid_public_url(poster_value)
        description = str(entry.get("description") or "")[:1000]
        raw_servers = entry.get("servers") or entry.get("links") or entry.get("streams")
        if not isinstance(raw_servers, list):
            raw_servers = []
            for key in ("stream_url", "embed_url", "source_url", "url"):
                value = entry.get(key)
                if value:
                    raw_servers.append(value)
        servers = []
        for index, raw_server in enumerate(raw_servers[:10], start=1):
            if isinstance(raw_server, dict):
                name = str(raw_server.get("name") or raw_server.get("label") or f"Server {index}")[:60]
                url = valid_public_url(raw_server.get("url") or raw_server.get("source_url") or "")
            else:
                name = f"Server {index}"
                url = valid_public_url(raw_server)
            if url:
                servers.append({"name": name, "url": url})
        external_id = str(entry.get("id") or entry.get("slug") or "").strip()[:160]
        content_id = "media-" + hashlib.sha256(
            (content_type + ":" + (external_id or title.lower())).encode("utf-8")
        ).hexdigest()[:24]
        existing = db.execute("SELECT id FROM content WHERE id = ?", (content_id,)).fetchone()
        if existing:
            db.execute(
                """UPDATE content SET title=?, category=?, description=?, servers_json=?,
                   content_type=?, country=?, poster_url=?, enabled=1 WHERE id=?""",
                (title, category, description, json.dumps(servers), content_type, country, poster_url, content_id),
            )
            updated += 1
        else:
            db.execute(
                """INSERT INTO content
                   (id, title, category, description, servers_json, content_type, country, poster_url, enabled)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (content_id, title, category, description, json.dumps(servers), content_type, country, poster_url),
            )
            imported += 1
    if admin_user_id:
        db.execute(
            "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (admin_user_id, "manifest-import", audit_action, f"Imported {imported}; updated {updated}; skipped {skipped}", now_iso()),
        )
    return {"imported": imported, "updated": updated, "skipped": skipped}


def sync_iptv_org_into_db(db, admin_user_id=None):
    normalized, playlist_duplicates = iptv_org_catalog()
    imported, playlist_duplicates, total = merge_playlist_catalog(db, normalized, playlist_duplicates)
    if admin_user_id and normalized:
        db.execute(
            "INSERT INTO audit_log (admin_user_id, content_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                admin_user_id,
                normalized[0][0],
                "IPTV-org playlist sync",
                f"Imported {imported} channels; skipped {playlist_duplicates} duplicates",
                now_iso(),
            ),
        )
    return {"imported": imported, "duplicates": playlist_duplicates, "total": total}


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
            for source_kind, source_value in deploy_manifest_sources():
                label = source_value
                summary["manifest_sources"].append(label)
                try:
                    payload = load_deploy_manifest_payload(source_kind, source_value)
                    result = import_manifest_payload(db, payload, admin_id, audit_action="Deploy manifest import")
                    summary["movies_series"].append({"source": label, **result})
                except Exception as error:
                    summary["movies_series"].append({"source": label, "error": str(error)})
            type_counts = {
                row["content_type"]: row["count"]
                for row in db.execute(
                    "SELECT content_type, COUNT(*) AS count FROM content WHERE enabled = 1 GROUP BY content_type"
                )
            }
            summary["content_counts"] = {kind: type_counts.get(kind, 0) for kind in ("live", "movie", "series")}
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


def authorize_deploy_hook(handler):
    if not DEPLOY_SYNC_SECRET:
        return False
    authorization = handler.headers.get("Authorization", "")
    if authorization == "Bearer " + DEPLOY_SYNC_SECRET:
        return True
    return handler.headers.get("X-Deploy-Sync-Secret", "") == DEPLOY_SYNC_SECRET


def resolve_drama_channel(channel_id):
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
            direct_headers.setdefault("User-Agent", "Mozilla/5.0")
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


def register_hls_server(name, url, headers):
    token = secrets.token_urlsafe(24)
    MEDIA_SOURCES[token] = {"url": url, "headers": headers, "type": "hls"}
    media_path = "/api/media/" + token
    return {
        "name": name,
        "url": url,
        "proxyUrl": media_path + "/playlist",
        "transcodeUrl": media_path + "/transcode",
    }


def register_direct_server(name, url, headers):
    token = secrets.token_urlsafe(24)
    MEDIA_SOURCES[token] = {"url": url, "headers": headers, "type": "direct"}
    return {
        "name": name,
        "url": url,
        "directUrl": url,
        "transcodeUrl": "/api/media/" + token + "/transcode",
    }


def register_dash_server(name, url, headers):
    token = secrets.token_urlsafe(24)
    MEDIA_SOURCES[token] = {"url": url, "headers": headers, "type": "dash"}
    return {
        "name": name,
        "url": url,
        "dashUrl": url,
        "transcodeUrl": "/api/media/" + token + "/transcode",
    }


def media_segment_path(token, target):
    encoded = base64.urlsafe_b64encode(target.encode("utf-8")).decode("ascii").rstrip("=")
    extension = Path(urlparse(target).path).suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,8}", extension):
        extension = ""
    return "/api/media/" + token + "/segment/" + encoded + extension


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


class OvaraHandler(BaseHTTPRequestHandler):
    server_version = "OvaraPrototype/0.1"

    def log_message(self, fmt, *args):
        message = fmt % args
        if "/api/media/" in message:
            return
        sys.stderr.write("%s - %s\n" % (self.address_string(), message))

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
        return f"Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}"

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
            with connect_db() as db:
                session = db.execute(
                    "SELECT user_id, expires_at FROM auth_sessions WHERE token_hash = ?",
                    (token_hash,),
                ).fetchone()
                if not session or session["expires_at"] <= now:
                    db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))
                    return None
                user_id = session["user_id"]
                SESSIONS[token] = (user_id, session["expires_at"])
        with connect_db() as db:
            return user_view(db.execute("SELECT id, email, role FROM users WHERE id = ?", (user_id,)).fetchone())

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

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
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
            self.send_header("X-Content-Type-Options", "nosniff")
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
                    return self.serve_media_transcode(token, source, video_only, track)
        
        if path == "/api/bootstrap":
            user = self.current_user()
            with connect_db() as db:
                is_admin = bool(user and user["role"] == "admin")
                content_query = "SELECT * FROM content"
                if not is_admin:
                    content_query += " WHERE enabled = 1"
                content = db.execute(content_query + " ORDER BY content_type, country, title").fetchall()
                content_counts = {kind: 0 for kind in ("live", "movie", "series")}
                for count_row in db.execute(
                    "SELECT content_type, COUNT(*) AS count FROM content WHERE enabled = 1 GROUP BY content_type"
                ):
                    if count_row["content_type"] in content_counts:
                        content_counts[count_row["content_type"]] = count_row["count"]
                content_counts["total"] = sum(content_counts.values())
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
                    item = dict(row)
                    servers_json = item.pop("servers_json")
                    item["servers"] = json.loads(servers_json) if active else []
                    catalog.append(item)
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
            return self.send_json(200, {
                "user": user,
                "has_access": active,
                "content": catalog,
                "content_counts": content_counts,
                "plans": PLANS,
                "demo": True,
                "deploy_sync": deploy_sync,
            })
        if path.startswith("/api/content/") and path.endswith("/play"):
            user = self.require_user()
            if not user:
                return
            content_id = unquote(path[len("/api/content/"): -len("/play")]).strip("/")
            if not content_id:
                return self.send_json(400, {"error": "Content ID is required."})
            with connect_db() as db:
                row = db.execute(
                    "SELECT servers_json FROM content WHERE id = ? AND enabled = 1",
                    (content_id,),
                ).fetchone()
                if user["role"] != "admin":
                    subscription = db.execute(
                        "SELECT expires_at, status FROM subscriptions WHERE user_id = ? ORDER BY expires_at DESC LIMIT 1",
                        (user["id"],),
                    ).fetchone()
                    if not subscription or subscription["status"] != "active" or subscription["expires_at"] <= now_iso():
                        return self.send_json(403, {"error": "An active plan is required to play this channel."})
            if not row:
                return self.send_json(404, {"error": "Channel not found."})
            try:
                saved_servers = json.loads(row["servers_json"] or "[]")
                playlist_server = next(
                    (server for server in saved_servers if isinstance(server, dict) and server.get("source_url")),
                    None,
                )
                if playlist_server:
                    source_url = str(playlist_server["source_url"])
                    parsed_url = urlparse(source_url)
                    if (
                        parsed_url.scheme not in ("http", "https")
                        or not parsed_url.hostname
                        or parsed_url.username
                        or parsed_url.password
                    ):
                        return self.send_json(502, {"error": "The playlist stream URL is invalid."})
                    raw_headers = playlist_server.get("headers")
                    headers = {
                        str(key)[:80]: str(value).replace("\r", "").replace("\n", "")[:2048]
                        for key, value in raw_headers.items()
                        if isinstance(key, str) and isinstance(value, (str, int, float))
                    } if isinstance(raw_headers, dict) else {}
                    headers.setdefault("Accept", "*/*")
                    headers.setdefault("User-Agent", "Mozilla/5.0")
                    if is_dash_url(source_url):
                        servers = [register_dash_server("IPTV-org", source_url, headers)]
                    elif is_progressive_video_url(source_url):
                        servers = [register_direct_server("IPTV-org", source_url, headers)]
                    else:
                        servers = [register_hls_server("IPTV-org", source_url, headers)]
                    for server in saved_servers:
                        if not isinstance(server, dict) or server is playlist_server or not server.get("source_url"):
                            continue
                        alternate_url = str(server["source_url"])
                        alternate_parsed = urlparse(alternate_url)
                        if (
                            alternate_parsed.scheme not in ("http", "https")
                            or not alternate_parsed.hostname
                            or alternate_parsed.username
                            or alternate_parsed.password
                        ):
                            continue
                        alternate_headers = server.get("headers")
                        alternate_headers = {
                            str(key)[:80]: str(value).replace("\r", "").replace("\n", "")[:2048]
                            for key, value in alternate_headers.items()
                            if isinstance(key, str) and isinstance(value, (str, int, float))
                        } if isinstance(alternate_headers, dict) else {}
                        alternate_headers.setdefault("Accept", "*/*")
                        alternate_headers.setdefault("User-Agent", "Mozilla/5.0")
                        name = str(server.get("name") or "IPTV-org alternate")[:60]
                        if is_dash_url(alternate_url):
                            servers.append(register_dash_server(name, alternate_url, alternate_headers))
                        elif is_progressive_video_url(alternate_url):
                            servers.append(register_direct_server(name, alternate_url, alternate_headers))
                        else:
                            servers.append(register_hls_server(name, alternate_url, alternate_headers))
                    return self.send_json(200, {"servers": servers})
            except (TypeError, json.JSONDecodeError):
                return self.send_json(502, {"error": "The saved channel stream data is invalid."})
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
                subscription = db.execute(
                    "SELECT * FROM subscriptions WHERE user_id = ? ORDER BY expires_at DESC LIMIT 1", (user["id"],)
                ).fetchone()
                invoices = db.execute(
                    "SELECT invoice_code, plan_key, amount_cents, created_at, email_status FROM invoices WHERE user_id = ? ORDER BY id DESC",
                    (user["id"],),
                ).fetchall()
            return self.send_json(200, {"subscription": dict(subscription) if subscription else None, "invoices": [dict(row) for row in invoices]})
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
                "content_counts": {kind: type_counts.get(kind, 0) for kind in ("live", "movie", "series")},
                "deploy_sync": deploy_sync,
            })
        if path.startswith("/api/"):
            return self.send_json(404, {"error": "API route not found."})
        self.serve_static(path)

    def do_POST(self):
        if not self.check_origin():
            return self.send_json(403, {"error": "Origin not allowed."})
        path = urlparse(self.path).path
        try:
            max_body_bytes = 12 * 1024 * 1024 if path == "/api/admin/catalog/import" else 65536
            data = self.read_json(max_body_bytes)
        except (ValueError, json.JSONDecodeError):
            return self.send_json(400, {"error": "Invalid request body."})
        if path == "/api/auth/register":
            email = str(data.get("email", "")).strip().lower()
            username = str(data.get("username", "")).strip().lower()
            password = str(data.get("password", ""))
            if len(email) > 254 or "@" not in email or not re.fullmatch(r"[a-z0-9_]{3,32}", username) or len(password) < 10:
                return self.send_json(400, {"error": "Use a valid email, a 3–32 character username, and a password of at least 10 characters."})
            try:
                with connect_db() as db:
                    cursor = db.execute(
                        "INSERT INTO users (email, username, password_hash, created_at) VALUES (?, ?, ?, ?)",
                        (email, username, password_hash(password), now_iso()),
                    )
                    user = {"id": cursor.lastrowid, "email": email, "role": "subscriber"}
            except sqlite3.IntegrityError:
                return self.send_json(409, {"error": "That email or username is already in use."})
            return self.start_session(user)
        if path == "/api/auth/login":
            identity = str(data.get("identity", "")).strip().lower()
            password = str(data.get("password", ""))
            remember = data.get("remember") is True
            with connect_db() as db:
                row = db.execute("SELECT * FROM users WHERE email = ? OR username = ?", (identity, identity)).fetchone()
            if not row or not verify_password(password, row["password_hash"]):
                return self.send_json(401, {"error": "Email or password is incorrect."})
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
            entries = data.get("entries")
            try:
                if manifest_url:
                    url = valid_public_url(manifest_url)
                    if not url:
                        raise ValueError("Manifest URL must be public HTTP or HTTPS.")
                    request = urllib.request.Request(url, headers={"User-Agent": "OvaraPlus/1.0", "Accept": "application/json"})
                    with urllib.request.urlopen(request, timeout=12) as response:
                        payload = json.loads(response.read(10 * 1024 * 1024).decode("utf-8"))
                else:
                    payload = entries
                with connect_db() as db:
                    result = import_manifest_payload(db, payload, user["id"])
            except (ValueError, json.JSONDecodeError, urllib.error.URLError, TimeoutError) as error:
                return self.send_json(400, {"error": str(error) or "Manifest import failed."})
            except Exception as error:
                return self.send_json(502, {"error": "Manifest import failed: " + str(error)})
            return self.send_json(200, {"ok": True, **result})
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
        if path == "/api/demo/subscribe":
            user = self.require_user()
            if not user:
                return
            plan_key = data.get("plan")
            if plan_key not in PLANS:
                return self.send_json(400, {"error": "Choose a valid plan."})
            plan = PLANS[plan_key]
            start = datetime.now(timezone.utc)
            with connect_db() as db:
                existing = db.execute(
                    "SELECT expires_at FROM subscriptions WHERE user_id = ? ORDER BY expires_at DESC LIMIT 1", (user["id"],)
                ).fetchone()
                if existing and datetime.fromisoformat(existing["expires_at"]) > start:
                    start = datetime.fromisoformat(existing["expires_at"])
                end = add_months(start, plan["months"])
                db.execute(
                    "INSERT INTO subscriptions (user_id, plan_key, started_at, expires_at, status) VALUES (?, ?, ?, ?, 'active')",
                    (user["id"], plan_key, now_iso(), end.isoformat(timespec="seconds")),
                )
                code = "OV-" + datetime.now(timezone.utc).strftime("%Y%m%d") + "-" + secrets.token_hex(3).upper()
                db.execute(
                    "INSERT INTO invoices (user_id, invoice_code, plan_key, amount_cents, created_at) VALUES (?, ?, ?, ?, ?)",
                    (user["id"], code, plan_key, plan["price_cents"], now_iso()),
                )
            return self.send_json(200, {"ok": True, "invoice": code, "email_status": "preview only; no email sent"})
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
            if not isinstance(servers, list) or len(servers) > 10:
                raise ValueError("Provide up to 10 servers.")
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
                    raise ValueError("Each server needs a name and a valid HTTPS embed link.")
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
        command = ["curl", "-k", "-L", "-sS", "--max-time", "30", "-o", "-", "-w", "\nOVARA_STATUS:%{http_code}\nOVARA_CT:%{content_type}"]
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
        if status >= 400:
            raise ValueError("Provider media returned HTTP " + str(status) + ".")
        return {"Content-Type": content_type}, body

    def serve_media_proxy(self, token, source, target):
        try:
            headers, body = self.fetch_media(source, target)
        except ValueError as error:
            return self.send_json(502, {"error": str(error)})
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
                    resolved = urljoin(target, uri)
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
                resolved = urljoin(target, stripped)
                if resolved.lower().split("?", 1)[0].endswith((".m3u8", ".m3u")):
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

    def serve_media_segment(self, token, source, target):
        try:
            headers, body = self.fetch_media(source, target)
        except ValueError as error:
            return self.send_json(502, {"error": str(error)})
        content_type = headers.get("Content-Type") or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.write_response(body)

    def serve_media_transcode(self, token, source, video_only=False, track=None):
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
            proxied_source = f"http://127.0.0.1:{self.server.server_port}/api/media/{token}/playlist"
            command.extend([
                "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "3",
                "-rw_timeout", "12000000", "-live_start_index", "-1", "-fflags", "+nobuffer",
                "-analyzeduration", "1000000", "-probesize", "1000000",
                "-f", "hls", "-allowed_extensions", "ALL", "-extension_picky", "0",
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
                "-af", "asetpts=N/SR/TB+0.1/TB",
                "-c:a", "libvorbis", "-b:a", "96k",
            ])
        else:
            command.extend(["-map", "0:v:0?"])
            if not video_only and track is None:
                command.extend(["-map", "0:a:0"])
            command.extend([
                "-vf", "setpts=N/(25*TB),fps=25,scale=w='min(960,iw)':h=-2:force_original_aspect_ratio=decrease",
                "-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8",
                "-lag-in-frames", "0", "-auto-alt-ref", "0",
                "-b:v", "1400k", "-g", "30",
            ])
            if not video_only and track is None:
                command.extend([
                    "-af", "asetpts=N/SR/TB+0.1/TB",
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
            with connect_db() as db:
                db.execute(
                    "INSERT INTO auth_sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                    (token_hash, user["id"], expires_at),
                )
        return self.send_json(200, {"user": user}, {
            "Set-Cookie": f"ovara_session={token}; {self.session_cookie_suffix(max_age)}"
        })

    def serve_static(self, path):
        relative = "index.html" if path == "/" else path.lstrip("/")
        target = (ROOT / relative).resolve()
        if not target.is_relative_to(ROOT) or not target.is_file():
            target = ROOT / "index.html"
        if not target.is_file():
            return self.send_json(404, {"error": "Prototype files are missing."})
        body = target.read_bytes()
        content_type = "text/html; charset=utf-8" if target.suffix == ".html" else None
        if not content_type:
            import mimetypes
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if target.suffix in (".js", ".css"):
            self.send_header("Cache-Control", "public, max-age=3600")
        else:
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    initialize_db()
    start_deploy_catalog_sync_background()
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
    ThreadingHTTPServer((host, port), OvaraHandler).serve_forever()
