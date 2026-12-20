#!/usr/bin/env python3
"""RoxieStreams -> M3U updater (runs in-cluster as a CronJob).

Flow:
  1. Resolve working domain (status page -> link hub -> fallback list -> last known)
  2. Crawl league/event pages, extract .m3u8 stream URLs
  3. Publish ConfigMap media/iptv-m3u with streams.m3u (EXT-VLC-OPT headers)
Only stdlib - no pip packages.
"""

import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

NS = os.environ.get("POD_NAMESPACE", "media")
CFG_CM = "roxie-config"
M3U_CM = "iptv-m3u"

DOMAIN_RE = re.compile(
    r"https?://(?:www\.)?([a-z0-9.-]*roxiestreams[a-z0-9.-]*\.[a-z]{2,})", re.I)
M3U8_RE = re.compile(r"https?://[^\"'<>\s]+?\.m3u8[^\"'<>\s]*")
IFRAME_RE = re.compile(r"<iframe[^>]+src=[\"']([^\"']+)[\"']", re.I)
CLAPPR_RE = re.compile(r"source\s*[:=]\s*[\"']([^\"']+)[\"']")
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")

# Relativne cesty, ktore vyzeraju ako event/stranka so streamom (nie css/js/nav)
EVENT_PATH_RE = re.compile(
    r"href=[\"']((?:https?://[^\"']*)?/(?:[a-z0-9-]+-streams-\d+|"
    r"(?:[a-z0-9-]+/)?(?:watch|stream|event|game|live|match)?"
    r"[a-z0-9-]*(?:-vs-|-at-)[a-z0-9-]+))[\"']", re.I)

SSL_CTX = ssl.create_default_context()
SSL_CTX.load_verify_locations(cafile="/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")


def log(msg):
    print(f"[roxie-scraper] {msg}", flush=True)


def fetch(url, timeout=15):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        ctype = r.headers.get("Content-Type", "")
        body = r.read(2 * 1024 * 1024)  # max 2 MB
        if "text" not in ctype and "html" not in ctype and "json" not in ctype:
            return ""
        return body.decode("utf-8", "replace")


# ---------------- Kubernetes API ----------------

def k8s(method, path, payload=None):
    sa = "/var/run/secrets/kubernetes.io/serviceaccount"
    token = open(f"{sa}/token").read().strip()
    req = urllib.request.Request(
        f"https://kubernetes.default.svc{path}",
        method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, context=SSL_CTX, timeout=15) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def read_config():
    cm = k8s("GET", f"/api/v1/namespaces/{NS}/configmaps/{CFG_CM}")
    return cm.get("data", {}) if cm else {}


def save_active_domain(domain):
    cm = k8s("GET", f"/api/v1/namespaces/{NS}/configmaps/{CFG_CM}") or {
        "metadata": {"name": CFG_CM, "namespace": NS}, "data": {}}
    cm["data"]["active_domain"] = domain
    k8s("PUT", f"/api/v1/namespaces/{NS}/configmaps/{CFG_CM}", cm)
    log(f"active_domain updated -> {domain}")


def publish_m3u(content, stream_count):
    body = {
        "metadata": {"name": M3U_CM, "namespace": NS,
                     "labels": {"app.kubernetes.io/part-of": "roxie-streams"}},
        "data": {"streams.m3u": content, "status": f"{stream_count} streams"},
    }
    path = f"/api/v1/namespaces/{NS}/configmaps/{M3U_CM}"
    if k8s("GET", path):
        k8s("PUT", path, body)
    else:
        k8s("POST", f"/api/v1/namespaces/{NS}/configmaps", body)
    log(f"ConfigMap {M3U_CM} updated ({stream_count} streams)")


# ---------------- Domain resolution ----------------

