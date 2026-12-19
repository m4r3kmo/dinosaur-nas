import json
import os
import time
from email.utils import parsedate_to_datetime

from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMAGE_URL = "https://image.tmdb.org/t/p"


class TMDBError(RuntimeError):
    pass


class TMDBClient:

    def __init__(self, *, max_attempts=1):
        self.max_attempts = max(1, min(int(max_attempts), 3))

        self.token = os.getenv(
            "TMDB_ACCESS_TOKEN", ""
        ).strip()

        if not self.token:
            raise TMDBError(
                "TMDB_ACCESS_TOKEN is not configured"
            )

    def get(self, path: str, **params) -> dict:

        url = f"{TMDB_BASE_URL}/{path.lstrip('/')}"

        if params:
            url += "?" + urlencode(params)

        request = Request(
            url,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json",
                "User-Agent": "DinosaurDiscover/0.6.0",
            },
        )

        for attempt in range(1, self.max_attempts + 1):
            delay = 2 ** attempt

            try:
                with urlopen(request, timeout=15) as response:
                    return json.load(response)

            except HTTPError as exc:
                error = TMDBError(
                    f"TMDB HTTP error: {exc.code}"
                )

                retryable = exc.code in (
                    429, 500, 502, 503, 504
                )

                if not retryable or attempt == self.max_attempts:
                    raise error from None

                retry_after = exc.headers.get("Retry-After") if exc.headers else None

                if retry_after:
                    try:
                        delay = max(delay, float(retry_after))
                    except ValueError:
                        try:
                            delay = max(
                                delay,
                                parsedate_to_datetime(
                                    retry_after
                                ).timestamp() - time.time()
                            )
                        except (ValueError, TypeError, OverflowError):
                            pass

                if delay > 30:
                    raise error from None

            except (URLError, TimeoutError):
                error = TMDBError("TMDB connection failed")

                if attempt == self.max_attempts:
                    raise error from None

            print(json.dumps({
                "component": "tmdb",
                "status": "retrying",
                "attempt": attempt,
                "max_attempts": self.max_attempts,
                "delay_seconds": delay,
                "reason": str(error),
            }), flush=True)

            time.sleep(delay)

        raise TMDBError("TMDB request failed")


    def providers(self, media_type: str, region="SK"):

        if media_type not in ("movie", "tv"):
            raise ValueError("Invalid media type")

        return self.get(
            f"watch/providers/{media_type}",
            watch_region=region,
            language="en-US",
        ).get("results", [])

    def discover(self, media_type: str, **filters):

        if media_type not in ("movie", "tv"):
            raise ValueError("Invalid media type")

        params = {
            "language": "en-US",
            "watch_region": "SK",
            "include_adult": "false",
            "with_watch_monetization_types": "flatrate",
            **filters,
        }

        return self.get(
            f"discover/{media_type}",
            **params,
        )

    def details(self, media_type: str, tmdb_id: int):

        if media_type not in ("movie", "tv"):
            raise ValueError("Invalid media type")

        return self.get(
            f"{media_type}/{int(tmdb_id)}",
            language="en-US",
            append_to_response=(
                "external_ids,watch/providers,videos,"
                "recommendations,credits,translations"
            ),
        )

    def collection(self, collection_id: int):
        cid = int(collection_id)
        if cid < 1:
            raise ValueError("Invalid collection ID")

        return self.get(
            f"collection/{cid}",
            language="en-US",
        )

    def person(self, person_id: int):
        pid = int(person_id)
        if pid < 1:
            raise ValueError("Invalid person ID")

        return self.get(
            f"person/{pid}",
            language="en-US",
            append_to_response="combined_credits",
        )

    @staticmethod
    def poster_url(path, size="w342"):

        if not path:
            return None

        return f"{TMDB_IMAGE_URL}/{size}{path}"

    @staticmethod
    def profile_url(path, size="w185"):

        if not path:
            return None

        return f"{TMDB_IMAGE_URL}/{size}{path}"
