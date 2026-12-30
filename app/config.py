"""Settings, data directories and bundled-resource paths."""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

from . import APP_SLUG, OLD_SLUGS
from .osinfo import data_root


DEFAULT_SETTINGS = {
    "port": 3970,
    "version": "LIVE",          # LIVE / PTU / EPTU / TECHPREVIEW / HOTFIX / CUSTOM
    "custom_paths": [],         # extra StarCitizen install folders
    "keep_sessions": 10,        # how many per-run session log folders to keep
    "alert_sound": True,
    "count_noncombat": False,   # scoreboard: also count Collision/SelfDestruct/etc.
    "theme": "dark",
    "screen_capture": True,     # screenshot + OCR when you're downed / injured / killed (saved in the session folder)
    "window_pos": None,         # [x, y] of the control window, restored on start (and after updates)
    "rtss_close_on_exit": True, # end RivaTuner when SC DataLink closes (untick if you use RTSS for other games)
    "exec_anchor": None,        # a moment the executive hangar doors opened (you clicked the timer), else the default
    "server_name_ocr": True,    # read the server name off the 'Connecting to <name>.' dialog (main menu only)
    "clip_dir": None,           # OBS's recording folder (asked from OBS on connect): the Clips tab's browser lists it
    "obs_path": "",             # which OBS to start ("" = the first found: the regular install before Steam's)
    "obs_autostart": False,     # start OBS (minimised to the tray) with SC DataLink while clips are on (Windows)
    "clips_on": False,          # keep OBS's replay buffer running for clips (clips.py; needs OBS with WebSocket on)
    "clip_seconds": 60,         # clip length = how much OBS keeps in its replay buffer
    "clip_quality": "Small",    # OBS Simple output: Stream / Small / HQ / Lossless (Advanced mode: set in OBS)
    "clip_hotkey": "alt+f10",   # system-wide hotkey that saves a clip (Windows)
    "clip_on_death": True,      # save a clip automatically when you die or lose a ship...
    "clip_on_kill": True,       # ...or destroy someone's ship
    "clip_delay": 12,           # s to wait after that event before saving (so the aftermath is in the clip)
    "browser": "",              # exe path of the browser that opens the dashboard; "" = Windows' default (browsers.py)
    "log_scope": "all",         # which old logs (LogBackups) feed the stats: all / 50 / 20 / 10 / 5 newest / patch / build
    "mining_ocr": True,         # read mining signatures, rock scans and cargo off the screen (mining.py)
    "mining_place": "auto",
    "mining_hq_quality": 700,   # a mined rock with an ore of this quality or better goes in the group's rock log
    "mining_tally_since": "",   # start of the group mining tally (UTC ISO); "" = the last 12 hours     # where you mine: "auto" = where your last quantum jump went, or a location slug
    "wallet_ocr": True,         # read your aUEC balance off the mobiGlas, and claim fees / landing prices (wallet.py)
    "update_code": "",          # (earlier versions: private update code; only read once to seed group_code)
    "group_code": None,         # shared-sightings group code ("" = no group; None = not set yet -> taken from update_code once)
    "party_share": True,        # share sightings with everyone in your group
    "crew": [],                 # (unused since group rooms; kept so old settings files load cleanly)
    "relay_url": "",            # empty = public Nostr relays (nostr_relays); a URL = your group's own relay (SC-DataLink-RelayServer)
    "nostr_relays": None,       # None = the built-in list (nostr.DEFAULT_RELAYS); otherwise your own list
    "fps_overlay": False,       # in-game FPS counter on/off (control window, or the dashboard's Performance tab)
    "perf_live": True,          # live CPU/RAM/FPS charts in the dashboard (off = nothing sampled to the page)
    "perf_log_fps": True,       # include FPS in those charts (off = FPS only in game, never sent to the page)
    "overlay_corner": "top-left",   # top-left / top-right / bottom-left / bottom-right / custom
    "overlay_x": 0.02,              # custom position, as a fraction of the game window
    "overlay_y": 0.02,
    "overlay_size": 16,             # FPS font size (points)
    "overlay_opacity": 1.0,         # the counter's text: 1.0 = solid (cheapest for the compositor); lower = see-through
    "overlay_bg_opacity": 1.0,      # the box behind it: 0 = no box
    "overlay_color": "#EFEFEF",     # FPS text colour (RivaTuner and window overlay)
    "overlay_mode": "auto",        # auto = RTSS (in-game, no added latency) when it runs, else window; rtss; window
    "overlay_server": True,         # a line with the server's FPS under your own (needs the game's telemetry)
    "overlay_always": False,        # keep the counter's window up while another window is active (alt-tab)
    "overlay_panel_open": False,    # control window: FPS overlay options expanded?
    "rtss_prompted": False,       # asked once whether to install RivaTuner
    "capture_mode": "game",     # "game" = find the Star Citizen window on any monitor; "monitor" = always capture_monitor
    "capture_monitor": 1,       # used for mode "monitor", or when the game window can't be found (1 = primary)
    "telemetry_on": True,       # follow Star Citizen's official telemetry (5.0+) while the game serves it (telemetry.py)
    "telemetry_passphrase": "", # the passphrase from the game's options. A secret: never sent to the dashboard or group
    "telemetry_port": 2942,     # the game's local services port (grpc.client.server.port)
    "tm_notices": True,         # pop-ups for contract / objective / CrimeStat / location / armistice changes (dashboard only)
    "tm_notice_sound": False,   # ...with a short chime
    "tm_voice": False,          # say pop-ups, fuel and ground warnings out loud (the browser's speech; dashboard only)
    "tm_voice_land": True,      # ...spoken landing callouts: height on the way down, check gear, sink rate (with tm_voice)
    "tm_voice_combat": True,    # ...spoken shield / hull / missile callouts (with tm_voice)
    "tm_voice_qt": True,        # ...spoken quantum ready / arriving / arrived (with tm_voice)
    "tm_land_view": True,       # the Ship tab leads with height / descent / gear below 150 m (dashboard only)
    "tm_gpws": True,            # ground warning (TERRAIN / PULL UP) from radar altitude and sink rate (dashboard only)
    "tm_record": False,         # flight recorder: keep the telemetry on disk for replays (recorder.py; this PC only;
                                # opt-in: CIG's terms say to process only what the player chose)
    "tm_record_keep_mb": 1000,  # ...the oldest recordings go above this size
    "ship_controls": False,     # Ship tab buttons send game actions when clicked (game_actions.py; also needs the game's switch)
    "ship_layouts": {},         # {layout: [action names]} for the Ship tab's controls; empty = the built-in layouts
    "fight_clips": False,       # save a clip of each fight, when it's over (fights.py; needs clips_on and telemetry)
    "fight_foot_dmg": 10,       # % of your health lost within 3 s that starts a fight
    "fight_ship_hull": 5,       # % hull lost within 3 s that starts a ship fight...
    "fight_ship_shields": 30,   # ...or % shields
    "fight_gunfire": True,      # your own gunfire starts a fight too (experimental: the game's rumble value)
    "fight_quiet_foot": 15,     # s without hits / heals / shots before an on-foot fight counts as over
    "fight_quiet_ship": 20,     # the same in a ship
    "fight_gap": 2,             # minutes between fight clips at least (0 = no limit)
    "fight_markers": True,      # mark the fight in OBS's recording, when one is running
    "planet_track": False,      # fill in the planet maps while you fly (planets.py; this PC only, opt-in like the recorder)
    "mem_watch": True,          # say so before the game runs out of memory (memwatch.py)
    "alerts": [],               # your own alerts: [{"id", "metric", "op", "value", "text", "sound", "on"}] (alerts.py)
    "callout_limits": {},       # your own limits for the built-in callouts; empty = the built-in ones (alerts.py)
    "streamer_mode": False,     # hide your name, group code, server names and money from pages and overlays (privacy.py)
    "ship_talk": False,         # your ship makes a remark now and then, from your own history (shipmind.py)
    "ship_talk_how": "normal",  # rare, normal, chatty
    "ship_talk_you": "Captain", # what it calls you
    "ship_voices": {},          # {ship class: {a, b, mix, pace, life, depth, fx, who, name}}; missing = by its maker
    "ship_voice_default": "",   # the studio voice of every ship without its own ("" = none; studio.py)
    "ship_voice_all": True,     # the built-in callouts use the ship's voice too, once it's been downloaded
    "voice_control": False,     # push-to-talk ship commands (voice.py; also needs ship_controls and the game's switch)
    "voice_key": "ctrl+space",  # the talk key
    "voice_phrases": {},        # {phrase: action name} on top of the built-in ones; "" switches a phrase off
    "hud_on": False,            # a text HUD over the game from the telemetry (overlay.py)
    "hud_items": ["ship", "flight", "quantum", "alerts", "timers"],
    "hud_corner": "top-right",
    "hud_size": 13,             # points
    "mqtt_on": False,           # publish the telemetry to an MQTT broker on this PC or home network (mqtt.py)
    "mqtt_host": "", "mqtt_port": 1883, "mqtt_user": "",
    "mqtt_password": "",        # a secret, like the passphrase
    "language": "en",           # the dashboard's language: en, or a file in app/static/lang
    "phone_access": False,      # the Ship tab on a paired phone / tablet over the home network (phone.py)
    "phone_devices": [],        # paired phones: {id, hash (of its key), name, added, seen}. Never sent to any page
}

