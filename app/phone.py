# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Phone / tablet access (off by default): the Ship tab on the player's own phone, over their home network.

Why this is allowed: CIG's Developer Terms say "Keep telemetry on the player's device and connected local peripherals
unless the documentation expressly permits a specific transfer and the player enables it", and the game's own
documentation offers exactly that ("Local Services Access = External: accept connections from all network
interfaces ... Use this setting only on a network that you trust"). SC DataLink does the same, but tighter:
- off until the player turns it on; it then listens on the PC's **private** network address only (never a public one,
  never every address at once), and the game itself stays on Local Only;
- a phone must be **paired**: a one-time code in a QR code on the PC, valid PAIR_TTL_S, gives that phone its own key
  (a cookie). Only a hash of the key is stored; the player can remove a phone any time;
- a phone gets **only the Ship tab**: the telemetry and the four settings it needs, and the two game-action routes
  (one action per click, like on the PC). Settings, updates, files, clips, the group: PC only (server.make_phone_handler).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import secrets
import socket
import threading
import time

log = logging.getLogger(__name__)

PAIR_TTL_S = 300            # a QR code works for 5 minutes, once
PAIR_MAX_TRIES = 20         # wrong codes before the current one is thrown away
MAX_DEVICES = 8
COOKIE = "scdl_phone"
# What a phone may read and do (server.make_phone_handler). Everything else answers 403.
PHONE_GET = ("/", "/index.html", "/favicon.ico", "/events", "/api/bootstrap")
PHONE_POST = ("/api/game_action", "/api/game_actions")
PHONE_SETTINGS = ("telemetry_on", "telemetry_passphrase_set", "ship_controls", "ship_layouts", "tm_notices", "tm_notice_sound",
                  "tm_voice", "tm_gpws", "tm_land_view", "tm_voice_land", "tm_voice_combat", "tm_voice_qt",
                  "alerts", "callout_limits", "streamer_mode", "language")


