"""Local dashboard server (stdlib only): static files, JSON API and an SSE stream."""
from __future__ import annotations

import json
import mimetypes
import queue
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, unquote, urlparse

from .config import resource_path

if TYPE_CHECKING:
    from .core import Companion

STATIC_DIR = resource_path("app", "static")
# Licences and notices shipped inside the exe, shown at /licenses/<name> (Settings > General > About). CIG's terms:
# "Include this licence and required notices with every copy."
LICENSE_FILES = {
    "sc-datalink": ("LICENSE",), "notice": ("NOTICE",), "third-party": ("THIRD-PARTY-NOTICES.md",),
    "star-citizen-sdk-licence": ("app", "sctelemetry", "LICENSE"), "star-citizen-sdk-notice": ("app", "sctelemetry", "NOTICE"),
    "star-citizen-sdk-changes": ("app", "sctelemetry", "README.md"),
}
LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def _hostname(netloc: str) -> str:
    """ "127.0.0.1:3970" -> "127.0.0.1" (lower case; "" for anything odd)."""
    netloc = (netloc or "").strip().lower()
    return netloc.rsplit(":", 1)[0] if netloc.count(":") == 1 else netloc


def request_allowed(method: str, headers) -> bool:
    """Only the dashboard itself may use the API. Any web page open in the browser can send requests to
    127.0.0.1, so:
    * Host must be 127.0.0.1 / localhost: a page on some site whose name resolves to 127.0.0.1 ("DNS rebinding")
      sends its own name and could otherwise read the API as if it were the dashboard;
    * a POST must be JSON and, when the browser says where it comes from (Origin), come from the dashboard. A JSON
      POST from another site needs the browser to ask first (CORS preflight), which this server never allows.
    The POSTs change settings, install updates and send game actions (telemetry), so this matters."""
    if _hostname(headers.get("Host", "")) not in LOCAL_HOSTS:
        return False
    if method == "POST":
        if not (headers.get("Content-Type") or "").lower().startswith("application/json"):
            return False
        origin = headers.get("Origin")
        if origin is not None and _hostname(urlparse(origin).netloc) not in LOCAL_HOSTS:
            return False
    return True


def static_fingerprint() -> str:
    """A short hash of the dashboard's files. An open tab reloads itself when this changes - not only when the
    version number does (two builds can share a version while testing, and a tab would keep the old page)."""
    import hashlib
    h = hashlib.sha256()
    for f in [STATIC_DIR / "index.html", *sorted(STATIC_DIR.glob("*.js")), STATIC_DIR / "style.css"]:
        try:
            h.update(f.read_bytes())
        except OSError:
            pass
    return h.hexdigest()[:12]


class Broadcaster:
    """Fans SSE messages out to every open dashboard tab (one bounded queue per tab; a tab that falls
    4000 messages behind is dropped and reconnects with a fresh bootstrap)."""

    def __init__(self):
        self._clients: set[queue.Queue] = set()
        self._overlays: set[queue.Queue] = set()      # OBS overlays (obs.html): listeners, but not dashboard tabs
        self._pages: dict[queue.Queue, str] = {}      # which page a queue belongs to (its own random id)
        self._shows: dict[str, str] = {}              # page id -> the tab it has open
        self._lock = threading.Lock()
        self.clean = None      # streamer mode (privacy.py): what every message goes through before a page gets it

    def add(self, overlay: bool = False, page: str = "") -> queue.Queue:
        q = queue.Queue(maxsize=4000)
        with self._lock:
            self._clients.add(q)
            if page:
                self._pages[q] = page
            if overlay:
                self._overlays.add(q)
        return q

    def remove(self, q):
        with self._lock:
            self._clients.discard(q)
            self._overlays.discard(q)
            page = self._pages.pop(q, None)
            if page not in self._pages.values():      # it may have reconnected already
                self._shows.pop(page, None)

    def shows(self, page: str, tab: str) -> None:
        """A page says which tab it has open. Only pages that are listening count, so a closed one is forgotten."""
        with self._lock:
            if page in self._pages.values():
                self._shows[page] = tab

    def showing(self, tab: str) -> bool:
        """Is this tab open on any page? Also when the game covers the browser: that's how it's used."""
        with self._lock:
            return any(self._shows.get(p) == tab for q, p in self._pages.items() if q in self._clients)

    @property
    def count(self) -> int:
        """Everyone listening (dashboard tabs, a paired phone's relay, OBS overlays): worth sending updates to."""
        return len(self._clients)

    @property
    def tabs(self) -> int:
        """Dashboard tabs only: an OBS overlay left running doesn't mean the dashboard is open."""
        with self._lock:
            return len(self._clients - self._overlays)

    def send(self, kind: str, data) -> None:
        text = json.dumps(data, default=str)
        clean = self.clean() if self.clean else None
        payload = f"event: {kind}\ndata: {clean(text) if clean else text}\n\n".encode("utf-8")
        with self._lock:
            dead = []
            for q in self._clients:
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._clients.discard(q)
                self._overlays.discard(q)
                try:
                    q.put_nowait(None)
                except queue.Full:
                    pass

    def close_all(self):
        with self._lock:
            for q in self._clients:
                try:
                    q.put_nowait(None)
                except queue.Full:
                    pass
            self._clients.clear()
            self._overlays.clear()


