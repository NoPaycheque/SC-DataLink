"""Screen capture + Windows OCR.

Used now for 'what was on screen when I got downed / injured / killed' (to catch an
attacker's name if the game shows one) and later for the mining scanner.

* capture: `mss` grabs one monitor as raw BGRA (no Pillow needed)
* OCR:     Windows' built-in engine (Windows.Media.Ocr via the `winrt` packages)
Both are optional: if they are missing the watcher reports itself as unavailable.
"""
from __future__ import annotations

import asyncio
import logging
import queue
import re
import threading
import time
from pathlib import Path

from .osinfo import IS_WINDOWS

log = logging.getLogger("scdatalink.screen")

try:
    import mss
    import mss.tools
except ImportError:  # pragma: no cover
    mss = None

try:
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter
except ImportError:  # pragma: no cover
    OcrEngine = None

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

import ctypes
try:
    import ctypes.wintypes as wt
except (ImportError, ValueError):  # not Windows
    wt = None

GAME_EXE = "starcitizen.exe"   # also the process name under Wine / Proton on Linux


def _make_dpi_aware():
    """Window coordinates must be real pixels, not scaled ones (125%/150% Windows scaling)."""
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass


_make_dpi_aware()


_pid_cache: tuple[float, set] = (0.0, set())


def game_pids() -> set[int]:
    """PIDs of StarCitizen.exe, cached for 2 s (the overlay asks several times a second)."""
    global _pid_cache
    if psutil is None:
        return set()
    if time.time() - _pid_cache[0] > 2.0:
        _pid_cache = (time.time(), {p.pid for p in psutil.process_iter(["name"])
                                    if (p.info.get("name") or "").lower() == GAME_EXE})
    return _pid_cache[1]


def game_is_foreground() -> bool:
    if not IS_WINDOWS:
        return False   # (Linux: screen reading isn't supported yet - see docs/linux.md)
    hwnd = ctypes.windll.user32.GetForegroundWindow()
    if not hwnd:
        return False
    pid = wt.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value in game_pids()


def find_game_window() -> dict | None:
    """Screen rectangle of the visible Star Citizen window, on whatever monitor it is.
    Returns {'left','top','width','height'} or None (game not running / minimized)."""
    pids = game_pids()
    if not pids or not IS_WINDOWS:
        return None
    user32, best = ctypes.windll.user32, []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(hwnd, _):
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            r = wt.RECT()
            # DWM bounds exclude the invisible resize border; fall back to the plain window rect.
            if ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
                user32.GetWindowRect(hwnd, ctypes.byref(r))
            w, h = r.right - r.left, r.bottom - r.top
            if w >= 320 and h >= 240:
                best.append({"left": r.left, "top": r.top, "width": w, "height": h})
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return max(best, key=lambda b: b["width"] * b["height"]) if best else None


HANDLE_IN_TEXT = re.compile(r"(?<![A-Za-z0-9_-])([A-Za-z0-9][A-Za-z0-9_-]{2,59})(?![A-Za-z0-9_-])")
BY_NAME = re.compile(r"\b(?:killed|downed|incapacitated|executed|shot|eliminated)\s+by\s+([A-Za-z0-9_-]{3,60})", re.I)


def available() -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "screen reading isn't available on Linux yet"
    if mss is None:
        return False, "screen capture library (mss) missing"
    if OcrEngine is None:
        return False, "Windows OCR (winrt) missing"
    return True, "ready"


def _downscale_half(raw: bytes, w: int, h: int) -> tuple[bytes, int, int]:
    """Halve a BGRA image (nearest neighbour) with pure slicing - fast enough for a 4K frame."""
    nw, nh = w // 2, h // 2
    out = bytearray(nw * nh * 4)
    stride = w * 4
    for y in range(nh):
        row = raw[(2 * y) * stride:(2 * y) * stride + nw * 8]
        o = y * nw * 4
        seg = memoryview(out)[o:o + nw * 4]
        seg[0::4] = row[0::8]
        seg[1::4] = row[1::8]
        seg[2::4] = row[2::8]
        seg[3::4] = row[3::8]
    return bytes(out), nw, nh


