"""App portal for https://apps.lan/: lists all Komodo stacks with description and link.

Reads the Komodo API (read-only service user): read/ListStacks for name and state,
read/GetStack for description and environment. The link is taken from the stack's
environment: PORTAL_URL=<url> if set (PORTAL_URL=none: no link), otherwise the first *_HOST / *_DOMAIN value that
ends in one of PORTAL_DOMAINS (https://<value>). Only these values are read, other
environment lines (secret placeholders) are never shown.

Standard library only, so it runs on the plain python image without a build.
"""

import html
import json
import logging
import os
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KOMODO_URL = os.environ["KOMODO_URL"].rstrip("/")
KOMODO_API_KEY = os.environ["KOMODO_API_KEY"]
KOMODO_API_SECRET = os.environ["KOMODO_API_SECRET"]
DOMAINS = [
    d.strip()
    for d in os.environ.get("PORTAL_DOMAINS", "apps.lan").split(",")
    if d.strip()
]
# Extra links that are no Komodo stack: "Name|URL|Description;Name|URL|Description"
EXTRA_LINKS = os.environ.get("PORTAL_EXTRA_LINKS", "")
SELF_STACK = os.environ.get("PORTAL_STACK", "portal")
CACHE_SECONDS = int(os.environ.get("PORTAL_CACHE_SECONDS", "60"))
TITLE = os.environ.get("PORTAL_TITLE", "Homelab")
LISTEN_PORT = int(os.environ.get("PORTAL_PORT", "8080"))

HOST_VAR = re.compile(r"^\s*([A-Z0-9_]*_(?:HOST|DOMAIN))\s*=\s*(\S+)\s*$")
URL_VAR = re.compile(r"^\s*PORTAL_URL\s*=\s*(\S+)\s*$")

log = logging.getLogger("portal")


def komodo(request: str, params: dict):
    req = urllib.request.Request(
        f"{KOMODO_URL}/read/{request}",
        data=json.dumps(params).encode(),
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": KOMODO_API_KEY,
            "X-Api-Secret": KOMODO_API_SECRET,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


def matches_domain(host: str) -> bool:
    return any(host == d or host.endswith("." + d) for d in DOMAINS)


def link_from_environment(environment: str) -> str | None:
    lines = environment.splitlines()
    for line in lines:
        m = URL_VAR.match(line)
        if m:
            return None if m.group(1).lower() == "none" else m.group(1)
    for line in lines:
        m = HOST_VAR.match(line)
        if m and matches_domain(m.group(2)):
            return "https://" + m.group(2)
    return None


def load_stack(item: dict) -> dict:
    stack = komodo("GetStack", {"stack": item["id"]})
    config = stack.get("config") or {}
    return {
        "name": item["name"],
        "description": stack.get("description") or "",
        "state": (item.get("info") or {}).get("state", "unknown"),
        "url": link_from_environment(config.get("environment") or ""),
    }


def load_entries() -> list[dict]:
    items = [i for i in komodo("ListStacks", {}) if i["name"] != SELF_STACK]
    with ThreadPoolExecutor(max_workers=6) as pool:
        entries = list(pool.map(load_stack, items))
    for raw in EXTRA_LINKS.split(";"):
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) >= 2 and parts[0] and parts[1]:
            entries.append(
                {
                    "name": parts[0],
                    "description": parts[2] if len(parts) > 2 else "",
                    "state": None,
                    "url": parts[1],
                }
            )
    return sorted(entries, key=lambda e: e["name"].lower())


class Cache:
    """Last good result; refreshed on request when older than CACHE_SECONDS."""

    def __init__(self):
        self.lock = threading.Lock()
        self.entries: list[dict] | None = None
        self.loaded_at = 0.0
        self.error: str | None = None

    def get(self):
        with self.lock:
            if time.monotonic() - self.loaded_at >= CACHE_SECONDS:
                try:
                    self.entries = load_entries()
                    self.error = None
                except Exception as exc:  # noqa: BLE001 - keep the last good list, show a warning
                    log.warning("Komodo API failed: %s", exc)
                    self.error = str(exc)
                self.loaded_at = time.monotonic()
            return self.entries, self.error


cache = Cache()

STATE_LABEL = {
    "running": ("ok", "läuft"),
    "deploying": ("warn", "deployt"),
    "restarting": ("warn", "startet neu"),
    "paused": ("warn", "pausiert"),
    "stopped": ("off", "gestoppt"),
    "created": ("off", "angelegt"),
    "down": ("off", "aus"),
    "unhealthy": ("bad", "unhealthy"),
    "dead": ("bad", "tot"),
    "unknown": ("off", "unbekannt"),
}

