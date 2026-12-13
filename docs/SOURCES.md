# Catalog sources

Ovara+ merges public directories on deploy / Studio sync. Duplicate titles collapse to **one row**; extra streams become **Server 2**, **Server 3**, etc. (no upstream label in the UI).

## Live TV (GitHub M3U)

Configured in `catalog_sources.py` (override with env):

- [IPTV-org](https://github.com/iptv-org/iptv) index + category + language feeds
- [Free-TV](https://github.com/Free-TV/IPTV) master + country playlists
- IPTV-org regional `streams/*.m3u` (US, UK, IN, DE, FR, BR, EG, SA, AE, …)

Env: `OVARA_IPTV_PRIMARY_URL`, `OVARA_IPTV_EXTRA_PLAYLIST_URLS`, `OVARA_FREE_TV_COUNTRY_PLAYLISTS`.

## Radio

- [Radio Browser API](https://github.com/topics/radio-api) (~60k+ stations) — `POST /api/admin/catalog/radio-sync`
- Radio-like rows from M3U `group-title` (imported as `radio-iptv-*`)
- Optional GitHub radio M3U: `OVARA_RADIO_M3U_URLS`

## Movies & series

- [Moviebox-API](https://github.com/faisaljs/Moviebox-API) harvest — `OVARA_MOVIEBOX_API`, `OVARA_123MOVIE_API`
- [TVMaze](https://www.tvmaze.com/api) supplies series/episode metadata; [TMDB](https://www.themoviedb.org/) supplies ratings, release years, and genre tags. Neither metadata service is treated as a playable stream provider.
- Archive.org feature/short-film imports are opt-in with `OVARA_INCLUDE_ARCHIVE_MOVIES=1`; Archive titles stay out of default browsing.
- Repo `catalog/deploy-manifest.json`
- Extra JSON manifests: `OVARA_MOVIES_SERIES_MANIFEST_URL`, `OVARA_EXTRA_MANIFEST_URLS`, `OVARA_GITHUB_MANIFEST_URLS`

Set `OVARA_TMDB_API_KEY` and use Studio → **Classify Movies & Series** to enrich up to 500 existing playable titles per run. It matches title and year conservatively, records multi-genre tags, and does not create stream links. Unmatched titles remain hidden from public VOD browse rather than being assigned guessed metadata.

Playback entries must have an actual provider URL or a provider reference supported by a playback resolver. Metadata-only TMDB/TVMaze rows are excluded from public VOD browse and cannot be played.

Studio → **Sync live TV** / **Sync Radio** / **Sync MovieBox** refreshes without wiping existing rows.

## Browse metadata and ranking

The local Movies and Series catalog is browsed in paginated 30-title pages; it is a quality-qualified subset of playable imports, not every title worldwide. Browse requires a confident TMDB title match, a real playback source, a release year from 2000 onward, rating 6+, and at least 500 votes. Genre filters use TMDB tags instead of guessing from descriptions or titles. Search may find older titles when they match a famous-title lookup. **New** uses current-year genre-filtered TMDB Discover results; **Trending** uses previous-year results ranked by TMDB popularity. These are popularity/rating proxies, not verified watch counts. Without metadata, the app does not fill the grid with arbitrary imports. OMDb can supply optional IMDb rating and plot metadata. IMDb's official GraphQL API requires AWS Data Exchange access and is not an unrestricted public trending API. Metadata APIs do not provide distribution rights or guarantee a working playback source.