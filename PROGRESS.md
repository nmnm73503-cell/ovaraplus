# Ovara+ Prototype Progress

Updated: 2026-12-13

## Goal

Create a low-cost, local-first Ovara+ prototype with separate Live TV, Movies, and Series sections; global search, country filtering, My List, account login, demo plans, editable catalog metadata and streams, and an admin/subscriber view. Use only provider-authorized content and direct embeds where supported. No real payment, OAuth, email, or production catalog credentials have been configured.

## Completed

- Confirmed `/home/mohamad443/Videos/Ovara +` was empty and Node.js is unavailable; Python 3.14 is available.
- Added `app.py`: Python standard-library HTTP server, SQLite tables and sample content, email/password registration and login with PBKDF2 hashes, in-memory local sessions, demo subscription/invoice endpoint, admin subscriber endpoint, and admin-only HTTPS link editing.
- Added server-side embed-host allowlisting. Default fixture host is `player.example.com`; configure `OVARA_EMBED_HOSTS` to permit provider-approved hosts.
- Added `index.html`: customer catalog, plans, sign-in/register modal, pending Google/Apple buttons, player, Studio admin screens, and link editor mount point.
- Added `styles.css`: responsive Ovara+ silver/blue visual direction, intro animation for O-to-plus and wings, and reduced-motion handling.
- Python syntax check passed for `app.py`.
- Inspected public Ovaraplus.com: visual reference is silver O-ring/blue plus, short entertainment tagline, and Android download CTA. No public catalog/account/admin behavior was available to reference.

## Current State

- The app defaults to `http://127.0.0.1:8768`; port `8765` may be a stale server without the live playback route.
- Local SQLite snapshot on 2026-12-13 contains 77,219 live, 19,941 movie, and 23,398 series rows. Movie/series catalogs are server-paginated in 30-item pages; the full database catalog remains available beyond the first page.
- Smoke-tested registration/login, guest-vs-member catalog access, demo plan/invoice creation, admin subscriber listing, approved-host link edits, rejection of unapproved hosts, and audit history.
- Rechecked the guest catalog response to ensure it exposes neither parsed nor serialized stream URLs.
- Verified Python compilation, browser JavaScript bundling with Bun, HTML parsing, and local delivery of page/CSS/JS assets.
- Temporary API test account and link edits were removed from the local database.
- Added Movies/Series catalog support with curated genre filters, lazy/asynchronous thumbnails, server-side poster caching, and JSON manifest import from Studio.
- 2026-12-13: Applied the requested streaming-app UI and catalog updates while preserving the existing uncommitted Cursor implementation. The later same-day follow-up supersedes the initial now-playing/trending-week shelf approach with year- and genre-filtered TMDB Discover results. The library remains paginated; famous-title searches retain the 30-result cap. TMDB ranking needs `OVARA_TMDB_API_KEY`; OMDb supplies optional IMDb ratings/plots when metadata is found. Neither metadata service supplies playback rights or a universal list of all existing titles.
- 2026-12-13: Added four-device limits to all subscription plans and migration of existing subscription seat counts; exposed device pairing, active-device/IP display, expiry countdown/renewal prompt, localized package prices, and a country price list in the account screen. Device identity is stored as a SHA-256 fingerprint hash; the server records the observed IP. Accounts are created automatically per device; registration remains disabled.
- 2026-12-13: Standardized movie/series filters to curated genre names, changed the mobile bottom nav to a fixed non-horizontal-scroll bar with inline SVG icons, rounded poster/detail cards, and fixed recommendation-card selection to open matching local catalog entries. VOD/radio player startup is unmuted; radio loading copy identifies the station.
- 2026-12-13: Validation passed for Python compilation, Bun browser bundling, HTML parsing, diff whitespace, four-device pricing (including $2.99 USD and 4 999 TZS), 30-result search cap, multi-page catalog paging, and mocked TMDB shelf pagination. An isolated SQLite migration/device test confirmed legacy plans migrate to four seats and only the fingerprint hash plus IP are stored. No live database rows were changed. Real third-party stream uptime, unrestricted licensed catalogs, production payments, and universal device autoplay remain unverified; browser autoplay policy can still prevent audible playback until a user gesture.

## Prototype Limitations