CSS = """
:root { color-scheme: light dark; --bg:#f6f7f9; --card:#fff; --text:#1c2026; --muted:#5f6b7a;
  --line:#e2e6eb; --accent:#2f6fde; --ok:#2e9d5b; --warn:#d08a14; --bad:#d64545; --off:#9aa4b0; }
@media (prefers-color-scheme: dark) { :root { --bg:#14171c; --card:#1d2128; --text:#e6e9ee;
  --muted:#98a2ae; --line:#2b313a; --accent:#6ea1ff; } }
* { box-sizing: border-box; }
[hidden] { display:none !important; }
body { margin:0; background:var(--bg); color:var(--text);
  font:15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width:1100px; margin:0 auto; padding:32px 20px 48px; }
header { display:flex; align-items:baseline; justify-content:space-between; gap:16px; flex-wrap:wrap; }
h1 { font-size:24px; margin:0 0 4px; }
h2 { font-size:13px; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); margin:32px 0 12px; }
input { font:inherit; padding:7px 10px; border:1px solid var(--line); border-radius:8px;
  background:var(--card); color:var(--text); min-width:240px; }
.grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(250px, 1fr)); gap:12px; }
a.card { display:block; text-decoration:none; color:inherit; background:var(--card);
  border:1px solid var(--line); border-radius:10px; padding:14px 16px; }
a.card:hover, a.card:focus-visible { border-color:var(--accent); outline:none; }
.name { font-weight:600; display:flex; align-items:center; gap:8px; }
.url { color:var(--accent); font-size:13px; word-break:break-all; }
.desc { color:var(--muted); font-size:13px; margin-top:6px; }
.dot { width:8px; height:8px; border-radius:50%; flex:none; background:var(--off); }
.dot.ok { background:var(--ok); } .dot.warn { background:var(--warn); } .dot.bad { background:var(--bad); }
ul.plain { list-style:none; padding:0; margin:0; columns:2 260px; }
ul.plain li { padding:3px 0; color:var(--muted); font-size:13px; display:flex; gap:8px; align-items:center; }
ul.plain b { color:var(--text); font-weight:600; }
.warning { background:var(--card); border:1px solid var(--bad); border-radius:8px; padding:10px 14px; margin-top:16px; }
.muted { color:var(--muted); font-size:13px; }
"""

SCRIPT = """
const q = document.getElementById('q');
q.addEventListener('input', () => {
  const t = q.value.toLowerCase();
  document.querySelectorAll('[data-search]').forEach(el => {
    el.hidden = t && !el.dataset.search.includes(t);
  });
});
q.addEventListener('keydown', e => {
  if (e.key !== 'Enter') return;
  const first = [...document.querySelectorAll('a.card')].find(a => !a.hidden);
  if (first) location.href = first.href;
});
"""


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def dot(state) -> str:
    if state is None:
        return ""
    cls, label = STATE_LABEL.get(state, ("off", state))
    return f'<span class="dot {cls}" title="{esc(label)}"></span>'


def card(e: dict) -> str:
    shown = re.sub(r"^https?://", "", e["url"]).rstrip("/")
    search = esc(f"{e['name']} {e['description']} {shown}".lower())
    return (
        f'<a class="card" href="{esc(e["url"])}" data-search="{search}">'
        f'<div class="name">{dot(e["state"])}{esc(e["name"])}</div>'
        f'<div class="url">{esc(shown)}</div>'
        + (
            f'<div class="desc">{esc(e["description"])}</div>'
            if e["description"]
            else ""
        )
        + "</a>"
    )


def group_of(url: str) -> str:
    host = re.sub(r"^https?://", "", url).split("/")[0].split(":")[0]
    for d in DOMAINS:
        if host == d or host.endswith("." + d):
            return d
    return "Weitere"


def render(entries: list[dict] | None, error: str | None) -> str:
    parts = []
    if error:
        parts.append(
            f'<div class="warning">Komodo ist nicht erreichbar ({esc(error)}).'
            + (" Die Liste ist vom letzten erfolgreichen Abruf." if entries else "")
            + "</div>"
        )
    entries = entries or []
    linked = [e for e in entries if e["url"]]
    groups = DOMAINS + ["Weitere"]
    for g in groups:
        items = [e for e in linked if group_of(e["url"]) == g]
        if items:
            parts.append(
                f'<h2>{esc(g)}</h2><div class="grid">{"".join(card(e) for e in items)}</div>'
            )
    rest = [e for e in entries if not e["url"]]
    if rest:
        lis = "".join(
            f'<li data-search="{esc((e["name"] + " " + e["description"]).lower())}">'
            f"{dot(e['state'])}<span><b>{esc(e['name'])}</b>"
            + (f" · {esc(e['description'])}" if e["description"] else "")
            + "</span></li>"
            for e in rest
        )
        parts.append(f'<h2>Ohne Weboberfläche</h2><ul class="plain">{lis}</ul>')
    return f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(TITLE)}</title><style>{CSS}</style></head>
<body><main>
<header><div><h1>{esc(TITLE)}</h1>
<div class="muted">{len(linked)} Apps aus Komodo · Enter öffnet den ersten Treffer</div></div>
<input id="q" type="search" placeholder="Suchen …" autofocus autocomplete="off"></header>
{"".join(parts)}
</main><script>{SCRIPT}</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "portal"
    sys_version = ""

    def send(self, status: int, body: str, content_type: str):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'",
        )
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/healthz":
            self.send(200, "ok\n", "text/plain; charset=utf-8")
        elif path == "/":
            entries, error = cache.get()
            self.send(
                200 if entries is not None else 503,
                render(entries, error),
                "text/html; charset=utf-8",
            )
        elif path == "/api/apps":
            entries, error = cache.get()
            body = json.dumps(
                {"apps": entries or [], "error": error}, ensure_ascii=False
            )
            self.send(200 if entries is not None else 503, body, "application/json")
        else:
            self.send(404, "not found\n", "text/plain; charset=utf-8")

    do_HEAD = do_GET

    def log_message(self, fmt, *args):  # health checks every 30 s would flood the log
        if not self.path.startswith("/healthz"):
            log.info("%s %s", self.address_string(), fmt % args)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    log.info(
        "listening on :%d, Komodo %s, domains %s",
        LISTEN_PORT,
        KOMODO_URL,
        ",".join(DOMAINS),
    )
    ThreadingHTTPServer(("0.0.0.0", LISTEN_PORT), Handler).serve_forever()