HOME_NETWORKS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def private_address(ip: str) -> bool:
    """A home / office network address (RFC 1918: 192.168.x, 10.x, 172.16-31.x): never a public, loopback or
    link-local one."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and any(a in n for n in HOME_NETWORKS)


def lan_address() -> str | None:
    """The PC's address on its network: the one Windows would use for outside traffic. A UDP "connect" only picks
    the route; no packet is sent (192.0.2.1 is a documentation-only address)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
    except OSError:
        return None
    return ip if private_address(ip) else None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def cookie_token(cookie_header: str | None) -> str:
    for part in (cookie_header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v.strip()
    return ""


def device_name(user_agent: str) -> str:
    ua = user_agent or ""
    for key, name in (("iPad", "iPad"), ("iPhone", "iPhone"), ("Android", "Android"), ("Windows", "Windows PC"),
                      ("Macintosh", "Mac"), ("Linux", "Linux")):
        if key in ua:
            kind = "tablet" if key == "Android" and "Mobile" not in ua else ""
            return f"{name} {kind}".strip()
    return "Phone"


class PhoneAccess:
    """settings: config.Settings (keys phone_access, phone_devices). serve(ip) -> a started server with .port/.stop()
    (core passes server.PhoneServer). ip: only for tests (the real address comes from lan_address())."""

    def __init__(self, settings, serve, ip: str | None = None):
        self.settings = settings
        self._serve = serve
        self._ip_override = ip
        self._lock = threading.Lock()
        self._code_hash = ""
        self._code_until = 0.0
        self._tries = 0
        self.server = None
        self.ip: str | None = None
        self.error = ""
        self._seen_saved: dict[str, float] = {}

    # ------------------------------------------------------------ server
    @property
    def host(self) -> str:
        """The Host header a phone sends (ip:port); anything else is refused (DNS rebinding)."""
        return f"{self.ip}:{self.server.port}" if self.server and self.ip else ""

    @property
    def url(self) -> str:
        return f"http://{self.host}/" if self.host else ""

    def apply(self):
        """Start or stop to match the setting (on start-up and when it's changed)."""
        if self.settings.get("phone_access"):
            self.start()
        else:
            self.stop()

    def start(self):
        with self._lock:
            if self.server:
                return
            ip = self._ip_override or lan_address()
            if not ip:
                self.error = "no home network found (this PC needs a private address like 192.168.x.x)"
                return
            try:
                self.server = self._serve(ip)
            except OSError as e:
                self.error = f"couldn't open the phone address: {e}"
                return
            self.ip, self.error = ip, ""
        log.info("phone access at %s", self.url)

    def stop(self):
        with self._lock:
            srv, self.server, self.ip = self.server, None, None
            self._code_hash, self._code_until = "", 0.0
        if srv:
            try:
                srv.stop()
            except Exception:  # noqa: BLE001
                log.exception("phone server stop")

    @property
    def running(self) -> bool:
        return self.server is not None

    # ------------------------------------------------------------ pairing
    def new_code(self) -> dict:
        """A fresh one-time pairing link (replaces the previous one)."""
        if not self.running:
            return {"ok": False, "error": self.error or "phone access is off"}
        code = secrets.token_urlsafe(12)
        with self._lock:
            self._code_hash, self._code_until, self._tries = _hash(code), time.time() + PAIR_TTL_S, 0
        link = f"{self.url}pair?c={code}"
        return {"ok": True, "url": link, "expires_in": PAIR_TTL_S, "svg": qr_svg(link)}

    def pair(self, code: str, user_agent: str = "") -> str | None:
        """The phone opened the QR link: a new key for it (or None: wrong, used or expired code)."""
        with self._lock:
            if not self._code_hash or time.time() > self._code_until:
                return None
            if not hmac.compare_digest(_hash(code or ""), self._code_hash):
                self._tries += 1
                if self._tries >= PAIR_MAX_TRIES:
                    self._code_hash = ""
                return None
            self._code_hash = ""                    # once
        token = secrets.token_urlsafe(32)
        dev = {"id": secrets.token_hex(4), "hash": _hash(token), "name": device_name(user_agent),
               "added": int(time.time()), "seen": int(time.time())}
        devices = [d for d in self._devices()][-(MAX_DEVICES - 1):] + [dev]
        self.settings.update({"phone_devices": devices})
        log.info("phone paired: %s", dev["name"])
        return token

    def _devices(self) -> list[dict]:
        v = self.settings.get("phone_devices")
        return [d for d in v if isinstance(d, dict) and d.get("hash")] if isinstance(v, list) else []

    def device(self, token: str) -> dict | None:
        """The paired device with this key, or None."""
        if not token or not self.running:
            return None
        h = _hash(token)
        for d in self._devices():
            if hmac.compare_digest(d["hash"], h):
                self._touch(d)
                return d
        return None

    def _touch(self, d: dict):
        """Remember when a phone was last used (written at most every 10 minutes per phone)."""
        now = time.time()
        if now - self._seen_saved.get(d["id"], 0) < 600:
            return
        self._seen_saved[d["id"]] = now
        self.settings.update({"phone_devices": [dict(x, seen=int(now)) if x["id"] == d["id"] else x
                                                for x in self._devices()]})

    def remove(self, dev_id: str | None = None):
        """Forget one phone (or all of them): its key stops working at once."""
        keep = [d for d in self._devices() if dev_id and d["id"] != dev_id]
        self.settings.update({"phone_devices": keep})

    def status(self) -> dict:
        return {"on": bool(self.settings.get("phone_access")), "running": self.running, "url": self.url,
                "error": "" if self.running else self.error,
                "devices": [{k: d.get(k) for k in ("id", "name", "added", "seen")} for d in self._devices()]}


def qr_svg(text: str) -> str:
    """The pairing link as an inline SVG QR code (dark on white, so phones read it in either theme)."""
    try:
        import segno
    except ImportError:
        return ""
    return segno.make(text, error="m").svg_inline(scale=6, border=3, dark="#000", light="#fff")
