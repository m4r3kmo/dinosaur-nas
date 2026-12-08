import json
import os
import sqlite3

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


class FavoritesStore:
    def __init__(self, db_path=None):
        self.path = Path(
            db_path or Path(
                os.getenv("DOWNLOADER_STATE_DIR", "/state")
            ) / "favorites.sqlite3"
        )

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)

        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row

        try:
            db.execute("""
                CREATE TABLE IF NOT EXISTS favorites (
                    user_id TEXT NOT NULL,
                    media_type TEXT NOT NULL
                        CHECK (media_type IN ('movie', 'tv')),
                    tmdb_id INTEGER NOT NULL,
                    metadata TEXT NOT NULL,
                    added_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, media_type, tmdb_id)
                )
            """)
            db.commit()
            return db
        except Exception:
            db.close()
            raise

    def list(self, user_id):
        with closing(self.connect()) as db:
            rows = db.execute("""
                SELECT metadata, added_at
                FROM favorites
                WHERE user_id = ?
                ORDER BY added_at DESC, tmdb_id DESC
            """, (user_id,)).fetchall()

        return [
            {
                **json.loads(row["metadata"]),
                "added_at": row["added_at"],
            }
            for row in rows
        ]

    def add(self, user_id, item):
        now = datetime.now(timezone.utc).isoformat()

        with closing(self.connect()) as db, db:
            db.execute("""
                INSERT INTO favorites (
                    user_id, media_type, tmdb_id,
                    metadata, added_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, media_type, tmdb_id)
                DO UPDATE SET metadata = excluded.metadata
            """, (
                user_id,
                item["media_type"],
                item["id"],
                json.dumps(item, ensure_ascii=False),
                now,
            ))

    def remove(self, user_id, media_type, tmdb_id):
        with closing(self.connect()) as db, db:
            db.execute("""
                DELETE FROM favorites
                WHERE user_id = ?
                  AND media_type = ?
                  AND tmdb_id = ?
            """, (user_id, media_type, tmdb_id))
