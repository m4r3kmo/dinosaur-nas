import errno
import os
import re
import shutil
import unicodedata
from storage_config import storage_mounted

from pathlib import Path

from jellyfin import refresh_library


VIDEO_EXTENSIONS = {
    ".mkv", ".mp4", ".avi", ".mov",
    ".m4v", ".webm", ".ts", ".m2ts",
    ".mpg", ".mpeg", ".wmv",
}


def sanitize_title(title):
    if not isinstance(title, str):
        raise ValueError("Media title required")

    title = title.strip()

    if (
        not title
        or title in (".", "..")
        or "/" in title
        or "\\" in title
        or re.search(r"[\x00-\x1f]", title)
    ):
        raise ValueError("Invalid media title")

    # Remove filesystem-unsafe punctuation that cannot be stored portably.
    title = re.sub(r'[<>"?*]+', "", title)
    title = title.strip().rstrip(".").strip()
    # Strip leading/trailing colons or pipes; turn inner ones into " - ".
    title = re.sub(r"^\s*[:|]+\s*", "", title)
    title = re.sub(r"\s*[:|]+\s*$", "", title)
    title = re.sub(r"\s*(?:-\s*)*[:|]+\s*(?:-\s*)*", " - ", title)
    # Collapse whitespace and remove trailing dots (invalid on Windows/SMB).
    title = re.sub(r"\s+", " ", title).strip().rstrip(".").strip()

    return title


def validate_title(title):
    if not isinstance(title, str):
        raise ValueError("Media title required")

    title = title.strip()

    if (
        not title
        or title in (".", "..")
        or title.endswith(".")
        or len(title.encode("utf-8")) > 180
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', title)
    ):
        raise ValueError("Invalid media title")

    return title


SERIES_TRAILING_TAG = re.compile(
    r"(?:[\s._-]+"
    r"(?:"
    r"[\(\[]\s*(?:(?:CZ|SK|EN|CZE|SVK|ENG)(?:[\s._-]*(?:CZ|SK|EN|CZE|SVK|ENG))*"
    r"(?:[\s._-]*(?:dab(?:ing)?|tit(?:ulky)?|sub(?:s)?))?|"
    r"dab(?:ing)?|tit(?:ulky)?)\s*[\)\]]|"
    r"(?:CZ|SK|EN|CZE|SVK|ENG)(?:[\s._-]*(?:CZ|SK|EN|CZE|SVK|ENG))*"
    r"(?:[\s._-]*(?:dab(?:ing)?|tit(?:ulky)?|sub(?:s)?))|"
    r"(?:CZ|SK)[\s._-]+(?:EN|SK|CZ)|"
    r"CZEN|CZSK|CZdab|SKdab|CZtit|SKtit|"
    r"dabing|titulky|"
    r"4320p|2160p|1080p|720p|480p|4K|UHD"
    r"))\s*$",
    flags=re.IGNORECASE,
)


def strip_series_tags(title):
    current = title
    while True:
        updated = SERIES_TRAILING_TAG.sub("", current).rstrip(" ._-")
        if not updated or updated == current:
            break
        current = updated
    return current


def normalize_series_title(title):
    title = sanitize_title(title)

    match = re.search(
        r"(?<![A-Za-z0-9])S\d{1,3}[\s._-]*E\d{1,3}(?!\d)",
        title,
        flags=re.IGNORECASE,
    )

    if match:
        title = title[:match.start()].rstrip(" ._-")

        if "." in title and not re.search(r"\s", title):
            title = title.replace(".", " ")

        title = re.sub(r"\s+", " ", title).strip()

    title = strip_series_tags(title)
    title = re.sub(r"\s+", " ", title).strip()

    return validate_title(title)


def normalize_movie_title(title):
    title = sanitize_title(title)

    release = re.search(
        r"[ ._-]+(?:4320p|2160p|1080p|720p|480p|"
        r"UHD|Blu[ ._-]?Ray|WEB[ ._-]?(?:DL|Rip)|"
        r"HEVC|[hx][ ._-]?26[45])(?=$|[\s._()-])",
        title,
        flags=re.IGNORECASE,
    )

    if release:
        title = title[:release.start()].rstrip(" ._-")

        if "." in title and not re.search(r"\s", title):
            title = title.replace(".", " ")

    title = re.sub(
        r"(\((?:19|20)\d{2}\))\s*"
        r"\((?:CZ[- ._]?EN|CZ[- ._]?SK|CZ|EN|SK|"
        r"CZE|ENG|SVK)\)$",
        r"\1",
        title,
        flags=re.IGNORECASE,
    )

    return validate_title(title)


