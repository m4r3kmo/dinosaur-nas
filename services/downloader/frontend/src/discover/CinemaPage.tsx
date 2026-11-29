import { useEffect, useRef, useState } from "react";
import { authFetch } from "../authFetch";

import DiscoverPage from "./DiscoverPage";
import GenreFilter from "./GenreFilter";
import MovieDetail from "./MovieDetail";

import dinosaurLogo from "../dinosaur.svg";
import tmdbLogo from "./tmdb-logo.svg";

import type {
  MediaItem,
  ProviderResponse,
  GenreOption,
  GenreResponse,
} from "./types";

import "./cinema.css";

type Mode =
  | "popular"
  | "trending"
  | "top_rated"
  | "newest"
  | "search";

type LegacyMode = "releases" | "streaming";

type Filters = {
  platform: string;
  genres: string[];
  rating: number;
  votes: number;
  yearFrom: string;
  yearTo: string;
  language: string;
  hideOwned: boolean;
};

type BrowseResponse = {
  items: MediaItem[];
  page: number;
  count: number;
  total_results: number;
  total_pages: number;
  has_more: boolean;
};

const DEFAULT_FILTERS: Filters = {
  platform: "global",
  genres: [],
  rating: 50,
  votes: 0,
  yearFrom: "",
  yearTo: "",
  language: "",
  hideOwned: false,
};

const CATEGORIES: { value: Mode; label: string }[] = [
  { value: "popular", label: "Popular" },
  { value: "trending", label: "Trending" },
  { value: "top_rated", label: "Top Rated" },
  { value: "newest", label: "Newest" },
];

const LANGUAGES = [
  ["", "All languages"],
  ["en", "English"],
  ["sk", "Slovak"],
  ["cs", "Czech"],
  ["de", "German"],
  ["fr", "French"],
  ["es", "Spanish"],
  ["it", "Italian"],
  ["ko", "Korean"],
  ["ja", "Japanese"],
];

const STORAGE_KEY = "dinocinema.catalog.filters.v1";

function loadFilters(): Filters {
  try {
    const saved = JSON.parse(
      localStorage.getItem(STORAGE_KEY) || "{}"
    );

    return {
      ...DEFAULT_FILTERS,
      ...saved,
      genres: Array.isArray(saved.genres)
        ? saved.genres.filter(
            (x: unknown) => typeof x === "string"
          )
        : [],
    };
  } catch {
    return { ...DEFAULT_FILTERS };
  }
}

