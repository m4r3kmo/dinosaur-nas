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

function metadataQuality(metadata: Metadata | null) {
  if (!metadata) return null;

  const width = metadata.width ?? 0;
  const height = metadata.height ?? 0;

  if (width >= 3840 || height >= 2160) return "4K UHD";
  if (width >= 2560 || height >= 1440) return "1440p";
  if (width >= 1920 || height >= 1080) return "Full HD";
  if (width >= 1280 || height >= 720) return "HD";

  return metadata.resolution ?? null;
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

  useEffect(() => {
    setMetadata(null);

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

  const resolution =
    metadataQuality(metadata) || quality;

  const runtime =
    metadata?.duration || duration;

  const tags = Array.from(new Set([
    metadata?.codec,
    ...(metadata?.audio_languages ?? []),
  ].filter(Boolean))) as string[];

  const summary = (
    <>
      {resolution && (
        <span
          className="cinema-file-quality"
          title={
            metadata?.resolution
              ? `Provider metadata: ${metadata.resolution}`
              : undefined
          }
        >
          {resolution}
        </span>
      )}

      {runtime && <span>{runtime}</span>}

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

  const technicalDetails = metadata && (
        <details className="cinema-technical-details">
          <summary>TECHNICAL DETAILS</summary>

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
              value={metadata.codec}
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
            <TechnicalField
              label="Duration"
              value={metadata.duration}
            />
          </div>

          {!!metadata.audio?.length && (
            <div className="cinema-technical-audio">
              <h4>AUDIO TRACKS</h4>

              {metadata.audio.map((stream, index) => (
                <div
                  className="cinema-audio-row"
                  key={index}
                >
                  <small>
                    {String(index + 1).padStart(2, "0")}
                  </small>

                  <strong>
                    {stream.language?.toUpperCase() || "—"}
                  </strong>

                  <span>{stream.codec || "—"}</span>

                  <span>
                    {stream.layout ||
                      (stream.channels
                        ? `${stream.channels} CH`
                        : "—")}
                  </span>

                  <small>
                    {formatBitrate(stream.bitrate)}
                  </small>
                </div>
              ))}
            </div>
          )}

          {!!metadata.subtitles?.length && (
            <TechnicalField
              label="Subtitles"
              value={metadata.subtitles.join(", ")}
            />
          )}
        </details>
  );

  return (
    <>{children(summary, technicalDetails)}</>
  );
}