def series_key(title):
    match = re.search(r"\s*\(((?:19|20)\d{2})\)$", title)
    year = match.group(1) if match else None

    if match:
        title = title[:match.start()]

    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", title)
        if not unicodedata.combining(ch)
    )
    key = re.sub(r"[ ._:-]+", " ", folded.lower()).strip()

    return key, year


def resolve_series_title(title, series_root):
    if series_root is None:
        return title

    root = Path(series_root)

    if not root.is_dir():
        return title

    names = [
        entry.name
        for entry in root.iterdir()
        if entry.is_dir()
        and not entry.is_symlink()
        and not entry.name.startswith(".")
    ]

    if title in names:
        return title

    key, year = series_key(title)
    matches = []

    for name in names:
        existing_key, existing_year = series_key(name)

        if key != existing_key:
            continue

        if year and existing_year and year != existing_year:
            continue

        matches.append(name)

    if len(matches) > 1:
        raise ValueError(
            "Multiple matching TV shows. Select an existing series."
        )

    return matches[0] if matches else title


def build_destination(
    filename,
    library="downloads",
    title=None,
    season=None,
    episode=None,
    series_root=None,
):
    if library == "downloads":
        return None

    extension = Path(filename).suffix.lower()

    if extension not in VIDEO_EXTENSIONS:
        raise ValueError("Unsupported video extension")

    title = sanitize_title(title)

    if library == "movies":
        title = normalize_movie_title(title)
        return str(
            Path("movies") / title / f"{title}{extension}"
        )

    if library == "series":
        title = normalize_series_title(title)
        title = validate_title(
            resolve_series_title(title, series_root)
        )

        if (
            season is None
            or episode is None
            or not 0 <= season <= 999
            or not 1 <= episode <= 999
        ):
            raise ValueError("Invalid season or episode")

        return str(
            Path("series")
            / title
            / f"Season {season:02d}"
            / f"{title} S{season:02d}E{episode:02d}{extension}"
        )

    raise ValueError("Unknown library")


def migrate(db):
    columns = {
        row["name"]
        for row in db.execute(
            "PRAGMA table_info(downloads)"
        )
    }

    migrations = {
        "destination": "TEXT",
        "import_status": "TEXT DEFAULT 'not_requested'",
        "import_error": "TEXT",
    }

    for name, definition in migrations.items():
        if name not in columns:
            db.execute(
                f"ALTER TABLE downloads "
                f"ADD COLUMN {name} {definition}"
            )


def set_import_status(
    database, job_id, status, error=None
):
    with database() as db:
        db.execute("""
            UPDATE downloads
            SET import_status = ?, import_error = ?
            WHERE id = ?
        """, (status, error, job_id))


def staging_path_for(destination, job_id):
    destination = Path(destination)
    return destination.with_name(
        f".{destination.name}.import.{str(job_id)[:8]}.tmp"
    )


def _try_publish_same_disk_dir(
    source, destination, media_root, relative, job_id
):
    """Create missing destination folder(s) on the same disk as source.

    On pooled filesystems like mergerfs with epmfs, calling mkdir() on a new
    movie/series folder can land on a different physical disk than source,
    forcing an EXDEV cross-disk copy. Staging inside source.parent (which
    exists only on source's disk), hardlinking source inside it, and renaming
    the staged folder into movies/ or series/ keeps the directory and media
    file on the exact same physical disk in O(1) time without copying bytes.
    """
    library_root = media_root / relative.parts[0]
    dir_parts = relative.parts[1:-1]

    if not dir_parts:
        return False

    current = library_root
    target_dir = None
    inner_parts = None

    for idx, part in enumerate(dir_parts):
        candidate = current / part
        if not candidate.exists() and not candidate.is_symlink():
            target_dir = candidate
            inner_parts = (*dir_parts[idx + 1:], relative.name)
            break
        current = candidate

    if target_dir is None:
        return False

    if not target_dir.parent.exists():
        target_dir.parent.mkdir(parents=True, exist_ok=True)

    stage_root = source.parent / f".stage-{str(job_id)[:8]}"
    staged_file = stage_root.joinpath(*inner_parts)

    try:
        if stage_root.exists():
            shutil.rmtree(stage_root, ignore_errors=True)

        stage_root.mkdir(mode=0o755)
        staged_file.parent.mkdir(parents=True, exist_ok=True)
        os.link(source, staged_file)
        try:
            os.chmod(staged_file, 0o644)
        except OSError:
            pass

        if target_dir.exists() or target_dir.is_symlink():
            return False

        os.rename(stage_root, target_dir)
        return destination.is_file()
    except OSError:
        return False
    finally:
        if stage_root.exists():
            shutil.rmtree(stage_root, ignore_errors=True)


