# Ovara+ Prototype

## Venice AI & StreamX in this chat (Cursor MCP)

**Venice AI** is the main agent integration: add **`VENICE_API_KEY`** to **`.env`** (see [`.env.example`](.env.example)), reload MCP, then use Venice tools from chat. **StreamX** adds movie/TV metadata tools. Setup: [`.vscode/mcp.json`](.vscode/mcp.json) (VS Code) · [`.cursor/mcp.json`](.cursor/mcp.json) (Cursor) · [`mcp/README.md`](mcp/README.md).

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
6. Only after HTTPS is verified, set `NOWPAYMENTS_IPN_SECRET` in the private `.env` and register `https://ovaraplus.com/api/webhooks/nowpayments` as the IPN callback in the NOWPayments dashboard, restart with `docker compose up -d`, and test a signed callback. Never share API keys or webhook secrets in chat or commit them.

On a new deployment, the admin account is initialized from `OVARA_ADMIN_PASSWORD`; changing that environment variable later does not change credentials already stored in the database. Back up the `ovara-data` volume and verify a restore before relying on it.

Registration verification and password reset email send from the hosted `support@ovaraplus.com` mailbox over `mail.privateemail.com:465`, so no Google account is involved. Privately set `OVARA_SMTP_USER`, `OVARA_SMTP_PASSWORD`, and the HTTPS origin `OVARA_PUBLIC_URL` in the server `.env`, then restart the app. Registration codes expire after 10 minutes and allow five attempts; reset links expire after 30 minutes, can be used once, and invalidate existing sessions. Check server logs if a message does not arrive. Referral entry, secure device-code sign-in, and simultaneous-playback enforcement are not yet implemented.

On screens up to 760px wide, the public entry page highlights a single Android APK download and offers **Continue on web**. Wider screens open the web sign-in directly. This is a screen-width layout choice, not platform detection. The browser stays at `/`; admins use the same sign-in and are taken to the control panel according to their server-verified role. Existing `/home` and `/admin` links are normalized to `/`. The URL is not a security boundary: administrative APIs enforce their own authorization. When a real APK is available, set its public HTTPS URL as `apkDownloadUrl` in `config.js`, or set `OVARA_APK_URL` for Vercel builds. Until then the download is marked as coming soon; this repository does not contain an APK.

The administrator can sign in with the username `admin` or the admin email address and the same password. Subscriber sign-in uses an email address. Both administrator identifiers share the same sign-in attempt limit.

**Render (from GitHub):**

