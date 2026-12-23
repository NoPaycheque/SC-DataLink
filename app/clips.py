# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Game clips through OBS's replay buffer (docs/clips.md).

OBS keeps the last N seconds in memory (its "replay buffer"); saving writes them to a file. SC DataLink drives that
over OBS WebSocket (built into OBS 28+, protocol v5):
  * turns the replay buffer on/off and sets its length and quality (OBS "Simple" output mode; in "Advanced" mode
    quality stays as set in OBS);
  * saves a clip on the hotkey (default Alt+F10, Windows), the dashboard button, or automatically ~12 s after you
    die, lose a ship or destroy one - so the clip holds the lead-up and the aftermath. Events close together become
    one clip;
  * renames each clip after what happened: "2026-12-12 13-05-41 Killed by SomePirate.mp4".
The WebSocket port and password are read from OBS's own settings (plugin_config/obs-websocket/config.json), so
nothing has to be typed in; only "Enable WebSocket server" must be ticked in OBS (Tools -> WebSocket Server Settings).
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import queue
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from .osinfo import IS_WINDOWS

try:
    import websocket  # websocket-client (already used for group sharing)
except ImportError:  # pragma: no cover
    websocket = None

log = logging.getLogger("scdatalink.clips")

QUALITIES = {"Stream": "Same as stream", "Small": "High (smaller files)", "HQ": "Very high (big files)",
             "Lossless": "Lossless (huge files)"}
EVENT_OUTPUTS = 1 << 6      # obs-websocket EventSubscription.Outputs (ReplayBufferSaved, ReplayBufferStateChanged)
MAX_DEFER = 40.0            # s - a fight keeps pushing the auto-save back, but never this far past its first event
TELEMETRY_DEATH_COVERS = 900.0   # s - a death the telemetry reported covers the log's on-foot death line (at respawn)


# ------------------------------------------------------------------ starting OBS
OBS_EXE = "obs64.exe"


