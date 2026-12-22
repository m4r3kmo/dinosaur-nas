import hashlib
import re
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .base import SearchResult


API_URL = "https://webshare.cz/api/"
TIMEOUT = 15
MAX_XML_SIZE = 2 * 1024 * 1024
DOWNLOAD_HOST_RE = re.compile(
    r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"(?:wsfiles|webshare)\.cz$",
    flags=re.IGNORECASE,
)

WEBSHARE_ERROR_MESSAGES = {
    "FILE_LINK_FATAL_1": "Webshare: File not found or removed",
    "FILE_LINK_FATAL_2": "Webshare: File is password protected",
    "FILE_LINK_FATAL_3": "Webshare: VIP required or download limit reached",
    "FILE_LINK_FATAL_4": "Webshare: File temporarily unavailable",
    "FILE_LINK_FATAL_5": "Webshare: Too many concurrent downloads",
    "LOGIN_FATAL_1": "Webshare authentication failed",
    "LOGIN_FATAL_2": "Webshare authentication failed",
    "SALT_FATAL_1": "Webshare authentication failed",
}

WEBSHARE_RETRYABLE_CODES = frozenset({
    "FILE_LINK_FATAL_4",
    "FILE_LINK_FATAL_5",
})


class WebshareAPIError(RuntimeError):

    def __init__(self, endpoint, code="", api_message=""):
        self.endpoint = str(endpoint or "").strip()
        self.code = str(code or "").strip()
        self.api_message = str(api_message or "").strip()
        self.retryable = (
            self.code in WEBSHARE_RETRYABLE_CODES
            or "temporarily unavailable" in self.api_message.lower()
            or "try again" in self.api_message.lower()
        )
        self.user_message = self._build_user_message()
        super().__init__(self.user_message)

    def _build_user_message(self):
        if self.code in WEBSHARE_ERROR_MESSAGES:
            return WEBSHARE_ERROR_MESSAGES[self.code]

        cleaned = re.sub(r"\s+", " ", self.api_message).strip().rstrip(".")
        if (
            cleaned
            and len(cleaned) <= 120
            and not re.search(r"https?://|/|\\", cleaned, flags=re.I)
        ):
            return f"Webshare: {cleaned}"

        if self.code and re.fullmatch(r"[A-Z0-9_]{1,48}", self.code):
            return f"Webshare API error ({self.code})"

        return "Webshare API request failed"


def password_digest(password, salt):

    if not re.fullmatch(r"[./a-zA-Z0-9]{1,8}", salt):
        raise RuntimeError("Invalid Webshare salt")

    raw = password.encode("utf-8")

    if (
        not raw
        or len(raw) > 256
        or any(c in raw for c in (b"\x00", b"\r", b"\n"))
    ):
        raise RuntimeError("Invalid Webshare password")

    try:
        result = subprocess.run(
            [
                "openssl", "passwd",
                "-1", "-salt", salt,
                "-stdin",
            ],
            input=raw + b"\n",
            capture_output=True,
            check=True,
            timeout=5,
        )

    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(
            "Webshare password hashing failed"
        ) from None

    digest = result.stdout.strip()

    if not digest.startswith(b"$1$"):
        raise RuntimeError("Invalid password digest")

    return hashlib.sha1(digest).hexdigest()


class NoRedirect(urllib.request.HTTPRedirectHandler):

    def redirect_request(
        self, req, fp, code, msg, headers, newurl
    ):
        return None


