import http.client
import os
import re
import shutil
import socket
import ssl
import time
import urllib.error
from storage_config import storage_mounted
import uuid
import sqlite3
import threading

from pathlib import Path
from contextlib import contextmanager

from fastshare import FastShareClient
from providers.webshare import WebShareProvider, WebshareAPIError
from download import (
    download_file,
    DownloadPaused,
    ResumeNotSupported,
)
from media_import import migrate, process_import, staging_path_for


STATE_DIR = Path(
    os.getenv(
        "DOWNLOADER_STATE_DIR",
        str(Path(__file__).parent / ".state"),
    )
)
DOWNLOAD_DIR = Path("/mnt/storage/media/downloads")
DB_PATH = STATE_DIR / "downloads.db"

MAX_DOWNLOAD_RETRIES = max(
    0, int(os.getenv("DOWNLOAD_MAX_RETRIES", "5"))
)
MAX_TOTAL_RETRIES = max(
    MAX_DOWNLOAD_RETRIES,
    int(os.getenv("DOWNLOAD_MAX_TOTAL_RETRIES", "25")),
)
RETRY_BASE_DELAY = max(
    1.0, float(os.getenv("DOWNLOAD_RETRY_BASE_DELAY", "15"))
)
RETRY_MAX_DELAY = max(
    RETRY_BASE_DELAY,
    float(os.getenv("DOWNLOAD_RETRY_MAX_DELAY", "300")),
)
RETRY_PROGRESS_DELAY = max(
    1.0, float(os.getenv("DOWNLOAD_RETRY_PROGRESS_DELAY", "10"))
)

RETRYABLE_HTTP_STATUS = frozenset({
    408, 425, 429, 500, 502, 503, 504,
})
RETRYABLE_RUNTIME_MESSAGES = frozenset({
    "Incomplete download",
    "Storage unavailable",
})
SAFE_RUNTIME_MESSAGES = frozenset({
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
})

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


def migrate_retries(db):
    columns = {
        row["name"]
        for row in db.execute(
            "PRAGMA table_info(downloads)"
        )
    }

    if "retry_count" not in columns:
        db.execute("""
            ALTER TABLE downloads
            ADD COLUMN retry_count INTEGER
            NOT NULL DEFAULT 0
        """)

    if "total_retries" not in columns:
        db.execute("""
            ALTER TABLE downloads
            ADD COLUMN total_retries INTEGER
            NOT NULL DEFAULT 0
        """)

    if "next_retry_at" not in columns:
        db.execute("""
            ALTER TABLE downloads
            ADD COLUMN next_retry_at REAL
        """)


def migrate_queue_settings(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS queue_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)


def _is_queue_paused(db):
    row = db.execute("""
        SELECT value
        FROM queue_settings
        WHERE key = 'queue_paused'
    """).fetchone()

    return bool(row and row["value"] == "1")


def is_queue_paused():
    with database() as db:
        return _is_queue_paused(db)


def get_queue_state():
    return {"paused": is_queue_paused()}


