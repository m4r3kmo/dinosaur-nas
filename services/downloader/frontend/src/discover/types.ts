export type MediaType = "all" | "movie" | "tv";

export type Platform = {
  id: number;
  name: string;
  logo: string | null;
};

export type MediaItem = {
  detected_at?: string;
  streaming_additions?: StreamingAddition[];
  id: number;
  key: string;
  media_type: "movie" | "tv";
  title: string;
  local_title?: string | null;
  original_title: string;
  year: string;
  release_date: string;
  first_air_date?: string;
  season_number?: number | null;
  release_kind?: "new_movie" | "new_series" | "new_season";
  overview: string;
  poster: string | null;
  backdrop: string | null;
  tmdb_rating: number | null;
  genre_ids?: number[];
  tmdb_votes: number;
  csfd_rating: number | null;
  csfd_id?: number | null;
  csfd_url?: string | null;
  popularity: number;
  providers: Platform[];
  based_on?: string[];
  match_count?: number;
  role?: string;
};

export type PersonSummary = {
  id: number;
  name: string;
  profile: string | null;
  character?: string;
};

export type CollectionRef = {
  id: number;
  name: string;
  poster: string | null;
  backdrop: string | null;
};

export type CollectionDetail = CollectionRef & {
  overview: string;
  parts: MediaItem[];
};

export type PersonProfile = {
  id: number;
  name: string;
  biography: string;
  known_for_department: string;
  birthday: string;
  place_of_birth: string;
  profile: string | null;
  credits: MediaItem[];
};

export type ForYouResponse = {
  seed_count: number;
  items: MediaItem[];
};

export type CatalogResponse = {
  region: string;
  count: number;
  date_type: string;
  truncated: boolean;
  page_limit: number;
  max_pages: number;
  has_more: boolean;
  errors: {
    provider: string;
    media_type: string;
    error: string;
  }[];
  items: MediaItem[];
};

export type ProviderResponse = {
  region: string;
  movie: Platform[];
  tv: Platform[];
};

export type StreamingAddition = {
  provider_id: number;
  provider: string;
  detected_at: string;
};

export type StreamingCatalog = {
  provider_id: number;
  provider: string;
  media_type: "movie" | "tv";
  initialized: boolean;
  titles: number;
  pending_added: number;
  pending_removed: number;
  scanned_at: string | null;
};

export type StreamingStatus = {
  region: string;
  initialized_catalogs: number;
  total_catalogs: number;
  baseline_complete: boolean;
  tracked_entries: number;
  catalogs: StreamingCatalog[];
};

export type StreamingResponse = {
  region: string;
  total: number;
  count: number;
  limit: number;
  offset: number;
  has_more: boolean;
  items: MediaItem[];
  errors: {
    media_type: string;
    tmdb_id: number;
    error: string;
  }[];
};


export type GenreOption = {
  id: string;
  label: string;
  movie: number[];
  tv: number[];
};

export type GenreResponse = {
  genres: GenreOption[];
};
