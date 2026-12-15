"""Resume public Archive.org movie and TVMaze series harvests."""
import os
import sqlite3
import time

os.environ.setdefault("OVARA_VOD_TARGET_MOVIES", "50000")
os.environ.setdefault("OVARA_ARCHIVE_MOVIE_CAP", "50000")

import app
import vod_bulk


def ingest(batch, label):
    if not batch:
        return
    last = None
    for attempt in range(10):
        try:
            with app.connect_db() as db:
                added, merged = app.upsert_provider_records(db, batch)
                db.commit()
            print(f"{label} batch {len(batch)} added={added} merged={merged}", flush=True)
            return
        except sqlite3.OperationalError as error:
            last = error
            if "locked" not in str(error).lower():
                raise
            time.sleep(1.5 * (attempt + 1))
    raise last


def counts():
    with app.connect_db() as db:
        movies = db.execute(
            "SELECT COUNT(*) FROM content WHERE content_type='movie' AND enabled=1"
        ).fetchone()[0]
        series = db.execute(
            "SELECT COUNT(*) FROM content WHERE content_type='series' AND enabled=1"
        ).fetchone()[0]
    return movies, series


def main():
    movies, series = counts()
    print(f"start movies={movies} series={series}", flush=True)
    need_movies = max(0, 50000 - movies)
    print(f"archive target +{need_movies} from offset 10000", flush=True)
    vod_bulk.collect_archive_movies(
        need_movies,
        on_batch=lambda batch: ingest(batch, "archive"),
        batch_size=150,
        start_offset=10000,
    )
    movies, series = counts()
    print(f"after archive movies={movies} series={series}", flush=True)
    need_series = max(0, 25000 - series)
    print(f"tvmaze target +{need_series} from page 18", flush=True)
    vod_bulk.collect_tvmaze_series(
        need_series,
        on_batch=lambda batch: ingest(batch, "tvmaze"),
        batch_size=150,
        start_page=18,
    )
    movies, series = counts()
    print(f"done movies={movies} series={series}", flush=True)


if __name__ == "__main__":
    main()