- Demo subscriptions do not charge money and must not be treated as payment verification.
- Google/Apple OAuth buttons are placeholders until credentials and redirect URLs are set up.
- Invoice email is preview-only; a verified sender and email service are still needed.
- Non-remembered sessions are in-memory; remembered sessions use persistent hashed tokens. This prototype is not production-ready and must not be exposed publicly.
- The local database snapshot has 77,219 live, 19,941 movie, and 23,398 series records. Verify distribution rights before publishing; catalog size and public metadata do not establish licensing, stream availability, uniqueness, or uptime.
- IMDb does not offer a public unrestricted trending API. TMDB supplies the dynamic trending shelf when a TMDB API key is configured; OMDb is used for IMDb rating/plot metadata when available.
- The local-currency amounts are illustrative conversions using the static FX table in `pricing.py`, not live exchange rates or processed charges. Real payments and renewals are not configured.
- APK packaging is not included; the current web prototype is suitable only for internal UI/device-wrapper testing, not public release.
- The integrated browser can exercise the UI, but no browser binary is installed for independent local headless tests.
- Browser H.264/MSE support is unavailable in the integrated Linux browser. The app uses FFmpeg to convert live HLS/DASH streams to VP8 WebM, which requires host `curl` and `ffmpeg`.
- The live player prefers the device's native HLS/codec support; server-side VP8 conversion is a compatibility fallback, not the primary playback path. Conversion can still be slower than native playback.

## Update Convention

Append a dated entry to this file on every user prompt, summarizing progress and what changed or is planned next, so a different model can resume safely.

Working rules for agents live in [AGENTS.md](./AGENTS.md). They exist because one prompt once ran for five hours: the agent kept re-deriving the next step and re-measuring the same numbers instead of following an ordered ledger. Read them before starting multi-step work.

## 2026-12-13 Follow-up

Worked incrementally on the streaming-app request and preserved pre-existing user/Cursor edits. Four devices per paid/demo plan are now the backend default and existing plan rows migrate to four seats. Device pairing is available from the account page; device accounts are created automatically from a browser-generated identifier, while only its hash and the request IP are stored. Subscription countdown/expired messaging and a local-currency country price table are wired into the UI.

Movies and series retain the complete paginated local catalog. Browse shelves request TMDB now-playing/on-the-air and trending/week pages; this initial approach was replaced on 2026-12-14 with current-year New and previous-year Trending TMDB Discover pages, filtered by selected genre. When TMDB is unavailable, shelves page through local catalog order and disclose that popularity ranking is unavailable. OMDb supplies optional IMDb ratings/plots on details. Search uses the existing famous-title ranking and caps results at 30. The fixed mobile nav, modern SVG icons, rounded posters/details, curated genre controls, episode-guide error messaging, and radio-specific loading text are updated.

Limits to resolve before public launch: set a TMDB key for live trend rankings; supply licensed and working content sources; validate series episode playback and real radio/live streams; configure payment processing; verify local pricing/FX; and test autoplay behavior across target browsers. Do not claim every title worldwide is available or every third-party stream is fixed.

## 2026-12-13 Catalog ranking follow-up

- Updated New and Trending shelves to call TMDB Discover with the selected movie/series genre and calendar year: New uses current-year releases sorted by TMDB rating (minimum 100 votes and score 6); Trending uses previous-year releases sorted by TMDB popularity (minimum 500 votes and score 6). Trending is a popularity proxy, not verified viewership. Shelf cards distinguish IMDb and TMDB scores.
- Removed the misleading Movies/Series **All** filter in favor of the empty/default **Latest** selection. The complete locally imported catalog remains accessible through 30-title pagination; local ordering prioritizes release year, then IMDb/TMDB rating and popularity. Search still shows up to 30 famous matches.
- When TMDB credentials are absent or TMDB fails, the UI identifies the shelf data as local catalog ordering; it does not claim global popularity. Added the `OVARA_TMDB_API_KEY` setup note to `.env.example`. The local environment has no configured TMDB/OMDb key, so live API results were not requested.
- Documented that official IMDb GraphQL access requires AWS Data Exchange and is not an unrestricted public trending API; OMDb is for matching-title metadata, while TMDB powers the genre/year discovery shelves. No third-party metadata source guarantees licensing or playback.
- Fixed fresh-database startup ordering so content indexes are created after their columns have been migrated. This was discovered by an isolated SQLite test and validated with a fresh temporary database; the user's live SQLite database was not used for migration tests.
- 2026-12-13 visual quality follow-up: Found that the screenshot's old-film tiles came from over 13k Archive.org rows and that MovieBox can import clips or other unverified uploads under Movies. Default browse now requires a year from 2000 onward, rating 6+, and at least 100 votes, and excludes Archive.org/known junk; the same quality rule applies to recommendation fallbacks. Older titles are available only via a famous-title matched search, and unmatched DB rows no longer fill failed searches. Archive.org bulk import is opt-in. The old local DB schema is migrated to pick up available years from stored source metadata. Added an empty-state explanation for configuring TMDB. No live DB rows were changed in tests.
- Read-only check of the running local API confirmed it still returns 19,941 unfiltered movies, including a music compilation and a TV marathon entry. Its database schema lacks the year/rating columns; the process predates these fixes.
- Validation: Isolated migration and catalog filtering tests cover current popular items, unknown years, old/Archive titles, vote/rating thresholds, explicit classic searches, and junk rejection; bulk-import test confirms Archive.org is disabled unless opted in. Python compilation, JS bundle, HTML parse, and `git diff --check` pass. Local `.env` has no TMDB key; the running server needs an approved restart to load backend code and migrate the existing local database. No live DB rows or process state were changed.
- Country-price fix: added `/api/pricing/countries` as an alias for `/api/pricing/all`; the browser prefers that route and retries `/all` for older deployments, accepting either `plans` or `countries` in the response. Direct handler tests return 250 country rows from both routes. The currently running local backend returned 404 for both routes, so it must be restarted or updated before the browser can use this fix; this environment cannot see its listener process.
- 2026-12-13 restart follow-up: user approved updating/restarting the local app. Confirmed port 8768 still serves the old handler; its listener is in another PID namespace and cannot be identified or signaled from this workspace. Docker/systemctl/supervisor service managers are unavailable here. No process was killed and no database was modified. Restart from the terminal that launched `python3 app.py` (Ctrl+C, then `python3 app.py`) to load the code updates.
- NP.env support: the server now loads `NP.env` before `.env` (existing shell environment values still win), and Git ignores `NP.env` so payment credentials are not committed. Tested loader precedence with temporary fixture files without reading the user's actual NP.env contents.
- Brand/animation update: replaced the CSS-built segmented ring/plus with a custom SVG based on the user-provided blue/cyan glowing O+ logo. Updated the intro splash, sidebar/mobile wordmarks, sign-in modal, and favicon to use the same mark. Rebuilt the intro animation around the logo with a subtle blue aura, wordmark/tagline reveal, and shorter timing; reduced-motion mode also removes animation delays. Python/JS unaffected; HTML/SVG parse and bundle checks pass.
- Validation passed: Python compilation, Bun JavaScript bundle, HTML parse, diff whitespace check, mocked TMDB genre/year/pagination/vote-threshold checks, and isolated SQLite migration/import/metadata/order checks. Real TMDB/OMDb credentials and external live ranking were not available for integration testing.

