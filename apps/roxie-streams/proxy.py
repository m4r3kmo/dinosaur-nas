#!/usr/bin/env python3
"""HLS proxy s browser impersonation (curl_cffi) - obchadza TLS-fingerprint WAF.

Endpoints:
  GET /proxy?u=<url>   - proxy + rewrite HLS playlist (segmenty smeruju cez proxy)
  GET /check?u=<url>   - 200 ak upstream vracia platny HLS playlist, inak 502
  GET /health          - 200
"""
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote, urljoin

from curl_cffi import requests as creq

REFERER = os.environ.get("REFERER", "https://roxiestreams.info/")
PORT = int(os.environ.get("PORT", "8080"))

IMPERSONATE = os.environ.get("IMPERSONATE", "chrome")  # genericky = najnovsi podporovany
_local = threading.local()          # curl_cffi Session NIE JE thread-safe


def get_session():
    s = getattr(_local, "s", None)
    if s is None:
        s = creq.Session(impersonate=IMPERSONATE)
        _local.s = s
    return s


def fetch(url, timeout=30):
    return get_session().get(url, headers={"Referer": REFERER, "Accept": "*/*"},
                             timeout=timeout, allow_redirects=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        print(f"[proxy] {fmt % args}", flush=True)

    def _send(self, code, body=b"", ctype="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if body and not getattr(self, "_head_only", False):
            self.wfile.write(body)

    def do_HEAD(self):
        self._head_only = True
        self.do_GET()

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        url = qs.get("u", [""])[0]

        if parsed.path == "/health":
            self._send(200, b"ok")
            return
        if not url.startswith("http"):
            self._send(400, b"bad request")
            return

        try:
            r = fetch(url)
        except Exception as e:
            print(f"[proxy] FETCH FAIL {url}: {e}", flush=True)
            self._send(502, b"upstream error")
            return

        body = r.content
        ctype = r.headers.get("content-type", "") or "application/octet-stream"
        is_hls = body.lstrip().startswith(b"#EXTM3U")

        if parsed.path == "/check":
            self._send(200 if (r.status_code == 200 and is_hls) else 502,
                       b"ok" if is_hls else b"bad")
            return

        if is_hls:  # rewrite segmentov cez proxy (relativne aj absolutne URL)
            base = url.rsplit("/", 1)[0] + "/"
            lines = []
            for line in body.decode("utf-8", "replace").splitlines():
                s = line.strip()
                if not s or s.startswith("#"):
                    lines.append(line)
                else:
                    seg = urljoin(base, s)
                    if re.search(r"\.(ts|m4s|mp4|aac|m3u8)(\?|$)", seg, re.I):
                        lines.append(f"/proxy?u={quote(seg, safe='')}")
                    else:
                        lines.append(f"/proxy?u={quote(seg, safe='')}&ext=.ts")
            body = ("\n".join(lines) + "\n").encode()
            ctype = "application/vnd.apple.mpegurl"

        self._send(200, body, ctype)


if __name__ == "__main__":
    print(f"[proxy] listening on :{PORT}, referer={REFERER}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()