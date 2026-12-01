import io
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import download_queue as queue

from download import (
    download_file,
    DownloadPaused,
    ResumeNotSupported,
)


class TransferControlTests(unittest.TestCase):

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        root = Path(tmp.name)

        config = patch.multiple(
            queue,
            STATE_DIR=root,
            DB_PATH=root / "downloads.db",
            DOWNLOAD_DIR=root / "downloads",
        )

        config.start()
        self.addCleanup(config.stop)

        storage = patch.object(
            queue, "storage_mounted", return_value=True
        )

        storage.start()
        self.addCleanup(storage.stop)

        queue.STOP_EVENT.clear()
        queue.initialize()

        self.job = queue.enqueue({
            "id": "123456",
            "filename": "test.mkv",
            "download_url":
                "https://data.fastshare.cloud/download.php",
            "data": {"value": 1024},
        })

    def status(self):
        with queue.database() as db:
            return db.execute(
                "SELECT status FROM downloads WHERE id = ?",
                (self.job,),
            ).fetchone()["status"]

    def test_pause_queued(self):
        queue.control_transfer(self.job, "pause")
        self.assertEqual(self.status(), "paused")

    def test_resume_paused(self):
        queue.control_transfer(self.job, "pause")
        queue.control_transfer(self.job, "resume")
        self.assertEqual(self.status(), "queued")

    def test_running_pause(self):
        queue.set_status(self.job, "running")
        queue.control_transfer(self.job, "pause")

        self.assertEqual(self.status(), "pausing")
        self.assertTrue(queue.should_pause_transfer(self.job))

        queue.finish_transfer(self.job, "paused")

        self.assertEqual(self.status(), "paused")

    def test_no_resume_while_pausing(self):
        queue.set_status(self.job, "running")
        queue.control_transfer(self.job, "pause")

        with self.assertRaises(ValueError):
            queue.control_transfer(self.job, "resume")

    def test_restart_preserves_paused(self):
        queue.control_transfer(self.job, "pause")
        queue.initialize()
        self.assertEqual(self.status(), "paused")

    def test_restart_recovers_pausing(self):
        queue.set_status(self.job, "pausing")
        queue.initialize()
        self.assertEqual(self.status(), "paused")

    def test_completed_cannot_pause(self):
        queue.set_status(self.job, "completed")

        with self.assertRaises(ValueError):
            queue.control_transfer(self.job, "pause")


class DownloadResumeTests(unittest.TestCase):

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.folder = Path(tmp.name)
        self.partial = self.folder / "test.mkv.part"
        self.target = self.folder / "test.mkv"

        self.payload = bytes(range(256)) * 512

        self.item = {
            "id": "123456",
            "filename": "test.mkv",
            "download_url":
                "https://data.fastshare.cloud/download.php",
            "data": {"value": len(self.payload)},
        }

        self.client = SimpleNamespace(
            token="test-token",
            opener=Mock(),
        )

    def response(self, data, status=200, content_range=None):
        response = io.BytesIO(data)
        response.status = status
        response.headers = {
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(data)),
        }

        if content_range:
            response.headers["Content-Range"] = content_range

        self.client.opener.open.return_value = response
        return response

    def test_valid_resume(self):
        offset = 80000
        start = offset - 65536

        self.partial.write_bytes(self.payload[:offset])

        self.response(
            self.payload[start:],
            206,
            f"bytes {start}-{len(self.payload)-1}/{len(self.payload)}",
        )

        download_file(
            self.client, self.item, self.folder,
            allow_resume=True,
        )

        self.assertEqual(
            self.target.read_bytes(), self.payload
        )
        self.assertFalse(self.partial.exists())

        request = self.client.opener.open.call_args.args[0]

        self.assertEqual(
            request.get_header("Range"),
            f"bytes={start}-",
        )

    def test_provider_ignores_range(self):
        original = self.payload[:80000]
        self.partial.write_bytes(original)

        self.response(self.payload, 200)

        with self.assertRaises(ResumeNotSupported):
            download_file(
                self.client, self.item, self.folder,
                allow_resume=True,
            )

        self.assertEqual(self.partial.read_bytes(), original)
        self.assertFalse(self.target.exists())

    def test_invalid_content_range(self):
        original = self.payload[:80000]
        self.partial.write_bytes(original)

        self.response(
            self.payload,
            206,
            f"bytes 0-{len(self.payload)-1}/{len(self.payload)}",
        )

        with self.assertRaises(ResumeNotSupported):
            download_file(
                self.client, self.item, self.folder,
                allow_resume=True,
            )

        self.assertEqual(self.partial.read_bytes(), original)
        self.assertFalse(self.target.exists())

    def test_changed_remote_content(self):
        offset = 80000
        start = offset - 65536

        original = self.payload[:offset]
        self.partial.write_bytes(original)

        changed = bytearray(self.payload[start:])
        changed[0] ^= 255

        self.response(
            bytes(changed),
            206,
            f"bytes {start}-{len(self.payload)-1}/{len(self.payload)}",
        )

        with self.assertRaises(ResumeNotSupported):
            download_file(
                self.client, self.item, self.folder,
                allow_resume=True,
            )

        self.assertEqual(self.partial.read_bytes(), original)
        self.assertFalse(self.target.exists())

    def test_pause_preserves_partial(self):
        response = self.response(self.payload)

        with patch("download.CHUNK_SIZE", 4):
            with self.assertRaises(DownloadPaused):
                download_file(
                    self.client,
                    self.item,
                    self.folder,
                    should_pause=lambda: response.tell() >= 8,
                )

        self.assertEqual(
            self.partial.read_bytes(), self.payload[:4]
        )
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