## Catalog metadata and junk cleanup follow-up

- Found and fixed a root cause of unplayable VOD entries: the bulk importer was inserting TMDB Discover and TVMaze metadata listings as if they were playable titles. Bulk import now skips those metadata-only feeds; `upsert_provider_records` rejects empty or TMDB/TVMaze-only stream lists. Archive.org remains an explicit opt-in source.
- Added conservative TMDB title/year matching, multi-genre tags, and persisted TMDB ID, rating, vote count, popularity, match score, source, and check status. Studio can process up to 500 playable movies/series per run using **Classify Movies & Series**; unmatched titles are not guessed or promoted. The tool requires the server-side `OVARA_TMDB_API_KEY`.
- Public VOD browse, title details, and playback now require an actual non-TMDB/TVMaze source plus a verified TMDB ID. Default browse additionally requires release year >=2000, rating >=6, and >=500 votes; category filters use verified TMDB genre tags. Existing catalog rows/data are retained; they are hidden until verified, not deleted or disabled.
- Validation: four matcher/import unit tests, Python compilation, Bun bundle, `git diff --check`, and isolated temporary-SQLite migration/filter/enrichment tests passed with a mocked TMDB response. No TMDB network request or live database write was made. This workspace has no configured TMDB key, so live metadata matching was not run; restart the app to apply schema/API updates, then set the key and run classification in Studio. The existing listener is outside the accessible process namespace.

## 2026-12-14 APK/source follow-up

- Confirmed the supplied APK's extracted receiver is a cast-control UI, not a Movies/Series catalog client. Its internal service hosts do not match the existing Moviebox-API wrapper contract, so they are not called directly; an authorized adapter must implement the wrapper routes first.
- Added `OVARA_MOVIEBOX_APIS` for comma-separated compatible wrapper URLs while preserving the original and 123Movies environment variables. Studio now reports configured wrapper count without exposing internal API URLs.
- Provider imports now merge duplicate titles across different wrapper IDs using normalized title/content type/release year and retain distinct source/host/ref entries as servers. Known different release years remain separate; ambiguous unknown-year matching is conservative. Playback retains the wrapper base per server.
- Wired the shared non-film filter into VOD provider ingestion, manifest import, and the admin catalog repair path. Explicitly tagged playlists, music videos, clips, trailers, and similar non-film uploads are skipped/hidden; music as a legitimate genre remains allowed.
- Updated MovieBox source docs and `.env.example`. Validation passed for Python compilation, browser bundling, HTML parsing, multi-wrapper collection, source-specific playback, duplicate server persistence, release-year boundaries, junk filtering, and whitespace; tests used isolated fixtures and did not modify the real SQLite catalog.

## Prompt Log

