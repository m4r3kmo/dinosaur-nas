import io
import unittest
import urllib.error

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

    def test_resume_failed_resets_retry_state(self):
        with queue.database() as db:
            db.execute("""
                UPDATE downloads
                SET status = 'failed',
                    error = 'ConnectionResetError',
                    retry_count = 5,
                    total_retries = 8,
                    next_retry_at = 123456.0
                WHERE id = ?
            """, (self.job,))

        status = queue.control_transfer(self.job, "resume")
        self.assertEqual(status, "queued")

        with queue.database() as db:
            row = db.execute(
                "SELECT status, error, retry_count, total_retries, next_retry_at "
                "FROM downloads WHERE id = ?",
                (self.job,),
            ).fetchone()

        self.assertEqual(row["status"], "queued")
        self.assertIsNone(row["error"])
        self.assertEqual(row["retry_count"], 0)
        self.assertEqual(row["total_retries"], 0)
        self.assertIsNone(row["next_retry_at"])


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

    def test_overlap_short_read_raises_incomplete_download(self):
        offset = 80000
        start = offset - 65536

        original = self.payload[:offset]
        self.partial.write_bytes(original)

        # Simulate connection closing halfway through the 64 KiB overlap.
        truncated = self.payload[start:start + 1024]
        response = io.BytesIO(truncated)
        response.status = 206
        response.headers = {
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(self.payload) - start),
            "Content-Range": (
                f"bytes {start}-{len(self.payload)-1}/{len(self.payload)}"
            ),
        }
        self.client.opener.open.return_value = response

        with self.assertRaisesRegex(RuntimeError, "Incomplete download"):
            download_file(
                self.client,
                self.item,
                self.folder,
                allow_resume=True,
            )

        self.assertEqual(self.partial.read_bytes(), original)
        self.assertFalse(self.target.exists())


