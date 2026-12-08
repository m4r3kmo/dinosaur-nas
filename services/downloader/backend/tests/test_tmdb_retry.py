import io
import unittest

from unittest.mock import patch
from urllib.error import HTTPError, URLError

from discover.tmdb import TMDBClient, TMDBError


class TMDBRetryTests(unittest.TestCase):

    def setUp(self):
        env = patch.dict(
            "os.environ",
            {"TMDB_ACCESS_TOKEN": "test-token"},
        )
        env.start()
        self.addCleanup(env.stop)

    def http_error(self, code, headers=None):
        return HTTPError(
            "https://api.themoviedb.org/3/test",
            code,
            "Test error",
            headers or {},
            None,
        )

    @patch("discover.tmdb.time.sleep")
    @patch("discover.tmdb.urlopen")
    def test_retry_503(self, request, sleep):
        request.side_effect = [
            self.http_error(503),
            io.BytesIO(b'{"results": []}'),
        ]

        result = TMDBClient(max_attempts=3).get("test")

        self.assertEqual(result, {"results": []})
        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once()

    @patch("discover.tmdb.time.sleep")
    @patch("discover.tmdb.urlopen")
    def test_retry_connection_error(self, request, sleep):
        request.side_effect = [
            URLError("Connection failed"),
            io.BytesIO(b'{"ok": true}'),
        ]

        self.assertEqual(
            TMDBClient(max_attempts=3).get("test"),
            {"ok": True},
        )
        self.assertEqual(request.call_count, 2)

    @patch("discover.tmdb.time.sleep")
    @patch("discover.tmdb.urlopen")
    def test_no_retry_401(self, request, sleep):
        request.side_effect = self.http_error(401)

        with self.assertRaisesRegex(TMDBError, "401"):
            TMDBClient(max_attempts=3).get("test")

        self.assertEqual(request.call_count, 1)
        sleep.assert_not_called()

    @patch("discover.tmdb.time.sleep")
    @patch("discover.tmdb.urlopen")
    def test_maximum_three_attempts(self, request, sleep):
        request.side_effect = self.http_error(503)

        with self.assertRaises(TMDBError):
            TMDBClient(max_attempts=3).get("test")

        self.assertEqual(request.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    @patch("discover.tmdb.time.sleep")
    @patch("discover.tmdb.urlopen")
    def test_retry_after(self, request, sleep):
        request.side_effect = [
            self.http_error(429, {"Retry-After": "10"}),
            io.BytesIO(b'{"ok": true}'),
        ]

        TMDBClient(max_attempts=3).get("test")
        sleep.assert_called_once_with(10)

    @patch("discover.tmdb.time.sleep")
    @patch("discover.tmdb.urlopen")
    def test_default_client_does_not_retry(self, request, sleep):
        request.side_effect = self.http_error(503)

        with self.assertRaises(TMDBError):
            TMDBClient().get("test")

        self.assertEqual(request.call_count, 1)
        sleep.assert_not_called()