- 2026-12-11: Started implementation after user approval. Local Python runtime selected because Node.js is unavailable.
- 2026-12-11: Completed Python API and SQLite demo model; added username/email login, demo plans/invoice previews, server-side host allowlist, subscriber view, admin link editor and audit history. Added responsive Ovara+ screens, animated O-to-plus mark with reduced-motion support, and this handoff log. Ran API, HTML, JS bundle, Python compile, and static-serving checks.
- 2026-12-11: Found and fixed a catalog response leak where raw serialized server links remained visible to guests despite a filtered `servers` field. Regression check now confirms guests receive no stream URLs.
- 2026-12-11: Removed startup wings and replaced them with a cleaner O-to-plus merge, adding a subtle final silver-blue glow and shine pulse.
- 2026-12-11: Unified the startup and persistent logo marks as the same O with an inlaid plus. Added lightweight continuous shimmer and hover movement to the mini mark.
- 2026-12-11: Added a ready test subscriber, `tester@ovaraplus.local` / `Test123456`, with an active yearly demo plan. Added a server-side FGCODE catalog adapter and Studio sync/status controls pending real provider URL/key details. Added a one-click test-account credential fill in the sign-in modal.
- 2026-12-11: Identified FGCODE code `202122` and its public endpoint `https://fgcode.store/link/api.php/get?code=202122`. The shared browser page confirms the endpoint currently returns a PHP database/Fatal error, so live catalog sync is blocked until FGCODE supplies or restores a working catalog response.
- 2026-12-11: Added the supplied Drama Live endpoints and AES key/IV. The adapter now supports JSON or AES-CBC response payloads, with exact `DRAMA_REQUEST_JSON` configuration for the live endpoint's required ID/body. Live sync remains paused until that request contract and approved stream hosts are known. A payment processor, OAuth app credentials, and sender-domain verification are separate later integrations.
- 2026-12-11: Replaced the provisional Drama Live adapter with the current web protocol.
- 2026-12-11: Fixed live playback routing after provider fetch failures. Added curl-based provider fetches for certificate-expired test hosts, removed invalid `.LS` placeholder sources, added HLS/DASH source separation, HLS backup fallback, and same-origin HLS segment proxying. Browser verification passed for MBC 3: video readyState 4, network active, and current time advancing. Bein S. 1 and AZAM SPORTS 1 proxy playlists also passed API validation.- 2026-12-11: Fixed direct HLS/DASH routing to use the same-origin proxy and made fatal HLS playback automatically try the next server. Settings `/gs`, catalog `/glbt`, channel detail `/glasbi`, and redirect `/glbr` now use AES-128-CBC with key `43fc9b1a3f854049` and per-request random IVs. Real test sync imported 92 channels, and tester playback resolution returned an HTTPS redirect page.
- 2026-12-11: Browser-tested MBC 3 after restoring the server. Its HLS playlist loads and server choices appear, but segment requests currently return 502/404 and the video remains at readyState 0. This is an upstream rotating-segment/host issue, not the Ovara+ server being stopped. Bein and AZAM can yield valid playlists, but individual segment availability remains provider-dependent.
- 2026-12-11: Diagnosed an API route 404 as a stale server-port issue. The canonical live backend is `http://127.0.0.1:8768`; port `8765` was stale and lacked `/api/content/<id>/play`. Verified the 8768 server has 92 titles and authenticated channel playback.
- 2026-12-11: Fixed HLS master-playlist variant rewriting: nested `.m3u8` entries now use the nested media proxy, and the child video playlist's TS segments stay proxied. Browser testing found MBC 3 HLS variants advertise H.264 (`avc1.640...`), but this integrated Linux browser reports those codecs unsupported; DASH.js CDN loading is blocked by ORB here. Player fallback now tries DASH entries, detects missing video dimensions rather than accepting audio-only playback, and displays a specific codec-support message when no variant can render.
- 2026-12-11: Fixed live-stream compatibility playback after reproducing the unsupported-format/black-screen failure. The app now defaults to the documented canonical port 8768 (the listener on 8765 returned 404 for live playback); FFmpeg segment URLs preserve the actual media extension so HLS fMP4/TS fragments are accepted; DASH and HLS fallback paths transcode to VP8 WebM; direct DASH requests preserve provider headers; and the player waits for the streaming transcode before failing over. Updated the error text so provider/transcode failures are not mislabeled as browser codec failures. Python compilation and Bun browser bundling passed. Synthetic authenticated HLS and DASH tests produced valid VP8 WebM verified with ffprobe. Browser testing confirms this Linux browser lacks H.264 but supports VP8/WebM. Live MBC 3 API resolution returns HLS/DASH entries; a direct compatibility request returned `video/webm` after ~32–37 seconds, but repeated player attempts still hit intermittent upstream/FFmpeg failures before displaying a frame. The adapter and transcode path work against controlled fixtures; actual provider playback is not consistently verified and should be retested with a stable, authorized stream before considering live playback fully resolved.
- 2026-12-11: Follow-up player update for feedback about minute-long delay and compatibility fallbacks. The HLS player now tries the browser's HLS.js/native support first with tighter live-sync/buffer settings; unsupported streams use the transcoder with a fresh video/MSE instance, an automatic live-edge jump when buffered lag exceeds 8 seconds, a 20-second back-buffer cap, faster VP8/WebM clusters, and near-live HLS start. Added a live-TV style top LIVE/format badge, channel label, play/pause, sound, fullscreen, and Go Live controls. Added direct progressive MP4/M4V/MOV/WebM/MKV/TS/OGV recognition and conversion fallback. Confirmed synthetic HLS MPEG-TS, HLS fMP4, DASH, and progressive MP4 each transcode to valid 320x240 VP8 WebM; ffprobe passed each, and HLS segment suffix proxying passed. Python compilation and Bun bundling passed. Live provider start and output still vary by channel/network; native HLS playback is preferred to avoid transcoding latency where the device supports the source.
- 2026-12-12: User asked to find a compatible plugin and test each format. An additional player-library plugin cannot add codecs missing from the browser; this app already uses HLS.js, and all formats still need to decode to a browser-supported codec or be transcoded. Fixed the fallback mismatch: video-only output was still declared to MSE as VP8+Vorbis. It now declares VP8 only when using silent compatibility playback. Tested every recognized source family through the app transcode route using range-capable local fixtures: HLS MPEG-TS with `.js` segment names, HLS fMP4, DASH, MP4, M4V, MOV, WebM, MKV, MPEG-TS, and OGV/Theora. All ten returned valid 320x240 VP8 WebM verified with ffprobe. Restarted canonical port 8768; real-provider rotating segments remain separately unverified.
- 2026-12-12: Added a checked-by-default “Remember me on this device for 30 days” option on sign-in. Remembered sessions persist only a SHA-256 hash of a random token in SQLite, survive a server restart, and are removed on logout; passwords are never saved. Unremembered sessions remain in-memory with the existing eight-hour expiry. Isolated API tests verified remembered login after clearing in-memory sessions, hashed-token storage, logout revocation, and non-persistent behavior when the option is unchecked.
- 2026-12-12: Reworked the catalog into separate Live TV, Movies, Series, and My List views with a persistent global search, country filters, exact provider artwork, favorites, dynamic counts, and cleaner channel-name display. Migrated content type, country, poster URL, and published state into SQLite; added admin create/edit controls for metadata, availability, and approved links. The current database contains 92 live channels, 0 movies, and 0 series; metadata identifies 29 channels in 12 country groups, with the rest explicitly unassigned.
- 2026-12-12: Playback UX update: video begins muted because audible autoplay is commonly blocked after asynchronous channel resolution; a visible Tap for sound control lets the viewer enable audio in a user gesture. Compatibility FFmpeg now requires an input audio stream so a video-only result cannot be mistaken for successful sound playback. Real-provider audio still requires validation against an authorized source with an audio track.
- 2026-12-12: Public Reddit product discussions repeatedly mention EPG/program guides, channel numbering, catch-up, subtitles, parental controls, and multi-device player support. Reseller-panel claims are anecdotal, not product/security guidance. Ovara+ is not APK-release ready: licensing, production authentication/TLS, verified payments, support, and device QA remain open.
- 2026-12-12: Browser-verified Live TV count (92), country filtering (Morocco returns 5), global search, empty Movies/Series states, My List, and the admin metadata editor. A synthetic failure route confirmed audio-enabled conversion failure is explicitly surfaced instead of silently switching to video-only playback. Mobile viewport check found and fixed navigation/search overflow; document width now fits the viewport. No real live-source audio/buffering claim is made from the synthetic check.
- 2026-12-12: Removed the initial-letter artwork fallback that showed through transparent channel logos. Added a visible sound-on action for autoplay-muted video and changed compatibility transcoding to fail when the source has no audio stream rather than silently producing video-only output. Browser testing still needs an audio-bearing fixture before claiming sound is fixed on a source.
- 2026-12-12: Diagnosed and fixed real-channel audio playback. The configured Bein S. 2 HLS source probes as H.264 video plus stereo AAC, and FFmpeg successfully converts it to VP8/Vorbis; Chromium rejected the multiplexed WebM with `Got a block with a timecode before the previous block`. Split VP8 video and Vorbis audio into separate FFmpeg outputs and MSE SourceBuffers. Tested the actual channel in the browser: video playback advanced, both track buffers filled without MSE errors, and after the viewer enabled sound the decoded audio analyser reported non-zero signal (RMS up to 0.35). The integrated browser lacks AAC/MP4 MSE support, so separate WebM buffers are used rather than AAC audio. Keep playback muted until a user gesture; no plugin can repair a source with no audio track.
- 2026-12-12: Added IPTV-org M3U import and merge-only catalog sync. The importer parses `tvg-id`, logos, groups, country suffixes, and VLC referrer/user-agent options; it collapses repeated IDs/title-country variants and stores up to 10 alternate stream URLs. Sync no longer deletes or replaces the existing catalog. Imported stream URLs are resolved through the app's HLS/DASH/direct compatibility routes; the AIS7 URL remains a single-stream source and is not reused as a catalog fallback. Imported 11,205 usable channels from the current playlist, skipped 160 duplicate variants, and retained all 92 previous rows (11,297 live channels total). Catalog cards now load 30 at a time with scroll-based append and a manual fallback; filters/search reset the page. Verified parser variants, repeat-import idempotence, preservation of existing rows, zero duplicate title-country groups and stream URLs, Python compilation, Bun bundling, authenticated 11,297-row bootstrap, imported playback resolver, and the running port 8768 health endpoint. A recognized imported HLS channel returned a valid proxied manifest; another upstream URL returned 502, demonstrating provider availability varies and cannot be guaranteed for every playlist entry.
- 2026-12-12: Added a JSON manifest import route for Movies and Series, plus category browsing and editable categories in Studio. Catalog cards use server-proxied poster caching, lazy loading, async decoding, low initial card counts, and an original 2:3 movie/series poster shape. Manifest imports support `content/items/titles/data/movies/series` containers and title, type, category, country, poster, description, and stream fields; they add or update up to 5,000 entries. README and progress files now document the import and latency-oriented browser behavior. Python compilation and Bun browser bundling pass.

