import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from .catalog import DiscoverCatalog, PLATFORMS, REGION
from .genres import GENRES, genre_ids_for
from .csfd import get_all_cached_ratings, get_cached_ratings
from .justwatch import (
    JUSTWATCH_PACKAGES,
    JustWatchError,
    get_platform_trending_ids,
)
from .library import get_owned_tmdb_ids
from .local_catalog import (
    LOCAL_SORTS,
    QUALITY_MODES,
    get_local_titles_by_ids,
    query_local_catalog,
    PAGE_SIZE,
    MAX_LOCAL_PAGES,
)
from .scan_catalogs import CURATED_SOURCES
from .tmdb import TMDBError


MODES = (
    "discover",
    "trending",
    "popular",
    "top_rated",
    "newest",
    "oldest",
    "search",
)

MAX_BROWSE_PAGE = 500


class BrowseCatalog:

    def __init__(self, catalog=None):
        self.catalog = catalog or DiscoverCatalog()
        self.client = self.catalog.client

    def browse(
        self,
        media_type="movie",
        mode="popular",
        scope="global",
        provider_id=0,
        page=1,
        min_rating=0,
        min_votes=0,
        genres=(),
        query="",
        year_from=0,
        year_to=0,
        original_language="",
        max_votes=0,
        seed=0,
        sort_by="",
        quality_mode="curated",
        min_csfd=0,
        curated_source="",
        hide_owned=False,
    ):

        if media_type == "all":
            if mode != "search":
                raise ValueError("Invalid media type")
        elif media_type not in ("movie", "tv"):
            raise ValueError("Invalid media type")

        if mode not in MODES:
            raise ValueError("Invalid catalog mode")

        if scope not in ("global", "streaming"):
            raise ValueError("Invalid catalog scope")

        max_pages = (
            MAX_LOCAL_PAGES
            if mode == "discover"
            else MAX_BROWSE_PAGE
        )

        if not 1 <= page <= max_pages:
            raise ValueError("Invalid page")

        if not 0 <= seed <= 2147483647:
            raise ValueError("Invalid catalog seed")

        if not 0 <= min_rating <= 100:
            raise ValueError("Invalid rating")

        if not 0 <= min_csfd <= 100:
            raise ValueError("Invalid CSFD rating")

        if quality_mode not in QUALITY_MODES:
            raise ValueError("Invalid quality mode")

        if curated_source and curated_source not in CURATED_SOURCES:
            raise ValueError("Invalid curated source")

        if sort_by and sort_by not in LOCAL_SORTS:
            raise ValueError("Invalid catalog sort")

        if not 0 <= max_votes <= 100000:
            raise ValueError("Invalid maximum vote count")

        effective_min = max(
            min_votes,
            (200 if media_type == "movie" else 100)
            if mode == "top_rated" else 0,
        )

        if max_votes and max_votes < effective_min:
            raise ValueError("Invalid vote count range")

        if min_votes < 0:
            raise ValueError("Invalid vote count")

        if provider_id and provider_id not in PLATFORMS:
            raise ValueError("Invalid streaming platform")

        if provider_id and scope != "streaming":
            raise ValueError("Provider requires streaming scope")

        if any(key not in GENRES for key in genres):
            raise ValueError("Invalid genre")

        if year_from and not 1880 <= year_from <= 2100:
            raise ValueError("Invalid starting year")

        if year_to and not 1880 <= year_to <= 2100:
            raise ValueError("Invalid ending year")

        if year_from and year_to and year_from > year_to:
            raise ValueError("Invalid year range")

        if original_language and not re.fullmatch(
            r"[a-z]{2}", original_language
        ):
            raise ValueError("Invalid language")

        query = query.strip()

        if mode == "search" and not 2 <= len(query) <= 200:
            raise ValueError("Invalid search query")

        if mode == "search" and (
            scope != "global"
            or provider_id
            or genres
            or min_rating
            or min_votes
            or max_votes
            or year_from
            or year_to
            or original_language
        ):
            raise ValueError(
                "Filters require a discover catalog mode"
            )

        if mode == "trending" and (
            (scope == "streaming" and not provider_id)
            or genres
            or min_rating
            or min_votes
            or max_votes
            or year_from
            or year_to
            or original_language
        ):
            raise ValueError(
                "Filters require a discover catalog mode"
            )

        if mode == "trending" and provider_id:
            return self._browse_platform_trending(
                mode="trending",
                media_type=media_type,
                provider_id=provider_id,
                page=page,
                hide_owned=hide_owned,
            )

        if mode == "discover":
            ids = genre_ids_for(media_type, genres)

            if genres and not ids:
                return self.response(
                    mode, media_type, scope, page,
                    [], 0, 0,
                )

            effective_sort = sort_by or "weighted_shuffle"
            if (
                effective_sort == "trending"
                and provider_id
                and provider_id in JUSTWATCH_PACKAGES
                and not curated_source
            ):
                live = self._browse_platform_trending(
                    mode="discover",
                    media_type=media_type,
                    provider_id=provider_id,
                    page=page,
                    min_rating=min_rating,
                    min_votes=min_votes,
                    max_votes=max_votes,
                    genre_ids=ids,
                    year_from=year_from,
                    year_to=year_to,
                    original_language=original_language,
                    min_csfd=min_csfd,
                    hide_owned=hide_owned,
                    quality_mode=quality_mode,
                )
                if live is not None:
                    return live
                effective_sort = "popularity"

            exclude_ids = (
                get_owned_tmdb_ids("movie")
                if hide_owned and media_type == "movie" else ()
            )

            raws, total, indexed, catalog_total = (
                query_local_catalog(
                    media_type=media_type,
                    provider_id=provider_id,
                    page=page,
                    seed=seed,
                    min_rating=min_rating,
                    min_votes=min_votes,
                    max_votes=max_votes,
                    genre_ids=ids,
                    year_from=year_from,
                    year_to=year_to,
                    original_language=original_language,
                    scope=scope,
                    curated_source=curated_source,
                    quality_mode=quality_mode,
                    sort_by=effective_sort,
                    min_csfd=min_csfd,
                    exclude_ids=exclude_ids,
                )
            )

            provider = (
                {
                    "id": provider_id,
                    "name": PLATFORMS[provider_id],
                    "logo": None,
                }
                if provider_id else None
            )

            items = []

            for raw in raws:
                item = self.catalog.normalize(
                    raw, media_type, provider
                )

                item["providers"] = (
                    [provider] if provider else []
                )

                item["poster"] = self.client.poster_url(
                    raw.get("poster_path"), "w500"
                )

                item["availability_checked"] = False
                items.append(item)

            self.attach_cached_ratings(media_type, items)

            response = self.response(
                mode,
                media_type,
                scope,
                page,
                items,
                (total + PAGE_SIZE - 1) // PAGE_SIZE,
                total,
            )

            response.update({
                "catalog_source": "local",
                "indexed_titles": indexed,
                "catalog_titles": catalog_total,
                "seed": seed,
                "sort_by": effective_sort,
                "quality_mode": quality_mode,
            })

            return response

        params = {
            "language": "en-US",
            "page": page,
        }

        provider = None

        if mode == "search":

            path = (
                "search/multi"
                if media_type == "all"
                else f"search/{media_type}"
            )

            params.update({
                "query": query,
                "include_adult": "false",
            })

        elif mode == "trending":

            path = f"trending/{media_type}/week"

        else:

            path = f"discover/{media_type}"

            date_field = (
                "primary_release_date"
                if media_type == "movie"
                else "first_air_date"
            )

            sorts = {
                "popular": "popularity.desc",
                "top_rated": "vote_average.desc",
                "newest": f"{date_field}.desc",
                "oldest": f"{date_field}.asc",
            }

            params.update({
                "include_adult": "false",
                "sort_by": sorts[mode],
                "vote_average.gte": min_rating / 10,
            })

            if year_from:
                params[f"{date_field}.gte"] = (
                    f"{year_from:04d}-01-01"
                )

            if year_to:
                params[f"{date_field}.lte"] = (
                    f"{year_to:04d}-12-31"
                )

            if mode in ("newest", "oldest"):
                today = date.today().isoformat()

                lower = params.setdefault(
                    f"{date_field}.gte", "1880-01-01"
                )

                upper = min(
                    params.get(f"{date_field}.lte", today),
                    today,
                )

                if lower > upper:
                    return self.response(
                        mode, media_type, scope, page,
                        [], 0, 0,
                    )

                params[f"{date_field}.lte"] = upper

            if original_language:
                params["with_original_language"] = (
                    original_language
                )

            if mode == "top_rated":

                default_votes = (
                    200 if media_type == "movie" else 100
                )

                params["vote_count.gte"] = max(
                    min_votes, default_votes
                )

            elif min_votes:
                params["vote_count.gte"] = min_votes

            if max_votes:
                params["vote_count.lte"] = max_votes

            if genres:
                ids = genre_ids_for(media_type, genres)

                if not ids:
                    return self.response(
                        mode, media_type, scope, page,
                        [], 0, 0,
                    )

                params["with_genres"] = "|".join(
                    map(str, ids)
                )

            if scope == "streaming":

                params.update({
                    "watch_region": REGION,
                    "with_watch_monetization_types":
                        "flatrate",
                })

                if provider_id:

                    provider = next((
                        p for p in
                        self.catalog.providers(media_type)
                        if p["id"] == provider_id
                    ), None)

                    if provider is None:
                        return self.response(
                            mode, media_type, scope,
                            page, [], 0, 0,
                        )

                    params["with_watch_providers"] = (
                        provider_id
                    )

        cache_key = json.dumps(
            ["browse-v1", REGION, path, params],
            sort_keys=True,
        )

        payload = self.catalog.cached(
            cache_key,
            lambda: self.client.get(path, **params),
        )

        owned_ids = (
            get_owned_tmdb_ids("movie")
            if hide_owned and media_type == "movie"
            else set()
        )

        items = []

        for raw in payload.get("results", []):

            if raw.get("adult") or not raw.get("id"):
                continue

            if media_type == "all":
                item_kind = raw.get("media_type")
                if item_kind not in ("movie", "tv"):
                    continue
            else:
                item_kind = media_type

            if owned_ids and raw.get("id") in owned_ids:
                continue

            item = self.catalog.normalize(
                raw, item_kind, provider
            )

            # Never invent platform availability.
            item["providers"] = (
                [provider] if provider else []
            )

            item["poster"] = self.client.poster_url(
                raw.get("poster_path"), "w500"
            )

            item["availability_checked"] = False

            items.append(item)

        if media_type == "all":
            movie_items = [
                item for item in items
                if item["media_type"] == "movie"
            ]
            tv_items = [
                item for item in items
                if item["media_type"] == "tv"
            ]
            if movie_items:
                self.attach_cached_ratings("movie", movie_items)
            if tv_items:
                self.attach_cached_ratings("tv", tv_items)
        else:
            self.attach_cached_ratings(media_type, items)

        return self.response(
            mode,
            media_type,
            scope,
            page,
            items,
            int(payload.get("total_pages") or 0),
            int(payload.get("total_results") or 0),
        )

    def _browse_platform_trending(
        self,
        *,
        mode,
        media_type,
        provider_id,
        page=1,
        min_rating=0,
        min_votes=0,
        max_votes=0,
        genre_ids=(),
        year_from=0,
        year_to=0,
        original_language="",
        min_csfd=0,
        hide_owned=False,
        quality_mode="curated",
    ):
        """Serve real-time JustWatch SK trending order for a streaming platform."""
        try:
            trending_ids = get_platform_trending_ids(
                provider_id,
                media_type,
                cache=getattr(self.catalog, "cache", None),
                region=REGION,
                limit=100,
            )
        except JustWatchError:
            return None if mode == "discover" else self.response(
                mode, media_type, "streaming", page, [], 0, 0
            )

        if not trending_ids:
            return None if mode == "discover" else self.response(
                mode, media_type, "streaming", page, [], 0, 0
            )

        owned_ids = (
            get_owned_tmdb_ids("movie")
            if hide_owned and media_type == "movie"
            else set()
        )
        csfd_map = (
            get_all_cached_ratings(media_type)
            if min_csfd else {}
        )

        provider = {
            "id": provider_id,
            "name": PLATFORMS[provider_id],
            "logo": None,
        }

        local_map = get_local_titles_by_ids(media_type, trending_ids)

        # Hydrate up to 12 brand-new trending IDs not yet in local media_titles
        # (e.g., new releases added today before the 06:00 scanner run).
        window_end = min(len(trending_ids), page * PAGE_SIZE + 12)
        missing_ids = [
            tid for tid in trending_ids[:window_end]
            if tid not in local_map and tid not in owned_ids
        ][:12]

        hydrated = {}
        if missing_ids:
            def load_detail(tid):
                return tid, self.catalog.details(media_type, tid)

            with ThreadPoolExecutor(max_workers=4) as pool:
                for fut in [pool.submit(load_detail, tid) for tid in missing_ids]:
                    try:
                        tid, detail = fut.result()
                        hydrated[tid] = detail
                    except TMDBError:
                        continue

        genre_set = set(genre_ids or ())
        date_field = "release_date" if media_type == "movie" else "first_air_date"

        ordered_items = []
        for rank, tid in enumerate(trending_ids, start=1):
            if tid in owned_ids:
                continue
            if min_csfd and csfd_map.get(tid, 0) < min_csfd:
                continue

            if tid in local_map:
                raw = local_map[tid]
                if raw.get("adult"):
                    continue
                item = self.catalog.normalize(raw, media_type, provider)
                item["providers"] = [provider]
                item["poster"] = self.client.poster_url(
                    raw.get("poster_path"), "w500"
                )
                lang = str(raw.get("original_language") or "").lower()
            elif tid in hydrated:
                detail = dict(hydrated[tid])
                item = {
                    "id": detail["id"],
                    "key": detail["key"],
                    "media_type": media_type,
                    "title": detail.get("title") or "",
                    "original_title": detail.get("original_title") or "",
                    "year": detail.get("year") or "",
                    "release_date": detail.get(date_field) or detail.get("release_date") or "",
                    "overview": detail.get("overview") or "",
                    "poster": detail.get("poster"),
                    "backdrop": detail.get("backdrop"),
                    "genre_ids": detail.get("genre_ids") or [],
                    "tmdb_rating": detail.get("tmdb_rating"),
                    "tmdb_votes": detail.get("tmdb_votes") or 0,
                    "csfd_rating": None,
                    "popularity": detail.get("popularity") or 0,
                    "providers": [provider],
                }
                lang = ""
            else:
                continue

            if min_rating and (
                item["tmdb_rating"] is None
                or item["tmdb_rating"] < min_rating
            ):
                continue
            if min_votes and item["tmdb_votes"] < min_votes:
                continue
            if max_votes and item["tmdb_votes"] > max_votes:
                continue
            if genre_set and not (genre_set & set(item.get("genre_ids") or ())):
                continue

            try:
                year_val = int(item["year"]) if item["year"] else 0
            except ValueError:
                year_val = 0
            if year_from and year_val < year_from:
                continue
            if year_to and (year_val == 0 or year_val > year_to):
                continue
            if original_language and lang and lang != original_language:
                continue

            item["availability_checked"] = False
            item["trending_rank"] = rank
            ordered_items.append(item)

        start = (page - 1) * PAGE_SIZE
        page_items = ordered_items[start:start + PAGE_SIZE]
        self.attach_cached_ratings(media_type, page_items)

        total = len(ordered_items)
        total_pages = (total + PAGE_SIZE - 1) // PAGE_SIZE if total else 0

        response = self.response(
            mode,
            media_type,
            "streaming",
            page,
            page_items,
            total_pages,
            total,
        )
        response.update({
            "catalog_source": "justwatch_trending",
            "sort_by": "trending",
            "quality_mode": quality_mode,
        })
        return response

    @staticmethod
    def attach_cached_ratings(media_type, items):

        cached_ratings = get_cached_ratings(
            media_type,
            [item.get("id") for item in items],
            include_identity=True,
        )

        for item in items:
            cached = cached_ratings.get(item.get("id"), {})

            item["csfd_rating"] = cached.get("csfd_rating")
            item["csfd_id"] = cached.get("csfd_id")
            item["csfd_url"] = cached.get("csfd_url")

    @staticmethod
    def response(
        mode, media_type, scope,
        page, items, total_pages, total_results,
    ):

        return {
            "mode": mode,
            "media_type": media_type,
            "scope": scope,
            "region": REGION,
            "source": "TMDB",
            "availability_source": "JustWatch",
            "page": page,
            "count": len(items),
            "total_results": total_results,
            "total_pages": total_pages,
            "max_pages": (
                MAX_LOCAL_PAGES if mode == "discover"
                else MAX_BROWSE_PAGE
            ),
            "has_more": page < min(
                total_pages,
                MAX_LOCAL_PAGES if mode == "discover"
                else MAX_BROWSE_PAGE
            ),
            "items": items,
        }
