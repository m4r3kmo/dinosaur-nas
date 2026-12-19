import json
import os
import re
import threading
import time
import urllib.request

from urllib.parse import urlencode

from jellyfin import JELLYFIN_URL
from fastshare import NoRedirect

_LIBRARY_LOCK = threading.Lock()
_LIBRARY_CACHE = {
    "fetched_at": 0.0,
    "index": None,
}
_LIBRARY_CACHE_TTL = 60.0

_SEEDS_LOCK = threading.Lock()
_SEEDS_CACHE = {
    "fetched_at": 0.0,
    "items": None,
}
_SEEDS_CACHE_TTL = 300.0


class LibraryError(RuntimeError):
    pass


def jellyfin_get(path, **params):

    api_key = os.getenv("JELLYFIN_API_KEY")

    if not api_key:
        raise LibraryError("Jellyfin API key missing")

    url = f"{JELLYFIN_URL}/{path.lstrip('/')}"

    if params:
        url += "?" + urlencode(params)

    request = urllib.request.Request(
        url,
        headers={
            "Authorization": (
                f'MediaBrowser Token="{api_key}"'
            ),
            "Accept": "application/json",
        },
    )

    opener = urllib.request.build_opener(NoRedirect())

    try:
        with opener.open(request, timeout=10) as response:
            return json.load(response)

    except urllib.error.HTTPError as exc:
        raise LibraryError(
            f"Jellyfin HTTP error: {exc.code}"
        ) from None

    except (OSError, ValueError):
        raise LibraryError(
            "Jellyfin request failed"
        ) from None


def get_library_index():

    keys = set()
    items_map = {}

    movies = 0
    series = 0
    missing_ids = 0
    offset = 0
    limit = 500

    while True:

        data = jellyfin_get(
            "Items",
            Recursive="true",
            IncludeItemTypes="Movie,Series",
            CollapseBoxSetItems="false",
            Fields="ProviderIds",
            EnableImages="false",
            EnableUserData="false",
            StartIndex=offset,
            Limit=limit,
        )

        items = data.get("Items", [])

        for item in items:

            item_type = item.get("Type")

            if item_type == "Movie":
                kind = "movie"
                movies += 1

            elif item_type == "Series":
                kind = "tv"
                series += 1

            else:
                continue

            provider_ids = {
                key.lower(): value
                for key, value in (
                    item.get("ProviderIds") or {}
                ).items()
            }

            tmdb_id = provider_ids.get("tmdb")

            if not tmdb_id:
                missing_ids += 1
                continue

            key = f"{kind}:{tmdb_id}"
            keys.add(key)

            item_id = item.get("Id")

            if (
                isinstance(item_id, str)
                and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", item_id)
            ):
                items_map.setdefault(key, item_id)

        offset += len(items)

        total = data.get("TotalRecordCount")

        if not items:
            break

        if total is not None and offset >= total:
            break

        if len(items) < limit:
            break

    jellyfin_url = os.getenv(
        "JELLYFIN_PUBLIC_URL",
        "https://jellyfin.dinolab.space",
    ).strip().rstrip("/")

    result = {
        "keys": sorted(keys),
        "items": items_map,
        "jellyfin_url": jellyfin_url,
        "movies": movies,
        "series": series,
        "missing_tmdb_ids": missing_ids,
    }

    with _LIBRARY_LOCK:
        _LIBRARY_CACHE["fetched_at"] = time.monotonic()
        _LIBRARY_CACHE["index"] = result

    return result


def get_cached_library_index():
    """Return a recently cached Jellyfin library index, refreshing if stale."""
    now = time.monotonic()
    with _LIBRARY_LOCK:
        cached = _LIBRARY_CACHE["index"]
        if cached is not None and (now - _LIBRARY_CACHE["fetched_at"]) < _LIBRARY_CACHE_TTL:
            return cached

    return get_library_index()


def get_owned_tmdb_ids(media_type):
    """Return a set of integer TMDB IDs owned in Jellyfin for a media type."""
    if media_type not in ("movie", "tv"):
        return set()

    try:
        index = get_cached_library_index()
    except LibraryError:
        return set()

    prefix = f"{media_type}:"
    owned = set()
    for key in index.get("keys", ()):
        if key.startswith(prefix):
            try:
                owned.add(int(key[len(prefix):]))
            except ValueError:
                continue
    return owned