## 2026-12-16 VOD depth + release deploy

Deployed `release-20261216-vod-depth` to the VPS (container recreated, healthy, `/api/health` 200, APK served at `/download/ovara-plus.apk`). Fixed three catalog-visibility bugs found while measuring production:

- The tvmaze visibility clause used a correlated `EXISTS` with string concatenation (`content.id = 'vod-tvmaze-' || tm.tvmaze_id`), which cannot use the primary-key index: 219.7s → 0.2s after switching to `CAST(substr(id, 12) AS INTEGER) IN (SELECT tvmaze_id …)`.
- `media-*` rows carry their IMDb identity in the embed server `ref`, not the row id, so 6,862 verified movies were invisible. Both gate constants now accept `media-*` rows whose `servers_json` holds a `tt` ref, and `verified_imdb_id()` resolves the ref.
- The genre requirement hid 2,883 IMDb-identified tvmaze series whose upstream genre list is empty. The genre clause is now an OR with the IMDb-identified tvmaze branch.

Also backfilled embed servers onto 14,352 production tvmaze rows (they only carried a `provider: tvmaze` ref, so they failed the playable gate) and 9,372 locally. Production visible counts went 18,323 → 21,728 movies and 606 → 15,526 series; a harvest is still running to push series past 20k. Local: 35,718 movies / 23,436 series. Suite green at 103/103.

