# Catalog tag exports

The SQLite catalog is the source of truth. To make a local, private JSON Lines
snapshot of its verified TMDB genre tags, run from the project root:

```sh
python3 scripts/export_catalog_tags.py
```

For another catalog or output directory, pass `--database` and `--output`.
Exports contain content IDs, content types and verified tags with provenance;
they do not contain stream URLs or user history. Episodes inherit their series'
tags in the episodes API.

Snapshots are not updated automatically and are not synchronized between the
laptop and VPS. Generate a separate snapshot on each machine against its own
database. The catalog must first have the current metadata schema, and only
titles already classified with verified TMDB metadata will have tags. Generated
JSONL files are ignored by Git; keep the directory outside public web serving.

The optional `python3 scripts/inventory_playlist_tags.py` command creates a
separate, non-playable inventory of the Shovo public playlist. It stores one
record per HTTP(S) playlist entry, including supplied group tags where present;
it does not store stream URLs or import entries into the application catalog.
Playlist groups are provider labels, not independently verified classifications.
Regenerate the snapshot manually when needed.
