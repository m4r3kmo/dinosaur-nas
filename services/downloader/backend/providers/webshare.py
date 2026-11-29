import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .base import SearchResult


API_URL = "https://webshare.cz/api/"
TIMEOUT = 15


class WebShareProvider:

    name = "webshare"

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

        with urllib.request.urlopen(
            request,
            timeout=TIMEOUT,
        ) as response:

            root = ET.fromstring(response.read())

        if root.findtext("status") != "OK":
            raise RuntimeError("Webshare API request failed")

        return root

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