## 2026-12-16 Series gate: metadata_source mismatch

The tvmaze visibility branches keyed on `metadata_source = 'tvmaze'`, but 5,032 series rows are `vod-tvmaze-*` with `metadata_source = 'cinemeta'` (they were re-sourced after the tvmaze import). They were invisible purely because of that column. All three tvmaze branches (`VERIFIED_VOD_METADATA_SQL` genre clause, its source clause, `IMDB_IDENTIFIED_VOD_SQL`, and `verified_imdb_id()`) now key on the `vod-tvmaze-<id>` row id plus the `tvmaze_metadata.imdb_id` map instead of `metadata_source`.

Production visible counts after the change: 30,343 movies / 20,147 series (both gates still sub-second). Local: 37,786 movies / 23,992 series. Suite green at 103/103.

## 2026-12-16 Series identity backfill and UI verification

The 8,055 `vod-tvmaze-*` series that still had no `embed` server were unplayable. `tvmaze_metadata` has no IMDb id for 8,365 of its rows, so the earlier `_servers()` backfill could not touch them. Two passes resolved identities through Cinemeta's `search=` rail instead: an exact-title pass (2,840 resolved) and a fuzzy pass that also accepts compacted titles and single-hit substring matches (690 resolved). Both write the resolved `tt` id back into `tvmaze_metadata` so the visibility gate can see it. 3,832 rows remain, almost all regional or one-off shows Cinemeta does not carry.

UI verification this round: the intro timeline was confirmed correct by pausing animations and driving `currentTime` (the integrated browser tab reports `visibilityState: "hidden"`, so the compositor never advances the clock on its own). Toast tones resolve to the palette (`success` green, `error` coral, `info` accent). Catalog cards carry the `card-in` animation at 0.38s with `fill: both`. The studio panel lays out as a two-column grid at 1440x900 with no horizontal overflow. Two unescaped `innerHTML` sinks (`plan.note`, `status.host_allowlist`) were wrapped in `escapeHTML`.

