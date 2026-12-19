import argparse
import json
import os
import sqlite3

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import sleep

from .cache import DiscoverCache
from .catalog import PLATFORMS
from .scoring import EXCLUDED_TV_GENRES, extract_title_columns
from .tmdb import TMDBClient


REGION = "SK"
MAX_PAGES = 500
REQUEST_DELAY = 0.25
RETENTION_DAYS = 90
RETRY_DELAY = 15

CURATED_SOURCES = (
    "evergreen_top",
    "recent_cinema",
    "cz_sk_classics",
)

MEDIA_TITLE_EXTRA_COLUMNS = (
    ("vote_average", "REAL"),
    ("vote_count", "INTEGER"),
    ("popularity", "REAL"),
    ("release_year", "INTEGER"),
    ("original_language", "TEXT"),
    ("has_poster", "INTEGER"),
    ("weighted_score", "REAL"),
    ("is_excluded_tv", "INTEGER"),
)

CATALOG_SORTS = {
    "movie": (
        "original_title.asc",
        "primary_release_date.asc",
    ),
    "tv": (
        "original_name.asc",
        "first_air_date.asc",
    ),
}


MEDIA_FIELDS = (
    "id", "title", "name",
    "original_title", "original_name",
    "release_date", "first_air_date",
    "overview", "poster_path", "backdrop_path",
    "genre_ids", "vote_average", "vote_count",
    "popularity", "original_language", "adult",
)


class IncompleteCatalog(RuntimeError):
    pass


class PageLimitExceeded(IncompleteCatalog):
    pass