def candidate_domains(cfg):
    found = []
    for key in ("status_page", "link_hub"):
        url = cfg.get(key, "").strip()
        if not url:
            continue
        try:
            found += DOMAIN_RE.findall(fetch(url, timeout=10))
            log(f"parsed {len(found)} candidate(s) from {url}")
        except Exception as e:
            log(f"WARN: cannot fetch {url}: {e}")
    found += [d.strip() for d in cfg.get("fallback_domains", "").split(",") if d.strip()]
    if cfg.get("active_domain"):
        found.insert(0, cfg["active_domain"])  # last known = highest priority

    seen, out = set(), []
    for d in found:
        d = re.sub(r"^https?://", "", d).strip().strip("/").lower()
        if d and d not in seen:
            seen.add(d)
            out.append(d)
    return out


def probe(domain):
    try:
        html = fetch(f"https://{domain}/", timeout=10).lower()
        return "roxiestream" in html or "watch live" in html
    except Exception:
        return False


def resolve_domain(cfg):
    cands = candidate_domains(cfg)
    log(f"probing {len(cands)} domain candidates")
    for d in cands:
        if probe(d):
            if cfg.get("active_domain") != d:
                save_active_domain(d)
            return d
        time.sleep(0.3)
    return None


# ---------------- Stream extraction ----------------

def page_name(html, fallback):
    for rx in (H1_RE, TITLE_RE):
        m = rx.search(html)
        if m:
            name = TAG_RE.sub("", m.group(1)).strip()
            name = re.sub(r"\s+", " ", name)
            if name:
                return name[:80]
    return fallback


def extract_from_event(html):
    """Direct m3u8 or clappr source; otherwise follow one iframe level."""
    streams = M3U8_RE.findall(html)
    if streams:
        return streams
    m = CLAPPR_RE.search(html)
    if m and (".m3u8" in m.group(1) or "/live/" in m.group(1)):
        return [m.group(1)]
    for src in IFRAME_RE.findall(html)[:2]:
        if src.startswith("//"):
            src = "https:" + src
        if not src.startswith("http"):
            continue
        try:
            sub = fetch(src, timeout=10)
            streams = M3U8_RE.findall(sub)
            if streams:
                return streams
        except Exception as e:
            log(f"WARN: iframe {src} failed: {e}")
    return []


def crawl(domain, cfg):
    base = f"https://{domain}"
    league_paths = [p.strip() for p in cfg.get("league_paths", "").split(",") if p.strip()]
    max_events = int(cfg.get("max_events", "25"))
    referer = cfg.get("referer", base + "/")

    events, seen = [], set()
    for lp in league_paths:
        try:
            html = fetch(f"{base}/{lp}", timeout=12)
        except Exception as e:
            log(f"WARN: league page {lp}: {e}")
            continue
        for path in EVENT_PATH_RE.findall(html):
            if path not in seen:
                seen.add(path)
                events.append(path)
        time.sleep(0.5)

    log(f"found {len(events)} event links, scanning up to {max_events}")
    entries = []
    for path in events[:max_events]:
        url = urllib.parse.urljoin(base + "/", path)
        try:
            html = fetch(url, timeout=12)
        except Exception as e:
            log(f"WARN: event {url}: {e}")
            continue
        streams = extract_from_event(html)
        if streams:
            entries.append((page_name(html, path), streams[0]))
            log(f"OK: {entries[-1][0]} -> {streams[0][:70]}...")
        time.sleep(0.5)

    lines = ["#EXTM3U"]
    for name, stream in entries:
        lines += [
            f'#EXTINF:-1 tvg-name="{name}" group-title="Roxie",{name}',
            f"#EXTVLCOPT:http-referrer={referer}",
            f"#EXTVLCOPT:http-user-agent={UA}",
            stream,
        ]
    return "\n".join(lines) + "\n", len(entries)


def main():
    cfg = read_config()
    domain = resolve_domain(cfg)
    if not domain:
        log("ERROR: no working domain found - check status_page / fallback_domains in roxie-config")
        sys.exit(1)
    log(f"using domain: {domain}")

    m3u, count = crawl(domain, cfg)
    if count == 0:
        log("WARN: 0 streams found - site markup probably changed, tune regexes in scraper.py")
    publish_m3u(m3u, count)


if __name__ == "__main__":
    main()