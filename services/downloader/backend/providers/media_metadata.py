import logging
import urllib.error
import json
import hashlib
import os
import re
import sqlite3
import threading
import time

from contextlib import closing
from pathlib import Path

from .webshare import WebShareProvider
from .fastshare_details import (
    detail_url,
    fetch_fastshare_metadata,
)


logger = logging.getLogger(__name__)


CACHE_TTL = 30 * 24 * 60 * 60
ERROR_TTL = 300

REQUEST_SLOTS = threading.BoundedSemaphore(2)

KEY_LOCKS = [
    threading.Lock() for _ in range(64)
]


def connect(db_path=None):
    path = Path(
        db_path or Path(
            os.getenv("DOWNLOADER_STATE_DIR", "/state")
        ) / "media_metadata.db"
    )

    path.parent.mkdir(parents=True, exist_ok=True)

    db = sqlite3.connect(path, timeout=5)

    db.execute("""
        CREATE TABLE IF NOT EXISTS metadata (
            provider TEXT NOT NULL,
            file_id TEXT NOT NULL,
            payload TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            PRIMARY KEY (provider, file_id)
        )
    """)

    db.commit()

    return db


def read_cache(provider, file_id, db_path=None):
    with closing(connect(db_path)) as db:
        row = db.execute("""
            SELECT payload
            FROM metadata
            WHERE provider = ?
              AND file_id = ?
              AND expires_at > ?
        """, (
            provider,
            file_id,
            int(time.time()),
        )).fetchone()

    if row:
        try:
            return json.loads(row[0])
        except ValueError:
            pass

    return None


def write_cache(
    provider, file_id, result, ttl, db_path=None
):
    now = int(time.time())

    with closing(connect(db_path)) as db, db:

        db.execute(
            "DELETE FROM metadata WHERE expires_at <= ?",
            (now,),
        )

        db.execute("""
            INSERT INTO metadata
                (provider, file_id, payload, expires_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(provider, file_id)
            DO UPDATE SET
                payload = excluded.payload,
                expires_at = excluded.expires_at
        """, (
            provider,
            file_id,
            json.dumps(result),
            now + ttl,
        ))


def get_metadata(
    provider, file_id, db_path=None, *, filename=None
):

    patterns = {
        "fastshare": r"[0-9]{1,20}",
        "webshare": r"[a-zA-Z0-9]{1,64}",
    }

    if provider not in patterns:
        raise ValueError("Unsupported provider")

    if not re.fullmatch(patterns[provider], file_id):
        raise ValueError("Invalid file ID")

    cache_id = file_id

    if provider == "fastshare":
        if os.getenv(
            "FASTSHARE_METADATA_ENABLED", "false"
        ).lower() != "true":
            return {
                "status": "unsupported",
                "metadata": None,
            }

        detail_url(file_id, filename)

        digest = hashlib.sha256(
            filename.lower().encode("utf-8")
        ).hexdigest()

        cache_id = f"{file_id}:{digest}"

    key = (provider, cache_id)

    lock = KEY_LOCKS[
        hash(key) % len(KEY_LOCKS)
    ]

    with lock:

        cached = read_cache(
            provider, cache_id, db_path
        )

        if cached is not None:
            return cached

        if not REQUEST_SLOTS.acquire(blocking=False):
            return {
                "status": "busy",
                "metadata": None,
            }

        try:
            if provider == "fastshare":
                metadata = fetch_fastshare_metadata(
                    file_id, filename
                )
            else:
                metadata = WebShareProvider().file_info(
                    file_id
                )

            available = bool(
                metadata and any(
                    metadata.get(field)
                    for field in (
                        "resolution",
                        "duration",
                        "codec",
                        "video",
                        "audio",
                    )
                )
            )

            if available:
                metadata["audio_languages"] = sorted(
                    {
                        language.upper()
                        for language in
                        metadata.get("audio_languages", [])
                        if language
                    } | {
                        stream["language"].upper()
                        for stream in metadata.get("audio", [])
                        if stream.get("language")
                    }
                )

                result = {
                    "status": "ok",
                    "metadata": metadata,
                }

                ttl = CACHE_TTL

            else:
                result = {
                    "status": "not_available",
                    "metadata": None,
                }

                ttl = ERROR_TTL

        except Exception as exc:
            logger.warning(
                "Metadata request failed: "
                "provider=%s file_id=%s error=%s http_status=%s",
                provider,
                file_id,
                type(exc).__name__,
                (
                    exc.code
                    if isinstance(exc, urllib.error.HTTPError)
                    else "-"
                ),
            )

            result = {
                "status": "unavailable",
                "metadata": None,
            }

            ttl = ERROR_TTL

        finally:
            REQUEST_SLOTS.release()

        write_cache(
            provider,
            cache_id,
            result,
            ttl,
            db_path,
        )

        return result
