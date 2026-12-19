import io
import json
import unittest

from unittest.mock import Mock, patch

from discover import justwatch
from discover.browse import BrowseCatalog
from discover.catalog import DiscoverCatalog
from discover.justwatch import (
    JustWatchError,
    fetch_platform_trending_ids,
    get_platform_trending_ids,
)
from discover.tmdb import TMDBClient


def _jw_payload(ids):
    return {
        "data": {
            "popularTitles": {
                "edges": [
                    {"node": {"content": {"externalIds": {"tmdbId": value}}}}
                    for value in ids
                ],
            },
        },
    }


class _FakeResponse(io.BytesIO):

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class _MemoryCache:

    def __init__(self):
        self.data = {}

    def get(self, key, ttl):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value


class JustWatchFetchTests(unittest.TestCase):

    def test_parses_dedupes_and_skips_invalid_ids(self):
        body = json.dumps(
            _jw_payload(["550", 550, None, "abc", 0, 13, "27205"])
        ).encode()

        with patch.object(
            justwatch.urllib.request,
            "urlopen",
            return_value=_FakeResponse(body),
        ) as urlopen:
            ids = fetch_platform_trending_ids(8, "movie")

        self.assertEqual(ids, [550, 13, 27205])

        request = urlopen.call_args.args[0]
        sent = json.loads(request.data)
        self.assertEqual(sent["variables"]["country"], "SK")
        self.assertEqual(sent["variables"]["filter"]["packages"], ["nfx"])
        self.assertEqual(sent["variables"]["filter"]["objectTypes"], ["MOVIE"])

    def test_tv_uses_show_object_type(self):
        body = json.dumps(_jw_payload([1396])).encode()

        with patch.object(
            justwatch.urllib.request,
            "urlopen",
            return_value=_FakeResponse(body),
        ) as urlopen:
            fetch_platform_trending_ids(1899, "tv")

        sent = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(sent["variables"]["filter"]["packages"], ["mxx"])
        self.assertEqual(sent["variables"]["filter"]["objectTypes"], ["SHOW"])

    def test_rejects_unknown_provider_and_media_type(self):
        with self.assertRaises(JustWatchError):
            fetch_platform_trending_ids(999999, "movie")

        with self.assertRaises(JustWatchError):
            fetch_platform_trending_ids(8, "anime")

    def test_graphql_errors_raise(self):
        body = json.dumps({"errors": [{"message": "boom"}]}).encode()

        with patch.object(
            justwatch.urllib.request,
            "urlopen",
            return_value=_FakeResponse(body),
        ):
            with self.assertRaises(JustWatchError):
                fetch_platform_trending_ids(8, "movie")

    def test_network_error_raises(self):
        with patch.object(
            justwatch.urllib.request,
            "urlopen",
            side_effect=OSError("offline"),
        ):
            with self.assertRaises(JustWatchError):
                fetch_platform_trending_ids(8, "movie")

    def test_cached_wrapper_fetches_once(self):
        cache = _MemoryCache()

        with patch.object(
            justwatch,
            "fetch_platform_trending_ids",
            return_value=[1, 2, 3],
        ) as fetch:
            first = get_platform_trending_ids(8, "movie", cache=cache)
            second = get_platform_trending_ids(8, "movie", cache=cache)

        self.assertEqual(first, [1, 2, 3])
        self.assertEqual(second, [1, 2, 3])
        fetch.assert_called_once()


