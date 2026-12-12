import { authFetch } from "./authFetch";
import { useEffect, useState } from "react";
import "@fontsource/share-tech-mono";

type WebshareVip = {
  vip: boolean;
  vip_days: number | null;
  vip_until: string | null;
};

type FastShareVip = {
  vip: boolean;
  vip_days: number | null;
  vip_until: string | null;
  auto_renew?: boolean;
  credit_mb?: number;
};

type SystemMetrics = {
  cpu_temp: number | null;
  gpu_temp: number | null;
  ram_usage: number | null;
  webshare_vip?: WebshareVip | null;
  fastshare_vip?: FastShareVip | null;
};

const emptyMetrics: SystemMetrics = {
  cpu_temp: null,
  gpu_temp: null,
  ram_usage: null,
  webshare_vip: null,
  fastshare_vip: null,
};

const timeFormatter = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/Bratislava",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

const dateFormatter = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/Bratislava",
  weekday: "short",
  day: "2-digit",
  month: "short",
  year: "numeric",
});

function formatDate(date: Date) {
  const parts = dateFormatter.formatToParts(date);
  const get = (type: string) =>
    parts.find(part => part.type === type)?.value ?? "";

  return (
    `${get("weekday")} / ${get("day")} ` +
    `${get("month")} ${get("year")}`
  ).toUpperCase();
}

function Metric({
  label,
  value,
  unit,
  warning,
  critical,
}: {
  label: string;
  value: number | null;
  unit: string;
  warning: number;
  critical: number;
}) {
  const state =
    value == null ? "unavailable" :
    value >= critical ? "critical" :
    value >= warning ? "warning" :
    "normal";

  return (
    <div className="hardware-metric">
      <span className="hardware-label">{label}</span>
      <span className={`hardware-value ${state}`}>
        {value == null ? "—" : `${Math.round(value)}${unit}`}
      </span>
    </div>
  );
}

function WebshareVipMetric({
  status,
}: {
  status: WebshareVip;
}) {
  const days = status.vip_days;
  const expired = !status.vip || (days != null && days <= 0);
  const state = expired
    ? "critical"
    : days != null && days <= 5
      ? "warning"
      : "normal";

  const label = expired
    ? "EXP"
    : days != null
      ? `${days}d`
      : "ON";

  const title = expired
    ? "Webshare VIP expired"
    : status.vip_until
      ? `Webshare VIP until ${status.vip_until}`
      : "Webshare VIP active";

  return (
    <div className="hardware-metric" title={title}>
      <span className="hardware-label">WS VIP</span>
      <span className={`hardware-value ${state}`}>
        {label}
      </span>
    </div>
  );
}

function FastShareVipMetric({
  status,
}: {
  status: FastShareVip;
}) {
  const days = status.vip_days;
  const creditMb = status.credit_mb ?? 0;
  const expired = !status.vip || (days != null && days <= 0);

  let state: "normal" | "warning" | "critical";
  let label: string;
  let title: string;

  if (!expired) {
    state = days != null && days <= 5 ? "warning" : "normal";
    label = days != null ? `${days}d` : "ON";
    title = status.vip_until
      ? status.auto_renew
        ? `FastShare Unlimited (next payment ${status.vip_until})`
        : `FastShare Unlimited until ${status.vip_until}`
      : "FastShare Unlimited active";
  } else if (creditMb > 0) {
    state = "warning";
    label = creditMb >= 1024
      ? `${Math.round(creditMb / 1024)}G`
      : `${creditMb}M`;
    title = `FastShare credit: ${creditMb} MB (Unlimited inactive)`;
  } else {
    state = "critical";
    label = "EXP";
    title = "FastShare Unlimited inactive";
  }

  return (
    <div className="hardware-metric" title={title}>
      <span className="hardware-label">FS VIP</span>
      <span className={`hardware-value ${state}`}>
        {label}
      </span>
    </div>
  );
}

export default function SystemTelemetry({
  connected,
}: {
  connected: boolean;
}) {
  const [now, setNow] = useState(new Date());
  const [metrics, setMetrics] =
    useState<SystemMetrics>(emptyMetrics);

  useEffect(() => {
    const timer = window.setInterval(
      () => setNow(new Date()),
      1000
    );

    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!connected) {
      setMetrics(emptyMetrics);
      return;
    }

    let stopped = false;
    let timer: number | undefined;
    let controller: AbortController | undefined;

    async function poll() {
      controller = new AbortController();

      const timeout = window.setTimeout(
        () => controller?.abort(),
        10000
      );

      try {
        const response = await authFetch("/api/system/metrics", {
          signal: controller.signal,
          cache: "no-store",
        });

        if (!response.ok) {
          throw new Error("Metrics unavailable");
        }

        const data: SystemMetrics = await response.json();

        if (!stopped) {
          setMetrics(data);
        }
      } catch {
        if (!stopped) {
          setMetrics(emptyMetrics);
        }
      } finally {
        window.clearTimeout(timeout);

        if (!stopped) {
          timer = window.setTimeout(poll, 15000);
        }
      }
    }

    void poll();

    return () => {
      stopped = true;
      window.clearTimeout(timer);
      controller?.abort();
    };
  }, [connected]);

  return (
    <div className="dino-system">

      <div className="dino-status-row">
        <div
          className={`dino-status ${
            connected ? "online" : "offline"
          }`}
        >
          <span className="dino-status-dot" />
          <span>
            <span className="dino-status-label">
              <small>SYS://NODE_STATUS</small>
              <strong>DINOSAUR</strong>
              <span
                className="dino-status-state"
                data-state={connected ? "online" : "offline"}
              >
                {connected ? "ONLINE" : "OFFLINE"}
              </span>
            </span>
          </span>
        </div>

        <div className="dino-clock dino-terminal-clock">
          <span className="dino-clock-label">
            SYS://LOCAL_TIME
          </span>

          <time className="dino-clock-time">
            {timeFormatter.format(now)}
            <span
              className="dino-clock-cursor"
              aria-hidden="true"
            />
          </time>

          <span className="dino-clock-date">
            {formatDate(now)}
          </span>
        </div>
      </div>

      <div
        className={`hardware-telemetry cols-${
          3 +
          (metrics.webshare_vip ? 1 : 0) +
          (metrics.fastshare_vip ? 1 : 0)
        }`}
      >
        <Metric
          label="CPU TEMP"
          value={metrics.cpu_temp}
          unit="°C"
          warning={75}
          critical={85}
        />

        <Metric
          label="GPU TEMP"
          value={metrics.gpu_temp}
          unit="°C"
          warning={75}
          critical={85}
        />

        <Metric
          label="RAM USAGE"
          value={metrics.ram_usage}
          unit="%"
          warning={80}
          critical={95}
        />

        {metrics.webshare_vip && (
          <WebshareVipMetric status={metrics.webshare_vip} />
        )}

        {metrics.fastshare_vip && (
          <FastShareVipMetric status={metrics.fastshare_vip} />
        )}
      </div>
    </div>
  );
}