def make_handler(app: "Companion"):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "SCCompanion"

        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        # ---------------------------------------------------------- helpers
        def _json(self, data, status=200):
            text = json.dumps(data, default=str)
            clean = app.broadcaster.clean() if app.broadcaster.clean else None      # streamer mode
            body = (clean(text) if clean else text).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _raw(self, data: bytes, ctype: str):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _refuse(self):
            """403 to a POST. Its (small) body is read and thrown away first: hanging up with it unread makes Windows reset the
            connection, and the answer gets lost on the way."""
            try:
                self.connection.settimeout(2)
                self.rfile.read(min(max(0, int(self.headers.get("Content-Length") or 0)), 65536))
            except (OSError, ValueError):
                pass
            self.close_connection = True
            return self.send_error(403)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            try:
                return json.loads(self.rfile.read(n).decode("utf-8"))
            except ValueError:
                return {}

        def _static(self, rel: str):
            path = (STATIC_DIR / rel).resolve()
            if STATIC_DIR.resolve() not in path.parents and path != STATIC_DIR.resolve():
                return self.send_error(404)
            if not path.is_file():
                return self.send_error(404)
            body = path.read_bytes()
            ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            if path.suffix == ".js":       # module scripts (the Ask tab) need exactly this; Windows' registry can say otherwise
                ctype = "text/javascript"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def _ai_file(self, path: str):
            """/ai/<model>/resolve/main/<file>: a file of a downloaded model, streamed (only names the pinned
            list knows; WebLLM checks the config, library and tokenizer against their hashes again)."""
            m = re.fullmatch(r"/ai/([\w.\-]+)/resolve/main/([\w.\-]+)", path)
            f = (app.ai.file(m.group(1), m.group(2)) or app.voice_pack.file(m.group(1), m.group(2))) if m else None
            if not f:
                return self.send_error(404)
            ctype = ("application/wasm" if f.suffix == ".wasm" else "application/json" if f.suffix == ".json"
                     else "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(f.stat().st_size))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            with open(f, "rb") as fh:
                while chunk := fh.read(1 << 20):
                    self.wfile.write(chunk)

        def _license(self, name: str):
            parts = LICENSE_FILES.get(name)
            path = resource_path(*parts) if parts else None
            if not path or not path.is_file():
                return self.send_error(404)
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _capture(self, name: str):
            """Screenshots taken this session (only plain file names inside the captures folder)."""
            if not re.fullmatch(r"[\w\-.]+\.png", name):
                return self.send_error(404)
            path = app.store.dir / "captures" / name
            if not path.is_file():
                return self.send_error(404)
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _clipfile(self, name: str):
            """A clip from OBS's recording folder for the Clips tab's player. Streamed in pieces with HTTP range
            support, so the player can seek without the whole (often 100+ MB) file being read."""
            path = app.clip_file(unquote(name))
            if not path:
                return self.send_error(404)
            try:
                size = path.stat().st_size
            except OSError:
                return self.send_error(404)      # listed, then deleted or moved: a clean 404, not a traceback
            start, end = 0, size - 1
            rng = self.headers.get("Range") or ""
            m = re.match(r"bytes=(\d*)-(\d*)$", rng.strip())
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else:                                   # "bytes=-500": the last 500 bytes
                    start = max(0, size - int(m.group(2)))
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(str(path))[0] or "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            left = end - start + 1
            try:
                with open(path, "rb") as f:
                    f.seek(start)
                    while left > 0:
                        chunk = f.read(min(1 << 20, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (ConnectionError, OSError):
                pass        # the player seeks by dropping the connection: normal

        # ------------------------------------------------------------ routes
        def _allowed(self, method: str, path: str) -> bool:
            return request_allowed(method, self.headers)

        def do_GET(self):
            if not self._allowed("GET", urlparse(self.path).path):
                return self.send_error(403)
            path = urlparse(self.path).path
            if path == "/favicon.ico":                      # browsers ask here on their own
                return self._static("favicon.ico")
            if path in ("/", "/index.html"):
                return self._static("index.html")
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            if path == "/events":                          # ?overlay=1: an OBS overlay (obs.html), not a tab
                q = parse_qs(urlparse(self.path).query)
                return self._sse(overlay=q.get("overlay") == ["1"], page=q.get("page", [""])[0][:40])
            if path.startswith("/captures/"):
                return self._capture(path[len("/captures/"):])
            if path.startswith("/licenses/"):
                return self._license(path[len("/licenses/"):])
            if path.startswith("/ai/"):                     # the AI helper's model files (ai.py), PC only
                return self._ai_file(path)
            if path.startswith("/clipfile/"):
                return self._clipfile(path[len("/clipfile/"):])
            if path == "/api/clips_list":
                return self._json(app.clips_list())
            if path == "/api/flights":
                return self._json(app.flights_list())
            if path == "/api/flight":
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                return self._json(app.flight(q.get("id", "")))
            if path == "/api/health":
                return self._json(app.health())
            if path == "/api/bootstrap":
                return self._json(app.bootstrap())
            if path == "/api/live":                        # read-only API for other programs on this PC (docs/local-api.md)
                return self._json(app.live_api())
            if path == "/api/installs":
                return self._json(app.installs_info())
            if path == "/api/browsers":
                return self._json(app.browsers_info())
            if path == "/api/mining_csv":
                data = app.mining_csv().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="mining-tally.csv"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return None
            if path == "/api/usercfg":
                return self._json(app.usercfg_info())
            if path == "/api/advisor":
                return self._json(app.advisor_last())
            if path == "/api/mining_places":
                return self._json(app.mining_places())
            if path == "/api/ships_data":                  # the Ships tab's data file (community data, not the game)
                return self._raw(app.ship_data.raw, "application/json; charset=utf-8")
            if path == "/api/craft_data":                  # blueprints, contracts, mining gear, places (community data)
                return self._raw(app.craft_data.raw, "application/json; charset=utf-8")
            if path.startswith("/themes/") and path.endswith(".css"):      # the player's own theme files, made safe
                css = app.theme_css(unquote(path[len("/themes/"):-4]))
                return self._raw(css, "text/css; charset=utf-8") if css is not None else self.send_error(404)
            if path in ("/api/industry", "/api/trade", "/api/rock"):
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                return self._json({"/api/industry": app.industry_info, "/api/trade": app.trade_info, "/api/rock": app.rock_info}[path](q))
            if path in ("/api/trade_rounds", "/api/craft_plan"):
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                return self._json({"/api/trade_rounds": app.trade_rounds, "/api/craft_plan": app.craft_plan_info}[path](q))
            if path == "/api/trade_runs":
                return self._json(app.trade_runs())
            if path == "/api/planets":                     # the planet maps; ?body= one of them in full
                return self._json(app.planets_info(parse_qs(urlparse(self.path).query).get("body", [""])[0]))
            if path == "/api/daylight":
                return self._json(app.daylight_here())
            if path == "/api/standing":
                return self._json(app.standing_info())
            if path == "/api/you":
                return self._json(app.you_info())
            if path == "/api/items":
                return self._json(app.items_info())
            if path == "/api/regear":                      # ?prices=1 asks UEX for shop prices (on the player's click)
                return self._json(app.regear_info("prices=1" in (urlparse(self.path).query or "")))
            if path == "/api/career":
                return self._json(app.career_info())
            if path == "/api/recap":
                return self._json(app.recap())
            if path == "/api/voice":
                return self._json(app.voice_info())
            if path == "/api/links":
                return self._json(app.links_info())
            if path == "/api/quantum":
                return self._json(app.quantum_info())
            if path == "/api/ship_voice":
                return self._json(app.ship_voice_info())
            if path == "/api/studio":                      # the voice studio; ?short=1 is only what changes while it works
                if "defaults=1" in (urlparse(self.path).query or ""):
                    return self._json({"defaults": app.studio.defaults()})
                return self._json(app.studio.status() if "short=1" in (urlparse(self.path).query or "") else app.studio.info())
            if path == "/api/studio_lines":                # ?voice=: the finished sound files a voice can play
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                return self._json(app.studio.lines(q.get("voice", "")))
            if path.startswith("/studio/"):                # one of them: /studio/<voice>/<file>.wav
                bits = path.split("/")
                f = app.studio.file(bits[2], bits[3]) if len(bits) == 4 else None
                return self._raw(f.read_bytes(), "audio/wav") if f else self.send_error(404)
            if path == "/api/school":
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                return self._json(app.school_info(q.get("ship", ""), q.get("place", "")))
            if path == "/api/languages":
                return self._json({"languages": app.languages()})
            if path.startswith("/lang/") and path.endswith(".json"):        # a translation, bundled or the player's own
                d = app.language_file(unquote(path[len("/lang/"):-5]))
                return self._json(d) if d else self.send_error(404)
            if path == "/api/themes":
                return self._json({"themes": app.themes_list()})
            if path == "/api/ships_info":
                return self._json(app.ships_info())
            if path == "/api/mining_find":                 # ?ore=Quantainium (Raw)&group=Ship Mining
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                return self._json(app.mining_find(q.get("ore", ""), q.get("group", "")))
            if path == "/api/mining_decode":               # ?sig=8000&place=cru-l1
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                return self._json(app.mining_decode(q.get("sig", ""), q.get("place", "")))
            if path == "/api/economy":                     # ?range=session|today|7|30|all  or  ?from=&to=
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                return self._json(app.economy(q.get("range", ""), q.get("from", ""), q.get("to", "")))
            self.send_error(404)

        def do_POST(self):
            if not self._allowed("POST", urlparse(self.path).path):
                return self._refuse()
            path = urlparse(self.path).path
            body = self._body()
            if path == "/api/game_action":                 # one click on the Ship tab's controls = one action
                return self._json(app.game_action(str(body.get("action", ""))))
            if path == "/api/game_actions":                # which actions the game accepts (sends none)
                return self._json(app.game_actions())
            if path == "/api/phone":                       # phone access: status, pairing QR, remove (PC only)
                return self._json(app.phone_action(str(body.get("action", "")), str(body.get("id") or "")))
            if path == "/api/contact":
                app.state.set_contact(str(body.get("name", "")), body.get("status"))
                return self._json({"ok": True})
            if path == "/api/payout":
                amt = body.get("amount")
                amt = int(amt) if amt not in (None, "") else None
                return self._json({"ok": app.state.set_payout(str(body.get("key")), amt)})
            if path == "/api/page":                        # which tab a page has open (the mining reader runs with its tab)
                app.broadcaster.shows(str(body.get("page") or "")[:40], str(body.get("tab") or "")[:40])
                return self._json({"ok": True})
            if path == "/api/settings":
                return self._json(app.update_settings(body))
            if path == "/api/usercfg":
                return self._json(app.usercfg_save(body.get("values") or {}, body.get("custom")))
            if path == "/api/mining_tally":
                return self._json(app.mining_tally(str(body.get("action", ""))))
            if path == "/api/clip_save":
                return self._json(app.clip_save())
            if path == "/api/clips_open":
                return self._json(app.clips_open(str(body.get("name") or "")))
            if path == "/api/ai":                          # the AI helper: download / cancel / remove / status
                return self._json(app.ai_action(str(body.get("action", "")), str(body.get("model") or "")))
            if path == "/api/ai_brief":                    # the notes for one question (nothing goes online)
                return self._json(app.ai_brief(str(body.get("q") or ""), str(body.get("model") or ""),
                                               bool(body.get("short"))))
            if path == "/api/industry":                    # timers, hauling lots, goal (kept on this PC)
                return self._json(app.industry_act(body))
            if path == "/api/career":                      # mark a moment, a bug report draft
                return self._json(app.career_act(body))
            if path == "/api/quantum":                     # the quantum planner: works out routes, keeps your areas and spots
                return self._json(app.quantum_act(body if isinstance(body, dict) else {}))
            if path == "/api/ship_voice":                  # the ship voice: download / remove, try one out
                return self._json(app.ship_voice_act(body if isinstance(body, dict) else {}))
            if path == "/api/studio":
                return self._json(app.studio_act(body if isinstance(body, dict) else {}))
            if path == "/api/school":
                return self._json(app.school_stop(body if isinstance(body, dict) else {}))
            if path in ("/api/planets", "/api/standing", "/api/craft_plan", "/api/backup"):       # all kept on this PC
                return self._json({"/api/planets": app.planets_act, "/api/standing": app.standing_act, "/api/craft_plan": app.craft_plan_act,
                                   "/api/backup": app.backup_act}[path](body))
            if path == "/api/language_template":
                return self._json(app.language_template())
            if path == "/api/theme_template":
                return self._json(app.theme_template())
            if path == "/api/ship_builds":                 # save / delete a build (kept on this PC)
                return self._json(app.ship_build_action(str(body.get("action", "")), body.get("build"),
                                                        str(body.get("id") or "")))
            if path == "/api/flights":
                return self._json(app.flight_action(str(body.get("action", "")), str(body.get("id") or "")))
            if path == "/api/exec_sync":
                return self._json(app.exec_sync(bool(body.get("clear"))))
            if path == "/api/obs_launch":
                return self._json(app.obs_launch())
            if path == "/api/open_dashboard":
                return self._json(app.open_dashboard())
            if path == "/api/version":
                return self._json(app.switch_version(str(body.get("version", ""))))
            if path == "/api/update_check":
                return self._json(app.update_check())
            if path == "/api/update_install":
                return self._json(app.update_install())
            if path == "/api/group":
                return self._json(app.group_action(str(body.get("action", "")), str(body.get("code") or ""),
                                                   str(body.get("relay") or "")))
            if path == "/api/history":
                if body.get("live"):
                    return self._json(app.back_to_live())
                return self._json(app.load_history(str(body.get("from") or ""), str(body.get("to") or "")))
            if path == "/api/party_forget":
                return self._json(app.party_forget(str(body.get("handle", ""))))
            if path == "/api/test_capture":
                return self._json(app.test_capture())
            if path == "/api/server_name":
                return self._json(app.set_server_name(str(body.get("shard", "")), body.get("name")))
            if path == "/api/advisor_scan":
                return self._json(app.advisor_scan())
            if path == "/api/advisor_open":
                return self._json(app.advisor_open(str(body.get("key", ""))))
            if path == "/api/open_folder":
                return self._json(app.open_folder(str(body.get("which", "session"))))
            self.send_error(404)

        def _sse(self, overlay: bool = False, page: str = ""):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = app.broadcaster.add(overlay, page)
            try:
                # retry: tells the browser to reconnect every 2 s if SC DataLink goes away - so a tab left open
                # comes back quickly when the app starts again (and the app then doesn't open a second tab)
                text = json.dumps(app.bootstrap(), default=str)
                clean = app.broadcaster.clean() if app.broadcaster.clean else None
                first = f"retry: 2000\nevent: bootstrap\ndata: {clean(text) if clean else text}\n\n"
                self.wfile.write(first.encode("utf-8"))
                self.wfile.flush()
                while not app.stop_event.is_set():
                    try:
                        msg = q.get(timeout=15)
                    except queue.Empty:
                        msg = b": ping\n\n"
                    if msg is None:
                        break
                    self.wfile.write(msg)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                app.broadcaster.remove(q)
                self.close_connection = True

    return Handler


def phone_request_allowed(method: str, path: str, headers, host: str) -> bool:
    """A phone (phone.py) may only reach the Ship tab: its page, the telemetry stream and the two game-action
    routes, and only with the address it was paired on (Host = ip:port, so a renamed site can't rebind to it)."""
    from .phone import PHONE_GET, PHONE_POST
    if not host or (headers.get("Host") or "").strip().lower() != host:
        return False
    if method == "GET":
        return path in PHONE_GET or path.startswith("/static/")
    if method == "POST":
        if not (headers.get("Content-Type") or "").lower().startswith("application/json"):
            return False
        origin = headers.get("Origin")
        if origin is not None and origin.rstrip("/").lower() != f"http://{host}":
            return False
        return path in PHONE_POST
    return False


PAIR_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SC DataLink</title><style>body{{font:16px system-ui,sans-serif;background:#0b0f14;color:#dde6ee;margin:0;padding:28px;line-height:1.5}}
h1{{font-size:20px}}</style></head><body><h1>SC DataLink</h1><p>{msg}</p></body></html>"""


def make_phone_handler(app: "Companion", phone):
    """The dashboard's handler, cut down for a paired phone (phone.PhoneAccess)."""
    from .phone import COOKIE, cookie_token

    class PhoneHandler(make_handler(app)):
        def _page(self, status: int, msg: str, headers=()):
            body = PAIR_PAGE.format(msg=msg).encode("utf-8")
            self.send_response(status)
            for k, v in headers:
                self.send_header(k, v)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _device(self):
            return phone.device(cookie_token(self.headers.get("Cookie")))

        def _allowed(self, method: str, path: str) -> bool:
            return phone_request_allowed(method, path, self.headers, phone.host) and self._device() is not None

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/pair" and (self.headers.get("Host") or "").strip().lower() == phone.host:
                code = (parse_qs(u.query).get("c") or [""])[0]
                token = phone.pair(code, self.headers.get("User-Agent") or "")
                if not token:
                    return self._page(403, "This code has expired or was already used. On your PC, open SC DataLink "
                                           "&gt; Settings &gt; <b>Phone or tablet</b> and scan the new QR code.")
                return self._page(303, 'Connected. <a href="/#ship">Open the Ship tab</a>.', (
                    ("Set-Cookie", f"{COOKIE}={token}; Max-Age=31536000; Path=/; HttpOnly; SameSite=Lax"),
                    ("Location", "/#ship")))
            if not phone_request_allowed("GET", u.path, self.headers, phone.host):
                return self.send_error(403)
            if self._device() is None:
                return self._page(401, "This phone isn't connected. On your PC, open SC DataLink &gt; Settings &gt; "
                                       "<b>Phone or tablet</b> and scan the QR code.")
            if u.path == "/api/bootstrap":
                return self._json(app.phone_bootstrap())
            if u.path == "/events":
                return self._phone_sse()
            return super().do_GET()

        def _phone_sse(self):
            """Only what the Ship tab needs: the telemetry ("tm" as it comes) and its settings when they change."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = app.broadcaster.add()
            token = cookie_token(self.headers.get("Cookie"))
            try:
                boot = app.phone_bootstrap()
                last = json.dumps(boot["state"]["settings"], sort_keys=True)
                self.wfile.write(f"retry: 2000\nevent: bootstrap\ndata: {json.dumps(boot, default=str)}\n\n".encode("utf-8"))
                self.wfile.flush()
                while not app.stop_event.is_set():
                    try:
                        msg = q.get(timeout=15)
                    except queue.Empty:
                        msg = b": ping\n\n"
                    if msg is None or phone.device(token) is None:     # app closing, phone removed or access off
                        break
                    if msg.startswith((b"event: state\n", b"event: bootstrap\n")):
                        st = app.phone_bootstrap()["state"]["settings"]
                        key = json.dumps(st, sort_keys=True)
                        if key == last:
                            continue
                        last = key
                        msg = f"event: phone\ndata: {json.dumps({'settings': st})}\n\n".encode("utf-8")
                    elif not msg.startswith((b"event: tm\n", b":")):
                        continue
                    self.wfile.write(msg)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                app.broadcaster.remove(q)
                self.close_connection = True

    return PhoneHandler


class PhoneServer:
    """The phone's server (phone.py): on the PC's private network address only, the dashboard's port if free."""

    def __init__(self, app: "Companion", phone, ip: str, port: int):
        self.httpd = None
        last_err = None
        for p in range(port, port + 10):
            try:
                self.httpd = ThreadingHTTPServer((ip, p), make_phone_handler(app, phone))
                self.httpd.daemon_threads = True
                self.port = p
                break
            except OSError as e:
                last_err = e
        if self.httpd is None:
            raise OSError(f"no free port in {port}-{port + 9}: {last_err}")
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.3},
                         name="PhoneServer", daemon=True).start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class DashboardServer:
    """Local-only HTTP server (127.0.0.1). Takes the first free port from `port` to port+9, so a second
    copy of the app silently lands on 3971. Routes: make_handler / docs/dashboard.md."""

    def __init__(self, app: "Companion", port: int):
        self.app = app
        self.httpd = None
        self.port = None
        last_err = None
        for p in range(port, port + 10):
            try:
                self.httpd = ThreadingHTTPServer(("127.0.0.1", p), make_handler(app))
                self.httpd.daemon_threads = True
                self.port = p
                break
            except OSError as e:
                last_err = e
        if self.httpd is None:
            raise OSError(f"No free port in {port}-{port + 9}: {last_err}")
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.3},
                                       name="DashboardServer", daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def start(self):
        self.thread.start()

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
