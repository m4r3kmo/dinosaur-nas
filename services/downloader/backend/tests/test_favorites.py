import tempfile
import unittest

from pathlib import Path
from discover.favorites import FavoritesStore


class FavoritesTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "favorites.sqlite3"
        self.store = FavoritesStore(self.path)

        self.movie = {
            "id": 123,
            "media_type": "movie",
            "title": "Test Movie",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_persistence(self):
        self.store.add("user-a", self.movie)

        reopened = FavoritesStore(self.path)

        self.assertEqual(
            reopened.list("user-a")[0]["title"],
            "Test Movie",
        )

    def test_user_isolation(self):
        self.store.add("user-a", self.movie)
        self.assertEqual(self.store.list("user-b"), [])

        self.store.remove("user-b", "movie", 123)
        self.assertEqual(len(self.store.list("user-a")), 1)

    def test_no_duplicates(self):
        self.store.add("user-a", self.movie)
        self.store.add("user-a", self.movie)
        self.assertEqual(len(self.store.list("user-a")), 1)

    def test_movie_and_series_identity(self):
        self.store.add("user-a", self.movie)

        self.store.add("user-a", {
            **self.movie,
            "media_type": "tv",
        })

        self.assertEqual(len(self.store.list("user-a")), 2)

    def test_remove_favorite(self):
        self.store.add("user-a", self.movie)
        self.store.remove("user-a", "movie", 123)
        self.assertEqual(self.store.list("user-a"), [])

    def test_repeated_remove_is_safe(self):
        self.store.remove("user-a", "movie", 123)
        self.store.remove("user-a", "movie", 123)
        self.assertEqual(self.store.list("user-a"), [])

    def test_original_added_at_preserved(self):
        self.store.add("user-a", self.movie)
        timestamp = self.store.list("user-a")[0]["added_at"]

        self.store.add("user-a", {
            **self.movie,
            "title": "Updated title",
        })

        self.assertEqual(
            self.store.list("user-a")[0]["added_at"],
            timestamp,
        )
