import os
import re
import shutil
from storage_config import storage_mounted
import uuid
import sqlite3
import threading

from pathlib import Path
from contextlib import contextmanager

from fastshare import FastShareClient
from providers.webshare import WebShareProvider
from download import (
    download_file,
    DownloadPaused,
    ResumeNotSupported,
)
from media_import import migrate, process_import


STATE_DIR = Path(
    os.getenv(
        "DOWNLOADER_STATE_DIR",
        str(Path(__file__).parent / ".state"),
    )
)
DOWNLOAD_DIR = Path("/mnt/storage/media/downloads")
DB_PATH = STATE_DIR / "downloads.db"

STOP_EVENT = threading.Event()


@contextmanager
def database():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row

    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def migrate_providers(db):
    columns = {
        row["name"]
        for row in db.execute(
            "PRAGMA table_info(downloads)"
        )
    }

    if "provider" not in columns:
        db.execute("""
            ALTER TABLE downloads
            ADD COLUMN provider TEXT
            NOT NULL DEFAULT 'fastshare'
        """)


def initialize():
    if not storage_mounted():
        raise RuntimeError("NAS storage is not mounted")

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

    with database() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("BEGIN IMMEDIATE")

        db.execute("""
            CREATE TABLE IF NOT EXISTS downloads (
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

        # Apply media import database migrations.
        migrate(db)
        migrate_providers(db)

        # Recover interrupted jobs after restart.
        db.execute("""
            UPDATE downloads
            SET status = 'queued'
            WHERE status = 'running'
        """)

        db.execute("""
            UPDATE downloads
            SET status = 'paused'
            WHERE status = 'pausing'
        """)


def enqueue(item, destination=None):
    provider = item.get("provider", "fastshare")
    ident = str(item["id"])

    if provider not in ("fastshare", "webshare"):
        raise ValueError("Unsupported provider")

    if provider == "webshare":

        if not re.fullmatch(r"[a-zA-Z0-9]{1,64}", ident):
            raise ValueError("Invalid Webshare file ID")

        source_id = f"webshare:{ident}"
        download_url = ""

    else:

        if not re.fullmatch(r"[0-9]{1,64}", ident):
            raise ValueError("Invalid FastShare file ID")

        source_id = ident
        download_url = item["download_url"]

    filename = item["filename"]
    size = int(item["data"]["value"])

    if (
        filename in ("", ".", "..")
        or "/" in filename
        or "\\" in filename
        or any(ord(c) < 32 for c in filename)
        or size <= 0
    ):
        raise ValueError("Invalid file information")

    job_id = uuid.uuid4().hex

    with database() as db:
        db.execute("""
            INSERT INTO downloads (
                id,
                provider,
                source_id,
                filename,
                download_url,
                size,
                destination,
                import_status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            job_id,
            provider,
            source_id,
            filename,
            download_url,
            size,
            destination,
            "pending" if destination else "not_requested",
        ))

    return job_id


def set_status(job_id, status, error=None):
    with database() as db:
        db.execute("""
            UPDATE downloads
            SET status = ?, error = ?
            WHERE id = ?
        """, (
            status,
            error,
            job_id,
        ))


def control_transfer(job_id, action):

    with database() as db:
        db.execute("BEGIN IMMEDIATE")

        job = db.execute("""
            SELECT status
            FROM downloads
            WHERE id = ?
        """, (job_id,)).fetchone()

        if not job:
            raise LookupError("Transfer not found")

        status = job["status"]

        if action == "pause":
            if status == "running":
                new_status = "pausing"
            elif status == "queued":
                new_status = "paused"
            elif status in ("paused", "pausing"):
                return status
            else:
                raise ValueError("Transfer cannot be paused")

        elif action == "resume":
            if status not in ("paused", "interrupted"):
                raise ValueError("Transfer cannot be resumed")

            new_status = "queued"

        else:
            raise ValueError("Unknown transfer action")

        db.execute("""
            UPDATE downloads
            SET status = ?, error = NULL
            WHERE id = ?
        """, (new_status, job_id))

        return new_status


def should_pause_transfer(job_id):

    if STOP_EVENT.is_set():
        return True

    with database() as db:
        row = db.execute("""
            SELECT status FROM downloads WHERE id = ?
        """, (job_id,)).fetchone()

    return not row or row["status"] != "running"


def finish_transfer(job_id, status, error=None):

    with database() as db:
        db.execute("BEGIN IMMEDIATE")

        row = db.execute("""
            SELECT status FROM downloads WHERE id = ?
        """, (job_id,)).fetchone()

        if not row or row["status"] not in (
            "running", "pausing"
        ):
            return

        if status != "completed":
            if row["status"] == "pausing":
                status = "paused"
            elif STOP_EVENT.is_set():
                status = "queued"
                error = None

        db.execute("""
            UPDATE downloads
            SET status = ?, error = ?
            WHERE id = ?
        """, (status, error, job_id))


