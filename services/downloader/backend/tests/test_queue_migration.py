import sqlite3
import tempfile
import unittest

from pathlib import Path
from contextlib import closing
from unittest.mock import patch

import download_queue as queue


class QueueMigrationTests(unittest.TestCase):

    def setUp(self):

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        root = Path(tmp.name)

        self.db_path = root / "downloads.db"

        config = patch.multiple(
            queue,
            STATE_DIR=root,
            DB_PATH=self.db_path,
            DOWNLOAD_DIR=root / "downloads",
        )

        config.start()
        self.addCleanup(config.stop)

        storage = patch.object(
            queue,
            "storage_mounted",
            return_value=True,
        )

        storage.start()
        self.addCleanup(storage.stop)

        # Simulate the original production database.
        with closing(
            sqlite3.connect(self.db_path)
        ) as db, db:

            db.execute("""
                CREATE TABLE downloads (
                    id TEXT PRIMARY KEY,
                    source_id TEXT UNIQUE NOT NULL,
                    filename TEXT NOT NULL,
                    download_url TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    status TEXT DEFAULT 'queued',
                    error TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)

            db.execute("""
                INSERT INTO downloads (
                    id, source_id, filename,
                    download_url, size, status
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                "existing-job",
                "8066239",
                "Big Buck Bunny.mp4",
                "https://example.invalid/download",
                1048576,
                "completed",
            ))

    def test_existing_history_preserved(self):

        queue.initialize()

        with queue.database() as db:
            row = db.execute("""
                SELECT *
                FROM downloads
                WHERE id = 'existing-job'
            """).fetchone()

        self.assertEqual(row["provider"], "fastshare")
        self.assertEqual(row["source_id"], "8066239")
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["size"], 1048576)
        self.assertEqual(row["retry_count"], 0)
        self.assertEqual(row["total_retries"], 0)
        self.assertIsNone(row["next_retry_at"])
        self.assertFalse(queue.is_queue_paused())

    def test_migration_is_idempotent(self):

        queue.initialize()
        queue.initialize()
        queue.initialize()

        with queue.database() as db:

            columns = [
                row["name"]
                for row in db.execute(
                    "PRAGMA table_info(downloads)"
                )
            ]

            count = db.execute(
                "SELECT COUNT(*) FROM downloads"
            ).fetchone()[0]

        self.assertEqual(columns.count("provider"), 1)
        self.assertEqual(columns.count("retry_count"), 1)
        self.assertEqual(columns.count("total_retries"), 1)
        self.assertEqual(columns.count("next_retry_at"), 1)
        self.assertEqual(count, 1)

    def test_legacy_enqueue_compatible(self):

        queue.initialize()

        job_id = queue.enqueue({
            "id": "123456",
            "filename": "Test video.mp4",
            "download_url":
                "https://example.invalid/download",
            "data": {"value": 1024},
        })

        jobs = queue.list_downloads()

        job = next(
            item for item in jobs
            if item["id"] == job_id
        )

        self.assertEqual(job["provider"], "fastshare")
        self.assertEqual(job["source_id"], "123456")
        self.assertEqual(job["status"], "queued")

    def test_interrupted_job_recovery(self):

        with queue.database() as db:
            db.execute("""
                UPDATE downloads
                SET status = 'running'
                WHERE id = 'existing-job'
            """)

        queue.initialize()

        with queue.database() as db:
            row = db.execute("""
                SELECT status, provider
                FROM downloads
                WHERE id = 'existing-job'
            """).fetchone()

        self.assertEqual(row["status"], "queued")
        self.assertEqual(row["provider"], "fastshare")

    def test_stale_importing_job_recovered_to_pending(self):

        queue.initialize()

        with queue.database() as db:
            db.execute("""
                UPDATE downloads
                SET status = 'completed',
                    destination = 'movies/Test (2024)/Test (2024).mkv',
                    import_status = 'importing'
                WHERE id = 'existing-job'
            """)

        queue.initialize()

        with queue.database() as db:
            row = db.execute("""
                SELECT status, import_status
                FROM downloads
                WHERE id = 'existing-job'
            """).fetchone()

        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["import_status"], "pending")

    def test_list_downloads_reports_live_import_progress(self):

        from media_import import staging_path_for

        queue.initialize()

        dest_rel = "movies/Test (2024)/Test (2024).mkv"
        with queue.database() as db:
            db.execute("""
                UPDATE downloads
                SET status = 'completed',
                    size = 1000,
                    destination = ?,
                    import_status = 'importing'
                WHERE id = 'existing-job'
            """, (dest_rel,))

        staging = staging_path_for(
            queue.DOWNLOAD_DIR.parent / dest_rel,
            "existing-job",
        )
        staging.parent.mkdir(parents=True, exist_ok=True)
        staging.write_bytes(b"x" * 625)

        jobs = queue.list_downloads()
        job = next(item for item in jobs if item["id"] == "existing-job")
        self.assertEqual(job["import_status"], "importing")
        self.assertEqual(job["import_bytes"], 625)
        self.assertEqual(job["import_progress"], 62.5)

        with queue.database() as db:
            db.execute("""
                UPDATE downloads
                SET import_status = 'imported'
                WHERE id = 'existing-job'
            """)

        jobs = queue.list_downloads()
        job = next(item for item in jobs if item["id"] == "existing-job")
        self.assertIsNone(job["import_bytes"])
        self.assertEqual(job["import_progress"], 100.0)


if __name__ == "__main__":
    unittest.main()
