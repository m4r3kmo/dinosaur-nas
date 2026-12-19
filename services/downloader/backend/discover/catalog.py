import json
import math
import re

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .cache import DiscoverCache
from .csfd import get_cached_ratings
from .scoring import EXCLUDED_TV_GENRES, bayesian_score
from .tmdb import TMDBClient, TMDBError


REGION = "SK"
CACHE_TTL = 21600
DEFAULT_PAGES = 2
MAX_PAGES = 10

PLATFORMS = {
    8: "Netflix",
    119: "Prime Video",
    337: "Disney+",
    350: "Apple TV",
    1899: "HBO Max",
    1773: "SkyShowtime",
}


class DiscoverCatalog:

    def __init__(self):
        self.client = TMDBClient()
        self.cache = DiscoverCache()

    def cached(self, key, loader):

        cached = self.cache.get(key, CACHE_TTL)

        if cached is not None:
            return cached

        result = loader()
        self.cache.set(key, result)

        return result

    def providers(self, media_type):

        if media_type not in ("movie", "tv"):
            raise ValueError("Invalid media type")

        def load():

            providers = self.client.providers(
                media_type,
                REGION,
            )

            available = {
                item["provider_id"]: item
                for item in providers
            }

            return [
                {
                    "id": provider_id,
                    "name": name,
                    "logo": self.client.poster_url(
                        available[provider_id].get(
                            "logo_path"
                        ),
                        "w92",
                    ),
                }
                for provider_id, name in PLATFORMS.items()
                if provider_id in available
            ]

        return self.cached(
            f"providers:{REGION}:{media_type}",
            load,
        )

    def normalize(self, item, media_type, provider):

        is_movie = media_type == "movie"

        release_date = (
            item.get("release_date")
            if is_movie
            else item.get("first_air_date")
        ) or ""

        title = (
            item.get("title")
            if is_movie
            else item.get("name")
        ) or ""

        original_title = (
            item.get("original_title")
            if is_movie
            else item.get("original_name")
        ) or title

        votes = item.get("vote_count") or 0

        rating = (
            round(item.get("vote_average", 0) * 10, 1)
            if votes else None
        )

        return {
            "id": item["id"],
            "key": f'{media_type}:{item["id"]}',
            "media_type": media_type,
            "title": title,
            "original_title": original_title,
            "year": release_date[:4],
            "release_date": release_date,
            "overview": item.get("overview") or "",
            "poster": self.client.poster_url(
                item.get("poster_path")
            ),
            "backdrop": self.client.poster_url(
                item.get("backdrop_path"),
                "w780",
            ),
            "genre_ids": item.get("genre_ids", []),
            "tmdb_rating": rating,
            "tmdb_votes": votes,
            "csfd_rating": None,
            "popularity": item.get("popularity") or 0,
            "providers": [provider],
        }

    def fetch_provider(
        self,
        media_type,
        provider,
        days,
        min_rating,
        min_votes,
        sort,
        page_limit=DEFAULT_PAGES,
        genre_ids=(),
    ):

        today = datetime.now(
            ZoneInfo("Europe/Bratislava")
        ).date()

        start = today - timedelta(days=days)

        date_field = (
            "primary_release_date"
            if media_type == "movie"
            else "air_date"
        )

        sorts = {
            "newest": (
                "primary_release_date.desc"
                if media_type == "movie"
                else "popularity.desc"
            ),
            "rating": "vote_average.desc",
            "popular": "popularity.desc",
        }

        params = {
            "with_watch_providers": provider["id"],
            f"{date_field}.gte": start.isoformat(),
            f"{date_field}.lte": today.isoformat(),
            "vote_average.gte": min_rating / 10,
            "vote_count.gte": min_votes,
            "sort_by": sorts[sort],
        }

        if genre_ids:
            params["with_genres"] = "|".join(
                map(str, genre_ids)
            )

        results = []
        total_pages = 1

        for page in range(1, page_limit + 1):

            if page > total_pages:
                break

            cache_key = json.dumps(
                [
                    "release-page-v2",
                    REGION,
                    media_type,
                    params,
                    page,
                ],
                sort_keys=True,
            )

            payload = self.cached(
                cache_key,
                lambda page=page: self.client.discover(
                    media_type,
                    page=page,
                    **params,
                ),
            )

            total_pages = payload.get(
                "total_pages", 1
            )

            results.extend(
                self.normalize(
                    item, media_type, provider
                )
                for item in payload.get(
                    "results", []
                )
            )

        return {
            "items": results,
            "truncated": total_pages > page_limit,
        }

    def recent_tv_season(self, item, days):

        today = datetime.now(
            ZoneInfo("Europe/Bratislava")
        ).date()

        start = today - timedelta(days=days)

        detail = self.details("tv", item["id"])

        recent = []

        for season in detail.get("seasons", []):

            air_date = season.get("air_date")

            if not air_date:
                continue

            if start.isoformat() <= air_date <= today.isoformat():
                recent.append(season)

        if not recent:
            return None

        latest = max(
            recent,
            key=lambda season: (
                season["air_date"],
                season["number"],
            ),
        )

        return {
            **item,
            "first_air_date": item["release_date"],
            "release_date": latest["air_date"],
            "season_number": latest["number"],
            "release_kind": (
                "new_series"
                if latest["number"] == 1
                else "new_season"
            ),
        }

    def releases(
        self,
        media_type="all",
        provider_id=0,
        days=90,
        min_rating=50,
        min_votes=5,
        sort="newest",
        page_limit=DEFAULT_PAGES,
        genres=(),
    ):
        from .genres import genre_ids_for

        if not DEFAULT_PAGES <= page_limit <= MAX_PAGES:
            raise ValueError("Invalid page limit")

        if media_type not in ("all", "movie", "tv"):
            raise ValueError("Invalid media type")

        if sort not in ("newest", "rating", "popular"):
            raise ValueError("Invalid sort")

        if provider_id and provider_id not in PLATFORMS:
            raise ValueError("Invalid provider")

        self.cache.cleanup()

        media_types = (
            ("movie", "tv")
            if media_type == "all"
            else (media_type,)
        )

        jobs = []

        for kind in media_types:

            if genres and not genre_ids_for(kind, genres):
                continue

            for provider in self.providers(kind):

                if provider_id and provider["id"] != provider_id:
                    continue

                jobs.append((kind, provider))

        merged = {}
        errors = []
        truncated = False
        successful = 0

        with ThreadPoolExecutor(max_workers=6) as executor:

            futures = [
                (
                    kind,
                    provider,
                    executor.submit(
                        self.fetch_provider,
                        kind,
                        provider,
                        days,
                        min_rating,
                        min_votes,
                        sort,
                        page_limit,
                        genre_ids_for(kind, genres),
                    ),
                )
                for kind, provider in jobs
            ]

            for kind, provider, future in futures:

                try:
                    result = future.result()

                    successful += 1
                    truncated |= result["truncated"]

                except TMDBError as exc:
                    errors.append({
                        "provider": provider["name"],
                        "media_type": kind,
                        "error": str(exc),
                    })
                    continue

                for item in result["items"]:

                    key = item["key"]

                    if key not in merged:
                        merged[key] = item
                        continue

                    existing = merged[key]

                    known_ids = {
                        p["id"]
                        for p in existing["providers"]
                    }

                    for p in item["providers"]:
                        if p["id"] not in known_ids:
                            existing["providers"].append(p)
                            known_ids.add(p["id"])

        if jobs and not successful:
            raise TMDBError("All catalog queries failed")

        items = [
            item for item in merged.values()
            if (
                min_rating == 0 or (
                    item["tmdb_rating"] is not None
                    and item["tmdb_rating"] >= min_rating
                )
            )
            and item["tmdb_votes"] >= min_votes
        ]

        movies = [
            {
                **item,
                "release_kind": "new_movie",
                "season_number": None,
            }
            for item in items
            if item["media_type"] == "movie"
        ]

        series = [
            item for item in items
            if item["media_type"] == "tv"
        ]

        recent_series = []

        with ThreadPoolExecutor(max_workers=6) as executor:

            futures = [
                (
                    item,
                    executor.submit(
                        self.recent_tv_season,
                        item,
                        days,
                    ),
                )
                for item in series
            ]

            for item, future in futures:

                try:
                    result = future.result()

                    if result is not None:
                        recent_series.append(result)

                except TMDBError as exc:
                    errors.append({
                        "provider": "TMDB",
                        "media_type": "tv",
                        "error": str(exc),
                    })

        items = movies + recent_series

        sort_keys = {
            "newest": lambda x: x["release_date"],
            "rating": lambda x: x["tmdb_rating"] or 0,
            "popular": lambda x: x["popularity"],
        }

        items.sort(
            key=sort_keys[sort],
            reverse=True,
        )

        return {
            "region": REGION,
            "count": len(items),
            "source": "TMDB",
            "availability_source": "JustWatch",
            "date_type": "premiere",
            "truncated": truncated,
            "page_limit": page_limit,
            "max_pages": MAX_PAGES,
            "has_more": truncated and page_limit < MAX_PAGES,
            "errors": errors,
            "items": items,
        }

    @staticmethod
    def select_trailer_url(videos):

        if not isinstance(videos, dict):
            return None

        results = videos.get("results")

        if not isinstance(results, list):
            return None

        best_priority = None
        best_key = None

        for video in results:
            if not isinstance(video, dict):
                continue

            if video.get("site") != "YouTube":
                continue

            key = video.get("key")

            if (
                not isinstance(key, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{6,32}", key)
            ):
                continue

            video_type = video.get("type")
            official = bool(video.get("official"))

            if video_type == "Trailer":
                priority = 0 if official else 1
            elif video_type == "Teaser":
                priority = 2 if official else 3
            else:
                continue

            if best_priority is None or priority < best_priority:
                best_priority = priority
                best_key = key

        if not best_key:
            return None

        return f"https://www.youtube.com/watch?v={best_key}"

    @staticmethod
    def extract_local_title(translations, fallback_title):
        """Return Czech or Slovak localized title when distinct from English."""
        if not isinstance(translations, dict):
            return None

        entries = translations.get("translations")
        if not isinstance(entries, list):
            return None

        fallback_norm = (fallback_title or "").strip().casefold()
        candidates = {}

        for entry in entries:
            if not isinstance(entry, dict):
                continue
            region = str(entry.get("iso_3166_1") or "").upper()
            if region not in ("CZ", "SK"):
                continue
            data = entry.get("data") or {}
            if not isinstance(data, dict):
                continue
            local = (data.get("title") or data.get("name") or "").strip()
            if local and local.casefold() != fallback_norm:
                candidates.setdefault(region, local)

        return candidates.get("CZ") or candidates.get("SK")

    @staticmethod
    def _attach_csfd(items):
        by_type = {"movie": [], "tv": []}
        for item in items:
            kind = item.get("media_type")
            if kind in by_type:
                by_type[kind].append(item)

        for kind, group in by_type.items():
            if not group:
                continue
            cached = get_cached_ratings(
                kind,
                [it.get("id") for it in group],
                include_identity=True,
            )
            for it in group:
                info = cached.get(it.get("id"), {})
                it["csfd_rating"] = info.get("csfd_rating")
                it["csfd_id"] = info.get("csfd_id")
                it["csfd_url"] = info.get("csfd_url")

    def details(self, media_type, tmdb_id):

        def load():

            data = self.client.details(
                media_type, tmdb_id
            )

            availability = data.get(
                "watch/providers", {}
            ).get("results", {}).get(REGION, {})

            providers = [
                {
                    "id": p["provider_id"],
                    "name": PLATFORMS[p["provider_id"]],
                    "logo": self.client.poster_url(
                        p.get("logo_path"), "w92"
                    ),
                }
                for p in availability.get("flatrate", [])
                if p["provider_id"] in PLATFORMS
            ]

            title = data.get("title") or data.get("name") or ""
            local_title = self.extract_local_title(
                data.get("translations"),
                title,
            )

            raw_collection = data.get("belongs_to_collection")
            collection = None
            if (
                media_type == "movie"
                and isinstance(raw_collection, dict)
                and raw_collection.get("id")
                and raw_collection.get("name")
            ):
                collection = {
                    "id": raw_collection["id"],
                    "name": raw_collection["name"],
                    "poster": self.client.poster_url(
                        raw_collection.get("poster_path"), "w342"
                    ),
                    "backdrop": self.client.poster_url(
                        raw_collection.get("backdrop_path"), "w780"
                    ),
                }

            credits_data = data.get("credits") or {}
            directors = []
            seen_directors = set()

            if media_type == "movie":
                crew_list = credits_data.get("crew") or []
                for member in crew_list:
                    if not isinstance(member, dict):
                        continue
                    if member.get("job") != "Director":
                        continue
                    pid = member.get("id")
                    name = (member.get("name") or "").strip()
                    if not pid or not name or pid in seen_directors:
                        continue
                    seen_directors.add(pid)
                    directors.append({
                        "id": pid,
                        "name": name,
                        "profile": self.client.profile_url(
                            member.get("profile_path")
                        ),
                    })
                    if len(directors) >= 3:
                        break
            else:
                for creator in (data.get("created_by") or []):
                    if not isinstance(creator, dict):
                        continue
                    pid = creator.get("id")
                    name = (creator.get("name") or "").strip()
                    if not pid or not name or pid in seen_directors:
                        continue
                    seen_directors.add(pid)
                    directors.append({
                        "id": pid,
                        "name": name,
                        "profile": self.client.profile_url(
                            creator.get("profile_path")
                        ),
                    })
                    if len(directors) >= 3:
                        break

            cast = []
            seen_cast = set()
            for actor in (credits_data.get("cast") or []):
                if not isinstance(actor, dict):
                    continue
                pid = actor.get("id")
                name = (actor.get("name") or "").strip()
                if not pid or not name or pid in seen_cast:
                    continue
                seen_cast.add(pid)
                cast.append({
                    "id": pid,
                    "name": name,
                    "character": (actor.get("character") or "").strip(),
                    "profile": self.client.profile_url(
                        actor.get("profile_path")
                    ),
                })
                if len(cast) >= 10:
                    break

            recommendations = []
            rec_results = (
                data.get("recommendations", {}).get("results") or []
            )
            for rec in rec_results:
                if not isinstance(rec, dict):
                    continue
                if rec.get("adult") or not rec.get("id"):
                    continue
                rec_kind = rec.get("media_type") or media_type
                if rec_kind not in ("movie", "tv"):
                    rec_kind = media_type
                item = self.normalize(rec, rec_kind, None)
                item["providers"] = []
                item["poster"] = self.client.poster_url(
                    rec.get("poster_path"), "w500"
                )
                recommendations.append(item)
                if len(recommendations) >= 12:
                    break

            return {
                "id": tmdb_id,
                "key": f"{media_type}:{tmdb_id}",
                "media_type": media_type,
                "release_date": (
                    data.get("release_date")
                    or data.get("first_air_date")
                    or ""
                ),
                "year": (
                    data.get("release_date")
                    or data.get("first_air_date")
                    or ""
                )[:4],
                "first_air_date": data.get(
                    "first_air_date"
                ),
                "backdrop": self.client.poster_url(
                    data.get("backdrop_path"), "w780"
                ),
                "genre_ids": [
                    genre["id"]
                    for genre in data.get("genres", [])
                ],
                "tmdb_votes": data.get("vote_count", 0),
                "popularity": data.get("popularity", 0),
                "title": title,
                "local_title": local_title,
                "original_title": (
                    data.get("original_title")
                    or data.get("original_name")
                ),
                "overview": data.get("overview"),
                "poster": self.client.poster_url(
                    data.get("poster_path"), "w500"
                ),
                "imdb_id": data.get(
                    "external_ids", {}
                ).get("imdb_id"),
                "runtime": data.get("runtime"),
                "number_of_seasons": data.get(
                    "number_of_seasons"
                ),
                "number_of_episodes": data.get(
                    "number_of_episodes"
                ),
                "seasons": [
                    {
                        "number": s["season_number"],
                        "name": s["name"],
                        "episodes": s["episode_count"],
                        "air_date": s.get("air_date"),
                    }
                    for s in data.get("seasons", [])
                    if s["season_number"] > 0
                ],
                "providers": providers,
                "watch_url": availability.get("link"),
                "trailer_url": self.select_trailer_url(
                    data.get("videos")
                ),
                "tmdb_rating": (
                    round(data["vote_average"] * 10, 1)
                    if data.get("vote_count")
                    else None
                ),
                "csfd_rating": None,
                "collection": collection,
                "directors": directors,
                "cast": cast,
                "recommendations": recommendations,
            }

        detail = dict(self.cached(
            f"detail-v5:{REGION}:{media_type}:{tmdb_id}",
            load,
        ))
        recs = [dict(r) for r in (detail.get("recommendations") or [])]
        if recs:
            self._attach_csfd(recs)
            detail["recommendations"] = recs
        return detail

    def collection(self, collection_id):
        """Fetch and normalize all movies in a TMDB franchise collection."""
        cid = int(collection_id)

        def load():
            data = self.client.collection(cid)
            parts = []
            for raw in (data.get("parts") or []):
                if not isinstance(raw, dict):
                    continue
                if raw.get("adult") or not raw.get("id"):
                    continue
                item = self.normalize(raw, "movie", None)
                item["providers"] = []
                item["poster"] = self.client.poster_url(
                    raw.get("poster_path"), "w500"
                )
                parts.append(item)

            parts.sort(
                key=lambda x: (
                    x["release_date"] == "",
                    x["release_date"] or "9999-99-99",
                    x["id"],
                )
            )

            return {
                "id": data.get("id", cid),
                "name": data.get("name") or "",
                "overview": data.get("overview") or "",
                "poster": self.client.poster_url(
                    data.get("poster_path"), "w342"
                ),
                "backdrop": self.client.poster_url(
                    data.get("backdrop_path"), "w780"
                ),
                "parts": parts,
            }

        result = dict(self.cached(f"collection-v1:{cid}", load))
        parts = [dict(p) for p in (result.get("parts") or [])]
        if parts:
            self._attach_csfd(parts)
            result["parts"] = parts
        return result

    def person(self, person_id):
        """Fetch person profile and deduplicated top filmography credits."""
        pid = int(person_id)
        allowed_jobs = {
            "Director",
            "Creator",
            "Screenplay",
            "Writer",
            "Executive Producer",
        }

        def load():
            data = self.client.person(pid)
            combined = data.get("combined_credits") or {}
            merged = {}

            def add_credit(raw, role_label, is_director=False):
                if not isinstance(raw, dict):
                    return
                if raw.get("adult") or not raw.get("id"):
                    return
                kind = raw.get("media_type")
                if kind not in ("movie", "tv"):
                    return
                gids = raw.get("genre_ids") or []
                if kind == "tv" and any(g in EXCLUDED_TV_GENRES for g in gids):
                    return
                key = f"{kind}:{raw['id']}"
                existing = merged.get(key)
                if existing:
                    if role_label and role_label not in existing["roles"]:
                        existing["roles"].append(role_label)
                    existing["is_director"] = (
                        existing["is_director"] or is_director
                    )
                    return
                item = self.normalize(raw, kind, None)
                item["providers"] = []
                item["poster"] = self.client.poster_url(
                    raw.get("poster_path"), "w500"
                )
                item["roles"] = [role_label] if role_label else []
                item["is_director"] = is_director
                merged[key] = item

            for raw in (combined.get("crew") or []):
                job = (raw.get("job") or "").strip()
                if job in allowed_jobs:
                    add_credit(raw, job, is_director=(job in ("Director", "Creator")))

            for raw in (combined.get("cast") or []):
                character = (raw.get("character") or "").strip()
                add_credit(raw, character)

            def rank_key(item):
                wr = bayesian_score(
                    (item["tmdb_rating"] / 10.0)
                    if item["tmdb_rating"] is not None else 0.0,
                    item["tmdb_votes"],
                    item["media_type"],
                )
                pop = float(item.get("popularity") or 0.0)
                director_bonus = 0.8 if item.get("is_director") else 0.0
                poster_bonus = 1.0 if item.get("poster") else 0.0
                return (
                    poster_bonus,
                    round(wr + director_bonus + math.log1p(max(0.0, pop)) * 0.25, 3),
                    item["tmdb_votes"],
                )

            credits_list = sorted(
                merged.values(),
                key=rank_key,
                reverse=True,
            )[:48]

            for item in credits_list:
                item["role"] = " · ".join(item.pop("roles", [])[:2])
                item.pop("is_director", None)

            return {
                "id": data.get("id", pid),
                "name": data.get("name") or "",
                "biography": (data.get("biography") or "").strip(),
                "known_for_department": data.get("known_for_department") or "",
                "birthday": data.get("birthday") or "",
                "place_of_birth": data.get("place_of_birth") or "",
                "profile": self.client.profile_url(
                    data.get("profile_path"), "w342"
                ),
                "credits": credits_list,
            }

        result = dict(self.cached(f"person-v1:{pid}", load))
        credits_list = [dict(c) for c in (result.get("credits") or [])]
        if credits_list:
            self._attach_csfd(credits_list)
            result["credits"] = credits_list
        return result

    def for_you(self, seeds, exclude_keys=(), limit=20):
        """Aggregate consensus TMDB recommendations from user seed titles."""
        clean_seeds = []
        seen_seeds = set()
        for seed in seeds or ():
            kind = seed.get("media_type")
            sid = seed.get("id")
            if kind not in ("movie", "tv") or not isinstance(sid, int) or sid < 1:
                continue
            skey = f"{kind}:{sid}"
            if skey in seen_seeds:
                continue
            seen_seeds.add(skey)
            clean_seeds.append({
                "media_type": kind,
                "id": sid,
                "key": skey,
                "title": (seed.get("title") or "").strip(),
            })
            if len(clean_seeds) >= 8:
                break

        if not clean_seeds:
            return {"seed_count": 0, "items": []}

        excluded = set(exclude_keys or ()) | seen_seeds
        aggregated = {}

        def fetch_seed(seed):
            return seed, self.details(seed["media_type"], seed["id"])

        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(fetch_seed, s) for s in clean_seeds]
            for fut in futures:
                try:
                    seed, detail = fut.result()
                except TMDBError:
                    continue

                seed_title = detail.get("title") or seed["title"]
                for rec in (detail.get("recommendations") or []):
                    rkey = rec.get("key")
                    if not rkey or rkey in excluded:
                        continue
                    if not rec.get("poster"):
                        continue

                    entry = aggregated.get(rkey)
                    if entry is None:
                        entry = {
                            "item": dict(rec),
                            "match_count": 0,
                            "based_on": [],
                        }
                        aggregated[rkey] = entry

                    entry["match_count"] += 1
                    if seed_title and seed_title not in entry["based_on"]:
                        entry["based_on"].append(seed_title)

        def score(entry):
            item = entry["item"]
            rating_10 = (
                item["tmdb_rating"] / 10.0
                if item.get("tmdb_rating") is not None else 0.0
            )
            wr = bayesian_score(
                rating_10,
                item.get("tmdb_votes") or 0,
                item.get("media_type", "movie"),
            )
            pop = float(item.get("popularity") or 0.0)
            return (
                entry["match_count"] * 12.0
                + wr * 2.0
                + math.log1p(max(0.0, pop)) * 0.6
            )

        ranked = sorted(aggregated.values(), key=score, reverse=True)[:limit]
        items = []
        for entry in ranked:
            item = entry["item"]
            item["based_on"] = entry["based_on"][:2]
            item["match_count"] = entry["match_count"]
            items.append(item)

        if items:
            self._attach_csfd(items)

        return {
            "seed_count": len(clean_seeds),
            "items": items,
        }