class WebShareProvider:

    name = "webshare"

    def __init__(self):
        self.token = None

    def login(self, username, password):

        self.token = None

        if not username or not password:
            raise RuntimeError(
                "Webshare credentials missing"
            )

        salt_response = self.request(
            "salt",
            username_or_email=username,
        )

        salt = salt_response.findtext("salt") or ""

        digest = password_digest(password, salt)

        response = self.request(
            "login",
            username_or_email=username,
            password=digest,
            keep_logged_in=0,
        )

        token = response.findtext("token")

        if not token or not token.strip():
            raise RuntimeError(
                "Webshare authentication failed"
            )

        self.token = token.strip()

        return {"authenticated": True}

    def account_status(self):

        if not self.token:
            raise RuntimeError("Authentication required")

        root = self.request("user_data", wst=self.token)
        vip = root.findtext("vip") == "1"
        raw_days = (root.findtext("vip_days") or "").strip()
        vip_until = (root.findtext("vip_until") or "").strip() or None

        try:
            vip_days = (
                int(raw_days)
                if raw_days != ""
                else (0 if not vip else None)
            )
        except ValueError:
            vip_days = None

        return {
            "vip": vip,
            "vip_days": vip_days,
            "vip_until": vip_until,
        }

    def request(self, endpoint, **params):

        request = urllib.request.Request(
            API_URL + endpoint + "/",
            data=urllib.parse.urlencode(params).encode(),
            headers={
                "Accept": "text/xml",
                "Content-Type":
                    "application/x-www-form-urlencoded",
                "User-Agent": "DinoCinema/0.8.0",
            },
            method="POST",
        )

        opener = urllib.request.build_opener(NoRedirect())

        with opener.open(
            request,
            timeout=TIMEOUT,
        ) as response:

            raw = response.read(MAX_XML_SIZE + 1)

            if len(raw) > MAX_XML_SIZE:
                raise RuntimeError("Webshare response too large")

            root = ET.fromstring(raw)

        if root.findtext("status") != "OK":
            code = (root.findtext("code") or "").strip()
            message = (root.findtext("message") or "").strip()
            print(
                f"Webshare API error ({endpoint}): "
                f"code={code or '-'} message={message or '-'}",
                flush=True,
            )
            raise WebshareAPIError(endpoint, code, message)

        return root

    def file_link(self, ident):

        if not self.token:
            raise RuntimeError("Authentication required")

        if not re.fullmatch(r"[a-zA-Z0-9]{1,64}", ident):
            raise RuntimeError("Invalid Webshare file ID")

        response = self.request(
            "file_link",
            ident=ident,
            wst=self.token,
            download_type="file_download",
            force_https=1,
        )

        link = response.findtext("link") or ""
        parsed = urllib.parse.urlsplit(link)

        hostname = parsed.hostname or ""

        if (
            parsed.scheme != "https"
            or not DOWNLOAD_HOST_RE.fullmatch(hostname)
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 443)
            or parsed.fragment
        ):
            print(
                f"Rejected Webshare download host: {hostname}",
                flush=True,
            )
            raise RuntimeError("Unexpected Webshare download URL")

        return link

    def file_info(self, ident):

        if not re.fullmatch(r"[a-zA-Z0-9]{1,64}", ident):
            raise RuntimeError("Invalid Webshare file ID")

        root = self.request("file_info", ident=ident)

        def number(element, field):
            try:
                value = int(element.findtext(field) or "")
                return value if value > 0 else None
            except (TypeError, ValueError):
                return None

        def decimal(element, field):
            try:
                value = float(element.findtext(field) or "")
                return value if 0 < value <= 1000 else None
            except (TypeError, ValueError):
                return None

        if (
            root.findtext("available") == "0"
            or root.findtext("removed") == "1"
            or root.findtext("password") == "1"
        ):
            return {}

        width = number(root, "width")
        height = number(root, "height")
        length = number(root, "length")

        video = []

        for stream in root.findall("video/stream"):
            video.append({
                "codec": stream.findtext("format"),
                "width": number(stream, "width"),
                "height": number(stream, "height"),
                "bitrate": number(stream, "bitrate"),
                "fps": decimal(stream, "fps"),
            })

        audio = []

        for stream in root.findall("audio/stream"):
            audio.append({
                "codec": stream.findtext("format"),
                "channels": number(stream, "channels"),
                "bitrate": number(stream, "bitrate"),
                "language": stream.findtext("language"),
            })

        duration = None

        if length:
            hours, remaining = divmod(length, 3600)
            minutes, seconds = divmod(remaining, 60)

            duration = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

        return {
            "width": width,
            "height": height,
            "resolution": (
                f"{width}x{height}"
                if width and height else None
            ),
            "duration": duration,
            "duration_seconds": length,
            "container": root.findtext("type"),
            "codec": root.findtext("format"),
            "bitrate": number(root, "bitrate"),
            "fps": decimal(root, "fps"),
            "video": video,
            "audio": audio,
        }

    def search(self, query, limit=100):

        root = self.request(
            "search",
            what=query,
            category="video",
            limit=limit,
            offset=0,
        )

        results = []

        for item in root.findall("file"):

            ident = item.findtext("ident")
            filename = item.findtext("name")

            if not ident or not filename:
                continue

            results.append(
                SearchResult(
                    provider=self.name,
                    id=ident,
                    filename=filename,
                    size=int(item.findtext("size") or 0),
                    thumbnail=item.findtext("img"),
                    password_protected=(
                        item.findtext("password") == "1"
                    ),
                )
            )

        return results
