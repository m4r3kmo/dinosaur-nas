type Props = {
  title: string;
  rating?: number | null;
  csfdId?: number | null;
  csfdUrl?: string | null;
};

export default function CsfdRatingLink({
  title,
  rating,
  csfdId,
  csfdUrl,
}: Props) {
  let id = /^[1-9][0-9]*$/.test(String(csfdId ?? ""))
    ? String(csfdId)
    : null;

  if (!id && csfdUrl) {
    try {
      const url = new URL(csfdUrl);

      if (
        url.protocol === "https:" &&
        ["www.csfd.cz", "csfd.cz"].includes(url.hostname)
      ) {
        id = url.pathname.match(
          /^\/film\/([1-9][0-9]*)(?:[-/]|$)/
        )?.[1] ?? null;
      }
    } catch {
      // Fall back to CSFD search.
    }
  }

  const href = id
    ? `https://www.csfd.cz/film/${id}/`
    : `https://www.csfd.cz/hledat/?q=${encodeURIComponent(title)}`;

  const validRating =
    typeof rating === "number" &&
    rating > 0 &&
    rating <= 100;

  return (
    <a
      className="cinema-rating cinema-rating-csfd cinema-csfd-link"
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={id ? "View on ČSFD" : "Search on ČSFD"}
      aria-label={`${id ? "View" : "Search"} ${title} on ČSFD`}
      onClick={event => event.stopPropagation()}
    >
      <span className="cinema-score-csfd-logo">
        ČSFD
      </span>

      {validRating && (
        <span className="cinema-score-value">
          {Math.round(rating!)}<small>%</small>
        </span>
      )}

      <svg
        className="cinema-csfd-external"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M13 5h6v6M19 5l-9 9" />
        <path d="M19 13v6H5V5h6" />
      </svg>
    </a>
  );
}
