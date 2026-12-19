import { useConfirm } from "../ConfirmDialog";
import dinosaurLogo from "../dinosaur.svg";
import CsfdRatingLink from "./CsfdRatingLink";
import FileTechnicalMetadata from "./FileTechnicalMetadata";
import { detectQuality } from "../fileQuality";
import { sanitizeMediaTitle } from "../mediaTitle";
import RatingLogos from "./RatingLogos";
import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import { authFetch } from "../authFetch";
import DinoSelect from "../DinoSelect";
import { safeThumbnail } from "../safeThumbnail";
import SeriesLibraryStatus from "./SeriesLibraryStatus";
import type {
  CollectionDetail,
  CollectionRef,
  MediaItem,
  PersonSummary,
} from "./types";

type Details = MediaItem & {
  runtime?: number;
  imdb_id?: string;
  watch_url?: string;
  trailer_url?: string | null;
  local_title?: string | null;
  number_of_seasons?: number;
  number_of_episodes?: number;
  seasons?: {
    number: number;
    name: string;
    episodes: number;
    air_date: string | null;
  }[];
  collection?: CollectionRef | null;
  directors?: PersonSummary[];
  cast?: PersonSummary[];
  recommendations?: MediaItem[];
};

type Provider = "fastshare" | "webshare";

type Library = "movies" | "series" | "downloads";

type DownloadSelection = {
  key: string;
  query: string;
  library: Library;
  title: string;
  season: string;
  episode: string;
};

type FileResult = {
  provider: Provider;
  id: string;
  filename: string;
  size: number;
  resolution: string | null;
  duration: string | null;
  thumbnail: string | null;
  password_protected: boolean;
};

type SearchResponse = {
  query: string;
  total: number;
  results: FileResult[];
  sources: Record<string, {
    status: string;
    total: number;
  }>;
};

const FILE_PAGE_SIZE = 8;

const RESOLUTION_ORDER = [
  "4320p", "2160p", "1080p", "720p", "576p", "480p", "360p",
];

const CZ_SK_PATTERN =
  /(?:^|[^a-z0-9])(?:cz(?:dab|dub|sub|tit|sk)?|sk(?:dab|dub|sub|tit|cz)?|cze|ces|czech|svk|slo|slovak|dabing|titulky)(?:$|[^a-z0-9])/i;

function hasCzSkCue(filename: string): boolean {
  return CZ_SK_PATTERN.test(filename);
}

function resolutionLabel(value: string): string {
  if (value === "2160p") return "4K 2160p";
  if (value === "4320p") return "8K 4320p";
  return value;
}

const SOURCE_NAMES: Record<Provider, string> = {
  fastshare: "FastShare",
  webshare: "Webshare",
};

function FilePreview({
  file,
  media,
}: {
  file: FileResult;
  media: MediaItem;
}) {
  const [failed, setFailed] = useState(false);

  const thumbnail = failed
    ? undefined
    : safeThumbnail(file.thumbnail, file.provider);

  const artwork = media.backdrop || media.poster;
  const url = thumbnail || artwork;

  return (
    <div className="cinema-file-preview">
      {url && (
        <img
          src={url}
          alt=""
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onError={() => setFailed(true)}
        />
      )}

      <small>
        {thumbnail ? "FILE PREVIEW" : "TITLE ARTWORK"}
      </small>
    </div>
  );
}

function initialSearchQuery(item: MediaItem): string {
  const title = item.title.trim();
  const year = String(item.year ?? "");

  if (
    item.media_type !== "movie" ||
    !/^[0-9]{4}$/.test(year)
  ) {
    return title;
  }

  const alreadyIncluded = new RegExp(
    `(?:^|\\D)${year}(?:\\D|$)`
  ).test(title);

  if (alreadyIncluded) return title;

  const query = `${title} ${year}`;

  return query.length <= 200 ? query : title;
}

function personInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function formatSize(bytes: number) {
  if (bytes >= 1024 ** 3) {
    return `${(bytes / 1024 ** 3).toFixed(2)} GiB`;
  }

  return `${(bytes / 1024 ** 2).toFixed(0)} MiB`;
}

async function request<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const response = await authFetch(path, options);
  const data = await response.json();

  if (!response.ok) {
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : `HTTP ${response.status}`
    );
  }

  return data;
}

