# Ovara+ Prototype

## Venice AI & StreamX in this chat (Cursor MCP)

**Venice AI** is the main agent integration: add **`VENICE_API_KEY`** to **`.env`** (see [`.env.example`](.env.example)), reload MCP in **Cursor Settings**, then use Venice tools from chat. **StreamX** adds movie/TV metadata tools. Setup: [`.cursor/mcp.json`](.cursor/mcp.json) · [`mcp/README.md`](mcp/README.md).

## One-click deploy (GitHub)

Use two GitHub **Deploy** flows: API first, then the web UI.

| Step | Button | What you get |
|------|--------|----------------|
| 1 | [![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/ovaraplus/ovaraplus) | API + UI on one URL. On each deploy, **Live TV** is filled from IPTV-org (merge-only) and **movies/series** from [`catalog/deploy-manifest.json`](catalog/deploy-manifest.json). |
| 2 | [![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2Fovaraplus%2Fovaraplus&env=OVARA_API_BASE&envDescription=Your%20Render%20API%20URL%20(e.g.%20https%3A%2F%2Fovaraplus.onrender.com)&project-name=ovaraplus-web) | Static webapp only. Set **`OVARA_API_BASE`** to the Render URL from step 1 (no trailing slash). |

**After Render deploy:** set `OVARA_ADMIN_PASSWORD` in the dashboard, then open your service URL. Sign in as `admin` / that password.

**Add movies & series manually:** edit `catalog/deploy-manifest.json` in GitHub (or Studio → Import manifest), then press **Deploy** again on Render (or Studio → full deploy sync). New live channels are added the same way on each deploy without removing your existing rows.

**Optional:** `OVARA_MOVIES_SERIES_MANIFEST_URL` — public JSON manifest URL instead of (or in addition to) the repo file.

**Canonical URL (local):** `http://127.0.0.1:8768`, or `http://<LAN-IP>:8768` on your LAN.

Do not use port `8765` for this implementation; it may be an older listener that does not include the live catalog and playback routes.

A local-first, streaming-style prototype for Ovara+: separate Live TV, Movies, Series, and My List sections; global search; country filters; a catalog editor; account flow; and demo plans. The app uses Python's standard library and SQLite. Live-stream compatibility playback also requires `curl` and `ffmpeg` on the host.

## Run locally

```bash
git clone https://github.com/ovaraplus/ovaraplus.git
cd ovaraplus
python3 app.py
```

By default, the server listens on all network interfaces so other devices on your LAN can connect. On the host, open `http://127.0.0.1:8768`; on another device, use the LAN address printed in the server terminal (for example, `http://192.168.1.26:8768`). Port `8765` may be occupied by an older app instance that does not contain the live catalog and playback routes. The first run prints a temporary admin login to the server terminal. The default admin username is `admin`; the generated password is shown only once. Keep it private.

To set approved embed hosts for a fresh database, start the app with:

```bash
OVARA_EMBED_HOSTS="player.example.com,approved-provider.example" python3 app.py
```

Hosts must be exact hostnames and stream links must use HTTPS. The current SQLite database keeps the existing admin credentials; changing environment values does not reset an already-created admin.

## Deploy (advanced)

**Docker (VPS or any host with Docker):**

```bash
export OVARA_ADMIN_PASSWORD='your-secure-password'
docker compose up -d --build
```

Open `http://<host>:8768`. Data persists in the `ovara-data` volume.

**Render (from GitHub):**

1. In [Render](https://render.com), **New → Blueprint** and connect `https://github.com/ovaraplus/ovaraplus`.
2. Set `OVARA_ADMIN_PASSWORD` when prompted (required on a fresh database).
3. Deploy; health check uses `GET /api/health`.

The free Render plan uses ephemeral disk (`/tmp/ovara-data`); catalog and accounts reset on redeploy unless you add a persistent disk on a paid plan and set `OVARA_DATA_DIR` to the mount path.

Set `PORT` (or `OVARA_PORT`) on PaaS hosts; the server binds to that port automatically.

## Catalog and app readiness

The local catalog started with 92 live-TV entries, 0 movies, and 0 series. Counts are read from the database and shown in the navigation and Studio. The app uses supplied channel artwork, groups channels by country where metadata allows, and marks missing country metadata as unassigned rather than guessing. Studio can add entries and manage a title, type, country, artwork URL, published state, and up to 10 approved HTTPS links.

Studio's **Sync catalog** imports the public IPTV-org playlist at `https://iptv-org.github.io/iptv/index.m3u`. It adds missing live channels without deleting or replacing existing catalog records. It deduplicates playlist variants using `tvg-id` and normalized channel title/country, stores up to 10 distinct stream URLs as server choices, and reports the number added and skipped. A downloaded snapshot contained 11,379 raw entries; the importer retained 11,205 unique usable channels after filtering malformed entries and collapsing duplicates. The count changes as the upstream playlist changes.

The catalog grid renders 30 results initially and appends another 30 as you scroll; the manual **Load 30 more** button is available as a fallback. Search, country filters, and My List reset the rendered page.

Movies and series can be imported through Studio by choosing a local JSON file (up to 10 MB), entering a manifest URL, or pasting JSON. A manifest can contain both `movies` and `series` arrays; entries inherit their type from the array unless they specify `type`/`content_type`. Supported fields include `id`, `title`/`name`, `category`/`genre`, `country`/`region`, `poster_url`/`poster`/`thumbnail`, `description`, and `servers`/`links`/`streams`. It also accepts `stream_url`, `embed_url`, `source_url`, or `url`. Imports add or update up to 5,000 entries, and category filters appear for Movies and Series. Imported posters use the same cached artwork endpoint and thumbnail cards as live channels.

Poster URLs are fetched and cached by the server with a seven-day browser cache. Browser cards use lazy loading and asynchronous decoding to reduce initial page load. Poster, manifest, and stream URLs must be public HTTP/HTTPS URLs without embedded credentials.

The web prototype is **not ready for a public APK release**. It still uses demo subscriptions and invoices, has no production payment/auth infrastructure, and the current catalog's distribution rights must be verified. Treat any Android wrapper as an internal UI/device test only until licensed catalog access, security, payments, support, and Android TV/phone behavior are validated.

## Legacy FGCODE setup

For code `202122`, the public source is `https://fgcode.org/202122`, which points to `https://fgcode.store/link/api.php/get?code=202122`. The prototype uses this endpoint by default; no separate API key is assumed. The provider currently returned a PHP database/Fatal error during direct inspection, so live sync remains blocked until the provider service recovers.


FGCODE integration needs two pieces:

1. `FGCODE_API_URL`: the website/address that returns the catalog JSON.
2. `FGCODE_API_KEY`: the secret password supplied by your FGCODE/package provider.

Start the server after providing both values:

```bash
FGCODE_API_URL="https://provider.example/catalog" FGCODE_API_KEY="your-secret-key" python3 app.py
```

The server sends the key as an API header and never exposes it to the browser. JSON should contain a list under `content`, `items`, `channels`, `movies`, `series`, `live_tv`, or `data`, or be a top-level JSON array. Titles may use `title` or `name`; categories may use `category`, `type`, or `group`; stream links may use `servers`, `streams`, `links`, or `embed_urls`.

The current Studio sync uses IPTV-org and does not call FGCODE. This adapter remains in the code for a future provider integration; it rejects entries whose HTTPS embed hostname is not in `OVARA_EMBED_HOSTS`.

## Test subscriber

- Email or username: `tester@ovaraplus.local` or `tester`
- Password: `Test123456`
- Demo plan: active yearly subscription

This is a local prototype account and not a real paid subscription.

## Drama Live API setup

Existing Drama Live entries continue to use dynamic settings returned by `/gs` and live catalog entries from `/glbt`. The adapter uses AES-128-CBC with the key `43fc9b1a3f854049`, generates a random 16-byte IV for each request, and appends the base64 IV to the encrypted request/response.

Channel playback for those existing entries resolves `/glasbi` and, when needed, `/glbr` only after an entitled user opens a live title. IPTV-org entries are resolved through the same local HLS/DASH/direct media compatibility path using their own playlist URLs.

## Demo boundaries

- Only publish catalog entries and links you are authorized to distribute. Verify rights with the provider before exposing this app to anyone else.
- A public playlist, a large raw entry count, or a working URL does not establish licensing, uniqueness, or uptime. The AIS7 URL previously tested is a single stream page, not a catalog fallback for unrelated channels.
- Selecting a plan creates a demo subscription and invoice preview. No payment is processed and no email is sent.
- Google and Apple sign-in are placeholders pending OAuth app credentials.
- Sign-in offers a checked-by-default “Remember me” option for 30 days. It stores only a hash of the random session token in SQLite, never the password; signing out revokes the remembered session. Sessions without “Remember me” remain in-memory and expire after eight hours.
- The server listens on all interfaces by default for LAN access. This prototype has no production TLS, durable session store, payment verification, email service, or deployment hardening; do not expose it to the internet. Set `OVARA_HOST=127.0.0.1` to restrict access to the host machine.
- Channel artwork uses supplied logos without drawing title initials behind transparent images. Playback starts muted to satisfy browser autoplay rules, with a visible **Tap for sound** action after the player opens. Compatibility transcoding sends VP8 video and Vorbis audio through separate MediaSource buffers; multiplexed WebM timestamps from the provider caused Chromium to reject the combined stream. The player requires a source audio track and does not silently present video-only output as audio-enabled; streams without audio need another server or the clearly labeled muted fallback. A separate player plugin cannot add a missing audio track or repair malformed timestamps. HLS playback targets a slightly larger live buffer to reduce stalls; the app does not process payments or grant content rights.

See [PROGRESS.md](PROGRESS.md) for implementation status and the model handoff log.
