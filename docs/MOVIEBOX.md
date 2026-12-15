# MovieBox / Moviebox-API in Ovara+

Ovara+ imports **movies and series** from one or more compatible, authorized [**Moviebox-API**](https://github.com/faisaljs/Moviebox-API) wrapper instances. Each wrapper must provide the routes Ovara+ consumes (`/home`, `/home/all`, `/movies`, `/tv-series`, `/search`, and `/api/stream/{subject_id}`). Configure only sources and streams you are authorized to distribute.

## Fastest: Docker (both services)

```bash
docker compose up -d --build
```

Open `http://127.0.0.1:8768`. Moviebox-API runs on port **8000**; Ovara+ syncs **automatically in the background** on startup (can take a long time for large catalogs). Movie/Series counts in the nav update as titles are imported; browse with **server-side paging** (millions of rows are supported in SQLite).

## 1. Run the wrapper API manually

```bash
git clone https://github.com/faisaljs/Moviebox-API
cd Moviebox-API
pip install -r requirements.txt
MOVIEBOX_BIND_HOST=127.0.0.1 python main.py
```

Default base URL: **`http://127.0.0.1:8000`** (check `/docs` for routes).

## 2. Configure Ovara+

In **`.env`** (see `.env.example`):

```env
OVARA_MOVIEBOX_API=http://127.0.0.1:8000
OVARA_MOVIEBOX_REFERER=https://mzfi.me/
# Optional extra compatible wrapper bases, comma-separated:
# OVARA_MOVIEBOX_APIS=http://127.0.0.1:8001,https://your-authorized-wrapper.example
# Optional: slower full sweep (a–z search pages)
# OVARA_MOVIEBOX_SEARCH_SWEEP=1
# OVARA_MOVIEBOX_SWEEP_PAGES=2
```

Restart Ovara+: `python3 app.py`

## 3. Import catalog

**Studio → Sync MovieBox** (or wait for deploy auto-sync when `OVARA_AUTO_SYNC_ON_DEPLOY=1`).

Titles from all configured wrappers are merged by normalized title, content type, and release year. A matching title is stored once, with each distinct wrapper/host/subject reference retained as a playback server (up to 10 servers per title). Playback calls the server's own wrapper at `GET /api/stream/{subject_id}` when you press Play. If titles have different known release years, they stay separate; an unknown year can match only when the title has one unambiguous existing entry.

The supplied APK's extracted receiver UI is a cast-control surface, not a catalog API client. Its embedded service hosts do not implement this wrapper contract, so Ovara+ does not send wrapper requests to those hosts. Add an authorized adapter that implements the documented routes before configuring any other API.

Movies and series are browsed in server-side pages of 30. Public browsing requires both a saved playback reference and an IMDb identifier from an exact Wikidata movie or TVmaze series match; a saved reference does not guarantee a working stream. Unmatched records remain stored for review. The first 50 pages reserve space for titles from 2000 onward; search can find older identified titles. New and Trending stay empty until the required verified release dates, ratings, and viewing-popularity data are available. When opening a title, OMDb can supply an IMDb rating and plot only by the verified IMDb ID, after the response's ID and media type are checked.

## Multiple wrappers and upstream hosts

1. Set which upstream identities to harvest:

```env
OVARA_MOVIEBOX_HOSTS=moviebox.ph,123moviesfree.club,sflix.film
```

Ovara+ paginates `/movies`, `/tv-series`, `/animation`, home sections, browse rows, and search **per host**, then merges duplicates and stacks playback sources (MovieBox vs 123Movies servers on the same title when possible).

2. Docker Compose includes a second wrapper (`moviebox123`) on port **8001**. Existing deployments can configure the legacy variable:

```env
OVARA_123MOVIE_API=http://127.0.0.1:8001
```

For additional wrapper URLs, use `OVARA_MOVIEBOX_APIS` as a comma-separated list. It works alongside the legacy `OVARA_MOVIEBOX_API` and `OVARA_123MOVIE_API` variables; duplicate base URLs are ignored. Each imported server retains its wrapper base so play requests resolve through the matching source.

## Troubleshooting

| Issue | Fix |
|--------|-----|
| “OVARA_MOVIEBOX_API is not set” | Add to `.env`, restart server |
| 0 titles after sync | Ensure wrapper is up: `curl -s http://127.0.0.1:8000/home/all \| head` |
| Play fails | Check stream route: `curl -s "http://127.0.0.1:8000/api/stream/SUBJECT_ID"` |
| Referer blocked | Set `OVARA_MOVIEBOX_REFERER` to what your wrapper expects |