class OcrReader:
    def __init__(self):
        self.engine = OcrEngine.try_create_from_user_profile_languages() if OcrEngine else None
        self.max_dim = OcrEngine.max_image_dimension if OcrEngine else 0

    def read_bgra(self, raw: bytes, w: int, h: int) -> str:
        return "\n".join(t for t, *_ in self.lines_bgra(raw, w, h))

    def lines_bgra(self, raw: bytes, w: int, h: int) -> list[tuple[str, int, int, int, int]]:
        """OCR lines with their boxes in the given image's pixels: [(text, x, y, width, height)]."""
        if not self.engine:
            return []
        scale = 1
        while max(w, h) > self.max_dim:
            raw, w, h = _downscale_half(raw, w, h)
            scale *= 2
        writer = DataWriter()
        writer.write_bytes(raw)
        bmp = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, w, h)

        async def go():
            return await self.engine.recognize_async(bmp)

        out = []
        for line in asyncio.run(go()).lines:
            rects = [wd.bounding_rect for wd in line.words]
            if not rects:
                continue
            x0, y0 = min(r.x for r in rects), min(r.y for r in rects)
            x1, y1 = max(r.x + r.width for r in rects), max(r.y + r.height for r in rects)
            out.append((line.text, int(x0 * scale), int(y0 * scale), int((x1 - x0) * scale), int((y1 - y0) * scale)))
        return out


NAME_SEP = r"\s?[_—–\-~]\s?"     # OCR at low resolutions reads the underscore as a dash (or a dash with spaces)
# Two to four words: most names are two ("helpful_restriction"), some are three ("big_red_balloon").
CONNECTING_RE = re.compile(rf"Connecting\s+to\s+([A-Za-z]{{2,30}}(?:{NAME_SEP}[A-Za-z]{{2,30}}){{1,3}})")


def parse_server_name(text: str) -> str | None:
    """'Connecting to helpful_restriction.' -> 'helpful_restriction'; three-word names too
    ('Connecting to big_red_balloon.'). Any separator OCR produced is turned back into '_'."""
    m = CONNECTING_RE.search(text or "")
    return "_".join(re.split(NAME_SEP, m.group(1))).lower() if m else None


class ServerNameReader(threading.Thread):
    """Reads the server's friendly name from the 'GAME SERVER QUEUE - Connecting to <name>.' dialog.

    The game never logs that name. The dialog only exists between going back to the main menu
    ('Requesting game mode Frontend_Main') and the '<Join PU> shard[...]' line, so the screen is only
    read during that window: about two small reads a second of the middle of the game window
    (~10-20 ms each), nothing while you are in the universe. When the join line arrives, the most
    recent name read is handed to on_name(shard, name); if none was read, on_name(shard, None)
    after a short grace period (the dialog can be very brief when there is no queue)."""

    INTERVAL = 0.5      # s between reads while at the menu
    FRESH = 180.0       # s - a name read this long before the join still counts
    GRACE = 15.0        # s - keep reading this long after the join if nothing was read yet

    def __init__(self, stop: threading.Event, enabled, on_name):
        super().__init__(name="ServerNameReader", daemon=True)
        self.stop_event = stop
        self.enabled = enabled            # callable -> bool
        self.on_name = on_name            # (shard, name | None)
        self.lock = threading.Lock()
        self.at_menu = False
        self.last: tuple[str, float] | None = None   # (name, time read)
        self.pending: tuple[str, float] | None = None  # (shard, time joined) waiting for a name
        self.reads = 0
        ok, why = available()
        self._ok = ok
        self.status = why if not ok else "idle"

    # called from the log thread ------------------------------------------------------------
    def menu(self, active: bool):
        with self.lock:
            if active and not self.at_menu:
                self.last = None          # a name from an earlier connection must not carry over
            self.at_menu = active

    def joined(self, shard: str):
        """A <Join PU> line arrived (live, not replay) for a server without a known name."""
        with self.lock:
            self.at_menu = False
            if not self._ok or not self.enabled():
                hand = (shard, None)
            elif self.last and time.time() - self.last[1] <= self.FRESH:
                hand = (shard, self.last[0])
            else:
                self.pending, hand = (shard, time.time()), None
            self.last = None
        if hand:
            self.on_name(*hand)

    # reader thread ---------------------------------------------------------------------------
    def _active(self) -> bool:
        with self.lock:
            return (self.at_menu or self.pending is not None) and self.enabled()

    def run(self):
        if not self._ok:
            return
        try:
            reader = OcrReader()
        except Exception as e:  # pragma: no cover
            self.status = f"OCR unavailable: {e}"
            return
        if not reader.engine:
            self.status = "no OCR language installed in Windows"
            return
        sct = None
        while not self.stop_event.wait(self.INTERVAL):
            self._expire_pending()
            if not self._active():
                self.status = "idle"
                continue
            win = find_game_window()
            if not win:
                continue
            self.status = "watching the menu"
            try:
                if sct is None:
                    sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
                w, h = win["width"], win["height"]
                region = {"left": win["left"] + int(w * .30), "top": win["top"] + int(h * .30),
                          "width": int(w * .40), "height": int(h * .40)}
                img = sct.grab(region)
                name = parse_server_name(reader.read_bgra(bytes(img.bgra), img.width, img.height))
                self.reads += 1
            except Exception:
                log.exception("server name read failed")
                sct = None
                continue
            if name:
                self._got(name)

    def _got(self, name: str):
        with self.lock:
            if self.last is None or self.last[0] != name:
                log.info("server name on screen: %s", name)
            self.last = (name, time.time())
            hand = (self.pending[0], name) if self.pending else None
            if hand:
                self.pending, self.last = None, None
        if hand:
            self.on_name(*hand)

    def _expire_pending(self):
        with self.lock:
            hand = None
            if self.pending and time.time() - self.pending[1] > self.GRACE:
                hand, self.pending = (self.pending[0], None), None
        if hand:
            self.on_name(*hand)


