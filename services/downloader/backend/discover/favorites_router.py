import sqlite3

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from auth import authenticate, verify_origin
from .favorites import FavoritesStore


router = APIRouter()


class FavoriteItem(BaseModel):
    id: int = Field(gt=0)
    key: str = Field(max_length=100)
    media_type: Literal["movie", "tv"]
    title: str = Field(min_length=1, max_length=500)
    original_title: str = Field(default="", max_length=500)
    year: str = Field(default="", max_length=20)
    release_date: str = Field(default="", max_length=30)
    overview: str = Field(default="", max_length=20000)
    poster: Optional[str] = Field(default=None, max_length=500)
    backdrop: Optional[str] = Field(default=None, max_length=500)
    tmdb_rating: Optional[float] = None
    tmdb_votes: int = 0
    csfd_rating: Optional[float] = None
    csfd_id: Optional[int] = None
    popularity: float = 0
    providers: list[dict] = Field(default_factory=list)


def user_id(request):
    session = authenticate(request)

    if not session.subject:
        raise HTTPException(401, "Please authenticate again")

    return session.subject


@router.get("/favorites")
def list_favorites(request: Request):
    owner = user_id(request)

    try:
        return {"items": FavoritesStore().list(owner)}
    except (sqlite3.Error, OSError):
        raise HTTPException(503, "Favorites unavailable")


@router.put("/favorites/{media_type}/{tmdb_id}")
def add_favorite(
    request: Request,
    media_type: Literal["movie", "tv"],
    tmdb_id: int,
    item: FavoriteItem,
):
    owner = user_id(request)
    verify_origin(request)

    if item.id != tmdb_id or item.media_type != media_type:
        raise HTTPException(400, "Invalid favorite identity")

    metadata = (
        item.model_dump()
        if hasattr(item, "model_dump")
        else item.dict()
    )

    # Only retain images from the existing metadata provider.
    for field in ("poster", "backdrop"):
        url = metadata.get(field)
        if url and not url.startswith("https://image.tmdb.org/"):
            metadata[field] = None

    # Provider logos are not necessary for a saved snapshot.
    metadata["providers"] = []

    try:
        FavoritesStore().add(owner, metadata)
    except (sqlite3.Error, OSError):
        raise HTTPException(503, "Favorites unavailable")

    return {"favorite": True}


@router.delete("/favorites/{media_type}/{tmdb_id}")
def remove_favorite(
    request: Request,
    media_type: Literal["movie", "tv"],
    tmdb_id: int,
):
    owner = user_id(request)
    verify_origin(request)

    try:
        FavoritesStore().remove(owner, media_type, tmdb_id)
    except (sqlite3.Error, OSError):
        raise HTTPException(503, "Favorites unavailable")

    return {"favorite": False}
