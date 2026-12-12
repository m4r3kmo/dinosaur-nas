from datetime import date, datetime
import json
import re
import urllib.parse
import urllib.request
import urllib.error
from zoneinfo import ZoneInfo

from getpass import getpass


API_URL = "https://fastshare.cz/api/api_kodi.php"
SUBSCRIPTION_URL = "https://fastshare.cz/moje-predplatne"
LOCAL_TZ = ZoneInfo("Europe/Bratislava")

SUBSCRIPTION_DATE_RE = re.compile(
    r"(?P<label>"
    r"Dal[šs][ií]\s+platba|"
    r"Platn[eéáa]\s+do|Platnost\s+do|Aktivn[ií]\s+do|"
    r"Vypr[šs][ií]|Kon[čc][ií]|"
    r"Next\s+payment|Valid\s+until|Expires?"
    r")\s*:?\s*"
    r"(?:(?P<d>\d{1,2})\.\s*(?P<m>\d{1,2})\.\s*(?P<y>20\d{2})"
    r"|(?P<iy>20\d{2})-(?P<im>\d{2})-(?P<id>\d{2}))",
    flags=re.IGNORECASE,
)


def parse_subscription_expiry(html, today=None):
    if not isinstance(html, str) or not html:
        return None, None, False

    plain = re.sub(r"<[^>]+>", " ", html)
    plain = re.sub(r"\s+", " ", plain)
    match = SUBSCRIPTION_DATE_RE.search(plain)
    if not match:
        return None, None, False

    try:
        if match.group("y"):
            expiry = date(
                int(match.group("y")),
                int(match.group("m")),
                int(match.group("d")),
            )
        else:
            expiry = date(
                int(match.group("iy")),
                int(match.group("im")),
                int(match.group("id")),
            )
    except ValueError:
        return None, None, False

    ref_today = today or datetime.now(LOCAL_TZ).date()
    days = max(0, (expiry - ref_today).days)
    label = (match.group("label") or "").lower()
    auto_renew = ("platba" in label) or ("payment" in label)

    return expiry.isoformat(), days, auto_renew


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class FastShareClient:

    def __init__(self):
        self.token = None
        self.opener = urllib.request.build_opener(NoRedirect())
        self._login_info = None

    def request(self, **params):
        query = urllib.parse.urlencode(params)

        request = urllib.request.Request(
            f"{API_URL}?{query}",
            headers={"Accept": "application/json"},
        )

        with self.opener.open(request, timeout=30) as response:
            return json.load(response)

    def login(self, username, password):
        result = self.request(
            process="login",
            login=username,
            password=password,
        )

        user = result.get("user", {})
        self.token = user.get("hash")

        if not self.token:
            raise RuntimeError("FastShare authentication failed")

        info = {
            "authenticated": True,
            "unlimited": bool(user.get("unlimited")),
            "credit": user.get("data", {}).get("value"),
        }
        self._login_info = info
        return info

    def account_status(self):
        if not self.token:
            raise RuntimeError("Authentication required")

        info = self._login_info or {}
        unlimited = bool(info.get("unlimited"))
        raw_credit = info.get("credit")
        try:
            credit_mb = max(0, int(float(raw_credit))) if raw_credit not in (None, "") else 0
        except (TypeError, ValueError):
            credit_mb = 0

        vip_until = None
        vip_days = None if unlimited else 0
        auto_renew = False

        if unlimited and not any(c in self.token for c in ';\r\n \t,"\\'):
            try:
                req = urllib.request.Request(
                    SUBSCRIPTION_URL,
                    headers={
                        "Cookie": f"FASTSHARE={self.token}",
                        "User-Agent": "DinoCinema/0.8.5",
                    },
                )
                with self.opener.open(req, timeout=10) as response:
                    html = response.read(262144).decode("utf-8", errors="replace")
                vip_until, vip_days, auto_renew = parse_subscription_expiry(html)
            except Exception:
                pass

        return {
            "vip": unlimited,
            "vip_days": vip_days,
            "vip_until": vip_until,
            "auto_renew": auto_renew,
            "credit_mb": credit_mb,
        }

    def search(self, term, pagination=20):
        result = self.request(
            process="search",
            pagination=pagination,
            term=term,
            adult=0,
        )

        return result.get("search", {}).get("file", [])

    def probe_download(self, url):
        if not self.token:
            raise RuntimeError("Authentication required")

        parsed = urllib.parse.urlsplit(url)

        if (
            parsed.scheme != "https"
            or not re.fullmatch(
                r"(?:data[0-9]*|s[0-9]+)\.fastshare\.cloud",
                parsed.hostname or "",
            )
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 443)
            or parsed.path != "/download.php"
        ):
            raise RuntimeError("Unexpected download URL")

        if any(c in self.token for c in ';\r\n \t,"\\'):
            raise RuntimeError("Unexpected token format")

        request = urllib.request.Request(
            url,
            headers={
                "Cookie": f"FASTSHARE={self.token}",
                "Range": "bytes=0-65535",
            },
        )

        with self.opener.open(request, timeout=30) as response:
            sample = response.read(65536)

            return {
                "status": response.status,
                "content_type": response.headers.get("Content-Type"),
                "content_length": response.headers.get("Content-Length"),
                "content_range": response.headers.get("Content-Range"),
                "bytes_received": len(sample),
            }


if __name__ == "__main__":
    client = FastShareClient()

    try:
        username = input("FastShare username: ")
        password = getpass("FastShare password: ")

        print("\nAuthenticating...")
        account = client.login(username, password)
        del password

        print(json.dumps(account, indent=2))

        print("\nSearching for Big Buck Bunny...")
        results = client.search("Big Buck Bunny")

        for item in results:
            print(
                item.get("filename"),
                item.get("resolution"),
                item.get("data", {}).get("value"),
            )

        movie = next(
            (
                item for item in results
                if item.get("id") == "8066239"
            ),
            None,
        )

        if movie:
            print("\nTesting authenticated download...")
            result = client.probe_download(movie["download_url"])
            print(json.dumps(result, indent=2))

    except urllib.error.HTTPError as error:
        print(f"HTTP error: {error.code}")

    except Exception as error:
        print(f"Operation failed: {type(error).__name__}")