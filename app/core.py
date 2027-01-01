"""Companion: wires the tailer, parser, state, session logs, server and process monitor."""
from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
from collections import deque
from itertools import chain
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import APP_NAME, __version__, advisor, backup, browsers
from .shipmind import GAP_S, clean_name, clean_voice
from .osinfo import IS_WINDOWS, open_path
from .config import JsonFile, Settings, data_dir
from .game_paths import find_installs, pick_install
from .parsers import LineParser
from .parsers.common import parse_ts, ts_epoch
from .economy import summarize
from .procmon import ProcessMonitor
from .fps import FrameMonitor, end_trace_session
from .party import (AVAILABLE as PARTY_AVAILABLE, GroupNet, ShareQueue, make_invite, new_code, normalize_code,
                    parse_invite, valid_code)
from .rtss_setup import RtssManager
from .update import Updater, restart_into
from .screen import ScreenWatcher, ServerNameReader
from .wallet import WalletLedger, WalletReader
from .intel import IntelLedger, pretty_dest
from .intel import clean_record as clean_intel
from .mining import MiningData, MiningLedger, MiningReader, clean_record
from .usercfg import UserCfg
from .clips import Clips, Hotkey, find_obs_installs, launch_obs, list_videos, parse_hotkey, video_path
from .servers import LOG_SCOPES, ServerHistory
from .game_actions import NAME_RE, SHIP_LAYOUTS, GameActions
from .telemetry import DEFAULT_PORT as TELEMETRY_PORT, TelemetryClient
from .ai import AiPack, build_brief
from .alerts import CORNERS, HUD_ITEMS, clean_alerts, clean_limits, clean_opacity
from .features import FeatureMixin
from .privacy import scrubber
from .shipyard import ShipBuilds, ShipData, data_behind
from .fights import FightWatcher
from .recorder import FIGHT_KEYS, FlightRecorder
from .phone import PHONE_SETTINGS, PhoneAccess
from .server import Broadcaster, DashboardServer, PhoneServer, static_fingerprint
from .session_store import SessionStore
from .state import AppState
from .tailer import LogTailer

MINING_RESEND_S = 1800      # re-send our own mining records every 30 min (and when a member comes online)
log = logging.getLogger("datalink")


