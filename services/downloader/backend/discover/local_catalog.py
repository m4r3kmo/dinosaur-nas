import hashlib
import json
import math
import os
import sqlite3

from contextlib import closing
from pathlib import Path

from .csfd import get_all_cached_ratings
from .scoring import (
    CURATED_MIN_VOTES,
    CZ_SK_LANGUAGES,
    EXCLUDED_TV_GENRES,
    bayesian_score,
)


PAGE_SIZE = 20
MAX_LOCAL_PAGES = 5000

LOCAL_SORTS = (
    "trending",
    "weighted_shuffle",
    "shuffle",
    "bayesian",
    "popularity",
    "csfd",
    "newest",
)

QUALITY_MODES = ("curated", "all")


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
    *,
    scope="global",
    curated_source="",
    quality_mode="all",
    sort_by="shuffle",
    min_csfd=0,
    exclude_ids=(),
    csfd_db_path=None,
):
    path = Path(
        db_path or Path(
            os.getenv("DOWNLOADER_STATE_DIR", "/state")
        ) / "streaming_catalog.db"
    )

    if not path.is_file():
        return [], 0, 0, 0

    if sort_by not in LOCAL_SORTS:
        raise ValueError("Invalid local catalog sort")

    if quality_mode not in QUALITY_MODES:
        raise ValueError("Invalid quality mode")

    date_field = (
        "release_date"
        if media_type == "movie"
        else "first_air_date"
    )

    excluded_set = frozenset(
        int(v) for v in (exclude_ids or ())
        if isinstance(v, int) and v > 0
    )

    need_csfd = bool(min_csfd or sort_by == "csfd")
    csfd_ratings = {}
    if need_csfd:
        resolved_csfd_path = (
            Path(csfd_db_path)
            if csfd_db_path is not None
            else (
                path.parent / "csfd_cache.db"
                if db_path is not None
                else None
            )
        )
        csfd_ratings = get_all_cached_ratings(
            media_type,
            db_path=resolved_csfd_path,
        )

    def seeded_rank(tmdb_id):
        return hashlib.blake2b(
            f"{seed}:{media_type}:{tmdb_id}".encode(),
            digest_size=8,
        ).hexdigest()

    def weighted_rank(tmdb_id, vote_avg, vote_cnt, popularity):
        digest = hashlib.blake2b(
            f"{seed}:{media_type}:{tmdb_id}".encode(),
            digest_size=8,
        ).digest()
        u = (int.from_bytes(digest, "big") + 1) / (float(1 << 64) + 1.0)
        wr = bayesian_score(vote_avg, vote_cnt, media_type)
        quality_factor = max(0.05, wr - 5.2) ** 3
        pop_factor = 1.0 + math.log1p(max(0.0, float(popularity or 0.0))) * 0.25
        weight = quality_factor * pop_factor
        return -math.log(u) / weight

    def bayesian_udf(vote_avg, vote_cnt):
        return bayesian_score(vote_avg, vote_cnt, media_type)

    def csfd_score(tmdb_id):
        return csfd_ratings.get(tmdb_id, -1)

    def is_excluded(tmdb_id):
        return 1 if tmdb_id in excluded_set else 0

    with closing(sqlite3.connect(
        path.resolve().as_uri() + "?mode=ro",
        uri=True,
        timeout=10,
    )) as db:

        db.create_function(
            "seeded_rank", 1, seeded_rank, deterministic=True,
        )
        db.create_function(
            "weighted_rank", 4, weighted_rank, deterministic=True,
        )
        db.create_function(
            "bayesian_rank", 2, bayesian_udf, deterministic=True,
        )
        db.create_function(
            "csfd_score", 1, csfd_score, deterministic=True,
        )
        db.create_function(
            "is_excluded", 1, is_excluded, deterministic=True,
        )

        db.execute("BEGIN")

        tables = {
            row[0] for row in db.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table'"
            )
        }

        if "catalogs" not in tables and "curated_catalogs" not in tables:
            return [], 0, 0, 0

        has_curated = "curated_catalogs" in tables
        has_streaming = "catalogs" in tables

        if curated_source:
            if not has_curated:
                return [], 0, 0, 0
            members = """
                WITH members AS (
                    SELECT DISTINCT
                        CAST(j.value AS INTEGER) AS tmdb_id
                    FROM curated_catalogs AS cc,
                         json_each(cc.ids) AS j
                    WHERE cc.media_type = ?
                      AND cc.source_key = ?
                )
            """
            member_params = [media_type, curated_source]
        elif scope == "global" and not provider_id and has_curated:
            if has_streaming:
                members = """
                    WITH members AS (
                        SELECT DISTINCT
                            CAST(j.value AS INTEGER) AS tmdb_id
                        FROM catalogs AS c,
                             json_each(c.confirmed) AS j
                        WHERE c.media_type = ?
                        UNION
                        SELECT DISTINCT
                            CAST(j.value AS INTEGER) AS tmdb_id
                        FROM curated_catalogs AS cc,
                             json_each(cc.ids) AS j
                        WHERE cc.media_type = ?
                    )
                """
                member_params = [media_type, media_type]
            else:
                members = """
                    WITH members AS (
                        SELECT DISTINCT
                            CAST(j.value AS INTEGER) AS tmdb_id
                        FROM curated_catalogs AS cc,
                             json_each(cc.ids) AS j
                        WHERE cc.media_type = ?
                    )
                """
                member_params = [media_type]
        else:
            if not has_streaming:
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
            member_params = [media_type, provider_id, provider_id]

        if "media_titles" not in tables:
            total = db.execute(
                members + "SELECT COUNT(*) FROM members",
                member_params,
            ).fetchone()[0]

            return [], 0, 0, total

        title_columns = {
            row[1] for row in db.execute("PRAGMA table_info(media_titles)")
        }
        has_indexed_cols = "weighted_score" in title_columns

        if has_indexed_cols:
            col_vote_avg = "COALESCE(t.vote_average, json_extract(t.payload, '$.vote_average'), 0)"
            col_vote_cnt = "COALESCE(t.vote_count, json_extract(t.payload, '$.vote_count'), 0)"
            col_pop = "COALESCE(t.popularity, json_extract(t.payload, '$.popularity'), 0)"
            col_year = (
                "COALESCE(t.release_year, CAST(substr(json_extract(t.payload, "
                f"'$.{date_field}'), 1, 4) AS INTEGER), 0)"
            )
            col_lang = "COALESCE(t.original_language, json_extract(t.payload, '$.original_language'), '')"
            col_poster = (
                "COALESCE(t.has_poster, "
                "CASE WHEN COALESCE(json_extract(t.payload, '$.poster_path'), '') != '' "
                "THEN 1 ELSE 0 END)"
            )
            col_weighted = (
                "COALESCE(t.weighted_score, "
                f"bayesian_rank({col_vote_avg}, {col_vote_cnt}))"
            )
            col_excluded_tv = "COALESCE(t.is_excluded_tv, 0)"
        else:
            col_vote_avg = "COALESCE(json_extract(t.payload, '$.vote_average'), 0)"
            col_vote_cnt = "COALESCE(json_extract(t.payload, '$.vote_count'), 0)"
            col_pop = "COALESCE(json_extract(t.payload, '$.popularity'), 0)"
            col_year = (
                "CAST(substr(json_extract(t.payload, "
                f"'$.{date_field}'), 1, 4) AS INTEGER)"
            )
            col_lang = "COALESCE(json_extract(t.payload, '$.original_language'), '')"
            col_poster = (
                "CASE WHEN COALESCE(json_extract(t.payload, '$.poster_path'), '') != '' "
                "THEN 1 ELSE 0 END"
            )
            col_weighted = f"bayesian_rank({col_vote_avg}, {col_vote_cnt})"
            col_excluded_tv = None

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

        if excluded_set:
            conditions.append("is_excluded(m.tmdb_id) = 0")

        if quality_mode == "curated":
            conditions.append(f"{col_poster} = 1")

            if not min_votes and not max_votes and not min_csfd:
                default_floor = CURATED_MIN_VOTES.get(media_type, 50)
                if original_language in CZ_SK_LANGUAGES or curated_source == "cz_sk_classics":
                    conditions.append(f"{col_vote_cnt} >= 5")
                else:
                    conditions.append(
                        f"({col_vote_cnt} >= ? "
                        f"OR ({col_lang} IN ('cs', 'sk') AND {col_vote_cnt} >= 5))"
                    )
                    params.append(default_floor)

            if media_type == "tv" and not genre_ids:
                if col_excluded_tv is not None:
                    conditions.append(f"{col_excluded_tv} = 0")
                else:
                    excl_placeholders = ",".join(
                        "?" for _ in EXCLUDED_TV_GENRES
                    )
                    conditions.append(f"""
                        NOT EXISTS (
                            SELECT 1
                            FROM json_each(t.payload, '$.genre_ids') AS eg
                            WHERE eg.value IN ({excl_placeholders})
                        )
                    """)
                    params.extend(sorted(EXCLUDED_TV_GENRES))

        if min_rating:
            conditions.append(f"{col_vote_avg} >= ?")
            params.append(min_rating / 10)

        if min_votes:
            conditions.append(f"{col_vote_cnt} >= ?")
            params.append(min_votes)

        if max_votes:
            conditions.append(f"{col_vote_cnt} <= ?")
            params.append(max_votes)

        if year_from:
            conditions.append(f"{col_year} >= ?")
            params.append(year_from)

        if year_to:
            conditions.append(f"{col_year} > 0")
            conditions.append(f"{col_year} <= ?")
            params.append(year_to)

        if original_language:
            conditions.append(f"{col_lang} = ?")
            params.append(original_language)

        if genre_ids:
            placeholders = ",".join("?" for _ in genre_ids)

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

        if min_csfd:
            conditions.append("csfd_score(m.tmdb_id) >= ?")
            params.append(int(min_csfd))
        elif sort_by == "csfd":
            conditions.append("csfd_score(m.tmdb_id) > 0")

        where = " WHERE " + " AND ".join(conditions)

        total = db.execute(
            members + "SELECT COUNT(*) " + source + where,
            params,
        ).fetchone()[0]

        if sort_by == "weighted_shuffle":
            order_clause = (
                f"ORDER BY weighted_rank(m.tmdb_id, {col_vote_avg}, "
                f"{col_vote_cnt}, {col_pop}) ASC, m.tmdb_id"
            )
        elif sort_by == "bayesian":
            order_clause = (
                f"ORDER BY {col_weighted} DESC, {col_vote_cnt} DESC, m.tmdb_id"
            )
        elif sort_by in ("popularity", "trending"):
            order_clause = (
                f"ORDER BY {col_pop} DESC, {col_weighted} DESC, m.tmdb_id"
            )
        elif sort_by == "csfd":
            order_clause = (
                f"ORDER BY csfd_score(m.tmdb_id) DESC, {col_weighted} DESC, m.tmdb_id"
            )
        elif sort_by == "newest":
            order_clause = (
                f"ORDER BY COALESCE(json_extract(t.payload, '$.{date_field}'), '') DESC, "
                f"{col_weighted} DESC, m.tmdb_id"
            )
        else:
            order_clause = "ORDER BY seeded_rank(m.tmdb_id), m.tmdb_id"

        rows = db.execute(
            members
            + "SELECT t.payload "
            + source
            + where
            + f" {order_clause} LIMIT ? OFFSET ?",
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


def get_local_titles_by_ids(media_type, tmdb_ids, db_path=None):
    """Read raw TMDB payloads from local media_titles for a list of IDs."""
    ids = sorted({
        int(v) for v in (tmdb_ids or ())
        if isinstance(v, int) and v > 0
    })
    if not ids or media_type not in ("movie", "tv"):
        return {}

    path = Path(
        db_path or Path(
            os.getenv("DOWNLOADER_STATE_DIR", "/state")
        ) / "streaming_catalog.db"
    )
    if not path.is_file():
        return {}

    results = {}
    try:
        with closing(sqlite3.connect(
            path.resolve().as_uri() + "?mode=ro",
            uri=True,
            timeout=5,
        )) as db:
            tables = {
                row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if "media_titles" not in tables:
                return {}

            for offset in range(0, len(ids), 200):
                batch = ids[offset:offset + 200]
                placeholders = ",".join("?" for _ in batch)
                rows = db.execute(
                    "SELECT tmdb_id, payload FROM media_titles "
                    "WHERE media_type = ? "
                    f"AND tmdb_id IN ({placeholders})",
                    (media_type, *batch),
                )
                for tmdb_id, payload in rows:
                    try:
                        parsed = json.loads(payload)
                    except (ValueError, TypeError):
                        continue
                    if isinstance(parsed, dict):
                        results[tmdb_id] = parsed
    except (sqlite3.Error, OSError):
        return {}

    return results