class DownloadRetryTests(unittest.TestCase):

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.root = Path(tmp.name)

        config = patch.multiple(
            queue,
            STATE_DIR=self.root,
            DB_PATH=self.root / "downloads.db",
            DOWNLOAD_DIR=self.root / "downloads",
            MAX_DOWNLOAD_RETRIES=3,
            MAX_TOTAL_RETRIES=5,
            RETRY_BASE_DELAY=15.0,
            RETRY_MAX_DELAY=120.0,
            RETRY_PROGRESS_DELAY=10.0,
        )
        config.start()
        self.addCleanup(config.stop)

        storage = patch.object(
            queue, "storage_mounted", return_value=True
        )
        storage.start()
        self.addCleanup(storage.stop)

        env = patch.dict(
            "os.environ",
            {
                "FASTSHARE_USERNAME": "user",
                "FASTSHARE_PASSWORD": "secret",
                "WEBSHARE_USERNAME": "ws-user",
                "WEBSHARE_PASSWORD": "ws-secret",
            },
        )
        env.start()
        self.addCleanup(env.stop)

        queue.STOP_EVENT.clear()
        queue.initialize()

    def job_row(self, job_id):
        with queue.database() as db:
            return db.execute(
                "SELECT * FROM downloads WHERE id = ?",
                (job_id,),
            ).fetchone()

    def enqueue_fastshare(self, ident="1001", filename="movie.mkv", size=2048):
        return queue.enqueue({
            "provider": "fastshare",
            "id": ident,
            "filename": filename,
            "download_url": "https://data4.fastshare.cloud/download.php?id=1",
            "data": {"value": size},
        })

    def test_transient_error_retries_with_backoff_and_does_not_block_queue(self):
        first = self.enqueue_fastshare("1001", "first.mkv", 2048)
        second = self.enqueue_fastshare("1002", "second.mkv", 2048)

        now = 1_000_000.0
        with patch.object(queue.time, "time", return_value=now):
            job = queue.claim_next_job()
            self.assertEqual(job["id"], first)

            with patch.object(queue, "FastShareClient") as fs_cls, \
                 patch.object(
                     queue,
                     "download_file",
                     side_effect=ConnectionResetError("peer reset"),
                 ):
                fs_cls.return_value.login.return_value = {"authenticated": True}
                queue.process_job(job)

            row = self.job_row(first)
            self.assertEqual(row["status"], "queued")
            self.assertEqual(row["error"], "ConnectionResetError")
            self.assertEqual(row["retry_count"], 1)
            self.assertEqual(row["total_retries"], 1)
            self.assertEqual(row["next_retry_at"], now + 15.0)

            # While first job is in backoff, worker picks second job.
            other = queue.claim_next_job()
            self.assertEqual(other["id"], second)

        # Once backoff elapses, first job becomes eligible again.
        with patch.object(queue.time, "time", return_value=now + 15.0):
            retried = queue.claim_next_job()
            self.assertEqual(retried["id"], first)

    def test_progress_resets_consecutive_retries_and_resumes_part_file(self):
        payload = bytes(range(256)) * 512  # 131072 bytes
        job_id = self.enqueue_fastshare("2001", "remux.mkv", len(payload))
        now = 2_000_000.0

        def flaky_download(client, item, destination, should_pause=None, allow_resume=False):
            self.assertTrue(allow_resume)
            destination.mkdir(parents=True, exist_ok=True)
            partial = destination / f"{item['filename']}.part"
            if not partial.exists():
                partial.write_bytes(payload[:70000])
                raise RuntimeError("Incomplete download")
            # Second attempt sees preserved .part and finishes cleanly.
            self.assertEqual(partial.stat().st_size, 70000)
            target = destination / item["filename"]
            target.write_bytes(payload)
            partial.unlink()
            return target

        with patch.object(queue, "FastShareClient") as fs_cls, \
             patch.object(queue, "download_file", side_effect=flaky_download):
            fs_cls.return_value.login.return_value = {"authenticated": True}

            with patch.object(queue.time, "time", return_value=now):
                job = queue.claim_next_job()
                queue.process_job(job)

            row = self.job_row(job_id)
            self.assertEqual(row["status"], "queued")
            self.assertEqual(row["error"], "Incomplete download")
            # Progress was made, so consecutive retry_count stays 0 and delay is short.
            self.assertEqual(row["retry_count"], 0)
            self.assertEqual(row["total_retries"], 1)
            self.assertEqual(row["next_retry_at"], now + 10.0)

            with patch.object(queue.time, "time", return_value=now + 10.0):
                job = queue.claim_next_job()
                self.assertEqual(job["id"], job_id)
                queue.process_job(job)

        row = self.job_row(job_id)
        self.assertEqual(row["status"], "completed")
        self.assertIsNone(row["error"])
        self.assertIsNone(row["next_retry_at"])

    def test_exhausted_no_progress_retries_mark_failed(self):
        job_id = self.enqueue_fastshare("3001", "dead.mkv", 4096)
        now = 3_000_000.0

        with patch.object(queue, "FastShareClient") as fs_cls, \
             patch.object(
                 queue,
                 "download_file",
                 side_effect=TimeoutError("timed out"),
             ):
            fs_cls.return_value.login.return_value = {"authenticated": True}

            # 3 retries allowed (attempts 1..3 re-queue with 15s, 30s, 60s), 4th fails.
            expected_delays = [15.0, 30.0, 60.0]
            for idx, expected_delay in enumerate(expected_delays, start=1):
                with patch.object(queue.time, "time", return_value=now):
                    job = queue.claim_next_job()
                    self.assertEqual(job["id"], job_id)
                    queue.process_job(job)

                row = self.job_row(job_id)
                self.assertEqual(row["status"], "queued")
                self.assertEqual(row["retry_count"], idx)
                self.assertEqual(row["next_retry_at"], now + expected_delay)
                now += expected_delay

            with patch.object(queue.time, "time", return_value=now):
                job = queue.claim_next_job()
                self.assertEqual(job["id"], job_id)
                queue.process_job(job)

        row = self.job_row(job_id)
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["error"], "TimeoutError")
        self.assertIsNone(row["next_retry_at"])

    def test_total_retry_cap_stops_infinite_progress_retries(self):
        job_id = self.enqueue_fastshare("3002", "trickle.mkv", 10000)
        now = 4_000_000.0

        def trickle(client, item, destination, should_pause=None, allow_resume=False):
            destination.mkdir(parents=True, exist_ok=True)
            partial = destination / f"{item['filename']}.part"
            with partial.open("ab") as fh:
                fh.write(b"x" * 16)
            raise RuntimeError("Incomplete download")

        with patch.object(queue, "FastShareClient") as fs_cls, \
             patch.object(queue, "download_file", side_effect=trickle):
            fs_cls.return_value.login.return_value = {"authenticated": True}

            # MAX_TOTAL_RETRIES = 5 -> 5 retries re-queue, 6th fails.
            for _ in range(5):
                with patch.object(queue.time, "time", return_value=now):
                    job = queue.claim_next_job()
                    queue.process_job(job)
                row = self.job_row(job_id)
                self.assertEqual(row["status"], "queued")
                now += 10.0

            with patch.object(queue.time, "time", return_value=now):
                job = queue.claim_next_job()
                queue.process_job(job)

        row = self.job_row(job_id)
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["total_retries"], 6)

    def test_permanent_errors_fail_immediately(self):
        permanent_errors = [
            (
                urllib.error.HTTPError(
                    "https://data4.fastshare.cloud/download.php?id=1",
                    404,
                    "Not Found",
                    {},
                    None,
                ),
                "HTTP 404",
            ),
            (
                RuntimeError("Not enough free disk space"),
                "Not enough free disk space",
            ),
            (
                RuntimeError("FastShare authentication failed"),
                "Remote authentication failed",
            ),
        ]

        for idx, (err, expected_reason) in enumerate(permanent_errors, start=1):
            with self.subTest(reason=expected_reason):
                job_id = self.enqueue_fastshare(f"400{idx}", f"perm-{idx}.mkv", 1024)
                job = queue.claim_next_job()
                self.assertEqual(job["id"], job_id)

                with patch.object(queue, "FastShareClient") as fs_cls, \
                     patch.object(queue, "download_file", side_effect=err):
                    fs_cls.return_value.login.return_value = {"authenticated": True}
                    queue.process_job(job)

                row = self.job_row(job_id)
                self.assertEqual(row["status"], "failed")
                self.assertEqual(row["error"], expected_reason)
                self.assertEqual(row["retry_count"], 0)
                self.assertEqual(row["total_retries"], 0)

    def test_http_429_honors_retry_after(self):
        job_id = self.enqueue_fastshare("5001", "ratelimited.mkv", 1024)
        now = 5_000_000.0
        err = urllib.error.HTTPError(
            "https://data4.fastshare.cloud/download.php?id=1",
            429,
            "Too Many Requests",
            {"Retry-After": "45"},
            None,
        )

        with patch.object(queue.time, "time", return_value=now):
            job = queue.claim_next_job()
            with patch.object(queue, "FastShareClient") as fs_cls, \
                 patch.object(queue, "download_file", side_effect=err):
                fs_cls.return_value.login.return_value = {"authenticated": True}
                queue.process_job(job)

        row = self.job_row(job_id)
        self.assertEqual(row["status"], "queued")
        self.assertEqual(row["error"], "HTTP 429")
        self.assertEqual(row["next_retry_at"], now + 45.0)

    def test_pause_and_shutdown_precedence_on_transient_error(self):
        job_id = self.enqueue_fastshare("6001", "paused.mkv", 1024)
        job = queue.claim_next_job()
        queue.control_transfer(job_id, "pause")

        with patch.object(queue, "FastShareClient") as fs_cls, \
             patch.object(
                 queue,
                 "download_file",
                 side_effect=ConnectionResetError("reset"),
             ):
            fs_cls.return_value.login.return_value = {"authenticated": True}
            queue.process_job(job)

        row = self.job_row(job_id)
        self.assertEqual(row["status"], "paused")
        self.assertIsNone(row["next_retry_at"])

        # Shutdown during transient error re-queues cleanly without retry penalty.
        queue.control_transfer(job_id, "resume")
        job = queue.claim_next_job()
        queue.STOP_EVENT.set()
        try:
            with patch.object(queue, "FastShareClient") as fs_cls, \
                 patch.object(
                     queue,
                     "download_file",
                     side_effect=ConnectionResetError("reset"),
                 ):
                fs_cls.return_value.login.return_value = {"authenticated": True}
                queue.process_job(job)
        finally:
            queue.STOP_EVENT.clear()

        row = self.job_row(job_id)
        self.assertEqual(row["status"], "queued")
        self.assertEqual(row["retry_count"], 0)
        self.assertEqual(row["total_retries"], 0)
        self.assertIsNone(row["next_retry_at"])

    def test_queue_pause_blocks_claim_and_persists_across_restart(self):
        job_id = self.enqueue_fastshare("7001", "hold.mkv", 1024)

        self.assertFalse(queue.is_queue_paused())
        self.assertEqual(queue.set_queue_paused(True), {"paused": True})
        self.assertTrue(queue.is_queue_paused())
        self.assertIsNone(queue.claim_next_job())

        # Restart keeps queue paused.
        queue.initialize()
        self.assertTrue(queue.is_queue_paused())
        self.assertIsNone(queue.claim_next_job())

        # Resuming allows claiming the queued job.
        self.assertEqual(queue.set_queue_paused(False), {"paused": False})
        job = queue.claim_next_job()
        self.assertIsNotNone(job)
        self.assertEqual(job["id"], job_id)

    def test_queue_pause_stops_active_transfer_and_requeues(self):
        job_id = self.enqueue_fastshare("7002", "active.mkv", 4096)
        job = queue.claim_next_job()
        self.assertEqual(job["id"], job_id)

        queue.set_queue_paused(True)
        self.assertTrue(queue.should_pause_transfer(job_id))

        with patch.object(queue, "FastShareClient") as fs_cls, \
             patch.object(
                 queue,
                 "download_file",
                 side_effect=queue.DownloadPaused(),
             ):
            fs_cls.return_value.login.return_value = {"authenticated": True}
            queue.process_job(job)

        row = self.job_row(job_id)
        self.assertEqual(row["status"], "queued")
        self.assertIsNone(row["error"])
        self.assertIsNone(queue.claim_next_job())

        queue.set_queue_paused(False)
        resumed = queue.claim_next_job()
        self.assertIsNotNone(resumed)
        self.assertEqual(resumed["id"], job_id)

    def test_individual_pause_precedence_over_queue_pause(self):
        job_id = self.enqueue_fastshare("7003", "manual-pause.mkv", 4096)
        job = queue.claim_next_job()

        queue.control_transfer(job_id, "pause")
        queue.set_queue_paused(True)

        with patch.object(queue, "FastShareClient") as fs_cls, \
             patch.object(
                 queue,
                 "download_file",
                 side_effect=queue.DownloadPaused(),
             ):
            fs_cls.return_value.login.return_value = {"authenticated": True}
            queue.process_job(job)

        row = self.job_row(job_id)
        self.assertEqual(row["status"], "paused")

        queue.set_queue_paused(False)
        self.assertIsNone(queue.claim_next_job())

    def test_queue_pause_during_transient_error_skips_retry_penalty(self):
        job_id = self.enqueue_fastshare("7004", "transient.mkv", 4096)
        job = queue.claim_next_job()
        queue.set_queue_paused(True)

        with patch.object(queue, "FastShareClient") as fs_cls, \
             patch.object(
                 queue,
                 "download_file",
                 side_effect=ConnectionResetError("reset"),
             ):
            fs_cls.return_value.login.return_value = {"authenticated": True}
            queue.process_job(job)

        row = self.job_row(job_id)
        self.assertEqual(row["status"], "queued")
        self.assertIsNone(row["error"])
        self.assertEqual(row["retry_count"], 0)
        self.assertEqual(row["total_retries"], 0)
        self.assertIsNone(row["next_retry_at"])

    def test_cleanup_download_dir_removes_partial_and_empty_dirs(self):
        job_dir = queue.DOWNLOAD_DIR / "abc123"
        job_dir.mkdir(parents=True)
        part_file = job_dir / "movie.mkv.part"
        part_file.write_bytes(b"partial")

        queue.cleanup_download_dir("abc123", remove_partial=True)
        self.assertFalse(part_file.exists())
        self.assertFalse(job_dir.exists())

        # Completed file is preserved when remove_partial=False.
        keep_dir = queue.DOWNLOAD_DIR / "keep456"
        keep_dir.mkdir(parents=True)
        final_file = keep_dir / "movie.mkv"
        final_file.write_bytes(b"complete")

        queue.cleanup_download_dir("keep456", remove_partial=False)
        self.assertTrue(final_file.exists())
        self.assertTrue(keep_dir.exists())

        # Empty completed job directory is removed cleanly.
        final_file.unlink()
        queue.cleanup_download_dir("keep456", remove_partial=False)
        self.assertFalse(keep_dir.exists())

    def test_fastshare_host_allowlist_and_rejection(self):
        from download import FASTSHARE_DOWNLOAD_HOST_RE

        for host in (
            "data.fastshare.cloud",
            "data14.fastshare.cloud",
            "s9.fastshare.cloud",
            "cdn-01.fastshare.cloud",
            "dl.eu1.fastshare.cloud",
        ):
            with self.subTest(valid=host):
                self.assertIsNotNone(
                    FASTSHARE_DOWNLOAD_HOST_RE.fullmatch(host)
                )

        for host in (
            "fastshare.cloud",
            "evilfastshare.cloud",
            "data.fastshare.cloud.example.com",
            "-bad.fastshare.cloud",
            "127.0.0.1",
        ):
            with self.subTest(invalid=host):
                self.assertIsNone(
                    FASTSHARE_DOWNLOAD_HOST_RE.fullmatch(host)
                )

    def test_cancel_paused_and_running_transfers_cleans_partial_files(self):
        # Paused transfer cancels immediately and deletes .part file.
        job_id = self.enqueue_fastshare(ident="999111", size=4096)
        queue.control_transfer(job_id, "pause")
        job_dir = queue.DOWNLOAD_DIR / job_id
        job_dir.mkdir(parents=True)
        part_file = job_dir / "movie.mkv.part"
        part_file.write_bytes(b"x" * 1024)

        result = queue.control_transfer(job_id, "cancel")
        self.assertEqual(result, "cancelled")
        self.assertIsNone(self.job_row(job_id))
        self.assertFalse(part_file.exists())
        self.assertFalse(job_dir.exists())

        # Running transfer transitions to cancelling and deletes on worker exit.
        running_id = self.enqueue_fastshare(ident="999888", size=4096)
        queue.set_status(running_id, "running")
        run_dir = queue.DOWNLOAD_DIR / running_id
        run_dir.mkdir(parents=True)
        run_part = run_dir / "movie.mkv.part"
        run_part.write_bytes(b"y" * 512)

        self.assertEqual(queue.control_transfer(running_id, "cancel"), "cancelling")
        self.assertTrue(queue.should_pause_transfer(running_id))
        queue.finish_transfer(running_id, "paused")
        self.assertIsNone(self.job_row(running_id))
        self.assertFalse(run_dir.exists())

        # Completed transfer cannot be cancelled.
        done_id = self.enqueue_fastshare(ident="999777", size=4096)
        queue.set_status(done_id, "completed")
        with self.assertRaises(ValueError):
            queue.control_transfer(done_id, "cancel")

        # Startup recovers leftover cancelling rows and deletes their files.
        stale_id = self.enqueue_fastshare(ident="999666", size=4096)
        queue.set_status(stale_id, "cancelling")
        stale_dir = queue.DOWNLOAD_DIR / stale_id
        stale_dir.mkdir(parents=True)
        (stale_dir / "movie.mkv.part").write_bytes(b"z" * 128)
        queue.initialize()
        self.assertIsNone(self.job_row(stale_id))
        self.assertFalse(stale_dir.exists())

    def test_crash_zero_tail_recovers_and_completes_download(self):
        # Simulate a file whose last 128 KiB were zero-filled during a crash.
        total_size = 512 * 1024
        full_data = bytes((i * 31 + 7) % 251 + 1 for i in range(total_size))
        good_prefix_len = 256 * 1024
        zero_tail_len = 128 * 1024

        dest = queue.DOWNLOAD_DIR / "recover-job"
        dest.mkdir(parents=True)
        part = dest / "movie.mkv.part"
        part.write_bytes(full_data[:good_prefix_len] + (b"\x00" * zero_tail_len))

        class RangeResponse:
            def __init__(self, start):
                self.status = 206
                self.headers = {
                    "Content-Range": f"bytes {start}-{total_size - 1}/{total_size}",
                    "Content-Length": str(total_size - start),
                    "Content-Type": "application/octet-stream",
                }
                self._buf = io.BytesIO(full_data[start:])

            def read(self, n=-1):
                return self._buf.read(n)

            def close(self):
                self._buf.close()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        seen_ranges = []

        class FakeOpener:
            def open(self, req, timeout=60):
                rng = req.get_header("Range")
                seen_ranges.append(rng)
                start = int(rng.removeprefix("bytes=").rstrip("-"))
                return RangeResponse(start)

        client = SimpleNamespace(token="tok123", opener=FakeOpener())
        item = {
            "provider": "fastshare",
            "id": "123",
            "filename": "movie.mkv",
            "download_url": "https://data.fastshare.cloud/download.php",
            "data": {"value": total_size},
        }

        target = download_file(client, item, dest, allow_resume=True)
        self.assertEqual(target.read_bytes(), full_data)
        self.assertEqual(len(seen_ranges), 2)
        self.assertEqual(seen_ranges[1], f"bytes={good_prefix_len - 65536}-")

    def test_fastshare_subscription_expiry_parser_and_account_status(self):
        from datetime import date
        from fastshare import FastShareClient, parse_subscription_expiry

        html_renew = (
            "<h1>Tvoje předplatné je aktivní</h1>"
            "<p>Další platba: 9. 1. 2027.</p>"
        )
        until, days, renew = parse_subscription_expiry(
            html_renew, today=date(2026, 12, 12)
        )
        self.assertEqual(until, "2027-01-09")
        self.assertEqual(days, 28)
        self.assertTrue(renew)

        html_until = "<p>Platné do: 20.12.2026</p>"
        until2, days2, renew2 = parse_subscription_expiry(
            html_until, today=date(2026, 12, 12)
        )
        self.assertEqual(until2, "2026-12-20")
        self.assertEqual(days2, 8)
        self.assertFalse(renew2)

        client = FastShareClient()
        with patch.object(
            client,
            "request",
            return_value={"user": {"hash": "fs-tok", "unlimited": True, "data": {"value": "0"}}},
        ):
            client.login("u", "p")

        fake_resp = Mock()
        fake_resp.read.return_value = html_renew.encode("utf-8")
        fake_resp.__enter__ = Mock(return_value=fake_resp)
        fake_resp.__exit__ = Mock(return_value=False)

        with patch.object(client.opener, "open", return_value=fake_resp):
            status = client.account_status()

        self.assertTrue(status["vip"])
        self.assertEqual(status["vip_until"], "2027-01-09")
        self.assertTrue(status["auto_renew"])
        self.assertEqual(status["credit_mb"], 0)

    def test_library_index_disables_boxset_collapse(self):
        from discover import library as discover_library

        captured = {}

        def fake_get(path, **params):
            captured["path"] = path
            captured["params"] = params
            return {
                "TotalRecordCount": 2,
                "Items": [
                    {
                        "Id": "abc123movie",
                        "Type": "Movie",
                        "ProviderIds": {"Tmdb": "772"},
                    },
                    {
                        "Id": "def456series",
                        "Type": "Series",
                        "ProviderIds": {"Tmdb": "84773"},
                    },
                ],
            }

        with patch.object(discover_library, "jellyfin_get", side_effect=fake_get):
            idx = discover_library.get_library_index()

        self.assertEqual(captured["params"].get("CollapseBoxSetItems"), "false")
        self.assertEqual(idx["keys"], ["movie:772", "tv:84773"])
        self.assertEqual(
            idx["items"],
            {"movie:772": "abc123movie", "tv:84773": "def456series"},
        )
        self.assertTrue(idx["jellyfin_url"].startswith("https://"))
        self.assertEqual(idx["movies"], 1)
        self.assertEqual(idx["series"], 1)


if __name__ == "__main__":
    unittest.main()
