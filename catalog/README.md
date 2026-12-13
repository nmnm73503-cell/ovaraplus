# Deploy catalog manifest

Edit `deploy-manifest.json` in this folder, commit to GitHub, then press **Deploy** on your API host (Render blueprint or Docker).

Each deploy run:

- **Merges** new **Live TV** channels from the public IPTV-org playlist (existing rows are kept).
- **Imports or updates** movies and series listed under `movies` and `series`.

Add stream links in each entry’s `servers` array, or attach them later in **Studio** after sign-in.

The Movies and Series library is shown in server-paginated 30-title pages. All local catalog pages, genre filters, Recently Added, and search exclude titles released before 1985. Obvious music-album compilations and DJ collaboration uploads are filtered from Latest and genre grids. The browse shelves appear as **New**, **Trending**, then **Recently Added**. New uses current-year genre-filtered TMDB Discover results; Trending uses previous-year results ranked by TMDB popularity. Recently Added sorts local, verified playable entries by their `added_at` timestamp, not their release date. New inserts receive timestamps automatically; legacy entries without a recoverable add date follow in database insertion order. This shelf relaxes the regular browse rating/vote thresholds, while still requiring a title from 1985 onward, a confident TMDB title match, a playable source, and a non-Archive category. Regular library browsing also requires rating 6+ and at least 500 votes. Studio → **Classify Movies & Series** matches up to 500 titles per run and stores TMDB genres, release year, rating, vote count, and popularity. It requires `OVARA_TMDB_API_KEY` in the server environment and never invents playback links. Genre filters use verified TMDB tags. Metadata-only TMDB and TVMaze listings are not presented as playable titles. Trending is a popularity proxy, not measured viewership. OMDb optionally supplies IMDb ratings for matching titles; metadata APIs do not grant playback rights or guarantee a playable source.