def _reg_values() -> list[Path]:
    """Folders the registry knows OBS under: its own key (written by the installer and by Steam) and the
    'OBS Studio' uninstall entries (InstallLocation, DisplayIcon, UninstallString)."""
    out: list[Path] = []
    try:
        import winreg
    except ImportError:
        return out
    roots = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\OBS Studio"), (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\OBS Studio"),
             (winreg.HKEY_CURRENT_USER, r"SOFTWARE\OBS Studio")]
    for hive, key in roots:
        try:
            with winreg.OpenKey(hive, key) as k:
                out.append(Path(winreg.QueryValue(k, None)))
        except OSError:
            pass
    for hive, base in [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                       (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                       (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]:
        try:
            with winreg.OpenKey(hive, base) as k:
                names = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
        except OSError:
            continue
        for n in names:
            try:
                with winreg.OpenKey(hive, base + "\\" + n) as k:
                    if not str(winreg.QueryValueEx(k, "DisplayName")[0]).startswith("OBS Studio"):
                        continue
                    for v in ("InstallLocation", "DisplayIcon", "UninstallString"):
                        try:
                            val = str(winreg.QueryValueEx(k, v)[0]).split(",")[0].strip().strip('"')
                        except OSError:
                            continue
                        if val and "steam.exe" not in val.lower():
                            out.append(Path(val))
            except OSError:
                pass
    return out


def _steam_libraries() -> list[Path]:
    """Every Steam library folder (libraryfolders.vdf), for the Steam copy of OBS."""
    libs: list[Path] = []
    steam = None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = Path(winreg.QueryValueEx(k, "SteamPath")[0])
    except (ImportError, OSError):
        pass
    for root in filter(None, [steam, Path(os.environ.get("ProgramFiles(x86)", "")) / "Steam"]):
        libs.append(root)
        try:
            txt = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
            libs += [Path(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', txt)]
        except OSError:
            pass
    return libs


def _obs_exe_in(p: Path) -> Path | None:
    """obs64.exe for a folder / file the registry gave (the install folder, the exe, an uninstaller...)."""
    for d in [p] + list(p.parents)[:3]:
        if d.name.lower() == OBS_EXE and d.is_file():
            return d
        exe = d / "bin" / "64bit" / OBS_EXE
        if exe.is_file():
            return exe
    return None


def find_obs_installs() -> list[dict]:
    """Every OBS Studio on this PC: [{path, steam, version}], the regular install (obsproject.com / winget) first,
    Steam copies last - most people use the regular one. Windows only."""
    if not IS_WINDOWS:
        return []
    cands: list[Path] = []
    for env in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if os.environ.get(env):
            cands.append(Path(os.environ[env]) / "obs-studio")
            cands.append(Path(os.environ[env]) / "Programs" / "obs-studio")
    cands += _reg_values()
    cands += [lib / "steamapps" / "common" / "OBS Studio" for lib in _steam_libraries()]
    seen, out = set(), []
    for c in cands:
        try:
            exe = _obs_exe_in(c)
        except OSError:
            exe = None
        if not exe:
            continue
        key = str(exe.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({"path": str(exe), "steam": "steamapps" in key, "version": _file_version(exe)})
    out.sort(key=lambda i: i["steam"])
    return out


def _file_version(exe: Path) -> str | None:
    try:
        import ctypes
        from ctypes import wintypes
        size = ctypes.windll.version.GetFileVersionInfoSizeW(str(exe), None)
        buf = ctypes.create_string_buffer(size)
        ctypes.windll.version.GetFileVersionInfoW(str(exe), 0, size, buf)
        ptr, n = ctypes.c_void_p(), wintypes.UINT()
        ctypes.windll.version.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(n))
        ms, ls = ctypes.cast(ptr, ctypes.POINTER(wintypes.DWORD * 4)).contents[2:4]
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}"
    except Exception:
        return None


def pick_obs(chosen: str | None = None) -> Path | None:
    """The OBS to start: the one picked in the Clips settings if it still exists, else the first found."""
    installs = find_obs_installs()
    if chosen and any(i["path"].lower() == chosen.lower() for i in installs):
        return Path(chosen)
    return Path(installs[0]["path"]) if installs else None


_obs_proc = {"t": 0.0, "running": False, "installs": []}


def obs_running(max_age: float = 5.0) -> bool:
    """Is OBS running? Cached for a few seconds (with the install scan): the dashboard asks on every refresh."""
    if time.time() - _obs_proc["t"] > max_age:
        try:
            import psutil
            _obs_proc["running"] = any((p.info.get("name") or "").lower() == OBS_EXE
                                       for p in psutil.process_iter(["name"]))
        except Exception:
            _obs_proc["running"] = False
        if time.time() - _obs_proc.get("scanned", 0) > 60:
            _obs_proc["installs"], _obs_proc["scanned"] = find_obs_installs(), time.time()
        _obs_proc["t"] = time.time()
    return _obs_proc["running"]


def launch_obs(chosen: str | None = None) -> dict:
    """Start OBS minimised to the tray. It must start in its own bin folder (it looks for its locale files
    relative to the working folder and refuses to start otherwise). --disable-shutdown-check skips the "OBS didn't
    shut down properly, start in safe mode?" question, which would otherwise sit there invisibly in the tray.
    SC DataLink doesn't close OBS when it closes: OBS's game capture hooks into the game too, and closing things
    that hook the game while it runs has crashed it before (RivaTuner)."""
    if obs_running(max_age=0):
        return {"ok": True, "already": True}
    exe = pick_obs(chosen)
    if not exe:
        return {"ok": False, "error": "OBS Studio isn't installed - get it free from obsproject.com"}
    import subprocess
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen([str(exe), "--minimize-to-tray", "--disable-shutdown-check"], cwd=str(exe.parent),
                         creationflags=flags, close_fds=True)
    except OSError as e:
        return {"ok": False, "error": f"couldn't start OBS: {e}"}
    log.info("started OBS: %s", exe)
    _obs_proc["t"] = 0.0
    return {"ok": True, "path": str(exe)}


# ------------------------------------------------------------------ OBS's own settings
def obs_config_path() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home()) if IS_WINDOWS else \
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "obs-studio" / "plugin_config" / "obs-websocket" / "config.json"


_obs_cache: tuple[float, dict] = (0.0, {})


def obs_settings(max_age: float = 5.0) -> dict:
    """{'enabled', 'port', 'password'} from OBS's WebSocket settings; {} if OBS never ran here. Cached briefly
    (the dashboard asks for the status a few times a second)."""
    global _obs_cache
    if time.time() - _obs_cache[0] < max_age:
        return _obs_cache[1]
    _obs_cache = (time.time(), _read_obs_settings())
    return _obs_cache[1]


def _read_obs_settings() -> dict:
    try:
        c = json.loads(obs_config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    port = 4455
    try:
        port = int(c.get("server_port") or 4455)
    except (TypeError, ValueError):
        pass                                      # a hand-edited OBS config: keep the default port
    return {"enabled": bool(c.get("server_enabled")), "port": port,
            "password": c.get("server_password") or "" if c.get("auth_required", True) else ""}


def auth_string(password: str, salt: str, challenge: str) -> str:
    """obs-websocket v5: base64(sha256(base64(sha256(password + salt)) + challenge))."""
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


VIDEO_EXT = {".mp4", ".mkv", ".mov", ".flv", ".ts", ".m4v", ".webm"}
PLAYABLE_EXT = {".mp4", ".mov", ".m4v", ".webm"}      # what a browser's video player can play (not .mkv / .flv / .ts)
CLIP_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2})-(\d{2})-(\d{2}) (.+)$")


def obs_basic_ini():
    """OBS's settings for the current profile (user.ini on OBS 31+, global.ini before -> basic/profiles/<profile>/
    basic.ini) as a ConfigParser, or None."""
    import configparser
    base = Path(os.environ.get("APPDATA") or Path.home()) / "obs-studio" if IS_WINDOWS else         Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "obs-studio"

    def ini(path: Path):
        c = configparser.ConfigParser(strict=False, interpolation=None)
        c.optionxform = str
        try:
            c.read_string(path.read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, configparser.Error):
            return None
        return c
    profile = None
    for name in ("user.ini", "global.ini"):
        c = ini(base / name)
        if c and c.has_section("Basic"):
            profile = c["Basic"].get("ProfileDir") or c["Basic"].get("Profile")
            if profile:
                break
    return ini(base / "basic" / "profiles" / (profile or "Untitled") / "basic.ini")


def obs_record_dir() -> str | None:
    """OBS's recording folder from its own config, for when OBS hasn't been connected yet: Simple: [SimpleOutput]
    FilePath, Advanced: [AdvOut] RecFilePath (written with doubled backslashes)."""
    c = obs_basic_ini()
    if not c:
        return None
    advanced = c.get("Output", "Mode", fallback="Simple").lower() == "advanced"
    path = c.get("AdvOut", "RecFilePath", fallback=None) if advanced else c.get("SimpleOutput", "FilePath", fallback=None)
    path = (path or "").replace("\\\\", "\\").strip()
    return path if path and os.path.isdir(path) else None


def list_videos(folder: str | Path | None, limit: int = 60) -> list[dict]:
    """The newest videos in the recording folder: [{name, title, size, mtime, playable}]. Our clips are named
    "2026-12-12 13-05-41 Killed by X.mp4" - the title is the part after the time."""
    if not folder:
        return []
    try:
        files = [e for e in os.scandir(folder) if e.is_file() and Path(e.name).suffix.lower() in VIDEO_EXT]
    except OSError:
        return []
    files.sort(key=lambda e: e.stat().st_mtime, reverse=True)
    out = []
    for e in files[:limit]:
        st, stem = e.stat(), Path(e.name).stem
        m = CLIP_NAME_RE.match(stem)
        out.append({"name": e.name, "title": m.group(5) if m else stem, "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                    "playable": Path(e.name).suffix.lower() in PLAYABLE_EXT})
    return out


def video_path(folder: str | Path | None, name: str) -> Path | None:
    """A video in the recording folder by its plain file name - nothing outside it (no paths, no ..)."""
    bad = not name or name != Path(name).name or name.startswith(".") or Path(name).suffix.lower() not in VIDEO_EXT
    if not folder or bad:
        return None
    p = Path(folder) / name
    return p if p.is_file() else None


def clip_name(reason: str, when: datetime, ext: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", reason).strip()[:90] or "Clip"
    return f"{when:%Y-%m-%d %H-%M-%S} {safe}{ext}"


class ObsError(Exception):
    pass


class ObsConnection:
    """One WebSocket connection to OBS. Not thread-safe: only the Clips thread uses it."""

    def __init__(self, port: int, password: str, on_event):
        self.port, self.password, self.on_event = port, password, on_event
        self.ws = None

    def connect(self):
        ws = websocket.create_connection(f"ws://127.0.0.1:{self.port}", timeout=3,
                                         subprotocols=["obswebsocket.json"])
        hello = json.loads(ws.recv())
        if hello.get("op") != 0:
            raise ObsError("OBS didn't say hello")
        ident = {"rpcVersion": 1, "eventSubscriptions": EVENT_OUTPUTS}
        a = (hello.get("d") or {}).get("authentication")
        if a:
            if not self.password:
                raise ObsError("OBS asks for a password, but none was found in its settings")
            ident["authentication"] = auth_string(self.password, a["salt"], a["challenge"])
        ws.send(json.dumps({"op": 1, "d": ident}))
        msg = json.loads(ws.recv())          # op 2 Identified; a wrong password closes the connection instead
        if msg.get("op") != 2:
            raise ObsError("OBS refused the connection (wrong password?)")
        self.ws = ws

    def close(self):
        if self.ws:
            try:
                self.ws.close()
            except Exception:
                pass
        self.ws = None

    def request(self, rtype: str, data: dict | None = None, timeout: float = 5.0) -> dict:
        rid = uuid.uuid4().hex
        self.ws.send(json.dumps({"op": 6, "d": {"requestType": rtype, "requestId": rid, "requestData": data or {}}}))
        end = time.time() + timeout
        while time.time() < end:
            msg = self._recv(max(0.1, end - time.time()))
            if not msg:
                continue
            if msg.get("op") == 7 and msg["d"].get("requestId") == rid:
                st = msg["d"].get("requestStatus") or {}
                if not st.get("result"):
                    raise ObsError(f"{rtype}: {st.get('comment') or st.get('code')}")
                return msg["d"].get("responseData") or {}
        raise ObsError(f"{rtype}: no answer from OBS")

    def poll(self, wait: float):
        """Read events (if any) for up to `wait` seconds."""
        msg = self._recv(wait)
        while msg:
            msg = self._recv(0.01)

    def _recv(self, wait: float) -> dict | None:
        self.ws.settimeout(wait)
        try:
            msg = json.loads(self.ws.recv())
        except websocket.WebSocketTimeoutException:
            return None
        if msg.get("op") == 5:
            self.on_event(msg["d"].get("eventType"), msg["d"].get("eventData") or {})
            return {"op": 5}
        return msg


# ------------------------------------------------------------------ the clip manager
class Clips(threading.Thread):
    """Keeps OBS's replay buffer in the state the settings ask for, and saves / renames clips."""

    RETRY = 10.0    # s between connection attempts while OBS isn't reachable

    def __init__(self, settings, stop: threading.Event, on_change):
        super().__init__(name="Clips", daemon=True)
        self.settings, self.stop_event, self.on_change = settings, stop, on_change
        self.q: queue.Queue = queue.Queue()
        self.status = "off"
        self.connected = False
        self.buffer_on = False
        self.output_mode = None
        self.recent: list[dict] = []          # clips saved this run, newest first
        self._pending_names: list[str] = []   # reasons of saves we asked for, oldest first
        self._auto: dict | None = None        # {"due", "first", "reasons"} - a scheduled automatic save
        self._telemetry_death = 0.0           # when the game telemetry last reported your death (time.time())
        self._applied: tuple | None = None    # (seconds, quality) last written to OBS
        self._checked = 0.0                   # last time the replay buffer's state was checked
        self._lock = threading.Lock()
        self._cfg_dir: tuple[float, str | None] = (0.0, None)   # (when read, OBS's recording folder from its config)
        self.fight_active = False             # fights.FightWatcher: a fight is going on (its clip comes when it ends)
        self._fight_extra: list[str] = []     # kills / downs during that fight: in its clip's name, no clip of their own
        self.markers: list[dict] = []         # fight markers in the recording that's running now
        self.recent_markers: list[dict] = []  # the last ones, newest first (the Clips tab)

    # ----- called from other threads
    def save(self, reason: str = "Clip"):
        self.q.put(("save", reason))

    def auto(self, kind: str, reason: str):
        """A death / ship loss / kill from the log: save a little later so the aftermath is in the clip.
        "foot_death" saves at once: the game writes an on-foot death only when you respawn, so the death itself is
        already behind us and every second of waiting pushes it further out of the replay buffer."""
        key = {"death": "clip_on_death", "foot_death": "clip_on_death", "downed": "clip_on_death",
               "ship_lost": "clip_on_death", "kill": "clip_on_kill"}.get(kind)
        if key is None:
            log.debug("a clip was asked for an unknown event kind %r", kind)
            return
        if not self.settings.get("clips_on") or not self.settings.get(key):
            return
        if self.fight_active and kind in ("kill", "downed"):
            with self._lock:                  # the fight clip holds it: named in it, no clip of its own
                if reason not in self._fight_extra:
                    self._fight_extra.append(reason)
            return
        if kind == "foot_death" and time.time() - self._telemetry_death < TELEMETRY_DEATH_COVERS:
            return     # the telemetry reported this death when it happened, and that clip holds the fight
        delay = 0.0 if kind == "foot_death" else max(5.0, min(30.0, float(self.settings.get("clip_delay") or 12)))
        now = time.time()
        with self._lock:
            if self._auto is None:
                self._auto = {"first": now, "due": now + delay, "reasons": [reason]}
            else:   # same fight: one clip, saved after the last event (within what the buffer still holds)
                self._auto["due"] = now if delay == 0 else min(now + delay, self._auto["first"] + MAX_DEFER)
                if reason not in self._auto["reasons"]:
                    self._auto["reasons"].append(reason)

    def fight_save(self, reason: str):
        """fights.FightWatcher: a fight is over (or ran past the buffer). Saved now, joined with a clip that's
        already waiting (a kill a moment before), and named after what happened in it."""
        if not self.settings.get("clips_on"):
            return
        now = time.time()
        with self._lock:
            extra, self._fight_extra = self._fight_extra, []
            reasons = [reason] + [r for r in extra if r != reason]
            if self._auto is None:
                self._auto = {"first": now, "due": now, "reasons": reasons}
            else:
                self._auto["reasons"] += [r for r in reasons if r not in self._auto["reasons"]]

    def set_fight(self, active: bool):
        self.fight_active = active
        if not active:
            with self._lock:
                if self._fight_extra:         # ended without a clip (you died): the death clip names them
                    reasons, self._fight_extra = self._fight_extra, []
                    if self._auto is not None:
                        self._auto["reasons"] += [r for r in reasons if r not in self._auto["reasons"]]

    def mark(self, label: str):
        """A fight started: put a chapter marker in OBS's recording if one is running (fight_markers)."""
        if self.settings.get("clips_on") and self.settings.get("fight_markers"):
            self.q.put(("mark", label))

    def telemetry_death(self):
        """The game's telemetry (5.0+) says you died, right now - on foot too, which the log only writes at respawn.
        Saved like a ship death (with the aftermath delay); the log's later on-foot death line then adds no clip."""
        self._telemetry_death = time.time()
        self.auto("death", "Died")

    def _remember_dir(self, folder: str):
        """Keep OBS's recording folder in the settings, for the clip browser while OBS is closed."""
        try:
            self.settings.update({"clip_dir": folder})
        except Exception:     # never let this get in the way of saving a clip
            log.exception("remembering the clips folder")

    def folder(self) -> str | None:
        """Where clips are: what OBS said when connected, else OBS's own config, else the last clip's folder."""
        if self.settings.get("clip_dir"):
            return self.settings.get("clip_dir")
        if time.time() - self._cfg_dir[0] > 60:      # read OBS's config at most once a minute
            self._cfg_dir = (time.time(), obs_record_dir())
        cfg = self._cfg_dir[1]
        if cfg:
            return cfg
        return str(Path(self.recent[0]["path"]).parent) if self.recent and self.recent[0].get("path") else None

    def info(self) -> dict:
        o = obs_settings()
        return {"status": self.status, "connected": self.connected, "buffer_on": self.buffer_on,
                "output_mode": self.output_mode, "obs_found": bool(o), "obs_server_enabled": o.get("enabled", False),
                "recent": self.recent[:20], "auto_pending": bool(self._auto), "folder": self.folder(),
                "markers": self.recent_markers[:20], "fight": self.fight_active,
                "obs_running": obs_running(), "obs_installs": _obs_proc["installs"] if IS_WINDOWS else None,
                "hotkey_supported": IS_WINDOWS}

    # ----- the thread
    def run(self):
        if websocket is None:
            self.status = "websocket-client missing"
            return
        conn, next_try = None, 0.0
        while not self.stop_event.is_set():
            want = bool(self.settings.get("clips_on"))
            if not want:
                if conn:
                    self._stop_buffer(conn)
                    conn.close()
                    conn = None
                self._set(False, False, "off")
                self._drain_queue(note="clips are off")
                self.stop_event.wait(1.0)
                continue
            if conn is None:
                if time.time() < next_try:
                    self._drain_queue(note=self.status)
                    self.stop_event.wait(0.5)
                    continue
                conn = self._connect()
                if conn is None:
                    next_try = time.time() + self.RETRY
                    continue
            try:
                self._ensure_buffer(conn)
                self._handle_queue(conn)
                self._handle_auto(conn)
                conn.poll(0.5)
            except Exception as e:   # OBS closed, connection lost, request refused
                log.info("OBS: %s", e)
                conn.close()
                conn = None
                self._set(False, False, f"lost OBS: {e}")
                next_try = time.time() + 3
        if conn:
            conn.close()

    def _connect(self) -> ObsConnection | None:
        o = obs_settings()
        if not o:
            self._set(False, False, "OBS not found - install OBS Studio (free) and start it")
            return None
        conn = ObsConnection(o["port"], o["password"], self._on_event)
        try:
            conn.connect()
        except (OSError, ObsError, websocket.WebSocketException) as e:
            hint = "" if o["enabled"] else " - in OBS: Tools -> WebSocket Server Settings -> Enable WebSocket server"
            msg = "OBS isn't running" if isinstance(e, ConnectionRefusedError) else str(e)
            self._set(False, False, f"{msg}{hint}")
            return None
        self._applied, self._checked = None, 0.0
        self._set(True, False, "connected to OBS")
        try:      # where OBS saves recordings (and so our clips) - kept for when OBS is closed
            folder = conn.request("GetRecordDirectory").get("recordDirectory")
            if folder and folder != self.settings.get("clip_dir"):
                self._remember_dir(folder)
        except Exception as e:  # older obs-websocket: fall back to the folder of the last saved clip
            log.info("OBS record directory: %s", e)
        return conn

    def _ensure_buffer(self, conn: ObsConnection):
        seconds = max(10, min(600, int(self.settings.get("clip_seconds") or 60)))
        quality = self.settings.get("clip_quality") or "Small"
        if self._applied == (seconds, quality) and time.time() - self._checked < 5.0:
            return      # checked recently; OBS tells us about changes (ReplayBufferStateChanged) anyway
        self._checked = time.time()
        if self._applied != (seconds, quality):
            mode = conn.request("GetProfileParameter", {"parameterCategory": "Output", "parameterName": "Mode"})
            self.output_mode = (mode.get("parameterValue") or "Simple")
            cat = "SimpleOutput" if self.output_mode == "Simple" else "AdvOut"
            active = conn.request("GetReplayBufferStatus").get("outputActive") if self._replay_available(conn) else False
            if active:
                conn.request("StopReplayBuffer")      # new length / quality only apply on a fresh start
                time.sleep(1.0)
            for name, value in (("RecRB", "true"), ("RecRBTime", str(seconds))):
                conn.request("SetProfileParameter", {"parameterCategory": cat, "parameterName": name,
                                                     "parameterValue": value})
            if cat == "SimpleOutput" and quality in QUALITIES:
                conn.request("SetProfileParameter", {"parameterCategory": cat, "parameterName": "RecQuality",
                                                     "parameterValue": quality})
            self._applied = (seconds, quality)
        if not conn.request("GetReplayBufferStatus").get("outputActive"):
            conn.request("StartReplayBuffer")
            time.sleep(0.5)
        on = bool(conn.request("GetReplayBufferStatus").get("outputActive"))
        note = "" if self.output_mode == "Simple" else " (OBS is in Advanced output mode: quality is set in OBS)"
        self._set(True, on, (f"recording the last {seconds} s{note}" if on else "OBS didn't start its replay buffer"))

    @staticmethod
    def _replay_available(conn: ObsConnection) -> bool:
        try:
            conn.request("GetReplayBufferStatus")
            return True
        except ObsError:
            return False      # "replay buffer not enabled" until RecRB is set

    def _stop_buffer(self, conn: ObsConnection):
        try:
            if conn.request("GetReplayBufferStatus").get("outputActive"):
                conn.request("StopReplayBuffer")
        except Exception:
            pass

    def _handle_queue(self, conn: ObsConnection):
        while True:
            try:
                kind, reason = self.q.get_nowait()
            except queue.Empty:
                return
            if kind == "save":
                self._save(conn, reason)
            elif kind == "mark":
                self._mark(conn, reason)

    def _drain_queue(self, note: str):
        while True:
            try:
                self.q.get_nowait()
            except queue.Empty:
                return
            log.info("clip not saved: %s", note)

    def _handle_auto(self, conn: ObsConnection):
        with self._lock:
            a = self._auto
            if not a or time.time() < a["due"]:
                return
            self._auto = None
        self._save(conn, " + ".join(a["reasons"]))

    def _save(self, conn: ObsConnection, reason: str):
        if not self.buffer_on:
            return
        # One name per save we asked for, matched to OBS's ReplayBufferSaved events in order. The cap keeps
        # this bounded if events never arrive (a save that fails); names can still shift when OBS saves on
        # its own (its hotkey) in between - the clip is saved either way, just named generically.
        self._pending_names = self._pending_names[-9:]
        self._pending_names.append(reason)
        conn.request("SaveReplayBuffer")

    def _mark(self, conn: ObsConnection, label: str):
        """Only while OBS records. CreateRecordChapter needs OBS 30.2+ and the Hybrid MP4 format; without it the
        marker is still kept with its time in the recording, and written next to the video when it stops."""
        st = conn.request("GetRecordStatus")
        if not st.get("outputActive"):
            return
        chapter = True
        try:
            conn.request("CreateRecordChapter", {"chapterName": label})
        except ObsError as e:
            chapter = False
            log.info("OBS chapter marker: %s", e)
        m = {"ts": datetime.now().isoformat(timespec="seconds"), "at": (st.get("outputTimecode") or "")[:8],
             "label": label, "chapter": chapter}
        self.markers.append(m)
        del self.markers[:-500]
        self.recent_markers.insert(0, m)
        del self.recent_markers[30:]
        self.on_change()

    def _write_markers(self, video: str):
        """The recording stopped: its fight markers go in a text file next to it (<video>.markers.txt)."""
        marks, self.markers = self.markers, []
        if not video or not marks:
            return
        try:
            lines = ["Fight markers from SC DataLink (time in the recording, then what happened)"]
            lines += [f"{m['at']}  {m['label']}" for m in marks]
            Path(video + ".markers.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError as e:
            log.info("writing the markers file: %s", e)

    def _on_event(self, etype: str, data: dict):
        if etype == "RecordStateChanged" and data.get("outputState") == "OBS_WEBSOCKET_OUTPUT_STOPPED":
            self._write_markers(data.get("outputPath") or "")
            return
        if etype == "ReplayBufferStateChanged":
            self.buffer_on = bool(data.get("outputActive"))
            self.on_change()
        elif etype == "ReplayBufferSaved":
            path = data.get("savedReplayPath") or ""
            reason = self._pending_names.pop(0) if self._pending_names else "Saved in OBS"
            final = path
            if path and reason != "Saved in OBS":
                p = Path(path)
                target = p.with_name(clip_name(reason, datetime.now(), p.suffix))
                for _ in range(10):      # OBS may still hold the file for a moment
                    try:
                        os.replace(p, target)
                        final = str(target)
                        break
                    except OSError:
                        time.sleep(0.3)
            self.recent.insert(0, {"ts": datetime.now().isoformat(timespec="seconds"), "reason": reason,
                                   "path": final, "name": Path(final).name if final else ""})
            del self.recent[50:]
            if final and not self.settings.get("clip_dir"):
                self._remember_dir(str(Path(final).parent))
            log.info("clip saved: %s", final)
            self.on_change()

    def _set(self, connected: bool, buffer_on: bool, status: str):
        changed = (connected, buffer_on, status) != (self.connected, self.buffer_on, self.status)
        self.connected, self.buffer_on, self.status = connected, buffer_on, status
        if changed:
            self.on_change()


# ------------------------------------------------------------------ global hotkey (Windows)
MODS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """'alt+f10' -> (MOD_ALT, VK_F10). Keys: F1-F24, A-Z, 0-9, plus alt / ctrl / shift / win."""
    parts = [p.strip().lower() for p in (text or "").split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    for p in parts[:-1]:
        if p not in MODS:
            return None
        mods |= MODS[p]
    key = parts[-1]
    if re.fullmatch(r"f([1-9]|1\d|2[0-4])", key):
        vk = 0x70 + int(key[1:]) - 1
    elif re.fullmatch(r"[a-z0-9]", key):
        vk = ord(key.upper())
    else:
        return None
    return mods, vk


MOD_KEYS = {0x1: (0x12,), 0x2: (0x11,), 0x4: (0x10,), 0x8: (0x5B, 0x5C)}   # alt, ctrl, shift, win -> virtual keys


def combo_down(mods: int, vk: int, is_down) -> bool:
    """True while the key and every modifier of the combo are held. is_down(vk) -> bool."""
    if not is_down(vk):
        return False
    return all(any(is_down(k) for k in keys) for bit, keys in MOD_KEYS.items() if mods & bit)


class Hotkey(threading.Thread):
    """The clip hotkey, checked by reading the keyboard state every 20 ms (GetAsyncKeyState).

    RegisterHotKey (and OBS's own hotkeys) don't fire inside Star Citizen: the game reads the keyboard through raw
    input, and it runs as administrator, so a normal-user program like OBS doesn't see keys while it's in front.
    Reading the key state works in any game (SC DataLink runs as administrator too), and the game still gets the
    keys. One save per press, and at most one every 2 s."""

    POLL = 0.02
    GAP = 2.0

    def __init__(self, text: str, on_press):
        super().__init__(name="ClipHotkey", daemon=True)
        self.text, self.on_press = text, on_press
        self._stop = threading.Event()
        self.ok = None
        self.presses = 0
        self.last_press: float | None = None

    def run(self):
        import ctypes
        parsed = parse_hotkey(self.text)
        if not parsed:
            self.ok = False
            log.warning("hotkey %r isn't valid", self.text)
            return
        self.ok = True
        mods, vk = parsed
        get = ctypes.windll.user32.GetAsyncKeyState
        is_down = lambda k: bool(get(k) & 0x8000)
        held = False
        while not self._stop.wait(self.POLL):
            down = combo_down(mods, vk, is_down)
            if down and not held and (self.last_press is None or time.time() - self.last_press >= self.GAP):
                self.presses += 1
                self.last_press = time.time()
                log.info("clip hotkey %s pressed", self.text)
                try:
                    self.on_press()
                except Exception:
                    log.exception("hotkey")
            held = down

    def stop(self):
        self._stop.set()
