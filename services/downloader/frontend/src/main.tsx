import { ConfirmProvider, useConfirm } from "./ConfirmDialog";
import { detectQuality } from "./fileQuality";
import { sanitizeMediaTitle } from "./mediaTitle";
import IdentityPanel from "./IdentityPanel";
import { authFetch } from "./authFetch";
import DinoSelect from "./DinoSelect";
import { safeThumbnail } from "./safeThumbnail";
import { useRef as useTransferRef } from "react";
import React, { useEffect, useLayoutEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";
import DiscoverPage from "./discover/CinemaPage";
import SeriesLibraryStatus from "./discover/SeriesLibraryStatus";
import type { MediaItem } from "./discover/types";
import SystemTelemetry from "./SystemTelemetry";
import dinosaurLogo from "./dinosaur.svg";

type Library = "movies" | "series" | "downloads";

type Provider = "fastshare" | "webshare";

const PROVIDER_NAMES: Record<Provider, string> = {
  fastshare: "FastShare",
  webshare: "Webshare",
};

const FILE_PAGE_SIZE = 8;

type Result = {
  provider: Provider;
  id: string;
  filename: string;
  resolution: string | null;
  size: number;
  duration: string | null;
  thumbnail: string | null;
  password_protected: boolean;
};

type Download = {
  id: string;
  provider?: Provider;
  source_id: string;
  filename: string;
  size: number;
  downloaded: number;
  progress: number;
  status: string;
  error: string | null;
  retry_count?: number;
  total_retries?: number;
  next_retry_at?: number | null;
  destination: string | null;
  import_status: string;
  import_error: string | null;
  import_bytes?: number | null;
  import_progress?: number | null;
};

function transferProvider(job: Download): Provider {
  if (job.provider === "webshare" || job.source_id.startsWith("webshare:")) {
    return "webshare";
  }

  return "fastshare";
}

function transferLibraryLabel(destination: string | null): string {
  if (!destination) return "Downloads";
  if (destination.includes("/movies/")) return "Movies";
  if (destination.includes("/series/")) return "TV Series";
  return "Downloads";
}

type Storage = {
  total: number;
  used: number;
  free: number;
};

type Selection = {
  mode: "download";
  id: string;
  filename: string;
  provider: Provider;
  query: string;
} | {
  mode: "import";
  id: string;
  filename: string;
};

function resultKey(file: {
  provider: Provider;
  id: string;
}) {
  return `${file.provider}:${file.id}`;
}

function queueSourceId(file: Result) {
  return file.provider === "webshare"
    ? `webshare:${file.id}`
    : file.id;
}

function formatSize(bytes: number) {
  return `${(bytes / 1024 ** 3).toFixed(2)} GiB`;
}

type TransferFilter =
  "all" | "active" | "queued" | "paused" | "completed" | "failed";

type TransferSample = {
  at: number;
  rate: number | null;
};

type TransferTelemetry = {
  rates: Record<string, number>;
  total: number | null;
  samples: TransferSample[];
};

function formatRate(rate: number | undefined | null) {
  if (rate == null) return "—";

  if (rate < 1024 * 1024) {
    return `${(rate / 1024).toFixed(1)} KiB/s`;
  }

  return `${(rate / 1024 ** 2).toFixed(2)} MiB/s`;
}

function formatETA(remaining: number, rate?: number) {
  if (!rate || rate <= 0) return "—";

  const seconds = Math.ceil(Math.max(0, remaining) / rate);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;

  return hours > 0
    ? `${hours}h ${minutes}m`
    : `${minutes}m ${String(rest).padStart(2, "0")}s`;
}

function formatRetryWait(nextRetryAt?: number | null) {
  if (!nextRetryAt) return "";

  const seconds = Math.ceil(nextRetryAt - Date.now() / 1000);

  if (seconds <= 0) return "shortly";

  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;

  return minutes > 0
    ? `in ${minutes}m ${String(rest).padStart(2, "0")}s`
    : `in ${seconds}s`;
}

function canRemoveTransfer(job: Download) {
  return (
    ["failed", "interrupted"].includes(job.status) ||
    (
      job.status === "completed" &&
      ["imported", "not_requested"].includes(job.import_status)
    )
  );
}

function canClearTransfer(job: Download) {
  return canRemoveTransfer(job) &&
    (
      job.status !== "completed" ||
      job.import_status === "imported"
    );
}

function transferCategory(job: Download): TransferFilter {
  if (job.status === "paused") return "paused";
  if (["pausing", "cancelling"].includes(job.status)) return "active";
  if (
    ["failed", "interrupted", "cancelled", "canceled"]
      .includes(job.status) ||
    ["failed", "error"].includes(job.import_status)
  ) {
    return "failed";
  }

  if (job.status === "running") return "active";
  if (
    job.status === "completed" &&
    ["importing", "pending", "scan_pending"].includes(job.import_status)
  ) {
    return "active";
  }
  if (job.status === "queued") return "queued";
  if (job.status === "completed") return "completed";

  return "all";
}

function formatImportStatus(job: Download): string {
  switch (job.import_status) {
    case "imported":
      return "✓ Dino snack secured";
    case "importing":
      return job.import_progress != null
        ? `Importing ${Math.min(100, job.import_progress).toFixed(0)}%`
        : "Importing...";
    case "pending":
      return "Import queued";
    case "scan_pending":
      return "Scanning Jellyfin...";
    case "scan_failed":
      return "Jellyfin scan failed";
    case "failed":
      return "Import failed";
    default:
      return `Import: ${job.import_status.replace(/_/g, " ")}`;
  }
}

function ThroughputGraph({
  samples
}: {
  samples: TransferSample[]
}) {
  const end = samples.length
    ? samples[samples.length - 1].at
    : 0;

  const maximum = Math.max(
    1024 ** 2,
    ...samples.map(sample => sample.rate ?? 0)
  );

  let drawing = false;

  const line = samples.map(sample => {
    if (sample.rate === null) {
      drawing = false;
      return "";
    }

    const x = 320 - (end - sample.at) / 60000 * 320;
    const y = 60 - sample.rate / maximum * 54;
    const command = drawing ? "L" : "M";

    drawing = true;

    return `${command}${x.toFixed(2)} ${y.toFixed(2)}`;
  }).join(" ");

  return (
    <div className="throughput-graph">
      <div className="graph-heading">
        <small>LIVE THROUGHPUT / 60 SEC</small>
        <small>MAX {formatRate(maximum)}</small>
      </div>

      <svg
        viewBox="0 0 320 64"
        preserveAspectRatio="none"
        role="img"
        aria-label="Transfer speed over the last 60 seconds"
      >
        {[6, 24, 42, 60].map(y => (
          <line
            key={y}
            x1="0"
            x2="320"
            y1={y}
            y2={y}
            stroke="#263326"
            strokeWidth="0.5"
          />
        ))}

        <path
          d={line}
          fill="none"
          stroke="#a3e635"
          strokeWidth="1.5"
          vectorEffect="non-scaling-stroke"
        />
      </svg>

      <div className="graph-heading">
        <small>-60s</small>
        <small>NOW</small>
      </div>
    </div>
  );
}

function fileTitle(filename: string) {
  return filename.replace(/\.[^.]+$/, "");
}

async function api<T>(
  path: string,
  options?: RequestInit
): Promise<T> {
  const response = await authFetch(`/api/${path}`, options);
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


function publicError(message: string) {
  if (/fast[\s._-]*share|https?:\/\//i.test(message)) {
    return "Remote service request failed. Please try again.";
  }

  return message;
}

function App() {
  const confirm = useConfirm();

  const [discoverOpen, setDiscoverOpen] = useState(
    window.location.hash !== "#/downloads"
  );
  const [discoverMounted, setDiscoverMounted] = useState(
    window.location.hash !== "#/downloads"
  );

  const discoverOpenRef = useTransferRef(discoverOpen);
  const discoverScrollRef = useTransferRef(0);
  const previousDiscoverOpenRef = useTransferRef(discoverOpen);

  useLayoutEffect(() => {
    discoverOpenRef.current = discoverOpen;
  }, [discoverOpen]);

  useEffect(() => {
    function syncPage() {
      const nextDiscoverOpen =
        window.location.hash !== "#/downloads";

      if (discoverOpenRef.current && !nextDiscoverOpen) {
        discoverScrollRef.current = window.scrollY;
      }

      if (nextDiscoverOpen) {
        setDiscoverMounted(true);
      }

      setDiscoverOpen(nextDiscoverOpen);
    }

    window.addEventListener("hashchange", syncPage);
    window.addEventListener("popstate", syncPage);

    return () => {
      window.removeEventListener("hashchange", syncPage);
      window.removeEventListener("popstate", syncPage);
    };
  }, []);

  useLayoutEffect(() => {
    const wasDiscoverOpen = previousDiscoverOpenRef.current;
    previousDiscoverOpenRef.current = discoverOpen;

    if (wasDiscoverOpen === discoverOpen) return;

    window.scrollTo({
      top: discoverOpen ? discoverScrollRef.current : 0,
      left: 0,
      behavior: "instant",
    });
  }, [discoverOpen]);

  function openDiscover() {
    setDiscoverSeries(null);

    const state = window.history.state as {
      dinocinemaFromDiscover?: boolean;
    } | null;

    if (
      window.location.hash === "#/downloads" &&
      state?.dinocinemaFromDiscover === true &&
      window.history.length > 1
    ) {
      window.history.back();
      return;
    }

    setDiscoverMounted(true);

    if (window.location.hash === "#/downloads") {
      window.history.pushState(null, "", "#/discover");
    }

    setDiscoverOpen(true);
  }

  function closeDiscover() {
    if (discoverOpenRef.current) {
      discoverScrollRef.current = window.scrollY;
    }

    if (window.location.hash !== "#/downloads") {
      window.history.pushState(
        { dinocinemaFromDiscover: true },
        "",
        "#/downloads",
      );
    }

    setDiscoverOpen(false);
  }

  const [discoverSeries, setDiscoverSeries] =
    useState<MediaItem | null>(null);

  const [query, setQuery] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchMessage, setBatchMessage] = useState("");
  const [searchedQuery, setSearchedQuery] = useState("");
  const [results, setResults] = useState<Result[]>([]);
  const [downloads, setDownloads] = useState<Download[]>([]);
  const [queuePaused, setQueuePaused] = useState(false);

  const [transferFilter, setTransferFilter] =
    useState<TransferFilter>("all");

  const [telemetry, setTelemetry] = useState<TransferTelemetry>({
    rates: {},
    total: null,
    samples: [],
  });

  const previousTransfer = useTransferRef<{
    at: number;
    jobs: Download[];
  } | null>(null);

  const refreshSequence = useTransferRef(0);
  const searchGeneration = useTransferRef(0);

  const [historyBusy, setHistoryBusy] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [storage, setStorage] = useState<Storage | null>(null);

  const [resolution, setResolution] = useState("All");
  const [source, setSource] =
    useState<"all" | Provider>("all");

  const [filePage, setFilePage] = useState(1);
  const [sourceWarning, setSourceWarning] = useState("");
  const [sortOrder, setSortOrder] = useState<
    "default" | "size-desc" | "size-asc"
  >("size-desc");
  const [loading, setLoading] = useState(false);
  const [connected, setConnected] = useState(false);
  const [appVersion, setAppVersion] = useState("");
  const [error, setError] = useState("");

  const [selection, setSelection] =
    useState<Selection | null>(null);

  const [library, setLibrary] =
    useState<Library>("movies");

  const [title, setTitle] = useState("");
  const [existingSeries, setExistingSeries] = useState<string[]>([]);
  const [seriesLookupFailed, setSeriesLookupFailed] = useState(false);

  const [season, setSeason] = useState(1);
  const [episode, setEpisode] = useState(1);

  const [submitting, setSubmitting] = useState(false);
  const [dialogError, setDialogError] = useState("");

  function updateTelemetry(jobs: Download[]) {
    const now = performance.now();
    const previous = previousTransfer.current;

    if (previous && now - previous.at < 1000) return;

    previousTransfer.current = { at: now, jobs };

    const rates: Record<string, number> = {};
    const active = jobs.filter(job => job.status === "running");

    const elapsed = previous
      ? (now - previous.at) / 1000
      : 0;

    if (previous && elapsed > 0 && elapsed <= 15) {
      for (const job of active) {
        const old = previous.jobs.find(item => item.id === job.id);

        if (!old) continue;

        const delta = job.downloaded - old.downloaded;

        if (delta < 0) continue;

        rates[job.id] = delta / elapsed;
      }
    }

    const total = active.length === 0
      ? 0
      : active.every(job => rates[job.id] !== undefined)
        ? active.reduce((sum, job) => sum + rates[job.id], 0)
        : null;

    setTelemetry(current => ({
      rates,
      total,
      samples: [
        ...current.samples.filter(
          sample => now - sample.at <= 60000
        ),
        { at: now, rate: total }
      ],
    }));
  }

  async function refresh() {
    const sequence = ++refreshSequence.current;

    try {
      const [jobs, disk, queueState] = await Promise.all([
        api<Download[]>("downloads"),
        api<Storage>("storage"),
        api<{ paused: boolean }>("downloads/queue"),
      ]);

      if (sequence !== refreshSequence.current) return;

      updateTelemetry(jobs);
      setDownloads(jobs);
      setStorage(disk);
      setQueuePaused(Boolean(queueState?.paused));
      setConnected(true);
    } catch {
      if (sequence !== refreshSequence.current) return;

      previousTransfer.current = null;

      setTelemetry({
        rates: {},
        total: null,
        samples: [],
      });

      setConnected(false);
    }
  }

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;

    async function poll() {
      await refresh();

      if (!stopped) {
        timer = setTimeout(poll, 2000);
      }
    }

    void poll();

    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();

    authFetch("/api/health", { signal: controller.signal })
      .then(response => (response.ok ? response.json() : null))
      .then(data => {
        if (
          !controller.signal.aborted &&
          typeof data?.version === "string" &&
          data.version.trim()
        ) {
          setAppVersion(data.version.trim());
        }
      })
      .catch(() => {});

    return () => controller.abort();
  }, []);

  async function search(event: React.FormEvent) {
    event.preventDefault();
    setDiscoverSeries(null);
    await runSearch(query);
  }

  async function runSearch(value: string) {
    const term = value.trim();

    if (term.length < 2 || batchBusy || loading) return;

    const generation = ++searchGeneration.current;

    setLoading(true);
    setError("");
    setResults([]);
    setSelectedIds([]);
    setSearchedQuery("");
    setBatchMessage("");
    setSourceWarning("");
    setSource("all");
    setResolution("All");
    setFilePage(1);

    try {
      const data = await api<{
        results: Result[];
        sources: Record<string, {
          status: string;
          total: number;
        }>;
      }>(
        `search/providers?query=${encodeURIComponent(term)}&limit=100`
      );

      if (generation !== searchGeneration.current) return;

      setResults(data.results.map(file => ({
        ...file,
        resolution: detectQuality(file),
      })));

      const unavailable = Object.entries(data.sources)
        .filter(([, info]) => info.status !== "ok")
        .map(([name]) =>
          PROVIDER_NAMES[name as Provider] || name
        );

      setSourceWarning(
        unavailable.length
          ? `Unavailable sources: ${unavailable.join(", ")}`
          : ""
      );
      setSelectedIds([]);
      setBatchMessage("");
      setSearchedQuery(term);
    } catch (err) {
      if (generation === searchGeneration.current) {
        setError(String(err));
      }
    } finally {
      if (generation === searchGeneration.current) {
        setLoading(false);
      }
    }
  }

  function toggleFile(id: string) {
    setSelectedIds(previous =>
      previous.includes(id)
        ? previous.filter(item => item !== id)
        : [...previous, id]
    );
  }

  async function queueSelected() {
    if (batchBusy || loading || !connected) return;

    const files = results.filter(file =>
      selectedIds.includes(resultKey(file)) &&
      canQueueFile(file)
    );

    if (!files.length) return;

    const confirmed = await confirm({
      title: `Queue ${files.length} files`,
      message: "Only download files you have permission to download. Continue?",
      confirmLabel: `Queue ${files.length} files`,
    });

    if (!confirmed) return;

    const generation = searchGeneration.current;

    setBatchBusy(true);
    setBatchMessage("");
    setError("");

    let queued = 0;
    const failed: string[] = [];

    try {
      for (const file of files) {
        try {
          await api("downloads", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
            },
            body: JSON.stringify({
              query: searchedQuery,
              provider: file.provider,
              file_id: file.id,
              library: "downloads",
              title: null,
              season: null,
              episode: null,
            }),
          });

          queued++;

          setSelectedIds(previous =>
            previous.filter(id => id !== resultKey(file))
          );
        } catch (err) {
          failed.push(
            `${file.filename}: ${publicError(String(err))}`
          );
        }
      }

      if (generation === searchGeneration.current) {
        setBatchMessage(`${queued} / ${files.length} files queued`);

        if (failed.length) {
          setError(failed.join("\n"));
        }
      }

      await refresh();
    } finally {
      setBatchBusy(false);
    }
  }

  function normalizeMovieTitle(value: string) {
    let name = sanitizeMediaTitle(value);

    const release = name.match(
      /[ ._-]+(?:4320p|2160p|1080p|720p|480p|UHD|Blu[ ._-]?Ray|WEB[ ._-]?(?:DL|Rip)|HEVC|[hx][ ._-]?26[45])(?=$|[\s._()-])/i
    );

    if (release && release.index !== undefined) {
      name = name
        .slice(0, release.index)
        .replace(/[ ._-]+$/, "");

      if (name.includes(".") && !/\s/.test(name)) {
        name = name.replace(/\./g, " ");
      }
    }

    return sanitizeMediaTitle(
      name.replace(
        /(\((?:19|20)\d{2}\))\s*\((?:CZ[- ._]?EN|CZ[- ._]?SK|CZ|EN|SK|CZE|ENG|SVK)\)$/i,
        "$1"
      )
    );
  }

  function normalizeSeriesTitle(value: string) {
    const clean = sanitizeMediaTitle(value);

    const match = clean.match(
      /(?<![A-Za-z0-9])S\d{1,3}[\s._-]*E\d{1,3}(?!\d)/i
    );

    if (!match || match.index === undefined) {
      return clean;
    }

    let name = clean
      .slice(0, match.index)
      .replace(/[ ._-]+$/, "");

    if (name.includes(".") && !/\s/.test(name)) {
      name = name.replace(/\./g, " ");
    }

    return sanitizeMediaTitle(name.replace(/\s+/g, " "));
  }

  function seriesKey(value: string) {
    const match = value.match(
      /\s*\(((?:19|20)\d{2})\)$/
    );

    const name = match
      ? value.slice(0, match.index ?? 0)
      : value;

    const folded = name
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "");

    return {
      key: folded.toLowerCase()
        .replace(/[ ._:-]+/g, " ").trim(),
      year: match?.[1] || null,
    };
  }

  function resolveSeriesTitle(value: string) {
    const name = normalizeSeriesTitle(value);

    if (existingSeries.includes(name)) {
      return name;
    }

    const incoming = seriesKey(name);

    const matches = existingSeries.filter(existing => {
      const candidate = seriesKey(existing);

      return candidate.key === incoming.key &&
        (!candidate.year ||
         !incoming.year ||
         candidate.year === incoming.year);
    });

    return matches.length === 1 ? matches[0] : name;
  }

  async function loadExistingSeries() {
    setSeriesLookupFailed(false);

    try {
      const response = await api("library/series") as {
        series: string[];
      };

      setExistingSeries(response.series);
    } catch {
      setExistingSeries([]);
      setSeriesLookupFailed(true);
    }
  }

  function initializeMediaSelection(filename: string) {
    const name = fileTitle(filename);

    const match = name.match(
      /(?<![A-Za-z0-9])S(\d{1,3})[\s._-]*E(\d{1,3})(?!\d)/i
    );

    const seriesTitle = normalizeSeriesTitle(name);

    if (match && Number(match[2]) > 0 && seriesTitle) {
      setLibrary("series");
      setTitle(seriesTitle);
      setSeason(Number(match[1]));
      setEpisode(Number(match[2]));
    } else {
      setLibrary("movies");
      setTitle(normalizeMovieTitle(name));
      setSeason(1);
      setEpisode(1);
    }

    setDialogError("");
    void loadExistingSeries();
  }

  function openDownload(file: Result) {
    if (!canQueueFile(file)) return;

    setSelection({
      mode: "download",
      provider: file.provider,
      id: file.id,
      filename: file.filename,
      query: searchedQuery,
    });

    initializeMediaSelection(file.filename);
  }

  function openImport(job: Download) {
    setSelection({
      mode: "import",
      id: job.id,
      filename: job.filename,
    });

    initializeMediaSelection(job.filename);
  }

  async function submitSelection(
    event: React.FormEvent
  ) {
    event.preventDefault();

    if (!selection || submitting) return;

    if (
      library !== "downloads" &&
      !sanitizeMediaTitle(title)
    ) {
      setDialogError("Media title is required");
      return;
    }

    if (selection.mode === "download") {
      const confirmed = await confirm({
        title: "Start download",
        message: "Only download files you have permission to download. Continue?",
        confirmLabel: "Start download",
      });

      if (!confirmed) return;
    }

    setSubmitting(true);
    setDialogError("");

    const importOptions = {
      library,
      title:
        library === "downloads"
          ? null
          : library === "series"
            ? resolveSeriesTitle(title)
            : normalizeMovieTitle(title),
      season:
        library === "series" ? season : null,
      episode:
        library === "series" ? episode : null,
    };

    try {
      if (selection.mode === "download") {
        await api("downloads", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            query: selection.query,
            provider: selection.provider,
            file_id: selection.id,
            ...importOptions,
          }),
        });
      } else {
        await api(
          `downloads/${selection.id}/import`,
          {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
            },
            body: JSON.stringify(importOptions),
          }
        );
      }

      setSelection(null);
      await refresh();
    } catch (err) {
      setDialogError(String(err));
    } finally {
      setSubmitting(false);
    }
  }

  function destinationPreview() {
    if (!selection) return "";

    const extension =
      selection.filename.match(/\.[^.]+$/)?.[0]
        ?.toLowerCase() || "";

    if (library === "movies") {
      const movieTitle = normalizeMovieTitle(title);
      return `/media/movies/${movieTitle}/${movieTitle}${extension}`;
    }

    if (library === "series") {
      const seriesTitle = resolveSeriesTitle(title);
      const s = String(season).padStart(2, "0");
      const e = String(episode).padStart(2, "0");

      return (
        `/media/series/${seriesTitle}/Season ${s}/` +
        `${seriesTitle} S${s}E${e}${extension}`
      );
    }

    return (
      `/media/downloads/<job-id>/` +
      selection.filename
    );
  }

  function canQueueFile(file: Result) {
    return !file.password_protected &&
      file.size > 0 &&
      !downloads.some(
        job => job.source_id === queueSourceId(file)
      );
  }

  const filteredResults = results
    .filter(file =>
      (source === "all" || file.provider === source) &&
      (resolution === "All" || file.resolution === resolution)
    )
    .sort((a, b) => {
      if (sortOrder === "size-desc") {
        return b.size - a.size;
      }

      if (sortOrder === "size-asc") {
        return a.size - b.size;
      }

      return 0;
    });

  const selectedCount = results.filter(file =>
    selectedIds.includes(resultKey(file)) &&
    canQueueFile(file)
  ).length;

  const pageCount = Math.max(
    1,
    Math.ceil(filteredResults.length / FILE_PAGE_SIZE)
  );

  const currentPage = Math.min(filePage, pageCount);
  const pageStart = (currentPage - 1) * FILE_PAGE_SIZE;

  const paginatedResults = filteredResults.slice(
    pageStart,
    pageStart + FILE_PAGE_SIZE
  );

  function renderFilePagination(bottom = false) {
    if (pageCount <= 1) return null;

    function changePage(next: number) {
      setFilePage(Math.max(1, Math.min(next, pageCount)));

      if (bottom) {
        document.getElementById("download-result-start")
          ?.scrollIntoView({ block: "start" });
      }
    }

    return (
      <nav
        className="nas-file-pagination"
        aria-label={bottom ? "Bottom pagination" : "Top pagination"}
      >
        <span>
          Showing {pageStart + 1}–{
            Math.min(
              pageStart + FILE_PAGE_SIZE,
              filteredResults.length
            )
          } of {filteredResults.length} results
        </span>

        <div>
          <button
            type="button"
            disabled={currentPage === 1 || batchBusy}
            onClick={() => changePage(currentPage - 1)}
          >
            ← Previous
          </button>

          <DinoSelect
            ariaLabel="Results page"
            compact
            value={currentPage}
            disabled={batchBusy}
            options={Array.from(
              { length: pageCount },
              (_, i) => i + 1
            ).map(number => ({
              value: String(number),
              label: `${number} / ${pageCount}`,
            }))}
            onChange={val => changePage(Number(val))}
          />

          <button
            type="button"
            disabled={currentPage === pageCount || batchBusy}
            onClick={() => changePage(currentPage + 1)}
          >
            Next →
          </button>
        </div>
      </nav>
    );
  }

  async function toggleQueuePause() {
    if (!connected || historyBusy) return;

    setHistoryBusy(true);
    setHistoryError("");

    try {
      const action = queuePaused ? "resume" : "pause";
      const state = await api<{ paused: boolean }>(
        `downloads/queue?action=${action}`,
        { method: "POST" }
      );
      setQueuePaused(Boolean(state.paused));
      await refresh();
    } catch (err) {
      setHistoryError(String(err));
    } finally {
      setHistoryBusy(false);
    }
  }

  async function controlTransfer(
    job: Download,
    action: "pause" | "resume" | "cancel" | "retry-import"
  ) {
    if (!connected || historyBusy) return;

    if (action === "cancel") {
      const confirmed = await confirm({
        title: "Cancel transfer",
        message:
          `Cancel ${job.filename} and delete its incomplete .part file?\n` +
          "Files already imported to Jellyfin will not be affected.",
        confirmLabel: "Cancel transfer",
        tone: "danger",
      });

      if (!confirmed) return;
    }

    setHistoryBusy(true);
    setHistoryError("");

    try {
      const endpoint = action === "retry-import"
        ? "retry-import"
        : `control?action=${action}`;

      await api(
        `downloads/${encodeURIComponent(job.id)}/${endpoint}`,
        { method: "POST" }
      );

      await refresh();

    } catch (err) {
      setHistoryError(String(err));
    } finally {
      setHistoryBusy(false);
    }
  }

  async function removeTransfer(job: Download) {
    if (historyBusy || !canRemoveTransfer(job)) return;

    const warning = job.import_status === "not_requested" &&
      job.status === "completed"
      ? "\nManual import from Downloader will no longer be available."
      : "";

    const note = ["failed", "interrupted"].includes(job.status)
      ? "Incomplete .part file will be removed; imported media on NAS will not be deleted."
      : "Files on NAS will not be deleted.";

    const confirmed = await confirm({
      title: "Remove from history",
      message: `Remove ${job.filename} from history?\n${note}${warning}`,
      confirmLabel: "Remove",
      tone: "danger",
    });

    if (!confirmed) return;

    setHistoryBusy(true);
    setHistoryError("");

    try {
      await api(`downloads/${encodeURIComponent(job.id)}`, {
        method: "DELETE",
      });

      await refresh();
    } catch (err) {
      setHistoryError(String(err));
    } finally {
      setHistoryBusy(false);
    }
  }

  async function clearHistory() {
    if (historyBusy) return;

    const confirmed = await confirm({
      title: "Clear transfer history",
      message:
        "Clear imported and failed transfers from history?\n" +
        "Incomplete .part files from failed transfers will be removed; imported media on NAS will not be deleted.",
      confirmLabel: "Clear history",
      tone: "danger",
    });

    if (!confirmed) return;

    setHistoryBusy(true);
    setHistoryError("");

    try {
      await api("downloads/history", {
        method: "DELETE",
      });

      await refresh();
    } catch (err) {
      setHistoryError(String(err));
    } finally {
      setHistoryBusy(false);
    }
  }

  const clearableCount = downloads.filter(
    canClearTransfer
  ).length;

  const transferCounts: Record<TransferFilter, number> = {
    all: downloads.length,
    active: downloads.filter(
      job => transferCategory(job) === "active"
    ).length,
    queued: downloads.filter(
      job => transferCategory(job) === "queued"
    ).length,
    paused: downloads.filter(
      job => transferCategory(job) === "paused"
    ).length,
    completed: downloads.filter(
      job => transferCategory(job) === "completed"
    ).length,
    failed: downloads.filter(
      job => transferCategory(job) === "failed"
    ).length,
  };

  const transferTabs: TransferFilter[] = [
    "all", "active", "queued", "paused", "completed", "failed"
  ];

  const visibleDownloads = downloads
    .filter(job =>
      transferFilter === "all" ||
      transferCategory(job) === transferFilter
    )
    .sort((a, b) => {
      const order: TransferFilter[] = [
        "active", "queued", "paused", "failed", "completed", "all"
      ];

      return order.indexOf(transferCategory(a)) -
        order.indexOf(transferCategory(b));
    });

  function goHome() {
    searchGeneration.current++;

    setQuery("");
    setSearchedQuery("");
    setResults([]);
    setSelectedIds([]);
    setBatchMessage("");
    setResolution("All");
    setSortOrder("size-desc");
    setSource("all");
    setFilePage(1);
    setSourceWarning("");
    setError("");
    setLoading(false);

    scrollToSection("file-search");
  }

  function scrollToSection(id: string) {
    const section = document.getElementById(id);

    section?.focus({ preventScroll: true });

    section?.scrollIntoView({
      behavior: window.matchMedia(
        "(prefers-reduced-motion: reduce)"
      ).matches ? "auto" : "smooth",
      block: "start",
    });
  }

  function openTransfers(filter: TransferFilter) {
    setTransferFilter(filter);
    scrollToSection("transfer-monitor");
  }

  function searchFromDiscover(
    item: MediaItem,
    episodeQuery?: string
  ) {
    if (loading || batchBusy) return;

    setDiscoverSeries(
      item.media_type === "tv" ? item : null
    );

    const term = (episodeQuery ?? item.title).trim();

    setQuery(term);
    setResolution("All");
    setResults([]);
    setSelectedIds([]);
    setSearchedQuery("");
    setBatchMessage("");
    setError("");

    closeDiscover();
    void runSearch(term);
  }

  return (
    <>
      {discoverMounted && (
        <main
          className="cinema-shell"
          hidden={!discoverOpen}
        >
          <DiscoverPage
            active={discoverOpen}
            activeDownloads={
              transferCounts.active + transferCounts.queued
            }
            failedDownloads={transferCounts.failed}
            onBack={closeDiscover}
            onSearch={searchFromDiscover}
          />
        </main>
      )}

      {!discoverOpen && (
        <main className="downloader-shell">
      <header className="downloader-command-bar cinema-shell">
        <div className="dino-brand">
          <h1 className="brand">
            <button
              type="button"
              className="dino-home"
              title="Home"
              aria-label="Go to file search"
              onClick={goHome}
            >
              <img
                src={dinosaurLogo}
                alt=""
                className="dinosaur-logo"
              />
            </button>
            <span>DINOCINEMA_</span>
          </h1>
          <p className="brand-subtitle">
            FILE TRANSFER SYSTEM // DINOSAUR-NAS
          </p>
        </div>

        <div className="downloader-command-actions">
          <a
            className="downloader-hub-link"
            href="https://dinolab.space"
            aria-label="Open DINOLAB Hub"
            title="Open DINOLAB Hub"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="m3 10 9-7 9 7" />
              <path d="M5 9v12h14V9" />
              <path d="M9 21v-8h6v8" />
            </svg>
            <span>DINOLAB HUB</span>
          </a>

          <button
            type="button"
            className="downloader-catalog-link"
            aria-label="Open catalog"
            title="Catalog"
            onClick={openDiscover}
            disabled={loading || batchBusy}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <rect x="3" y="3" width="18" height="18" rx="2" />
              <path d="M7 3v18M17 3v18M3 8h4M3 16h4M17 8h4M17 16h4" />
            </svg>
            <span>CATALOG</span>
          </button>

          <IdentityPanel compact />
        </div>
      </header>

      <div className="downloader-telemetry-panel">
        <SystemTelemetry connected={connected} />
      </div>

      {discoverSeries && (
        <SeriesLibraryStatus
          key={discoverSeries.id}
          tmdbId={discoverSeries.id}
          title={discoverSeries.title}
          searchDisabled={loading || batchBusy}
          onEpisodeSearch={(season, episode) => {
            const code =
              `S${String(season).padStart(2, "0")}` +
              `E${String(episode).padStart(2, "0")}`;

            searchFromDiscover(
              discoverSeries,
              `${discoverSeries.title} ${code}`
            );
          }}
        />
      )}

      <div className="stats">
        <section className="quick-nav-card">
          <button
            type="button"
            className="quick-nav-button"
            aria-label="Active downloads: open transfer monitor"
            onClick={() => openTransfers("active")}
          />
          <small>Active downloads</small>
          <h2>
            {downloads.filter(
              (d) => d.status === "running"
            ).length}
          </h2>
        </section>

        <section className="quick-nav-card">
          <button
            type="button"
            className="quick-nav-button"
            aria-label="Queued: open transfer monitor"
            onClick={() => openTransfers("queued")}
          />
          <small>Queued</small>
          <h2>
            {downloads.filter(
              (d) => d.status === "queued"
            ).length}
          </h2>
        </section>

        <section className="quick-nav-card">
          <button
            type="button"
            className="quick-nav-button"
            aria-label="Available storage: open transfer monitor"
            onClick={() => openTransfers("all")}
          />
          <small>Available storage</small>
          <h2>
            {storage
              ? `${(
                  storage.free / 1024 ** 4
                ).toFixed(2)} TiB`
              : "—"}
          </h2>
        </section>
      </div>

      <section
        className="panel"
        id="file-search"
        tabIndex={-1}
      >
        <h2>File Search</h2>

        <form className="nas-search-form" onSubmit={search}>
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Dino snack hunt..."
            maxLength={200}
          />

          <button
            type="submit"
            className="nas-search-button"
            disabled={loading || batchBusy || !connected}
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
              <path d="m16 16 4 4" />
            </svg>
            <span>{loading ? "Searching..." : "Search"}</span>
          </button>
        </form>

        <div className="nas-filter-toolbar">
          <div className="nas-source-toolbar">
            {(["all", "fastshare", "webshare"] as const)
              .map(value => (
                <button
                  type="button"
                  key={value}
                  className={source === value ? "selected" : ""}
                  aria-pressed={source === value}
                  disabled={loading || batchBusy}
                  onClick={() => {
                    setSource(value);
                    setSelectedIds([]);
                    setFilePage(1);
                  }}
                >
                  {value === "all"
                    ? "All sources"
                    : PROVIDER_NAMES[value]}
                </button>
              ))}
          </div>

          <div className="filters">
            {["All", "2160p", "1080p", "720p"].map(
              (r) => (
                <button
                  key={r}
                  className={
                    resolution === r ? "selected" : ""
                  }
                  disabled={loading || batchBusy}
                  onClick={() => {
                    setResolution(r);
                    setSelectedIds([]);
                    setFilePage(1);
                  }}
                >
                  {r}
                </button>
              )
            )}
          </div>
        </div>

        {results.length > 0 && (
          <div className="sort-toolbar">
            <label htmlFor="result-sort">SORT BY</label>

            <DinoSelect
              id="result-sort"
              ariaLabel="Sort results"
              compact
              value={sortOrder}
              disabled={batchBusy}
              options={[
                { value: "default", label: "Default order" },
                { value: "size-desc", label: "Size: largest first" },
                { value: "size-asc", label: "Size: smallest first" },
              ]}
              onChange={val => {
                setSortOrder(val as typeof sortOrder);
                setFilePage(1);
              }}
            />
          </div>
        )}

        {results.length > 0 && (
          <div className="batch-toolbar">
            <span className="selection-counter">
              {selectedCount} FILES SELECTED
            </span>

            <button
              type="button"
              className="secondary-button"
              disabled={batchBusy || loading}
              onClick={() => setSelectedIds(previous =>
                Array.from(new Set([
                  ...previous,
                  ...paginatedResults
                    .filter(canQueueFile)
                    .map(resultKey)
                ]))
              )}
            >
              Select page
            </button>

            <button
              type="button"
              className="secondary-button"
              disabled={batchBusy}
              onClick={() => setSelectedIds([])}
            >
              Clear
            </button>

            <button
              type="button"
              disabled={
                batchBusy || loading ||
                !connected || selectedCount === 0
              }
              onClick={queueSelected}
            >
              {batchBusy
                ? "Queuing..."
                : `↓ Queue selected (${selectedCount})`}
            </button>
          </div>
        )}

        {batchMessage && (
          <p className="success-text" role="status">
            {batchMessage}
          </p>
        )}

        {error && (
          <p className="error batch-error">
            {publicError(error)}
          </p>
        )}

        {sourceWarning && (
          <p className="nas-source-warning" role="status">
            {sourceWarning}
          </p>
        )}

        <div id="download-result-start">
          {filteredResults.length > 0 && (
            <small className="nas-result-count">
              {filteredResults.length} RESULTS
            </small>
          )}
          {renderFilePagination()}
        </div>

        {paginatedResults.map((file) => {
          const key = resultKey(file);

          const exists = downloads.some(
            d => d.source_id === queueSourceId(file)
          );

          const unavailable = !canQueueFile(file);

          const thumbnail =
            safeThumbnail(file.thumbnail, file.provider);

          return (
            <article
              key={key}
              className={
                !unavailable && selectedIds.includes(key)
                  ? "result-selected"
                  : ""
              }
            >
              <div className="result-info">
                <label className="file-select">
                  <input
                    type="checkbox"
                    className="file-checkbox"
                    aria-label={`Select ${file.filename}`}
                    checked={
                      !unavailable && selectedIds.includes(key)
                    }
                    disabled={
                      unavailable || batchBusy ||
                      loading || !connected
                    }
                    onChange={() => toggleFile(key)}
                  />
                </label>
                {thumbnail && (
                  <img
                    className="thumbnail"
                    src={thumbnail}
                    alt=""
                    loading="lazy"
                    referrerPolicy="no-referrer"
                    onError={(e) => {
                      e.currentTarget.style.display =
                        "none";
                    }}
                  />
                )}

                <div>
                  <strong>{file.filename}</strong>

                  <p>
                    <span className={
                      `nas-provider ${file.provider}`
                    }>
                      {PROVIDER_NAMES[file.provider]}
                    </span>
                    {" · "}{formatSize(file.size)}
                    {file.resolution && (
                      <>{" · "}{file.resolution}</>
                    )}
                    {file.duration && (
                      <>{" · "}{file.duration}</>
                    )}
                  </p>
                </div>
              </div>

              <button
                disabled={unavailable || batchBusy || loading || !connected}
                onClick={() => openDownload(file)}
              >
                {exists ? "Added" :
                  file.password_protected ? "Locked" :
                  unavailable ? "Unavailable" : "↓ Download"}
              </button>
            </article>
          );
        })}

        {renderFilePagination(true)}

        {searchedQuery &&
          filteredResults.length === 0 && (
            <p>No matching results.</p>
          )}
      </section>

      <section
        className="panel transfer-monitor"
        id="transfer-monitor"
        tabIndex={-1}
      >
        <div className="transfer-heading">
          <h2>Download Monitor</h2>
          <div className="transfer-throughput">
            {connected && transferCounts.active > 0 && (
              <div className="transfer-dino-track" aria-hidden="true">
                <img src={dinosaurLogo} alt="" />
              </div>
            )}

            <span>
              ↓ {formatRate(telemetry.total)}
            </span>
          </div>
        </div>

        <ThroughputGraph samples={telemetry.samples} />

        <div className="transfer-controls">
          <div
            className="transfer-tabs"
            aria-label="Filter downloads"
          >
            {transferTabs.map(tab => {
              const count = transferCounts[tab];
              return (
                <button
                  key={tab}
                  type="button"
                  className={
                    `transfer-tab is-${tab}` +
                    (transferFilter === tab ? " selected" : "") +
                    (count === 0 ? " is-zero" : "")
                  }
                  aria-pressed={transferFilter === tab}
                  onClick={() => setTransferFilter(tab)}
                >
                  <span className="transfer-tab-label">{tab}</span>
                  <strong className="transfer-tab-count">
                    {count}
                  </strong>
                </button>
              );
            })}
          </div>

          <div className="history-actions">
            <button
              type="button"
              className={`transfer-control-button queue-toggle ${queuePaused ? "resume" : "pause"}`}
              disabled={!connected || historyBusy}
              onClick={toggleQueuePause}
            >
              {queuePaused ? (
                <>
                  <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                    <path d="M7 4L20 12L7 20Z" />
                  </svg>
                  Resume queue
                </>
              ) : (
                <>
                  <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                    <rect x="6" y="4" width="4" height="16" />
                    <rect x="14" y="4" width="4" height="16" />
                  </svg>
                  Pause queue
                </>
              )}
            </button>

            <button
              type="button"
              className="clear-history"
              disabled={
                !connected ||
                historyBusy ||
                clearableCount === 0
              }
              onClick={clearHistory}
            >
              Clear history
              <span className="clear-history-count">
                {clearableCount}
              </span>
            </button>
          </div>
        </div>

        {queuePaused && (
          <p className="queue-paused-banner" role="status">
            {transferCounts.active > 0
              ? "Queue paused — stopping active transfers cleanly; no new queued jobs will start."
              : "Queue paused — queued downloads are held until you resume the queue."}
          </p>
        )}

        {historyError && (
          <p className="error">
            {publicError(historyError)}
          </p>
        )}

        {visibleDownloads.length === 0 && (
          <p className="transfer-empty">
            No matching transfers.
          </p>
        )}

        <div
          className="transfer-list"
          role="region"
          aria-label="Transfer history"
          tabIndex={0}
        >
        {visibleDownloads.map((job) => (
          <div className="download" key={job.id}>
            <div className="download-header">
              <details className="transfer-filename">
                <summary title={job.filename}>
                  <strong>{job.filename}</strong>
                </summary>
              </details>

              <div className="transfer-status-actions">
                <span
                  className={`status ${
                    job.status === "completed" &&
                    job.import_status === "importing"
                      ? "importing"
                      : job.status
                  }`}
                >
                  {job.status === "completed" &&
                  job.import_status === "importing"
                    ? "importing"
                    : job.status}
                </span>

                {canRemoveTransfer(job) && (
                  <button
                    type="button"
                    className="remove-transfer"
                    title="Remove from history"
                    aria-label={`Remove ${job.filename} from history`}
                    disabled={!connected || historyBusy}
                    onClick={() => removeTransfer(job)}
                  >
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2.3"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <path d="M18 6 6 18" />
                      <path d="m6 6 12 12" />
                    </svg>
                  </button>
                )}
              </div>
            </div>

            <progress
              value={Math.min(100, job.progress)}
              max={100}
            />

            <div className="transfer-meta">
              <div className="transfer-meta-left">
                <small>
                  {job.status === "completed"
                    ? formatSize(job.size)
                    : `${formatSize(job.downloaded)} / ${formatSize(job.size)}`}
                  {" · "}
                  {Math.min(100, job.progress).toFixed(1)}%
                </small>

                <span className={`transfer-tag provider ${transferProvider(job)}`}>
                  {PROVIDER_NAMES[transferProvider(job)]}
                </span>

                <span className="transfer-tag library">
                  {transferLibraryLabel(job.destination)}
                </span>
              </div>

              {job.status === "completed" &&
               job.import_status !== "not_requested" && (
                <span className={`status ${job.import_status}`}>
                  {formatImportStatus(job)}
                </span>
              )}
            </div>

            {job.status === "running" && (
              <div className="transfer-live">
                <span>
                  ↓ {formatRate(telemetry.rates[job.id])}
                </span>
                <span>
                  ETA {formatETA(
                    job.size - job.downloaded,
                    telemetry.rates[job.id]
                  )}
                </span>
              </div>
            )}

            {job.status === "completed" &&
              job.import_status === "importing" && (
                <div className="transfer-importing-live" role="status">
                  <div className="transfer-importing-row">
                    <span>
                      {job.import_bytes != null && job.import_progress != null
                        ? `Importing to library · ${formatSize(job.import_bytes)} / ${formatSize(job.size)}`
                        : "Importing to library..."}
                    </span>
                    {job.import_progress != null && (
                      <span>
                        {Math.min(100, job.import_progress).toFixed(1)}%
                      </span>
                    )}
                  </div>
                  {job.import_progress != null && (
                    <progress
                      className="import-progress"
                      value={Math.min(100, job.import_progress)}
                      max={100}
                    />
                  )}
                </div>
              )}

            {job.status === "completed" &&
              job.import_status === "not_requested" && (
                <button
                  className="import-button"
                  disabled={!connected}
                  onClick={() => openImport(job)}
                >
                  Import to Jellyfin
                </button>
              )}

            {["running", "queued", "paused", "pausing", "cancelling", "interrupted", "failed"]
              .includes(job.status) && (
                <div className="transfer-job-actions">

                  {job.status === "pausing" && (
                    <span className="transfer-pausing">
                      Pausing transfer...
                    </span>
                  )}

                  {job.status === "cancelling" && (
                    <span className="transfer-cancelling">
                      Cancelling transfer...
                    </span>
                  )}

                  {["running", "queued"].includes(job.status) && (
                    <button
                      type="button"
                      className="transfer-control-button pause"
                      disabled={!connected || historyBusy}
                      onClick={() => controlTransfer(job, "pause")}
                    >
                      <svg viewBox="0 0 24 24" fill="currentColor"
                        aria-hidden="true">
                        <rect x="6" y="4" width="4" height="16" />
                        <rect x="14" y="4" width="4" height="16" />
                      </svg>
                      Pause
                    </button>
                  )}

                  {["paused", "interrupted", "failed"].includes(job.status) && (
                    <button
                      type="button"
                      className="transfer-control-button resume"
                      disabled={!connected || historyBusy}
                      onClick={() => controlTransfer(job, "resume")}
                    >
                      <svg viewBox="0 0 24 24" fill="currentColor"
                        aria-hidden="true">
                        <path d="M7 4L20 12L7 20Z" />
                      </svg>
                      {job.status === "failed" ? "Retry" : "Resume"}
                    </button>
                  )}

                  {["running", "queued", "paused", "pausing"].includes(job.status) && (
                    <button
                      type="button"
                      className="transfer-control-button cancel"
                      disabled={!connected || historyBusy}
                      onClick={() => controlTransfer(job, "cancel")}
                    >
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
                        strokeWidth="2.4" strokeLinecap="round" aria-hidden="true">
                        <path d="M6 6L18 18M18 6L6 18" />
                      </svg>
                      Cancel
                    </button>
                  )}

                </div>
            )}

            {job.status === "queued" && job.next_retry_at && (
              <p className="transfer-retry-notice">
                {job.retry_count && job.retry_count > 0
                  ? `Retry ${job.retry_count} scheduled ${formatRetryWait(job.next_retry_at)}`
                  : `Resuming ${formatRetryWait(job.next_retry_at)}`}
                {job.error ? ` · ${publicError(job.error)}` : ""}
              </p>
            )}

            {job.error && !(job.status === "queued" && job.next_retry_at) && (
              <p className="error">
                {[
                  "Provider rejected resume; partial file preserved",
                  "Provider does not support resume; partial file preserved",
                  "Invalid Content-Range; partial file preserved",
                  "Remote file differs; partial file preserved"
                ].includes(job.error)
                  ? job.error
                  : publicError(job.error)}
              </p>
            )}

            {job.import_error && (
              <div className="transfer-import-notice">
                <p className="error">
                  {job.import_error === "FileExistsError" ||
                  job.import_error.startsWith("FileExistsError:")
                    ? "Destination file already exists"
                    : `Import error: ${publicError(job.import_error)}`}
                </p>

                {job.status === "completed" &&
                  job.import_status === "failed" && (
                    <>
                      <small>
                        The downloaded file may still be available.
                        Existing library files will not be overwritten.
                      </small>

                      <div className="transfer-job-actions">
                        <button
                          type="button"
                          className="transfer-control-button"
                          disabled={!connected || historyBusy}
                          onClick={() =>
                            controlTransfer(job, "retry-import")}
                        >
                          Retry import
                        </button>

                        <button
                          type="button"
                          className="transfer-control-button"
                          disabled={!connected || historyBusy}
                          onClick={() => openImport(job)}
                        >
                          Change destination
                        </button>
                      </div>
                    </>
                )}
              </div>
            )}
          </div>
        ))}
        </div>
      </section>

      {selection && (
        <div className="modal-overlay">
          <section
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="modal-title"
            onKeyDown={(e) => {
              if (e.key === "Escape" && !submitting) {
                setSelection(null);
              }
            }}
          >
            <div className="modal-header">
              <h2 id="modal-title">
                {selection.mode === "download"
                  ? "Add download"
                  : "Import to Jellyfin"}
              </h2>

              <button
                className="secondary-button"
                disabled={submitting}
                onClick={() => setSelection(null)}
              >
                ✕
              </button>
            </div>

            <div className="selected-file">
              {selection.filename}
            </div>

            <form
              className="modal-form"
              onSubmit={submitSelection}
            >
              <label>Destination library</label>

              <div className="library-options">
                <button
                  type="button"
                  className={
                    library === "movies"
                      ? "selected"
                      : ""
                  }
                  onClick={() => setLibrary("movies")}
                >
                  Movies
                </button>

                <button
                  type="button"
                  className={
                    library === "series"
                      ? "selected"
                      : ""
                  }
                  onClick={() => setLibrary("series")}
                >
                  TV Shows
                </button>

                {selection.mode === "download" && (
                  <button
                    type="button"
                    className={
                      library === "downloads"
                        ? "selected"
                        : ""
                    }
                    onClick={() =>
                      setLibrary("downloads")
                    }
                  >
                    Downloads only
                  </button>
                )}
              </div>

              {library !== "downloads" && (
                <>
                  {library === "series" && (
                    <>
                      <label htmlFor="existing-series">
                        Existing TV show
                      </label>

                      <DinoSelect
                        id="existing-series"
                        ariaLabel="Existing TV show"
                        value=""
                        disabled={submitting}
                        options={[
                          { value: "", label: "Create new or select existing" },
                          ...existingSeries.map(name => ({
                            value: name,
                            label: name,
                          })),
                        ]}
                        onChange={val => {
                          if (val) {
                            setTitle(val);
                          }
                        }}
                      />

                      {seriesLookupFailed && (
                        <small>
                          Series list unavailable. Enter title manually.
                        </small>
                      )}
                    </>
                  )}

                  <label htmlFor="media-title">
                    {library === "movies"
                      ? "Movie title and year"
                      : "Series name"}
                  </label>

                  <input
                    id="media-title"
                    autoFocus
                    required
                    maxLength={180}
                    value={title}
                    onChange={(e) => {
                      setDialogError("");
                      setTitle(e.target.value);
                    }}
                    placeholder={
                      library === "movies"
                        ? "Movie Title (2026)"
                        : "Series Name"
                    }
                  />
                </>
              )}

              {library === "series" && (
                <div className="episode-fields">
                  <div>
                    <label htmlFor="season">
                      Season
                    </label>
                    <input
                      id="season"
                      type="number"
                      min={0}
                      max={999}
                      required
                      value={season}
                      onChange={(e) =>
                        setSeason(Number(e.target.value))
                      }
                    />
                  </div>

                  <div>
                    <label htmlFor="episode">
                      Episode
                    </label>
                    <input
                      id="episode"
                      type="number"
                      min={1}
                      max={999}
                      required
                      value={episode}
                      onChange={(e) =>
                        setEpisode(Number(e.target.value))
                      }
                    />
                  </div>
                </div>
              )}

              <div className="destination-preview">
                <small>Destination preview</small>
                <div>{destinationPreview()}</div>
              </div>

              {library !== "downloads" && (
                <p className="success-text">
                  ✓ Automatically refresh Jellyfin
                </p>
              )}

              {dialogError && (
                <p className="error">{publicError(dialogError)}</p>
              )}

              <div className="modal-actions">
                <button
                  type="button"
                  className="secondary-button"
                  disabled={submitting}
                  onClick={() => setSelection(null)}
                >
                  Cancel
                </button>

                <button
                  type="submit"
                  disabled={submitting || !connected}
                >
                  {submitting
                    ? "Processing..."
                    : selection.mode === "download"
                      ? "↓ Start download"
                      : "Import to Jellyfin"}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      <footer>
        DINOSAUR NAS // TRANSFER SYSTEM
        {appVersion ? ` // V${appVersion}` : ""}
      </footer>
        </main>
      )}
    </>
  );
}

createRoot(
  document.getElementById("root")!
).render(
  <ConfirmProvider>
    <App />
  </ConfirmProvider>
);