# Secrets: Settings.public() blanks them for the dashboard and adds "<key>_set": True/False instead.
SECRET_SETTINGS = ("telemetry_passphrase", "mqtt_password")
# Not for any page at all (the Settings page lists phones through phone.PhoneAccess.status(), without the hashes).
HIDDEN_SETTINGS = ("phone_devices",)


def resource_path(*parts: str) -> Path:
    """Path to a bundled resource (works from source and from a PyInstaller exe)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base.joinpath(*parts)


def data_dir() -> Path:
    root = data_root()
    global _DATA_DIR
    if _DATA_DIR is not None and root == _DATA_DIR.parent:
        return _DATA_DIR                     # decided once per run: every part of the app uses the same folder
    _DATA_DIR = _pick_data_dir(root)
    return _DATA_DIR


_DATA_DIR: Path | None = None


def _pick_data_dir(root: Path) -> Path:
    d = root / APP_SLUG
    if not d.exists():
        for old in OLD_SLUGS:  # carry settings/contacts/blueprints/group over from an earlier app name
            if (root / old).is_dir():
                try:
                    (root / old).rename(d)
                except OSError:
                    # Something still holds a file in it (e.g. the previous version hasn't fully exited yet):
                    # keep using the old folder this time rather than starting empty; the move is retried next start.
                    return root / old
                break
    d.mkdir(parents=True, exist_ok=True)
    return d


def _atomic_write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class Settings:
    """settings.json, thread-safe. Only keys in DEFAULT_SETTINGS are kept (unknown keys are dropped on load
    and on update), so a new setting must be added there first. Writes are atomic and only on real changes."""

    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "settings.json"
        self._lock = threading.Lock()
        self.values = dict(DEFAULT_SETTINGS)
        try:
            # utf-8-sig: also accept files saved by editors/PowerShell with a byte-order mark
            loaded = json.loads(self.path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                self.values.update({k: v for k, v in loaded.items() if k in DEFAULT_SETTINGS})
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            # Unreadable file: keep a copy instead of silently overwriting the user's settings with defaults.
            try:
                bad = self.path.with_suffix(".unreadable.json")
                if not bad.exists():
                    os.replace(self.path, bad)
            except OSError:
                pass

    def get(self, key):
        return self.values.get(key, DEFAULT_SETTINGS.get(key))

    def public(self) -> dict:
        """The settings for the dashboard: secrets replaced by whether they're set."""
        out = dict(self.values)
        for k in SECRET_SETTINGS:
            out[k + "_set"] = bool(out.get(k))
            out[k] = ""
        for k in HIDDEN_SETTINGS:
            out.pop(k, None)
        return out

    def update(self, changes: dict) -> dict:
        with self._lock:
            real = {k: v for k, v in changes.items() if k in DEFAULT_SETTINGS and self.values.get(k) != v}
            if real:  # only touch the file when something actually changed
                self.values.update(real)
                _atomic_write_json(self.path, self.values)
            return dict(self.values)


class JsonFile:
    """Small persistent JSON dict (used for contacts)."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        try:
            self.data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(self.data, dict):
                self.data = {}
        except (OSError, ValueError):
            self.data = {}

    def save(self):
        with self._lock:
            _atomic_write_json(self.path, self.data)