def _publish_file(source, destination, expected_size, job_id):
    """Publish source to destination without overwriting existing media.

    Uses an instant hardlink when source and destination share the same
    underlying filesystem. On pooled filesystems such as mergerfs, linking
    across physical disks raises EXDEV; in that case stream-copy to a hidden
    staging file in destination.parent, verify byte size, and link atomically.
    """
    try:
        os.link(source, destination)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise

    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Destination already exists")

    staging = staging_path_for(destination, job_id)
    print(
        f"Cross-device import copy started: {job_id} "
        f"({expected_size} B -> {destination.name})",
        flush=True,
    )

    try:
        shutil.copyfile(source, staging)
        if staging.stat().st_size != expected_size:
            raise RuntimeError("Cross-device copy size mismatch")
        try:
            os.chmod(staging, 0o644)
        except OSError:
            pass
        os.link(staging, destination)
    finally:
        try:
            staging.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass


def process_import(database, download_dir):

    with database() as db:
        row = db.execute("""
            SELECT *
            FROM downloads
            WHERE status = 'completed'
              AND import_status IN (
                  'pending', 'scan_pending'
              )
            ORDER BY created_at ASC
            LIMIT 1
        """).fetchone()

    if not row:
        return

    job = dict(row)

    try:
        if not storage_mounted():
            raise RuntimeError("NAS storage unavailable")

        media_root = download_dir.parent.resolve()

        source = (
            download_dir
            / job["id"]
            / job["filename"]
        )

        relative = Path(job["destination"])

        if (
            relative.is_absolute()
            or ".." in relative.parts
            or relative.parts[0] not in ("movies", "series")
        ):
            raise RuntimeError("Invalid destination")

        destination = media_root / relative

        if not destination.resolve().is_relative_to(
            media_root
        ):
            raise RuntimeError("Unsafe destination")

        if job["import_status"] == "pending":

            if source.is_symlink() or not source.is_file():
                raise RuntimeError("Source file unavailable")

            if source.stat().st_size != job["size"]:
                raise RuntimeError("Source size mismatch")

            if destination.exists() or destination.is_symlink():
                raise FileExistsError(
                    "Destination already exists"
                )

            set_import_status(
                database,
                job["id"],
                "importing",
            )

            published_same_disk = _try_publish_same_disk_dir(
                source,
                destination,
                media_root,
                relative,
                job["id"],
            )

            if not published_same_disk:
                destination.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                if destination.exists() or destination.is_symlink():
                    raise FileExistsError(
                        "Destination already exists"
                    )

                # Publish without overwriting existing media (handles EXDEV on mergerfs).
                _publish_file(source, destination, job["size"], job["id"])
                try:
                    os.chmod(destination, 0o644)
                except OSError:
                    pass

            set_import_status(
                database,
                job["id"],
                "scan_pending",
            )

            # Remove original download and empty job folder after publication.
            try:
                source.unlink()
                try:
                    source.parent.rmdir()
                except OSError:
                    pass
            except OSError:
                print(
                    "Import cleanup required:",
                    job["id"],
                )

            print(
                "Media imported (same-disk dir):"
                if published_same_disk
                else "Media imported:",
                job["id"],
                flush=True,
            )

    except Exception as error:
        print(
            f"Media import failed: {job['id']} "
            f"({type(error).__name__}: {error})",
            flush=True,
        )
        if isinstance(error, FileExistsError):
            detail = "FileExistsError"
        elif isinstance(error, OSError) and getattr(error, "strerror", None):
            detail = f"{type(error).__name__}: {error.strerror}"
        elif isinstance(error, RuntimeError) and str(error):
            detail = str(error)
        else:
            detail = type(error).__name__

        set_import_status(
            database,
            job["id"],
            "failed",
            detail,
        )

        return

    try:
        refresh_library()

        set_import_status(
            database,
            job["id"],
            "imported",
        )

        print("Jellyfin refresh requested:", job["id"])

    except Exception as error:
        print(
            f"Jellyfin refresh failed: {job['id']} "
            f"({type(error).__name__}: {error})",
            flush=True,
        )

        set_import_status(
            database,
            job["id"],
            "scan_failed",
            type(error).__name__,
        )