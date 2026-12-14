from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from .catalog import DiscoverCatalog, PLATFORMS, DEFAULT_PAGES, MAX_PAGES
from .tmdb import TMDBError
from .browse import BrowseCatalog
from .genres import GENRES, genre_options


router = APIRouter(
    prefix="/api/discover",
    tags=["discover"],
)


@router.get("/providers")
def get_providers():

    try:
        catalog = DiscoverCatalog()

        return {
            "region": "SK",
            "movie": catalog.providers("movie"),
            "tv": catalog.providers("tv"),
        }

    except TMDBError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from None


@router.get("/genres")
def get_genres():
    return {"genres": genre_options()}


@router.get("/browse")
def browse_catalog(
    media_type: Literal["movie", "tv", "all"] = "movie",
    mode: Literal[
        "discover", "trending", "popular", "top_rated",
        "newest", "oldest", "search"
    ] = "popular",
    scope: Literal[
        "global", "streaming"
    ] = "global",
    provider_id: int = Query(default=0, ge=0),
    page: int = Query(default=1, ge=1, le=5000),
    seed: int = Query(
        default=0, ge=0, le=2147483647
    ),
    min_rating: int = Query(default=0, ge=0, le=100),
    min_votes: int = Query(default=0, ge=0, le=10000),
    max_votes: int = Query(default=0, ge=0, le=100000),
    genres: str = Query(default="", max_length=300),
    query: str = Query(default="", max_length=200),
    year_from: int = Query(default=0, ge=0, le=2100),
    year_to: int = Query(default=0, ge=0, le=2100),
    original_language: str = Query(
        default="", max_length=2
    ),
):

    selected_genres = tuple(dict.fromkeys(
        key.strip()
        for key in genres.split(",")
        if key.strip()
    ))

    try:
        return BrowseCatalog().browse(
            media_type=media_type,
            mode=mode,
            scope=scope,
            provider_id=provider_id,
            page=page,
            seed=seed,
            min_rating=min_rating,
            min_votes=min_votes,
            max_votes=max_votes,
            genres=selected_genres,
            query=query,
            year_from=year_from,
            year_to=year_to,
            original_language=original_language,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from None

    except TMDBError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from None


@router.get("/releases")
def get_releases(
    media_type: Literal["all", "movie", "tv"] = "all",
    provider_id: int = Query(default=0, ge=0),
    days: int = Query(default=90, ge=7, le=90),
    min_rating: int = Query(default=50, ge=0, le=100),
    genres: str = Query(default="", max_length=300),
    min_votes: int = Query(default=5, ge=0, le=1000),
    sort: Literal["newest", "rating", "popular"] = "newest",
    page_limit: int = Query(
        default=DEFAULT_PAGES,
        ge=DEFAULT_PAGES,
        le=MAX_PAGES,
    ),
):

    selected_genres = tuple(dict.fromkeys(
        key.strip()
        for key in genres.split(",")
        if key.strip()
    ))

    if any(key not in GENRES for key in selected_genres):
        raise HTTPException(
            status_code=400,
            detail="Unsupported genre",
        )

    if days not in (7, 14, 30, 90):
        raise HTTPException(
            status_code=400,
            detail="Unsupported release period",
        )

    if provider_id and provider_id not in PLATFORMS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported streaming platform",
        )

    try:

        return DiscoverCatalog().releases(
            media_type=media_type,
            provider_id=provider_id,
            days=days,
            min_rating=min_rating,
            min_votes=min_votes,
            sort=sort,
            page_limit=page_limit,
            genres=selected_genres,
        )

    except TMDBError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from None


@router.get("/details/{media_type}/{tmdb_id}")
def get_details(
    media_type: Literal["movie", "tv"],
    tmdb_id: int,
):

    if tmdb_id < 1:
        raise HTTPException(
            status_code=400,
            detail="Invalid TMDB ID",
        )

    try:
        return DiscoverCatalog().details(
            media_type, tmdb_id
        )

    except TMDBError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from None



@router.get("/ratings/csfd/{media_type}/{tmdb_id}")
def get_csfd_rating(
    media_type: Literal["movie", "tv"],
    tmdb_id: int,
    refresh: bool = False,
):
    import sqlite3

    from .csfd import get_rating, read_rating_for_request

    if tmdb_id < 1:
        raise HTTPException(
            status_code=400,
            detail="Invalid TMDB ID",
        )

    cached, usable = read_rating_for_request(
        media_type,
        tmdb_id,
        refresh=refresh,
    )

    if usable:
        return cached

    try:
        details = DiscoverCatalog().details(
            media_type, tmdb_id
        )

        return get_rating(
            tmdb_id=tmdb_id,
            imdb_id=details.get("imdb_id"),
            media_type=media_type,
            refresh=refresh,
            automatic=not refresh,
        )

    except TMDBError as exc:
        if cached and cached.get("status") == "ok":
            return cached

        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from None

    except (sqlite3.Error, OSError):
        return {
            "csfd_rating": None,
            "csfd_id": None,
            "csfd_url": None,
            "status": "cache_error",
        }


@router.get("/library")
def get_library():

    from .library import (
        get_library_index,
        LibraryError,
    )

    try:
        return get_library_index()

    except LibraryError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from None


@router.get("/library/series/{tmdb_id}")
def get_series_library_status(tmdb_id: int):

    from .series import get_series_status
    from .library import LibraryError

    if tmdb_id < 1:
        raise HTTPException(
            status_code=400,
            detail="Invalid TMDB ID",
        )

    try:
        return get_series_status(tmdb_id)

    except (LibraryError, TMDBError) as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from None


@router.get("/streaming/status")
def streaming_status():

    import sqlite3

    from .streaming import get_streaming_status

    try:
        return get_streaming_status()

    except (sqlite3.Error, OSError):
        raise HTTPException(
            status_code=503,
            detail="Streaming database unavailable",
        ) from None


@router.get("/streaming/additions")
def streaming_additions(
    media_type: Literal["all", "movie", "tv"] = "all",
    provider_id: int = Query(default=0, ge=0),
    days: int = Query(default=30, ge=7, le=90),
    limit: int = Query(default=24, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):

    import sqlite3

    from .streaming import get_streaming_additions

    if provider_id and provider_id not in PLATFORMS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported streaming platform",
        )

    try:

        return get_streaming_additions(
            media_type=media_type,
            provider_id=provider_id,
            days=days,
            limit=limit,
            offset=offset,
        )

    except (sqlite3.Error, OSError, TMDBError):
        raise HTTPException(
            status_code=503,
            detail="Streaming catalog unavailable",
        ) from None


@router.get("/streaming/metrics")
def streaming_metrics():

    import sqlite3

    from fastapi.responses import PlainTextResponse
    from .metrics import get_streaming_metrics
    from .csfd_metrics import get_csfd_metrics

    try:

        return PlainTextResponse(
            content=(
                get_streaming_metrics()
                + get_csfd_metrics()
            ),
            media_type="text/plain; version=0.0.4",
        )

    except (sqlite3.Error, OSError, ValueError):
        raise HTTPException(
            status_code=503,
            detail="Streaming metrics unavailable",
        ) from None


from .favorites_router import router as favorites_router

router.include_router(favorites_router)
