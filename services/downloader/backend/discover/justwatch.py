"""Live JustWatch SK per-platform trending fetcher (zero-auth GraphQL)."""

import json
import urllib.error
import urllib.request

from .cache import DiscoverCache


JUSTWATCH_URL = "https://apis.justwatch.com/graphql"
TRENDING_CACHE_TTL = 7200  # 2 hours

# Verified Slovakia (SK) JustWatch package short names mapped from TMDB provider IDs.
JUSTWATCH_PACKAGES = {
    8: "nfx",      # Netflix
    119: "prv",    # Amazon Prime Video
    337: "dnp",    # Disney+
    350: "atp",    # Apple TV
    1773: "sst",   # SkyShowtime
    1899: "mxx",   # HBO Max
}

_MEDIA_OBJECT_TYPES = {
    "movie": "MOVIE",
    "tv": "SHOW",
}

_TRENDING_QUERY = """
query GetPlatformTrending(
  $country: Country!,
  $first: Int!,
  $filter: TitleFilter
) {
  popularTitles(
    country: $country,
    first: $first,
    sortBy: TRENDING,
    filter: $filter
  ) {
    edges {
      node {
        objectType
        content(country: $country, language: "en") {
          externalIds {
            tmdbId
          }
        }
      }
    }
  }
}
"""


class JustWatchError(RuntimeError):
    pass


def fetch_platform_trending_ids(
    provider_id,
    media_type,
    *,
    region="SK",
    limit=100,
    timeout=8,
):
    """Fetch live ordered TMDB IDs currently trending on a platform in region."""
    pkg = JUSTWATCH_PACKAGES.get(int(provider_id))
    if not pkg:
        raise JustWatchError(f"Unsupported JustWatch provider: {provider_id}")

    obj_type = _MEDIA_OBJECT_TYPES.get(media_type)
    if not obj_type:
        raise JustWatchError(f"Unsupported media type: {media_type}")

    payload = {
        "operationName": "GetPlatformTrending",
        "query": _TRENDING_QUERY,
        "variables": {
            "country": region.upper(),
            "first": max(1, min(int(limit), 100)),
            "filter": {
                "packages": [pkg],
                "objectTypes": [obj_type],
                "monetizationTypes": ["FLATRATE"],
            },
        },
    }

    req = urllib.request.Request(
        JUSTWATCH_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "DinoCinema/0.9 (+https://dinolab.space)",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
        raise JustWatchError(f"JustWatch request failed: {exc}") from None

    if not isinstance(data, dict) or data.get("errors"):
        raise JustWatchError("JustWatch GraphQL returned errors")

    edges = (
        (data.get("data") or {})
        .get("popularTitles", {})
        .get("edges")
    )
    if not isinstance(edges, list):
        raise JustWatchError("Invalid JustWatch trending payload")

    ids = []
    seen = set()
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        node = edge.get("node") or {}
        content = node.get("content") or {}
        ext = content.get("externalIds") or {}
        raw_id = ext.get("tmdbId")
        try:
            tmdb_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if tmdb_id > 0 and tmdb_id not in seen:
            seen.add(tmdb_id)
            ids.append(tmdb_id)

    return ids


def get_platform_trending_ids(
    provider_id,
    media_type,
    *,
    cache=None,
    region="SK",
    limit=100,
):
    """Cached wrapper around live JustWatch SK platform trending IDs."""
    store = cache or DiscoverCache()
    key = f"jw-trending-v1:{region.upper()}:{int(provider_id)}:{media_type}:{int(limit)}"
    cached = store.get(key, TRENDING_CACHE_TTL)
    if isinstance(cached, list) and cached:
        return cached

    ids = fetch_platform_trending_ids(
        provider_id,
        media_type,
        region=region,
        limit=limit,
    )
    if ids:
        store.set(key, ids)
    return ids
