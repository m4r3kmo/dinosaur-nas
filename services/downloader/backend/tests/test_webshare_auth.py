import hashlib
import unittest
import xml.etree.ElementTree as ET

from unittest.mock import patch

from providers.webshare import (
    MAX_XML_SIZE,
    WebShareProvider,
    password_digest,
)


class WebshareAuthTests(unittest.TestCase):

    def test_password_digest(self):

        expected = hashlib.sha1(
            b"$1$xxxxxxxx$UYCIxa628.9qXjpQCjM4a."
        ).hexdigest()

        self.assertEqual(
            password_digest("password", "xxxxxxxx"),
            expected,
        )

    def test_invalid_salt(self):

        with self.assertRaises(RuntimeError):
            password_digest("password", "invalid salt")

    def test_successful_login(self):

        provider = WebShareProvider()

        responses = [
            ET.fromstring("""
                <response>
                    <status>OK</status>
                    <salt>xxxxxxxx</salt>
                </response>
            """),
            ET.fromstring("""
                <response>
                    <status>OK</status>
                    <token>test-session-token</token>
                </response>
            """),
        ]

        with patch.object(
            provider,
            "request",
            side_effect=responses,
        ) as request:

            result = provider.login(
                "test-user",
                "password",
            )

            self.assertEqual(request.call_count, 2)

            request.assert_called_with(
                "login",
                username_or_email="test-user",
                password=password_digest(
                    "password", "xxxxxxxx"
                ),
                keep_logged_in=0,
            )

        self.assertTrue(result["authenticated"])
        self.assertEqual(
            provider.token,
            "test-session-token",
        )

    def test_missing_token(self):

        provider = WebShareProvider()

        responses = [
            ET.fromstring("""
                <response>
                    <status>OK</status>
                    <salt>xxxxxxxx</salt>
                </response>
            """),
            ET.fromstring("""
                <response>
                    <status>OK</status>
                </response>
            """),
        ]

        with patch.object(
            provider,
            "request",
            side_effect=responses,
        ):

            with self.assertRaises(RuntimeError):
                provider.login("test-user", "password")

        self.assertIsNone(provider.token)

    def test_missing_credentials(self):

        provider = WebShareProvider()

        with patch.object(provider, "request") as request:

            with self.assertRaises(RuntimeError):
                provider.login("", "")

            request.assert_not_called()

    def test_oversized_xml_response_rejected(self):

        class OversizedResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size=-1):
                return b"x" * (MAX_XML_SIZE + 1)

        class FakeOpener:
            def open(self, req, timeout=None):
                return OversizedResponse()

        provider = WebShareProvider()

        with patch(
            "providers.webshare.urllib.request.build_opener",
            return_value=FakeOpener(),
        ):
            with self.assertRaisesRegex(
                RuntimeError, "too large"
            ):
                provider.request("salt", username_or_email="u")


if __name__ == "__main__":
    unittest.main()
