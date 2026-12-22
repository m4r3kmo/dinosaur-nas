from contextlib import ExitStack
import os
import re
import shutil
import time
import urllib.parse
import urllib.request
import urllib.error

from pathlib import Path
from getpass import getpass

from fastshare import FastShareClient, NoRedirect


DOWNLOAD_DIR = Path("/mnt/storage/media/downloads")
CHUNK_SIZE = 1024 * 1024
FASTSHARE_DOWNLOAD_HOST_RE = re.compile(
    r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+fastshare\.cloud$",
    flags=re.IGNORECASE,
)


class DownloadPaused(Exception):
    pass


class ResumeNotSupported(Exception):
    pass


def _find_crash_zero_tail_end(partial, offset, max_scan=64 * 1024 * 1024):
    if offset <= 65536:
        return None

    scan_limit = max(0, offset - max_scan)
    pos = offset
    last_nonzero = None

    with partial.open("rb") as handle:
        while pos > scan_limit:
            chunk_len = min(CHUNK_SIZE, pos - scan_limit)
            pos -= chunk_len
            handle.seek(pos)
            data = handle.read(chunk_len)
            trimmed = data.rstrip(b"\x00")
            if trimmed:
                last_nonzero = pos + len(trimmed)
                break

    if last_nonzero is None:
        return None

    safe_end = (last_nonzero // 4096) * 4096
    if safe_end < 65536 or safe_end >= offset:
        return None

    return safe_end


def download_file(
    client, item, destination,
    should_pause=None,
    allow_resume=False,
):
    def check_pause():
        if should_pause and should_pause():
            raise DownloadPaused()

    check_pause()

    if not client.token:
        raise RuntimeError("Authentication required")

    filename = item["filename"]
    expected_size = int(item["data"]["value"])
    provider = item.get("provider", "fastshare")

    if (
        filename in ("", ".", "..")
        or "/" in filename
        or "\\" in filename
        or "\x00" in filename
    ):
        raise RuntimeError("Invalid filename")

    if provider == "fastshare":
        url = item["download_url"]

        parsed = urllib.parse.urlsplit(url)
        hostname = parsed.hostname or ""

        if (
            parsed.scheme != "https"
            or not FASTSHARE_DOWNLOAD_HOST_RE.fullmatch(hostname)
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 443)
            or parsed.path != "/download.php"
        ):
            print(
                f"Rejected FastShare download host: {hostname}",
                flush=True,
            )
            raise RuntimeError("Unexpected download URL")

        if any(c in client.token for c in ';\r\n \t,"\\'):
            raise RuntimeError("Invalid authentication token")

    elif provider != "webshare":
        raise RuntimeError("Unsupported provider")

    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)

    target = destination / filename
    partial = destination / f"{filename}.part"

    if target.is_symlink() or partial.is_symlink():
        raise RuntimeError("Unexpected symbolic link")

    if target.exists():
        raise RuntimeError("File already exists")

    partial_exists = partial.exists()

    if partial_exists and not allow_resume:
        raise RuntimeError("File already exists")

    if partial_exists and not partial.is_file():
        raise RuntimeError("Invalid partial file")

    offset = partial.stat().st_size if partial_exists else 0

    if offset > expected_size:
        raise RuntimeError("File exceeds expected size")

    if shutil.disk_usage(destination).free < expected_size - offset:
        raise RuntimeError("Not enough free disk space")

    if provider == "fastshare":
        opener = client.opener
    else:
        url = client.file_link(item["id"])
        opener = urllib.request.build_opener(
            NoRedirect()
        )

    def open_stream(req_range_start, req_offset):
        if provider == "fastshare":
            req = urllib.request.Request(
                url,
                headers={
                    "Cookie": f"FASTSHARE={client.token}",
                    "Accept-Encoding": "identity",
                },
            )
        else:
            req = urllib.request.Request(
                url,
                headers={
                    "Accept-Encoding": "identity",
                },
            )

        if req_offset:
            req.add_header(
                "Range",
                f"bytes={req_range_start}-",
            )

        check_pause()

        try:
            resp = opener.open(req, timeout=60)
        except urllib.error.HTTPError as error:
            if req_offset and error.code in (400, 405, 416, 501):
                error.close()
                raise ResumeNotSupported(
                    "Provider rejected resume; partial file preserved"
                ) from None
            raise

        try:
            check_pause()

            if req_offset:
                if resp.status != 206:
                    raise ResumeNotSupported(
                        "Provider does not support resume; partial file preserved"
                    )

                match = re.fullmatch(
                    r"bytes ([0-9]+)-([0-9]+)/([0-9]+)",
                    resp.headers.get("Content-Range", ""),
                )

                if not match or tuple(map(int, match.groups())) != (
                    req_range_start,
                    expected_size - 1,
                    expected_size,
                ):
                    raise ResumeNotSupported(
                        "Invalid Content-Range; partial file preserved"
                    )

            elif resp.status != 200:
                print(
                    f"Download HTTP status mismatch ({provider}, {filename}): "
                    f"status={resp.status}",
                    flush=True,
                )
                raise RuntimeError("Unexpected HTTP status")

            content_type = resp.headers.get(
                "Content-Type", ""
            )

            if content_type.lower().startswith(
                ("text/", "application/json")
            ):
                print(
                    f"Download unexpected content type ({provider}, {filename}): "
                    f"content_type={content_type}",
                    flush=True,
                )
                raise RuntimeError("Unexpected response type")

            encoding = resp.headers.get(
                "Content-Encoding", "identity"
            ).lower()

            if encoding not in ("", "identity"):
                print(
                    f"Download unexpected content encoding ({provider}, {filename}): "
                    f"encoding={encoding}",
                    flush=True,
                )
                raise RuntimeError("Unexpected response type")

            content_length = resp.headers.get(
                "Content-Length"
            )

            response_size = expected_size - req_range_start

            if content_length and int(content_length) != response_size:
                print(
                    f"Download size mismatch ({provider}, {filename}): "
                    f"expected={response_size} B actual={content_length} B",
                    flush=True,
                )
                raise RuntimeError("Unexpected file size")

            return resp
        except BaseException:
            if hasattr(resp, "close"):
                resp.close()
            raise

    # Validate overlapping bytes before appending.
    overlap = min(offset, 65536)
    range_start = offset - overlap

    downloaded = offset
    started = time.monotonic()
    last_update = started

    with ExitStack() as stack:
        response = stack.enter_context(open_stream(range_start, offset))

        if overlap:
            with partial.open("rb") as previous:
                previous.seek(range_start)
                expected_bytes = previous.read(overlap)

            actual_bytes = response.read(overlap)

            if len(actual_bytes) < overlap:
                raise RuntimeError("Incomplete download")

            if actual_bytes != expected_bytes:
                safe_end = (
                    _find_crash_zero_tail_end(partial, offset)
                    if expected_bytes == b"\x00" * overlap
                    else None
                )
                if safe_end is None:
                    raise ResumeNotSupported(
                        "Remote file differs; partial file preserved"
                    )

                stack.close()
                recovery_overlap = min(safe_end, 65536)
                recovery_start = safe_end - recovery_overlap
                response = stack.enter_context(
                    open_stream(recovery_start, safe_end)
                )

                with partial.open("rb") as previous:
                    previous.seek(recovery_start)
                    expected_bytes = previous.read(recovery_overlap)

                actual_bytes = response.read(recovery_overlap)

                if len(actual_bytes) < recovery_overlap:
                    raise RuntimeError("Incomplete download")

                if actual_bytes != expected_bytes:
                    raise ResumeNotSupported(
                        "Remote file differs; partial file preserved"
                    )

                tfd = os.open(partial, os.O_WRONLY | os.O_NOFOLLOW)
                try:
                    os.ftruncate(tfd, safe_end)
                    os.fsync(tfd)
                finally:
                    os.close(tfd)

                print(
                    f"Recovered {offset - safe_end} zero-filled tail bytes "
                    f"before resuming",
                    flush=True,
                )
                offset = safe_end
                downloaded = safe_end

        check_pause()

        flags = os.O_WRONLY | os.O_NOFOLLOW

        if partial_exists:
            flags |= os.O_APPEND
        else:
            flags |= os.O_CREAT | os.O_EXCL

        fd = os.open(partial, flags, 0o600)

        with os.fdopen(fd, "ab") as output:

            if os.fstat(output.fileno()).st_size != offset:
                raise RuntimeError("Partial file size changed")

            try:
                while True:

                    check_pause()

                    chunk = response.read(CHUNK_SIZE)

                    check_pause()

                    if not chunk:
                        break

                    if downloaded + len(chunk) > expected_size:
                        raise RuntimeError(
                            "File exceeds expected size"
                        )

                    output.write(chunk)
                    downloaded += len(chunk)

                    now = time.monotonic()

                    if now - last_update >= 2:
                        speed = (
                            downloaded - offset
                        ) / max(now - started, 0.001)

                        percent = downloaded / expected_size * 100

                        print(
                            f"{percent:.2f}% | "
                            f"{speed / 1024**2:.2f} MiB/s",
                            flush=True,
                        )

                        last_update = now

            finally:
                output.flush()
                os.fsync(output.fileno())

    check_pause()

    if downloaded != expected_size:
        raise RuntimeError("Incomplete download")

    # Publish without overwriting existing files.
    os.link(partial, target)
    partial.unlink()

    print("Download completed successfully", flush=True)

    return target


if __name__ == "__main__":

    client = FastShareClient()

    try:
        username = input("FastShare username: ")
        password = getpass("FastShare password: ")

        client.login(username, password)
        del password

        results = client.search("Big Buck Bunny")

        item = next(
            (
                entry for entry in results
                if entry.get("id") == "8066239"
            ),
            None,
        )

        if not item:
            raise RuntimeError("Test file not found")

        download_file(client, item, DOWNLOAD_DIR)

    except KeyboardInterrupt:
        print("\nDownload interrupted")
        raise SystemExit(1)

    except Exception as error:
        print(f"\nDownload failed: {type(error).__name__}")
        raise SystemExit(1)
