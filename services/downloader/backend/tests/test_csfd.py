import json
import os
import tempfile
import unittest

from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from discover import csfd


class CsfdTests(unittest.TestCase):

    NOW = 1800000000
    TMDB_ID = 12345
    IMDB_ID = "tt18224594"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.db = Path(tmp.name) / "csfd_cache.db"

        env = patch.dict(
            os.environ,
            {"CZDB_API_KEY": "unit-test"}
        )
        env.start()
        self.addCleanup(env.stop)

        clock = patch.object(
            csfd.time,
            "time",
            return_value=self.NOW
        )
        clock.start()
        self.addCleanup(clock.stop)

    def response(self, rating):
        return {
            "results": [{
                "tmdb_id": self.TMDB_ID,
                "imdb_id": self.IMDB_ID,
                "druh": "series",
                "hodnoceni": rating,
            }]
        }

    def get_rating(self):
        return csfd.get_rating(
            tmdb_id=self.TMDB_ID,
            imdb_id=self.IMDB_ID,
            media_type="tv",
            db_path=self.db,
        )

    def test_valid_rating(self):
        for rating in (1, 53, 91, 100):
            with self.subTest(rating=rating):
                result = csfd._normalize(
                    self.response(f"{rating}%"),
                    self.TMDB_ID,
                    self.IMDB_ID,
                    "tv",
                )

                self.assertEqual(
                    result["csfd_rating"], rating
                )
                self.assertEqual(result["status"], "ok")

    def test_unavailable_rating(self):
        for rating in ("0%", "00%", "", None, "101%"):
            with self.subTest(rating=rating):
                result = csfd._normalize(
                    self.response(rating),
                    self.TMDB_ID,
                    self.IMDB_ID,
                    "tv",
                )

                self.assertIsNone(
                    result["csfd_rating"]
                )
                self.assertEqual(
                    result["status"], "not_rated"
                )

    def test_legacy_cached_zero(self):
        payload = {
            "csfd_rating": 0,
            "status": "ok",
        }

        with closing(csfd._connect(self.db)) as db, db:
            db.execute("""
                INSERT INTO ratings
                VALUES (?, ?, ?, ?, ?)
            """, (
                "tv",
                self.TMDB_ID,
                self.IMDB_ID,
                json.dumps(payload),
                self.NOW,
            ))

        with patch.object(csfd, "_fetch") as fetch:
            result = self.get_rating()

            self.assertIsNone(result["csfd_rating"])
            self.assertEqual(
                result["status"], "not_rated"
            )
            fetch.assert_not_called()

    def test_cache_prevents_duplicate_request(self):
        with patch.object(
            csfd,
            "_fetch",
            return_value=self.response("53%"),
        ) as fetch:

            first = self.get_rating()
            second = self.get_rating()

            self.assertEqual(first["csfd_rating"], 53)
            self.assertEqual(second, first)

            fetch.assert_called_once()

    def test_daily_request_limit(self):
        self.assertEqual(csfd.DAILY_LIMIT, 90)

        with closing(csfd._connect(self.db)) as db, db:
            db.executemany("""
                INSERT INTO requests
                VALUES (?, ?, ?)
            """, [
                ("movie", i, self.NOW - 60)
                for i in range(1, 90)
            ])

        with patch.object(
            csfd,
            "_fetch",
            return_value=self.response("53%"),
        ) as fetch:

            allowed = self.get_rating()

            self.assertEqual(
                allowed["csfd_rating"], 53
            )

            blocked = csfd.get_rating(
                tmdb_id=99999,
                imdb_id="tt9999999",
                db_path=self.db,
            )

            self.assertEqual(
                blocked["status"], "rate_limited"
            )

            # Cache remains available after reaching limit.
            cached = self.get_rating()

            self.assertEqual(
                cached["csfd_rating"], 53
            )

            fetch.assert_called_once()

        with closing(csfd._connect(self.db)) as db:
            count = db.execute(
                "SELECT COUNT(*) FROM requests"
            ).fetchone()[0]

            self.assertEqual(count, 90)

    def test_expired_request_window(self):
        with closing(csfd._connect(self.db)) as db, db:
            db.executemany("""
                INSERT INTO requests
                VALUES (?, ?, ?)
            """, [
                (
                    "movie",
                    i,
                    self.NOW - csfd.REQUEST_WINDOW - 1
                )
                for i in range(1, 91)
            ])

        with patch.object(
            csfd,
            "_fetch",
            return_value=self.response("53%"),
        ) as fetch:

            result = self.get_rating()

            self.assertEqual(
                result["csfd_rating"], 53
            )
            fetch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
