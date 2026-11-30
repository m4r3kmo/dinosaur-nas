import argparse
import json
import os
import sqlite3
import time

from collections import Counter
from contextlib import closing
from pathlib import Path

from . import csfd
from .catalog import DiscoverCatalog
from .tmdb import TMDBError


MAX_BATCH = 15


def candidates(state):
    catalog_path = state / "streaming_catalog.db"
    ratings_path = state / "csfd_cache.db"

    titles = Counter()
    known = set()
    deferred = set()

    with closing(sqlite3.connect(
        catalog_path.resolve().as_uri() + "?mode=ro",
        uri=True,
    )) as db:
        for kind, confirmed in db.execute(
            "SELECT media_type, confirmed FROM catalogs"
        ):
            if kind not in ("movie", "tv"):
                continue

            for tmdb_id in set(json.loads(confirmed)):
                if type(tmdb_id) is int and tmdb_id > 0:
                    titles[(kind, tmdb_id)] += 1

    if ratings_path.is_file():
        with closing(sqlite3.connect(
            ratings_path.resolve().as_uri() + "?mode=ro",
            uri=True,
        )) as db:
            known.update(db.execute(
                "SELECT media_type, tmdb_id FROM ratings"
            ))

            tables = {
                row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table'"
                )
            }

            if "enrichment_deferred" in tables:
                deferred.update(db.execute(
                    "SELECT media_type, tmdb_id "
                    "FROM enrichment_deferred "
                    "WHERE retry_after > ?",
                    (int(time.time()),),
                ))

    pending = [
        key for key in titles
        if key not in known and key not in deferred
    ]

    # Prioritize titles available on multiple platforms.
    pending.sort(
        key=lambda key: (-titles[key], key[1], key[0])
    )

    print("Catalog titles:", len(titles))
    print("Previously checked:", len(set(titles) & known))
    print("Pending:", len(pending))

    return pending


def defer(db_path, kind, tmdb_id, days):
    with closing(csfd._connect(db_path)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS enrichment_deferred (
                media_type TEXT NOT NULL,
                tmdb_id INTEGER NOT NULL,
                retry_after INTEGER NOT NULL,
                PRIMARY KEY (media_type, tmdb_id)
            )
        """)

        db.execute("""
            INSERT INTO enrichment_deferred
                (media_type, tmdb_id, retry_after)
            VALUES (?, ?, ?)
            ON CONFLICT(media_type, tmdb_id)
            DO UPDATE SET retry_after = excluded.retry_after
        """, (
            kind,
            tmdb_id,
            int(time.time()) + days * 86400,
        ))


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--limit",
        type=int,
        default=MAX_BATCH,
    )

    parser.add_argument(
        "--execute",
        action="store_true",
    )

    args = parser.parse_args()

    if not 1 <= args.limit <= MAX_BATCH:
        parser.error("Invalid batch limit")

    state = Path(
        os.getenv("DOWNLOADER_STATE_DIR", "/state")
    )

    db_path = state / "csfd_cache.db"
    pending = candidates(state)[:args.limit]

    if not args.execute:
        print("DRY RUN - no external API requests")

        for kind, tmdb_id in pending:
            print(kind, tmdb_id)

        return 0

    if not os.getenv("CZDB_API_KEY", "").strip():
        print("CZDB API key unavailable")
        return 1

    catalog = DiscoverCatalog()

    for kind, tmdb_id in pending:

        with closing(csfd._connect(db_path)) as db:
            used = db.execute(
                "SELECT COUNT(*) FROM requests "
                "WHERE requested_at > ?",
                (
                    int(time.time())
                    - csfd.REQUEST_WINDOW,
                ),
            ).fetchone()[0]

            if used >= csfd.BACKGROUND_LIMIT:
                print("Background budget exhausted")
                break

        try:
            details = catalog.details(kind, tmdb_id)
        except TMDBError:
            print("TMDB unavailable")
            return 1

        imdb_id = details.get("imdb_id")

        if not imdb_id:
            defer(db_path, kind, tmdb_id, days=30)
            continue

        result = csfd.get_rating(
            tmdb_id,
            imdb_id,
            kind,
            db_path,
            background=True,
        )

        status = result["status"]

        print(json.dumps({
            "media_type": kind,
            "tmdb_id": tmdb_id,
            "status": status,
        }), flush=True)

        if status in (
            "rate_limited",
            "auth_error",
            "disabled",
        ):
            break

        if status == "api_error":
            defer(db_path, kind, tmdb_id, days=1)
            break

        if status == "missing_imdb_id":
            defer(db_path, kind, tmdb_id, days=30)

        time.sleep(2)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
