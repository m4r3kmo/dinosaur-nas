import os
import sqlite3
from contextlib import closing
import tempfile
import time
import unittest

from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from discover import csfd


class PermanentCsfdTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.db = Path(self.temp.name) / "csfd.db"

        env = patch.dict(os.environ, {
            "CZDB_API_KEY": "test-key",
        })
        env.start()
        self.addCleanup(env.stop)

        self.fetch = patch.object(csfd, "_fetch")
        self.mock_fetch = self.fetch.start()
        self.addCleanup(self.fetch.stop)

        self.mock_fetch.return_value = self.response(80)

        self.get_rating()

        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "UPDATE ratings SET fetched_at = ?",
                (int(time.time()) - 400 * 86400,),
            )
            db.execute("DELETE FROM requests")

        self.mock_fetch.reset_mock()

    def response(self, rating):
        return {
            "results": [{
                "tmdb_id": 123,
                "imdb_id": "tt1234567",
                "druh": "movie",
                "hodnoceni": f"{rating}%",
                "csfd_id": 123,
            }]
        }

    def get_rating(self, refresh=False):
        return csfd.get_rating(
            123,
            "tt1234567",
            "movie",
            self.db,
            refresh=refresh,
        )

    def test_old_rating_remains_visible(self):
        self.assertEqual(
            self.get_rating()["csfd_rating"], 80
        )

        self.assertEqual(
            csfd.get_cached_ratings(
                "movie", [123], self.db
            ),
            {123: 80},
        )

        self.mock_fetch.assert_not_called()

    def test_detail_refresh_updates_rating(self):
        self.mock_fetch.return_value = self.response(85)

        result = self.get_rating(refresh=True)

        self.assertEqual(result["csfd_rating"], 85)
        self.mock_fetch.assert_called_once()

    def test_failed_refresh_preserves_rating(self):
        self.mock_fetch.side_effect = URLError("offline")

        result = self.get_rating(refresh=True)

        self.assertEqual(result["csfd_rating"], 80)
        self.assertEqual(
            self.get_rating()["csfd_rating"], 80
        )

    def test_negative_refresh_preserves_rating(self):
        self.mock_fetch.return_value = {
            "response": "False"
        }

        result = self.get_rating(refresh=True)

        self.assertEqual(result["csfd_rating"], 80)

        self.assertEqual(
            csfd.get_cached_ratings(
                "movie", [123], self.db
            ),
            {123: 80},
        )

    def test_daily_limit_preserves_old_rating(self):
        now = int(time.time())

        with closing(sqlite3.connect(self.db)) as db, db:
            db.executemany(
                """
                INSERT INTO requests
                (media_type, tmdb_id, requested_at)
                VALUES (?, ?, ?)
                """,
                [
                    ("movie", 1000 + i, now)
                    for i in range(90)
                ],
            )

        result = self.get_rating(refresh=True)

        self.assertEqual(result["csfd_rating"], 80)
        self.mock_fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