class Companion(FeatureMixin):
    """The whole app minus the Tk window: builds every component, owns the threads, and backs the HTTP API.

    Flow: LogTailer -> _on_lines -> LineParser.feed -> AppState.apply -> (dirty) -> _push_loop -> Broadcaster
    -> dashboard tabs. See docs/architecture.md. The ControlWindow (main thread) reads health() every second
    and picks up requests other threads leave here (overlay_request, quit_requested)."""

    def __init__(self, log_override: str | None = None):
        self.log_override = log_override
        self.started = time.time()
        self.stop_event = threading.Event()
        self.root = data_dir()
        try:
            backup.finish(self.root)          # a backup picked in Settings goes back in before anything is read
        except Exception:  # noqa: BLE001 - a bad backup must never keep the app from starting
            log.exception("restoring a backup")
        self.settings = Settings()
        self.store = SessionStore(self.root, int(self.settings.get("keep_sessions")))
        self.contacts = JsonFile(self.root / "contacts.json")
        self.servers = ServerHistory(self.root / "server_history.json")
        # (0.19.4: no more RSI profile look-ups - fetching other players' profile pages is the "scraping
        # information about other users" the RSI Terms of Service forbid. The old cache is removed.)
        try:
            (self.root / "orgs.json").unlink(missing_ok=True)
        except OSError:
            pass
        self.state = AppState(self.settings, self.store, self.contacts, self.servers)
        self.history: dict | None = None    # a loaded history range (None = the last session in Game.log, live)
        self.history_lines = 0
        self.state.history_info = lambda: dict(self.history) if self.history else None
        self.screen = ScreenWatcher(self.store.dir / "captures", self.stop_event,
                                    lambda: bool(self.settings.get("screen_capture")),
                                    lambda: int(self.settings.get("capture_monitor") or 1),
                                    self.state.known_names, self.state.attach_capture,
                                    lambda: self.settings.get("capture_mode") or "game")
        self.state.screen = self.screen
        self.namer = ServerNameReader(self.stop_event, lambda: bool(self.settings.get("server_name_ocr")),
                                      self.state.server_name_read)
        self.state.namer = self.namer
        self.wallet_ledger = WalletLedger(self.root / "wallet.json")
        # Star Citizen's own telemetry (5.0+, telemetry.py). Local only: it feeds the dashboard, the wallet ledger
        # and clips, never anything the group gets (CIG's terms: telemetry stays on the player's PC).
        # The flight recorder keeps the frames in the data folder for replays (recorder.py; local only).
        self.recorder = FlightRecorder(self.root / "flights", self.settings)
        self.telemetry = TelemetryClient(self.stop_event, self._telemetry_config, on_view=self._telemetry_view,
                                         on_event=self._telemetry_event, on_balance=self._telemetry_balance,
                                         on_frame=self._telemetry_frame, recorder=self.recorder,
                                         item_name=lambda cls: self.ship_data.item_name(cls),
                                         on_full=self._telemetry_full, on_death=self._telemetry_death)
        # The Ship tab's buttons: one click = one game action, only when the player turned both switches on.
        self.actions = GameActions(self._actions_config)
        # The Ship tab on a paired phone (off by default; phone.py). Uses the dashboard's port on the LAN address.
        self.phone = PhoneAccess(self.settings, lambda ip: PhoneServer(self, self.phone, ip, self.server.port))
        # While the telemetry gives the balance, the mobiGlas isn't read for it.
        self.wallet = WalletReader(self.stop_event,
                                   lambda: bool(self.settings.get("wallet_ocr")) and not self.telemetry.balance_live(),
                                   self.wallet_ledger, self._mark_dirty)
        self.state.wallet = self.wallet
        self.state.telemetry_info = self.telemetry.info
        self.mining_data = MiningData(self.root / "mining_data.json")
        self.mining_ledger = MiningLedger(self.root / "mining.json")
        self.mining = MiningReader(self.stop_event, lambda: bool(self.settings.get("mining_ocr")), self.mining_data,
                                   self.mining_ledger, self.mining_place, self._mark_dirty,
                                   player=lambda: self.state.me.get("name"), share=self.state.share_mining,
                                   wanted=lambda: self.broadcaster.showing("mining"))
        self.state.mining_view = self.mining_info
        # The optional AI helper (Ask tab, ai.py): model files downloaded only on a click, served to this PC's browser.
        self.ai = AiPack(self.root / "ai")
        # The Ships tab (shipyard.py): community ship data (refreshed from GitHub daily) and the player's own builds.
        self.ship_data = ShipData(self.root / "ship_data.json")
        self.ship_builds = ShipBuilds(self.root / "ship_builds.json", self.ship_data)
        self.state.mining_remote = self.mining_remote
        self.intel = IntelLedger(self.root / "intel.json")
        self.state.intel = self.intel
        self.state.intel_remote = self.intel_remote
        self.state.place_now = self._place_now
        self.usercfg = UserCfg(self.root / "usercfg_backups")
        self.clips = Clips(self.settings, self.stop_event, self._mark_dirty)
        # fight clips: watches each telemetry frame, saves one clip per fight when it's over (fights.py)
        self.fights = FightWatcher(self.settings, self.clips.fight_save, self.clips.mark, self._fight_active)
        self.state.clips = self.clips
        self.state.clips_view = self.clips_info
        self._hotkey: Hotkey | None = None
        self.party: GroupNet | None = None
        self._party_url = None
        self._party_retry = False
        if self.settings.get("port") == 3111:
            # One-time move: the dashboard's default port was 3111 before 0.15.1 (a port someone picked stays).
            self.settings.update({"port": 3970})
        if self.settings.get("group_code") is None:
            # One-time move from versions before 0.14, which used the update code as the group code.
            self.settings.update({"group_code": normalize_code(self.settings.get("update_code") or "")})
        self.state.party_status = self._party_status
        self._party_thread = threading.Thread(target=self._party_loop, name="PartyLoop", daemon=True)
        self.updater = Updater(self.root, self.stop_event, self._mark_dirty, auto_install=self._required_update)
        self._update_waiting = False   # a required update waits for Star Citizen to close (see _required_update)
        self._restarting = False       # closing because the new version is starting
        self.quit_requested = False  # set after an update is installed; the control window then closes
        self.state.update_info = self.updater.info
        self.parser = LineParser()
        self.broadcaster = Broadcaster()
        self.raw: deque = deque(maxlen=1500)
        self.events_read = 0   # useful lines (events) in the log being followed - the control window shows it
        self._scrub: tuple = (None, None)
        self.broadcaster.clean = self._streamer_clean
        self._build_id = static_fingerprint()   # open dashboard tabs reload when the page itself changed
        self.overlay_request: bool | None = None   # FPS counter on/off asked for from the dashboard
        self.replaying = True
        self.tailer: LogTailer | None = None
        self.log_status = "starting"
        self.install = None
        self._advisor_lock = threading.Lock()
        self._advisor_last: dict | None = None
        self.installs = []
        self._lock = threading.RLock()
        self.server = DashboardServer(self, int(self.settings.get("port")))
        self.fps = FrameMonitor(self.stop_event)
        self.rtss = RtssManager(self.settings, self._mark_dirty)
        self.init_features()
        self.procmon = ProcessMonitor(self._game_status, self._sample, self.stop_event)
        self._followed_pid = None   # the game process we already matched the followed install to
        self._pusher = threading.Thread(target=self._push_loop, name="StatePusher", daemon=True)

    def _streamer_clean(self):
        """Streamer mode's cleaner (privacy.py), or None when it's off. Built again only when what it hides changes."""
        if not self.settings.get("streamer_mode"):
            return None
        key = (self.state.me.get("name"), self.state.me.get("geid"), self.settings.get("group_code"),
               self.settings.get("relay_url"), len(self.servers.names.names))
        if self._scrub[0] != key:
            self._scrub = (key, scrubber(self.state))
        return self._scrub[1]

    # -------------------------------------------------------------- lifecycle
    def start(self):
        """Start every background thread. The log is replayed from the start, then followed live."""
        self.server.start()
        self.procmon.start()
        self.screen.start()
        self.namer.start()
        self.wallet.start()
        self.telemetry.start()
        self.phone.apply()
        self.mining.start()
        self.clips.start()
        self._sync_hotkey()
        self.start_features()
        self._obs_autostart()
        # A crash / forced close can leave our ETW trace session running in Windows: end it. (When the overlay
        # starts on its own, PresentMon's --stop_existing_session replaces the old session instead - running
        # the cleanup then could race with and end the fresh session.)
        if not self.settings.get("fps_overlay"):
            if IS_WINDOWS:   # PresentMon / ETW
                threading.Thread(target=end_trace_session, name="TraceCleanup", daemon=True).start()
        elif (self.settings.get("overlay_mode") or "auto") != "window":
            self.rtss.ensure_running()  # RivaTuner must run to draw the in-game FPS
        self._party_thread.start()
        self._pusher.start()
        self._start_tailer()
        log.info("dashboard at %s", self.server.url)

    def stop(self):
        """Stop everything (idempotent). Called when the control window closes; nothing may keep running."""
        if self.stop_event.is_set():
            return
        self.stop_event.set()
        self.studio.stop()       # the voice engine is a program of its own
        self.telemetry.close()
        self.planets.close()     # the flight you're on goes on the map
        self.recorder.end()
        self.fps.stop()  # PresentMon is also in a kill-on-close job object, this is the polite path
        if self.settings.get("rtss_close_on_exit"):
            # Never while the game runs (closing RTSS under Star Citizen crashed / froze it - see RtssManager.stop).
            # Not when restarting into a new version either: that one uses RTSS right away.
            if self._restarting:
                log.info("left RivaTuner running (restarting into the new version)")
            else:
                try:
                    # unknown counts as running: closing RivaTuner under a running game can freeze it
                    self.rtss.stop(game_running=self._game_live() is not False)
                except Exception:
                    log.exception("rtss stop")
        if self.party:
            self.party.halt()
        if self.tailer:
            self.tailer.halt()
        self.phone.stop()
        self.broadcaster.close_all()
        try:
            self.server.stop()
        except Exception:
            log.exception("server stop")
        self.store.close()
        try:
            self.servers.save()
        except OSError:
            pass

    def _start_tailer(self):
        """(Re)start following the selected install's Game.log: resets parser + state, replays the file,
        and scans LogBackups for history in the background. Also used when switching LIVE/PTU/..."""
        with self._lock:
            self.installs = find_installs(self.settings.get("custom_paths"))
            self.install = pick_install(self.installs, self.settings.get("version"))
            b = (self.install or {}).get("build") or {}
            self.servers.current_build = {"build": b.get("build"), "branch": b.get("branch")}
            self.servers.scope = self._log_scope()
            if self.log_override:  # dev/testing: follow an arbitrary file
                real_backups = self.install.get("backups") if self.install else None
                self.install = {"version": "FILE", "path": os.path.dirname(self.log_override),
                                "log": self.log_override, "log_exists": os.path.exists(self.log_override),
                                "log_mtime": None, "backups": real_backups, "build": {}}
                self.installs = [self.install] + self.installs
            if self.tailer:
                self.tailer.halt()
                self.tailer = None
            self.history = None                  # (re)starting the live log always leaves a history view
            self.servers.view_range = None
            if not self.install:
                self.log_status = "Star Citizen install not found"
                self.replaying = False
                return
            self.parser.reset()
            self.state.reset()
            self.raw.clear()
            self.events_read = 0
            self.replaying = True
            self._gen = getattr(self, "_gen", 0) + 1
            gen = self._gen
            # Callbacks from a superseded tailer (after a version switch) are ignored.
            self.tailer = LogTailer(
                self.install["log"],
                lambda lines, replay: gen == self._gen and self._on_lines(lines, replay),
                lambda kind, info: gen == self._gen and self._on_tail_event(kind, info),
                self.stop_event)
            self.tailer.start()
            backups = self.install.get("backups")
            if backups:
                threading.Thread(target=self.servers.scan_backups, name="BackupScan", daemon=True,
                                 args=(backups, self.stop_event, self.scan_done)).start()

    # -------------------------------------------------------------- game telemetry (telemetry.py, local only)
    def _telemetry_config(self) -> tuple:
        try:
            port = int(self.settings.get("telemetry_port") or TELEMETRY_PORT)
        except (TypeError, ValueError):
            port = TELEMETRY_PORT
        return (bool(self.settings.get("telemetry_on")), str(self.settings.get("telemetry_passphrase") or ""), port)

    def _actions_config(self) -> tuple:
        enabled, passphrase, port = self._telemetry_config()
        return (enabled and bool(self.settings.get("ship_controls")), passphrase, port)

    def game_actions(self) -> dict:
        """POST /api/game_actions: the actions the game lets the player trigger (asking sends no action)."""
        return self.actions.list()

    def game_action(self, name: str) -> dict:
        """POST /api/game_action: the player clicked one button on the Ship tab -> one action. Called from the
        dashboard's click only (CIG's terms: actions are deliberate presses; telemetry never triggers one)."""
        return self.actions.press(name)

    def phone_bootstrap(self) -> dict:
        """A paired phone's whole view: the telemetry and the settings the Ship tab needs (phone.py). Nothing
        else of the app (group, history, files) goes to a phone."""
        pub = self.settings.public()
        return {"app": {"name": APP_NAME, "version": __version__, "build": self._build_id}, "phone": True,
                "state": {"telemetry": self.telemetry.info(), "settings": {k: pub.get(k) for k in PHONE_SETTINGS}}}

    def phone_action(self, action: str, dev_id: str = "") -> dict:
        """POST /api/phone (the PC's dashboard only): status, a new pairing QR code, or remove phones."""
        if action == "pair":
            res = self.phone.new_code()
            return dict(res, status=self.phone.status())
        if action == "remove":
            self.phone.remove(dev_id or "-")
        elif action == "remove_all":
            self.phone.remove(None)
        return {"ok": True, "status": self.phone.status()}

    def _telemetry_view(self):
        """New telemetry to show: a small "tm" message (up to twice a second while flying), not a full snapshot."""
        if self.broadcaster.count:
            self.broadcaster.send("tm", self.telemetry.info())

    def _telemetry_event(self, kind: str):
        """A game event from the telemetry. Your death arrives here when it happens; the log only writes an on-foot
        death when you respawn, so this is what lets the clip hold the fight (Clips.telemetry_death)."""
        if kind == "actor_dead":
            self.clips.telemetry_death()

    def _fight_active(self, active: bool):
        self.clips.set_fight(active)
        self._mark_dirty()                  # the Clips card shows a fight going on

    def _telemetry_frame(self, sample: dict):
        """Every telemetry frame (20 a second): the fight watcher decides when a fight clip is saved (fights.py)."""
        fights = getattr(self, "fights", None)
        if fights is not None:
            fights.feed(sample)

    def _telemetry_balance(self, value: int):
        """The exact balance from the game (replaces reading the mobiGlas). Local: the wallet ledger only."""
        if self.wallet_ledger.add_balance(value, src="game"):
            self._mark_dirty()

    def _mark_dirty(self):
        self.state.dirty = True

    # ------------------------------------------------------------ party sightings
    def _group_code(self) -> str:
        return normalize_code(self.settings.get("group_code") or "")

    def _nostr_relays(self) -> tuple:
        return tuple(self.settings.get("nostr_relays") or ())

    def group_action(self, action: str, code: str = "", relay: str = "") -> dict:
        """POST /api/group and the control window.
        create - a new group on the public Nostr relays (a new code)
        join   - group code + relay address (empty = public relays; only groups on their own relay server have one).
                 The code field also accepts a pasted invite message or 'code@address' (party.parse_invite).
        leave  - stop sharing
        retry  - reconnect after the link gave up (relay unreachable / group closed)"""
        if action == "retry":
            self._party_retry = True
            return {"ok": True}
        if action == "create":
            code, relay = new_code(), ""
        elif action == "join":
            code, relay = parse_invite(code, relay)
            if "YOUR-PUBLIC-ADDRESS" in relay.upper():
                return {"ok": False, "error": "The relay address still says YOUR-PUBLIC-ADDRESS - ask the relay's host to "
                                              "run 'datalink_relay.py set-url <their address>' and send it again."}
            if not valid_code(code):
                return {"ok": False, "error": "That isn't a group code - it looks like DL-XXXX-XXXX-XXXX-XXXX-XXXX."}
        elif action == "leave":
            code = ""
        else:
            return {"ok": False, "error": "unknown action"}
        if action == "leave":
            relay = ""
        self.settings.update({"group_code": code, "relay_url": relay, "party_share": True})
        self.state.dirty = True
        return {"ok": True, "code": code, "relay": relay, "invite": make_invite(code, relay) if code else ""}

    def group_invite(self) -> str:
        code = self._group_code()
        return make_invite(code, (self.settings.get("relay_url") or "").strip()) if code else ""

    # ------------------------------------------------------------ history range
    def log_files_info(self) -> list[dict]:
        """The logs a history range can be built from: every LogBackups file plus the current Game.log, with
        the time each covers (first timestamp in the file .. last change), oldest first."""
        out = []
        backups = (self.install or {}).get("backups")
        paths = sorted(Path(backups).glob("*.log")) if backups and os.path.isdir(backups) else []
        if self.install and os.path.exists(self.install["log"]):
            paths.append(Path(self.install["log"]))
        for p in paths:
            try:
                st = p.stat()
                first = None
                with open(p, encoding="utf-8", errors="replace") as f:
                    for _, line in zip(range(400), f):
                        first = parse_ts(line)
                        if first:
                            break
                start = ts_epoch(first) if first else st.st_mtime
                out.append({"path": str(p), "start": start, "end": max(st.st_mtime, start), "size": st.st_size})
            except OSError:
                continue
        return sorted(out, key=lambda f: f["start"])

    def load_history(self, date_from: str, date_to: str) -> dict:
        """POST /api/history: show the stats of a date range (local dates, inclusive) built from the old logs,
        instead of the last session. Live updates pause until back_to_live()."""
        try:
            d0 = datetime.strptime(date_from, "%Y-%m-%d")
            d1 = datetime.strptime(date_to or date_from, "%Y-%m-%d")
        except ValueError:
            return {"ok": False, "error": "pick a start and an end date"}
        if d1 < d0:
            d0, d1 = d1, d0
        lo, hi = d0.timestamp(), (d1 + timedelta(days=1)).timestamp()
        with self._lock:
            if self.tailer:
                self.tailer.halt()
                self.tailer = None
            self._gen = getattr(self, "_gen", 0) + 1
            gen = self._gen
            self.replaying = True
            self.history = {"from": d0.strftime("%Y-%m-%d"), "to": d1.strftime("%Y-%m-%d"), "status": "loading…",
                            "files": 0, "done": 0, "loading": True}
        self.state.dirty = True
        threading.Thread(target=self._load_history, args=(lo, hi, gen), name="HistoryLoad", daemon=True).start()
        return {"ok": True}

    def _load_history(self, lo: float, hi: float, gen: int):
        files = [f for f in self.log_files_info() if f["end"] >= lo and f["start"] < hi]
        h = self.history
        h["files"] = len(files)
        self.parser.reset()
        self.state.reset()
        self.servers.view_range = (lo, hi)
        self.raw.clear()
        self.events_read = self.history_lines = 0
        for i, f in enumerate(files):
            if gen != self._gen or self.stop_event.is_set():
                return                           # superseded (another range / back to live) or closing
            h["status"] = f"loading log {i + 1} of {len(files)}…"
            self.state.dirty = True
            parser = LineParser()                # each file starts fresh (notifications don't span files)
            try:
                with open(f["path"], encoding="utf-8", errors="replace") as fh:
                    for line in chain(fh, [None]):      # None = end of file: flush a waiting event
                        self.history_lines += line is not None
                        for ev in parser.feed_end(line):
                            ts = ts_epoch(ev.get("ts")) if ev.get("ts") else None
                            # who you are counts from any line; everything else only inside the range
                            if ev["type"] not in ("login", "nickname") and (ts is None or not lo <= ts < hi):
                                continue
                            self.events_read += 1
                            self.state.apply(ev, replay=True, record=False)
            except OSError:
                continue
            h["done"] = i + 1
        if gen != self._gen:
            return
        h.update(status=f"{len(files)} log{'s' if len(files) != 1 else ''} loaded" if files
                 else "no logs in that range", loading=False)
        self.replaying = False
        self.state.dirty = True
        self.broadcaster.send("bootstrap", self.bootstrap())

    def back_to_live(self) -> dict:
        """POST /api/history {live: true}: back to the last session (the current Game.log), followed live."""
        self.history = None
        self.servers.view_range = None
        self._start_tailer()
        return {"ok": True}

    def economy(self, range_: str = "", date_from: str = "", date_to: str = "") -> dict:
        """GET /api/economy: the Economy tab's own date range, separate from Settings -> History.
        range_ 'session' (default) = the last session (current Game.log); 'today', '7', '30' = days back; 'all';
        or local dates date_from..date_to (inclusive)."""
        now = datetime.now()
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        live_only, label = False, ""
        if date_from:
            try:
                d0 = datetime.strptime(date_from, "%Y-%m-%d")
                d1 = datetime.strptime(date_to or date_from, "%Y-%m-%d")
            except ValueError:
                return {"ok": False, "error": "pick a start and an end date"}
            d0, d1 = min(d0, d1), max(d0, d1)
            lo, hi, label = d0.timestamp(), (d1 + timedelta(days=1)).timestamp(), f"{d0:%Y-%m-%d} – {d1:%Y-%m-%d}"
        elif range_ in ("today", "7", "30"):
            days = 1 if range_ == "today" else int(range_)
            lo, hi = (midnight - timedelta(days=days - 1)).timestamp(), float("inf")
            label = "today" if days == 1 else f"last {days} days"
        elif range_ == "all":
            lo, hi, label = 0.0, float("inf"), "all your logs"
        else:
            lo, hi, live_only, label = 0.0, float("inf"), True, "last session"
        # Balance readings aren't in any log: for "last session" take the ones since the live log started.
        wlo = (ts_epoch(self.servers.live_first_ts) or self.started) if live_only else lo
        out = summarize(self.servers.economy_chunks(live_only=live_only), lo, hi,
                        wallet=self.wallet_ledger.between(wlo, hi))
        out["wallet_status"] = self.wallet.status if self.settings.get("wallet_ocr") else "off"
        out.update(ok=True, label=label, indexing=self.servers.scan_status.startswith("scanning"),
                   scan_status=self.servers.scan_status)
        return out

    def _party_loop(self):
        """Shared group sightings. Traffic is kept minimal (public relays are shared, own relays run on free plans):
        one connection per relay, each message sent once (relays fan it out), sightings the group already has
        are never re-sent (including ones someone else shared first), and what's left is bundled into at most
        one message every ~5 s."""
        queue = ShareQueue()
        mining_sent = 0.0          # when our mining records were last re-sent (see docs/mining.md)
        intel_sent = 0.0           # ... and our intel records (docs/intel.md)

        def on_message(sender, item):
            queue.note_remote(item)                 # someone already shared it -> we won't repeat it
            self.state.apply_remote(sender, item)

        while not self.stop_event.wait(1.0):
            try:
                outbox = self.state.take_outbox()  # always drained, so it never piles up
                code, me = self._group_code(), self.state.me.get("name")
                own_relay = (self.settings.get("relay_url") or "").strip()
                want = (own_relay, self._nostr_relays(), code, me) \
                    if (PARTY_AVAILABLE and valid_code(code) and me and self.settings.get("party_share")) else None
                if self._party_retry:          # Retry after the link gave up: build it again
                    self._party_retry = False
                    self._party_url = None
                if want != self._party_url:   # first start, settings or login changed
                    if self.party:
                        self.party.halt()
                    self.party = None
                    if want:
                        self.party = GroupNet(code, me, self.root, self.stop_event, on_message,
                                              self.state.party_event, __version__, relay_url=own_relay,
                                              nostr_relays=list(want[1]) or None, on_change=self._mark_dirty)
                        self.party.start()
                    self._party_url = want
                if not self.party:
                    continue
                for msg in outbox:
                    queue.add(msg)
                if self.party.state != "connected":
                    # can't send right now: don't build up a backlog - except mining and intel records
                    queue.pending = [p for p in queue.pending if p.get("k") in ("mine", "intel")][-300:]
                    continue
                if self.state.intel_resend or time.time() - intel_sent > MINING_RESEND_S:
                    # the same for intel: our records of the last day, so everyone knows who hit the group today
                    self.state.intel_resend = False
                    intel_sent = time.time()
                    for r in self.intel.own(self.state.me.get("name") or "you"):
                        queue.add({"k": "intel", **{k: v for k, v in r.items() if k != "by"}})
                if self.state.mining_resend or time.time() - mining_sent > MINING_RESEND_S:
                    # Re-send our own mining records of the last 12 h, so members who were offline, joined
                    # late or missed a message end up with the same tally (they drop ones they already have).
                    self.state.mining_resend = False
                    mining_sent = time.time()
                    me_name = self.state.me.get("name") or "you"
                    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 12 * 3600))
                    for r in self.mining_ledger.own_group(me_name, since):
                        queue.add({"k": "mine", **{k: v for k, v in r.items() if k != "player"}})
                items = queue.due()
                for i in range(0, len(items), 40):        # keep each message well under relay size limits
                    self.party.broadcast({"k": "batch", "items": items[i:i + 40]})
            except Exception:
                log.exception("party loop")

    def _party_status_core(self) -> dict:
        if not PARTY_AVAILABLE:
            return {"state": "unavailable (libraries missing)", "members": []}
        code = self._group_code()
        if not code:
            return {"state": "no group - create one or join with a friend's code (Group tab)", "members": []}
        if not valid_code(code):
            return {"state": "the group code isn't valid - join again with the full code", "members": []}
        if not self.settings.get("party_share"):
            return {"state": "sharing off", "members": []}
        if not self.state.me.get("name"):
            return {"state": "waiting for your login in Game.log", "members": []}
        if not self.party:
            return {"state": "starting", "members": []}
        s = self.party.status()
        return {"state": "on", "connection": s["connection"], "members": s["members"], "sent": s["sent"],
                "mode": s["mode"], "relays": s["relays"]}

    def _party_status(self) -> dict:
        s = self._party_status_core()
        s["invite"] = self.group_invite()      # what 'Copy invite' copies: a message with the code (+ relay address)
        return s

    def _party_brief(self) -> dict:
        s = self._party_status()
        return {"state": s["state"], "connection": s.get("connection"),
                "online": sum(1 for m in s["members"] if m["online"]), "sent": s.get("sent", 0)}

    def party_forget(self, handle: str) -> dict:
        """Trust a player's new key (they reinstalled / changed PC)."""
        if self.party:
            self.party.forget(handle)
        return {"ok": True}

    # -------------------------------------------------------------- updates
    def update_check(self) -> dict:
        return self.updater.check()

    def update_install(self) -> dict:
        def restart(exe):
            self._restarting = True      # leave RivaTuner alone: the new version keeps using it
            restart_into(exe)
            self.quit_requested = True   # control window notices and shuts everything down
        return self.updater.install(restart)

    def _required_update(self):
        """A required update (the publisher's min_version) installs by itself - but never mid-game: it waits
        until Star Citizen isn't running (checked by the push loop). The button still installs it any time.
        An unknown answer (psutil failing) counts as running: waiting is safe, installing mid-game isn't."""
        if self._game_live() is not False:
            if not self._update_waiting:
                log.info("required update waits until Star Citizen closes")
            self._update_waiting = True
            self.updater.status = (f"v{(self.updater.available or {}).get('version', '?')} required - "
                                   "installs when you close Star Citizen")
            self._mark_dirty()
            return
        self._update_waiting = False
        self.update_install()

    def _game_live(self) -> bool | None:
        """Is Star Citizen running right now? The process monitor's view, checked again directly.
        None = couldn't tell (no psutil / access denied). Callers treat unknown as running: both decisions
        guarded by this - installing a required update, closing RivaTuner - are only safe when the game
        is definitely NOT running, and waiting / leaving RTSS up is always recoverable."""
        if self.state.game_running:
            return True
        try:
            import psutil
            return any((p.info.get("name") or "").lower() == "starcitizen.exe" for p in psutil.process_iter(["name"]))
        except Exception:  # noqa: BLE001 - no psutil / access: unknown, not "not running"
            return None

    def _sample(self, sample: dict):
        """Process CPU/RAM sample (every 2 s) + live FPS when the overlay's frame monitor runs."""
        self.watch_memory(sample)
        if not self.settings.get("perf_live"):
            return   # live charts switched off: nothing is kept or sent to the dashboard
        f = self.fps.snapshot() if self.fps.running and self.settings.get("perf_log_fps") else {}
        if f.get("base_fps"):
            sample = {**sample, "fps": f["base_fps"], "shown_fps": f["shown_fps"]}
        self.state.add_sample(sample)
        if self.broadcaster.count and not self.replaying:
            self.broadcaster.send("sample", sample)   # ~100 bytes, instead of a full state push

    # ---------------------------------------------------------------- tailing
    def _on_lines(self, lines: list[str], replay: bool):
        items = []
        for line in lines:
            for ev in self.parser.feed(line):
                self.events_read += 1          # health counter: useful lines in the log being followed
                items.extend(self.state.apply(ev, replay))
        self.raw.extend(lines)
        if not replay:
            self.broadcaster.send("raw", lines[-1500:])
            for it in items:
                self.broadcaster.send("event", it)

    def _on_tail_event(self, kind: str, info: dict):
        if kind == "replay_done":
            self.replaying = False
            self.store.flush()
            self.intel.flush()
            self.broadcaster.send("bootstrap", self.bootstrap())
        elif kind == "log_reset":
            self.parser.reset()
            self.state.new_game_log()
            self.broadcaster.send("event", {"ts": None, "cat": "session", "kind": "log_reset", "sev": "warn",
                                            "title": "Game restarted - following the new Game.log", "alert": False})
        elif kind == "missing":
            self.log_status = "waiting for Game.log (start the game)"
        elif kind == "found":
            self.log_status = "following Game.log"

    def _push_loop(self):
        """Every 0.5 s: send a full state snapshot to open dashboards, but only if something changed (dirty)
        and not during replay. Also the home of periodic chores (update check, RTSS check, log flush)."""
        last_flush = time.time()
        while not self.stop_event.wait(0.5):
            for it in self.state.take_pending_items():  # e.g. names read off the screen
                self.broadcaster.send("event", it)
            self.updater.maybe_check()
            self.rtss.maybe_check_update()   # once a day, in the background
            loading_history = bool(self.history and self.history.get("loading"))   # show its progress
            if self.state.dirty and (not self.replaying or loading_history) and self.broadcaster.count:
                self.state.dirty = False
                self.broadcaster.send("state", self.state.snapshot())
            if time.time() - last_flush > 5:
                self.store.flush()
                self.intel.flush()
                last_flush = time.time()
            if self._update_waiting and not self.state.game_running and not self.updater.busy:
                threading.Thread(target=self._required_update, name="RequiredUpdate", daemon=True).start()
                self._update_waiting = False

    # -------------------------------------------------------------------- api
    def bootstrap(self) -> dict:
        """Everything a freshly opened dashboard tab needs (sent on connect and after replay / version switch).
        Bulky histories (feed, raw lines, perf samples) only travel here; later they're appended by small events."""
        return {"app": {"name": APP_NAME, "version": __version__, "build": self._build_id}, "state": self.state.snapshot(),
                "feed": self.state.feed_list(), "raw": list(self.raw)[-800:], "samples": self.state.sample_list(), "health": self.health(),
                "installs": self.installs_info()}

    def health(self) -> dict:
        """Cheap status summary for the control window (every second) and /api/health."""
        t, h = self.tailer, self.history
        if h:
            status = f"showing history {h['from']} – {h['to']} ({h['status']}) - live paused"
        else:
            status = "replaying existing log" if self.replaying and t else self.log_status
        return {"ok": not self.stop_event.is_set(), "uptime": round(time.time() - self.started),
                "url": self.server.url, "clients": self.broadcaster.count,
                "log_path": self.install["log"] if self.install else None,
                "log_status": status, "history": dict(h) if h else None,
                "lines": self.history_lines if h else (t.lines_read if t else 0), "events": self.events_read,
                "game_running": self.state.game_running, "game": self.state.game_proc,
                "player": self.state.me.get("name"), "shard": self.state.shard,
                "server": self._server_brief(),
                "screen": self.screen.status if self.settings.get("screen_capture") else "off",
                "fps": self.fps.snapshot(),
                "rtss": self.rtss.info(),
                "update": self.updater.info(),
                "party": self._party_brief(),
                "session_dir": str(self.store.dir)}

    def _server_brief(self) -> dict | None:
        cur = self.servers.current_info()
        if not cur:
            return None
        return {"shard": cur["shard"], "short": cur["short"], "region": cur["region_label"],
                "name": cur["name"], "suggest": cur["suggest"],
                "since": cur["start"], "visited_today": cur["visited_today"], "last_visit": cur["last_visit"],
                "errors": sum(1 for e in cur["errors"] if e["kind"] != "game crash"),
                "crashes": sum(1 for e in cur["errors"] if e["kind"] == "game crash"),
                "strangers": cur["strangers"], "friends": cur.get("friends", 0), "scan": self.servers.scan_status}

    def installs_info(self) -> dict:
        return {"active": self.install["version"] if self.install else None,
                "installs": [{k: v for k, v in i.items()} for i in self.installs]}

    def update_settings(self, changes: dict) -> dict:
        """POST /api/settings. Unknown keys are ignored (see config.DEFAULT_SETTINGS). Some keys have side effects
        here: fps_overlay is handed to the control window, perf_* clear stored samples."""
        changes = dict(changes)
        for k in ("group_code", "relay_url"):      # streamer mode shows "hidden": saving the form mustn't save that word
            if str(changes.get(k) or "").strip().lower() == "hidden":
                changes.pop(k)
        if "group_code" in changes:
            changes["group_code"] = normalize_code(changes["group_code"] or "")
        if "nostr_relays" in changes:   # from a textarea: one wss:// address per line; empty = built-in list
            v = changes["nostr_relays"]
            lines = v.split() if isinstance(v, str) else (v or [])
            urls = [u.strip() for u in lines if str(u).strip().startswith(("wss://", "ws://"))]
            changes["nostr_relays"] = urls or None
        if "browser" in changes:
            b = str(changes["browser"] or "")
            if b and b.lower() not in {x["path"].lower() for x in browsers.installed()}:
                changes.pop("browser")          # only a browser Windows lists as installed (or "" = default)
            else:
                changes["browser"] = b
        if "clip_hotkey" in changes and not parse_hotkey(str(changes["clip_hotkey"] or "")):
            return {"ok": False, "error": "hotkey: use something like alt+f10, ctrl+shift+s or f9"}
        if changes.get("voice_key") and not parse_hotkey(str(changes["voice_key"])):
            return {"ok": False, "error": "talk key: use something like f8, ctrl+space or alt+v"}
        if "voice_phrases" in changes:
            raw = changes["voice_phrases"] if isinstance(changes["voice_phrases"], dict) else {}
            changes["voice_phrases"] = {str(k)[:40]: str(v) for k, v in list(raw.items())[:80] if v == "" or NAME_RE.fullmatch(str(v))}
        if "alerts" in changes:
            changes["alerts"] = clean_alerts(changes["alerts"])
        if "callout_limits" in changes:
            changes["callout_limits"] = clean_limits(changes["callout_limits"])
        if "hud_items" in changes:
            changes["hud_items"] = [k for k in changes["hud_items"] if k in HUD_ITEMS] if isinstance(changes["hud_items"], list) else []
        if changes.get("hud_corner") and changes["hud_corner"] not in CORNERS[:4]:
            changes.pop("hud_corner")
        if "language" in changes and changes["language"] != "en" and changes["language"] not in self.languages():
            changes.pop("language")
        if "ship_talk_how" in changes and changes["ship_talk_how"] not in GAP_S:
            changes.pop("ship_talk_how")
        if "ship_talk_you" in changes:
            changes["ship_talk_you"] = clean_name(changes["ship_talk_you"], 24) or "Captain"
        if "ship_voice_default" in changes and not re.fullmatch(r"([a-f0-9]{8})?", str(changes["ship_voice_default"] or "")):
            changes.pop("ship_voice_default")
        if "ship_voices" in changes:
            v = changes["ship_voices"] if isinstance(changes["ship_voices"], dict) else {}
            changes["ship_voices"] = {k: clean_voice(k, x) for k, x in list(v.items())[:400] if isinstance(k, str) and re.fullmatch(r"\w{2,80}", k)}
        for k in ("mqtt_host", "mqtt_user", "mqtt_password"):
            if k in changes:
                changes[k] = str(changes[k] or "").strip()[:128]
        if "obs_path" in changes:   # only a real OBS install (it's started as a program)
            p = str(changes["obs_path"] or "")
            if p and not any(i["path"].lower() == p.lower() for i in find_obs_installs()):
                changes.pop("obs_path")
        if "clip_quality" in changes and changes["clip_quality"] not in ("Stream", "Small", "HQ", "Lossless"):
            changes.pop("clip_quality")
        if "telemetry_passphrase" in changes:
            # The game's rule: up to 128 printable ASCII characters, no space at either end.
            pp = str(changes["telemetry_passphrase"] or "").strip()
            if len(pp) > 128 or any(not 32 <= ord(c) < 127 for c in pp):
                return {"ok": False, "error": "passphrase: copy it from the game (up to 128 letters, digits and symbols)"}
            changes["telemetry_passphrase"] = pp
        if "telemetry_port" in changes:
            try:
                changes["telemetry_port"] = max(1024, min(65535, int(changes["telemetry_port"])))
            except (TypeError, ValueError):
                changes.pop("telemetry_port")
        if "telemetry_on" in changes:
            changes["telemetry_on"] = bool(changes["telemetry_on"])
        if "ship_controls" in changes:
            changes["ship_controls"] = bool(changes["ship_controls"])
        if "phone_access" in changes:
            changes["phone_access"] = bool(changes["phone_access"])
        changes.pop("phone_devices", None)      # only pairing adds a phone (phone.py)
        if "overlay_opacity" in changes:
            changes["overlay_opacity"] = clean_opacity(changes["overlay_opacity"])
        if "overlay_bg_opacity" in changes:
            changes["overlay_bg_opacity"] = clean_opacity(changes["overlay_bg_opacity"], 0.0)
        if "ship_layouts" in changes:   # {layout: [action names]}: names only (what's sent is checked against the game's list)
            raw = changes["ship_layouts"] if isinstance(changes["ship_layouts"], dict) else {}
            changes["ship_layouts"] = {k: [a for a in v if isinstance(a, str) and NAME_RE.fullmatch(a)][:30]
                                       for k, v in raw.items() if k in SHIP_LAYOUTS and isinstance(v, list)}
        for k in ("fight_clips", "fight_gunfire", "fight_markers", "tm_notices", "tm_notice_sound", "tm_voice", "tm_gpws",
                  "tm_land_view", "tm_voice_land", "tm_voice_combat", "tm_voice_qt", "tm_record", "streamer_mode",
                  "voice_control", "mqtt_on", "hud_on", "ship_talk", "ship_voice_all", "overlay_server", "overlay_always"):
            if k in changes:
                changes[k] = bool(changes[k])
        for k, lo, hi in (("clip_seconds", 10, 600), ("clip_delay", 5, 30), ("fight_foot_dmg", 2, 80),
                          ("fight_ship_hull", 1, 80), ("fight_ship_shields", 5, 100), ("fight_quiet_foot", 5, 90),
                          ("fight_quiet_ship", 5, 90), ("fight_gap", 0, 30), ("tm_record_keep_mb", 100, 20000),
                          ("mqtt_port", 1, 65535), ("hud_size", 9, 40)):
            if k in changes:
                try:
                    changes[k] = max(lo, min(hi, int(changes[k])))
                except (TypeError, ValueError):
                    changes.pop(k)
        if "log_scope" in changes and str(changes["log_scope"]) not in LOG_SCOPES:
            changes.pop("log_scope")
        if "mining_hq_quality" in changes:
            try:
                changes["mining_hq_quality"] = max(0, min(1000, int(changes["mining_hq_quality"])))
            except (TypeError, ValueError):
                changes.pop("mining_hq_quality")
        if "mining_place" in changes:
            mp = str(changes["mining_place"] or "auto")
            changes["mining_place"] = mp if mp == "auto" or mp in self.mining_data.locations else "auto"
        if "relay_url" in changes:
            changes["relay_url"] = (changes["relay_url"] or "").strip()
        if "fps_overlay" in changes:
            # The control window owns the overlay (Tk thread): it picks this up on its next refresh (~1 s).
            self.overlay_request = bool(changes.pop("fps_overlay"))
        self.settings.update(changes)
        vals = self.settings.public()   # never the passphrase back to the page
        if any(k in changes for k in ("telemetry_on", "telemetry_passphrase", "telemetry_port")):
            self.telemetry.reconfigure()
        if "phone_access" in changes:
            self.phone.apply()
        if "clips_on" in changes or "clip_hotkey" in changes:
            self._sync_hotkey()
        if changes.get("clips_on") or changes.get("obs_autostart"):
            self._obs_autostart()
        if "voice_control" in changes or "voice_key" in changes:
            self.sync_voice_key()
        if "log_scope" in changes:
            self.servers.scope = self._log_scope()   # merged views notice it via ServerHistory.files_key()
        if changes.get("perf_live") is False:
            self.state.clear_samples()
        elif changes.get("perf_log_fps") is False:
            self.state.clear_samples(fps_only=True)
        self.state.dirty = True
        return {"ok": True, "settings": vals}

    def _game_status(self, running: bool, info: dict):
        """ProcessMonitor callback. Also follows the install that's actually being played: start the PTU and the
        app switches to the PTU's Game.log by itself (and back to LIVE next time you play LIVE). Checked once per
        game launch, so picking another version by hand while the game runs still sticks."""
        info = dict(info)
        exe = info.pop("exe", "")
        self.state.set_game(running, info)
        if not running or not exe or info.get("pid") == self._followed_pid:
            return
        self._followed_pid = info.get("pid")
        if self.log_override or self.history:
            return
        game_dir = os.path.normcase(os.path.dirname(os.path.dirname(exe)))     # ...\StarCitizen\PTU
        if self.install and os.path.normcase(self.install["path"]) == game_dir:
            return
        match = next((i for i in find_installs(self.settings.get("custom_paths"))
                      if os.path.normcase(i["path"]) == game_dir), None)
        if match:
            log.info("game started from %s: following %s", exe, match["version"])
            self.installs = find_installs(self.settings.get("custom_paths"))
            threading.Thread(target=self.switch_version, args=(match["version"],), name="FollowInstall",
                             daemon=True).start()

    # ---------------------------------------------------------------- clips (OBS)
    def _sync_hotkey(self):
        """The clip hotkey is registered while clips are on (Windows); re-registered when it changes."""
        want = (self.settings.get("clip_hotkey") or "") if (IS_WINDOWS and self.settings.get("clips_on")) else ""
        if self._hotkey and self._hotkey.text == want:
            return
        if self._hotkey:
            self._hotkey.stop()
            self._hotkey = None
        if want:
            self._hotkey = Hotkey(want, lambda: self.clips.save("Clip"))
            self._hotkey.start()

    def _obs_autostart(self):
        if IS_WINDOWS and self.settings.get("clips_on") and self.settings.get("obs_autostart"):
            chosen = self.settings.get("obs_path")
            threading.Thread(target=lambda: log.info("OBS autostart: %s", launch_obs(chosen)), daemon=True).start()

    def exec_sync(self, clear: bool = False) -> dict:
        """POST /api/exec_sync: the executive hangar doors opened just now (or clear: back to the default timing)."""
        self.settings.update({"exec_anchor": None if clear else datetime.now(timezone.utc).isoformat()})
        self._mark_dirty()
        return {"ok": True}

    def obs_launch(self) -> dict:
        """POST /api/obs_launch: the Clips tab's "Start OBS" button."""
        r = launch_obs(self.settings.get("obs_path"))
        self._mark_dirty()
        return r

    # -------------------------------------------------------------- flight recorder (recorder.py, local only)
    def flights_list(self) -> dict:
        """GET /api/flights: the recordings, newest first."""
        return {"ok": True, "on": bool(self.settings.get("tm_record")), "recording": self.recorder.recording,
                "flights": self.recorder.list(), "folder": str(self.recorder.folder)}

    def flight(self, rid: str) -> dict:
        """GET /api/flight?id=: one recording as a replay, plus the OBS clips that overlap it."""
        try:
            s = self.recorder.series(rid, {k: self.settings.get(k) for k in FIGHT_KEYS})
        except Exception as e:  # noqa: BLE001 - a damaged file must not break the page
            log.exception("flight replay")
            return {"ok": False, "error": f"couldn't read it ({e.__class__.__name__})"}
        if s is None:
            return {"ok": False, "error": "no such recording"}
        clips = []
        if s.get("start_ms"):
            t0, t1 = s["start_ms"] / 1000, s["start_ms"] / 1000 + (s.get("duration") or 0)
            length = float(self.settings.get("clip_seconds") or 60)
            for c in list_videos(self.clips.folder(), limit=200):
                try:
                    end = datetime.fromisoformat(c["mtime"]).timestamp()
                except (KeyError, ValueError):
                    continue
                if end >= t0 and end - length <= t1:
                    clips.append({"name": c["name"], "title": c["title"], "playable": c["playable"],
                                  "start": round(end - length - t0, 1), "end": round(end - t0, 1)})
        return {"ok": True, "flight": s, "clips": clips}

    def flight_action(self, action: str, rid: str = "") -> dict:
        """POST /api/flights: delete one recording, save a copy to share, or open the folder."""
        if action == "delete":
            return {"ok": self.recorder.delete(rid)}
        if action == "share":   # a copy without the handle, balance, contract ids or server, shown in the folder
            try:
                p = self.recorder.export_shareable(rid)
            except (OSError, ImportError) as e:
                return {"ok": False, "error": str(e)}
            if not p:
                return {"ok": False, "error": "no such recording"}
            try:
                if IS_WINDOWS:
                    subprocess.Popen(["explorer", "/select,", str(p)])
                else:
                    open_path(str(p.parent))
            except OSError:
                pass
            return {"ok": True, "file": p.name}
        if action == "open":
            p = self.recorder.path(rid) if rid else None
            self.recorder.folder.mkdir(parents=True, exist_ok=True)
            try:
                if p and IS_WINDOWS:
                    subprocess.Popen(["explorer", "/select,", str(p)])
                else:
                    open_path(str(self.recorder.folder))
                return {"ok": True}
            except OSError as e:
                return {"ok": False, "error": str(e)}
        return {"ok": False, "error": "unknown action"}

    def ai_action(self, action: str, model: str = "") -> dict:
        """POST /api/ai: download / cancel / remove the AI helper's model, or its status."""
        if action == "download":
            return self.ai.download(model)
        if action == "cancel":
            return self.ai.cancel()
        if action == "remove":
            return self.ai.remove(model)
        return {"ok": True, **self.ai.status()}

    def ai_brief(self, question: str, model: str = "", short: bool = False) -> dict:
        """POST /api/ai_brief: the notes for one question (help sections, mining data, this session's own facts)
        and the model record for WebLLM. The question and answer stay in the browser; nothing here goes online."""
        q = (question or "")[:500]
        brief = build_brief(q, self.state.snapshot(), self.telemetry.info(), mining_data=self.mining_data,
                            short=short)
        brief["engine"] = self.ai.engine_config(model) if model else None
        return {"ok": True, **brief}

    def live_api(self) -> dict:
        """GET /api/live: the documented read-only API for other programs on this PC (docs/local-api.md): VoiceAttack,
        Stream Deck scripts, Home Assistant bridges and the like. Small and stable ("v" changes only when a field is
        removed or renamed). Read-only on purpose: there is no matching way to send a game action from a script."""
        t = self.telemetry.info()
        sysinfo = self.state.system
        return {"v": 1, "app": __version__,
                "game": {"running": bool(self.state.game_running), "branch": sysinfo.get("branch"),
                         "ship_class": self._current_ship_class()},
                "telemetry": {"live": t["live"], "status": t["status"], "view": t["view"]}}

    def ships_info(self) -> dict:
        """GET /api/ships_info: the data's version, the ship you're flying (to pick it first) and your builds.
        Also asks for a fresher data file from GitHub (at most once a day, in the background)."""
        self.ship_data.refresh_later()
        cur = self._current_ship_class() or ""
        ships = self.ship_data.data.get("ships", {})
        match = cur if cur in ships else next((c for c in ships if c.lower() == cur.lower()), None)
        sysinfo = self.state.system
        behind = data_behind(self.ship_data.version, sysinfo.get("branch", ""), sysinfo.get("game_version", ""))
        known = {c.lower() for c in self.ship_data.data.get("items", {})}      # ship parts players can craft, for the suggestions
        bps = sorted(known & {str(b.get("c") or "").lower() for b in self.craft_data.data.get("blueprints", {}).values()})
        return {**self.ship_data.info(), "current": match, "builds": self.ship_builds.list(), "game_newer": behind, "blueprints": bps}

    def ship_build_action(self, action: str, build=None, bid: str = "") -> dict:
        """POST /api/ship_builds: save / delete one of your builds. They stay in the data folder."""
        if action == "save":
            return self.ship_builds.save(build or {})
        if action == "delete":
            return self.ship_builds.delete(bid)
        return {"ok": True, "builds": self.ship_builds.list()}

    def clips_list(self) -> dict:
        """GET /api/clips_list: the newest videos in OBS's recording folder (the Clips tab's browser)."""
        folder = self.clips.folder()
        return {"folder": folder, "clips": list_videos(folder)}

    def clip_file(self, name: str):
        return video_path(self.clips.folder(), name)

    def clips_open(self, name: str = "") -> dict:
        """POST /api/clips_open: open the clips folder in the file manager, with one clip selected if a name is
        given (selecting is Windows' explorer; elsewhere the folder simply opens)."""
        folder = self.clips.folder()
        if not folder or not os.path.isdir(folder):
            return {"ok": False, "error": "no clips folder yet - connect OBS once (Clips tab) so DataLink can ask it"}
        target = video_path(folder, name) if name else None
        try:
            if target and IS_WINDOWS:
                subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                open_path(folder)
            return {"ok": True}
        except OSError as e:
            return {"ok": False, "error": str(e)}

    def clip_save(self) -> dict:
        """POST /api/clip_save: save the last N seconds now (the dashboard's button)."""
        if not self.clips.buffer_on:
            return {"ok": False, "error": f"no replay buffer running ({self.clips.status})"}
        self.clips.save("Clip")
        return {"ok": True}

    def clips_info(self) -> dict:
        i = self.clips.info()
        i["fights"] = self.fights.info()
        hk = self._hotkey
        i["hotkey"] = {"text": self.settings.get("clip_hotkey"), "ok": None if hk is None else hk.ok,
                       "presses": hk.presses if hk else 0,
                       "last": datetime.fromtimestamp(hk.last_press).isoformat(timespec="seconds")
                       if hk and hk.last_press else None}
        return i

    def usercfg_info(self) -> dict:
        """GET /api/usercfg: our USER.cfg settings for the install being followed, and what the game made of them."""
        return self.usercfg.info(self.install, bool(self.state.game_running))

    def usercfg_save(self, values: dict, custom: str | None = None) -> dict:
        """POST /api/usercfg {values: {cvar: value | null}, custom: "name = value" lines}: write them to USER.cfg
        (the game reads it at its next start)."""
        r = self.usercfg.save(self.install, values if isinstance(values, dict) else {},
                              custom if isinstance(custom, str) else None)
        if r.get("ok"):
            r["info"] = self.usercfg_info()
        return r

    def _current_ship_class(self) -> str | None:
        """The ship you're in (or last flew) from the live log, e.g. MISC_Prospector - for the mining reader."""
        try:
            with self.servers.lock:
                cur = self.servers.live_ships.current()
        except Exception:  # noqa: BLE001
            return None
        return (cur or {}).get("class")

    def mining_place(self) -> str | None:
        """Where you're mining: the location picked on the Mining tab, or where your last quantum jump went."""
        picked = str(self.settings.get("mining_place") or "")
        if picked and picked != "auto" and picked in self.mining_data.locations:
            return picked
        return self.mining_data.place_for(self.state.location.get("arrived"))

    def mining_view_place(self) -> str | None:
        """The same for your own page: the game's telemetry knows better than the log. Records your group gets never use it."""
        picked = str(self.settings.get("mining_place") or "")
        if picked and picked != "auto" and picked in self.mining_data.locations:
            return picked
        view = self._live_view() or {}
        return self.mining_data.place_among((view.get("me") or {}).get("where") or []) or self.mining_place()

    def mining_info(self) -> dict:
        """The Mining tab (kept small: the location's chart and the last readings, not the whole data file)."""
        d, r = self.mining_data, self.mining
        place = self.mining_view_place()
        info = d.place_info(place)
        sig = dict(r.signature) if r.signature else None
        if sig:
            sig.pop("t", None)
            sig["decoded"] = d.decode(sig["value"], place or sig.get("place"))[:8]
            sig["place_name"] = (d.place_info(sig.get("place")) or {}).get("name")
        return {"status": r.status if self.settings.get("mining_ocr") else "off",
                "data_version": d.version, "place": place, "place_name": info and info["name"],
                "place_system": info and info["system"],
                "auto_place": place if (self.settings.get("mining_place") or "auto") == "auto" else d.place_for(self.state.location.get("arrived")),
                "picked": self.settings.get("mining_place") or "auto",
                "chart": d.chart(place), "signature": sig, "results": r.results, "cargo": r.cargo,
                "scans": self.mining_ledger.recent(15), "tally": self.mining_ledger.tally(place),
                "group": self.mining_ledger.group_tally(self.mining_since(), self.mining_min_q()),
                "sharing": bool(self.party and self.settings.get("party_share"))}

    def mining_min_q(self) -> int:
        """The quality cutoff for a "quality rock" (the Mining tab's slider, setting mining_hq_quality)."""
        try:
            return max(0, min(1000, int(self.settings.get("mining_hq_quality"))))
        except (TypeError, ValueError):
            return 700

    def mining_since(self) -> str:
        """Start of the group mining tally: when someone pressed "Start a new tally", or the last 12 hours."""
        picked = str(self.settings.get("mining_tally_since") or "")
        if picked:
            return picked
        t = time.time() - 12 * 3600
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"

    def intel_remote(self, peer: str, payload: dict) -> dict | None:
        """A group member's intel record (who hit whom): stored if new."""
        rec = clean_intel(payload, peer)
        if rec and self.intel.add(rec):
            self._mark_dirty()
            return rec
        return None

    def _place_now(self) -> str | None:
        """Where you are, as well as the log tells: your last quantum arrival, e.g. "CRU-L1" or "Yela"."""
        dest = self.state.location.get("arrived")
        if not dest:
            return None
        slug = self.mining_data.place_for(dest)
        if slug:
            return self.mining_data.locations[slug].get("name") or slug
        return pretty_dest(dest)

    def mining_remote(self, peer: str, payload: dict) -> dict | None:
        """A group member's mining record (decrypted, signature checked): stored if new."""
        rec = clean_record(payload, peer)
        if rec and self.mining_ledger.add_group(rec):
            self._mark_dirty()
            return rec
        return None

    def mining_tally(self, action: str) -> dict:
        """POST /api/mining_tally {action: "reset" | "12h"}: start a new running tally now, or go back to 12 h."""
        if action == "reset":
            t = time.time()
            self.settings.update({"mining_tally_since": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"})
        elif action == "12h":
            self.settings.update({"mining_tally_since": ""})
        self.state.dirty = True
        return {"ok": True, "since": self.mining_since()}

    def mining_csv(self) -> str:
        """GET /api/mining_csv: the group mining log of the current tally, for your records."""
        return self.mining_ledger.group_csv(self.mining_since(), self.mining_min_q())

    def mining_places(self) -> dict:
        """GET /api/mining_places: every location with mining data (the Mining tab's location picker)."""
        return {"places": self.mining_data.place_list(), "data_version": self.mining_data.version}

    def mining_find(self, ore: str = "", group: str = "") -> dict:
        """GET /api/mining_find?ore=Quantainium%20(Raw)[&group=Ship%20Mining]: the ore finder. Several ores: ore=A|B|C."""
        d = self.mining_data
        group = group if group in ("Ship Mining", "Vehicle Mining", "FPS Mining") else None
        known = d.ores()
        picked = [o for o in dict.fromkeys(ore.split("|")) if o in known][:8]
        out = {"ores": known, "by_group": d.ores_by_group(), "picked": picked, "group": group, "rows": [], "notes": []}
        if len(picked) > 1:
            return {**out, **d.find_ores(picked, group)}
        return {**out, "rows": d.find_ore(picked[0], group) if picked else []}

    def mining_decode(self, value: str, place: str = "") -> dict:
        """GET /api/mining_decode?sig=8000[&place=cru-l1]: decode a signature typed in by hand."""
        try:
            v = int(re.sub(r"[^\d]", "", value or ""))
        except ValueError:
            return {"ok": False, "error": "type a signature number, e.g. 8000"}
        place = place if place in self.mining_data.locations else self.mining_view_place()
        return {"ok": True, "value": v, "place": place, "decoded": self.mining_data.decode(v, place)[:12]}

    def browsers_info(self) -> dict:
        """GET /api/browsers: the installed browsers for Settings, and the one chosen."""
        return {"browsers": browsers.installed(), "chosen": self.settings.get("browser") or ""}

    def open_dashboard(self) -> dict:
        """POST /api/open_dashboard: open another tab with the chosen browser (to try the setting)."""
        browsers.open_url(self.server.url, self.settings.get("browser") or "")
        return {"ok": True}

    def _log_scope(self) -> str:
        v = str(self.settings.get("log_scope") or "all")
        return v if v in LOG_SCOPES else "all"

    def switch_version(self, version: str) -> dict:
        if not any(i["version"] == version for i in self.installs):
            return {"ok": False, "error": f"unknown version {version}"}
        if version != "FILE":
            self.log_override = None
            self.settings.update({"version": version})
        self._start_tailer()
        self.broadcaster.send("bootstrap", self.bootstrap())
        return {"ok": True}

    def test_capture(self) -> dict:
        """Takes one screenshot + OCR right now and shows it in the deaths/injuries table as a 'test' row."""
        if not self.settings.get("screen_capture"):
            return {"ok": False, "error": "screen capture is switched off in Settings"}
        if self.screen.status != "ready":
            return {"ok": False, "error": f"screen reader not ready: {self.screen.status}"}
        with self.state.lock:
            ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
            self.state._record_incident({"ts": ts}, "test", "Screen capture test", replay=False, reason="test")
            self.state.dirty = True
        return {"ok": True}

    def set_server_name(self, shard: str, name: str | None) -> dict:
        if not shard or len(shard) > 80:
            return {"ok": False, "error": "bad server id"}
        self.servers.names.set(shard, name)
        self.state.dirty = True
        return {"ok": True, "name": self.servers.names.get(shard)}

    def advisor_scan(self) -> dict:
        """POST /api/advisor_scan: the PC advisor (Settings -> PC advisor) scans now. Takes a few seconds; one at a
        time. The last result is kept for GET /api/advisor (the sub-tab shows it again when reopened)."""
        if not self._advisor_lock.acquire(blocking=False):
            return {"ok": False, "error": "a scan is already running"}
        try:
            cfg = {}
            info = self.usercfg.info(self.install, bool(self.state.game_running)) if self.install else {}
            for r in info.get("rows") or []:
                if r.get("value") is not None:
                    for n in r.get("names") or [r["name"]]:
                        cfg[n] = r["value"]
            self._advisor_last = advisor.scan(self.install, bool(self.state.game_running), cfg)
        except Exception as e:  # never let a scan take the app down
            log.exception("advisor scan failed")
            self._advisor_last = {"ok": False, "error": str(e)}
        finally:
            self._advisor_lock.release()
        return self._advisor_last

    def advisor_last(self) -> dict:
        return self._advisor_last or {"ok": False, "none": True}

    def advisor_open(self, key: str) -> dict:
        return advisor.open_target(key)

    def open_folder(self, which: str) -> dict:
        target = {"session": self.store.dir, "data": self.root, "themes": self.themes_dir, "languages": self.root / "languages", "studio": self.root / "studio", "studio_shared": self.root / "studio" / "shared", "backups": self.root / "backups"}.get(which, self.store.dir)
        try:
            open_path(target)
            return {"ok": True}
        except OSError as e:
            return {"ok": False, "error": str(e)}