export default function MovieDetail({
  item,
  owned = false,
  library = null,
  jellyfinUrl = null,
  favoriteAction = null,
  onBack,
  onOpenTitle,
  onOpenPerson,
}: {
  item: MediaItem;
  owned?: boolean;
  library?: Set<string> | null;
  jellyfinUrl?: string | null;
  favoriteAction?: ReactNode;
  onBack: () => void;
  onOpenTitle?: (next: MediaItem) => void;
  onOpenPerson?: (personId: number, name: string) => void;
}) {
  const confirm = useConfirm();

  const [detail, setDetail] =
    useState<Details | null>(null);

  const [collectionData, setCollectionData] =
    useState<CollectionDetail | null>(null);

  const [csfd, setCsfd] = useState<{
    key: string;
    csfd_rating: number | null;
    csfd_id?: number | null;
    csfd_url?: string | null;
  } | null>(null);

  const csfdKey = `${item.media_type}:${item.id}`;

  const currentCsfd =
    csfd?.key === csfdKey ? csfd : null;

  const [detailError, setDetailError] = useState("");

  const [seasonFilter, setSeasonFilter] =
    useState("");

  const [episodeFilter, setEpisodeFilter] =
    useState("");

  const [searchInput, setSearchInput] =
    useState(() => initialSearchQuery(item));

  const [query, setQuery] =
    useState(() => initialSearchQuery(item));

  const [filePage, setFilePage] = useState(1);
  const fileToolbarRef = useRef<HTMLDivElement>(null);

  const [fileSort, setFileSort] =
    useState<"largest" | "smallest" | "default">(
      "largest"
    );

  const [source, setSource] =
    useState<"all" | Provider>("all");

  const [resolutionFilter, setResolutionFilter] =
    useState("All");

  const [czSkOnly, setCzSkOnly] = useState(false);

  const [result, setResult] =
    useState<SearchResponse | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);

  const [busy, setBusy] = useState<string | null>(null);

  const [selection, setSelection] =
    useState<DownloadSelection | null>(null);

  const [selectionError, setSelectionError] =
    useState("");

  const [messages, setMessages] =
    useState<Record<string, string>>({});

  const [queued, setQueued] =
    useState<Set<string>>(new Set());

  useEffect(() => {
    const controller = new AbortController();

    async function load() {
      try {
        const data = await request<Details>(
          `/api/discover/details/${item.media_type}/${item.id}`,
          { signal: controller.signal }
        );

        if (controller.signal.aborted) return;

        setDetail(data);

      } catch {
        if (!controller.signal.aborted) {
          setDetailError("Additional metadata unavailable.");
        }
        return;
      }

      try {
        const data = await request<{
          csfd_rating: number | null;
          csfd_id?: number | null;
          csfd_url?: string | null;
        }>(
          `/api/discover/ratings/csfd/${item.media_type}/${item.id}?refresh=true`,
          { signal: controller.signal }
        );

        const rating = data.csfd_rating;

        if (!controller.signal.aborted) {
          setCsfd({
            key: `${item.media_type}:${item.id}`,
            csfd_rating:
              typeof rating === "number" &&
              rating > 0 && rating <= 100
                ? rating
                : null,
            csfd_id: data.csfd_id,
            csfd_url: data.csfd_url,
          });
        }
      } catch {
        // Keep the rating unavailable.
      }
    }

    void load();

    return () => controller.abort();
  }, [item.id, item.media_type]);

  const collectionId = detail?.collection?.id ?? null;

  useEffect(() => {
    setCollectionData(null);

    if (!collectionId) return;

    const controller = new AbortController();

    request<CollectionDetail>(
      `/api/discover/collection/${collectionId}`,
      { signal: controller.signal }
    ).then(data => {
      if (!controller.signal.aborted) {
        setCollectionData(data);
      }
    }).catch(() => {});

    return () => controller.abort();
  }, [collectionId]);

  useEffect(() => {
    if (query.length < 2) {
      setLoading(false);
      return;
    }

    const controller = new AbortController();

    setLoading(true);
    setError("");
    setResult(null);

    const params = new URLSearchParams({
      query,
      limit: "100",
    });

    request<SearchResponse>(
      `/api/search/providers?${params}`,
      { signal: controller.signal }
    ).then(data => {
      if (!controller.signal.aborted) {
        setResult(data);
      }
    }).catch(err => {
      if (!controller.signal.aborted) {
        setError(String(err.message || err));
      }
    }).finally(() => {
      if (!controller.signal.aborted) {
        setLoading(false);
      }
    });

    return () => controller.abort();
  }, [query, revision]);

  function search(term: string) {
    const value = term.trim();

    if (value.length < 2) return;

    setSelection(null);
    setSelectionError("");
    setSearchInput(value);
    setQuery(value);
    setSource("all");
    setResolutionFilter("All");
    setCzSkOnly(false);
    setFilePage(1);
    setResult(null);
    setLoading(true);
    setRevision(previous => previous + 1);
  }

  function chooseDownload(file: FileResult) {
    if (!result || busy) return;

    const episodeMatch = file.filename.match(
      /S([0-9]{1,3})E([0-9]{1,3})/i
    );

    const rawTitle = item.year
      ? `${item.title} (${item.year})`
      : item.title;

    setSelectionError("");

    setSelection({
      key: `${file.provider}:${file.id}`,
      query: result.query,
      library: item.media_type === "tv"
        ? "series" : "movies",
      title: sanitizeMediaTitle(rawTitle, true),
      season: episodeMatch?.[1]
        ? String(Number(episodeMatch[1])) : "",
      episode: episodeMatch?.[2]
        ? String(Number(episodeMatch[2])) : "",
    });
  }

  async function enqueue(file: FileResult) {
    const key = `${file.provider}:${file.id}`;

    if (
      !selection ||
      selection.key !== key ||
      busy ||
      queued.has(key) ||
      file.password_protected ||
      file.size <= 0
    ) return;

    const sanitizedTitle =
      selection.library === "downloads"
        ? null
        : sanitizeMediaTitle(selection.title);

    if (
      selection.library !== "downloads" &&
      (
        !sanitizedTitle ||
        sanitizedTitle.length > 180
      )
    ) {
      setSelectionError("Enter a valid media title.");
      return;
    }

    if (
      selection.library === "series" &&
      (
        !/^[0-9]{1,3}$/.test(selection.season) ||
        !/^[0-9]{1,3}$/.test(selection.episode) ||
        Number(selection.episode) < 1
      )
    ) {
      setSelectionError(
        "Enter a valid season and episode."
      );
      return;
    }

    const confirmed = await confirm({
      title: selection.library === "downloads"
        ? "Start download"
        : "Download & import",
      message: "Only queue files you have permission to download. Continue?",
      confirmLabel: selection.library === "downloads"
        ? "Download only"
        : "Download & import",
    });

    if (!confirmed) return;

    setSelectionError("");

    setBusy(key);

    try {
      await request("/api/downloads", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          query: selection.query,
          provider: file.provider,
          file_id: file.id,
          library: selection.library,
          title: sanitizedTitle,
          season: selection.library === "series"
            ? Number(selection.season) : null,
          episode: selection.library === "series"
            ? Number(selection.episode) : null,
        }),
      });

      setQueued(previous =>
        new Set([...previous, key])
      );

      setSelection(null);

      setMessages(previous => ({
        ...previous,
        [key]: "Added to download queue",
      }));

    } catch (err) {
      const message = err instanceof Error
        ? err.message
        : String(err);

      setSelectionError(message);
      setMessages(previous => ({
        ...previous,
        [key]: message,
      }));
    } finally {
      setBusy(null);
    }
  }

  const seasons = (detail?.seasons ?? [])
    .filter(season => season.number > 0)
    .sort((a, b) => a.number - b.number);

  const selectedSeason = seasons.find(
    season => String(season.number) === seasonFilter
  );

  function updateEpisodeQuery(
    season: string,
    episode: string
  ) {
    setSeasonFilter(season);
    setEpisodeFilter(episode);

    const seasonCode = season
      ? `S${season.padStart(2, "0")}`
      : "";

    const episodeCode = season && episode
      ? `E${episode.padStart(2, "0")}`
      : "";

    setSearchInput(
      `${item.title} ${seasonCode}${episodeCode}`.trim()
    );
  }

  const media = detail ?? item;

  const allResults = (result?.results ?? []).map(file => ({
    file,
    quality: detectQuality(file),
    czSk: hasCzSkCue(file.filename),
  }));

  const sourceEntries = allResults.filter(
    entry => source === "all" ||
      entry.file.provider === source
  );

  const availableResolutions = RESOLUTION_ORDER.filter(res =>
    sourceEntries.some(entry => entry.quality === res)
  );

  const effectiveResolution =
    resolutionFilter === "All" ||
    availableResolutions.includes(resolutionFilter)
      ? resolutionFilter
      : "All";

  const resolutionEntries = sourceEntries.filter(
    entry =>
      effectiveResolution === "All" ||
      entry.quality === effectiveResolution
  );

  const czSkCount = resolutionEntries.filter(
    entry => entry.czSk
  ).length;

  const files = resolutionEntries
    .filter(entry => !czSkOnly || entry.czSk)
    .map(entry => entry.file)
    .sort((a, b) => {
      if (fileSort === "largest") {
        return b.size - a.size;
      }

      if (fileSort === "smallest") {
        return a.size - b.size;
      }

      return 0;
    });

  const hasActiveFileFilters =
    source !== "all" ||
    effectiveResolution !== "All" ||
    czSkOnly;

  const safeJellyfinUrl =
    owned &&
    jellyfinUrl &&
    /^https?:\/\//i.test(jellyfinUrl)
      ? jellyfinUrl
      : null;

  const safeTrailerUrl =
    detail?.trailer_url &&
    /^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{6,32}$/.test(
      detail.trailer_url
    )
      ? detail.trailer_url
      : null;

  const safeImdbUrl =
    detail?.imdb_id &&
    /^tt\d{5,12}$/.test(detail.imdb_id)
      ? `https://www.imdb.com/title/${detail.imdb_id}/`
      : null;

  const pageCount = Math.max(
    1,
    Math.ceil(files.length / FILE_PAGE_SIZE)
  );

  const currentPage = Math.min(filePage, pageCount);

  const pageStart = (currentPage - 1) * FILE_PAGE_SIZE;

  const paginatedFiles = files.slice(
    pageStart,
    pageStart + FILE_PAGE_SIZE
  );

  function changeFilePage(next: number, scroll = false) {
    setFilePage(Math.max(1, Math.min(next, pageCount)));
    setSelection(null);
    setSelectionError("");

    if (scroll) {
      fileToolbarRef.current?.scrollIntoView({
        behavior: "auto",
        block: "start",
      });
    }
  }

  function renderPagination(position: "top" | "bottom") {
    if (pageCount <= 1) return null;

    return (
      <nav
        className={`cinema-file-pagination ${position}`}
        aria-label={`File results pagination ${position}`}
      >
        <span className="cinema-file-page-info">{files.length} RESULTS</span>

        <div className="cinema-file-page-controls">
          <button
            type="button"
            aria-label="Previous page"
            disabled={currentPage === 1 || !!busy}
            onClick={() => changeFilePage(
              currentPage - 1, position === "bottom"
            )}
          >
            <span aria-hidden="true">←</span>
            <span className="cinema-page-direction-label">
              Previous
            </span>
          </button>

          <DinoSelect
            ariaLabel="Result page"
            compact
            value={currentPage}
            disabled={!!busy}
            options={Array.from(
              { length: pageCount },
              (_, index) => index + 1
            ).map(number => ({
              value: String(number),
              label: `${number} / ${pageCount}`,
            }))}
            onChange={val => changeFilePage(
              Number(val),
              position === "bottom"
            )}
          />

          <button
            type="button"
            aria-label="Next page"
            disabled={currentPage === pageCount || !!busy}
            onClick={() => changeFilePage(
              currentPage + 1, position === "bottom"
            )}
          >
            <span className="cinema-page-direction-label">
              Next
            </span>
            <span aria-hidden="true">→</span>
          </button>
        </div>
      </nav>
    );
  }

  const runtime = detail?.runtime;

  return (
    <section className="cinema-page cinema-detail">

      <nav className="cinema-detail-nav">
        <button
          type="button"
          className="cinema-detail-back"
          onClick={onBack}
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M19 12H5" />
            <path d="m12 19-7-7 7-7" />
          </svg>
          <span>BACK TO CATALOG</span>
        </button>

        {favoriteAction}
      </nav>

      <section className="cinema-detail-hero">

        {media.backdrop && (
          <img
            className="cinema-detail-backdrop"
            src={media.backdrop}
            alt=""
          />
        )}

        <div className="cinema-detail-content">

          {media.poster && (
            <img
              className="cinema-detail-poster"
              src={media.poster}
              alt={media.title}
            />
          )}

          <div className="cinema-detail-description">
            <div className="cinema-detail-kicker">
              <small>
                {media.media_type === "movie"
                  ? "MOVIE"
                  : "TV SERIES"}
              </small>

              {owned && (
                <span className="cinema-detail-owned">
                  ✓ IN DINOCINEMA LIBRARY
                </span>
              )}
            </div>

            <h1>{media.title}</h1>

            {detail?.local_title && (
              <p className="cinema-detail-local-title">
                CZ/SK: {detail.local_title}
              </p>
            )}

            <p>
              {media.year}
              {!!runtime && ` · ${runtime} min`}
              {!!detail?.number_of_seasons &&
                ` · ${detail.number_of_seasons} seasons`}
            </p>

            <div className="cinema-detail-ratings">
              <RatingLogos
                tmdb={media.tmdb_rating}
                csfd={null}
              />

              <CsfdRatingLink
                title={media.title}
                rating={
                  currentCsfd?.csfd_rating
                  ?? media.csfd_rating
                }
                csfdId={
                  currentCsfd?.csfd_id
                  ?? item.csfd_id
                }
                csfdUrl={
                  currentCsfd?.csfd_url
                  ?? item.csfd_url
                }
              />
            </div>

            <p>{media.overview}</p>

            {(safeJellyfinUrl || safeTrailerUrl || safeImdbUrl) && (
              <div className="cinema-detail-links">
                {safeJellyfinUrl && (
                  <a
                    className="cinema-detail-link is-jellyfin"
                    href={safeJellyfinUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <img
                      src={dinosaurLogo}
                      alt=""
                      className="cinema-detail-dino-icon"
                      aria-hidden="true"
                    />
                    <span>WATCH IN DINOCINEMA</span>
                  </a>
                )}

                {safeTrailerUrl && (
                  <a
                    className="cinema-detail-link"
                    href={safeTrailerUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    ▶ TRAILER
                  </a>
                )}

                {safeImdbUrl && (
                  <a
                    className="cinema-detail-link is-imdb"
                    href={safeImdbUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    IMDb ↗
                  </a>
                )}
              </div>
            )}

            {detailError && (
              <small>{detailError}</small>
            )}
          </div>

          {((detail?.directors?.length ?? 0) > 0 ||
            (detail?.cast?.length ?? 0) > 0) && (
            <div className="cinema-credits-block">
              <div className="cinema-dossier-row">
                {(detail?.directors?.length ?? 0) > 0 && (
                  <div className="cinema-dossier-directors">
                    {detail!.directors!.map(person => (
                      <button
                        type="button"
                        key={`dir-${person.id}`}
                        className="cinema-dossier-card is-director"
                        disabled={!onOpenPerson}
                        onClick={() => onOpenPerson?.(person.id, person.name)}
                      >
                        <span className="cinema-dossier-avatar">
                          {person.profile ? (
                            <img
                              src={person.profile}
                              alt=""
                              loading="lazy"
                              decoding="async"
                            />
                          ) : (
                            <em>{personInitials(person.name)}</em>
                          )}
                        </span>
                        <span className="cinema-dossier-meta">
                          <small className="cinema-dossier-role is-director">
                            {media.media_type === "tv" ? "CREATOR" : "DIRECTOR"}
                          </small>
                          <strong>{person.name}</strong>
                        </span>
                      </button>
                    ))}
                  </div>
                )}

                {(detail?.cast?.length ?? 0) > 0 && (
                  <div className="cinema-dossier-cast">
                    {detail!.cast!.slice(0, 10).map(actor => (
                      <button
                        type="button"
                        key={`cast-${actor.id}`}
                        className="cinema-dossier-card"
                        title={
                          actor.character
                            ? `${actor.name} · ${actor.character}`
                            : actor.name
                        }
                        disabled={!onOpenPerson}
                        onClick={() => onOpenPerson?.(actor.id, actor.name)}
                      >
                        <span className="cinema-dossier-avatar">
                          {actor.profile ? (
                            <img
                              src={actor.profile}
                              alt=""
                              loading="lazy"
                              decoding="async"
                            />
                          ) : (
                            <em>{personInitials(actor.name)}</em>
                          )}
                        </span>
                        <span className="cinema-dossier-meta">
                          <strong>{actor.name}</strong>
                          {actor.character && (
                            <small className="cinema-dossier-role">
                              {actor.character}
                            </small>
                          )}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

        </div>
      </section>

      {collectionData && collectionData.parts.length > 1 && (
        <section className="cinema-detail-shelf">
          <div className="cinema-results-heading">
            <h2>{collectionData.name}</h2>
            <span>
              {library
                ? `${collectionData.parts.filter(p => library.has(p.key)).length} / ${collectionData.parts.length} IN LIBRARY`
                : `${collectionData.parts.length} FILMS`}
            </span>
          </div>

          <div className="cinema-horizontal-strip">
            {collectionData.parts.map(part => {
              const isCurrent = part.key === item.key;
              const isPartOwned = Boolean(library?.has(part.key));
              return (
                <button
                  type="button"
                  key={part.key}
                  className={
                    "cinema-strip-card" +
                    (isCurrent ? " is-current" : "")
                  }
                  disabled={isCurrent || !onOpenTitle}
                  onClick={() => onOpenTitle?.(part)}
                >
                  <div className="cinema-strip-poster">
                    {part.poster ? (
                      <img
                        src={part.poster}
                        alt=""
                        loading="lazy"
                        decoding="async"
                      />
                    ) : (
                      <span>NO POSTER</span>
                    )}
                    {isCurrent && (
                      <span className="cinema-strip-badge is-current">
                        VIEWING
                      </span>
                    )}
                    {!isCurrent && isPartOwned && (
                      <span className="cinema-strip-badge is-owned">
                        ✓ IN LIBRARY
                      </span>
                    )}
                  </div>
                  <div className="cinema-strip-info">
                    <strong title={part.title}>{part.title}</strong>
                    <small>
                      {part.year || "TBA"}
                      {part.tmdb_rating != null &&
                        ` · ${Math.round(part.tmdb_rating)}%`}
                      {part.csfd_rating != null &&
                        ` · ČSFD ${Math.round(part.csfd_rating)}%`}
                    </small>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      )}



      {item.media_type === "tv" && (
        <details className="cinema-filters cinema-library-status">
          <summary>
            <span>JELLYFIN LIBRARY STATUS</span>
          </summary>
            <SeriesLibraryStatus
              tmdbId={item.id}
              title={item.title}
              searchDisabled={loading || !!busy}
              onEpisodeSearch={(season, episode) => {
                const code =
                  `S${String(season).padStart(2, "0")}` +
                  `E${String(episode).padStart(2, "0")}`;

                search(`${item.title} ${code}`);
              }}
            />
        </details>
      )}

      <section className="cinema-detail-panel">

        <div className="cinema-results-heading">
          <h2>ON THE DINO MENU</h2>
          <span>
            {loading
              ? "SEARCHING..."
              : hasActiveFileFilters
                ? `${files.length} / ${allResults.length} RESULTS`
                : `${files.length} RESULTS`}
          </span>
        </div>

        {item.media_type === "tv" && (
          <div className="cinema-episode-selector">

            <h3>Find episodes</h3>

            <div className="cinema-episode-controls">

              <label>
                Season

                <DinoSelect
                  ariaLabel="Season"
                  value={seasonFilter}
                  disabled={!seasons.length || !!busy}
                  options={[
                    { value: "", label: "Select season" },
                    ...seasons.map(season => ({
                      value: String(season.number),
                      label: `Season ${String(season.number).padStart(2, "0")} · ${season.episodes} episodes`,
                    })),
                  ]}
                  onChange={val => updateEpisodeQuery(val, "")}
                />
              </label>

              <label>
                Episode

                <DinoSelect
                  ariaLabel="Episode"
                  value={episodeFilter}
                  disabled={!selectedSeason || !!busy}
                  options={[
                    { value: "", label: "All episodes" },
                    ...Array.from(
                      {
                        length: Math.min(
                          999,
                          selectedSeason?.episodes ?? 0
                        ),
                      },
                      (_, index) => index + 1
                    ).map(number => ({
                      value: String(number),
                      label: `Episode ${String(number).padStart(2, "0")}`,
                    })),
                  ]}
                  onChange={val => updateEpisodeQuery(seasonFilter, val)}
                />
              </label>



            </div>

            {!seasons.length && (
              <small>
                Season information is not available yet.
              </small>
            )}

          </div>
        )}

        <form
          className="cinema-search"
          onSubmit={event => {
            event.preventDefault();
            search(searchInput);
          }}
        >
          <input
            type="search"
            aria-label="Search available media"
            value={searchInput}
            maxLength={200}
            onChange={event =>
              setSearchInput(event.target.value)
            }
          />
          <button
            type="submit"
            disabled={loading || !!busy}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              aria-hidden="true"
              width="16"
              height="16"
            >
              <circle cx="11" cy="11" r="7" />
              <path d="m16 16 5 5" />
            </svg>
            <span>SEARCH</span>
          </button>
        </form>

        {detail?.local_title && (
          <div className="cinema-search-alt-row">
            {(() => {
              const localQuery = media.media_type === "movie" && media.year
                ? `${detail.local_title} ${media.year}`
                : detail.local_title;
              const enQuery = initialSearchQuery(media);
              const usingLocal = query.trim().toLowerCase() === localQuery.trim().toLowerCase();
              return (
                <button
                  type="button"
                  className="cinema-search-alt-btn"
                  disabled={loading || !!busy}
                  onClick={() => search(usingLocal ? enQuery : localQuery)}
                >
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <circle cx="11" cy="11" r="7" />
                    <path d="m16 16 5 5" />
                  </svg>
                  <span>
                    {usingLocal
                      ? `SEARCH EN: "${enQuery}"`
                      : `SEARCH CZ/SK: "${localQuery}"`}
                  </span>
                </button>
              );
            })()}
          </div>
        )}

        <div className="cinema-file-toolbar" ref={fileToolbarRef}>
        <nav className="cinema-categories">
          {(["all", "fastshare", "webshare"] as const)
            .map(value => (
              <button
                key={value}
                className={source === value ? "active" : ""}
                onClick={() => {
                  setSource(value);
                  setFilePage(1);
                }}
              >
                {value === "all"
                  ? "ALL SOURCES"
                  : SOURCE_NAMES[value]}
              </button>
            ))}
        </nav>

          <label className="cinema-file-sort">
            <span>Sort by</span>

            <DinoSelect
              ariaLabel="Sort files by size"
              compact
              value={fileSort}
              options={[
                { value: "largest", label: "Largest first" },
                { value: "smallest", label: "Smallest first" },
                { value: "default", label: "Default order" },
              ]}
              onChange={val => {
                setFileSort(val as "largest" | "smallest" | "default");
                setFilePage(1);
              }}
            />
          </label>
        </div>

        {sourceEntries.length > 0 &&
          (availableResolutions.length > 0 || czSkCount > 0 || czSkOnly) && (
          <div
            className="cinema-file-quick-filters"
            aria-label="Filter available media"
          >
            {availableResolutions.length > 0 && (
              <div className="cinema-quick-filter-group">
                {["All", ...availableResolutions].map(value => (
                  <button
                    type="button"
                    key={value}
                    className={
                      effectiveResolution === value ? "active" : ""
                    }
                    aria-pressed={effectiveResolution === value}
                    onClick={() => {
                      setResolutionFilter(value);
                      setFilePage(1);
                    }}
                  >
                    {value === "All" ? "ALL" : resolutionLabel(value)}
                  </button>
                ))}
              </div>
            )}

            <div className="cinema-quick-filter-lang-row">
              <button
                type="button"
                className={
                  "cinema-quick-filter-lang" +
                  (czSkOnly ? " active" : "")
                }
                aria-pressed={czSkOnly}
                disabled={!czSkOnly && czSkCount === 0}
                onClick={() => {
                  setCzSkOnly(previous => !previous);
                  setFilePage(1);
                }}
              >
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M11 5 6 9H2v6h4l5 4V5Z" />
                  <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
                  <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
                </svg>
                <span>CZ/SK Dabing</span>
                <em className="cinema-quick-filter-count">
                  {czSkCount}
                </em>
              </button>
            </div>
          </div>
        )}

        {result && Object.entries(result.sources)
          .some(([, status]) => status.status !== "ok") && (
            <p className="cinema-note">
              Some sources are temporarily unavailable.
            </p>
        )}

        {error && (
          <div className="cinema-error">
            {error}
            <button onClick={() => search(query)}>
              RETRY
            </button>
          </div>
        )}

        {!loading && !error && files.length === 0 && (
          allResults.length > 0 && hasActiveFileFilters ? (
            <div className="cinema-file-empty-filtered">
              <p>No files match the active filters.</p>
              <button
                type="button"
                onClick={() => {
                  setSource("all");
                  setResolutionFilter("All");
                  setCzSkOnly(false);
                  setFilePage(1);
                }}
              >
                RESET FILTERS
              </button>
            </div>
          ) : (
            <p>No matching files found.</p>
          )
        )}

        {renderPagination("top")}

        <div className="cinema-file-results">
          {paginatedFiles.map(file => {
            const key = `${file.provider}:${file.id}`;
            const quality = detectQuality(file);
            const selected = selection?.key === key
              ? selection : null;

            const downloadLabel = queued.has(key)
              ? "QUEUED"
              : file.password_protected
                ? "LOCKED"
                : busy === key
                  ? "ADDING..."
                  : "DOWNLOAD";


            return (
              <FileTechnicalMetadata
                key={key}
                provider={file.provider}
                fileId={file.id}
                filename={file.filename}
                locked={file.password_protected}
                quality={quality}
                duration={file.duration}
              >
              {(summary, technicalDetails) => (
              <article className="cinema-file">

                <FilePreview
                  key={`${key}:${file.thumbnail || ""}`}
                  file={file}
                  media={media}
                />

                <div className="cinema-file-info">
                  <details
                  className="cinema-filename"
                  key={file.filename}
                >
                  <summary title={file.filename}>
                    <strong>{file.filename}</strong>
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <path d="m6 9 6 6 6-6" />
                    </svg>
                  </summary>
                </details>

                  <div className="cinema-file-meta">
                    <span
                      className={`cinema-file-provider is-${file.provider}`}
                    >
                      {SOURCE_NAMES[file.provider]}
                    </span>
                    <span>{formatSize(file.size)}</span>
                    {summary}
                  </div>

                  {messages[key] && (
                    <small>{messages[key]}</small>
                  )}
                </div>

                <button
                  type="button"
                  className="cinema-primary cinema-file-download"
                  aria-label={downloadLabel}
                  title={downloadLabel}
                  disabled={
                    !!busy ||
                    queued.has(key) ||
                    file.password_protected ||
                    file.size <= 0
                  }
                  onClick={() => chooseDownload(file)}
                >
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    {queued.has(key) ? (
                      <path d="m5 12 4 4L19 6" />
                    ) : file.password_protected ? (
                      <>
                        <rect x="5" y="10"
                          width="14" height="11" rx="2" />
                        <path d="M8 10V7a4 4 0 0 1 8 0v3" />
                      </>
                    ) : busy === key ? (
                      <path d="M5 12h1m6 0h1m6 0h1" />
                    ) : (
                      <>
                        <path d="M12 3v12" />
                        <path d="m7 10 5 5 5-5" />
                        <path d="M4 16v5h16v-5" />
                      </>
                    )}
                  </svg>
                  <span>{downloadLabel}</span>
                </button>

                {technicalDetails}

                {selected && (
                  <form
                    className="cinema-import-form"
                    onSubmit={event => {
                      event.preventDefault();
                      void enqueue(file);
                    }}
                  >
                    <h3>ADD TO LIBRARY</h3>

                    <label>
                      Destination library
                      <DinoSelect
                        ariaLabel="Destination library"
                        value={selected.library}
                        disabled={!!busy}
                        options={[
                          { value: "movies", label: "Movies" },
                          { value: "series", label: "TV Series" },
                          { value: "downloads", label: "Downloads only" },
                        ]}
                        onChange={val => {
                          setSelectionError("");
                          setSelection({
                            ...selected,
                            library: val as Library,
                          });
                        }}
                      />
                    </label>

                    {selected.library !== "downloads" && (
                      <label>
                        Media title
                        <input
                          required
                          maxLength={180}
                          disabled={!!busy}
                          value={selected.title}
                          onChange={event => {
                            setSelectionError("");
                            setSelection({
                              ...selected,
                              title: event.target.value,
                            });
                          }}
                        />
                      </label>
                    )}

                    {selected.library === "series" && (
                      <div className="cinema-import-episode">
                        <label>
                          Season
                          <input
                            type="number"
                            min={0}
                            max={999}
                            required
                            disabled={!!busy}
                            value={selected.season}
                            onChange={event => setSelection({
                              ...selected,
                              season: event.target.value,
                            })}
                          />
                        </label>

                        <label>
                          Episode
                          <input
                            type="number"
                            min={1}
                            max={999}
                            required
                            disabled={!!busy}
                            value={selected.episode}
                            onChange={event => setSelection({
                              ...selected,
                              episode: event.target.value,
                            })}
                          />
                        </label>
                      </div>
                    )}

                    <p className="cinema-import-note">
                      {selected.library === "downloads"
                        ? "Save without automatic library import."
                        : "Automatically import into Jellyfin after download."}
                    </p>

                    {selectionError && (
                      <p className="cinema-error" role="alert">
                        {selectionError}
                      </p>
                    )}

                    <div className="cinema-filter-actions">
                      <button
                        type="button"
                        disabled={!!busy}
                        onClick={() => setSelection(null)}
                      >
                        CANCEL
                      </button>

                      <button
                        type="submit"
                        className="cinema-primary"
                        disabled={!!busy}
                      >
                        {busy === key
                          ? "ADDING..."
                          : (selected.library === "downloads"
                          ? "DOWNLOAD ONLY"
                          : "DOWNLOAD & IMPORT")}
                      </button>
                    </div>
                  </form>
                )}

              </article>
              )}
              </FileTechnicalMetadata>
            );
          })}
        </div>

        {renderPagination("bottom")}
      </section>

      {(detail?.recommendations?.length ?? 0) > 0 && (
        <section className="cinema-detail-shelf">
          <div className="cinema-results-heading">
            <h2>MORE LIKE THIS</h2>
            <span>{detail!.recommendations!.length} RECOMMENDATIONS</span>
          </div>

          <div className="cinema-horizontal-strip">
            {detail!.recommendations!.map(rec => {
              const isRecOwned = Boolean(library?.has(rec.key));
              return (
                <button
                  type="button"
                  key={rec.key}
                  className="cinema-strip-card"
                  disabled={!onOpenTitle}
                  onClick={() => onOpenTitle?.(rec)}
                >
                  <div className="cinema-strip-poster">
                    {rec.poster ? (
                      <img
                        src={rec.poster}
                        alt=""
                        loading="lazy"
                        decoding="async"
                      />
                    ) : (
                      <span>NO POSTER</span>
                    )}
                    {isRecOwned && (
                      <span className="cinema-strip-badge is-owned">
                        ✓ IN LIBRARY
                      </span>
                    )}
                  </div>
                  <div className="cinema-strip-info">
                    <strong title={rec.title}>{rec.title}</strong>
                    <small>
                      {rec.year || "—"}
                      {rec.tmdb_rating != null &&
                        ` · ${Math.round(rec.tmdb_rating)}%`}
                      {rec.csfd_rating != null &&
                        ` · ČSFD ${Math.round(rec.csfd_rating)}%`}
                    </small>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      )}

    </section>
  );
}
