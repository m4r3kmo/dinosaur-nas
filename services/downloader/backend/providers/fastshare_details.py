import re
import urllib.request

from urllib.parse import quote

from fastshare import NoRedirect
from .fastshare_metadata import parse_fastshare_metadata


MAX_HTML_SIZE = 2 * 1024 * 1024
TIMEOUT = 15


def detail_url(file_id, filename):
    if not re.fullmatch(r"[0-9]{1,20}", file_id):
        raise ValueError("Invalid FastShare ID")

    if (
        not filename
        or len(filename) > 512
        or filename in (".", "..")
        or "/" in filename
        or "\\" in filename
        or any(ord(c) < 32 or ord(c) == 127 for c in filename)
    ):
        raise ValueError("Invalid filename")

    return (
        f"https://fastshare.cloud/{file_id}/"
        + quote(filename.lower(), safe="")
    )


def fetch_fastshare_metadata(file_id, filename):
    url = detail_url(file_id, filename)

    opener = urllib.request.build_opener(NoRedirect())

    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/html",
            "User-Agent": "DinoCinema/0.8.2",
        },
    )

    with opener.open(request, timeout=TIMEOUT) as response:
        if response.headers.get_content_type() != "text/html":
            return {}

        raw = response.read(MAX_HTML_SIZE + 1)

        if len(raw) > MAX_HTML_SIZE:
            return {}

        html = raw.decode(
            response.headers.get_content_charset() or "utf-8",
            errors="replace",
        )

    return parse_fastshare_metadata(html)
