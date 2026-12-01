import tempfile
import unittest

from pathlib import Path

from discover.local_catalog import query_local_catalog
from discover.scan_catalogs import CatalogStore


class LocalCatalogTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.path = Path(self.temp.name) / "catalog.db"
        self.store = CatalogStore(self.path)

        self.movies = {
            i: {
                "id": i,
                "title": f"Movie {i}",
                "adult": False,
                "release_date": "1995-01-01"
                    if i % 2 == 0 else "2020-01-01",
                "vote_average": 8 if i % 2 == 0 else 6,
                "vote_count": 100 + i,
                "original_language":
                    "en" if i % 2 == 0 else "de",
                "genre_ids":
                    [28] if i % 2 == 0 else [35],
            }
            for i in range(1, 46)
        }

        self.store.observe(
            8, "movie", set(self.movies),
            metadata=self.movies,
        )

        self.store.observe(
            337, "movie", {1, 2, 3},
            metadata=self.movies,
        )

        self.store.observe(
            8, "tv", {1},
            metadata={
                1: {"id": 1, "name": "Series 1"}
            },
        )

    def browse(self, kind="movie", **kwargs):
        return query_local_catalog(
            kind, db_path=self.path, **kwargs
        )

    def test_seeded_pagination(self):
        pages = [
            self.browse(seed=123, page=page)[0]
            for page in (1, 2, 3)
        ]

        ids = [
            item["id"]
            for page in pages
            for item in page
        ]

        self.assertEqual(len(ids), 45)
        self.assertEqual(len(set(ids)), 45)

        self.assertEqual(
            pages[0],
            self.browse(seed=123)[0],
        )

        self.assertNotEqual(
            pages[0],
            self.browse(seed=456)[0],
        )

    def test_provider_deduplication(self):
        _, total, indexed, catalog_total = self.browse()

        self.assertEqual(total, 45)
        self.assertEqual(indexed, 45)
        self.assertEqual(catalog_total, 45)

    def test_provider_filter(self):
        rows, total, _, _ = self.browse(provider_id=337)

        self.assertEqual(total, 3)
        self.assertEqual(
            {row["id"] for row in rows},
            {1, 2, 3},
        )

    def test_combined_filters(self):
        rows, total, _, _ = self.browse(
            min_rating=70,
            min_votes=100,
            max_votes=130,
            genre_ids=(28,),
            year_from=1990,
            year_to=1999,
            original_language="en",
        )

        self.assertEqual(total, 15)

        self.assertTrue(all(
            row["id"] % 2 == 0
            for row in rows
        ))

    def test_movie_and_series_separation(self):
        rows, total, _, _ = self.browse("tv")

        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["name"], "Series 1")

    def test_removed_title_excluded(self):
        remaining = set(self.movies) - {45}

        for _ in range(2):
            self.store.observe(
                8, "movie", remaining
            )

        _, total, _, _ = self.browse()

        self.assertEqual(total, 44)

    def test_missing_database(self):
        result = query_local_catalog(
            "movie",
            db_path=self.path.parent / "missing.db",
        )

        self.assertEqual(result, ([], 0, 0, 0))

        self.assertFalse(
            (self.path.parent / "missing.db").exists()
        )


if __name__ == "__main__":
    unittest.main()