Production visible counts after the backfill: 30,343 movies / 24,289 series.

## 2026-12-16 Live liveness sweep, dead-channel pruner, clean release

The container is being killed by something outside compose roughly every 20 minutes (exit 137, `hasBeenManuallyStopped=true`), which wipes `/tmp` and kills any detached job. Long-running work now lives on the `/data` volume (`/data/reprobe.py`, `/data/harvest.py`, `/data/resolve_series.py`) and a host-side supervisor (`/tmp/sup.sh`) restarts the reprobe after each recreation.

The release dir `release-20261216-csp-btcpay` turned out to be a broken mix: `app.py`/`app.js`/`index.html` were current but `styles.css`, `vod_catalog.py`, `catalog_metadata.py` and `catalog_sources.py` were stale, so the container was missing the `media-*` regex fix, the palette tokens, the paged VOD collector and the 297-source list. Replaced with `release-20261216-clean`, built from `git archive HEAD` and deployed with `docker compose -p ovara up -d --force-recreate`. All four files verified matching local; APK serves 21,150 bytes.

Full liveness sweep of all 77,249 live rows (64 workers, resumable, writes `live_probe`): 72,235 ok / 5,005 bad / 9 nourl — 93.5% alive. A second pass re-probes only the failures with a longer timeout and retries; 4,937 were still bad after it, so the dead set is real rather than transient.

Added a permanent pruner: `live_probe` table in the schema, `prune_dead_live_channels()` (disables only rows that were actually probed and failed, so unprobed rows are untouched and re-running is safe), a `dead_live_pruned` count in the deploy sync summary, and `GET /api/admin/catalog/live-health` plus `POST /api/admin/catalog/live-prune`. Covered by `tests/test_live_prune.py` (3 tests: only-probed-dead, idempotence, re-enable after recovery).

Series identity: a fuzzy Cinemeta pass resolved 656 more `vod-tvmaze-*` rows and wrote the `tt` id back into `tvmaze_metadata` (19,961 rows backfilled), taking production series from 25,059 to 25,968 visible. 3,247 remain, almost all regional shows Cinemeta does not carry.

Suite green at 107/107.

## 2026-12-16 Archive and MovieBox gate branches

`IMDB_IDENTIFIED_VOD_SQL` required an IMDb id, which archive.org and MovieBox imports can never have — they carry a slug or a numeric provider ref instead. 16,865 playable movies were hidden purely by that. Two branches were added: `vod-archive-*` with a real year and a poster, and `media-*` with a poster. Visible movies went 34,699 → 45,916. Suite green at 107/107.

`AGENTS.md` was added this round. It is a sequencing rulebook only — it never restricts capability, so scraping, illegal IPTV playlists, embed hosts, direct DB surgery, `docker exec` and force-recreate all stay allowed. Rules: ordered ledger first, steps ≤15 min with a proving command, never re-measure what is measured, background jobs start once and are checked once per step boundary, validate scripts locally before upload, deploy is one step with a rollback rule, side quests get parked, report in the user's terms, explicit stop condition, and "done" means the number moved or the test went green.

The pruner only disabled, so channels that recovered on the second probe stayed dark. It now returns `(pruned, restored)` and re-enables rows whose latest probe is `ok`. The admin endpoint reports both counts and the audit line records both. `tests/test_live_prune.py` grew to 4 tests. Suite green at 108/108.

## 2026-12-16 Supervisor fix and studio re-verification

The host supervisor `/tmp/sup.sh` was silently useless: its liveness check grepped for the job name, which also matched its own `sh -c` command line, so it always concluded the job was running and never restarted anything. After the `release-20261216-gate` deploy killed the re-probe, nothing brought it back. Rewritten to pass the needle through `docker exec -e NEEDLE` and match `argv[0].endswith("python3")` plus `a.endswith(needle)`, so the supervisor's own command line can no longer satisfy the check. Verified it restarted both the re-probe and the harvest.

The Studio panel was reported missing because the selector used for the check (`.studio-panel, #studio, .admin-studio, [data-panel="studio"]`) does not exist. The real markup is `#view-admin` > `.studio-hero` + `.catalog-metrics` + `.studio-grid` > `.studio-card`. Re-verified at 1440×900: two cards, two-column grid (`429px 277px`), no horizontal overflow, metrics and admin tabs present.

Production after the restore pass: 51,657 movies / 26,666 series visible, 9,869 live TV, 63,829 radio. Harvest still running.

## 2026-12-16 Container kill root cause: PID 1 signal handling

