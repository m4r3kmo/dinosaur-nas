import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";

import type { ReactNode } from "react";
import type { MediaItem } from "./types";
import { authFetch } from "../authFetch";

import "./favorites.css";

export type FavoriteItem = MediaItem & {
  added_at: string;
};

function favoriteKey(item: MediaItem) {
  return `${item.media_type}:${item.id}`;
}

type FavoritesState = {
  items: FavoriteItem[];
  ready: boolean;
  error: string;
  pending: Set<string>;
  toggle: (item: MediaItem) => Promise<void>;
  reload: () => void;
};

const FavoritesContext =
  createContext<FavoritesState | null>(null);

export function useFavorites() {
  return useContext(FavoritesContext);
}

export function FavoritesProvider({
  children,
}: {
  children: ReactNode;
}) {
  const [items, setItems] = useState<FavoriteItem[]>([]);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [pending, setPending] =
    useState<Set<string>>(new Set());

  const locks = useRef(new Set<string>());

  useEffect(() => {
    const controller = new AbortController();

    setReady(false);
    setError("");

    authFetch("/api/discover/favorites", {
      signal: controller.signal,
    })
      .then(async response => {
        if (!response.ok) {
          throw new Error("Unable to load favorites");
        }
        return response.json();
      })
      .then(data => {
        if (!controller.signal.aborted) {
          setItems(data.items);
          setReady(true);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setError("Unable to load favorites.");
        }
      });

    return () => controller.abort();
  }, [revision]);

  async function toggle(item: MediaItem) {
    const key = favoriteKey(item);

    if (!ready || locks.current.has(key)) return;

    locks.current.add(key);
    setPending(new Set(locks.current));
    setError("");

    const previous = items.find(
      entry => favoriteKey(entry) === key
    );

    const snapshot: FavoriteItem = {
      ...item,
      added_at: new Date().toISOString(),
    };

    setItems(current => previous
      ? current.filter(entry => favoriteKey(entry) !== key)
      : [snapshot, ...current]
    );

    try {
      const response = await authFetch(
        `/api/discover/favorites/${item.media_type}/${item.id}`,
        previous
          ? { method: "DELETE" }
          : {
              method: "PUT",
              headers: {
                "Content-Type": "application/json",
              },
              body: JSON.stringify(item),
            }
      );

      if (!response.ok) {
        throw new Error("Unable to save favorite");
      }
    } catch {
      setItems(current => {
        const remaining = current.filter(
          entry => favoriteKey(entry) !== key
        );

        return previous
          ? [previous, ...remaining]
          : remaining;
      });

      setError("Unable to save favorite. Please retry.");
    } finally {
      locks.current.delete(key);
      setPending(new Set(locks.current));
    }
  }

  return (
    <FavoritesContext.Provider value={{
      items,
      ready,
      error,
      pending,
      toggle,
      reload: () => {
        if (!locks.current.size) {
          setRevision(value => value + 1);
        }
      },
    }}>
      {children}
    </FavoritesContext.Provider>
  );
}

export function HeartIcon({
  filled = false,
}: {
  filled?: boolean;
}) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill={filled ? "currentColor" : "none"}
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z" />
    </svg>
  );
}

export function FavoriteButton({
  item,
  inline = false,
  showLabel = false,
}: {
  item: MediaItem;
  inline?: boolean;
  showLabel?: boolean;
}) {
  const favorites = useFavorites();

  if (!favorites) return null;

  const key = favoriteKey(item);

  const active = favorites.items.some(
    entry => favoriteKey(entry) === key
  );

  const label = active
    ? "Remove from favorites"
    : "Add to favorites";

  return (
    <button
      type="button"
      className={[
        "cinema-favorite-button",
        active ? "is-favorite" : "",
        inline ? "is-inline" : "",
        showLabel ? "has-label" : "",
      ].filter(Boolean).join(" ")}
      aria-label={`${label}: ${item.title}`}
      aria-pressed={active}
      title={label}
      disabled={
        !favorites.ready || favorites.pending.has(key)
      }
      onClick={event => {
        event.preventDefault();
        event.stopPropagation();
        void favorites.toggle(item);
      }}
    >
      <HeartIcon filled={active} />
      {showLabel && (
        <span>{active ? "FAVORITED" : "FAVORITE"}</span>
      )}
    </button>
  );
}