def set_queue_paused(paused):
    flag = "1" if paused else "0"

    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            INSERT INTO queue_settings (key, value)
            VALUES ('queue_paused', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """, (flag,))

    return {"paused": bool(paused)}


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

        # Apply media import and queue migrations.
        migrate(db)
        migrate_providers(db)
        migrate_retries(db)
        migrate_queue_settings(db)

        # Recover interrupted jobs after restart.
        db.execute("""
            UPDATE downloads
            SET status = 'queued',
                next_retry_at = NULL
            WHERE status = 'running'
        """)

        db.execute("""
            UPDATE downloads
            SET status = 'paused',
                next_retry_at = NULL
            WHERE status = 'pausing'
        """)

        db.execute("""
            UPDATE downloads
            SET import_status = 'pending',
                import_error = NULL
            WHERE status = 'completed'
              AND import_status = 'importing'
        """)

        cancelling_rows = db.execute("""
            SELECT id
            FROM downloads
            WHERE status = 'cancelling'
        """).fetchall()

        if cancelling_rows:
            db.execute("""
                DELETE FROM downloads
                WHERE status = 'cancelling'
            """)

    for row in cancelling_rows:
        cleanup_download_dir(
            row["id"],
            remove_partial=True,
            remove_target=True,
        )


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

    removed = False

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

            db.execute("""
                UPDATE downloads
                SET status = ?,
                    error = NULL,
                    next_retry_at = NULL
                WHERE id = ?
            """, (new_status, job_id))

        elif action == "resume":
            if status not in ("paused", "interrupted", "failed"):
                raise ValueError("Transfer cannot be resumed")

            new_status = "queued"

            db.execute("""
                UPDATE downloads
                SET status = ?,
                    error = NULL,
                    retry_count = 0,
                    total_retries = 0,
                    next_retry_at = NULL
                WHERE id = ?
            """, (new_status, job_id))

        elif action == "cancel":
            if status in ("running", "pausing"):
                new_status = "cancelling"

                db.execute("""
                    UPDATE downloads
                    SET status = ?,
                        error = NULL,
                        next_retry_at = NULL
                    WHERE id = ?
                """, (new_status, job_id))

                return new_status

            if status == "cancelling":
                return status

            if status in ("queued", "paused", "failed", "interrupted"):
                db.execute("""
                    DELETE FROM downloads
                    WHERE id = ?
                """, (job_id,))

                removed = True
                new_status = "cancelled"
            else:
                raise ValueError("Completed transfer cannot be cancelled")

        else:
            raise ValueError("Unknown transfer action")

    if removed:
        cleanup_download_dir(
            job_id,
            remove_partial=True,
            remove_target=True,
        )

    return new_status


def should_pause_transfer(job_id):

    if STOP_EVENT.is_set():
        return True

    with database() as db:
        if _is_queue_paused(db):
            return True

        row = db.execute("""
            SELECT status FROM downloads WHERE id = ?
        """, (job_id,)).fetchone()

    return not row or row["status"] != "running"


def partial_file_size(job_id, filename):
    try:
        return (
            DOWNLOAD_DIR / job_id / f"{filename}.part"
        ).stat().st_size
    except OSError:
        return 0


def cleanup_download_dir(job_id, remove_partial=False, remove_target=False):
    if not isinstance(job_id, str) or not re.fullmatch(
        r"[a-zA-Z0-9_-]{1,64}", job_id
    ):
        return

    try:
        root = DOWNLOAD_DIR.resolve()
        folder = DOWNLOAD_DIR / job_id
        if folder.is_symlink() or not folder.is_dir():
            return
        if not folder.resolve().is_relative_to(root):
            return

        if remove_partial or remove_target:
            for entry in folder.iterdir():
                if entry.is_symlink() or not entry.is_file():
                    continue
                is_part = entry.name.endswith(".part")
                if (remove_partial and is_part) or (remove_target and not is_part):
                    try:
                        entry.unlink()
                    except OSError:
                        pass

        try:
            folder.rmdir()
        except OSError:
            pass
    except OSError:
        pass


def classify_error_reason(error):
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTP {error.code}"

    if isinstance(error, WebshareAPIError):
        return error.user_message

    if isinstance(error, RuntimeError):
        message = str(error)
        if message in SAFE_RUNTIME_MESSAGES:
            return message
        if message == "FastShare authentication failed":
            return "Remote authentication failed"

    if (
        isinstance(error, OSError)
        and not isinstance(
            error,
            (
                urllib.error.URLError,
                ConnectionError,
                TimeoutError,
                socket.timeout,
                ssl.SSLError,
            ),
        )
        and getattr(error, "strerror", None)
    ):
        return f"{type(error).__name__}: {error.strerror}"

    return type(error).__name__


def is_retryable_error(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code in RETRYABLE_HTTP_STATUS

    if isinstance(error, WebshareAPIError):
        return error.retryable

    if isinstance(
        error,
        (
            urllib.error.URLError,
            http.client.HTTPException,
            ConnectionError,
            TimeoutError,
            socket.timeout,
            ssl.SSLError,
        ),
    ):
        return True

    if (
        isinstance(error, RuntimeError)
        and str(error) in RETRYABLE_RUNTIME_MESSAGES
    ):
        return True

    return False


def extract_retry_after(error):
    if not isinstance(error, urllib.error.HTTPError):
        return None

    headers = getattr(error, "headers", None)
    if not headers:
        return None

    raw = headers.get("Retry-After")
    if not raw:
        return None

    try:
        value = float(str(raw).strip())
    except ValueError:
        return None

    return value if value > 0 else None


def finish_transfer(job_id, status, error=None):

    cancelled = False

    with database() as db:
        db.execute("BEGIN IMMEDIATE")

        row = db.execute("""
            SELECT status FROM downloads WHERE id = ?
        """, (job_id,)).fetchone()

        if not row or row["status"] not in (
            "running", "pausing", "cancelling"
        ):
            return

        if row["status"] == "cancelling":
            db.execute("""
                DELETE FROM downloads
                WHERE id = ?
            """, (job_id,))
            cancelled = True
        else:
            if status != "completed":
                if row["status"] == "pausing":
                    status = "paused"
                elif STOP_EVENT.is_set() or (
                    status == "paused" and _is_queue_paused(db)
                ):
                    status = "queued"
                    error = None

            db.execute("""
                UPDATE downloads
                SET status = ?,
                    error = ?,
                    next_retry_at = NULL
                WHERE id = ?
            """, (status, error, job_id))

    if cancelled:
        cleanup_download_dir(
            job_id,
            remove_partial=True,
            remove_target=True,
        )


def schedule_retry(
    job_id,
    reason,
    made_progress=False,
    retry_after=None,
):

    cancelled = False

    with database() as db:
        db.execute("BEGIN IMMEDIATE")

        row = db.execute("""
            SELECT status, retry_count, total_retries
            FROM downloads
            WHERE id = ?
        """, (job_id,)).fetchone()

        if not row or row["status"] not in (
            "running", "pausing", "cancelling"
        ):
            return None

        if row["status"] == "cancelling":
            db.execute("""
                DELETE FROM downloads
                WHERE id = ?
            """, (job_id,))
            cancelled = True
        elif row["status"] == "pausing":
            db.execute("""
                UPDATE downloads
                SET status = 'paused',
                    error = NULL,
                    next_retry_at = NULL
                WHERE id = ?
            """, (job_id,))
            return ("paused", 0, 0, 0.0)

        if not cancelled:
            if STOP_EVENT.is_set() or _is_queue_paused(db):
                db.execute("""
                    UPDATE downloads
                    SET status = 'queued',
                        error = NULL,
                        next_retry_at = NULL
                    WHERE id = ?
                """, (job_id,))
                return ("queued", 0, 0, 0.0)

            next_total = (row["total_retries"] or 0) + 1
            next_consecutive = (
                0 if made_progress
                else (row["retry_count"] or 0) + 1
            )

            if (
                MAX_DOWNLOAD_RETRIES <= 0
                or next_consecutive > MAX_DOWNLOAD_RETRIES
                or next_total > MAX_TOTAL_RETRIES
            ):
                db.execute("""
                    UPDATE downloads
                    SET status = 'failed',
                        error = ?,
                        retry_count = ?,
                        total_retries = ?,
                        next_retry_at = NULL
                    WHERE id = ?
                """, (reason, next_consecutive, next_total, job_id))
                return ("failed", next_consecutive, next_total, 0.0)

            if made_progress:
                delay = RETRY_PROGRESS_DELAY
            else:
                delay = min(
                    RETRY_MAX_DELAY,
                    RETRY_BASE_DELAY * (2 ** (next_consecutive - 1)),
                )

            if retry_after is not None:
                delay = max(delay, min(RETRY_MAX_DELAY, retry_after))

            next_retry_at = time.time() + delay

            db.execute("""
                UPDATE downloads
                SET status = 'queued',
                    error = ?,
                    retry_count = ?,
                    total_retries = ?,
                    next_retry_at = ?
                WHERE id = ?
            """, (
                reason,
                next_consecutive,
                next_total,
                next_retry_at,
                job_id,
            ))

            return ("retrying", next_consecutive, next_total, delay)

    if cancelled:
        cleanup_download_dir(
            job_id,
            remove_partial=True,
            remove_target=True,
        )
        return ("cancelled", 0, 0, 0.0)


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
                   retry_count,
                   total_retries,
                   next_retry_at,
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

        import_bytes = None
        import_progress = None

        if job["import_status"] == "imported":
            import_progress = 100.0
        elif (
            job["import_status"] == "importing"
            and job["destination"]
            and job["size"] > 0
        ):
            staging = staging_path_for(
                DOWNLOAD_DIR.parent / job["destination"],
                job["id"],
            )
            try:
                staged_size = staging.stat().st_size
                import_bytes = min(staged_size, job["size"])
                import_progress = round(
                    min(100.0, staged_size / job["size"] * 100), 1
                )
            except OSError:
                pass

        job["import_bytes"] = import_bytes
        job["import_progress"] = import_progress

        results.append(job)

    return results


def import_worker():
    print("Import worker started", flush=True)

    while not STOP_EVENT.is_set():
        process_import(database, DOWNLOAD_DIR)
        STOP_EVENT.wait(2)


def claim_next_job():
    now = time.time()

    with database() as db:
        db.execute("BEGIN IMMEDIATE")

        if _is_queue_paused(db):
            return None

        row = db.execute("""
            SELECT *
            FROM downloads
            WHERE status = 'queued'
              AND (next_retry_at IS NULL OR next_retry_at <= ?)
            ORDER BY created_at ASC
            LIMIT 1
        """, (now,)).fetchone()

        if row and not storage_mounted():
            return None

        if row:
            running_rows = db.execute(
                "SELECT id, filename, size "
                "FROM downloads WHERE status = 'running'"
            ).fetchall()

            reserved = sum(
                max(
                    0,
                    item["size"] - partial_file_size(
                        item["id"], item["filename"]
                    ),
                )
                for item in running_rows
            )

            remaining = max(
                0,
                row["size"] - partial_file_size(
                    row["id"], row["filename"]
                ),
            )

            free = shutil.disk_usage(DOWNLOAD_DIR).free

            if reserved and reserved + remaining > free:
                return None

            job = dict(row)

            db.execute("""
                UPDATE downloads
                SET status = 'running',
                    error = NULL,
                    next_retry_at = NULL
                WHERE id = ?
            """, (job["id"],))

            return job

    return None


def process_job(job):
    bytes_before = partial_file_size(
        job["id"], job["filename"]
    )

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

            return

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
        reason = classify_error_reason(error)
        provider = job.get("provider", "fastshare")
        source_id = job.get("source_id", "")
        filename = job.get("filename", "")

        if is_retryable_error(error):
            bytes_after = partial_file_size(
                job["id"], job["filename"]
            )
            made_progress = bytes_after > bytes_before
            outcome = schedule_retry(
                job["id"],
                reason,
                made_progress=made_progress,
                retry_after=extract_retry_after(error),
            )

            if outcome and outcome[0] == "retrying":
                _, attempt, total, delay = outcome
                delta = max(0, bytes_after - bytes_before)
                print(
                    f"Retrying download: {job['id']} "
                    f"({reason}, provider={provider}, source={source_id}, "
                    f"file={filename!r}, attempt {attempt}/{MAX_DOWNLOAD_RETRIES}, "
                    f"total {total}/{MAX_TOTAL_RETRIES}, "
                    f"delay {delay:.0f}s, progress +{delta} B)",
                    flush=True,
                )
            elif outcome and outcome[0] == "failed":
                print(
                    f"Download failed after retries: {job['id']} "
                    f"({reason}, provider={provider}, source={source_id}, "
                    f"file={filename!r}, exc={type(error).__name__})",
                    flush=True,
                )
            return

        finish_transfer(
            job["id"],
            "failed",
            reason,
        )

        print(
            f"Download failed: {job['id']} "
            f"({reason}, provider={provider}, source={source_id}, "
            f"file={filename!r}, exc={type(error).__name__}: {error})",
            flush=True,
        )


def worker():
    print("Download worker started", flush=True)

    while not STOP_EVENT.is_set():
        job = claim_next_job()

        if not job:
            STOP_EVENT.wait(2)
            continue

        process_job(job)

    print("Download worker stopped", flush=True)
