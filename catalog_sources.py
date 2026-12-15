"""Curated public catalog sources (mostly GitHub-hosted M3U / JSON manifests)."""
import os

IPTV_ORG_INDEX = "https://iptv-org.github.io/iptv/index.m3u"
IPTV_ORG_CATEGORY = "https://iptv-org.github.io/iptv/index.category.m3u"

# Additional GitHub IPTV playlists merged into Live TV (deduped by channel identity).
DEFAULT_IPTV_GITHUB_PLAYLISTS = (
    "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8",
    IPTV_ORG_CATEGORY,
    "https://iptv-org.github.io/iptv/languages/eng.m3u",
    "https://iptv-org.github.io/iptv/languages/ara.m3u",
    "https://iptv-org.github.io/iptv/languages/fra.m3u",
    "https://iptv-org.github.io/iptv/languages/spa.m3u",
    "https://iptv-org.github.io/iptv/languages/deu.m3u",
    "https://iptv-org.github.io/iptv/languages/hin.m3u",
    "https://iptv-org.github.io/iptv/languages/por.m3u",
    "https://iptv-org.github.io/iptv/languages/tur.m3u",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/us.m3u",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/uk.m3u",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/in.m3u",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/de.m3u",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/fr.m3u",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br.m3u",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/eg.m3u",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/sa.m3u",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/ae.m3u",
)

_FREE_TV_BASE = "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists"
FREE_TV_COUNTRY_PLAYLIST_IDS = (
    "germany",
    "france",
    "spain",
    "italy",
    "brazil",
    "india",
    "egypt",
    "canada",
    "australia",
    "turkey",
    "mexico",
    "argentina",
    "netherlands",
    "poland",
    "japan",
    "korea",
    "china",
    "russia",
    "ukraine",
    "greece",
    "hungary",
    "unitedkingdom",
)

# Pluto TV country playlists. Stream URLs carry a dead `jwt=******` placeholder and are
# rewritten to https://jmp2.uk/plu-<channel-id>.m3u8, which 302s to a freshly signed URL.
_PLUTO_BASE = "https://raw.githubusercontent.com/OwnerPlugins/pluto-tv-m3u/main/pluto-live-"
PLUTO_COUNTRY_CODES = (
    "US", "GB", "CA", "DE", "FR", "ES", "IT", "BR", "MX", "AR", "CL", "CO", "PE", "VE",
    "UY", "PY", "BO", "EC", "CR", "DO", "GT", "HN", "NI", "PA", "SV", "AT", "CH", "SE",
    "NO", "DK", "AU",
)

# Extra community playlists, each validated to return live channels.
DEFAULT_IPTV_COMMUNITY_PLAYLISTS = (
    "https://raw.githubusercontent.com/LITUATUI/M3UPT/main/M3U/M3UPT.m3u",
    "https://raw.githubusercontent.com/CCSH/IPTV/main/live_lite.m3u",
    "https://raw.githubusercontent.com/xN1ckuz/OpenIPTVItaly/main/OpenIPTVItaly.m3u",
    "https://raw.githubusercontent.com/josxha/german-tv-m3u/main/german-tv.m3u",
    "https://raw.githubusercontent.com/Zaman-Topu/Ip-tv-Collection/main/FINAL_IPTV_ACTIVE.m3u",
    "https://raw.githubusercontent.com/ngrch/iptv/main/ru.m3u",
    "https://raw.githubusercontent.com/akiralereal/iptv/main/IPTV.m3u",
    "https://raw.githubusercontent.com/akiralereal/iptv/main/IPTV-overseas.m3u",
)

# iptv-org per-country stream files (raw repo, higher yield than the aggregated index).
IPTV_ORG_STREAM_COUNTRIES = (
    "it", "es", "mx", "ar", "tr", "pl", "nl", "ru", "cn", "co", "pe", "cl", "ro", "id",
    "ua", "vn", "ca", "pk", "ve", "kr", "th", "gr", "il", "pt", "ng", "be", "au", "at",
    "ch", "fi", "ir", "jp", "za", "dk", "no", "se", "ie", "ph", "my",
)