class ScreenWatcher(threading.Thread):
    """Takes screenshots on request (downed / injured / died), OCRs them, reports back."""

    def __init__(self, out_dir: Path, stop: threading.Event, enabled, monitor, known_names, on_result,
                 mode=lambda: "game"):
        super().__init__(name="ScreenWatcher", daemon=True)
        self.out_dir = out_dir
        self.stop_event = stop
        self.enabled = enabled            # callable -> bool
        self.monitor = monitor            # callable -> int (1 = primary), used when mode is "monitor" or no game window
        self.mode = mode                  # callable -> "game" (find the Star Citizen window) | "monitor"
        self.known_names = known_names    # callable -> set[str]
        self.on_result = on_result        # (record_id, result_dict)
        self.q: queue.Queue = queue.Queue(maxsize=20)
        ok, why = available()
        self.status = why
        self.reader = None
        self._ok = ok

    def request(self, record_id: str, kind: str, shots=(0.0, 2.5)):
        if not self._ok or not self.enabled():
            return
        try:
            self.q.put_nowait((record_id, kind, shots, time.time()))
        except queue.Full:
            pass

    def run(self):
        if not self._ok:
            return
        try:
            self.reader = OcrReader()
            self.status = "ready" if self.reader.engine else "no OCR language installed in Windows"
        except Exception as e:  # pragma: no cover
            self.status = f"OCR unavailable: {e}"
            return
        while not self.stop_event.is_set():
            try:
                rec_id, kind, shots, t0 = self.q.get(timeout=1)
            except queue.Empty:
                continue
            try:
                self.on_result(rec_id, self._capture(rec_id, kind, shots, t0))
            except Exception as e:
                log.exception("screen capture failed")
                self.on_result(rec_id, {"error": str(e)})

    def _capture(self, rec_id, kind, shots, t0) -> dict:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        texts, files = [], []
        area = "?"
        with (mss.MSS() if hasattr(mss, "MSS") else mss.mss()) as sct:
            mons = sct.monitors
            idx = self.monitor() if 0 < self.monitor() < len(mons) else 1
            for n, delay in enumerate(shots):
                wait = t0 + delay - time.time()
                if wait > 0 and self.stop_event.wait(wait):
                    break
                region = find_game_window() if self.mode() == "game" else None
                if region:
                    area = f"Star Citizen window {region['width']}x{region['height']}"
                else:
                    region = mons[idx]
                    area = f"monitor {idx} ({region['width']}x{region['height']})" + \
                           (" - game window not found" if self.mode() == "game" else "")
                img = sct.grab(region)
                fname = f"{time.strftime('%H-%M-%S')}_{kind}_{rec_id}_{n + 1}.png"
                mss.tools.to_png(img.rgb, img.size, output=str(self.out_dir / fname))
                files.append(fname)
                texts.append(self.reader.read_bgra(bytes(img.bgra), img.width, img.height))
        text = "\n".join(t for t in texts if t).strip()
        return {"text": text[:4000], "files": files, "names": self.match_names(text), "area": area}

    def match_names(self, text: str) -> list[dict]:
        """Player names found in the OCR text: phrases like 'killed by X' plus any known player handle."""
        found: dict[str, str] = {}
        for m in BY_NAME.finditer(text):
            found.setdefault(m.group(1), "named on screen")
        known = {n.lower(): n for n in self.known_names()}
        for m in HANDLE_IN_TEXT.finditer(text):
            k = m.group(1).lower()
            if k in known:
                found.setdefault(known[k], "known player on screen")
        return [{"name": n, "why": why} for n, why in found.items()]
