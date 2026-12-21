#!/usr/bin/env python3
"""RoxieStreams -> M3U updater (runs in-cluster as a CronJob).

Flow:
  1. Resolve working site domain (status page -> fallback -> last known)
  2. Fetch domainsz77.txt (list of stream host domains) from the site
  3. Crawl league/event pages, extract getRandomStream('<file>', '<sub>') calls
  4. Build stream URL https://<sub>.<domain>/<file> (first reachable domain wins)
  5. Publish ConfigMap media/iptv-m3u with streams.m3u (EXT-VLC-OPT headers)
Only stdlib - no pip packages.

Site player logic (js/getRandomStream):
    https://{subdomain|admin2}.{random domain from domainsz77.txt}/{streamPath}
    fallback: https://{subdomain}.shadow-ran.online/{streamPath}
"""

import base64
import json
import os
import re
import ssl
import sys
import time
import urllib.error
from datetime import datetime, timedelta, timezone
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

# roxie* domeny s aj bez https:// (status page ich casto dava ako holy text)
DOMAIN_RE = re.compile(
    r"(?:https?://(?:www\.)?)?\b([a-z0-9-]*roxiestreams[a-z0-9-]*\.[a-z]{2,})\b", re.I)
M3U8_RE = re.compile(r"https?://[^\"'<>\s]+?\.m3u8[^\"'<>\s]*")
IFRAME_RE = re.compile(r"<iframe[^>]+src=[\"']([^\"']+)[\"']", re.I)
CLAPPR_RE = re.compile(r"source\s*[:=]\s*[\"']([^\"']+)[\"']")
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")

# volania getRandomStream('<subor.m3u8>'[, '<subdomena>']) z HTML event stranky
GETRANDOM_RE = re.compile(
    r"getRandomStream\(\s*'([^']+?\.m3u8)'(?:\s*,\s*'([^']+?)')?\s*\)")
# externy subor so zoznamom stream domen (nacitava ho player JS)
STREAM_DOMAINS_PATH = "domainsz77.txt"
STREAM_FALLBACK_DOMAIN = "shadow-ran.online"
DEFAULT_SUBDOMAIN = "admin2"
PROXY_BASE = os.environ.get("PROXY_BASE", "http://roxie-proxy.media.svc")

# Relativne cesty, ktore vyzeraju ako event/stranka so streamom (nie css/js/nav)
EVENT_PATH_RE = re.compile(
    r"href=[\"']((?:https?://[^\"']*)?/(?:[a-z0-9-]+-streams-\d+|"
    r"(?:[a-z0-9-]+/)?(?:watch|stream|event|game|live|match)?"
    r"[a-z0-9-]*(?:-vs-|-at-)[a-z0-9-]+))[\"']", re.I)

EVENT_ANCHOR_RE = re.compile(
    r"<a[^>]+href=[\"']((?:https?://[^\"']*)?/(?:[a-z0-9-]+-streams-\d+|"
    r"(?:[a-z0-9-]+/)?(?:watch|stream|event|game|live|match)?"
    r"[a-z0-9-]*(?:-vs-|-at-)[a-z0-9-]+))[\"'][^>]*>(.*?)</a>",
    re.I | re.S)

GENERIC_TEXT_RE = re.compile(
    r"^(watch|live|stream|streams|click|here|link|play|now|hd|4k|free|online"
    r"|channel|channels|tv|home|back|game|event)$", re.I)


def clean_link_text(s):
    """Text z odkazu -> cisty nazov eventu; genericke/odpad -> ''."""
    s = TAG_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) < 3 or "roxiestream" in s.lower():
        return ""
    if GENERIC_TEXT_RE.match(s):
        return ""
    if re.search(r"\b(19|20)\d{2}\b", s):          # obsahuje rok -> schedule text
        return ""
    if len(s.split()) > 9:                            # prilis dlhe -> menu/nav text
        return ""
    return s[:80]


SSL_CTX = ssl.create_default_context()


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


def reachable(url, timeout=8):
    """True if url returns HTTP 200 (reads only first bytes)."""
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
            return r.status == 200
    except Exception:
        return False