class CatalogStore:

    def __init__(self, path=None):

        self.path = Path(
            path or Path(
                os.getenv("DOWNLOADER_STATE_DIR", "/state")
            ) / "streaming_catalog.db"
        )

        self.path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        with closing(self.connect()) as db, db:

            db.executescript("""
                CREATE TABLE IF NOT EXISTS scan_results (
                    provider_id INTEGER NOT NULL,
                    media_type TEXT NOT NULL,
                    attempted_at TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    attempts INTEGER NOT NULL,
                    failures INTEGER NOT NULL,
                    PRIMARY KEY (provider_id, media_type)
                );

                CREATE TABLE IF NOT EXISTS catalogs (
                    provider_id INTEGER NOT NULL,
                    media_type TEXT NOT NULL,
                    confirmed TEXT NOT NULL,
                    observed TEXT NOT NULL,
                    scanned_at TEXT NOT NULL,
                    PRIMARY KEY (provider_id, media_type)
                );

                CREATE TABLE IF NOT EXISTS curated_catalogs (
                    source_key TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    ids TEXT NOT NULL,
                    scanned_at TEXT NOT NULL,
                    PRIMARY KEY (source_key, media_type)
                );

                CREATE TABLE IF NOT EXISTS media_titles (
                    media_type TEXT NOT NULL,
                    tmdb_id INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    vote_average REAL,
                    vote_count INTEGER,
                    popularity REAL,
                    release_year INTEGER,
                    original_language TEXT,
                    has_poster INTEGER,
                    weighted_score REAL,
                    is_excluded_tv INTEGER,
                    PRIMARY KEY (media_type, tmdb_id)
                );

                CREATE INDEX IF NOT EXISTS media_titles_updated_at
                ON media_titles(updated_at);

                CREATE TABLE IF NOT EXISTS catalog_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id INTEGER NOT NULL,
                    media_type TEXT NOT NULL,
                    tmdb_id INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    detected_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS catalog_events_date
                ON catalog_events(detected_at);
            """)

            self._ensure_media_title_columns(db)

    @staticmethod
    def _ensure_media_title_columns(db):
        existing = {
            row[1]
            for row in db.execute("PRAGMA table_info(media_titles)")
        }

        for col_name, col_type in MEDIA_TITLE_EXTRA_COLUMNS:
            if col_name not in existing:
                db.execute(
                    f"ALTER TABLE media_titles ADD COLUMN {col_name} {col_type}"
                )

        db.executescript("""
            CREATE INDEX IF NOT EXISTS media_titles_score
            ON media_titles(media_type, weighted_score DESC);

            CREATE INDEX IF NOT EXISTS media_titles_year
            ON media_titles(media_type, release_year);

            CREATE INDEX IF NOT EXISTS media_titles_lang
            ON media_titles(media_type, original_language);
        """)

        pending = db.execute("""
            SELECT media_type, tmdb_id, payload
            FROM media_titles
            WHERE weighted_score IS NULL
        """).fetchall()

        if pending:
            updates = []
            for row in pending:
                try:
                    item = json.loads(row["payload"])
                except (ValueError, TypeError):
                    continue
                if not isinstance(item, dict):
                    continue
                cols = extract_title_columns(item, row["media_type"])
                updates.append((*cols, row["media_type"], row["tmdb_id"]))

            if updates:
                db.executemany("""
                    UPDATE media_titles
                    SET vote_average = ?,
                        vote_count = ?,
                        popularity = ?,
                        release_year = ?,
                        original_language = ?,
                        has_poster = ?,
                        weighted_score = ?,
                        is_excluded_tv = ?
                    WHERE media_type = ? AND tmdb_id = ?
                """, updates)

    def connect(self):

        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row

        return db

    def record_scan_result(self, provider_id, media_type, success):
        timestamp = datetime.now(timezone.utc).isoformat()

        with closing(self.connect()) as db, db:
            db.execute("""
                INSERT INTO scan_results (
                    provider_id, media_type, attempted_at,
                    success, attempts, failures
                )
                VALUES (?, ?, ?, ?, 1, ?)
                ON CONFLICT(provider_id, media_type)
                DO UPDATE SET
                    attempted_at = excluded.attempted_at,
                    success = excluded.success,
                    attempts = scan_results.attempts + 1,
                    failures = scan_results.failures + excluded.failures
            """, (
                provider_id,
                media_type,
                timestamp,
                int(success),
                int(not success),
            ))

    def cleanup(self):

        cutoff = (
            datetime.now(timezone.utc)
            - timedelta(days=RETENTION_DAYS)
        ).isoformat()

        with closing(self.connect()) as db, db:

            db.execute("BEGIN IMMEDIATE")

            db.execute(
                "DELETE FROM catalog_events WHERE detected_at < ?",
                (cutoff,),
            )

            # Preserve the last successful catalog snapshot.

    def observe(
        self, provider_id, media_type, ids, *, metadata=None
    ):

        current = set(ids)

        now = datetime.now(timezone.utc)
        timestamp = now.isoformat()

        cutoff = (
            now - timedelta(days=RETENTION_DAYS)
        ).isoformat()

        with closing(self.connect()) as db, db:

            db.execute("BEGIN IMMEDIATE")

            db.execute(
                "DELETE FROM catalog_events WHERE detected_at < ?",
                (cutoff,),
            )

            # Preserve the last successful catalog snapshot.

            row = db.execute("""
                SELECT confirmed, observed
                FROM catalogs
                WHERE provider_id = ? AND media_type = ?
            """, (provider_id, media_type)).fetchone()

            baseline = row is None

            if baseline:

                confirmed = current.copy()
                added = set()
                removed = set()

            else:

                confirmed = set(json.loads(row["confirmed"]))
                previous = set(json.loads(row["observed"]))

                # Require two successful observations.
                added = (current - confirmed) & previous
                removed = (confirmed - current) - previous

                confirmed = (confirmed | added) - removed

                for event_type, changes in (
                    ("added", added),
                    ("removed", removed),
                ):

                    db.executemany("""
                        INSERT INTO catalog_events (
                            provider_id,
                            media_type,
                            tmdb_id,
                            event_type,
                            detected_at
                        )
                        VALUES (?, ?, ?, ?, ?)
                    """, [
                        (
                            provider_id,
                            media_type,
                            tmdb_id,
                            event_type,
                            timestamp,
                        )
                        for tmdb_id in sorted(changes)
                    ])

            db.execute("""
                INSERT INTO catalogs (
                    provider_id,
                    media_type,
                    confirmed,
                    observed,
                    scanned_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(provider_id, media_type)
                DO UPDATE SET
                    confirmed = excluded.confirmed,
                    observed = excluded.observed,
                    scanned_at = excluded.scanned_at
            """, (
                provider_id,
                media_type,
                json.dumps(sorted(confirmed)),
                json.dumps(sorted(current)),
                timestamp,
            ))

            if metadata is not None:
                self._upsert_media_titles(
                    db, media_type, metadata, current, timestamp
                )

        return {
            "provider": PLATFORMS[provider_id],
            "media_type": media_type,
            "baseline": baseline,
            "titles": len(current),
            "added": len(added),
            "removed": len(removed),
            "pending_added": len(current - confirmed),
            "pending_removed": len(confirmed - current),
        }

    @staticmethod
    def _upsert_media_titles(db, media_type, metadata, valid_ids, timestamp):
        rows = []
        for tmdb_id, item in metadata.items():
            if tmdb_id not in valid_ids:
                continue
            cols = extract_title_columns(item, media_type)
            rows.append((
                media_type,
                tmdb_id,
                json.dumps(
                    item,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                timestamp,
                *cols,
            ))

        if not rows:
            return

        db.executemany("""
            INSERT INTO media_titles (
                media_type, tmdb_id, payload, updated_at,
                vote_average, vote_count, popularity,
                release_year, original_language,
                has_poster, weighted_score, is_excluded_tv
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(media_type, tmdb_id)
            DO UPDATE SET
                payload = excluded.payload,
                updated_at = excluded.updated_at,
                vote_average = excluded.vote_average,
                vote_count = excluded.vote_count,
                popularity = excluded.popularity,
                release_year = excluded.release_year,
                original_language = excluded.original_language,
                has_poster = excluded.has_poster,
                weighted_score = excluded.weighted_score,
                is_excluded_tv = excluded.is_excluded_tv
        """, rows)

    def save_curated(self, source_key, media_type, ids, *, metadata=None):
        current = {
            int(v) for v in ids
            if isinstance(v, int) and v > 0
        }
        timestamp = datetime.now(timezone.utc).isoformat()

        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                INSERT INTO curated_catalogs (
                    source_key, media_type, ids, scanned_at
                )
                VALUES (?, ?, ?, ?)
                ON CONFLICT(source_key, media_type)
                DO UPDATE SET
                    ids = excluded.ids,
                    scanned_at = excluded.scanned_at
            """, (
                source_key,
                media_type,
                json.dumps(sorted(current)),
                timestamp,
            ))

            if metadata is not None:
                self._upsert_media_titles(
                    db, media_type, metadata, current, timestamp
                )

        return {
            "source_key": source_key,
            "media_type": media_type,
            "titles": len(current),
            "metadata_indexed": len(metadata) if metadata is not None else 0,
        }


def fetch_catalog(
    client, provider_id, media_type, sort_by=None,
    *, metadata=None
):

    if sort_by is None:
        sort_by = CATALOG_SORTS[media_type][0]

    ids = set()
    collected = {}
    seen_pages = {}
    page = 1
    expected_pages = None
    expected_total = None

    while True:

        sleep(REQUEST_DELAY)

        data = client.get(
            f"discover/{media_type}",
            page=page,
            watch_region=REGION,
            with_watch_providers=str(provider_id),
            with_watch_monetization_types="flatrate",
            include_adult="false",
            sort_by=sort_by,
        )

        if expected_pages is None:

            expected_pages = int(data["total_pages"])
            expected_total = int(data["total_results"])

            if expected_pages > MAX_PAGES:
                raise PageLimitExceeded(
                    f"Catalog exceeds {MAX_PAGES} pages ({expected_pages})"
                )

            if expected_pages < 1:
                raise IncompleteCatalog(
                    "Invalid or unsupported page count"
                )

            if expected_total < 1:
                raise IncompleteCatalog(
                    "Unexpected empty catalog"
                )

        if (
            int(data["page"]) != page
            or int(data["total_pages"]) != expected_pages
            or int(data["total_results"]) != expected_total
        ):
            raise IncompleteCatalog(
                "Catalog changed during scan"
            )

        for item in data["results"]:

            tmdb_id = item.get("id")

            if type(tmdb_id) is not int or tmdb_id < 1:
                raise IncompleteCatalog(
                    f"Invalid TMDB ID {tmdb_id!r} "
                    f"on page {page}"
                )

            if tmdb_id in ids:
                raise IncompleteCatalog(
                    f"Duplicate TMDB ID {tmdb_id} "
                    f"on page {page}; "
                    f"first seen on page {seen_pages[tmdb_id]}"
                )

            ids.add(tmdb_id)
            seen_pages[tmdb_id] = page

            if (
                metadata is not None
                and not item.get("adult")
                and item.get("title" if media_type == "movie" else "name")
            ):
                collected[tmdb_id] = {
                    key: item[key]
                    for key in MEDIA_FIELDS
                    if key in item
                }

        if page == expected_pages:
            break

        if page % 25 == 0:
            print(
                f"Progress: {PLATFORMS[provider_id]} "
                f"{media_type} {page}/{expected_pages}",
                flush=True,
            )

        page += 1

    if len(ids) != expected_total:
        raise IncompleteCatalog(
            f"Expected {expected_total}, got {len(ids)}"
        )

    if metadata is not None:
        metadata.update(collected)

    return ids


def fetch_catalog_sliced(
    client, provider_id, media_type, *, metadata=None
):
    """Fallback scanner when a provider exceeds TMDB's 500-page cap."""
    date_field = (
        "primary_release_date"
        if media_type == "movie"
        else "first_air_date"
    )
    sort_by = CATALOG_SORTS[media_type][0]
    current_year = datetime.now(timezone.utc).year

    slices = [
        (None, "1999-12-31"),
        ("2000-01-01", "2009-12-31"),
        ("2010-01-01", "2015-12-31"),
        ("2016-01-01", "2019-12-31"),
        ("2020-01-01", "2022-12-31"),
        ("2023-01-01", f"{current_year + 2}-12-31"),
    ]

    ids = set()
    collected = {}

    for start_date, end_date in slices:
        page = 1
        total_pages = 1
        while page <= total_pages and page <= MAX_PAGES:
            sleep(REQUEST_DELAY)
            params = {
                "page": page,
                "watch_region": REGION,
                "with_watch_providers": str(provider_id),
                "with_watch_monetization_types": "flatrate",
                "include_adult": "false",
                "sort_by": sort_by,
            }
            if start_date:
                params[f"{date_field}.gte"] = start_date
            if end_date:
                params[f"{date_field}.lte"] = end_date

            data = client.get(f"discover/{media_type}", **params)
            total_pages = int(data.get("total_pages") or 0)
            if total_pages == 0:
                break

            for item in data.get("results", []):
                tmdb_id = item.get("id")
                if type(tmdb_id) is not int or tmdb_id < 1:
                    continue
                ids.add(tmdb_id)
                if (
                    metadata is not None
                    and not item.get("adult")
                    and item.get("title" if media_type == "movie" else "name")
                ):
                    collected[tmdb_id] = {
                        key: item[key]
                        for key in MEDIA_FIELDS
                        if key in item
                    }
            page += 1

    if not ids:
        raise IncompleteCatalog("Sliced catalog returned empty set")

    if metadata is not None:
        metadata.update(collected)

    return ids


def fetch_catalog_with_retry(
    client, provider_id, media_type, *, metadata=None
):

    sorts = CATALOG_SORTS[media_type]

    for attempt, sort_by in enumerate(sorts, start=1):

        print(json.dumps({
            "provider": PLATFORMS[provider_id],
            "media_type": media_type,
            "attempt": attempt,
            "sort_by": sort_by,
            "status": "scanning",
        }), flush=True)

        try:
            return fetch_catalog(
                client,
                provider_id,
                media_type,
                sort_by=sort_by,
                metadata=metadata,
            )

        except PageLimitExceeded as exc:
            print(json.dumps({
                "provider": PLATFORMS[provider_id],
                "media_type": media_type,
                "status": "slicing",
                "reason": str(exc),
            }), flush=True)
            return fetch_catalog_sliced(
                client,
                provider_id,
                media_type,
                metadata=metadata,
            )

        except IncompleteCatalog as exc:

            print(json.dumps({
                "provider": PLATFORMS[provider_id],
                "media_type": media_type,
                "attempt": attempt,
                "sort_by": sort_by,
                "status": "incomplete",
                "reason": str(exc),
            }), flush=True)

            if attempt == len(sorts):
                raise

            sleep(RETRY_DELAY)


def _fetch_curated_query(client, path, params, max_pages, media_type, ids, metadata):
    page = 1
    total_pages = 1
    while page <= total_pages and page <= max_pages:
        sleep(REQUEST_DELAY)
        data = client.get(path, page=page, language="en-US", **params)
        total_pages = int(data.get("total_pages") or 0)
        if total_pages < 1:
            break
        for item in data.get("results", []):
            tmdb_id = item.get("id")
            if type(tmdb_id) is not int or tmdb_id < 1:
                continue
            if item.get("adult"):
                continue
            title = item.get("title" if media_type == "movie" else "name")
            if not title:
                continue
            ids.add(tmdb_id)
            metadata[tmdb_id] = {
                key: item[key]
                for key in MEDIA_FIELDS
                if key in item
            }
        page += 1


def scan_curated_catalogs(client, store, media_types=("movie", "tv")):
    """Index evergreen classics, recent cinema/VOD hits, and CZ/SK titles."""
    from .tmdb import TMDBError

    today = datetime.now(timezone.utc).date()
    recent_start = (today - timedelta(days=540)).isoformat()
    today_iso = today.isoformat()
    excluded_tv = ",".join(str(g) for g in sorted(EXCLUDED_TV_GENRES))

    plans = {
        ("evergreen_top", "movie"): [
            ("discover/movie", {
                "include_adult": "false",
                "sort_by": "vote_average.desc",
                "vote_count.gte": 400,
                "vote_average.gte": 6.8,
            }, 100),
            ("discover/movie", {
                "include_adult": "false",
                "sort_by": "popularity.desc",
                "vote_count.gte": 150,
                "vote_average.gte": 6.0,
            }, 40),
        ],
        ("evergreen_top", "tv"): [
            ("discover/tv", {
                "include_adult": "false",
                "sort_by": "vote_average.desc",
                "vote_count.gte": 150,
                "vote_average.gte": 7.0,
                "without_genres": excluded_tv,
            }, 50),
            ("discover/tv", {
                "include_adult": "false",
                "sort_by": "popularity.desc",
                "vote_count.gte": 100,
                "without_genres": excluded_tv,
            }, 25),
        ],
        ("recent_cinema", "movie"): [
            ("discover/movie", {
                "include_adult": "false",
                "sort_by": "popularity.desc",
                "primary_release_date.gte": recent_start,
                "primary_release_date.lte": today_iso,
                "vote_count.gte": 50,
                "vote_average.gte": 5.8,
            }, 35),
            ("movie/now_playing", {"region": REGION}, 5),
        ],
        ("recent_cinema", "tv"): [
            ("discover/tv", {
                "include_adult": "false",
                "sort_by": "popularity.desc",
                "first_air_date.gte": recent_start,
                "first_air_date.lte": today_iso,
                "vote_count.gte": 30,
                "vote_average.gte": 6.2,
                "without_genres": excluded_tv,
            }, 20),
        ],
        ("cz_sk_classics", "movie"): [
            ("discover/movie", {
                "include_adult": "false",
                "sort_by": "vote_count.desc",
                "with_original_language": "cs|sk",
                "vote_count.gte": 10,
            }, 20),
        ],
        ("cz_sk_classics", "tv"): [
            ("discover/tv", {
                "include_adult": "false",
                "sort_by": "vote_count.desc",
                "with_original_language": "cs|sk",
                "vote_count.gte": 5,
            }, 10),
        ],
    }

    results = []
    for source_key in CURATED_SOURCES:
        for media_type in media_types:
            queries = plans.get((source_key, media_type), [])
            if not queries:
                continue
            ids = set()
            metadata = {}
            try:
                for path, params, max_pages in queries:
                    _fetch_curated_query(
                        client, path, params, max_pages,
                        media_type, ids, metadata,
                    )
                if ids:
                    res = store.save_curated(
                        source_key, media_type, ids, metadata=metadata
                    )
                    results.append(res)
                    print(json.dumps({
                        "component": "curated-scanner",
                        **res,
                    }), flush=True)
            except TMDBError as exc:
                print(json.dumps({
                    "component": "curated-scanner",
                    "source_key": source_key,
                    "media_type": media_type,
                    "status": "warning",
                    "reason": str(exc),
                }), flush=True)
    return results


def main():
    from .tmdb import TMDBError

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--provider",
        type=int,
        choices=PLATFORMS,
    )

    parser.add_argument(
        "--media-type",
        choices=("movie", "tv"),
    )

    parser.add_argument(
        "--curated-only",
        action="store_true",
    )

    args = parser.parse_args()

    DiscoverCache().cleanup()
    print("METADATA CACHE CLEANUP: OK", flush=True)

    store = CatalogStore()
    store.cleanup()
    print("CATALOG RETENTION CLEANUP: OK", flush=True)

    client = TMDBClient(max_attempts=3)

    media_types = (
        [args.media_type]
        if args.media_type
        else ("movie", "tv")
    )

    if args.curated_only:
        scan_curated_catalogs(client, store, media_types=media_types)
        print("CURATED CATALOG SCAN COMPLETE", flush=True)
        return 0

    providers = (
        [args.provider]
        if args.provider
        else PLATFORMS.keys()
    )

    failed = 0
    successful = 0

    for provider_id in providers:

        for media_type in media_types:

            try:

                metadata = {}

                ids = fetch_catalog_with_retry(
                    client,
                    provider_id,
                    media_type,
                    metadata=metadata,
                )

                result = store.observe(
                    provider_id,
                    media_type,
                    ids,
                    metadata=metadata,
                )

                store.record_scan_result(
                    provider_id, media_type, True
                )
                successful += 1
                result["metadata_indexed"] = len(metadata)

                print(json.dumps(result), flush=True)

            except IncompleteCatalog as exc:

                store.record_scan_result(
                    provider_id, media_type, False
                )
                failed += 1

                print(json.dumps({
                    "provider": PLATFORMS[provider_id],
                    "media_type": media_type,
                    "status": "incomplete",
                    "reason": str(exc),
                }), flush=True)

                continue

            except TMDBError as exc:

                store.record_scan_result(
                    provider_id, media_type, False
                )
                failed += 1

                print(json.dumps({
                    "provider": PLATFORMS[provider_id],
                    "media_type": media_type,
                    "status": "failed",
                    "error": type(exc).__name__,
                    "reason": str(exc),
                }), flush=True)

                continue

            except Exception as exc:

                print(json.dumps({
                    "provider": PLATFORMS[provider_id],
                    "media_type": media_type,
                    "status": "fatal",
                    "error": type(exc).__name__,
                }), flush=True)

                return 1

    if not args.provider:
        scan_curated_catalogs(client, store, media_types=media_types)

    print(json.dumps({
        "component": "availability-scanner",
        "status": "partial_failure" if failed else "complete",
        "successful": successful,
        "failed": failed,
    }), flush=True)

    if failed:
        print(f"CATALOG SCAN INCOMPLETE: {failed}", flush=True)
        return 1

    print("CATALOG SCAN COMPLETE", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
