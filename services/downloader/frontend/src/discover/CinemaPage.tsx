import CsfdRatingLink from "./CsfdRatingLink";
import {
  useLayoutEffect as useCinemaLayoutEffect,
  useRef as useCinemaHistoryRef,
} from "react";
import useCsfdRating from "./useCsfdRating";
import type { MediaItem as CinemaCardItem } from "./types";
import cinemaRatingTmdbLogo from "./tmdb-logo.svg";
import { useEffect, useRef, useState } from "react";
import { authFetch } from "../authFetch";
import DinoSelect from "../DinoSelect";
import IdentityPanel from "../IdentityPanel";

import DiscoverPage from "./DiscoverPage";
import MovieDetail from "./MovieDetail";

import dinosaurLogo from "../dinosaur.svg";
import tmdbLogo from "./tmdb-logo.svg";

import type {
  ForYouResponse,
  MediaItem,
  PersonProfile,
  ProviderResponse,
  GenreOption,
  GenreResponse,
} from "./types";

import "./cinema.css";
import "./dinolab-theme.css";
import {
  FavoritesProvider,
  useFavorites,
  FavoriteButton,
} from "./Favorites";
import "./favorites.css";

type Mode =
  | "discover"
  | "popular"
  | "trending"
  | "top_rated"
  | "newest"
  | "search";

type LegacyMode = "releases" | "streaming";

type DiscoverSort =
  | "trending"
  | "weighted_shuffle"
  | "bayesian"
  | "csfd"
  | "popularity"
  | "newest"
  | "shuffle";

type QualityMode = "curated" | "all";

type CuratedSource =
  | ""
  | "evergreen_top"
  | "recent_cinema"
  | "cz_sk_classics";

type Filters = {
  platform: string;
  genres: string[];
  rating: number;
  minCsfd: number;
  votes: number;
  maxVotes: number;
  yearFrom: string;
  yearTo: string;
  language: string;
  sortBy: DiscoverSort;
  qualityMode: QualityMode;
  curatedSource: CuratedSource;
  hideOwned: boolean;
};

type BrowseResponse = {
  items: MediaItem[];
  page: number;
  count: number;
  total_results: number;
  total_pages: number;
  has_more: boolean;
  catalog_source?: string;
  indexed_titles?: number;
  catalog_titles?: number;
  seed?: number;
};

const DISCOVER_SORT_OPTIONS: readonly {
  value: DiscoverSort;
  label: string;
  shuffle?: boolean;
  platformOnly?: boolean;
}[] = [
  { value: "trending", label: "Trending Now", platformOnly: true },
  { value: "weighted_shuffle", label: "Smart Shuffle", shuffle: true },
  { value: "bayesian", label: "Top Weighted" },
  { value: "csfd", label: "ČSFD Top" },
  { value: "popularity", label: "Most Popular" },
  { value: "newest", label: "Newest" },
  { value: "shuffle", label: "Random", shuffle: true },
];

const VALID_DISCOVER_SORTS: readonly DiscoverSort[] =
  DISCOVER_SORT_OPTIONS.map(option => option.value);

const VALID_CURATED_SOURCES: readonly CuratedSource[] = [
  "",
  "evergreen_top",
  "recent_cinema",
  "cz_sk_classics",
];

const DEFAULT_FILTERS: Filters = {
  platform: "global",
  genres: [],
  rating: 50,
  minCsfd: 0,
  votes: 0,
  maxVotes: 0,
  yearFrom: "",
  yearTo: "",
  language: "",
  sortBy: "weighted_shuffle",
  qualityMode: "curated",
  curatedSource: "",
  hideOwned: false,
};

function CategoryIcon({ name }: { name: string }) {
  switch (name) {
    case "discover":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <circle cx="12" cy="12" r="9" />
          <polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76" />
        </svg>
      );
    case "popular":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 3c.6 3.7-3 5.8-3 9.7a5 5 0 0 0 10 0c0-3-1.8-5.1-3.1-6.8-.1 1.7-1.1 2.7-2.2 2.9 1-2.2.7-4.3-1.7-5.8Z" />
        </svg>
      );
    case "trending":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" />
          <polyline points="16 7 22 7 22 13" />
        </svg>
      );
    case "top_rated":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <polygon points="12 2.5 15.09 8.76 22 9.77 17 14.64 18.18 21.5 12 18.26 5.82 21.5 7 14.64 2 9.77 8.91 8.76 12 2.5" />
        </svg>
      );
    case "newest":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <circle cx="12" cy="12" r="9" />
          <path d="M12 7v5l3.2 2" />
        </svg>
      );
    case "classics":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="3" y="4" width="18" height="16" rx="2" />
          <path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4" />
        </svg>
      );
    default:
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="m12 3 1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3Z" />
          <path d="M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16Z" />
        </svg>
      );
  }
}

const CATEGORIES: { value: Mode; label: string }[] = [
  { value: "discover", label: "Discover" },
  { value: "popular", label: "Popular" },
  { value: "trending", label: "Trending" },
  { value: "top_rated", label: "Top Rated" },
  { value: "newest", label: "Newest" },
];

