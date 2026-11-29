import unittest
import xml.etree.ElementTree as ET

from unittest.mock import Mock, patch

from providers.base import SearchResult
from providers.fastshare import FastShareProvider
from providers.webshare import WebShareProvider
from providers.search import search_all


class ProviderTests(unittest.TestCase):

    def provider(self, name, ident="123"):

        provider = Mock()
        provider.name = name

        provider.search.return_value = [
            SearchResult(
                provider=name,
                id=ident,
                filename="Big Buck Bunny.mp4",
                size=1048576,
            )
        ]

        return provider

    def test_fastshare_normalization(self):

        with patch(
            "providers.fastshare.FastShareClient"
        ) as client:

            client.return_value.search.return_value = [
                {
                    "id": 123,
                    "filename": "Big Buck Bunny.mp4",
                    "resolution": "1080p",
                    "data": {"value": "1048576"},
                    "duration_f": "00:10:00",
                    "thumbnail": None,
                }
            ]

            results = FastShareProvider().search(
                "Big Buck Bunny", 10
            )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].provider, "fastshare")
        self.assertEqual(results[0].id, "123")
        self.assertEqual(results[0].size, 1048576)
        self.assertEqual(results[0].resolution, "1080p")

    def test_webshare_normalization(self):

        root = ET.fromstring("""
            <response>
                <status>OK</status>
                <file>
                    <ident>abc123</ident>
                    <name>Big Buck Bunny.mp4</name>
                    <size>1048576</size>
                    <password>0</password>
                </file>
                <file>
                    <name>Invalid result</name>
                </file>
            </response>
        """)

        provider = WebShareProvider()

        with patch.object(
            provider,
            "request",
            return_value=root,
        ):

            results = provider.search(
                "Big Buck Bunny", 10
            )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].provider, "webshare")
        self.assertEqual(results[0].id, "abc123")
        self.assertEqual(results[0].size, 1048576)
        self.assertFalse(results[0].password_protected)

    def test_combined_results(self):

        fastshare = self.provider("fastshare")
        webshare = self.provider("webshare")

        result = search_all(
            "Big Buck Bunny",
            limit=10,
            providers=[fastshare, webshare],
        )

        self.assertEqual(result["total"], 2)

        self.assertEqual(
            [item["provider"] for item in result["results"]],
            ["fastshare", "webshare"],
        )

        # Identical IDs must not merge different providers.
        self.assertEqual(
            result["results"][0]["id"],
            result["results"][1]["id"],
        )

        fastshare.search.assert_called_once_with(
            "Big Buck Bunny", 10
        )

        webshare.search.assert_called_once_with(
            "Big Buck Bunny", 10
        )

    def test_partial_provider_failure(self):

        fastshare = self.provider("fastshare")
        webshare = self.provider("webshare")

        webshare.search.side_effect = RuntimeError(
            "Provider unavailable"
        )

        result = search_all(
            "Big Buck Bunny",
            providers=[fastshare, webshare],
        )

        self.assertEqual(result["total"], 1)

        self.assertEqual(
            result["sources"]["fastshare"]["status"],
            "ok",
        )

        self.assertEqual(
            result["sources"]["webshare"]["status"],
            "unavailable",
        )

    def test_all_providers_unavailable(self):

        fastshare = self.provider("fastshare")
        webshare = self.provider("webshare")

        for provider in (fastshare, webshare):
            provider.search.side_effect = RuntimeError(
                "Provider unavailable"
            )

        result = search_all(
            "Big Buck Bunny",
            providers=[fastshare, webshare],
        )

        self.assertEqual(result["total"], 0)

        self.assertTrue(
            all(
                source["status"] == "unavailable"
                for source in result["sources"].values()
            )
        )


if __name__ == "__main__":
    unittest.main()
