import hashlib
import unittest
import xml.etree.ElementTree as ET

from unittest.mock import patch

import download_queue
from providers.webshare import (
    MAX_XML_SIZE,
    WebShareProvider,
    WebshareAPIError,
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

    def _fake_opener_with_xml(self, xml_bytes):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size=-1):
                return xml_bytes

        class FakeOpener:
            def open(self, req, timeout=None):
                return FakeResponse()

        return FakeOpener()

    def test_api_error_retryable_temp_unavailable(self):
        provider = WebShareProvider()
        xml = (
            b"<response>"
            b"<status>FATAL</status>"
            b"<code>FILE_LINK_FATAL_4</code>"
            b"<message>File temporarily unavailable.</message>"
            b"</response>"
        )

        with patch(
            "providers.webshare.urllib.request.build_opener",
            return_value=self._fake_opener_with_xml(xml),
        ):
            with self.assertRaises(WebshareAPIError) as ctx:
                provider.request("file_link", ident="abc123")

        err = ctx.exception
        self.assertEqual(err.code, "FILE_LINK_FATAL_4")
        self.assertTrue(err.retryable)
        self.assertEqual(
            err.user_message,
            "Webshare: File temporarily unavailable",
        )
        self.assertTrue(download_queue.is_retryable_error(err))
        self.assertEqual(
            download_queue.classify_error_reason(err),
            "Webshare: File temporarily unavailable",
        )

    def test_api_error_permanent_not_found(self):
        provider = WebShareProvider()
        xml = (
            b"<response>"
            b"<status>FATAL</status>"
            b"<code>FILE_LINK_FATAL_1</code>"
            b"<message>File not found.</message>"
            b"</response>"
        )

        with patch(
            "providers.webshare.urllib.request.build_opener",
            return_value=self._fake_opener_with_xml(xml),
        ):
            with self.assertRaises(WebshareAPIError) as ctx:
                provider.request("file_link", ident="dead123")

        err = ctx.exception
        self.assertEqual(err.code, "FILE_LINK_FATAL_1")
        self.assertFalse(err.retryable)
        self.assertFalse(download_queue.is_retryable_error(err))
        self.assertEqual(
            download_queue.classify_error_reason(err),
            "Webshare: File not found or removed",
        )

    def test_api_error_unknown_code_surfaces_message_or_code(self):
        provider = WebShareProvider()
        xml_with_msg = (
            b"<response>"
            b"<status>FATAL</status>"
            b"<code>CUSTOM_ERR_9</code>"
            b"<message>Internal failure.</message>"
            b"</response>"
        )

        with patch(
            "providers.webshare.urllib.request.build_opener",
            return_value=self._fake_opener_with_xml(xml_with_msg),
        ):
            with self.assertRaises(WebshareAPIError) as ctx:
                provider.request("file_link", ident="xyz999")

        self.assertFalse(ctx.exception.retryable)
        self.assertEqual(
            download_queue.classify_error_reason(ctx.exception),
            "Webshare: Internal failure",
        )

        xml_unsafe_msg = (
            b"<response>"
            b"<status>FATAL</status>"
            b"<code>CUSTOM_ERR_9</code>"
            b"<message>See https://secret.internal/path</message>"
            b"</response>"
        )

        with patch(
            "providers.webshare.urllib.request.build_opener",
            return_value=self._fake_opener_with_xml(xml_unsafe_msg),
        ):
            with self.assertRaises(WebshareAPIError) as ctx:
                provider.request("file_link", ident="xyz999")

        self.assertEqual(
            download_queue.classify_error_reason(ctx.exception),
            "Webshare API error (CUSTOM_ERR_9)",
        )


if __name__ == "__main__":
    unittest.main()