const COLLECTIONS: {
  id: string;
  name: string;
  description: string;
  mode?: Mode;
  filters: Partial<Filters>;
}[] = [
  {
    id: "cinema_vod",
    name: "Cinema & VOD Hits",
    description: "Fresh releases beyond SVOD",
    mode: "discover",
    filters: {
      curatedSource: "recent_cinema",
      sortBy: "popularity",
      rating: 55,
    },
  },
  {
    id: "csfd_top",
    name: "ČSFD Top Rated",
    description: "Best rated on ČSFD",
    mode: "discover",
    filters: {
      minCsfd: 75,
      sortBy: "csfd",
      rating: 0,
    },
  },
  {
    id: "cz_sk",
    name: "CZ / SK Classics",
    description: "Czech & Slovak cinema",
    mode: "discover",
    filters: {
      curatedSource: "cz_sk_classics",
      sortBy: "bayesian",
      rating: 0,
    },
  },
  {
    id: "scifi",
    name: "Sci-Fi Essentials",
    description: "Sci-Fi & Fantasy",
    filters: {
      genres: ["scifi"],
      rating: 70,
    },
  },
  {
    id: "nineties",
    name: "90s Classics",
    description: "1990 – 1999",
    filters: {
      yearFrom: "1990",
      yearTo: "1999",
      rating: 70,
    },
  },
  {
    id: "horror",
    name: "Horror Night",
    description: "Enter the darkness",
    filters: {
      genres: ["horror"],
      rating: 65,
    },
  },
  {
    id: "hidden",
    name: "Hidden Gems",
    description: "Underrated discoveries",
    filters: {
      rating: 75,
      votes: 200,
      maxVotes: 1000,
    },
  },
  {
    id: "2000s",
    name: "Best of the 2000s",
    description: "2000 – 2009",
    filters: {
      yearFrom: "2000",
      yearTo: "2009",
      rating: 70,
    },
  },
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

    const platform =
      typeof saved.platform === "string"
        ? saved.platform
        : DEFAULT_FILTERS.platform;

    return {
      ...DEFAULT_FILTERS,
      ...saved,
      platform,
      genres: Array.isArray(saved.genres)
        ? saved.genres.filter(
            (x: unknown) => typeof x === "string"
          )
        : [],
      minCsfd:
        typeof saved.minCsfd === "number" &&
        saved.minCsfd >= 0 &&
        saved.minCsfd <= 100
          ? saved.minCsfd
          : 0,
      sortBy:
        VALID_DISCOVER_SORTS.includes(saved.sortBy) &&
        !(saved.sortBy === "trending" && !/^\d+$/.test(platform))
          ? saved.sortBy
          : "weighted_shuffle",
      qualityMode:
        saved.qualityMode === "all" ? "all" : "curated",
      curatedSource: VALID_CURATED_SOURCES.includes(
        saved.curatedSource
      )
        ? saved.curatedSource
        : "",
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

type LibraryIndexResponse = {
  keys: string[];
  items?: Record<string, string>;
  jellyfin_url?: string;
};

function foldSearchText(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

export default function CinemaPage(props: {
  active?: boolean;
  activeDownloads?: number;
  failedDownloads?: number;
  onBack: () => void;
  onSearch: (item: MediaItem) => void;
}) {
  return (
    <FavoritesProvider>
      <CinemaPageContent {...props} />
    </FavoritesProvider>
  );
}

function CinemaPageContent({
  active = true,
  activeDownloads = 0,
  failedDownloads = 0,
  onBack,
}: {
  active?: boolean;
  activeDownloads?: number;
  failedDownloads?: number;
  onBack: () => void;
  onSearch: (item: MediaItem) => void;
}) {
  const activeRef = useCinemaHistoryRef(active);

  useCinemaLayoutEffect(() => {
    activeRef.current = active;
  }, [active]);

  const [selected, setSelected] =
    useState<MediaItem | null>(
      () => readCinemaHistory()?.item ?? null
    );

  const catalogScroll = useCinemaHistoryRef(
    readCinemaHistory()?.scrollY ?? 0
  );

  const catalogHref = useCinemaHistoryRef(
    window.location.href
  );

  const scrollTarget = useCinemaHistoryRef<number | null>(
    selected ? 0 : null
  );

  const pendingBack = useCinemaHistoryRef<{
    restore: boolean;
    after?: () => void;
  } | null>(null);

  useCinemaLayoutEffect(() => {
    const previousRestoration =
      window.history.scrollRestoration;

    window.history.scrollRestoration = "manual";

    function onPopState() {
      if (!activeRef.current) {
        return;
      }

      if (window.location.href !== catalogHref.current) {
        return;
      }

      const entry = readCinemaHistory();
      const pending = pendingBack.current;

      pendingBack.current = null;

      if (entry) {
        catalogScroll.current = entry.scrollY;
        scrollTarget.current = 0;
        setSelected(entry.item);
        return;
      }

      scrollTarget.current =
        pending?.restore === false
          ? null
          : catalogScroll.current;

      setSelected(null);

      pending?.after?.();
    }

    window.addEventListener("popstate", onPopState);

    return () => {
      window.removeEventListener("popstate", onPopState);

      window.history.scrollRestoration =
        previousRestoration;
    };
  }, []);

  useCinemaLayoutEffect(() => {
    const target = scrollTarget.current;

    if (target === null) return;

    scrollTarget.current = null;

    window.scrollTo({
      top: target,
      left: 0,
      behavior: "instant",
    });
  }, [selected]);

  const [selectedPerson, setSelectedPerson] =
    useState<{ id: number; name: string } | null>(null);

  const [personProfile, setPersonProfile] =
    useState<PersonProfile | null>(null);

  const [personLoading, setPersonLoading] = useState(false);
  const [personError, setPersonError] = useState("");

  function openTitle(item: MediaItem) {
    if (pendingBack.current) return;

    const current = readCinemaHistory();

    catalogHref.current = window.location.href;

    if (!current) {
      catalogScroll.current = window.scrollY;
    }

    const state = {
      ...window.history.state,
      dinocinemaDetail: {
        item,
        href: window.location.href,
        scrollY: catalogScroll.current,
      },
    };

    if (current && current.item.key === item.key) {
      window.history.replaceState(state, "");
    } else {
      window.history.pushState(state, "");
    }

    setSelectedPerson(null);
    scrollTarget.current = 0;
    setSelected(item);
  }

  function openPerson(personId: number, name: string) {
    setSelectedPerson({ id: personId, name });
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  useEffect(() => {
    if (!selectedPerson) {
      setPersonProfile(null);
      setPersonError("");
      setPersonLoading(false);
      return;
    }

    const controller = new AbortController();
    setPersonLoading(true);
    setPersonError("");
    setPersonProfile(null);

    request<PersonProfile>(
      `person/${selectedPerson.id}`,
      controller.signal,
    ).then(data => {
      if (!controller.signal.aborted) {
        setPersonProfile(data);
      }
    }).catch(err => {
      if (!controller.signal.aborted) {
        setPersonError(String(err.message || err));
      }
    }).finally(() => {
      if (!controller.signal.aborted) {
        setPersonLoading(false);
      }
    });

    return () => controller.abort();
  }, [selectedPerson]);

  function dismissTitle(
    restore = false,
    after?: () => void,
  ) {
    if (pendingBack.current) return;

    if (readCinemaHistory()) {
      pendingBack.current = { restore, after };
      window.history.back();
      return;
    }

    setSelected(null);
    after?.();
  }

  const favorites = useFavorites()!;

  const [showFavorites, setShowFavorites] =
    useState(false);

  const [favoriteKind, setFavoriteKind] =
    useState<"all" | "movie" | "tv">("all");

  const [favoriteSort, setFavoriteSort] =
    useState("recent");

  const [favoriteQuery, setFavoriteQuery] =
    useState("");

  const [favoriteHideOwned, setFavoriteHideOwned] =
    useState(false);

  const [library, setLibrary] =
    useState<Set<string> | null>(null);

  const [libraryItemIds, setLibraryItemIds] =
    useState<Record<string, string>>({});

  const [jellyfinBaseUrl, setJellyfinBaseUrl] =
    useState("");

  const foldedFavoriteQuery = foldSearchText(
    favoriteQuery.trim()
  );

  const favoriteItems = favorites.items
    .filter(item =>
      favoriteKind === "all" ||
      item.media_type === favoriteKind
    )
    .filter(item =>
      !favoriteHideOwned ||
      !library?.has(item.key)
    )
    .filter(item => {
      if (!foldedFavoriteQuery) return true;
      return foldSearchText(
        `${item.title} ${item.year ?? ""}`
      ).includes(foldedFavoriteQuery);
    })
    .sort((a, b) => {
      if (favoriteSort === "title") {
        return a.title.localeCompare(b.title);
      }

      if (favoriteSort === "rating") {
        return (b.tmdb_rating ?? -1) -
               (a.tmdb_rating ?? -1);
      }

      return b.added_at.localeCompare(a.added_at);
    });

  function jellyfinLinkFor(key: string): string | null {
    if (!jellyfinBaseUrl) return null;

    const itemId = libraryItemIds[key];

    if (itemId && /^[A-Za-z0-9_-]{1,64}$/.test(itemId)) {
      return `${jellyfinBaseUrl}/web/#/details?id=${encodeURIComponent(itemId)}`;
    }

    return jellyfinBaseUrl;
  }

  function applyLibraryIndex(data: LibraryIndexResponse) {
    setLibrary(new Set(data.keys));

    if (data.items && typeof data.items === "object") {
      setLibraryItemIds(data.items);
    }

    if (
      typeof data.jellyfin_url === "string" &&
      /^https?:\/\//i.test(data.jellyfin_url)
    ) {
      setJellyfinBaseUrl(data.jellyfin_url.replace(/\/+$/, ""));
    }
  }

  const [kind, setKind] =
    useState<"movie" | "tv">("movie");

  const [mode, setMode] =
    useState<Mode>("discover");

  const [legacy, setLegacy] =
    useState<LegacyMode | null>(null);

  const [applied, setApplied] =
    useState<Filters>(loadFilters);

  const [draft, setDraft] =
    useState<Filters>(applied);

  const [heroIndex, setHeroIndex] = useState(0);
  const [heroPaused, setHeroPaused] = useState(false);

  const [collectionName, setCollectionName] =
    useState("");

  const [collectionArt, setCollectionArt] =
    useState<Record<string, string>>({});

  const [forYou, setForYou] = useState<MediaItem[]>([]);

  const [searchInput, setSearchInput] = useState("");
  const [query, setQuery] = useState("");
  const [searchScope, setSearchScope] =
    useState<"all" | "movie" | "tv">("all");

  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);

  const [seed, setSeed] = useState(
    () => Math.floor(Math.random() * 2147483648)
  );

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

    request<LibraryIndexResponse>(
      "library", controller.signal
    ).then(data => {
      if (!controller.signal.aborted) {
        applyLibraryIndex(data);
      }
    }).catch(() => {});

    return () => controller.abort();
  }, []);

  const wasActiveRef = useRef(active);

  useEffect(() => {
    const wasActive = wasActiveRef.current;
    wasActiveRef.current = active;

    if (!active || wasActive) return;

    const controller = new AbortController();

    request<LibraryIndexResponse>(
      "library", controller.signal
    ).then(data => {
      if (!controller.signal.aborted) {
        applyLibraryIndex(data);
      }
    }).catch(() => {});

    return () => controller.abort();
  }, [active]);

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
    media_type: mode === "search" ? searchScope : kind,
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

    if (applied.maxVotes) {
      params.set("max_votes", String(applied.maxVotes));
    }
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

  if (mode === "discover") {
    params.set("seed", String(seed));
    params.set("sort_by", applied.sortBy);
    params.set("quality_mode", applied.qualityMode);

    if (applied.minCsfd > 0) {
      params.set("min_csfd", String(applied.minCsfd));
    }

    if (applied.curatedSource) {
      params.set("curated_source", applied.curatedSource);
    }
  }

  if (supportsFilters && applied.hideOwned) {
    params.set("hide_owned", "true");
  }

  const requestKey = params.toString();

  useEffect(() => {
    if (legacy || showFavorites) return;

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
  }, [requestKey, page, revision, legacy, showFavorites]);

  useEffect(() => {
    if (!active || showFavorites || legacy) return;

    const controller = new AbortController();

    request<ForYouResponse>(
      "for-you?limit=16",
      controller.signal,
    ).then(data => {
      if (!controller.signal.aborted) {
        setForYou(Array.isArray(data.items) ? data.items : []);
      }
    }).catch(() => {});

    return () => controller.abort();
  }, [active, showFavorites, legacy, favorites.items.length]);

  useEffect(() => {
    if (kind !== "movie" || showFavorites) return;

    const controller = new AbortController();

    for (const collection of COLLECTIONS) {
      const filters = {
        ...DEFAULT_FILTERS,
        ...collection.filters,
      };
      const colMode = collection.mode ?? "top_rated";

      const params = new URLSearchParams({
        media_type: "movie",
        mode: colMode,
        scope: "global",
        page: "1",
        min_rating: String(filters.rating),
        min_votes: String(filters.votes),
        max_votes: String(filters.maxVotes),
        genres: filters.genres.join(","),
      });

      if (colMode === "discover") {
        params.set("sort_by", filters.sortBy);
        params.set("quality_mode", filters.qualityMode);
        if (filters.minCsfd > 0) {
          params.set("min_csfd", String(filters.minCsfd));
        }
        if (filters.curatedSource) {
          params.set("curated_source", filters.curatedSource);
        }
      }

      if (filters.yearFrom) {
        params.set("year_from", filters.yearFrom);
      }

      if (filters.yearTo) {
        params.set("year_to", filters.yearTo);
      }

      request<BrowseResponse>(
        `browse?${params}`,
        controller.signal
      ).then(data => {
        if (controller.signal.aborted) return;

        const candidates = data.items
          .slice(0, 20)
          .map(item => item.backdrop || item.poster)
          .filter((url): url is string => Boolean(url));

        const image = candidates.length
          ? candidates[
              Math.floor(Math.random() * candidates.length)
            ]
          : null;

        if (image) {
          setCollectionArt(previous => ({
            ...previous,
            [collection.id]: image,
          }));
        }
      }).catch(() => {});
    }

    return () => controller.abort();
  }, [kind, showFavorites]);

  function chooseCollection(
    collection: typeof COLLECTIONS[number]
  ) {
    const filters = {
      ...DEFAULT_FILTERS,
      ...collection.filters,
    };

    setMode(collection.mode ?? "top_rated");
    setQuery("");
    setSearchInput("");
    setApplied(filters);
    setDraft(filters);
    setFilterError("");

    if (filterPanel.current) {
      filterPanel.current.open = false;
    }

    restartCatalog();
    setCollectionName(collection.name);
  }

  function restartCatalog() {
    setSeed(Math.floor(Math.random() * 2147483648));
    setCollectionName("");
    setPage(1);
    setItems([]);
    setResult(null);
    setLoading(true);
    setError("");
    setRevision(value => value + 1);
  }

  function chooseMode(next: Mode) {
    setShowFavorites(false);
    setLegacy(null);
    setSelectedPerson(null);
    dismissTitle();
    if (
      applied.curatedSource ||
      (next === "discover" && applied.sortBy !== "weighted_shuffle")
    ) {
      const cleared: Filters = {
        ...applied,
        curatedSource: "",
        sortBy: next === "discover" ? "weighted_shuffle" : applied.sortBy,
      };
      setApplied(cleared);
      setDraft(cleared);
    }
    setMode(next);
    setQuery("");
    setSearchInput("");
    restartCatalog();
  }

  function chooseKind(next: "movie" | "tv") {
    setShowFavorites(false);
    setLegacy(null);
    setSelectedPerson(null);
    dismissTitle();

    if (next === kind) {
      if (mode === "search") {
        setMode("discover");
        setQuery("");
        setSearchInput("");
        restartCatalog();
      }
      return;
    }

    const nextFilters: Filters = {
      ...applied,
      genres: [],
      platform: "global",
      sortBy: applied.sortBy === "trending"
        ? "weighted_shuffle"
        : applied.sortBy,
    };

    setKind(next);
    if (mode === "search") {
      setMode("discover");
      setQuery("");
      setSearchInput("");
    }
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

    if (
      draft.maxVotes &&
      draft.maxVotes < Math.max(
        draft.votes,
        mode === "top_rated"
          ? (kind === "movie" ? 200 : 100)
          : 0
      )
    ) {
      setFilterError("Invalid vote count range.");
      return;
    }

    setFilterError("");

    const nextApplied: Filters = {
      ...draft,
      sortBy:
        draft.sortBy === "trending" && !/^\d+$/.test(draft.platform)
          ? "weighted_shuffle"
          : draft.sortBy,
    };

    setApplied(nextApplied);
    setDraft(nextApplied);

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

  function choosePlatform(platform: string) {
    const isProvider = /^\d+$/.test(platform);
    const filters: Filters = {
      ...DEFAULT_FILTERS,
      platform,
      rating: platform === "global" ? 50 : 0,
      // Streaming platform tiles open the live JustWatch SK
      // "Trending now" ranking for that service.
      sortBy: isProvider ? "trending" : "weighted_shuffle",
    };

    setApplied(filters);
    setDraft(filters);
    setMode("discover");
    setQuery("");
    setSearchInput("");
    setFilterError("");

    if (filterPanel.current) {
      filterPanel.current.open = false;
    }

    restartCatalog();
  }

  const platformPriority = [
    /netflix/i,
    /prime video/i,
    /^(hbo max|max)$/i,
    /disney/i,
    /skyshowtime/i,
    /apple tv/i,
  ];

  function platformRank(name: string) {
    const index = platformPriority.findIndex(
      pattern => pattern.test(name)
    );

    return index === -1 ? 100 : index;
  }

  const streamingPlatforms = [
    ...(providers?.[kind] ?? []),
  ].sort((a, b) =>
    platformRank(a.name) - platformRank(b.name) ||
    a.name.localeCompare(b.name)
  );

  const activePlatform = supportsFilters
    ? streamingPlatforms.find(
        platform => String(platform.id) === applied.platform
      )
    : undefined;

  function classics() {
    setLegacy(null);
    dismissTitle();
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

  const heroCandidates = mode !== "search"
    ? visibleItems.slice(0, 20).filter(item => item.backdrop)
    : [];

  const heroKey = heroCandidates.map(item => item.key).join(",");

  const hero = heroCandidates.length
    ? heroCandidates[heroIndex % heroCandidates.length]
    : undefined;

  useEffect(() => {
    setHeroIndex(0);
  }, [heroKey]);

  useEffect(() => {
    if (
      !active ||
      heroCandidates.length < 2 ||
      heroPaused ||
      selected ||
      legacy
    ) return;

    const reducedMotion = window.matchMedia(
      "(prefers-reduced-motion: reduce)"
    );

    const timer = window.setInterval(() => {
      if (document.hidden || reducedMotion.matches) return;

      setHeroIndex(previous =>
        (previous + 1) % heroCandidates.length
      );
    }, 15000);

    return () => window.clearInterval(timer);
  }, [
    active,
    heroKey,
    heroCandidates.length,
    heroPaused,
    selected,
    legacy,
  ]);

  const activeFilters = (
    supportsFilters
      ? [
          applied.platform !== "global",
          applied.genres.length > 0,
          applied.rating !== 50,
          mode === "discover" && applied.minCsfd > 0,
          applied.votes > 0,
          applied.maxVotes > 0,
          !!applied.yearFrom,
          !!applied.yearTo,
          !!applied.language,
          mode === "discover" && applied.qualityMode === "all",
          mode === "discover" && !!applied.curatedSource,
        ].filter(Boolean).length
      : 0
  ) + Number(applied.hideOwned);

  const baseHeading = mode === "search"
    ? `Search results for "${query}"`
    : CATEGORIES.find(item => item.value === mode)?.label
      || "Discover";

  const isPlatformTrending =
    mode === "discover" &&
    applied.sortBy === "trending" &&
    Boolean(activePlatform);

  const heading = activePlatform
    ? isPlatformTrending
      ? `Trending now on ${activePlatform.name}`
      : `${baseHeading} on ${activePlatform.name}`
    : supportsFilters && applied.platform === "streaming"
      ? `${baseHeading} on streaming`
      : baseHeading;

  const isClassics =
    !legacy &&
    mode === "top_rated" &&
    applied.yearFrom === "1980" &&
    applied.yearTo === "1999";

  const categoryNavigation = (
    <nav
      className="cinema-categories cinema-catalog-categories"
      aria-label="Catalog sections"
    >
      {CATEGORIES.map(category => {
        const isActive =
          !legacy &&
          mode === category.value &&
          !(category.value === "top_rated" && isClassics);

        return (
          <button
            type="button"
            key={category.value}
            className={
              `cinema-cat-btn is-${category.value}` +
              (isActive ? " active" : "")
            }
            aria-pressed={isActive}
            onClick={() => chooseMode(category.value)}
          >
            <CategoryIcon name={category.value} />
            <span>{category.label}</span>
          </button>
        );
      })}

      <button
        type="button"
        className={
          "cinema-cat-btn is-classics" +
          (isClassics ? " active" : "")
        }
        aria-pressed={isClassics}
        onClick={classics}
      >
        <CategoryIcon name="classics" />
        <span>Classics</span>
      </button>

      <button
        type="button"
        className={
          "cinema-cat-btn is-releases" +
          (legacy === "releases" ? " active" : "")
        }
        aria-pressed={legacy === "releases"}
        onClick={() => setLegacy("releases")}
      >
        <CategoryIcon name="releases" />
        <span>New Releases</span>
      </button>
    </nav>
  );

  const [showBackToTop, setShowBackToTop] =
    useState(false);

  useEffect(() => {
    if (!active) return;

    function updateScrollPosition() {
      const paginationNearby = Array.from(
        document.querySelectorAll(
          ".cinema-file-pagination"
        )
      ).some(element => {
        const rect = element.getBoundingClientRect();

        return (
          rect.top < window.innerHeight &&
          rect.bottom > window.innerHeight - 100
        );
      });

      setShowBackToTop(
        window.scrollY > 500 && !paginationNearby
      );
    }

    updateScrollPosition();

    window.addEventListener(
      "scroll",
      updateScrollPosition,
      { passive: true },
    );

    window.addEventListener(
      "resize",
      updateScrollPosition,
    );

    const observer = new ResizeObserver(
      updateScrollPosition
    );

    const page = document.querySelector(
      ".cinema-shell > .cinema-page"
    );

    if (page) observer.observe(page);

    return () => {
      observer.disconnect();

      window.removeEventListener(
        "scroll",
        updateScrollPosition,
      );

      window.removeEventListener(
        "resize",
        updateScrollPosition,
      );
    };
  }, [active, selected]);

  const navigation = (
    <>
    <header className="cinema-header cinema-topbar">

      <button
        type="button"
        className="cinema-brand"
        onClick={() => {
          dismissTitle();
          setLegacy(null);
          chooseKind("movie");
          chooseMode("discover");
        }}
        aria-label="DinoCinema home"
      >
        <img src={dinosaurLogo} alt="" className="cinema-brand-icon" />

        <div>
          <h1 className="cinema-typewriter">
            <span className="cinema-brand-reserve">
              DINOCINEMA_
            </span>
            <span
              className="cinema-typewriter-line"
              aria-hidden="true"
            >
              <span className="cinema-typed">
                DINOCINEMA
              </span>
              <span className="cinema-cursor">_</span>
            </span>
          </h1>
          <small>DINOSAUR NAS CINEMA</small>
        </div>
      </button>

      <nav
        className="cinema-topbar-navigation"
        aria-label="Content navigation"
      >
        <button
          className={!showFavorites && kind === "movie" ? "active" : ""}
          aria-pressed={!showFavorites && kind === "movie"}
          onClick={() => {
            dismissTitle();
            setLegacy(null);
            chooseKind("movie");
          }}
        >
          Movies
        </button>

        <button
          className={!showFavorites && kind === "tv" ? "active" : ""}
          aria-pressed={!showFavorites && kind === "tv"}
          onClick={() => {
            dismissTitle();
            setLegacy(null);
            chooseKind("tv");
          }}
        >
          TV Series
        </button>
      </nav>

      <div className="cinema-topbar-actions">


<a
          className="cinema-hub-link cinema-deck-btn"
          href="https://dinolab.space"
          aria-label="Open DINOLAB Hub"
          title="Open DINOLAB Hub"
        >
          <svg className="cinema-deck-icon" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-9.5Z" fill="#b4ef22" fillOpacity="0.22" stroke="#c8fa50" strokeWidth="1.8" strokeLinejoin="round" />
            <path d="M2.5 11.2 12 3.5l9.5 7.7" fill="none" stroke="#d8ff75" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" />
            <rect x="9.5" y="13.5" width="5" height="7.5" rx="1" fill="#b4ef22" fillOpacity="0.55" stroke="#d8ff75" strokeWidth="1.5" />
          </svg>
          <span className="cinema-deck-text">
            <strong>HUB</strong>
            <small>Panel</small>
          </span>
        </a>

        <button
          type="button"
          className={
            "cinema-downloads cinema-favorites-nav cinema-deck-btn" +
            (showFavorites ? " active" : "")
          }
          aria-label="Favorites"
          aria-pressed={showFavorites}
          title="Favorites"
          onClick={() => dismissTitle(false, () => {
            setSelectedPerson(null);
            setLegacy(null);
            setShowFavorites(true);
            window.scrollTo({ top: 0, behavior: "instant" });
          })}
        >
          <svg className="cinema-deck-icon" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M12 20.5s-7.5-4.7-9.2-9.1C1.7 8.4 3.5 5 6.9 5c1.9 0 3.6 1 5.1 2.7C13.5 6 15.2 5 17.1 5c3.4 0 5.2 3.4 4.1 6.4-1.7 4.4-9.2 9.1-9.2 9.1Z" fill="#b4ef22" fillOpacity={showFavorites ? 0.55 : 0.24} stroke="#c8fa50" strokeWidth="1.9" strokeLinejoin="round" />
            <path d="M6.8 8.3a2.3 2.3 0 0 1 2.1-.6" fill="none" stroke="#ecffa8" strokeWidth="1.6" strokeLinecap="round" />
          </svg>
          <span className="cinema-deck-text">
            <strong>FAVS</strong>
            <small>{favorites.items.length} saved</small>
          </span>
        </button>

        <button
          type="button"
          className={
            "cinema-downloads cinema-deck-btn" +
            (activeDownloads > 0
              ? " is-hot"
              : failedDownloads > 0 ? " is-failed" : "")
          }
          aria-label={
            activeDownloads > 0
              ? `Downloads (${activeDownloads} active)`
              : failedDownloads > 0
                ? `Downloads (${failedDownloads} failed)`
                : "Downloads"
          }
          title={
            activeDownloads > 0
              ? `Downloads (${activeDownloads} active)`
              : failedDownloads > 0
                ? `Downloads (${failedDownloads} failed)`
                : "Downloads"
          }
          onClick={onBack}
        >
          <svg className="cinema-deck-icon" viewBox="0 0 24 24" aria-hidden="true">
            <rect x="3.5" y="14.5" width="17" height="6" rx="2" fill="#b4ef22" fillOpacity="0.22" stroke="#c8fa50" strokeWidth="1.8" />
            <path d="M12 3.5v10.5" stroke="#d8ff75" strokeWidth="2.2" strokeLinecap="round" />
            <path d="m7.8 10.2 4.2 4.3 4.2-4.3" fill="none" stroke="#d8ff75" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
            <circle cx="17" cy="17.5" r="1" fill="#d8ff75" />
          </svg>
          <span className="cinema-deck-text">
            <strong>QUEUE</strong>
            <small>
              {activeDownloads > 0
                ? `${activeDownloads} active`
                : failedDownloads > 0
                  ? `${failedDownloads} failed`
                  : "Idle"}
            </small>
          </span>
          {activeDownloads > 0 ? (
            <em className="cinema-downloads-badge is-active">
              {activeDownloads}
            </em>
          ) : failedDownloads > 0 ? (
            <em className="cinema-downloads-badge is-failed">
              {failedDownloads}
            </em>
          ) : null}
        </button>

        <IdentityPanel compact />
      </div>
    </header>

      {favorites.error && (
        <div className="cinema-favorites-error" role="alert">
          {favorites.error}{" "}
          <button
            type="button"
            disabled={favorites.pending.size > 0}
            onClick={favorites.reload}
          >
            RETRY
          </button>
        </div>
      )}

      {showBackToTop && (
        <button
          type="button"
          className="cinema-back-to-top"
          aria-label="Back to top"
          title="Back to top"
          onClick={() => window.scrollTo({
            top: 0,
            behavior: window.matchMedia(
              "(prefers-reduced-motion: reduce)"
            ).matches ? "instant" : "smooth",
          })}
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
            <path d="M12 19V5" />
            <path d="m5 12 7-7 7 7" />
          </svg>
        </button>
      )}
    </>
  );

  if (selectedPerson) {
    return (
      <section className="cinema-page">
        {navigation}

        <nav className="cinema-detail-nav">
          <button
            type="button"
            className="cinema-detail-back"
            onClick={() => setSelectedPerson(null)}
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
            <span>
              {selected ? `BACK TO ${selected.title.toUpperCase()}` : "BACK TO CATALOG"}
            </span>
          </button>
        </nav>

        <section className="cinema-person-header">
          {personProfile?.profile && (
            <img
              src={personProfile.profile}
              alt={personProfile.name}
              className="cinema-person-avatar"
            />
          )}

          <div className="cinema-person-meta">
            <small>
              {personProfile?.known_for_department || "FILMOGRAPHY"}
            </small>
            <h2>{personProfile?.name || selectedPerson.name}</h2>
            {personProfile?.birthday && (
              <p className="cinema-person-facts">
                Born {personProfile.birthday}
                {personProfile.place_of_birth
                  ? ` · ${personProfile.place_of_birth}`
                  : ""}
              </p>
            )}
            {personProfile?.biography && (
              <p className="cinema-person-bio">
                {personProfile.biography}
              </p>
            )}
          </div>
        </section>

        {personLoading && (
          <p className="cinema-note">LOADING FILMOGRAPHY...</p>
        )}

        {personError && (
          <p className="cinema-error">{personError}</p>
        )}

        {personProfile && !personLoading && (
          <>
            <div className="cinema-results-heading">
              <h2>CREDITS</h2>
              <span>{personProfile.credits.length} TITLES</span>
            </div>

            <div className="cinema-movie-grid">
              {personProfile.credits.map(credit => (
                <CinemaCatalogCard
                  key={credit.key}
                  item={credit}
                  owned={Boolean(library?.has(credit.key))}
                  showMediaBadge
                  ratingLogo={cinemaRatingTmdbLogo}
                  onOpen={() => openTitle(credit)}
                />
              ))}
            </div>
          </>
        )}
      </section>
    );
  }

  if (selected) {
    return (
      <section className="cinema-page">
        {navigation}

        <MovieDetail
          key={selected.key}
          item={selected}
          owned={Boolean(library?.has(selected.key))}
          library={library}
          jellyfinUrl={jellyfinLinkFor(selected.key)}
          favoriteAction={
            <FavoriteButton item={selected} inline showLabel />
          }
          onBack={() => dismissTitle(true)}
          onOpenTitle={openTitle}
          onOpenPerson={openPerson}
        />
      </section>
    );
  }

  if (showFavorites) {
    return (
      <section className="cinema-page">
        {navigation}

        <div className="cinema-favorites-toolbar">
          <h2>
            MY FAVORITES
            {favorites.items.length > 0 && (
              <small className="cinema-favorites-count">
                {favoriteItems.length === favorites.items.length
                  ? `${favorites.items.length}`
                  : `${favoriteItems.length} / ${favorites.items.length}`}
              </small>
            )}
          </h2>

          <div className="cinema-favorites-controls">
            <input
              type="search"
              className="cinema-favorites-search"
              aria-label="Filter favorites"
              placeholder="Filter favorites..."
              value={favoriteQuery}
              maxLength={120}
              onChange={event =>
                setFavoriteQuery(event.target.value)
              }
            />

            <nav className="cinema-categories">
              {(["all", "movie", "tv"] as const).map(value => (
                <button
                  type="button"
                  key={value}
                  className={favoriteKind === value ? "active" : ""}
                  aria-pressed={favoriteKind === value}
                  onClick={() => setFavoriteKind(value)}
                >
                  {value === "all"
                    ? "All"
                    : value === "movie" ? "Movies" : "TV Series"}
                </button>
              ))}
            </nav>

            <button
              type="button"
              className={
                "cinema-favorites-hide-owned" +
                (favoriteHideOwned ? " active" : "")
              }
              aria-pressed={favoriteHideOwned}
              disabled={!library}
              onClick={() =>
                setFavoriteHideOwned(previous => !previous)
              }
            >
              Hide in library
            </button>

            <DinoSelect
              ariaLabel="Sort favorites"
              compact
              value={favoriteSort}
              options={[
                { value: "recent", label: "Recently added" },
                { value: "title", label: "Title A–Z" },
                { value: "rating", label: "TMDB rating" },
              ]}
              onChange={setFavoriteSort}
            />
          </div>
        </div>

        {!favorites.ready && !favorites.error && (
          <p className="cinema-note">LOADING FAVORITES...</p>
        )}

        {favorites.ready && !favorites.items.length && (
          <p className="cinema-note">
            No favorites yet. Select the heart on any title
            to save it to your personal collection.
          </p>
        )}

        {favorites.ready &&
          favorites.items.length > 0 &&
          !favoriteItems.length && (
          <div className="cinema-file-empty-filtered">
            <p className="cinema-note">
              No favorites match the active filter.
            </p>
            <button
              type="button"
              onClick={() => {
                setFavoriteKind("all");
                setFavoriteQuery("");
                setFavoriteHideOwned(false);
              }}
            >
              RESET FILTERS
            </button>
          </div>
        )}

        <div className="cinema-movie-grid">
          {favoriteItems.map(item => (
            <CinemaCatalogCard
              key={`${item.media_type}:${item.id}`}
              item={item}
              owned={Boolean(library?.has(item.key))}
              showMediaBadge={favoriteKind === "all"}
              ratingLogo={cinemaRatingTmdbLogo}
              onOpen={() => openTitle(item)}
              cachedOnly
            />
          ))}
        </div>
      </section>
    );
  }

  if (legacy) {
    return (
      <section className="cinema-page">
        {navigation}

        {categoryNavigation}

        <div className="cinema-release-view">
<DiscoverPage
          key={legacy}
          initialMode={legacy}
          embedded
          onBack={() => chooseMode("discover")}
          onSearch={openTitle}
        />
        </div>
      </section>
    );
  }

  return (
    <section className="cinema-page">

      {navigation}

      {hero && (
        <section className="cinema-hero">
          <img
            key={hero.key}
            src={hero.backdrop!}
            alt=""
            className="cinema-rotating-backdrop"
          />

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
              MOVIE HUNT →
            </button>
          </div>
          {heroCandidates.length > 1 && (
            <button
              type="button"
              className="cinema-hero-pause"
              aria-label={
                heroPaused
                  ? "Resume featured titles"
                  : "Pause featured titles"
              }
              onClick={() => setHeroPaused(value => !value)}
            >
              {heroPaused ? "▶" : "Ⅱ"}
            </button>
          )}
        </section>
      )}

      <form
        className="cinema-search"
        onSubmit={event => {
          event.preventDefault();

          const value = searchInput.trim();

          if (value.length < 2) return;

          setSearchScope("all");
          setQuery(value);
          setMode("search");
          restartCatalog();
        }}
      >
        <input
          type="search"
          aria-label="Search movies or TV series"
          placeholder="Search movies & TV series..."
          value={searchInput}
          maxLength={200}
          onChange={event =>
            setSearchInput(event.target.value)
          }
        />

        {(searchInput || mode === "search") && (
          <button
            type="button"
            className="cinema-search-clear"
            aria-label="Clear search"
            title="Clear search"
            onClick={() => {
              setSearchInput("");
              if (mode === "search") {
                setQuery("");
                setMode("discover");
                restartCatalog();
              }
            }}
          >
            ×
          </button>
        )}

        <button
          type="submit"
          disabled={searchInput.trim().length < 2}
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            aria-hidden="true"
          >
            <circle cx="11" cy="11" r="7" />
            <path d="m16 16 5 5" />
          </svg>
          <span>SEARCH</span>
        </button>
      </form>

      {streamingPlatforms.length > 0 && (
        <section className="cinema-platform-section">
          <div className="cinema-platform-heading">
            <h2>Streaming Platforms</h2>
            <small></small>
          </div>

          <div className="cinema-platform-strip">

            <button
              type="button"
              className={
                "cinema-platform cinema-platform-all" +
                (supportsFilters && applied.platform === "global"
                  ? " active" : "")
              }
              aria-pressed={
                supportsFilters && applied.platform === "global"
              }
              onClick={() => choosePlatform("global")}
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
                aria-hidden="true"
              >
                <rect x="3" y="3" width="7" height="7" rx="1" />
                <rect x="14" y="3" width="7" height="7" rx="1" />
                <rect x="3" y="14" width="7" height="7" rx="1" />
                <rect x="14" y="14" width="7" height="7" rx="1" />
              </svg>

              <span>All titles</span>
            </button>

            {streamingPlatforms.map(platform => {
              const selected =
                supportsFilters &&
                applied.platform === String(platform.id);

              return (
                <button
                  type="button"
                  key={platform.id}
                  className={
                    "cinema-platform" +
                    (selected ? " active" : "")
                  }
                  aria-pressed={selected}
                  onClick={() =>
                    choosePlatform(String(platform.id))
                  }
                >
                  {platform.logo && (
                    <img
                      src={platform.logo}
                      alt=""
                      loading="lazy"
                      decoding="async"
                      referrerPolicy="no-referrer"
                    />
                  )}

                  <span>{platform.name}</span>
                </button>
              );
            })}

          </div>
        </section>
      )}

      {mode !== "search" && forYou.length > 0 && (
        <section className="cinema-for-you-section">
          <div className="cinema-platform-heading">
            <h2>DINO PICKS</h2>
            <small>HAND-PICKED FROM YOUR TASTE</small>
          </div>

          <div className="cinema-horizontal-strip">
            {forYou.map(item => (
              <button
                type="button"
                key={item.key}
                className="cinema-strip-card"
                onClick={() => openTitle(item)}
              >
                <div className="cinema-strip-poster">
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
                  <span className="cinema-strip-badge is-kind">
                    {item.media_type === "tv" ? "TV" : "MOVIE"}
                  </span>
                </div>
                <div className="cinema-strip-info">
                  <strong title={item.title}>{item.title}</strong>
                  <small>
                    {item.year || "—"}
                    {item.tmdb_rating != null &&
                      ` · ${Math.round(item.tmdb_rating)}%`}
                    {item.csfd_rating != null &&
                      ` · ČSFD ${Math.round(item.csfd_rating)}%`}
                  </small>
                  {item.based_on && item.based_on.length > 0 && (
                    <em className="cinema-based-on" title={`Like ${item.based_on.join(", ")}`}>
                      Like {item.based_on.join(", ")}
                    </em>
                  )}
                </div>
              </button>
            ))}
          </div>
        </section>
      )}

      {kind === "movie" && mode !== "search" && (
        <section className="cinema-collection-section">
          <div className="cinema-platform-heading">
            <h2>Explore Collections</h2>
            <small></small>
          </div>

          <div className="cinema-collection-strip">
            {COLLECTIONS.map(collection => (
              <button
                type="button"
                key={collection.id}
                className={
                  "cinema-collection" +
                  (collectionName === collection.name
                    ? " active" : "")
                }
                aria-pressed={
                  collectionName === collection.name
                }
                onClick={() => chooseCollection(collection)}
              >
                {collectionArt[collection.id] && (
                  <img
                    src={collectionArt[collection.id]}
                    alt=""
                    loading="lazy"
                    decoding="async"
                  />
                )}

                <div>
                  <strong>{collection.name}</strong>
                  <small>{collection.description}</small>
                </div>
              </button>
            ))}
          </div>
        </section>
      )}

      {categoryNavigation}

      <details
        ref={filterPanel}
        className="cinema-filters cinema-catalog-filters"
      >
        <summary className="cinema-catalog-filters-summary">
          <span className="cinema-filters-title">
            <span className="cinema-filters-icon-box" aria-hidden="true">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <line x1="4" y1="6" x2="20" y2="6" />
                <circle cx="9" cy="6" r="2" />
                <line x1="4" y1="12" x2="20" y2="12" />
                <circle cx="15" cy="12" r="2" />
                <line x1="4" y1="18" x2="20" y2="18" />
                <circle cx="11" cy="18" r="2" />
              </svg>
            </span>
            <span>CATALOG FILTERS</span>
          </span>

          <span className="cinema-filters-status">
            <small
              className={
                "cinema-filters-badge" +
                (activeFilters ? " is-active" : "")
              }
            >
              {activeFilters > 0 && (
                <i className="cinema-filters-dot" aria-hidden="true" />
              )}
              {activeFilters
                ? `${activeFilters} ACTIVE`
                : "DEFAULT"}
            </small>

            <span className="cinema-filters-chevron" aria-hidden="true">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="m6 9 6 6 6-6" />
              </svg>
            </span>
          </span>
        </summary>

        <div className="cinema-filter-content">

          {supportsFilters ? (
            <>
              {genres.some(genre => genre[kind].length > 0) && (
                <div className="cinema-genre-chips-block">
                  <div className="cinema-genre-chips-head">
                    <span className="cinema-genre-chips-title">
                      GENRES
                      {draft.genres.length > 0 && (
                        <em>{draft.genres.length}</em>
                      )}
                    </span>

                    {draft.genres.length > 0 && (
                      <button
                        type="button"
                        className="cinema-genre-clear"
                        onClick={() => updateDraft("genres", [])}
                      >
                        Clear genres
                      </button>
                    )}
                  </div>

                  <div className="cinema-genre-chips">
                    {genres
                      .filter(genre => genre[kind].length > 0)
                      .map(genre => {
                        const checked = draft.genres.includes(genre.id);
                        return (
                          <button
                            type="button"
                            key={genre.id}
                            className={
                              "cinema-genre-chip" +
                              (checked ? " active" : "")
                            }
                            aria-pressed={checked}
                            onClick={() => updateDraft(
                              "genres",
                              checked
                                ? draft.genres.filter(id => id !== genre.id)
                                : [...draft.genres, genre.id]
                            )}
                          >
                            {genre.label}
                          </button>
                        );
                      })}
                  </div>
                </div>
              )}

              <div className="cinema-filter-grid">

                <label>
                  Streaming platform

                  <DinoSelect
                    ariaLabel="Streaming platform"
                    value={draft.platform}
                    options={[
                      {
                        value: "global",
                        label: mode === "discover"
                          ? "All indexed titles"
                          : "Entire movie database",
                      },
                      {
                        value: "streaming",
                        label: "All streaming platforms",
                      },
                      ...(providers?.[kind] ?? []).map(platform => ({
                        value: String(platform.id),
                        label: platform.name,
                      })),
                    ]}
                    onChange={val => updateDraft("platform", val)}
                  />
                </label>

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
                  <DinoSelect
                    ariaLabel="Original language"
                    value={draft.language}
                    options={LANGUAGES.map(([value, name]) => ({
                      value,
                      label: name,
                    }))}
                    onChange={val => updateDraft("language", val)}
                  />
                </label>

                <label>
                  Minimum votes
                  <DinoSelect
                    ariaLabel="Minimum votes"
                    value={draft.votes}
                    options={[0, 50, 100, 200, 500, 1000, 5000].map(value => ({
                      value: String(value),
                      label: value ? String(value) : "Any",
                    }))}
                    onChange={val => updateDraft("votes", Number(val))}
                  />
                </label>


                <label>
                  Maximum votes
                  <DinoSelect
                    ariaLabel="Maximum votes"
                    value={draft.maxVotes}
                    options={[0, 500, 1000, 5000, 10000].map(value => ({
                      value: String(value),
                      label: value ? String(value) : "Any",
                    }))}
                    onChange={val => updateDraft("maxVotes", Number(val))}
                  />
                </label>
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

              {mode === "discover" && (
                <label className="cinema-rating-control">
                  <span>
                    Minimum ČSFD rating
                    <strong>
                      {draft.minCsfd ? `${draft.minCsfd}%` : "Any"}
                    </strong>
                  </span>

                  <input
                    type="range"
                    min={0}
                    max={95}
                    step={5}
                    value={draft.minCsfd}
                    onChange={event =>
                      updateDraft(
                        "minCsfd", Number(event.target.value)
                      )
                    }
                  />
                </label>
              )}
              </div>
            </>
          ) : (
            <p className="cinema-note">
              Advanced filters are available in Discover, Popular,
              Top Rated and Newest.
            </p>
          )}

          <div className="cinema-filter-footer">
            <div className="cinema-filter-toggles">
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

                Hide titles already in DINOCINEMA
              </label>

              {mode === "discover" && (
                <label className="cinema-checkbox">
                  <input
                    type="checkbox"
                    checked={draft.qualityMode === "curated"}
                    onChange={event =>
                      updateDraft(
                        "qualityMode",
                        event.target.checked ? "curated" : "all",
                      )
                    }
                  />

                  Curated quality filter (hide low-vote & clutter)
                </label>
              )}
            </div>

            <div className="cinema-filter-actions">
              <button type="button" onClick={resetFilters}>RESET</button>

              <button
                type="button"
                className="cinema-primary"
                onClick={applyFilters}
              >
                APPLY FILTERS
              </button>
            </div>
          </div>

          {filterError && (
            <p className="cinema-error">{filterError}</p>
          )}
        </div>
      </details>

      <div className="cinema-results-heading">
        <h2>{collectionName || heading}</h2>

        {mode === "search" && (
          <nav
            className="cinema-search-scope"
            aria-label="Search media type"
          >
            {(["all", "movie", "tv"] as const).map(value => (
              <button
                type="button"
                key={value}
                className={searchScope === value ? "active" : ""}
                aria-pressed={searchScope === value}
                onClick={() => {
                  if (searchScope === value) return;
                  setSearchScope(value);
                  restartCatalog();
                }}
              >
                {value === "all"
                  ? "All"
                  : value === "movie" ? "Movies" : "TV Series"}
              </button>
            ))}
          </nav>
        )}

        {mode === "discover" && (
          <div
            className="cinema-discover-sort-bar"
            role="group"
            aria-label="Discover sort order"
          >
            {DISCOVER_SORT_OPTIONS.filter(option =>
              !option.platformOnly || Boolean(activePlatform)
            ).map(option => {
              const isActive = applied.sortBy === option.value;
              return (
                <button
                  type="button"
                  key={option.value}
                  className={
                    "cinema-discover-sort-pill" +
                    (isActive ? " active" : "") +
                    (option.shuffle ? " is-shuffle" : "") +
                    (option.platformOnly ? " is-trending" : "")
                  }
                  aria-pressed={isActive}
                  disabled={loading}
                  title={
                    option.shuffle && isActive
                      ? `Click again to re-shuffle (${option.label})`
                      : option.label
                  }
                  onClick={() => {
                    const nextFilters: Filters = {
                      ...applied,
                      sortBy: option.value,
                    };
                    setApplied(nextFilters);
                    setDraft(nextFilters);
                    restartCatalog();
                  }}
                >
                  {option.platformOnly && (
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" />
                      <polyline points="16 7 22 7 22 13" />
                    </svg>
                  )}
                  {option.shuffle && (
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.9"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <path d="M3 7h3l12 10h3M17 13l4 4-4 4" />
                      <path d="M3 17h3l12-10h3M17 3l4 4-4 4" />
                    </svg>
                  )}
                  <span>{option.label}</span>
                </button>
              );
            })}
          </div>
        )}

        <span>
          {!loading &&
            isPlatformTrending &&
            result?.catalog_source === "justwatch_trending" && (
            <em
              className="cinema-live-trending-badge"
              title="Live trending ranking for Slovakia via JustWatch"
            >
              <i aria-hidden="true" />
              LIVE · JustWatch SK
            </em>
          )}
          {loading
            ? "LOADING..."
            : `${visibleItems.length.toLocaleString("en-US")} loaded / ${(result?.total_results ?? 0).toLocaleString("en-US")} total`}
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

      {mode === "discover" &&
        !loading && !error &&
        result?.indexed_titles === 0 && (
          <p className="cinema-note">
            The local catalog is being prepared.
            Select Popular to browse while the index
            is unavailable.
          </p>
        )}

      {!loading && !error && !visibleItems.length &&
        !(mode === "discover" &&
          result?.indexed_titles === 0) && (
        <p className="cinema-note">
          No matching titles on the loaded pages.
          Try different filters or load more.
        </p>
      )}

      <div className="cinema-movie-grid">

        {visibleItems.map(item => (
          <CinemaCatalogCard
            key={item.key}
            item={item}
            owned={Boolean(library?.has(item.key))}
            showMediaBadge={
              mode === "search" && searchScope === "all"
            }
            ratingLogo={cinemaRatingTmdbLogo}
            onOpen={() => openTitle(item)}
          />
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

function CinemaCatalogCard({
  item,
  owned,
  showMediaBadge = false,
  ratingLogo,
  onOpen,
  cachedOnly = false,
}: {
  item: CinemaCardItem & {
    csfd_id?: number | null;
    csfd_url?: string | null;
  };
  owned: boolean;
  showMediaBadge?: boolean;
  ratingLogo: string;
  onOpen: () => void;
  cachedOnly?: boolean;
}) {
  const hasCachedRating =
    typeof item.csfd_rating === "number" &&
    item.csfd_rating > 0 &&
    item.csfd_rating <= 100;

  const { cardRef, result } = useCsfdRating<HTMLDivElement>(
    item.media_type,
    item.id,
    !cachedOnly && !hasCachedRating,
  );

  const csfdRating = hasCachedRating
    ? item.csfd_rating
    : result?.csfd_rating ?? null;

  return (
    <div
      className="cinema-movie cinema-linked-card"
      ref={cardRef}
    >
      <FavoriteButton item={{
        ...item,
        csfd_rating: csfdRating,
        csfd_id: result?.csfd_id ?? item.csfd_id,
      }} />
      <button
        type="button"
        className="cinema-card-open"
        aria-label={`Explore ${item.title}`}
        onClick={onOpen}
      />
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



              {owned && (
                <span className="cinema-owned">
                  ✓ IN LIBRARY
                </span>
              )}

              {showMediaBadge && (
                <span className="cinema-media-type-badge">
                  {item.media_type === "tv" ? "TV" : "MOVIE"}
                </span>
              )}

              <span className="cinema-poster-action">
                MOVIE HUNT →
              </span>
            </div>

            <div className="cinema-movie-info">
              <strong title={item.title}>
                {item.title}
              </strong>
              <small>{item.year || "—"}</small>
              {item.role && (
                <em className="cinema-card-role" title={item.role}>
                  {item.role}
                </em>
              )}





<span className="cinema-card-ratings">
                {item.tmdb_rating != null && (
                  <strong className="cinema-rating cinema-rating-tmdb">
                    <img
                    className="cinema-score-logo"
                    src={ratingLogo}
                    alt="TMDB"
                    loading="lazy"
                  />
                  <span className="cinema-score-value">
                    {Math.round(item.tmdb_rating)}<small>%</small>
                  </span>
                  </strong>
                )}

                <CsfdRatingLink
                  title={item.title}
                  rating={csfdRating}
                  csfdId={result?.csfd_id ?? item.csfd_id}
                  csfdUrl={result?.csfd_url ?? item.csfd_url}
                />
              </span>
</div>
          </div>
  );
}

type CinemaHistoryEntry = {
  item: MediaItem;
  href: string;
  scrollY: number;
};

function readCinemaHistory(): CinemaHistoryEntry | null {
  const entry = window.history.state
    ?.dinocinemaDetail as CinemaHistoryEntry | undefined;

  if (
    !entry?.item ||
    entry.href !== window.location.href ||
    typeof entry.scrollY !== "number"
  ) {
    return null;
  }

  return entry;
}
