import json
import os
import sqlite3
import tempfile
import time
import unittest

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from discover import csfd, enrich_csfd


class CsfdEnrichmentTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.state = Path(self.temp.name)
        self.db = self.state / "csfd_cache.db"

        env = patch.dict(os.environ, {
            "CZDB_API_KEY": "test-key",
            "DOWNLOADER_STATE_DIR": str(self.state),
        })

        env.start()
        self.addCleanup(env.stop)

    def seed_requests(self, count):
        with closing(csfd._connect(self.db)) as db, db:
            db.executemany("""
                INSERT INTO requests
                (media_type, tmdb_id, requested_at)
                VALUES (?, ?, ?)
            """, [
                ("movie", 10000 + i, int(time.time()))
                for i in range(count)
            ])

    def used_requests(self):
        with closing(csfd._connect(self.db)) as db:
            return db.execute(
                "SELECT COUNT(*) FROM requests"
            ).fetchone()[0]

    def get_rating(self, tmdb_id, background=False):
        return csfd.get_rating(
            tmdb_id,
            f"tt{tmdb_id:07d}",
            "movie",
            self.db,
            background=background,
        )

    @patch.object(csfd, "_fetch")
    def test_background_limit(self, fetch):
        self.seed_requests(60)

        result = self.get_rating(123, background=True)

        self.assertEqual(result["status"], "rate_limited")
        self.assertEqual(self.used_requests(), 60)
        fetch.assert_not_called()

    @patch.object(csfd, "_fetch")
    def test_shared_daily_budget(self, fetch):
        self.seed_requests(60)

        fetch.return_value = {"response": "False"}

        for i in range(30):
            self.get_rating(100 + i)

        result = self.get_rating(999)

        self.assertEqual(result["status"], "rate_limited")
        self.assertEqual(self.used_requests(), 90)
        self.assertEqual(fetch.call_count, 30)

    @patch.object(csfd, "_fetch")
    def test_concurrent_background_requests(self, fetch):
        self.seed_requests(59)

        fetch.return_value = {"response": "False"}

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(
                lambda i: self.get_rating(
                    100 + i, background=True
                ),
                range(8)
            ))

        self.assertEqual(self.used_requests(), 60)
        fetch.assert_called_once()

    @patch.object(csfd, "_fetch")
    def test_concurrent_global_limit(self, fetch):
        self.seed_requests(89)

        fetch.return_value = {"response": "False"}

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(
                self.get_rating,
                range(100, 108)
            ))

        self.assertEqual(self.used_requests(), 90)
        fetch.assert_called_once()

    @patch.object(csfd, "_fetch")
    def test_shared_automatic_limit(self, fetch):
        self.seed_requests(59)
        fetch.return_value = {"response": "False"}

        def request(i):
            return csfd.get_rating(
                500 + i,
                f"tt{500 + i:07d}",
                "movie",
                self.db,
                automatic=(i % 2 == 0),
                background=(i % 2 == 1),
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(request, range(16)))

        self.assertEqual(self.used_requests(), 60)
        fetch.assert_called_once()

        self.get_rating(999)

        self.assertEqual(self.used_requests(), 61)
        self.assertEqual(fetch.call_count, 2)

    @patch.object(csfd, "_fetch")
    def test_shared_automatic_limit(self, fetch):
        self.seed_requests(59)
        fetch.return_value = {"response": "False"}

        def request(i):
            return csfd.get_rating(
                500 + i,
                f"tt{500 + i:07d}",
                "movie",
                self.db,
                automatic=(i % 2 == 0),
                background=(i % 2 == 1),
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(request, range(16)))

        self.assertEqual(self.used_requests(), 60)
        fetch.assert_called_once()

        self.get_rating(999)

        self.assertEqual(self.used_requests(), 61)
        self.assertEqual(fetch.call_count, 2)

    def create_catalog(self):
        path = self.state / "streaming_catalog.db"

        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""
                CREATE TABLE catalogs (
                    provider_id INTEGER,
                    media_type TEXT,
                    confirmed TEXT
                )
            """)

            db.executemany("""
                INSERT INTO catalogs VALUES (?, ?, ?)
            """, [
                (8, "movie", json.dumps([1, 2, 3])),
                (337, "movie", json.dumps([2, 3, 4])),
                (8, "tv", json.dumps([2, 5])),
            ])

    def test_catalog_deduplication(self):
        self.create_catalog()

        pending = enrich_csfd.candidates(self.state)

        self.assertEqual(len(pending), 6)
        self.assertEqual(pending[0], ("movie", 2))

        self.assertIn(("movie", 2), pending)
        self.assertIn(("tv", 2), pending)

    @patch.object(enrich_csfd, "DiscoverCatalog")
    @patch.object(csfd, "_fetch")
    def test_dry_run_no_external_requests(
        self, fetch, catalog
    ):
        self.create_catalog()

        with patch("sys.argv", [
            "enrich_csfd", "--limit", "3"
        ]):
            self.assertEqual(enrich_csfd.main(), 0)

        fetch.assert_not_called()
        catalog.assert_not_called()
        self.assertFalse(self.db.exists())


if __name__ == "__main__":
    unittest.main()
