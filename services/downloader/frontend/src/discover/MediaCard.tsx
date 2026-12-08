import { FavoriteButton } from "./Favorites";
import type { MediaItem } from "./types";
import useCsfdRating from "./useCsfdRating";
import RatingLogos from "./RatingLogos";

export default function MediaCard({
  item,
  onSelect,
  libraryMatch,
}: {
  item: MediaItem;
  onSelect: (item: MediaItem) => void;
  libraryMatch: boolean | null;
}) {
  const { cardRef, result: csfd } =
    useCsfdRating(item.media_type, item.id);

  const streaming = !!item.streaming_additions?.length;

  const releaseLabel = streaming
    ? "NEW ON STREAMING"
    : item.release_kind === "new_season"
      ? `NEW SEASON / S${String(
          item.season_number ?? 0
        ).padStart(2, "0")}`
      : item.media_type === "movie"
        ? "NEW MOVIE"
        : "NEW SERIES";

  return (
    <div className="cinema-favorite-card-wrap">
    <button
      type="button"
      ref={cardRef}
      className="cinema-radar-card"
      onClick={() => onSelect(item)}
      aria-label={`Open ${item.title}`}
    >
      <span className="cinema-radar-poster">
        {item.poster ? (
          <img
            src={item.poster}
            alt={item.title}
            loading="lazy"
            decoding="async"
          />
        ) : (
          <span className="cinema-radar-no-poster">
            NO POSTER
          </span>
        )}

        {libraryMatch === true && (
          <span className="cinema-radar-owned">
            {item.media_type === "movie"
              ? "✓ IN LIBRARY"
              : "✓ SERIES FOUND"}
          </span>
        )}
      </span>

      <span className="cinema-radar-body">
        <strong
          className="cinema-radar-title"
          title={item.title}
        >
          {item.title}
        </strong>

        <span className="cinema-radar-year">
          {item.year || "—"}
          {" · "}
          {item.media_type === "movie"
            ? "Movie" : "TV Series"}
        </span>

        <span
          className={`cinema-radar-release ${
            streaming ? "streaming" :
            item.release_kind === "new_season"
              ? "season" : ""
          }`}
        >
          {releaseLabel}
        </span>

        <span className="cinema-radar-date">
          {streaming && item.detected_at
            ? `Detected ${new Date(
                item.detected_at
              ).toLocaleDateString("sk-SK")}`
            : item.release_date || item.year || "—"}
        </span>

        <span className="cinema-radar-providers">
          {item.providers.map(provider => (
            provider.logo ? (
              <img
                key={provider.id}
                src={provider.logo}
                alt={provider.name}
                title={provider.name}
                loading="lazy"
              />
            ) : (
              <small key={provider.id}>
                {provider.name}
              </small>
            )
          ))}
        </span>

        <RatingLogos
          tmdb={item.tmdb_rating}
          csfd={csfd?.csfd_rating ?? item.csfd_rating}
        />
      </span>
    </button>

    <FavoriteButton item={{
      ...item,
      csfd_rating: csfd?.csfd_rating ?? item.csfd_rating,
    }} />

    </div>
  );
}