def stream_reachable(url, timeout=15):
    """True len ak url (cez proxy) vracia realny HLS playlist."""
    check = f"{PROXY_BASE}/check?u={urllib.parse.quote(url, safe='')}"
    try:
        req = urllib.request.Request(check, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
            return r.status == 200
    except Exception:
        return False


def proxied(url):
    return f"{PROXY_BASE}/proxy?u={urllib.parse.quote(url, safe='')}"


# ---------------- Kubernetes API ----------------

def k8s(method, path, payload=None):
    sa = "/var/run/secrets/kubernetes.io/serviceaccount"
    token = open(f"{sa}/token").read().strip()
    ctx = ssl.create_default_context(cafile=f"{sa}/ca.crt")
    req = urllib.request.Request(
        f"https://kubernetes.default.svc{path}",
        method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=15) as r:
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


def build_xmltv(meta, programmes):
    """XMLTV: realne casy zo schedule; kanaly bez casu -> synteticke 6h bloky.
    Kazdy programme ma <icon> = logo kanala (On Now na home)."""
    from xml.sax.saxutils import escape

    now = datetime.now(timezone.utc)
    ws = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    we = now + timedelta(days=4)
    ts = lambda dt: dt.strftime("%Y%m%d%H%M%S +0000")

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<tv generator-info-name="roxie-scraper">']
    for name, icon in meta:
        out.append(f'  <channel id="{escape(name)}">'
                   f'<display-name>{escape(name)}</display-name>'
                   f'<icon src="{escape(icon)}"/></channel>')

    blk = timedelta(hours=6)
    for name, icon in meta:
        spans = []
        p = programmes.get(name)
        if p:
            spans.append((p[0], p[1], name))
            t = p[1]
        else:
            t = ws
        while t < we:
            t2 = t + blk
            spans.append((t, t2, f"{name} - Live"))
            t = t2
        for a, b, title in spans:
            out.append(f'  <programme start="{ts(a)}" stop="{ts(b)}" '
                       f'channel="{escape(name)}">'
                       f'<title>{escape(title)}</title>'
                       f'<icon src="{escape(icon)}"/></programme>')
    out.append('</tv>')
    return "\n".join(out) + "\n"

def publish_m3u(content, xmltv, icons, logos, stream_count):
    body = {
        "metadata": {"name": M3U_CM, "namespace": NS,
                     "labels": {"app.kubernetes.io/part-of": "roxie-streams"}},
        "data": {"streams.m3u": content, "guide.xml": xmltv,
                 "status": f"{stream_count} streams", **icons},
        "binaryData": {k: base64.b64encode(v).decode()
                       for k, v in logos.items()},
    }
    path = f"/api/v1/namespaces/{NS}/configmaps/{M3U_CM}"
    if k8s("GET", path):
        k8s("PUT", path, body)
    else:
        k8s("POST", f"/api/v1/namespaces/{NS}/configmaps", body)
    log(f"ConfigMap {M3U_CM} updated ({stream_count} streams)")


# ---------------- Site domain resolution ----------------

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


# ---------------- Stream host domains (domainsz77.txt) ----------------

def stream_host_domains(site_domain):
    """Domains used to build stream URLs, from domainsz77.txt + fallback."""
    domains = []
    try:
        txt = fetch(f"https://{site_domain}/{STREAM_DOMAINS_PATH}", timeout=10)
        domains = [l.strip() for l in txt.splitlines()
                   if l.strip() and not l.strip().startswith("#")]
        log(f"stream host domains from {STREAM_DOMAINS_PATH}: {domains}")
    except Exception as e:
        log(f"WARN: cannot fetch {STREAM_DOMAINS_PATH}: {e}")
    domains.append(STREAM_FALLBACK_DOMAIN)
    return domains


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


def entry_name(page_title, stream_url, path, preferred=""):
    """Priorita: text linku -> titulok stranky -> nazov suboru zo stream URL."""
    if preferred:
        return preferred
    t = page_title.lower()
    if t.startswith("roxiestreams") or "watch live sports" in t:
        if "/proxy?u=" in stream_url:          # rozbal proxy URL
            stream_url = urllib.parse.parse_qs(
                urllib.parse.urlparse(stream_url).query).get("u", [stream_url])[0]
        fname = urllib.parse.urlparse(stream_url).path.rsplit("/", 1)[-1]
        base = re.sub(r"\.m3u8.*$", "", fname, flags=re.I)
        return base.upper() if base.islower() and len(base) <= 6 else base
    return page_title


_reach_cache = {}   # (sub, domain) -> bool, testovane raz za beh


def host_works(sub, domain, sample_path):
    key = (sub, domain)
    if key not in _reach_cache:
        _reach_cache[key] = stream_reachable(f"https://{sub}.{domain}/{sample_path}")
        time.sleep(0.2)
    return _reach_cache[key]


def build_stream_url(stream_path, subdomain, host_domains):
    """Replicates site JS: https://{sub}.{domain}/{path}, first reachable wins."""
    sub = subdomain or DEFAULT_SUBDOMAIN
    for d in host_domains:
        if host_works(sub, d, stream_path):
            return proxied(f"https://{sub}.{d}/{stream_path}")
    # nic nefunguje - vrat prvu cez proxy (fallback v riesi upstream)
    return proxied(f"https://{sub}.{host_domains[0]}/{stream_path}")


def extract_from_event(html, host_domains):
    """Primary: getRandomStream('file.m3u8', 'sub') calls from the page.
    Fallback: raw m3u8 / clappr source / one iframe level."""
    calls = GETRANDOM_RE.findall(html)
    if calls:
        seen, out = set(), []
        for p, s in calls:          # dedup: rovnaky subor je v HTML viackrat
            if p in seen:
                continue
            seen.add(p)
            out.append(build_stream_url(p, s, host_domains))
        return out
    streams = M3U8_RE.findall(html)
    if streams:
        return [proxied(s) for s in streams]
    m = CLAPPR_RE.search(html)
    if m and (".m3u8" in m.group(1) or "/live/" in m.group(1)):
        return [proxied(m.group(1))]
    for src in IFRAME_RE.findall(html)[:2]:
        if src.startswith("//"):
            src = "https:" + src
        if not src.startswith("http"):
            continue
        try:
            sub = fetch(src, timeout=10)
            streams = M3U8_RE.findall(sub)
            if streams:
                return [proxied(s) for s in streams]
        except Exception as e:
            log(f"WARN: iframe {src} failed: {e}")
    return []


ICON_BASE = "http://roxie-m3u.media.svc"
ICON_VER = "v2"    # bump = vynuti redownload ikon v Jellyfinu
ICON_COLORS = {
    "soccer": "#16a34a", "basketball": "#ea580c", "football": "#b45309",
    "hockey": "#0284c7", "baseball": "#dc2626", "fighting": "#be123c",
    "racing": "#7c3aed", "tv": "#475569",
}


def sport_of(name):
    n = re.sub(r"\s*\(alt\d+\)$", "", name, flags=re.I).upper()
    if n.startswith("NBA") or "BASKET" in n:
        return "basketball"
    if n.startswith("NFL") or "REDZONE" in n:
        return "football"
    if n.startswith("NHL") or "HOCKEY" in n:
        return "hockey"
    if n.startswith("MLB"):
        return "baseball"
    if n.startswith(("PPV", "UFC", "BOX", "FIGHT", "DART", "TNA", "WWE")):
        return "fighting"
    if "MOTORSPORT" in n or n.startswith("F1") or " RACE" in n:
        return "racing"
    if n.startswith(("BEIN", "SKY", "PREM", "FOOT", "GOLAZO", "DEP", "MAIN",
                     "USA", "NOW", "EVER", "CBS", "FS1", "FS2", "ESPN", "TNT",
                     "GOLF", "TENN", "DAZN", "UNI", "TUDN", "PEACOCK", "SPORT")):
        return "soccer"
    return "tv"


LEAGUE_LOGO_CANDIDATES = {
    "basketball": [
        "https://commons.wikimedia.org/wiki/Special:FilePath/National_Basketball_Association_logo_2017-present.svg?width=240",
        "https://upload.wikimedia.org/wikipedia/en/0/03/NBA_logo.png",
    ],
    "football": [
        "https://commons.wikimedia.org/wiki/Special:FilePath/National_Football_League_logo.svg?width=240",
        "https://upload.wikimedia.org/wikipedia/en/a/a2/National_Football_League_logo.svg",
    ],
    "hockey": [
        "https://commons.wikimedia.org/wiki/Special:FilePath/National_Hockey_League_shield_(2).svg?width=240",
        "https://commons.wikimedia.org/wiki/Special:FilePath/National_Hockey_League_shield.svg?width=240",
    ],
    "baseball": [
        "https://commons.wikimedia.org/wiki/Special:FilePath/Major_League_Baseball_logo.svg?width=240",
        "https://upload.wikimedia.org/wikipedia/en/a/a6/Major_League_Baseball_logo.svg",
    ],
    "soccer": [
        "https://commons.wikimedia.org/wiki/Special:FilePath/Premier_League_Logo.svg?width=240",
        "https://upload.wikimedia.org/wikipedia/en/f/f2/Premier_League_Logo.svg",
    ],
    "fighting": [
        "https://en.wikipedia.org/wiki/Special:FilePath/Ultimate_Fighting_Championship_logo.svg?width=240",
        "https://commons.wikimedia.org/wiki/Special:FilePath/UFC_logo.svg?width=240",
    ],
    "tv": [
        "https://commons.wikimedia.org/wiki/Special:FilePath/ESPN_logo.svg?width=240",
    ],
    "racing": [
        "https://upload.wikimedia.org/wikipedia/commons/3/33/F1_logo.svg",
        "https://commons.wikimedia.org/wiki/Special:FilePath/F1_logo.svg?width=240",
    ],
}

LEAGUE_SPORT = {
    "nba": "basketball", "nfl": "football", "nhl": "hockey",
    "mlb": "baseball", "soccer": "soccer",
    "fighting": "fighting", "ufc": "fighting", "boxing": "fighting",
    "motorsports": "racing", "f1": "racing", "darts": "",
    "": "",
}

FILE_SPORT = (("nba", "basketball"), ("nfl", "football"), ("nhl", "hockey"),
              ("mlb", "baseball"), ("bein", "soccer"), ("sky", "soccer"),
              ("prem", "soccer"), ("foot", "soccer"), ("golazo", "soccer"),
              ("dep", "soccer"), ("main", "soccer"), ("one", "soccer"),
              ("usa", "soccer"), ("now", "soccer"), ("everton", "soccer"),
              ("cbssn", "football"), ("fs1", "soccer"), ("fs2", "soccer"))


def sport_resolve(league_hint, name, stream_url):
    """Priorita: ligova stranka -> heuristiky z nazvu -> nazov suboru streamu."""
    if league_hint:
        return league_hint
    s = sport_of(name)
    if s != "tv":
        return s
    m = re.search(r"%2F([a-z0-9]+?)\d*\.m3u8", stream_url, re.I)
    if m:
        f = m.group(1)
        for pref, sp in FILE_SPORT:
            if f.startswith(pref):
                return sp
    return "tv"


_logo_cache = {}


LOGO_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


CATEGORIES = {
    "basketball": ("NBA", 100), "football": ("NFL", 200),
    "hockey": ("NHL", 300), "baseball": ("MLB", 400),
    "soccer": ("Soccer", 500), "fighting": ("Fighting", 600),
    "racing": ("Motorsports", 700), "tv": ("Other", 900),
}

DURATIONS = {"basketball": 2.5, "football": 3.5, "hockey": 3.0,
             "baseball": 3.0, "soccer": 2.0, "fighting": 3.0,
             "racing": 2.5, "tv": 3.0}

MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}

ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.I | re.S)
TIME_CELL_RE = re.compile(
    r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})\s*,\s*(\d{1,2})\s*:\s*(\d{2})")