1. In [Render](https://render.com), **New → Blueprint** and connect `https://github.com/ovaraplus/ovaraplus`.
2. Set `OVARA_ADMIN_PASSWORD` when prompted (required on a fresh database).
3. Deploy; health check uses `GET /api/health`.

The free Render plan uses ephemeral disk (`/tmp/ovara-data`); catalog and accounts reset on redeploy unless you add a persistent disk on a paid plan and set `OVARA_DATA_DIR` to the mount path.

Set `PORT` (or `OVARA_PORT`) on PaaS hosts; the server binds to that port automatically.

## Catalog and app readiness

The local database snapshot on 2026-12-13 contains 77,219 live, 19,941 movie, and 23,398 series rows. Counts are read from the database and shown in the navigation and Studio. Movie and series pages load the full local catalog using 30-item server pagination, rather than stopping at the first page. Movies and series expose curated genre filters. Studio can add entries and manage a title, type, country, artwork URL, published state, and up to 10 approved HTTPS links.

Studio's **Sync catalog** imports the public IPTV-org playlist at `https://iptv-org.github.io/iptv/index.m3u`. It adds missing live channels without deleting or replacing existing catalog records. It deduplicates playlist variants using `tvg-id` and normalized channel title/country, stores up to 10 distinct stream URLs as server choices, and reports the number added and skipped. A downloaded snapshot contained 11,379 raw entries; the importer retained 11,205 unique usable channels after filtering malformed entries and collapsing duplicates. The count changes as the upstream playlist changes.

For optional daily refresh, set `OVARA_SCHEDULED_PLAYLIST_URLS` to a comma-separated list of HTTPS M3U sources without embedded credentials, then restart the app. Each configured source is checked independently at startup and at most once every 24 hours, including failures; failures retain the previous catalog. The scheduler is disabled when the list is empty. Source identifiers and error classes are logged without URLs. This refresh handles live/radio playlist entries only; it does not refresh VOD manifests or perform AI tagging.

The catalog grid renders 30 results at a time with manual paging controls. Movie/series search returns at most 30 results and prioritizes famous external matches. On opening an identified title, the app requests optional IMDb rating and plot metadata from OMDb using the verified IMDb ID, and validates the returned ID and media type. Ratings from older imports without recorded provenance are not displayed as verified IMDb ratings. An unavailable rating is omitted; the saved description remains available if OMDb fails. Series expose season and episode selection when an episode guide is available.

Local catalog items expose a `tags` array containing verified TMDB, Wikidata, or exact-ID TVmaze genres with their category and source; episodes inherit their series' verified tags. Browsing and searching movies and series requires a saved playback reference and an IMDb identifier from an exact Wikidata movie or TVmaze series match. Titles without a verified match remain in the database for review; they are not automatically labeled spam. The first 50 catalog pages reserve space for titles released in 2000 or later, so empty pages can occur before older verified titles begin. "Explore by genre" shows verified titles; New and Trending remain empty until reliable release dates, IMDb ratings, and viewing-popularity data are available. A saved reference is not a guarantee of working playback. Viewing-history tracking and personalized recommendations are not yet implemented.

Subscribers can find their referral code on the Account page and enter it during registration. After email verification and the referred subscriber's first confirmed payment, both receive extra subscription time: 7 days for weekly, 14 days for monthly, 21 days for six months, or 30 days for yearly. Referral rewards do not activate from a checkout redirect or an unconfirmed event.

Series with an exact `vod-tvmaze-<id>` catalog ID and matching saved TVmaze reference can be enriched with TVmaze premiere dates, genres, and IMDb identifiers. Run `python scripts/enrich_tvmaze_catalog.py --database /path/to/ovara.sqlite3` for a dry run, or add `--apply` to update matching records. The sync skips ambiguous merged titles and preserves existing non-TVmaze metadata. It does not retrieve IMDb ratings or add playback sources. Each completed page is committed independently; use `--start-page N` to resume after a failed page. TVmaze data is attributed in the footer and made available at `/api/metadata/tvmaze` under CC BY-SA 4.0. The optional `deploy/systemd/ovara-tvmaze-metadata.timer` runs the included service daily on a Docker host with the `ovara-ovaraplus-1` container; inspect service failures using `journalctl -u ovara-tvmaze-metadata.service`.

Movie genre enrichment is also available from Wikidata's CC0 data. Run `python scripts/enrich_wikidata_movies.py --database /path/to/ovara.sqlite3` for a dry run; `--apply` matches only movies with a known release year and an exact English or language-neutral title, and skips ambiguous or unsupported results. Verified genre tags retain `wikidata` provenance. The importer records match status and IMDb identifiers, preserves other verified metadata and playback sources, retries transient source failures, and refreshes records after 30 days. It does not provide IMDb ratings, infer genres from titles, or classify movies whose year is missing. The optional `deploy/systemd/ovara-wikidata-movies.timer` starts the importer daily; check `journalctl -u ovara-wikidata-movies.service` for errors.

For a separate, resumable MovieBox source audit, run `python scripts/audit_moviebox_catalog.py --manifest /path/to/manifest.json --audit-db /path/to/audit.sqlite --api-base http://127.0.0.1:8000`. The JSON manifest contains `sources` entries with `content_id`, `subject_id`, `detail_path`, `catalog_title`, and `catalog_type`, plus `shows` entries with `title`, integer `year`, and `imdb_id` from the exact-ID TVmaze metadata table. Use a separate audit database, not the application database. The audit checks each source's ID and title, records its type, year, genres and description availability, and associates a series IMDb ID only for a unique exact title/year match. It does not inspect covers, verify streams, modify the catalog, or publish titles. Existing results are skipped on resumption; failed lookups are deferred before retry. `--limit` bounds new attempts and `--delay` controls the minimum interval between them.

For an optional local snapshot of verified tags, see [catalog-tags/README.md](catalog-tags/README.md). SQLite remains the source of truth; exports are neither automatic nor synchronized across machines.

Subscription plans are configured for four devices each. Device accounts are created automatically; the account page exposes pairing, connected-device/IP details, expiry countdown and renewal messaging. Device fingerprints are hashed before storage. Customer totals are weekly 3,000 TZS, monthly 10,000 TZS, six months 30,000 TZS, and yearly 60,000 TZS. Bitcoin checkout quotes the lower base amount and assumes a 17% fee observed on one payment; actual fees may vary, so customers must check the final amount on the invoice. At 17% rounded to two decimals, the six-month total is 29,999.99 TZS. Card checkout is priced in USD (2 / 4 / 12 / 24) because TZS is not on the card on-ramp's fiat list. Renewals are manual.

Movies and series can be imported through Studio by choosing a local JSON file (up to 10 MB), entering a manifest URL, or pasting JSON. A manifest can contain both `movies` and `series` arrays; entries inherit their type from the array unless they specify `type`/`content_type`. Supported fields include `id`, `title`/`name`, `category`/`genre`, `country`/`region`, `poster_url`/`poster`/`thumbnail`, `description`, and `servers`/`links`/`streams`. It also accepts `stream_url`, `embed_url`, `source_url`, or `url`. Imports add or update up to 5,000 entries, and category filters appear for Movies and Series. Imported posters use the same cached artwork endpoint and thumbnail cards as live channels.

Poster URLs are fetched and cached by the server with a seven-day browser cache. Browser cards use lazy loading and asynchronous decoding to reduce initial page load. Poster, manifest, and stream URLs must be public HTTP/HTTPS URLs without embedded credentials.

The web prototype is **not ready for a public APK release**. Card and Bitcoin checkout with signed webhook handling are implemented but have not been tested with live credentials or deployed behind production HTTPS. The app still needs production authentication/deployment hardening, and catalog distribution rights must be verified. Treat any Android wrapper as an internal UI/device test only until licensed catalog access, security, payments, support, and Android TV/phone behavior are validated.

## BTCPay setup (Bitcoin rail)

Crypto-only, no custodian, no KYC. The rail is inert until configured: with `OVARA_BTCPAY_URL` empty the Bitcoin button does not render and only the card rail is offered.

1. Run BTCPay Server (self-hosted, or a hosted instance you control) and create a store. Set the store's default currency to TZS so invoices quote the same amount the app prices.
2. Create an API key with invoice read/write for that store, and a webhook pointing at `https://ovaraplus.com/api/webhooks/btcpay` subscribed to `InvoiceSettled`, `InvoiceProcessing`, `InvoiceExpired`, and `InvoiceInvalid`. Copy the webhook secret.
3. Set `OVARA_BTCPAY_URL`, `OVARA_BTCPAY_STORE_ID`, `OVARA_BTCPAY_API_KEY`, and `OVARA_BTCPAY_WEBHOOK_SECRET` in the ignored `.env`, then restart.
4. Use a watch-only wallet: BTCPay holds the xpub, signing stays on your own device. Sweep to cold storage on a schedule; never leave a balance on the server.

`OVARA_PAYMENT_RAILS` controls which buttons appear (`btcpay,paygate` by default). Remove a rail to hide it without touching code. Access is granted only by a webhook whose `BTCPay-Sig` HMAC-SHA256 matches the raw body and whose invoice maps to a stored order; duplicates are idempotent and browser redirects never grant access.

## Support address and mail

`OVARA_SUPPORT_EMAIL` (default `support@ovaraplus.com`) is the public contact. It is
returned by `/api/bootstrap`, rendered in the footer, and set as `Reply-To` on
verification and password-reset mail so replies reach a real mailbox instead of
the no-reply sender.

Outbound mail sends straight from the hosted mailbox, so `From` stays on our own
domain and is SPF-aligned and DKIM-signed by the provider. `scripts/switch-mail-relay.sh`
switches between `privateemail` (preferred, no Google), `local` (VPS Postfix
relay, which itself relays through Private Email, so also no Google), and `gmail`
(direct, fallback). See `docs/DNS-RECORDS.md` for the published DMARC record and
the relay DKIM key.

## PayGate.to setup (card rail)

Cards, Apple Pay, Google Pay, PayPal, Cash App and bank transfer, settled as USDC on
Polygon to our own wallet. PayGate.to needs **no account, no signup, no KYB and no
API key**, so there is nothing to register and nothing to get frozen. The rail is
inert until configured, and the Card button hides itself when it is not.

1. Get a free dedicated endpoint at `https://paygate.to/`. It is shown once — keep it
   secret, it is the only credential.
2. Point a checkout subdomain at it. `pay.ovaraplus.com` is an A record to this VPS
   and an nginx vhost that proxies to the endpoint, so the payer never sees
   `paygate.to` in the address bar.
3. Set `OVARA_PAYGATE_API_URL`, `OVARA_PAYGATE_CHECKOUT_DOMAIN`,
   `OVARA_PAYGATE_PAYOUT_ADDRESS`, `OVARA_PAYGATE_CALLBACK_BASE` and
   `OVARA_PAYGATE_CALLBACK_PUBLIC_KEY` in the ignored `.env`, then restart.
4. Run one real low-value card payment before enabling the rail publicly.

`OVARA_PAYGATE_PAYOUT_ADDRESS` must be a self-custodial `0x` address — PayGate pays
out on Polygon only, so a BTC address is rejected. Ours is derived from the same
BIP84 mnemonic as the Bitcoin wallet, at `m/44'/60'/0'/0/0`. The Card button stays
hidden until the address is valid.

Checkout mints a single-use receiving address per order and stores the order as
`pending`. Access is granted only by a callback whose `X-PayGate-Signature` is a
valid RSA-2048/SHA-256 signature over the callback URL plus its raw query string,
and whose order reference, coin and settled amount all match the stored order.
Duplicate callbacks are idempotent on `txid_in`. Browser redirects never grant
access. The provider takes its cut before forwarding, so a settled amount down to
90% of the order total is accepted; anything below that is treated as underpayment.

Card payouts land as USDC on Polygon, not BTC. The $2 weekly plan is below the
Polygon→BTC swap minimum, so small payments accumulate as USDC and are swapped in
batches.

## NOWPayments setup (dormant second card rail)

Kept in the code but off by default. It needs an account and KYB, which PayGate.to
does not, so it is only worth enabling if PayGate ever fails.

1. Create a NOWPayments account and complete KYB. The card on-ramp (Banxa) requires
   it before live card payments; crypto-only invoices work without it.
2. In **Account → API keys**, create an API key. In **Account → Payments → IPN**,
   set the callback URL to `https://ovaraplus.com/api/webhooks/nowpayments` and copy
   the IPN secret.
3. Set `NOWPAYMENTS_API_KEY`, `NOWPAYMENTS_IPN_SECRET` and `NOWPAYMENTS_PAYOUT_ADDRESS`
   in the ignored `.env` (or `NP.env`, which loads first), add `nowpayments` to
   `OVARA_PAYMENT_RAILS`, then restart. Never paste a secret into the browser or chat.
4. Run one real low-value card payment before enabling the rail publicly.

`NOWPAYMENTS_PAYOUT_ADDRESS` is our own BTC address and is sent on every invoice as
`payout_address`/`payout_currency`, so each payment settles straight to our wallet
instead of a NOWPayments balance. The Card button stays hidden until it is a valid
address — that is deliberate, because a rail that pays into their balance is not the
rail we want.

Checkout creates a hosted invoice priced in USD with a random server-generated
`order_id`, and stores that order as `pending`. Access is granted only by an IPN
callback whose `x-nowpayments-sig` HMAC-SHA512 matches the sorted-key JSON body and
whose order reference, paid status, amount and currency all match the stored order.
Duplicate callbacks are idempotent. Browser redirects never grant access. The
invoice endpoint has no idempotency key, so if a request times out the order is
marked `creation_unknown` — check the NOWPayments dashboard before retrying.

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
- The legacy `/api/demo/subscribe` route is disabled. Plan purchases use card or Bitcoin checkout; access is not activated until a verified webhook arrives. Plans allow up to four paired devices.
- Google and Apple sign-in are placeholders pending OAuth app credentials.
- Sign-in offers a checked-by-default “Remember me” option for 30 days. It stores only a hash of the random session token in SQLite, never the password; signing out revokes the remembered session. Sessions without “Remember me” remain in-memory and expire after eight hours.
- The server listens on all interfaces by default for LAN access. This prototype still needs production TLS, a durable session store, email service, and deployment hardening; do not expose it to the internet. Set `OVARA_HOST=127.0.0.1` to restrict access to the host machine.
- Channel artwork uses supplied logos without drawing title initials behind transparent images. Players request unmuted playback, but browsers can block audible autoplay until a user gesture; stream audio, codec, and uptime still depend on the authorized source. Compatibility transcoding sends VP8 video and Vorbis audio through separate MediaSource buffers. The player requires a source audio track and does not silently present video-only output as audio-enabled. HLS playback targets a slightly larger live buffer to reduce stalls; the app does not process payments or grant content rights.

See [PROGRESS.md](PROGRESS.md) for implementation status and the model handoff log.
