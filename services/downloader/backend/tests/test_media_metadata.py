import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from providers.media_metadata import get_metadata


class MediaMetadataTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.db = Path(
            self.temp.name
        ) / "metadata.db"

    @patch(
        "providers.media_metadata.WebShareProvider"
    )
    def test_metadata_cache(self, provider):

        provider.return_value.file_info.return_value = {
            "width": 3840,
            "height": 2160,
            "resolution": "3840x2160",
            "duration": "02:09:06",
            "codec": "HEVC",
            "fps": 24,
            "audio": [
                {"language": "CZE", "channels": 6},
                {"language": "ENG", "channels": 2},
            ],
        }

        first = get_metadata(
            "webshare", "test123", self.db
        )

        second = get_metadata(
            "webshare", "test123", self.db
        )

        self.assertEqual(first, second)
        self.assertEqual(first["status"], "ok")

        self.assertEqual(
            first["metadata"]["audio_languages"],
            ["CZE", "ENG"],
        )

        provider.return_value.file_info \
            .assert_called_once_with("test123")

    @patch(
        "providers.media_metadata.WebShareProvider"
    )
    def test_error_cache(self, provider):

        provider.return_value.file_info.side_effect = (
            RuntimeError("Service unavailable")
        )

        for _ in range(2):
            result = get_metadata(
                "webshare", "test123", self.db
            )

            self.assertEqual(
                result["status"], "unavailable"
            )

        provider.return_value.file_info \
            .assert_called_once()

    @patch(
        "providers.media_metadata.WebShareProvider"
    )
    def test_fastshare_disabled(self, provider):

        result = get_metadata(
            "fastshare", "123456", self.db
        )

        self.assertEqual(
            result["status"], "unsupported"
        )

        provider.assert_not_called()

    @patch(
        "providers.media_metadata.WebShareProvider"
    )
    def test_invalid_id(self, provider):

        with self.assertRaises(ValueError):
            get_metadata(
                "webshare", "../invalid", self.db
            )

        provider.assert_not_called()


if __name__ == "__main__":
    unittest.main()