COUNTDOWN_RE = re.compile(r"(\d+)\s*d\s+(\d+)\s*h\s+(\d+)\s*m\s+(\d+)\s*s")


START_CELL_RE = re.compile(
    r'event-start-time"[^>]*>\s*([^<]+?)\s*<', re.I | re.S)

try:
    from zoneinfo import ZoneInfo
    SITE_TZ = ZoneInfo("America/Los_Angeles")   # server renderuje casy v US Pacific
except Exception:
    SITE_TZ = timezone(timedelta(hours=-8))     # fallback, ak chyba tz databaza

def parse_schedule(html, fetched_utc=None):
    """Rozvraova tabuaka -> {rel_path: start_utc}.
    Cas 'Month D, YYYY h:mm AM/PM' je server-cas (US Pacific); countdown riesi JS."""
    out = {}
    for tr in ROW_RE.findall(html):
        m = EVENT_ANCHOR_RE.search(tr)
        if not m:
            continue
        rel = urllib.parse.urlparse(m.group(1)).path or m.group(1)
        cell = START_CELL_RE.search(tr)
        if not cell:
            continue
        try:
            naive = datetime.strptime(cell.group(1).strip(), "%B %d, %Y %I:%M %p")
        except ValueError:
            continue
        out[rel] = naive.replace(tzinfo=SITE_TZ).astimezone(timezone.utc)
    return out



