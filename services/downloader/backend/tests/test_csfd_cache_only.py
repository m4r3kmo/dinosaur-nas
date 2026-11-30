import json
import os
import tempfile
import time
import unittest

from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from discover.csfd import (
    CACHE_TTL,
    _connect,
    get_cached_ratings,
)

from discover.browse import BrowseCatalog


class CsfdCacheOnlyTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.path = Path(self.temp.name) / "csfd_cache.db"

        self.environment = patch.dict(os.environ, {
            "DOWNLOADER_STATE_DIR": self.temp.name,
            "CZDB_API_KEY": "test-key-not-used",
        })

        self.environment.start()
        self.addCleanup(self.environment.stop)

        self.fetch = patch("discover.csfd._fetch")
        self.remote = self.fetch.start()
        self.addCleanup(self.fetch.stop)
        self.addCleanup(self.remote.assert_not_called)

    def insert(
        self,
        tmdb_id,
        rating,
        media_type="movie",
        age=0,
        status="ok",
    ):
        payload = {
            "csfd_rating": rating,
            "status": status,
        }

        with closing(_connect(self.path)) as db, db:
            db.execute("""
                INSERT OR REPLACE INTO ratings
                (
                    media_type, tmdb_id, imdb_id,
                    payload, fetched_at
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                media_type,
                tmdb_id,
                f"tt{tmdb_id}",
                json.dumps(payload),
                int(time.time()) - age,
            ))

    def test_bulk_cached_ratings(self):
        self.insert(100, 87)
        self.insert(101, 92)
        self.insert(100, 71, media_type="tv")

        self.assertEqual(
            get_cached_ratings(
                "movie", [100, 101, 999]
            ),
            {100: 87, 101: 92},
        )

        self.assertEqual(
            get_cached_ratings("tv", [100]),
            {100: 71},
        )

    def test_old_valid_and_invalid_ratings(self):
        self.insert(100, 0)
        self.insert(101, 101)
        self.insert(102, 80, age=CACHE_TTL + 1)
        self.insert(103, None, status="not_rated")
        self.insert(104, 75)
        self.insert(105, True)
        self.insert(106, 90, status="ambiguous")

        self.assertEqual(
            get_cached_ratings(
                "movie", list(range(100, 107))
            ),
            {102: 80, 104: 75},
        )

    def test_missing_database_is_not_created(self):
        self.assertFalse(self.path.exists())

        self.assertEqual(
            get_cached_ratings("movie", [100]),
            {},
        )

        self.assertFalse(self.path.exists())

    def test_browse_includes_cached_ratings(self):
        self.insert(100, 89)

        catalog = Mock()

        catalog.cached.return_value = {
            "results": [
                {"id": 100},
                {"id": 101},
            ],
            "total_pages": 1,
            "total_results": 2,
        }

        catalog.normalize.side_effect = (
            lambda raw, media_type, provider:
            {"id": raw["id"]}
        )

        catalog.client.poster_url.return_value = None

        result = BrowseCatalog(
            catalog=catalog
        ).browse()

        self.assertEqual(
            result["items"][0]["csfd_rating"], 89
        )

        self.assertIsNone(
            result["items"][1]["csfd_rating"]
        )

        with closing(_connect(self.path)) as db:
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM requests"
                ).fetchone()[0],
                0,
            )

            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM counters"
                ).fetchone()[0],
                0,
            )


if __name__ == "__main__":
    unittest.main()
