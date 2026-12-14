import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import { authFetch } from "../authFetch";

type VideoStream = {
  codec?: string | null;
  width?: number | null;
  height?: number | null;
  bitrate?: number | null;
  fps?: number | null;
};

type AudioStream = {
  bitrate?: number | null;
  codec?: string | null;
  channels?: number | null;
  layout?: string | null;
  language?: string | null;
};

type Metadata = {
  container?: string | null;
  bitrate?: number | null;
  video?: VideoStream[];
  subtitles?: string[];
  width?: number | null;
  height?: number | null;
  resolution?: string | null;
  duration?: string | null;
  codec?: string | null;
  fps?: number | null;
  audio?: AudioStream[];
  audio_languages?: string[];
};

type MetadataResponse = {
  status: string;
  metadata: Metadata | null;
};

type Props = {
  children: (
    summary: ReactNode,
    technicalDetails: ReactNode,
  ) => ReactNode;
  provider: string;
  fileId: string;
  filename: string;
  locked: boolean;
  quality?: string | null;
  duration?: string | null;
};

const MAX_CONCURRENT = 2;

let active = 0;

const pending: Array<() => Promise<void>> = [];

function pump() {
  while (active < MAX_CONCURRENT && pending.length) {
    const task = pending.shift()!;

    active++;

    void task().catch(() => {}).finally(() => {
      active--;
      pump();
    });
  }
}

function enqueue(task: () => Promise<void>) {
  pending.push(task);
  pump();

  return () => {
    const index = pending.indexOf(task);

    if (index >= 0) {
      pending.splice(index, 1);
    }
  };
}

function normalizeMediaLanguage(raw?: string | null): string | null {
  if (!raw) return null;
  const cleaned = raw.trim().toUpperCase();
  if (
    !cleaned ||
    cleaned === "UND" ||
    cleaned === "UNDEFINED" ||
    cleaned === "DEFINED" ||
    cleaned === "UNKNOWN" ||
    cleaned === "NEDEFINOVÁNO" ||
    cleaned === "NEDEFINOVANO" ||
    cleaned === "—"
  ) {
    return null;
  }
  if (
    ["CZ", "CS", "CZE", "CES", "CZECH", "ČEŠTINA", "CESKY", "ČESKY"].includes(cleaned)
  ) {
    return "CZ";
  }
  if (
    ["SK", "SLK", "SLO", "SLOVAK", "SLOVENČINA", "SLOVENSKY"].includes(cleaned)
  ) {
    return "SK";
  }
  if (["EN", "ENG", "ENGLISH", "ANGLICKY"].includes(cleaned)) {
    return "ENG";
  }
  return cleaned;
}

function formatAudioSummary(metadata: Metadata | null): string | null {
  if (!metadata) return null;

  const rawLangs = [
    ...(metadata.audio_languages ?? []),
    ...(metadata.audio ?? []).map(track => track.language),
  ];

  const unique: string[] = [];
  for (const lang of rawLangs) {
    const normalized = normalizeMediaLanguage(lang);
    if (normalized && !unique.includes(normalized)) {
      unique.push(normalized);
    }
  }

  const preferred = ["CZ", "SK", "ENG"].filter(code => unique.includes(code));
  const selected = preferred.length > 0 ? preferred : unique.slice(0, 3);

  if (selected.length > 0) {
    return `Audio: ${selected.join("/")}`;
  }

  if ((metadata.audio?.length ?? 0) > 0) {
    return `${metadata.audio!.length} AUDIO`;
  }

  return null;
}

function formatSubtitleSummary(metadata: Metadata | null): string | null {
  if (!metadata?.subtitles?.length) return null;

  const unique: string[] = [];
  for (const lang of metadata.subtitles) {
    const normalized = normalizeMediaLanguage(lang);
    if (normalized && !unique.includes(normalized)) {
      unique.push(normalized);
    }
  }

  const preferred = ["CZ", "SK", "ENG"].filter(code => unique.includes(code));
  if (preferred.length === 0) return null;

  return `Title: ${preferred.join("/")}`;
}

function metadataQuality(metadata: Metadata | null) {
  if (!metadata) return null;

  const width = metadata.width ?? 0;
  const height = metadata.height ?? 0;

  if (width >= 3840 || height >= 2160) return "4K UHD";
  if (width >= 2560 || height >= 1440) return "1440p";
  if (width >= 1920 || height >= 1080) return "1080p";
  if (width >= 1280 || height >= 720) return "720p";

  return metadata.resolution ?? null;
}

