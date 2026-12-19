import json
import os
import sqlite3
import tempfile
import time
import unittest

from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from discover import csfd, enrich_csfd, scan_catalogs
from discover.catalog import DiscoverCatalog
from discover.local_catalog import query_local_catalog
from discover.scan_catalogs import CatalogStore
from discover.scoring import bayesian_score
from discover.tmdb import TMDBClient


class SmartCatalogTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.state = Path(self.temp.name)
        self.catalog_db = self.state / "streaming_catalog.db"
        self.csfd_db = self.state / "csfd_cache.db"

        env = patch.dict(os.environ, {
            "DOWNLOADER_STATE_DIR": str(self.state),
        })
        env.start()
        self.addCleanup(env.stop)

    def _seed_csfd(self, media_type, tmdb_id, rating):
        payload = {
            "csfd_rating": rating,
            "csfd_id": tmdb_id * 10,
            "csfd_url": f"https://www.csfd.cz/film/{tmdb_id * 10}/",
            "status": "ok",
        }
        with closing(csfd._connect(self.csfd_db)) as db, db:
            db.execute("""
                INSERT OR REPLACE INTO ratings
                    (media_type, tmdb_id, imdb_id, payload, fetched_at)
                VALUES (?, ?, ?, ?, ?)
            """, (
                media_type,
                tmdb_id,
                f"tt{tmdb_id:07d}",
                json.dumps(payload),
                int(time.time()),
            ))

    def test_bayesian_score_dampens_low_vote_outliers(self):
        low_votes = bayesian_score(9.5, 3, "movie")
        classic = bayesian_score(8.2, 5000, "movie")
        unrated = bayesian_score(0, 0, "movie")

        self.assertEqual(unrated, 0.0)
        self.assertLess(low_votes, 6.7)
        self.assertGreater(classic, 8.0)
        self.assertGreater(classic, low_votes)

    def test_legacy_schema_migration_backfills_columns(self):
        with closing(sqlite3.connect(self.catalog_db)) as db, db:
            db.executescript("""
                CREATE TABLE catalogs (
                    provider_id INTEGER NOT NULL,
                    media_type TEXT NOT NULL,
                    confirmed TEXT NOT NULL,
                    observed TEXT NOT NULL,
                    scanned_at TEXT NOT NULL,
                    PRIMARY KEY (provider_id, media_type)
                );
                CREATE TABLE media_titles (
                    media_type TEXT NOT NULL,
                    tmdb_id INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (media_type, tmdb_id)
                );
            """)
            db.execute(
                "INSERT INTO media_titles VALUES (?, ?, ?, ?)",
                (
                    "movie",
                    10,
                    json.dumps({
                        "id": 10,
                        "title": "Legacy Classic",
                        "release_date": "1999-03-31",
                        "vote_average": 8.2,
                        "vote_count": 4000,
                        "popularity": 55.0,
                        "original_language": "en",
                        "poster_path": "/matrix.jpg",
                    }),
                    "2026-01-01T00:00:00+00:00",
                ),
            )

        store = CatalogStore(self.catalog_db)
        with closing(store.connect()) as db:
            row = db.execute(
                "SELECT release_year, has_poster, weighted_score "
                "FROM media_titles WHERE media_type='movie' AND tmdb_id=10"
            ).fetchone()

        self.assertEqual(row["release_year"], 1999)
        self.assertEqual(row["has_poster"], 1)
        self.assertGreater(row["weighted_score"], 8.0)

    def test_curated_sources_union_scope_and_quality_floor(self):
        store = CatalogStore(self.catalog_db)

        streaming_movies = {
            1: {
                "id": 1, "title": "Good Stream", "poster_path": "/1.jpg",
                "vote_average": 7.5, "vote_count": 600, "popularity": 20,
                "release_date": "2021-05-01", "original_language": "en",
                "genre_ids": [18],
            },
            2: {
                "id": 2, "title": "No Poster Junk", "poster_path": None,
                "vote_average": 8.0, "vote_count": 300, "popularity": 10,
                "release_date": "2021-05-01", "original_language": "en",
                "genre_ids": [18],
            },
            3: {
                "id": 3, "title": "Low Vote Outlier", "poster_path": "/3.jpg",
                "vote_average": 9.2, "vote_count": 4, "popularity": 2,
                "release_date": "2021-05-01", "original_language": "en",
                "genre_ids": [18],
            },
        }
        store.observe(8, "movie", {1, 2, 3}, metadata=streaming_movies)

        curated_movies = {
            10: {
                "id": 10, "title": "Cinema Hit", "poster_path": "/10.jpg",
                "vote_average": 8.4, "vote_count": 3500, "popularity": 95,
                "release_date": "2025-11-01", "original_language": "en",
                "genre_ids": [878],
            },
        }
        store.save_curated(
            "recent_cinema", "movie", {10}, metadata=curated_movies
        )

        cz_movies = {
            20: {
                "id": 20, "title": "Pelisky", "poster_path": "/20.jpg",
                "vote_average": 8.1, "vote_count": 12, "popularity": 8,
                "release_date": "1999-04-08", "original_language": "cs",
                "genre_ids": [35, 18],
            },
        }
        store.save_curated(
            "cz_sk_classics", "movie", {20}, metadata=cz_movies
        )

        # Global curated discover includes streaming + curated + CZ (>=5 votes),
        # excludes no-poster and 4-vote EN outlier.
        rows, total, _, _ = query_local_catalog(
            "movie",
            db_path=self.catalog_db,
            scope="global",
            quality_mode="curated",
            sort_by="bayesian",
        )
        self.assertEqual([r["id"] for r in rows], [10, 1, 20])
        self.assertEqual(total, 3)

        # Streaming scope excludes curated-only titles.
        rows_stream, _, _, _ = query_local_catalog(
            "movie",
            db_path=self.catalog_db,
            scope="streaming",
            quality_mode="curated",
            sort_by="bayesian",
        )
        self.assertEqual([r["id"] for r in rows_stream], [1])

        # Specific curated source isolates recent_cinema.
        rows_cinema, _, _, _ = query_local_catalog(
            "movie",
            db_path=self.catalog_db,
            curated_source="recent_cinema",
            quality_mode="curated",
            sort_by="popularity",
        )
        self.assertEqual([r["id"] for r in rows_cinema], [10])

    def test_tv_quality_floor_excludes_talk_and_reality(self):
        store = CatalogStore(self.catalog_db)
        shows = {
            1: {
                "id": 1, "name": "Great Drama", "poster_path": "/1.jpg",
                "vote_average": 8.5, "vote_count": 800, "popularity": 50,
                "first_air_date": "2022-01-01", "original_language": "en",
                "genre_ids": [18],
            },
            2: {
                "id": 2, "name": "Random Talk Show", "poster_path": "/2.jpg",
                "vote_average": 7.2, "vote_count": 400, "popularity": 60,
                "first_air_date": "2022-01-01", "original_language": "en",
                "genre_ids": [10767],
            },
            3: {
                "id": 3, "name": "Cooking Reality", "poster_path": "/3.jpg",
                "vote_average": 7.5, "vote_count": 300, "popularity": 40,
                "first_air_date": "2022-01-01", "original_language": "ja",
                "genre_ids": [10764],
            },
        }
        store.observe(8, "tv", {1, 2, 3}, metadata=shows)

        rows, total, _, _ = query_local_catalog(
            "tv",
            db_path=self.catalog_db,
            quality_mode="curated",
            sort_by="bayesian",
        )
        self.assertEqual([r["id"] for r in rows], [1])
        self.assertEqual(total, 1)

    def test_csfd_filter_sort_and_exclude_ids(self):
        store = CatalogStore(self.catalog_db)
        movies = {
            i: {
                "id": i, "title": f"Film {i}", "poster_path": f"/{i}.jpg",
                "vote_average": 7.0, "vote_count": 500, "popularity": 20,
                "release_date": "2020-01-01", "original_language": "en",
                "genre_ids": [18],
            }
            for i in (1, 2, 3, 4)
        }
        store.observe(8, "movie", {1, 2, 3, 4}, metadata=movies)

        self._seed_csfd("movie", 1, 72)
        self._seed_csfd("movie", 2, 91)
        self._seed_csfd("movie", 3, 84)
        # Film 4 has no CSFD rating

        rows, total, _, _ = query_local_catalog(
            "movie",
            db_path=self.catalog_db,
            csfd_db_path=self.csfd_db,
            quality_mode="curated",
            sort_by="csfd",
            min_csfd=80,
            exclude_ids={2},
        )
        self.assertEqual(total, 1)
        self.assertEqual([r["id"] for r in rows], [3])

    def test_weighted_shuffle_deterministic_and_unique_across_pages(self):
        store = CatalogStore(self.catalog_db)
        movies = {
            i: {
                "id": i,
                "title": f"Movie {i}",
                "poster_path": f"/{i}.jpg",
                "vote_average": 8.5 if i <= 15 else 5.8,
                "vote_count": 3000 if i <= 15 else 60,
                "popularity": 80 if i <= 15 else 2,
                "release_date": "2018-01-01",
                "original_language": "en",
                "genre_ids": [28],
            }
            for i in range(1, 41)
        }
        store.observe(8, "movie", set(movies), metadata=movies)

        p1, total, _, _ = query_local_catalog(
            "movie", db_path=self.catalog_db,
            quality_mode="curated", sort_by="weighted_shuffle",
            seed=42, page=1,
        )
        p2, _, _, _ = query_local_catalog(
            "movie", db_path=self.catalog_db,
            quality_mode="curated", sort_by="weighted_shuffle",
            seed=42, page=2,
        )
        p1_again, _, _, _ = query_local_catalog(
            "movie", db_path=self.catalog_db,
            quality_mode="curated", sort_by="weighted_shuffle",
            seed=42, page=1,
        )

        self.assertEqual(total, 40)
        self.assertEqual(p1, p1_again)
        all_ids = [r["id"] for r in p1 + p2]
        self.assertEqual(len(set(all_ids)), 40)
        # Strong majority of top-tier movies (1..15) should land on page 1
        top_on_p1 = sum(1 for r in p1 if r["id"] <= 15)
        self.assertGreaterEqual(top_on_p1, 12)

    @patch.object(scan_catalogs, "sleep")
    def test_page_limit_exceeded_falls_back_to_sliced_scan(self, _sleep):
        client = Mock()

        def fake_get(path, **params):
            if "primary_release_date.lte" not in params:
                return {
                    "page": 1,
                    "total_pages": 620,
                    "total_results": 12400,
                    "results": [],
                }
            if params.get("primary_release_date.lte") == "1999-12-31":
                return {
                    "page": 1,
                    "total_pages": 1,
                    "total_results": 1,
                    "results": [{"id": 101, "title": "Oldie"}],
                }
            return {
                "page": 1,
                "total_pages": 0,
                "total_results": 0,
                "results": [],
            }

        client.get.side_effect = fake_get
        metadata = {}
        ids = scan_catalogs.fetch_catalog_with_retry(
            client, 8, "movie", metadata=metadata
        )
        self.assertEqual(ids, {101})
        self.assertIn(101, metadata)

    def test_csfd_enrichment_prioritizes_bayesian_quality(self):
        store = CatalogStore(self.catalog_db)
        movies = {
            1: {
                "id": 1, "title": "Obscure", "poster_path": "/1.jpg",
                "vote_average": 5.2, "vote_count": 10, "popularity": 1.0,
            },
            2: {
                "id": 2, "title": "Masterpiece", "poster_path": "/2.jpg",
                "vote_average": 8.7, "vote_count": 9000, "popularity": 90.0,
            },
        }
        store.observe(8, "movie", {1, 2}, metadata=movies)

        pending = enrich_csfd.candidates(self.state)
        self.assertEqual(pending[0], ("movie", 2))

    def test_details_collection_person_and_for_you(self):
        self._seed_csfd("movie", 500, 88)
        self._seed_csfd("movie", 501, 82)

        catalog = DiscoverCatalog.__new__(DiscoverCatalog)
        client = Mock()
        catalog.client = client
        client.poster_url.side_effect = TMDBClient.poster_url
        client.profile_url.side_effect = TMDBClient.profile_url
        catalog.cached = lambda key, loader: loader()

        client.details.return_value = {
            "id": 100,
            "title": "Pirates of the Caribbean",
            "original_title": "Pirates of the Caribbean",
            "release_date": "2003-07-09",
            "vote_average": 7.8,
            "vote_count": 20000,
            "popularity": 90,
            "poster_path": "/p1.jpg",
            "backdrop_path": "/b1.jpg",
            "belongs_to_collection": {
                "id": 295,
                "name": "Pirates Collection",
                "poster_path": "/col.jpg",
                "backdrop_path": "/colb.jpg",
            },
            "translations": {
                "translations": [
                    {
                        "iso_3166_1": "CZ",
                        "data": {"title": "Piráti z Karibiku"},
                    },
                ],
            },
            "credits": {
                "crew": [
                    {"id": 7, "name": "Gore Verbinski", "job": "Director", "profile_path": "/g.jpg"},
                ],
                "cast": [
                    {"id": 85, "name": "Johnny Depp", "character": "Jack Sparrow", "profile_path": "/j.jpg"},
                ],
            },
            "recommendations": {
                "results": [
                    {
                        "id": 500,
                        "media_type": "movie",
                        "title": "Master and Commander",
                        "release_date": "2003-11-14",
                        "vote_average": 7.5,
                        "vote_count": 3000,
                        "popularity": 30,
                        "poster_path": "/500.jpg",
                    },
                ],
            },
        }

        detail = catalog.details("movie", 100)
        self.assertEqual(detail["local_title"], "Piráti z Karibiku")
        self.assertEqual(detail["collection"]["id"], 295)
        self.assertEqual(detail["directors"][0]["name"], "Gore Verbinski")
        self.assertEqual(detail["cast"][0]["name"], "Johnny Depp")
        self.assertEqual(detail["recommendations"][0]["csfd_rating"], 88)

        client.collection.return_value = {
            "id": 295,
            "name": "Pirates Collection",
            "overview": "Swashbuckling saga",
            "parts": [
                {"id": 501, "title": "Part 2", "release_date": "2006-07-06", "vote_average": 7.4, "vote_count": 15000, "poster_path": "/2.jpg"},
                {"id": 500, "title": "Part 1", "release_date": "2003-07-09", "vote_average": 7.8, "vote_count": 20000, "poster_path": "/1.jpg"},
            ],
        }
        col = catalog.collection(295)
        self.assertEqual([p["id"] for p in col["parts"]], [500, 501])
        self.assertEqual(col["parts"][0]["csfd_rating"], 88)

        client.person.return_value = {
            "id": 7,
            "name": "Gore Verbinski",
            "known_for_department": "Directing",
            "biography": "Director bio",
            "combined_credits": {
                "crew": [
                    {"id": 500, "media_type": "movie", "title": "Pirates", "job": "Director", "vote_average": 7.8, "vote_count": 20000, "popularity": 90, "poster_path": "/1.jpg"},
                ],
                "cast": [
                    {"id": 999, "media_type": "tv", "name": "Late Show", "genre_ids": [10767], "vote_average": 6.5, "vote_count": 50, "popularity": 5, "poster_path": "/t.jpg"},
                ],
            },
        }
        person = catalog.person(7)
        self.assertEqual([c["id"] for c in person["credits"]], [500])
        self.assertEqual(person["credits"][0]["role"], "Director")

        # For You aggregates consensus across seeds and filters excluded keys
        def fake_details(kind, tid):
            if tid == 1:
                return {
                    "title": "Seed A",
                    "recommendations": [
                        {"id": 500, "key": "movie:500", "media_type": "movie", "title": "Shared Rec", "poster": "/500.jpg", "tmdb_rating": 80, "tmdb_votes": 2000, "popularity": 40},
                        {"id": 501, "key": "movie:501", "media_type": "movie", "title": "Owned Rec", "poster": "/501.jpg", "tmdb_rating": 90, "tmdb_votes": 5000, "popularity": 60},
                    ],
                }
            return {
                "title": "Seed B",
                "recommendations": [
                    {"id": 500, "key": "movie:500", "media_type": "movie", "title": "Shared Rec", "poster": "/500.jpg", "tmdb_rating": 80, "tmdb_votes": 2000, "popularity": 40},
                    {"id": 502, "key": "movie:502", "media_type": "movie", "title": "Single Rec", "poster": "/502.jpg", "tmdb_rating": 82, "tmdb_votes": 2500, "popularity": 50},
                ],
            }

        with patch.object(catalog, "details", side_effect=fake_details):
            fy = catalog.for_you(
                [
                    {"media_type": "movie", "id": 1, "title": "Seed A"},
                    {"media_type": "movie", "id": 2, "title": "Seed B"},
                ],
                exclude_keys={"movie:501"},
            )

        self.assertEqual(fy["seed_count"], 2)
        self.assertEqual([i["id"] for i in fy["items"]], [500, 502])
        self.assertEqual(fy["items"][0]["match_count"], 2)
        self.assertEqual(fy["items"][0]["based_on"], ["Seed A", "Seed B"])
        self.assertEqual(fy["items"][0]["csfd_rating"], 88)


if __name__ == "__main__":
    unittest.main()