def get_library_seeds(limit=8):
    """Return recent/favorite Jellyfin titles as recommendation seeds."""
    now = time.monotonic()
    with _SEEDS_LOCK:
        cached = _SEEDS_CACHE["items"]
        if cached is not None and (now - _SEEDS_CACHE["fetched_at"]) < _SEEDS_CACHE_TTL:
            return list(cached[:limit])

    seeds = []
    seen = set()

    def collect(items):
        for item in items:
            item_type = item.get("Type")
            if item_type == "Movie":
                kind = "movie"
            elif item_type == "Series":
                kind = "tv"
            else:
                continue

            provider_ids = {
                k.lower(): v
                for k, v in (item.get("ProviderIds") or {}).items()
            }
            raw_tmdb = provider_ids.get("tmdb")
            if not raw_tmdb:
                continue
            try:
                tmdb_id = int(raw_tmdb)
            except (TypeError, ValueError):
                continue
            if tmdb_id < 1 or (kind, tmdb_id) in seen:
                continue
            seen.add((kind, tmdb_id))
            seeds.append({
                "media_type": kind,
                "id": tmdb_id,
                "title": item.get("Name") or "",
            })

    try:
        fav_data = jellyfin_get(
            "Items",
            Recursive="true",
            IncludeItemTypes="Movie,Series",
            CollapseBoxSetItems="false",
            Fields="ProviderIds",
            Filters="IsFavorite",
            SortBy="DateCreated",
            SortOrder="Descending",
            EnableImages="false",
            EnableUserData="false",
            Limit=10,
        )
        collect(fav_data.get("Items", []))

        recent_data = jellyfin_get(
            "Items",
            Recursive="true",
            IncludeItemTypes="Movie,Series",
            CollapseBoxSetItems="false",
            Fields="ProviderIds",
            SortBy="DateCreated",
            SortOrder="Descending",
            EnableImages="false",
            EnableUserData="false",
            Limit=16,
        )
        collect(recent_data.get("Items", []))
    except LibraryError:
        return []

    with _SEEDS_LOCK:
        _SEEDS_CACHE["fetched_at"] = time.monotonic()
        _SEEDS_CACHE["items"] = seeds

    return list(seeds[:limit])


def iter_library_items(item_type, **params):

    offset = 0
    limit = 500

    while True:

        data = jellyfin_get(
            "Items",
            Recursive="true",
            IncludeItemTypes=item_type,
            EnableImages="false",
            EnableUserData="false",
            StartIndex=offset,
            Limit=limit,
            **params,
        )

        items = data.get("Items", [])

        yield from items

        offset += len(items)
        total = data.get("TotalRecordCount")

        if not items or len(items) < limit:
            break

        if total is not None and offset >= total:
            break


def get_owned_episodes(tmdb_id):

    series_ids = set()
    owned = {}

    for item in iter_library_items(
        "Series",
        Fields="ProviderIds",
    ):

        provider_ids = {
            key.lower(): value
            for key, value in (
                item.get("ProviderIds") or {}
            ).items()
        }

        if str(provider_ids.get("tmdb")) == str(tmdb_id):
            if item.get("Id"):
                series_ids.add(item["Id"])

    if not series_ids:
        return {
            "matched": False,
            "owned": {},
        }

    for series_id in series_ids:

        for item in iter_library_items(
            "Episode",
            ParentId=series_id,
            IsMissing="false",
            IsPlaceHolder="false",
            ExcludeLocationTypes="Virtual",
        ):

            if item.get("SeriesId") != series_id:
                continue

            season = item.get("ParentIndexNumber")
            episode = item.get("IndexNumber")
            end = item.get("IndexNumberEnd") or episode

            if not isinstance(season, int) or season < 1:
                continue

            if not isinstance(episode, int) or episode < 1:
                continue

            if not isinstance(end, int) or end < episode:
                end = episode

            owned.setdefault(
                str(season), set()
            ).update(range(episode, end + 1))

    return {
        "matched": True,
        "owned": {
            season: sorted(episodes)
            for season, episodes in owned.items()
        },
    }