def fetch_bytes(url, timeout=15, min_size=1500):
    """Stiahne binarny obsah; pri zlyhani priameho pokusu skusi cez roxie-proxy.
    (Wikimedia blokuje plny Chrome UA -> 429, preto LOGO_UA.)"""
    targets = [(url, LOGO_UA),
               (f"{PROXY_BASE}/proxy?u={urllib.parse.quote(url, safe='')}", UA)]
    for u, ua in targets:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
                if r.status != 200:
                    continue
                body = r.read(512 * 1024)
                if len(body) >= min_size:
                    return body
        except Exception:
            continue
    return None


def cached_logo(sport):
    """Logo z existujuceho ConfigMapu iptv-m3u (binaryData); bytes alebo None."""
    try:
        cm = k8s("GET", f"/api/v1/namespaces/{NS}/configmaps/{M3U_CM}")
        for key, val in (cm.get("binaryData") or {}).items():
            if key.startswith(f"logo-{sport}."):
                return base64.b64decode(val)
    except Exception:
        pass
    return None


def league_logo(sport):
    """Logo: 1) cache v ConfigMape, 2) URL kandidati (iba realne PNG)."""
    if sport in _logo_cache:
        return _logo_cache[sport]
    result = cached_logo(sport)
    if result:
        log(f"logo {sport}: OK z cache ({len(result)} B)")
    if result is None:
        for url in LEAGUE_LOGO_CANDIDATES.get(sport, []):
            data = fetch_bytes(url)
            if data and data[:4] == b"\x89PNG":   # iba validne PNG
                result = data
                log(f"logo {sport}: OK {url.rsplit('/', 1)[-1]} ({len(data)} B)")
                break
            time.sleep(0.3)
    if result is None:
        log(f"WARF: logo pre '{port}' nejde stiahnut BRKA")
    _logo_cache[sport] = result
    return result