IPTV_ORG_CATEGORY_SLUGS = (
    "news", "movies", "sports", "music", "kids", "documentary", "entertainment",
)

# Optional GitHub M3U files that are mostly internet radio (merged into Radio tab).
DEFAULT_RADIO_GITHUB_M3U = ()

# Public JSON manifests on GitHub (movies/series arrays); extend via env.
DEFAULT_VOD_GITHUB_MANIFESTS = ()


def _split_urls(raw):
    return [part.strip() for part in raw.split(",") if part.strip()]


def _dedupe(urls):
    out = []
    seen = set()
    for url in urls:
        if url and url not in seen:
            seen.add(url)
            out.append(url)
    return out


def primary_iptv_url():
    return os.environ.get("OVARA_IPTV_PRIMARY_URL", IPTV_ORG_INDEX).strip() or IPTV_ORG_INDEX


def iptv_playlist_urls():
    urls = [primary_iptv_url()]
    extra = os.environ.get("OVARA_IPTV_EXTRA_PLAYLIST_URLS", "").strip()
    if extra.lower() in ("0", "none", "off"):
        return _dedupe(urls)
    if extra:
        urls.extend(_split_urls(extra))
    else:
        urls.extend(DEFAULT_IPTV_GITHUB_PLAYLISTS)
    if os.environ.get("OVARA_FREE_TV_COUNTRY_PLAYLISTS", "1").strip() not in ("0", "false", "off"):
        for country_id in FREE_TV_COUNTRY_PLAYLIST_IDS:
            urls.append(f"{_FREE_TV_BASE}/playlist_{country_id}.m3u8")
    if os.environ.get("OVARA_PLUTO_PLAYLISTS", "1").strip() not in ("0", "false", "off"):
        for code in PLUTO_COUNTRY_CODES:
            urls.append(f"{_PLUTO_BASE}{code}.m3u")
    if os.environ.get("OVARA_COMMUNITY_PLAYLISTS", "1").strip() not in ("0", "false", "off"):
        urls.extend(DEFAULT_IPTV_COMMUNITY_PLAYLISTS)
    if os.environ.get("OVARA_IPTV_ORG_COUNTRY_PLAYLISTS", "1").strip() not in ("0", "false", "off"):
        for code in IPTV_ORG_STREAM_COUNTRIES:
            urls.append(f"https://raw.githubusercontent.com/iptv-org/iptv/master/streams/{code}.m3u")
        for slug in IPTV_ORG_CATEGORY_SLUGS:
            urls.append(f"https://iptv-org.github.io/iptv/categories/{slug}.m3u")
    return _dedupe(urls)


def radio_m3u_urls():
    custom = os.environ.get("OVARA_RADIO_M3U_URLS", "").strip()
    if custom.lower() in ("0", "none", "off"):
        return ()
    if custom:
        return tuple(_dedupe(_split_urls(custom)))
    return DEFAULT_RADIO_GITHUB_M3U


def vod_manifest_urls():
    urls = []
    extra = os.environ.get("OVARA_EXTRA_MANIFEST_URLS", "").strip()
    if extra and extra.lower() not in ("0", "none", "off"):
        urls.extend(_split_urls(extra))
    github = os.environ.get("OVARA_GITHUB_MANIFEST_URLS", "").strip()
    if github and github.lower() not in ("0", "none", "off"):
        urls.extend(_split_urls(github))
    elif not extra:
        urls.extend(DEFAULT_VOD_GITHUB_MANIFESTS)
    return _dedupe(urls)


def catalog_source_summary():
    return {
        "iptv_playlists": len(iptv_playlist_urls()),
        "radio_m3u": len(radio_m3u_urls()),
        "vod_manifests": len(vod_manifest_urls()),
        "radio_api": "radio-browser.info",
        "vod_providers": ("moviebox", "123movies", "deploy-manifest"),
    }