def list_downloads():
    with database() as db:
        rows = db.execute("""
            SELECT id,
                   provider,
                   source_id,
                   filename,
                   size,
                   status,
                   error,
                   created_at,
                   destination,
                   import_status,
                   import_error
            FROM downloads
            ORDER BY created_at DESC
        """).fetchall()

    results = []

    for row in rows:
        job = dict(row)

        folder = DOWNLOAD_DIR / job["id"]
        target = folder / job["filename"]
        partial = folder / (job["filename"] + ".part")

        downloaded = 0

        for path in (target, partial):
            try:
                downloaded = path.stat().st_size
                break
            except FileNotFoundError:
                continue

        # Preserve completed progress after media import.
        if job["status"] == "completed":
            downloaded = job["size"]

        job["downloaded"] = downloaded

        job["progress"] = round(
            downloaded / job["size"] * 100, 2
        ) if job["size"] > 0 else 0

        results.append(job)

    return results


def import_worker():
    print("Import worker started", flush=True)

    while not STOP_EVENT.is_set():
        process_import(database, DOWNLOAD_DIR)
        STOP_EVENT.wait(2)


def worker():
    print("Download worker started", flush=True)

    while not STOP_EVENT.is_set():


        # Select the next queued download.
        with database() as db:
            db.execute("BEGIN IMMEDIATE")

            row = db.execute("""
                SELECT *
                FROM downloads
                WHERE status = 'queued'
                ORDER BY created_at ASC
                LIMIT 1
            """).fetchone()

            if row and not storage_mounted():
                row = None

            if row:
                reserved = db.execute(
                    "SELECT COALESCE(SUM(size), 0) "
                    "FROM downloads WHERE status = 'running'"
                ).fetchone()[0]

                free = shutil.disk_usage(DOWNLOAD_DIR).free

                if reserved and reserved + row["size"] > free:
                    row = None

            if row:
                job = dict(row)

                db.execute("""
                    UPDATE downloads
                    SET status = 'running',
                        error = NULL
                    WHERE id = ?
                """, (job["id"],))

        if not row:
            STOP_EVENT.wait(2)
            continue

        try:
            # Prevent writes to the system disk when NAS
            # storage is unavailable.
            if not storage_mounted():
                raise RuntimeError("Storage unavailable")

            destination = DOWNLOAD_DIR / job["id"]

            target = destination / job["filename"]
            partial = destination / (job["filename"] + ".part")

            # Reject unexpected symbolic links.
            if target.is_symlink() or partial.is_symlink():
                raise RuntimeError("Unexpected symbolic link")

            # Recover completed downloads after restart.
            if target.exists():
                if target.stat().st_size == job["size"]:
                    finish_transfer(job["id"], "completed")
                else:
                    finish_transfer(
                        job["id"],
                        "failed",
                        "File size mismatch",
                    )

                continue

            print(
                f"Starting download: {job['id']}",
                flush=True,
            )

            provider = job["provider"]

            if provider == "fastshare":

                client = FastShareClient()

                client.login(
                    os.environ["FASTSHARE_USERNAME"],
                    os.environ["FASTSHARE_PASSWORD"],
                )

                ident = job["source_id"]

            elif provider == "webshare":

                username = os.getenv("WEBSHARE_USERNAME")
                password = os.getenv("WEBSHARE_PASSWORD")

                if not username or not password:
                    raise RuntimeError(
                        "Webshare credentials missing"
                    )

                client = WebShareProvider()
                client.login(username, password)

                ident = job["source_id"].removeprefix(
                    "webshare:"
                )

            else:
                raise RuntimeError("Unsupported provider")

            item = {
                "provider": provider,
                "id": ident,
                "filename": job["filename"],
                "download_url": job["download_url"],
                "data": {
                    "value": job["size"]
                },
            }

            # Download the file to persistent NAS storage.
            download_file(
                client,
                item,
                destination,
                should_pause=lambda: should_pause_transfer(
                    job["id"]
                ),
                allow_resume=True,
            )

            finish_transfer(
                job["id"],
                "completed",
            )

            print(
                f"Download completed: {job['id']}",
                flush=True,
            )

        except DownloadPaused:

            finish_transfer(job["id"], "paused")

        except ResumeNotSupported as error:

            finish_transfer(
                job["id"],
                "paused",
                str(error),
            )

        except Exception as error:
            safe_messages = {
                "Unsupported provider",
                "Webshare credentials missing",
                "Webshare authentication failed",
                "Unexpected Webshare download URL",
                "Invalid Webshare file ID",
                "Authentication required",
                "Unexpected download URL",
                "Invalid filename",
                "Invalid authentication token",
                "Unexpected token format",
                "File already exists",
                "Not enough free disk space",
                "Unexpected HTTP status",
                "Unexpected response type",
                "Unexpected file size",
                "File exceeds expected size",
                "Incomplete download",
                "Storage unavailable",
                "Unexpected symbolic link",
            }

            reason = type(error).__name__

            if isinstance(error, RuntimeError):
                if str(error) in safe_messages:
                    reason = str(error)
                elif str(error) == "FastShare authentication failed":
                    reason = "Remote authentication failed"

            finish_transfer(
                job["id"],
                "failed",
                reason,
            )

            print(
                f"Download failed: {job['id']} "
                f"({reason})",
                flush=True,
            )

    print("Download worker stopped", flush=True)