class PlatformTrendingBrowseTests(unittest.TestCase):

    def setUp(self):
        self.catalog = DiscoverCatalog.__new__(DiscoverCatalog)
        self.client = Mock()
        self.client.poster_url.side_effect = TMDBClient.poster_url
        self.catalog.client = self.client
        self.catalog.cache = _MemoryCache()
        self.catalog.details = Mock(side_effect=self._detail)
        self.browse = BrowseCatalog(self.catalog)

        self.local = {
            30: self._raw(30, "Third", 8.1, 900),
            10: self._raw(10, "First", 7.4, 5000),
            20: self._raw(20, "Second", 5.0, 50),
        }

        for target, value in (
            ("get_local_titles_by_ids",
             lambda media_type, ids: {
                 tid: self.local[tid] for tid in ids if tid in self.local
             }),
            ("get_cached_ratings", lambda *a, **k: {}),
            ("get_owned_tmdb_ids", lambda media_type: set()),
        ):
            patcher = patch(f"discover.browse.{target}", side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def _raw(tid, title, rating, votes):
        return {
            "id": tid,
            "title": title,
            "original_title": title,
            "release_date": "2024-05-01",
            "vote_average": rating,
            "vote_count": votes,
            "poster_path": f"/{tid}.jpg",
            "popularity": 10,
            "genre_ids": [18],
            "original_language": "en",
        }

    @staticmethod
    def _detail(media_type, tid):
        return {
            "id": tid,
            "key": f"{media_type}:{tid}",
            "title": f"Brand new {tid}",
            "original_title": f"Brand new {tid}",
            "year": "2026",
            "release_date": "2026-12-01",
            "overview": "",
            "poster": None,
            "backdrop": None,
            "genre_ids": [18],
            "tmdb_rating": 70,
            "tmdb_votes": 40,
            "popularity": 99,
        }

    def _trend(self, ids):
        return patch(
            "discover.browse.get_platform_trending_ids",
            return_value=ids,
        )

    def test_discover_trending_preserves_live_rank_and_hydrates_new(self):
        with self._trend([30, 99, 10, 20]):
            result = self.browse.browse(
                mode="discover",
                scope="streaming",
                provider_id=8,
                sort_by="trending",
            )

        self.assertEqual(result["catalog_source"], "justwatch_trending")
        self.assertEqual(
            [item["id"] for item in result["items"]],
            [30, 99, 10, 20],
        )
        self.assertEqual(
            [item["trending_rank"] for item in result["items"]],
            [1, 2, 3, 4],
        )
        self.assertEqual(result["items"][1]["title"], "Brand new 99")
        self.catalog.details.assert_called_once_with("movie", 99)

    def test_discover_trending_applies_rating_filter(self):
        with self._trend([30, 10, 20]):
            result = self.browse.browse(
                mode="discover",
                scope="streaming",
                provider_id=8,
                sort_by="trending",
                min_rating=60,
            )

        self.assertEqual(
            [item["id"] for item in result["items"]],
            [30, 10],
        )

    def test_hide_owned_skips_library_movies(self):
        with self._trend([30, 10, 20]), patch(
            "discover.browse.get_owned_tmdb_ids",
            return_value={10},
        ):
            result = self.browse.browse(
                mode="discover",
                scope="streaming",
                provider_id=8,
                sort_by="trending",
                hide_owned=True,
            )

        self.assertEqual(
            [item["id"] for item in result["items"]],
            [30, 20],
        )

    def test_justwatch_failure_falls_back_to_local_popularity(self):
        with patch(
            "discover.browse.get_platform_trending_ids",
            side_effect=JustWatchError("down"),
        ), patch(
            "discover.browse.query_local_catalog",
            return_value=([], 0, 0, 0),
        ) as local:
            result = self.browse.browse(
                mode="discover",
                scope="streaming",
                provider_id=8,
                sort_by="trending",
            )

        self.assertEqual(local.call_args.kwargs["sort_by"], "popularity")
        self.assertNotEqual(
            result.get("catalog_source"), "justwatch_trending"
        )

    def test_trending_mode_with_provider_uses_live_ranking(self):
        with self._trend([20, 10]):
            result = self.browse.browse(
                mode="trending",
                scope="streaming",
                provider_id=8,
            )

        self.assertEqual(result["mode"], "trending")
        self.assertEqual(
            [item["id"] for item in result["items"]],
            [20, 10],
        )


if __name__ == "__main__":
    unittest.main()