async function request<T>(
  path: string,
  signal: AbortSignal
): Promise<T> {
  const response = await authFetch(
    `/api/discover/${path}`,
    { signal }
  );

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

export default function CinemaPage({
  onBack,
}: {
  onBack: () => void;
  onSearch: (item: MediaItem) => void;
}) {
  const [selected, setSelected] =
    useState<MediaItem | null>(null);

  function openTitle(item: MediaItem) {
    setSelected(item);
    window.scrollTo(0, 0);
  }

  const [kind, setKind] =
    useState<"movie" | "tv">("movie");

  const [mode, setMode] =
    useState<Mode>("popular");

  const [legacy, setLegacy] =
    useState<LegacyMode | null>(null);

  const [applied, setApplied] =
    useState<Filters>(loadFilters);

  const [draft, setDraft] =
    useState<Filters>(applied);

  const [searchInput, setSearchInput] = useState("");
  const [query, setQuery] = useState("");

  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);

  const [items, setItems] = useState<MediaItem[]>([]);
  const [result, setResult] =
    useState<BrowseResponse | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [filterError, setFilterError] = useState("");

  const [providers, setProviders] =
    useState<ProviderResponse | null>(null);

  const [genres, setGenres] =
    useState<GenreOption[]>([]);

  const [library, setLibrary] =
    useState<Set<string> | null>(null);

  const filterPanel = useRef<HTMLDetailsElement>(null);

  const supportsFilters =
    mode !== "trending" && mode !== "search";

  useEffect(() => {
    const controller = new AbortController();

    request<ProviderResponse>(
      "providers", controller.signal
    ).then(data => {
      if (!controller.signal.aborted) setProviders(data);
    }).catch(() => {});

    request<GenreResponse>(
      "genres", controller.signal
    ).then(data => {
      if (!controller.signal.aborted) setGenres(data.genres);
    }).catch(() => {});

    request<{ keys: string[] }>(
      "library", controller.signal
    ).then(data => {
      if (!controller.signal.aborted) {
        setLibrary(new Set(data.keys));
      }
    }).catch(() => {});

    return () => controller.abort();
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify(applied)
      );
    } catch {
      // Catalog remains usable without browser storage.
    }
  }, [applied]);

  const params = new URLSearchParams({
    media_type: kind,
    mode,
    page: String(page),
  });

  if (mode === "search") {
    params.set("query", query);
  }

  if (supportsFilters) {
    params.set(
      "scope",
      applied.platform === "global"
        ? "global"
        : "streaming"
    );

    if (/^\d+$/.test(applied.platform)) {
      params.set("provider_id", applied.platform);
    }

    params.set("min_rating", String(applied.rating));
    params.set("min_votes", String(applied.votes));
    params.set("genres", applied.genres.join(","));

    if (applied.yearFrom) {
      params.set("year_from", applied.yearFrom);
    }

    if (applied.yearTo) {
      params.set("year_to", applied.yearTo);
    }

    if (applied.language) {
      params.set("original_language", applied.language);
    }
  }

  const requestKey = params.toString();

  useEffect(() => {
    if (legacy) return;

    const controller = new AbortController();

    setLoading(true);
    setError("");

    request<BrowseResponse>(
      `browse?${requestKey}`,
      controller.signal
    ).then(data => {
      if (controller.signal.aborted) return;

      setResult(data);

      setItems(previous => {
        const merged = new Map<string, MediaItem>();

        for (const item of page === 1
          ? data.items
          : [...previous, ...data.items]) {
          merged.set(item.key, item);
        }

        return Array.from(merged.values());
      });

    }).catch(err => {
      if (!controller.signal.aborted) {
        setError(String(err.message || err));
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });

    return () => controller.abort();
  }, [requestKey, page, revision, legacy]);

  function restartCatalog() {
    setPage(1);
    setItems([]);
    setResult(null);
    setLoading(true);
    setError("");
    setRevision(value => value + 1);
  }

  function chooseMode(next: Mode) {
    setMode(next);
    setQuery("");
    setSearchInput("");
    restartCatalog();
  }

  function chooseKind(next: "movie" | "tv") {
    if (next === kind) return;

    const nextFilters = {
      ...applied,
      genres: [],
      platform: "global",
    };

    setKind(next);
    setApplied(nextFilters);
    setDraft(nextFilters);

    restartCatalog();
  }

  function updateDraft<K extends keyof Filters>(
    key: K, value: Filters[K]
  ) {
    setDraft(current => ({
      ...current,
      [key]: value,
    }));
  }

  function applyFilters() {
    const validYear = (value: string) =>
      !value || (
        /^\d{4}$/.test(value) &&
        Number(value) >= 1880 &&
        Number(value) <= 2100
      );

    if (
      !validYear(draft.yearFrom) ||
      !validYear(draft.yearTo) ||
      (
        draft.yearFrom &&
        draft.yearTo &&
        Number(draft.yearFrom) > Number(draft.yearTo)
      )
    ) {
      setFilterError("Select a valid year range.");
      return;
    }

    setFilterError("");
    setApplied({ ...draft });

    if (filterPanel.current) {
      filterPanel.current.open = false;
    }

    restartCatalog();
  }

  function resetFilters() {
    setDraft({ ...DEFAULT_FILTERS });
    setApplied({ ...DEFAULT_FILTERS });
    setFilterError("");
    restartCatalog();
  }

  function classics() {
    const filters = {
      ...applied,
      yearFrom: "1980",
      yearTo: "1999",
    };

    setApplied(filters);
    setDraft(filters);
    setMode("top_rated");
    setQuery("");
    setSearchInput("");

    restartCatalog();
  }

  const visibleItems = items.filter(item =>
    !(
      applied.hideOwned &&
      item.media_type === "movie" &&
      library?.has(item.key)
    )
  );

  const hero = mode !== "search"
    ? visibleItems.find(item => item.backdrop)
    : undefined;

  const activeFilters = (
    supportsFilters
      ? [
          applied.platform !== "global",
          applied.genres.length > 0,
          applied.rating !== 50,
          applied.votes > 0,
          !!applied.yearFrom,
          !!applied.yearTo,
          !!applied.language,
        ].filter(Boolean).length
      : 0
  ) + Number(applied.hideOwned);

  const heading = mode === "search"
    ? `Search results for "${query}"`
    : CATEGORIES.find(item => item.value === mode)?.label
      || "Discover";

  if (selected) {
    return (
      <MovieDetail
        key={selected.key}
        item={selected}
        onBack={() => setSelected(null)}
        onDownloads={onBack}
      />
    );
  }

  if (legacy) {
    return (
      <DiscoverPage
        key={legacy}
        initialMode={legacy}
        onBack={() => setLegacy(null)}
        onSearch={openTitle}
      />
    );
  }

  return (
    <section className="cinema-page">

      <header className="cinema-header">
        <div className="cinema-brand">
          <img src={dinosaurLogo} alt="" />
          <div>
            <h1>DINOCINEMA_</h1>
            <small>YOUR PERSONAL CINEMA</small>
          </div>
        </div>

        <button
          className="cinema-downloads"
          onClick={onBack}
        >
          ↓ DOWNLOADS
        </button>
      </header>

      <nav className="cinema-media-navigation">
        <button
          className={kind === "movie" ? "active" : ""}
          onClick={() => chooseKind("movie")}
        >
          Movies
        </button>

        <button
          className={kind === "tv" ? "active" : ""}
          onClick={() => chooseKind("tv")}
        >
          TV Series
        </button>
      </nav>

      {hero && (
        <section className="cinema-hero">
          <img src={hero.backdrop!} alt="" />

          <div className="cinema-hero-content">
            <small>FEATURED TITLE</small>

            <h2>{hero.title}</h2>

            <div className="cinema-hero-meta">
              {hero.year}
              {hero.tmdb_rating != null &&
                ` · TMDB ${Math.round(hero.tmdb_rating)}%`}
            </div>

            <p>{hero.overview}</p>

            <button
              className="cinema-primary"
              onClick={() => openTitle(hero)}
            >
              EXPLORE TITLE →
            </button>
          </div>
        </section>
      )}

      <form
        className="cinema-search"
        onSubmit={event => {
          event.preventDefault();

          const value = searchInput.trim();

          if (value.length < 2) return;

          setQuery(value);
          setMode("search");
          restartCatalog();
        }}
      >
        <input
          type="search"
          aria-label="Search movies or TV series"
          placeholder="Find your next movie..."
          value={searchInput}
          maxLength={200}
          onChange={event =>
            setSearchInput(event.target.value)
          }
        />

        <button
          type="submit"
          disabled={searchInput.trim().length < 2}
        >
          SEARCH
        </button>
      </form>

      <nav className="cinema-categories">
        {CATEGORIES.map(category => (
          <button
            key={category.value}
            className={
              mode === category.value ? "active" : ""
            }
            onClick={() => chooseMode(category.value)}
          >
            {category.label}
          </button>
        ))}

        <button onClick={classics}>
          Classics
        </button>

        <button onClick={() => setLegacy("releases")}>
          New Releases
        </button>

        <button onClick={() => setLegacy("streaming")}>
          New on Streaming
        </button>
      </nav>

      <details
        ref={filterPanel}
        className="cinema-filters"
      >
        <summary>
          <span>☷ CATALOG FILTERS</span>
          <small>
            {activeFilters
              ? `${activeFilters} ACTIVE`
              : "DEFAULT"}
          </small>
        </summary>

        <div className="cinema-filter-content">

          {supportsFilters ? (
            <>
              <div className="cinema-filter-grid">

                <label>
                  Streaming platform

                  <select
                    value={draft.platform}
                    onChange={event =>
                      updateDraft(
                        "platform", event.target.value
                      )
                    }
                  >
                    <option value="global">
                      Entire movie database
                    </option>

                    <option value="streaming">
                      All streaming platforms
                    </option>

                    {providers?.[kind].map(platform => (
                      <option
                        key={platform.id}
                        value={platform.id}
                      >
                        {platform.name}
                      </option>
                    ))}
                  </select>
                </label>

                <GenreFilter
                  options={genres.filter(
                    genre => genre[kind].length > 0
                  )}
                  selected={draft.genres}
                  onChange={value =>
                    updateDraft("genres", value)
                  }
                  disabled={!genres.length}
                />

                <label>
                  Year from
                  <input
                    type="number"
                    min={1880}
                    max={2100}
                    placeholder="Any year"
                    value={draft.yearFrom}
                    onChange={event =>
                      updateDraft(
                        "yearFrom", event.target.value
                      )
                    }
                  />
                </label>

                <label>
                  Year to
                  <input
                    type="number"
                    min={1880}
                    max={2100}
                    placeholder="Any year"
                    value={draft.yearTo}
                    onChange={event =>
                      updateDraft(
                        "yearTo", event.target.value
                      )
                    }
                  />
                </label>

                <label>
                  Original language
                  <select
                    value={draft.language}
                    onChange={event =>
                      updateDraft(
                        "language", event.target.value
                      )
                    }
                  >
                    {LANGUAGES.map(([value, name]) => (
                      <option key={value} value={value}>
                        {name}
                      </option>
                    ))}
                  </select>
                </label>

                <label>
                  Minimum votes
                  <select
                    value={draft.votes}
                    onChange={event =>
                      updateDraft(
                        "votes", Number(event.target.value)
                      )
                    }
                  >
                    {[0, 50, 100, 200, 500, 1000, 5000]
                      .map(value => (
                        <option key={value} value={value}>
                          {value || "Any"}
                        </option>
                    ))}
                  </select>
                </label>

              </div>

              <label className="cinema-rating-control">
                <span>
                  Minimum TMDB rating
                  <strong>{draft.rating}%</strong>
                </span>

                <input
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  value={draft.rating}
                  onChange={event =>
                    updateDraft(
                      "rating", Number(event.target.value)
                    )
                  }
                />
              </label>
            </>
          ) : (
            <p className="cinema-note">
              Advanced filters are available in Popular,
              Top Rated and Newest.
            </p>
          )}

          <label className="cinema-checkbox">
            <input
              type="checkbox"
              checked={draft.hideOwned}
              disabled={!library}
              onChange={event =>
                updateDraft(
                  "hideOwned", event.target.checked
                )
              }
            />

            Hide movies already in Jellyfin
          </label>

          {filterError && (
            <p className="cinema-error">{filterError}</p>
          )}

          <div className="cinema-filter-actions">
            <button onClick={resetFilters}>RESET</button>

            <button
              className="cinema-primary"
              onClick={applyFilters}
            >
              APPLY FILTERS
            </button>
          </div>
        </div>
      </details>

      <div className="cinema-results-heading">
        <h2>{heading}</h2>

        <span>
          {loading
            ? "LOADING..."
            : `${visibleItems.length} LOADED`}
        </span>
      </div>

      {error && (
        <div className="cinema-error">
          {error}
          <button onClick={() =>
            setRevision(value => value + 1)
          }>
            RETRY
          </button>
        </div>
      )}

      {!loading && !error && !visibleItems.length && (
        <p className="cinema-note">
          No matching titles on the loaded pages.
          Try different filters or load more.
        </p>
      )}

      <div className="cinema-movie-grid">

        {visibleItems.map(item => (
          <button
            type="button"
            className="cinema-movie"
            key={item.key}
            onClick={() => openTitle(item)}
          >
            <div className="cinema-poster">

              {item.poster ? (
                <img
                  src={item.poster}
                  alt=""
                  loading="lazy"
                  decoding="async"
                />
              ) : (
                <span>NO POSTER</span>
              )}

              {item.tmdb_rating != null && (
                <strong className="cinema-rating">
                  {Math.round(item.tmdb_rating)}%
                </strong>
              )}

              {library?.has(item.key) && (
                <span className="cinema-owned">
                  ✓ IN LIBRARY
                </span>
              )}

              <span className="cinema-poster-action">
                EXPLORE TITLE →
              </span>
            </div>

            <div className="cinema-movie-info">
              <strong title={item.title}>
                {item.title}
              </strong>
              <small>{item.year || "—"}</small>
            </div>
          </button>
        ))}

      </div>

      {result?.has_more && (
        <button
          className="cinema-load-more"
          disabled={loading || !!error}
          onClick={() => setPage(value => value + 1)}
        >
          {loading
            ? "LOADING..."
            : "+ LOAD MORE TITLES"}
        </button>
      )}

      <footer className="cinema-attribution">
        <a href="https://www.themoviedb.org/">
          <img src={tmdbLogo} alt="TMDB" />
        </a>

        <p>
          Metadata by TMDB · Streaming data by{" "}
          <a href="https://www.justwatch.com/sk">
            JustWatch
          </a>
        </p>

        <p>
          This application uses TMDB and the TMDB APIs
          but is not endorsed, certified, or otherwise
          approved by TMDB.
        </p>

        <p>
          ČSFD ratings provided by{" "}
          <a href="https://api.czdb.cz/">CZDB</a>
        </p>
      </footer>

    </section>
  );
}
