import unittest
import xml.etree.ElementTree as ET

from unittest.mock import patch

from providers.webshare import WebShareProvider
import test_queue_migration


class WebshareDownloadTests(unittest.TestCase):

    def setUp(self):
        self.client = WebShareProvider()
        self.client.token = "test-token"

    def test_valid_download_link(self):

        urls = [
            "https://vip.5.dl.wsfiles.cz/test-file.mp4",
            "https://12.dl.wsfiles.cz/test-file.mkv",
            "https://free.7.dl.wsfiles.cz/test-file.mkv",
            "https://cdn-01.wsfiles.cz/test-file.mkv",
            "https://dl2.webshare.cz/test-file.mkv",
        ]

        for url in urls:
            with self.subTest(url=url):
                response = ET.fromstring(
                    f"<response><link>{url}</link></response>"
                )

                with patch.object(
                    self.client,
                    "request",
                    return_value=response,
                ) as request:

                    result = self.client.file_link("abc123")

                    self.assertEqual(result, url)

                    request.assert_called_once_with(
                        "file_link",
                        ident="abc123",
                        wst="test-token",
                        download_type="file_download",
                        force_https=1,
                    )

    def test_reject_unsafe_download_links(self):

        urls = [
            "http://vip.5.dl.wsfiles.cz/file",
            "https://example.com/file",
            "https://evilwsfiles.cz/file",
            "https://wsfiles.cz/file",
            "https://webshare.cz/file",
            "https://-bad.wsfiles.cz/file",
            "https://vip.5.dl.wsfiles.cz.example.com/file",
            "https://user@vip.5.dl.wsfiles.cz/file",
            "https://vip.5.dl.wsfiles.cz:8080/file",
            "https://127.0.0.1/file",
        ]

        for url in urls:
            with self.subTest(url=url):

                response = ET.fromstring(
                    f"<response><link>{url}</link></response>"
                )

                with patch.object(
                    self.client,
                    "request",
                    return_value=response,
                ):
                    with self.assertRaises(RuntimeError):
                        self.client.file_link("abc123")

    def test_authentication_required(self):

        self.client.token = None

        with patch.object(
            self.client, "request"
        ) as request:

            with self.assertRaises(RuntimeError):
                self.client.file_link("abc123")

            request.assert_not_called()

    def test_account_status_vip_and_expired(self):

        active = ET.fromstring(
            "<response><vip>1</vip><vip_days>18</vip_days>"
            "<vip_until>2026-12-29 17:26:21</vip_until></response>"
        )

        with patch.object(self.client, "request", return_value=active):
            self.assertEqual(
                self.client.account_status(),
                {
                    "vip": True,
                    "vip_days": 18,
                    "vip_until": "2026-12-29 17:26:21",
                },
            )

        expired = ET.fromstring(
            "<response><vip>0</vip><vip_days>0</vip_days>"
            "<vip_until></vip_until></response>"
        )

        with patch.object(self.client, "request", return_value=expired):
            self.assertEqual(
                self.client.account_status(),
                {
                    "vip": False,
                    "vip_days": 0,
                    "vip_until": None,
                },
            )


class MultiProviderQueueTests(unittest.TestCase):

    setUp = test_queue_migration.QueueMigrationTests.setUp

    def test_webshare_enqueue(self):

        import download_queue as queue

        queue.initialize()

        job_id = queue.enqueue({
            "provider": "webshare",
            "id": "8066239",
            "filename": "Big Buck Bunny.mp4",
            "data": {"value": 1048576},
        })

        with queue.database() as db:

            job = db.execute(
                "SELECT * FROM downloads WHERE id = ?",
                (job_id,),
            ).fetchone()

            count = db.execute(
                "SELECT COUNT(*) FROM downloads"
            ).fetchone()[0]

        self.assertEqual(job["provider"], "webshare")
        self.assertEqual(job["source_id"], "webshare:8066239")
        self.assertEqual(job["download_url"], "")
        self.assertEqual(count, 2)


if __name__ == "__main__":
    unittest.main()