def channel_icon(name):
    """SVG ikona podla sportu; vracia (url, svg)."""
    color = ICON_COLORS[sport_of(name)]
    safe = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "ch"
    label = re.sub(r"[^A-Za-z0-9]", "", name)[:5].upper() or "TV"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180">'
           f'<rect width="320" height="180" rx="16" fill="{color}"/>'
           f'<text x="160" y="112" font-family="Arial,sans-serif" font-size="54" '
           f'font-weight="bold" fill="#fff" text-anchor="middle">{label}</text></svg>')
    return f"{ICON_BASE}/icon-{safe}.svg", svg


def crawl(domain, cfg):
    base = f"https://{domain}"
    league_paths = [p.strip() for p in cfg.get("league_paths", "").split(",") if p.strip()]
    max_events = int(cfg.get("max_events", "25"))
    referer = cfg.get("referer", base + "/")

    events, seen = [], set()
    schedules = {}   # rel -> start_utc z rozvrhovej tabulky
    # homepage ("") vzdy - obsahuje priame linky na *-streams-N stranky
    for lp in [""] + league_paths:
        try:
            html = fetch(f"{base}/{lp}", timeout=12)
        except Exception as e:
            log(f"WARN: league page {lp}: {e}")
            continue
        for m in EVENT_ANCHOR_RE.finditer(html):
            raw, lname = m.group(1), clean_link_text(m.group(2))
            # normalizuj na relativnu cestu (dedup napr. /x vs https://mirror/x)
            rel = urllib.parse.urlparse(raw).path or raw
            if rel not in seen:
                seen.add(rel)
                events.append((rel, lname, LEAGUE_SPORT.get(lp, "")))
        try:
            s = parse_schedule(html, datetime.now(timezone.utc))
            if s:
                log(f"schedule {lp or '/'}: {len(s)} zapasov s casom")
            schedules.update(s)
        except Exception as e:
            log(f"WARN: schedule parse {lp}: {e}")
        time.sleep(0.5)

    if max_events <= 0:
        max_events = len(events)   # 0 = vsetky
    log(f"found {len(events)} event links, scanning up to {max_events}")
    host_domains = stream_host_domains(domain)

    entries = []
    for path, lname, lsport in events[:max_events]:
        url = urllib.parse.urljoin(base + "/", path)
        try:
            html = fetch(url, timeout=12)
        except Exception as e:
            log(f"WARN: event {url}: {e}")
            continue
        streams = extract_from_event(html, host_domains)
        if streams:
            title = page_name(html, path)
            for i, s in enumerate(streams[:3]):
                nm = entry_name(title, s, path, lname)
                if i:
                    nm = f"{nm} (alt{i})"
                entries.append((nm, s, lsport, path))
                log(f"OK: {nm} -> {s}")
        time.sleep(0.5)

    seen_urls = set()          # globalny dedup napriec strankami
    entries = [(n, s, sp, r) for n, s, sp, r in entries if not (s in seen_urls or seen_urls.add(s))]

    icons = {}           # textove SVG -> ConfigMap data
    logos = {}           # binarne logo -> ConfigMap binaryData
    programmes = {}      # name -> (start_utc, stop_utc)
    cat_counters = {}
    lines = ["#EXTM3U"]
    for name, stream, lsport, rel in entries:
        sport = sport_resolve(lsport, name, stream)
        logo = league_logo(sport)
        if logo:
            ext = ".svg" if logo.lstrip()[:4] == b"<svg" else ".png"
            key = f"logo-{sport}{ext}"
            logos[key] = logo
            icon_url = f"{ICON_BASE}/{key}?{ICON_VER}"
        else:
            icon_url, icon_svg = channel_icon(name)
            icon_url = f"{icon_url}?{ICON_VER}"
            icons[icon_url.rsplit("/", 1)[-1].split("?")[0]] = icon_svg
        cat, base_chno = CATEGORIES.get(sport, CATEGORIES["tv"])
        chno = base_chno + cat_counters.get(cat, 0)
        cat_counters[cat] = cat_counters.get(cat, 0) + 1
        start = schedules.get(rel)
        if start:
            programmes[name] = (start, start + timedelta(hours=DURATIONS.get(sport, 3.0)))
        lines += [
            f'#EXTINF:-1 tvg-chno="{chno}" tvg-name="{name}" tvg-logo="{icon_url}" group-title="{cat}",{name}',
            f"#EXTVLCOPT:http-referrer={referer}",
            f"#EXTVLCOPT:http-user-agent={UA}",
            stream,
        ]
    return "\n".join(lines) + "\n", len(entries), icons, logos, programmes


def main():
    cfg = read_config()
    domain = resolve_domain(cfg)
    if not domain:
        log("ERROR: no working domain found - check status_page / fallback_domains in roxie-config")
        sys.exit(1)
    log(f"using domain: {domain}")

    m3u, count, icons, logos, programmes = crawl(domain, cfg)
    if count == 0:
        log("WARN: 0 streams found - site markup probably changed, tune regexes in scraper.py")
    meta = re.findall(r'tvg-name="([^"]+)" tvg-logo="([^"]+)"', m3u)
    publish_m3u(m3u, build_xmltv(meta, programmes), icons, logos, count)


if __name__ == "__main__":
    main()