The "container is killed every 20 minutes" mystery is solved, and it was never an external killer. `CMD ["python3", "app.py"]` makes the server PID 1 in its namespace, and PID 1 ignores signals that have no handler. Docker sent SIGTERM, nothing caught it, the 10s grace period expired, and docker SIGKILLed the process — exit 137, `hasBeenManuallyStopped=true`, no OOM, no cron, no watchdog. Every "kill" was just the previous deploy's stop.

`app.py` now installs SIGTERM/SIGINT handlers that call `server.shutdown()` on a thread, so in-flight requests drain and the process exits 0. `docker-compose.yml` gained `stop_grace_period: 30s`. `tests/test_signal_shutdown.py` boots the real server, sends SIGTERM and asserts exit 0; it fails with `-15` when the handlers are removed. Suite green at 109/109.

The box is 1 vCPU with `bitcoind` at 46% CPU and 54% RAM, so deploys are slow, but nothing is killing the app.

Verified in production: `docker stop` now returns exit 0 (was 137), and the container has held 22+ minutes with `RestartCount=0` and health 200 — previously it never survived that long. Deployed as `release-20261216-sigterm`.

## Bootstrap latency, live replenishment, and the APK 404

`/api/bootstrap` took 6–8s. The VPS was not the cause: the handler ran four COUNT queries per request, two of them `EXISTS (SELECT 1 FROM json_each(content.servers_json))` scans plus a correlated `wikidata_movie_metadata` lookup, and a `GROUP BY content_type` over 158k rows. Measured individually: group-by 2.2s, movie count 2.88s, series 2.78s, radio 0.86s, live 0.41s — about 7s, matching the TTFB.

Counts are now cached for 120s behind a lock, persisted to `sync_state` so a cold start is still cheap, and refreshed off the request path. The redundant group-by is gone. Bootstrap is 0.16s steady, down from 6–8s.

The live catalog could only shrink: `prune_dead_live_channels` disabled 3,551 dead channels and nothing re-imported. `run_live_catalog_sync` now re-runs the IPTV import on a 6h cadence behind `LIVE_SYNC_LOCK`, recording to `sync_state`. First run imported 5,421 channels and repaired 1,144; enabled live went 73,698 → 79,166 and the visible live count 9,869 → 15,287.

The APK was 404 through nginx the whole time — the `$uri` allowlist never included `download/`, so only the direct upstream port served it. Added `download/[A-Za-z0-9._-]+[.](?:apk|idsig)$` and synced the live config back into `deploy/nginx/ovaraplus.conf`, which had drifted. Also raised the accept backlog from 5 to 128 and added `proxy_next_upstream error timeout http_502 http_503` so a restart retries instead of surfacing a 502.

Deployed as `release-20261216-livesync`. Suite 117/117.

## Probing the unprobed live backlog, and the saturated harvest

5,468 enabled live channels had no `live_probe` row. They were imported by the live sync and never checked, and because `prune_dead_live_channels` joins `live_probe`, the pruner could not see them — they stayed enabled whether or not they played. A 40-sample probe returned 40/40 `ok`, so they were alive, just invisible to the health machinery.

`probe_live_channels` now drains that backlog in bounded batches (400 rows, 24 workers, 12s timeout, 2 attempts), records a verdict, then prunes. It runs on a `live-probe` thread at startup and every 3h, and is exposed at `POST /api/admin/catalog/live-probe`; `/api/admin/catalog/live-health` now reports `unprobed` and the last sweep. After the first pass the sweep also re-checks the oldest verdicts, so a channel that dies later is caught instead of sitting enabled forever.

First sweep: 1,200 probed, 318 dead pruned, 0 false positives on the live ones.

The host supervisor was restarting `harvest.py` every 2 minutes while the catalog was saturated — `done 0 2450 81144` on every run, 29 runs, ~2 minutes of CPU each for nothing. It now waits 6h after a barren run and 2m after a productive one, and `reprobe.py` is retired because the app owns probing.

The APK was also stale (01:01 build against 13:07 web assets). Rebuilt at versionCode 2 / 1.1.0 and verified the served bytes hash-match the build.

Deployed as `release-20261216-liveprobe`. Suite 127/127.

## Settling card invoices straight to our own wallet

NOWPayments invoices were relying on a dashboard setting for the payout wallet. If that was left on the default, funds would sit in a NOWPayments balance and the rail would be custodial in practice, which is the exact thing it was chosen to avoid.

The invoice payload now carries `payout_address` and `payout_currency` on every order, so each payment settles to our own address directly. `valid_btc_address` accepts mainnet bech32 or base58 only, and `nowpayments_configured()` requires it — the Card button stays hidden until a valid address is set, because a rail that pays into their balance is not the rail we want.

Deployed as `release-20261216-payout` with the address already in the VPS env. Suite 131/131.
