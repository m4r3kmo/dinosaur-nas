import tmdbLogo from "./tmdb-logo.svg";

function valid(value: number | null | undefined) {
  return typeof value === "number" &&
    Number.isFinite(value) &&
    value > 0 && value <= 100;
}

export default function RatingLogos({
  tmdb,
  csfd,
}: {
  tmdb?: number | null;
  csfd?: number | null;
}) {
  if (!valid(tmdb) && !valid(csfd)) return null;

  return (
    <span className="cinema-inline-scores">
      {valid(tmdb) && (
        <span className="cinema-inline-score cinema-unified-score">
          <img src={tmdbLogo} alt="TMDB" />
          <strong>{Math.round(tmdb!)}<small>%</small></strong>
        </span>
      )}

      {valid(csfd) && (
        <span
          className="cinema-inline-score cinema-unified-score"
          title="ČSFD rating provided by CZDB"
        >
          <span className="cinema-score-csfd-logo">
            ČSFD
          </span>
          <strong>{Math.round(csfd!)}<small>%</small></strong>
        </span>
      )}
    </span>
  );
}
