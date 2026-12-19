"""Shared quality scoring and metadata extraction helpers for DinoCinema."""

EXCLUDED_TV_GENRES = frozenset({
    10763,  # News
    10764,  # Reality
    10766,  # Soap
    10767,  # Talk
})

BAYESIAN_PRIOR_MEAN = {
    "movie": 6.5,
    "tv": 6.8,
}

BAYESIAN_MIN_VOTES = {
    "movie": 250.0,
    "tv": 100.0,
}

CURATED_MIN_VOTES = {
    "movie": 50,
    "tv": 25,
}

CZ_SK_LANGUAGES = frozenset({"cs", "sk"})


def bayesian_score(vote_average, vote_count, media_type="movie"):
    """Compute IMDb-style Bayesian weighted rating on a 0-10 scale."""
    try:
        votes = int(vote_count or 0)
        rating = float(vote_average) if vote_average is not None else 0.0
    except (TypeError, ValueError):
        return 0.0

    if votes <= 0 or rating <= 0:
        return 0.0

    prior_m = BAYESIAN_MIN_VOTES.get(media_type, 250.0)
    prior_c = BAYESIAN_PRIOR_MEAN.get(media_type, 6.5)

    return round(
        (votes / (votes + prior_m)) * rating
        + (prior_m / (votes + prior_m)) * prior_c,
        4,
    )


def extract_title_columns(item, media_type):
    """Extract normalized indexable columns from a TMDB title payload."""
    date_field = "release_date" if media_type == "movie" else "first_air_date"
    raw_date = str(item.get(date_field) or "")
    try:
        release_year = int(raw_date[:4]) if len(raw_date) >= 4 else 0
    except ValueError:
        release_year = 0

    try:
        vote_average = float(item.get("vote_average") or 0.0)
    except (TypeError, ValueError):
        vote_average = 0.0

    try:
        vote_count = int(item.get("vote_count") or 0)
    except (TypeError, ValueError):
        vote_count = 0

    try:
        popularity = float(item.get("popularity") or 0.0)
    except (TypeError, ValueError):
        popularity = 0.0

    original_language = str(item.get("original_language") or "").lower()[:8]
    has_poster = 1 if item.get("poster_path") else 0
    weighted = bayesian_score(vote_average, vote_count, media_type)

    genre_ids = item.get("genre_ids") or []
    is_excluded_tv = 0
    if media_type == "tv" and isinstance(genre_ids, list):
        if any(g in EXCLUDED_TV_GENRES for g in genre_ids):
            is_excluded_tv = 1

    return (
        vote_average,
        vote_count,
        popularity,
        release_year,
        original_language,
        has_poster,
        weighted,
        is_excluded_tv,
    )