function compactVideoCodec(codec?: string | null) {
  if (!codec) return null;

  if (/HEVC|H[. ]?265/i.test(codec)) {
    return "H.265 / HEVC";
  }

  if (/H[. ]?264|AVC|MPEG-4 part 10/i.test(codec)) {
    return "H.264 / AVC";
  }

  if (/MPEG-4 part 2$/i.test(codec)) {
    return "MPEG-4 Part 2";
  }

  return codec;
}

function formatBitrate(value?: number | null) {
  if (!value || value <= 0) return null;

  return value >= 1000000
    ? `${(value / 1000000).toFixed(2)} Mbps`
    : `${Math.round(value / 1000)} kbps`;
}

function TechnicalField({
  label,
  value,
}: {
  label: string;
  value?: string | number | null;
}) {
  if (value == null || value === "") return null;

  return (
    <div className="cinema-technical-field">
      <small>{label}</small>
      <strong>{value}</strong>
    </div>
  );
}

export default function FileTechnicalMetadata({
  provider,
  fileId,
  filename,
  locked,
  quality,
  duration,
  children,
}: Props) {
  const [metadata, setMetadata] =
    useState<Metadata | null>(null);

  const [showAllAudio, setShowAllAudio] = useState(false);
  const [showAllSubtitles, setShowAllSubtitles] = useState(false);

  const audioTracks = metadata?.audio ?? [];
  const subtitles = metadata?.subtitles ?? [];

  useEffect(() => {
    setMetadata(null);
    setShowAllAudio(false);
    setShowAllSubtitles(false);

    if (
      locked ||
      !["fastshare", "webshare"].includes(provider)
    ) return;

    const query = provider === "fastshare"
      ? `?filename=${encodeURIComponent(filename)}`
      : "";

    let mounted = true;

    const cancel = enqueue(async () => {
      if (!mounted) return;

      try {
        for (let attempt = 0; attempt < 2; attempt++) {
          const response = await authFetch(
            `/api/files/metadata/${provider}/${encodeURIComponent(fileId)}${query}`,
            { cache: "no-store" },
          );

          if (!response.ok || !mounted) return;

          const data: MetadataResponse =
            await response.json();

          if (!mounted) return;

          if (data.status === "ok") {
            setMetadata(data.metadata);
            return;
          }

          if (data.status !== "busy" || attempt > 0) {
            return;
          }

          await new Promise(resolve =>
            window.setTimeout(resolve, 750)
          );

          if (!mounted) return;
        }
      } catch {
        // Keep original search metadata.
      }
    });

    return () => {
      mounted = false;
      cancel();
    };
  }, [provider, fileId, filename, locked]);

  const rawResolution =
    metadataQuality(metadata) || quality;

  const qualityLabels: Record<string, string> = {
    "2160p": "4K UHD",
    "4k": "4K UHD",
    "4k uhd": "4K UHD",
    "full hd": "1080p",
    "fhd": "1080p",
    "hd": "720p",
  };

  const resolution = rawResolution
    ? qualityLabels[rawResolution.trim().toLowerCase()]
      || rawResolution
    : null;

  const runtime =
    metadata?.duration || duration;

  const tags = Array.from(new Set([
    compactVideoCodec(metadata?.codec),
    ...(metadata?.audio_languages ?? []).slice(0, 4),
    ...((metadata?.audio_languages?.length ?? 0) > 4
      ? [`+${metadata!.audio_languages!.length - 4}`]
      : []),
  ].filter(Boolean))) as string[];

  const summary = (
    <>
      {runtime && <span>{runtime}</span>}

      {resolution && (
        <span
          className="cinema-file-tech-tag cinema-file-quality-tag"
          title={
            metadata?.resolution
              ? `Provider metadata: ${metadata.resolution}`
              : undefined
          }
        >
          {resolution}
        </span>
      )}



      {tags.map(tag => (
        <span
          className="cinema-file-tech-tag"
          key={tag}
        >
          {tag}
        </span>
      ))}

    </>
  );

  const audioSummaryLabel = formatAudioSummary(metadata);
  const subtitleSummaryLabel = formatSubtitleSummary(metadata);

  const technicalDetails = metadata && (
        <details className="cinema-technical-details">
          <summary className="cinema-technical-summary">
            <span className="cinema-technical-summary-label">
              <svg
                className="cinema-technical-summary-icon"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <line x1="4" y1="6" x2="20" y2="6" />
                <circle cx="9" cy="6" r="2" />
                <line x1="4" y1="12" x2="20" y2="12" />
                <circle cx="15" cy="12" r="2" />
                <line x1="4" y1="18" x2="20" y2="18" />
                <circle cx="11" cy="18" r="2" />
              </svg>
              <span>FILE DETAILS</span>
              {audioSummaryLabel && (
                <em className="cinema-technical-summary-meta">
                  {audioSummaryLabel}
                </em>
              )}
              {subtitleSummaryLabel && (
                <em className="cinema-technical-summary-meta is-subtitles">
                  {subtitleSummaryLabel}
                </em>
              )}
            </span>

            <span
              className="cinema-technical-summary-chevron"
              aria-hidden="true"
            >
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
          </summary>

          <div className="cinema-technical-body">
          <div className="cinema-technical-video">
            <h4>VIDEO</h4>
            <div className="cinema-technical-grid">
            <TechnicalField
              label="Resolution"
              value={metadata.resolution}
            />
            <TechnicalField
              label="Container"
              value={metadata.container?.toUpperCase()}
            />
            <TechnicalField
              label="Video codec"
              value={compactVideoCodec(metadata.codec)}
            />
            <TechnicalField
              label="Video bitrate"
              value={formatBitrate(
                metadata.video?.[0]?.bitrate
              )}
            />
            <TechnicalField
              label="Total bitrate"
              value={formatBitrate(metadata.bitrate)}
            />
            <TechnicalField
              label="Frame rate"
              value={metadata.fps
                ? `${Number(metadata.fps.toFixed(3))} FPS`
                : null}
            />
          </div>

          </div>

          {!!metadata.audio?.length && (
            <div className="cinema-technical-audio">

              <div className="cinema-technical-heading">
                <h4>AUDIO TRACKS</h4>
              </div>

              <table className="cinema-audio-table">
                <thead>
                  <tr>
                    <th scope="col">LANG</th>
                    <th scope="col">CODEC</th>
                    <th scope="col">CH</th>
                    <th scope="col">BITRATE</th>
                  </tr>
                </thead>

                <tbody>
                  {audioTracks
                    .slice(0, showAllAudio ? undefined : 4)
                    .map((stream, index) => (
                    <tr key={index}>
                      <td className="cinema-audio-language">
                        {stream.language?.toUpperCase() || "—"}
                      </td>
                      <td>{stream.codec || "—"}</td>
                      <td>
                        {stream.layout ||
                          (stream.channels
                            ? `${stream.channels} CH`
                            : "—")}
                      </td>
                      <td>
                        {formatBitrate(stream.bitrate) || "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>

              {audioTracks.length > 4 && (
                <button
                  type="button"
                  className="cinema-technical-expand"
                  aria-expanded={showAllAudio}
                  onClick={() => setShowAllAudio(v => !v)}
                >
                  {showAllAudio
                    ? "SHOW LESS"
                    : "SHOW ALL TRACKS"}
                  <span aria-hidden="true">
                    {showAllAudio ? "▴" : "▾"}
                  </span>
                </button>
              )}

            </div>
          )}

          </div>

          {!!metadata.audio_languages?.length && (
            <div className="cinema-technical-languages">
              <h4>AUDIO LANGUAGES</h4>
              <div className="cinema-technical-language-list">
                {metadata.audio_languages.map(language => (
                  <span key={language}>{language}</span>
                ))}
              </div>
            </div>
          )}

          {!!subtitles.length && (
            <div className="cinema-technical-languages">
              <h4>SUBTITLES</h4>

              <div className="cinema-technical-language-list">
                {subtitles
                  .slice(0, showAllSubtitles ? undefined : 8)
                  .map(language => (
                    <span key={language}>{language}</span>
                  ))}
              </div>

              {subtitles.length > 8 && (
                <button
                  type="button"
                  className="cinema-technical-expand"
                  aria-expanded={showAllSubtitles}
                  onClick={() => setShowAllSubtitles(v => !v)}
                >
                  {showAllSubtitles
                    ? "SHOW LESS"
                    : "SHOW ALL SUBTITLES"}
                  <span aria-hidden="true">
                    {showAllSubtitles ? "▴" : "▾"}
                  </span>
                </button>
              )}
            </div>
          )}
        </details>
  );

  return (
    <>{children(summary, technicalDetails)}</>
  );
}
