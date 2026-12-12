# Deploy catalog manifest

Edit `deploy-manifest.json` in this folder, commit to GitHub, then press **Deploy** on your API host (Render blueprint or Docker).

Each deploy run:

- **Merges** new **Live TV** channels from the public IPTV-org playlist (existing rows are kept).
- **Imports or updates** movies and series listed under `movies` and `series`.

Add stream links in each entry’s `servers` array, or attach them later in **Studio** after sign-in.