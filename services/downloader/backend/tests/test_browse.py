import unittest

from unittest.mock import Mock

from discover.browse import BrowseCatalog
from discover.catalog import DiscoverCatalog
from discover.tmdb import TMDBClient


class BrowseTests(unittest.TestCase):

    def setUp(self):

        self.catalog = DiscoverCatalog.__new__(
            DiscoverCatalog
        )

        self.client = Mock()
        self.catalog.client = self.client

        self.client.poster_url.side_effect = (
            TMDBClient.poster_url
        )

        self.catalog.cached = (
            lambda key, loader: loader()
        )

        self.catalog.providers = Mock(
            return_value=[{
                "id": 8,
                "name": "Netflix",
                "logo": None,
            }]
        )

        self.client.get.return_value = {
            "total_pages": 3,
            "total_results": 60,
            "results": [{
                "id": 123,
                "title": "Test movie",
                "release_date": "1999-01-01",
                "vote_average": 8.5,
                "vote_count": 1000,
                "poster_path": "/test.jpg",
                "popularity": 100,
            }],
        }

        self.browse = BrowseCatalog(self.catalog)

    def test_global_catalog_without_date_limit(self):

        result = self.browse.browse()

        args, params = self.client.get.call_args

        self.assertEqual(args[0], "discover/movie")
        self.assertNotIn("watch_region", params)
        self.assertNotIn("with_watch_providers", params)
        self.assertNotIn(
            "with_watch_monetization_types", params
        )

        self.assertFalse(any(
            "date" in key for key in params
        ))

        self.assertEqual(
            result["items"][0]["year"], "1999"
        )

        self.assertEqual(
            result["items"][0]["providers"], []
        )

        self.assertIsNone(
            result["items"][0]["csfd_rating"]
        )

    def test_top_rated_movies(self):

        self.browse.browse(mode="top_rated")

        params = self.client.get.call_args.kwargs

        self.assertEqual(
            params["sort_by"], "vote_average.desc"
        )

        self.assertEqual(
            params["vote_count.gte"], 200
        )

    def test_top_rated_series(self):

        self.browse.browse(
            mode="top_rated",
            media_type="tv",
        )

        args, params = self.client.get.call_args

        self.assertEqual(args[0], "discover/tv")
        self.assertEqual(
            params["vote_count.gte"], 100
        )

    def test_all_streaming_platforms(self):

        self.browse.browse(
            mode="top_rated",
            scope="streaming",
        )

        params = self.client.get.call_args.kwargs

        self.assertEqual(params["watch_region"], "SK")

        self.assertEqual(
            params["with_watch_monetization_types"],
            "flatrate",
        )

        self.assertNotIn(
            "with_watch_providers", params
        )

    def test_specific_streaming_platform(self):

        result = self.browse.browse(
            mode="top_rated",
            scope="streaming",
            provider_id=8,
        )

        params = self.client.get.call_args.kwargs

        self.assertEqual(
            params["with_watch_providers"], 8
        )

        self.assertEqual(
            result["items"][0]["providers"][0]["id"],
            8,
        )

    def test_trending(self):

        self.browse.browse(mode="trending")

        args, params = self.client.get.call_args

        self.assertEqual(
            args[0], "trending/movie/week"
        )

        self.assertNotIn("sort_by", params)

    def test_title_search(self):

        self.browse.browse(
            mode="search",
            query="Test movie",
        )

        args, params = self.client.get.call_args

        self.assertEqual(args[0], "search/movie")
        self.assertEqual(params["query"], "Test movie")

    def test_pagination(self):

        result = self.browse.browse(page=2)

        self.assertEqual(result["page"], 2)
        self.assertTrue(result["has_more"])

        result = self.browse.browse(page=3)

        self.assertFalse(result["has_more"])

    def test_invalid_provider_scope(self):

        with self.assertRaises(ValueError):
            self.browse.browse(
                provider_id=8,
                scope="global",
            )

        self.client.get.assert_not_called()



    def test_movie_year_range(self):
        self.browse.browse(year_from=1980, year_to=2005)
        params = self.client.get.call_args.kwargs

        self.assertEqual(
            params["primary_release_date.gte"], "1980-01-01"
        )
        self.assertEqual(
            params["primary_release_date.lte"], "2005-12-31"
        )

    def test_series_year_range(self):
        self.browse.browse(
            media_type="tv",
            year_from=1990,
            year_to=2010,
        )

        params = self.client.get.call_args.kwargs

        self.assertEqual(
            params["first_air_date.gte"], "1990-01-01"
        )

    def test_original_language(self):
        self.browse.browse(original_language="cs")

        self.assertEqual(
            self.client.get.call_args.kwargs[
                "with_original_language"
            ],
            "cs",
        )

    def test_newest_sort(self):
        self.browse.browse(mode="newest")
        params = self.client.get.call_args.kwargs

        self.assertEqual(
            params["sort_by"], "primary_release_date.desc"
        )
        self.assertIn("primary_release_date.lte", params)

    def test_oldest_sort(self):
        self.browse.browse(mode="oldest", media_type="tv")

        self.assertEqual(
            self.client.get.call_args.kwargs["sort_by"],
            "first_air_date.asc",
        )

    def test_invalid_year_range(self):
        with self.assertRaises(ValueError):
            self.browse.browse(year_from=2020, year_to=1990)

        self.client.get.assert_not_called()

    def test_extended_pagination(self):
        self.client.get.return_value["total_pages"] = 800

        result = self.browse.browse(page=499)

        self.assertTrue(result["has_more"])
        self.assertEqual(result["max_pages"], 500)

        result = self.browse.browse(page=500)

        self.assertFalse(result["has_more"])

        with self.assertRaises(ValueError):
            self.browse.browse(page=501)



    def test_hidden_gems_vote_range(self):
        self.browse.browse(
            mode="top_rated",
            min_rating=75,
            min_votes=200,
            max_votes=1000,
        )

        params = self.client.get.call_args.kwargs

        self.assertEqual(params["vote_count.gte"], 200)
        self.assertEqual(params["vote_count.lte"], 1000)
        self.assertEqual(params["vote_average.gte"], 7.5)

    def test_invalid_maximum_votes(self):
        with self.assertRaises(ValueError):
            self.browse.browse(
                mode="top_rated",
                max_votes=50,
            )

        self.client.get.assert_not_called()

    def test_multi_search_combines_movies_and_tv_and_skips_people(self):
        self.client.get.return_value = {
            "page": 1,
            "total_pages": 1,
            "total_results": 3,
            "results": [
                {
                    "id": 101,
                    "media_type": "movie",
                    "title": "Dune",
                    "release_date": "2021-10-22",
                    "vote_average": 7.8,
                    "vote_count": 5000,
                    "popularity": 80,
                },
                {
                    "id": 202,
                    "media_type": "person",
                    "name": "Denis Villeneuve",
                },
                {
                    "id": 303,
                    "media_type": "tv",
                    "name": "Dune: Prophecy",
                    "first_air_date": "2024-11-17",
                    "vote_average": 7.3,
                    "vote_count": 400,
                    "popularity": 60,
                },
            ],
        }

        result = self.browse.browse(
            media_type="all",
            mode="search",
            query="Dune",
        )

        args, params = self.client.get.call_args
        self.assertEqual(args[0], "search/multi")
        self.assertEqual(params["query"], "Dune")
        self.assertEqual(
            [item["key"] for item in result["items"]],
            ["movie:101", "tv:303"],
        )

    def test_all_media_type_rejected_outside_search(self):
        with self.assertRaises(ValueError):
            self.browse.browse(
                media_type="all",
                mode="popular",
            )

        self.client.get.assert_not_called()

    def test_select_trailer_url_prefers_official_youtube_trailer(self):
        from discover.catalog import DiscoverCatalog

        videos = {
            "results": [
                {
                    "site": "Vimeo",
                    "type": "Trailer",
                    "official": True,
                    "key": "vimeo12345",
                },
                {
                    "site": "YouTube",
                    "type": "Teaser",
                    "official": True,
                    "key": "teaser12345",
                },
                {
                    "site": "YouTube",
                    "type": "Trailer",
                    "official": False,
                    "key": "fanTrailer9",
                },
                {
                    "site": "YouTube",
                    "type": "Trailer",
                    "official": True,
                    "key": "dQw4w9WgXcQ",
                },
                {
                    "site": "YouTube",
                    "type": "Trailer",
                    "official": True,
                    "key": "bad/key?x=1",
                },
            ]
        }

        self.assertEqual(
            DiscoverCatalog.select_trailer_url(videos),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        )
        self.assertIsNone(
            DiscoverCatalog.select_trailer_url({"results": []})
        )


if __name__ == "__main__":
    unittest.main()
