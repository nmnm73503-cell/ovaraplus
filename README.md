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

**Movies/series from MovieBox:** run [Moviebox-API](https://github.com/faisaljs/Moviebox-API), set `OVARA_MOVIEBOX_API` in `.env`, then **Studio → Sync MovieBox**. See [`docs/MOVIEBOX.md`](docs/MOVIEBOX.md).

**Canonical URL (local):** `http://127.0.0.1:8768`, or `http://<LAN-IP>:8768` on your LAN.

Do not use port `8765` for this implementation; it may be an older listener that does not include the live catalog and playback routes.

A local-first, streaming-style prototype for Ovara+: separate Live TV, Movies, Series, and My List sections; global search; country filters; a catalog editor; device accounts; and subscription checkout. The app uses Python's standard library and SQLite. Live-stream compatibility playback also requires `curl` and `ffmpeg` on the host.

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
cp .env.example .env
# Edit .env locally/on the server. Set OVARA_ADMIN_PASSWORD to a unique,
# long password; do not commit or share .env.
docker compose up -d --build
```

The app is published only on `127.0.0.1:8768`; the Moviebox helper APIs are reachable only inside Docker. Put a TLS reverse proxy such as Nginx in front of it for public access. Data persists in the `ovara-data` volume. Do not expose ports 8768, 8000, or 8001 directly to the internet.

### Ubuntu VPS with Namecheap DNS

1. In Namecheap → **Domain List → Manage → Advanced DNS**, point the root (`@`) A record to your VPS IPv4 address and its AAAA record to the VPS IPv6 address if IPv6 is enabled. Point `www` to the root with a CNAME. Remove conflicting records. Wait for DNS to resolve before requesting a certificate.
2. Connect to the VPS over SSH. Install Docker Engine with the Compose plugin, Nginx, and Certbot's Nginx plugin. In the firewall/security group, allow SSH and TCP 80/443 only; do not allow 8768/8000/8001.
3. Clone this repository on the VPS, create `.env` from `.env.example`, and set a unique `OVARA_ADMIN_PASSWORD` there. Keep `.env` private. Then run `docker compose up -d --build`.
4. After the DNS records point to the VPS, install [`deploy/nginx/ovaraplus-acme.conf`](deploy/nginx/ovaraplus-acme.conf) as `/etc/nginx/sites-available/ovaraplus`, enable it with a symlink in `/etc/nginx/sites-enabled/`, and disable the default site. Create `/var/www/certbot`, run `nginx -t`, and reload Nginx. This temporary config serves ACME challenges only and does not expose the app over plain HTTP.
5. Issue a certificate with `certbot certonly --webroot -w /var/www/certbot -d ovaraplus.com -d www.ovaraplus.com`. Install the final [`deploy/nginx/ovaraplus.conf`](deploy/nginx/ovaraplus.conf) at the same Nginx path, run `nginx -t`, and reload. Verify both HTTPS hostnames and `certbot renew --dry-run`.
6. Only after HTTPS is verified, set `NARDOPAY_WEBHOOK_URL` in the private `.env` to `https://ovaraplus.com/api/webhooks/nardopay`, restart with `docker compose up -d`, and configure/test the signed NardoPay webhook. Never share API keys or webhook secrets in chat or commit them.

On a new deployment, the admin account is initialized from `OVARA_ADMIN_PASSWORD`; changing that environment variable later does not change credentials already stored in the database. Back up the `ovara-data` volume and verify a restore before relying on it.

The public entry page offers Android TV, tablet, and phone APK downloads (when configured) and **Continue to web**, which opens the app at `/home`. The admin interface is available at `/admin` and still requires an authenticated admin account. Set each APK download to a public HTTPS URL in `config.js` as `apkDownloads.androidTv`, `apkDownloads.tablet`, and `apkDownloads.phone`; for Vercel builds, use `OVARA_APK_ANDROID_TV_URL`, `OVARA_APK_TABLET_URL`, and `OVARA_APK_PHONE_URL`. Until a URL is configured, that device option is marked as coming soon. This repository does not currently contain those APK builds.

**Render (from GitHub):**

1. In [Render](https://render.com), **New → Blueprint** and connect `https://github.com/ovaraplus/ovaraplus`.
2. Set `OVARA_ADMIN_PASSWORD` when prompted (required on a fresh database).
3. Deploy; health check uses `GET /api/health`.

The free Render plan uses ephemeral disk (`/tmp/ovara-data`); catalog and accounts reset on redeploy unless you add a persistent disk on a paid plan and set `OVARA_DATA_DIR` to the mount path.

Set `PORT` (or `OVARA_PORT`) on PaaS hosts; the server binds to that port automatically.

## Catalog and app readiness

The local database snapshot on 2026-12-13 contains 77,219 live, 19,941 movie, and 23,398 series rows. Counts are read from the database and shown in the navigation and Studio. Movie and series pages load the full local catalog using 30-item server pagination, rather than stopping at the first page. Movies and series expose curated genre filters. Studio can add entries and manage a title, type, country, artwork URL, published state, and up to 10 approved HTTPS links.

Studio's **Sync catalog** imports the public IPTV-org playlist at `https://iptv-org.github.io/iptv/index.m3u`. It adds missing live channels without deleting or replacing existing catalog records. It deduplicates playlist variants using `tvg-id` and normalized channel title/country, stores up to 10 distinct stream URLs as server choices, and reports the number added and skipped. A downloaded snapshot contained 11,379 raw entries; the importer retained 11,205 unique usable channels after filtering malformed entries and collapsing duplicates. The count changes as the upstream playlist changes.

The catalog grid renders 30 results at a time with manual paging/load-more controls; the complete catalog remains accessible. Movie/series search prioritizes famous external matches and returns at most 30 results. On opening a title, the app requests optional IMDb rating/plot metadata; series expose season and episode selection when an episode guide is available.

Movies and series show **New**, **Trending**, then **Recently Added** shelves, followed by the **Latest / genre-filtered catalog grid**. With `OVARA_TMDB_API_KEY`, TMDB Discover supplies current-year genre-filtered New results and previous-year Trending results. The final shelf sorts verified, playable local catalog entries by when Ovara+ added them, independently of release year. New rows get an `added_at` timestamp automatically; legacy rows without timestamps follow in database insertion order because their original add dates cannot be recovered. All local Movie and Series catalogs, genre filters, Recently Added, and search exclude titles released before 1985. Music compilations and DJ collaboration uploads are filtered from that grid. Regular browsing also requires a confident TMDB match, a real playback source, a rating of 6+, and at least 500 votes; Recently Added relaxes the rating/vote thresholds but retains the 1985 cutoff and requires a matched title, playable source, and non-Archive category. Studio's **Classify Movies & Series** action conservatively matches up to 500 playable catalog titles per run and stores TMDB genres, release year, rating, vote count, and popularity. Category filters use verified genre tags rather than title/description guesses. TMDB and TVMaze are metadata services, not playback sources, so metadata-only rows are not presented as playable titles. Trending is a popularity proxy, not verified viewership. OMDb may provide IMDb ratings and plots for matching titles; IMDb's official GraphQL API requires AWS Data Exchange access and is not an unrestricted public trending feed. Metadata listings do not imply playback rights or a working stream.

Subscription plans are configured for four devices each. Device accounts are created automatically; the account page exposes pairing, connected-device/IP details, expiry countdown and renewal messaging. Device fingerprints are hashed before storage. NardoPay checkout offers weekly (2,999 TZS), monthly (9,999 TZS), and yearly (64,999 TZS) plans. Since NardoPay charges in the merchant account's configured currency, the current checkout expects TZS; renewals are manual.

Movies and series can be imported through Studio by choosing a local JSON file (up to 10 MB), entering a manifest URL, or pasting JSON. A manifest can contain both `movies` and `series` arrays; entries inherit their type from the array unless they specify `type`/`content_type`. Supported fields include `id`, `title`/`name`, `category`/`genre`, `country`/`region`, `poster_url`/`poster`/`thumbnail`, `description`, and `servers`/`links`/`streams`. It also accepts `stream_url`, `embed_url`, `source_url`, or `url`. Imports add or update up to 5,000 entries, and category filters appear for Movies and Series. Imported posters use the same cached artwork endpoint and thumbnail cards as live channels.

Poster URLs are fetched and cached by the server with a seven-day browser cache. Browser cards use lazy loading and asynchronous decoding to reduce initial page load. Poster, manifest, and stream URLs must be public HTTP/HTTPS URLs without embedded credentials.

The web prototype is **not ready for a public APK release**. NardoPay checkout and signed webhook handling are implemented but have not been tested with live credentials or deployed behind production HTTPS. The app still needs production authentication/deployment hardening, and catalog distribution rights must be verified. Treat any Android wrapper as an internal UI/device test only until licensed catalog access, security, payments, support, and Android TV/phone behavior are validated.

## NardoPay setup

1. In [NardoPay API Keys](https://nardopay.com/docs/authentication), create an API key under **Dashboard → Developer Tools → API Keys**.
2. Create or view the webhook signing secret under [Webhooks & verification](https://nardopay.com/docs/webhooks) → **Dashboard → Developer Tools → Webhooks**. This is separate from the API key.
3. Set the NardoPay entries in the ignored `.env` file. Set `NARDOPAY_WEBHOOK_URL` to the public HTTPS address ending in `/api/webhooks/nardopay`; never paste either secret into the browser or chat.
4. Restart the app, then test checkout and signed webhook delivery using NardoPay's sandbox/test event tools before enabling real payments.

Checkout requests create fixed-price payment links and attach a random server-generated `metadata.order_id`. Subscription access is granted only for a valid HMAC-SHA256 webhook whose order reference, completed status, amount, and currency all match the stored order. Duplicate events are idempotent. Browser redirects do not grant access. The create-link endpoint does not document an idempotency key, so if a request times out, check the NardoPay dashboard before trying again.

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
- The legacy `/api/demo/subscribe` route is disabled. Plan purchases use NardoPay checkout; access is not activated until a verified webhook arrives. Plans allow up to four paired devices.
- Google and Apple sign-in are placeholders pending OAuth app credentials.
- Sign-in offers a checked-by-default “Remember me” option for 30 days. It stores only a hash of the random session token in SQLite, never the password; signing out revokes the remembered session. Sessions without “Remember me” remain in-memory and expire after eight hours.
- The server listens on all interfaces by default for LAN access. This prototype still needs production TLS, a durable session store, email service, and deployment hardening; do not expose it to the internet. Set `OVARA_HOST=127.0.0.1` to restrict access to the host machine.
- Channel artwork uses supplied logos without drawing title initials behind transparent images. Players request unmuted playback, but browsers can block audible autoplay until a user gesture; stream audio, codec, and uptime still depend on the authorized source. Compatibility transcoding sends VP8 video and Vorbis audio through separate MediaSource buffers. The player requires a source audio track and does not silently present video-only output as audio-enabled. HLS playback targets a slightly larger live buffer to reduce stalls; the app does not process payments or grant content rights.

See [PROGRESS.md](PROGRESS.md) for implementation status and the model handoff log.
