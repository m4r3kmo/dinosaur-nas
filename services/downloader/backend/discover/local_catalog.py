import hashlib
import json
import os
import sqlite3

from contextlib import closing
from pathlib import Path


PAGE_SIZE = 20
MAX_LOCAL_PAGES = 5000


def query_local_catalog(
    media_type,
    provider_id=0,
    page=1,
    seed=0,
    min_rating=0,
    min_votes=0,
    max_votes=0,
    genre_ids=(),
    year_from=0,
    year_to=0,
    original_language="",
    db_path=None,
):
    path = Path(
        db_path or Path(
            os.getenv("DOWNLOADER_STATE_DIR", "/state")
        ) / "streaming_catalog.db"
    )

    if not path.is_file():
        return [], 0, 0, 0

    date_field = (
        "release_date"
        if media_type == "movie"
        else "first_air_date"
    )

    def seeded_rank(tmdb_id):
        return hashlib.blake2b(
            f"{seed}:{media_type}:{tmdb_id}".encode(),
            digest_size=8,
        ).hexdigest()

    with closing(sqlite3.connect(
        path.resolve().as_uri() + "?mode=ro",
        uri=True,
        timeout=10,
    )) as db:

        db.create_function(
            "seeded_rank", 1,
            seeded_rank,
            deterministic=True,
        )

        db.execute("BEGIN")

        tables = {
            row[0] for row in db.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table'"
            )
        }

        if "catalogs" not in tables:
            return [], 0, 0, 0

        members = """
            WITH members AS (
                SELECT DISTINCT
                    CAST(j.value AS INTEGER) AS tmdb_id
                FROM catalogs AS c,
                     json_each(c.confirmed) AS j
                WHERE c.media_type = ?
                  AND (? = 0 OR c.provider_id = ?)
            )
        """

        member_params = [
            media_type,
            provider_id,
            provider_id,
        ]

        if "media_titles" not in tables:
            total = db.execute(
                members + "SELECT COUNT(*) FROM members",
                member_params,
            ).fetchone()[0]

            return [], 0, 0, total

        indexed, catalog_total = db.execute(
            members + """
                SELECT COUNT(t.tmdb_id), COUNT(*)
                FROM members AS m
                LEFT JOIN media_titles AS t
                  ON t.tmdb_id = m.tmdb_id
                 AND t.media_type = ?
            """,
            (*member_params, media_type),
        ).fetchone()

        source = """
            FROM members AS m
            JOIN media_titles AS t
              ON t.tmdb_id = m.tmdb_id
             AND t.media_type = ?
        """

        conditions = [
            "COALESCE(json_extract(t.payload, '$.adult'), 0) = 0"
        ]

        params = [*member_params, media_type]

        if min_rating:
            conditions.append(
                "COALESCE(json_extract(t.payload, "
                "'$.vote_average'), 0) >= ?"
            )
            params.append(min_rating / 10)

        if min_votes:
            conditions.append(
                "COALESCE(json_extract(t.payload, "
                "'$.vote_count'), 0) >= ?"
            )
            params.append(min_votes)

        if max_votes:
            conditions.append(
                "COALESCE(json_extract(t.payload, "
                "'$.vote_count'), 0) <= ?"
            )
            params.append(max_votes)

        year = (
            "CAST(substr(json_extract(t.payload, "
            f"'$.{date_field}'), 1, 4) AS INTEGER)"
        )

        if year_from:
            conditions.append(f"{year} >= ?")
            params.append(year_from)

        if year_to:
            conditions.append(f"{year} > 0")
            conditions.append(f"{year} <= ?")
            params.append(year_to)

        if original_language:
            conditions.append(
                "json_extract(t.payload, "
                "'$.original_language') = ?"
            )
            params.append(original_language)

        if genre_ids:
            placeholders = ",".join(
                "?" for _ in genre_ids
            )

            conditions.append(f"""
                EXISTS (
                    SELECT 1
                    FROM json_each(
                        t.payload, '$.genre_ids'
                    ) AS g
                    WHERE g.value IN ({placeholders})
                )
            """)

            params.extend(genre_ids)

        where = " WHERE " + " AND ".join(conditions)

        total = db.execute(
            members + "SELECT COUNT(*) " + source + where,
            params,
        ).fetchone()[0]

        rows = db.execute(
            members
            + "SELECT t.payload "
            + source
            + where
            + """
                ORDER BY seeded_rank(m.tmdb_id), m.tmdb_id
                LIMIT ? OFFSET ?
            """,
            (
                *params,
                PAGE_SIZE,
                (page - 1) * PAGE_SIZE,
            ),
        ).fetchall()

        return (
            [json.loads(row[0]) for row in rows],
            total,
            indexed,
            catalog_total,
        )
