# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The parts of Companion (core.py) behind the Industry, Career and Blueprints tabs, voice control, home hardware
and themes. A mixin, so core.py stays about the log, the telemetry and the app's life cycle."""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone

from .career import JsonLog, death_patterns, issue_draft, merge_career, ship_worth
from .clips import Hotkey, list_videos, parse_hotkey
from . import backup
from .config import resource_path
from .crafting import CraftBook, plan as craft_plan
from .economy import summarize
from .industry import Industry, Places, UexPrices, can_break, lots_from_contracts, plan, routes
from .items import merge_items, patch_chunks, place_name
from .landings import LandingWatcher
from .memwatch import MemoryWatch, system_memory
from .mqtt import MqttPublisher
from .ai import AiPack, load_manifest
from .osinfo import IS_WINDOWS
from .parsers.common import pretty_item, ts_epoch
from .ships import merge_ships
from .planets import PlanetBook, PlanetData, Tracker, daylight
from .qtrange import RangeBook
from .quantum import CLOSE, QuantumBook, Starmap, StarmapData, after_stop, around, describe, dist, quiet, reach, system_path
from .school import School, compare, ghost_of
from .servers import patch_of
from .shipmind import VOICES, ShipMind, clean_voice, could_say, default_voice, facts, sample, utc_now
from .shipyard import CraftData
from .standing import Standing, StandingData
from .studio import MOOD, Studio
from .snare import KM, cargo_lanes, plan as snare_plan
from .trades import round_trips, runs
from .voice import VoiceControl, available, phrases_for

log = logging.getLogger(__name__)
THEME_RE = re.compile(r"[a-z0-9][a-z0-9 _-]{0,39}", re.I)
MAX_THEME_BYTES = 200_000
# The ship voice's files (data/voice_model.json) may only come from here.
VOICE_SOURCES = ("https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/", "https://cdn.jsdelivr.net/npm/onnxruntime-web@",
                 "https://raw.githubusercontent.com/hexgrad/misaki/")
LANG_RE = re.compile(r"[a-z]{2}(-[A-Za-z]{2,4})?|my-language")


def _language(p) -> dict | None:
    """A translation file: {"name", "text": {English: translation}}. Text only; the page puts it in as text, never HTML."""
    try:
        d = json.loads(p.read_bytes()[:500_000].decode("utf-8-sig"))
        text = {str(k)[:300]: v[:300] for k, v in d["text"].items() if isinstance(v, str)}
        return {"name": str(d.get("name") or p.stem)[:40], "text": text}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _number(v) -> float | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


class FeatureMixin:
    def init_features(self):
        self.craft_data = CraftData(self.root / "craft_data.json")
        self.starmap_data = StarmapData(self.root / "starmap_data.json")
        self.quantum_book = QuantumBook(self.root / "quantum.json")
        self._starmap: tuple | None = None
        self.industry = Industry(self.root / "industry.json")
        self.uex = UexPrices(self.root)
        self.landing_log = JsonLog(self.root / "landings.json", 400)
        self.death_log = JsonLog(self.root / "death_cards.json", 300)
        self.marks = JsonLog(self.root / "moments.json", 200)
        self.landings = LandingWatcher(self._landing)
        self.voice = VoiceControl(self.settings, self.actions.press, self._voice_note)      # reached only from the talk key
        self._voice_key: Hotkey | None = None
        self.mqtt = MqttPublisher(self.stop_event, self._mqtt_config, self._live_view)
        self.voice_pack = AiPack(self.root / "voice", load_manifest(resource_path("app", "data", "voice_model.json")), sources=VOICE_SOURCES)
        self.studio = Studio(self.root / "studio", load_manifest(resource_path("app", "data", "studio_model.json")), playing=lambda: bool(self.state.game_running))
        self._studio_made: tuple = (None, {})
        self.mind = ShipMind(self.root / "shipmind.json", self._ship_facts, lambda r: self.broadcaster.send("ship_says", r), self._mind_config)
        self.school = School(self.root / "school.json", lambda m: self.broadcaster.send("medal", m))
        self.planet_data = PlanetData(self.root / "planet_data.json")
        self.planets = Tracker(self.planet_data, PlanetBook(self.root / "planet_maps.json"), lambda: bool(self.settings.get("planet_track")))
        self.mining_ledger.on_scan = self._rock_note
        self.standing = Standing(self.root / "standing.json", StandingData(self.root / "standing_data.json"))
        self.craft_book = CraftBook(self.root / "craft_plan.json")
        self.ranges = RangeBook(self.root / "qt_range.json")
        self.mem = MemoryWatch()
        self.themes_dir = self.root / "themes"
        self.state.timers_view = self.industry.timers

    def start_features(self):
        self.mqtt.start()
        self.studio.start()
        threading.Thread(target=self._remember_loop, name="voice-memories", daemon=True).start()
        self.sync_voice_key()

    def scan_done(self):
        """The old logs are indexed: blueprints they name that the app never saw arrive join the collection."""
        with self.servers.lock:
            found = [b for f in self.servers.files.values() for b in (f.get("career") or {}).get("blueprints") or []]
        for ts, name in sorted(found, key=lambda b: b[0] or ""):
            self.store.add_blueprint({"ts": ts, "name": name, "contract": None, "location": None})
        self._mark_dirty()

    # ---------------------------------------------------------------- telemetry hooks (this PC only)
    def _live_view(self) -> dict | None:
        t = self.telemetry
        return t.view if t.live else None

    def _telemetry_full(self, now: float, view: dict):
        landings = getattr(self, "landings", None)
        if landings is not None:
            landings.feed(now, view)
            self.school.feed(now, view)
            self.mind.feed(now, view)
            self.ranges.feed(view)
            sh = view.get("ship")
            full = self.ranges.full(sh.get("class")) if sh else None
            if full and sh.get("fuel_q") is not None:
                sh["qt_range"] = round(full * sh["fuel_q"] / 100, 1)
            self.planets.feed(now, view)
            if self.planets.goal:
                view["guide"] = self.planets.guide((view.get("ship") or {}).get("heading"))

    def _landing(self, rec: dict):
        before = self.landing_log.list()
        ghost = ghost_of(before, rec["ship"], rec["place"])
        if ghost:
            rec["vs"] = compare(rec, ghost)
        self.landing_log.add(rec)
        now = rec["t"] / 1000
        self.school.landing(rec, before, now)
        self.broadcaster.send("landing", {k: rec.get(k) for k in ("t", "ship", "place", "sink", "slide", "grade", "gear", "vs")})
        self.mind.landed(now, rec, rec.get("ship_class") or "", rec["ship"] or "")

    # ---------------------------------------------------------------- the ship that remembers you (docs/ship-voice.md)
    def _mind_config(self) -> dict:
        s = self.settings
        return {"on": bool(s.get("ship_talk")), "how": s.get("ship_talk_how") or "normal", "you": s.get("ship_talk_you") or "Captain",
                "voices": s.get("ship_voices") or {}, "made": self._made}

    def _studio_voice(self, cls: str) -> str:
        """The studio voice this ship speaks with, "" for the quick one."""
        own = clean_voice(cls, (self.settings.get("ship_voices") or {}).get(cls)).get("pack")
        return "" if own == "quick" else own or self.settings.get("ship_voice_default") or ""

    def _made(self, cls: str):
        """The remarks that are ready for this ship, or None when it has no studio voice and any line will do."""
        vid = self._studio_voice(cls)
        return set(self.studio.lines(vid)["texts"]) if vid and self.studio.voice(vid) else None

    def remember_ahead(self) -> int:
        """Makes what your ships might say with your history as it stands now. Only while the game isn't running."""
        if not self.settings.get("ship_talk") or not self.studio.engine.ready() or self.state.game_running:
            return 0
        with self.servers.lock:
            rows = merge_ships([[v for f in self.servers.used_files() for v in f.get("ships", [])] + self.servers.live_ships.result()])
        rows.sort(key=lambda r: r["last"] or "", reverse=True)                # the ones you flew last
        n, you = 0, self.settings.get("ship_talk_you") or "Captain"
        speak = [r for r in rows if self._studio_voice(r["class"])][:6]
        for v in self.studio.voices() if rows else []:                       # a ship that changed its voice leaves no remarks behind
            self.studio.forget(v["id"], {r["class"] for r in speak if self._studio_voice(r["class"]) == v["id"]})
        for r in speak:
            who = clean_voice(r["class"], (self.settings.get("ship_voices") or {}).get(r["class"]))["who"]
            lines = could_say(self._ship_facts(r["class"], r["ship"]), who, you)
            n += self.studio.remember(self._studio_voice(r["class"]), [(t, MOOD[who]) for t in lines], r["class"])
        return n

    def _remember_loop(self):
        """Once after the start, after each time you've played, and once a day."""
        last, was, day = 0.0, False, None
        while not self.stop_event.wait(20):
            on, today = bool(self.state.game_running), time.strftime("%Y-%m-%d")
            if (was and not on) or day != today:
                last, day = time.time() + 40, today
            was = on
            if last and time.time() > last and not on and "scanning" not in str(self.servers.scan_status):
                last = 0.0
                try:
                    self.remember_ahead()
                except Exception:  # noqa: BLE001 - a voice extra must never take the app down
                    log.exception("making remarks ahead of time failed")

    def studio_act(self, b: dict) -> dict:
        """POST /api/studio: the voice studio's buttons."""
        st, do, vid = self.studio, b.get("do"), str(b.get("voice") or "")
        try:
            if do == "download":
                return st.engine.pack.download(st.engine.mid)
            if do == "stop_download":
                return st.engine.pack.cancel()
            if do == "remove":
                st.cancel()
                return st.engine.remove()
            if do == "cancel":
                st.cancel()
                return {"ok": True}
            if do in ("takes", "render", "line", "try") and not st.engine.ready():
                raise ValueError("Download the studio first.")
            if do == "takes":
                st.make_takes(str(b.get("desc") or ""))
            elif do == "use":
                return {"ok": True, "voice": st.use_take(str(b.get("f") or ""), str(b.get("name") or ""))["id"]}
            elif do == "edit":
                st.edit(vid, b.get("name"), b.get("phrases"), b.get("act"))
            elif do == "render":
                return {"ok": True, "n": st.render(vid)}
            elif do == "line":
                return {"ok": True, "n": st.render(vid, str(b.get("f") or ""))}
            elif do == "try":
                return {"ok": True, "f": st.try_line(vid, str(b.get("text") or ""), str(b.get("how") or ""))}
            elif do == "memories":
                if self.state.game_running:
                    raise ValueError("Star Citizen is running. This waits until you've stopped playing.")
                return {"ok": True, "n": self.remember_ahead()}
            elif do == "delete":
                for i in [str(x) for x in b["voices"]][:200] if isinstance(b.get("voices"), list) else [vid]:
                    st.delete(i)
            elif do == "delete_lines":
                st.delete_lines(vid)
            elif do == "forget":
                st.forget(vid)
            elif do == "drop_take":
                st.drop_take(str(b.get("f") or ""))
            elif do == "clean":
                if st.now or not st.jobs.empty():
                    raise ValueError("Wait until it has finished making lines.")
                st.clean()
            elif do == "delete_shared":
                st.delete_shared()
            elif do == "export":
                p = st.export(vid)
                self.open_folder("studio_shared")
                return {"ok": True, "file": p.name}
            elif do == "packs":
                st.base.mkdir(parents=True, exist_ok=True)
                got = st.load_packs()
                if not got:
                    self.open_folder("studio")
                return {"ok": True, "got": got, "folder": str(st.base)}
            else:
                return {"ok": False, "error": "unknown action"}
        except (ValueError, OSError) as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True}

    def _ship_facts(self, cls: str, name: str) -> dict:
        """What this ship can remember: your own logs, landings and wallet, nothing else."""
        with self.servers.lock:
            files = self.servers.used_files()
            old = merge_ships([[v for f in files for v in f.get("ships", [])]])
            chunks = [f.get("career") or {} for f in files]
        c = self.career_info()
        been: dict[str, int] = {}
        for x in chunks:
            for p in {place_name(p) for p in (x.get("places") or {})}:
                been[p] = been.get(p, 0) + 1
        deaths = [{**d, "place": place_name(d["place"]) if d.get("place") else None} for d in c["deaths"]]
        return facts(cls, name, utc_now(), old, deaths, list(been.items()), c["worth"], self.landing_log.list())

    def ship_voice_info(self) -> dict:
        """GET /api/ship_voice: the download, the voices to mix, and your ships with how each one sounds."""
        with self.servers.lock:
            vs = [v for f in self.servers.used_files() for v in f.get("ships", [])] + self.servers.live_ships.result()
            cur = (self.servers.live_ships.current() or {}).get("class")
        sh = (self._live_view() or {}).get("ship") or {}
        mine = {r["class"]: r["ship"] for r in merge_ships([vs])[:60]}
        cur = sh.get("class") or cur
        names = {k: v["n"] for k, v in (self.ship_data.data.get("ships") or {}).items()}
        if cur and cur not in mine:
            mine[cur] = names.get(cur) or sh.get("name") or cur
        own = self.settings.get("ship_voices") or {}
        for k in own:
            mine.setdefault(k, names.get(k, k))
        return {"pack": self.voice_pack.status(), "voices": VOICES, "current": cur, "ships": mine, "all": names,
                "sound": {k: clean_voice(k, own.get(k)) for k in mine}, "own": sorted(own)}

    def ship_voice_act(self, b: dict) -> dict:
        a, mid = b.get("action"), next(iter(self.voice_pack.models), "")
        if a == "download":
            return self.voice_pack.download(mid)
        if a == "cancel":
            return self.voice_pack.cancel()
        if a == "remove":
            return self.voice_pack.remove(mid)
        cls = str(b.get("ship") or "")
        if a == "sample":
            v = clean_voice(cls, b.get("voice"))
            return {"ok": True, "text": sample(cls, v, self.settings.get("ship_talk_you") or "Captain")}
        if a == "default":
            return {"ok": True, "voice": default_voice(cls)}
        if a == "memory":                       # what this ship would say, for trying it out on the ground
            from .shipmind import LINES, fill, remarks
            f = self._ship_facts(cls, str(b.get("name") or ""))
            v = clean_voice(cls, b.get("voice"))
            you = self.settings.get("ship_talk_you") or "Captain"
            return {"ok": True, "lines": [fill(LINES[k][v["who"]][0], n, you) for k, n in remarks("board", f, {})]}
        return {"ok": False, "error": "unknown action"}

    # ---------------------------------------------------------------- your ghost and flight school (docs/flight-school.md)
    def school_info(self, ship: str = "", place: str = "") -> dict:
        """GET /api/school?ship=&place=: the drills, and the landing to beat in that ship."""
        g = ghost_of(self.landing_log.list(), ship, place or None) if ship else None
        return {"drills": self.school.info(), "beats": self.school.beats,
                "ghost": {k: g.get(k) for k in ("t", "ship", "place", "sink", "grade", "trace")} if g else None}

    def school_stop(self, b: dict) -> dict:
        """POST /api/school: how close a planned jump was ended to its mark (the Quantum tab's guide)."""
        try:
            off = abs(float(b.get("off")))
        except (TypeError, ValueError):
            return {"ok": False}
        view = self._live_view() or {}
        if not view.get("ship") or not off < 50:
            return {"ok": False}
        return {"ok": True, "best": self.school.record("stop", off, view["ship"].get("name"), time.time())}

    def _telemetry_death(self, card: dict, view: dict):
        """Keeps what a death looked like, for the patterns on the Career tab."""
        pts = card.get("trail") or []
        ships = [p for p in pts if p.get("ship")]
        hits = [p for p in ships if p.get("hit")]
        in_ship = bool(ships) and pts[-1]["t"] - ships[-1]["t"] < 3
        self.death_log.add({"t": card["t"], "clues": card.get("clues") or [], "in_ship": in_ship,
                            "ship": ships[-1]["ship"] if in_ship else None, "place": pts[-1].get("where") if pts else None,
                            "shields": ships[-1].get("shld") if in_ship else None,
                            "fire": hits[-1]["hit"] if in_ship and hits else None,
                            "side": hits[-1].get("from") if in_ship and hits else None})

    # ---------------------------------------------------------------- voice
    def sync_voice_key(self):
        want = (self.settings.get("voice_key") or "") if IS_WINDOWS and self.settings.get("voice_control") else ""
        if self._voice_key and self._voice_key.text == want:
            return
        if self._voice_key:
            self._voice_key.stop()
            self._voice_key = None
        if want and parse_hotkey(want):
            self._voice_key = Hotkey(want, self.voice.on_press)
            self._voice_key.start()

    def _voice_note(self, note: dict):
        self.broadcaster.send("voice", note)

    def voice_info(self) -> dict:
        """GET /api/voice: can it listen, and what can be said."""
        table = phrases_for(self.settings.get("voice_phrases"))
        return {"problem": available() if IS_WINDOWS else "Windows only", "phrases": sorted(table.items()), "last": self.voice.last}

    # ---------------------------------------------------------------- hardware
    def _mqtt_config(self) -> dict:
        s = self.settings
        return {"on": bool(s.get("mqtt_on")), "host": s.get("mqtt_host") or "", "port": s.get("mqtt_port") or 1883,
                "user": s.get("mqtt_user") or "", "password": s.get("mqtt_password") or ""}

    def links_info(self) -> dict:
        return {"mqtt": self.mqtt.status}

    # ---------------------------------------------------------------- industry
    def _places(self) -> Places:
        d = self.craft_data.data
        if getattr(self, "_places_of", None) is not d:
            self._places_of, self._places_obj = d, Places(d.get("places") or {})
        return self._places_obj

    def industry_info(self, q: dict) -> dict:
        """GET /api/industry: hauling lots and the plan, timers and the savings goal."""
        self.craft_data.refresh_later()
        with self.state.lock:
            contracts, seen = [], set()
            for k in self.state.contract_order:
                c = self.state.contracts[k]
                if id(c) not in seen:
                    seen.add(id(c))
                    contracts.append({"name": c["name"], "status": c["status"], "objectives": list(c["objectives"])})
        lots = self.industry.lots(lots_from_contracts(contracts))
        cls = (self._current_ship_class() or "").lower()
        ship = next((s for c, s in self.ship_data.data.get("ships", {}).items() if c.lower() == cls), {})
        try:
            cap = int(q["scu"]) if q.get("scu") else int(ship.get("cargo") or 0) or None
        except ValueError:
            cap = None
        places = self._places()
        return {"lots": lots, "plan": plan(lots, places, q.get("start") or None, cap), "ship": ship.get("n"),
                "timers": self.industry.timers(), "goal": self.industry.d["goal"],
                "places": sorted(v[0] for v in places.by.values()), "balance": (self.wallet_ledger.latest() or {}).get("value")}

    def industry_act(self, body: dict) -> dict:
        r = self.industry.act(str(body.get("action") or ""), body)
        if r["ok"]:
            self._mark_dirty()                    # timers travel in the snapshot
        return r

    def trade_info(self, q: dict) -> dict:
        """GET /api/trade: the best runs from UEX's prices. Asks UEX only when the player opens or refreshes the page."""
        d = self.uex.commodities()
        if not d:
            return {"ok": False, "error": self.uex.error or "no prices yet"}

        def num(k, lo, hi, default):
            try:
                return max(lo, min(hi, int(float(q.get(k) or default))))
            except (ValueError, OverflowError):
                return default
        rows = routes(d, num("scu", 1, 100000, 46), num("budget", 0, 10 ** 11, 0) or None, q.get("system") or "",
                      q.get("start") or "", q.get("illegal") != "1", q.get("same") == "1")
        return {"ok": True, "routes": rows, "at": d["at"], "error": self.uex.error,
                "systems": sorted({t[1] for t in d["terminals"].values() if t[1]})}

    def trade_rounds(self, q: dict) -> dict:
        """GET /api/trade_rounds: the best there-and-back pairs, from the same prices."""
        d = self.uex.commodities()
        if not d:
            return {"ok": False, "error": self.uex.error or "no prices yet"}
        try:
            scu, budget = max(1, min(100000, int(float(q.get("scu") or 46)))), max(0, min(10 ** 11, int(float(q.get("budget") or 0))))
        except (ValueError, OverflowError):
            return {"ok": False, "error": "hold and money are numbers"}
        return {"ok": True, "at": d["at"], "error": self.uex.error,
                "trips": round_trips(d, scu, budget or None, q.get("system") or "", q.get("start") or "", q.get("illegal") != "1", q.get("same") == "1")}

    def trade_runs(self) -> dict:
        """GET /api/trade_runs: what your own cargo runs earned, from your logs and balance."""
        w = self.wallet_ledger.between(0.0, float("inf"))
        return runs(self.servers.economy_chunks(), w["readings"], self.craft_data.data.get("goods") or {}, place_name)

    # ---------------------------------------------------------------- planets, standing, crafting, memory, backup
    def _log_places(self) -> list:
        """The storages you opened, from every log. The old logs are only added up again when there are more of them."""
        key = self.servers.files_key()
        if getattr(self, "_places_key", None) != key:
            self._places_key, self._places_old = key, self._places_of_logs([f.get("career") or {} for f in list(self.servers.files.values())])
        with self.servers.lock:
            live = self.servers.live_career.result()
        return self._places_old[1] + ([] if live.get("first") in self._places_old[0] else self._places_of_logs([live])[1])

    @staticmethod
    def _places_of_logs(chunks) -> tuple:
        seen, out = set(), []
        for c in chunks:
            if c.get("first") and c["first"] not in seen:
                seen.add(c["first"])
                out += [(p, n, ts_epoch(c["last"])) for p, n in (c.get("places") or {}).items()]
        return seen, out

    def _rock_note(self, scan: dict):
        """A rock you scanned goes on your planet map, when the app knows where you are."""
        h = self.planets.here() if self.settings.get("planet_track") else None
        if h and h["at"] and (h["off"] or 99) <= 25:
            text = scan.get("rock") or "Rock"
            if isinstance(scan.get("mass"), (int, float)):
                text += f", {scan['mass']:,.0f} kg"
            self.planets.note(text, time.time(), "rock")

    def planets_info(self, body: str = "") -> dict:
        """GET /api/planets?body=: every planet and moon with how much of it you've seen, and one of them in full."""
        self.planet_data.refresh_later()
        v = self.planets.visits(self._log_places())
        view = self._live_view() or {}
        now_on = self.planets.find((view.get("me") or {}).get("where") or [])[0] or self.planets.body_id
        rows = self.planets.summary(v)
        if body not in {r["id"] for r in rows}:
            body = now_on or max(rows, key=lambda r: (r["seen"], r["pct"]), default={"id": ""})["id"]
        name = (self.planet_data.data["bodies"].get(body) or {}).get("n")
        d = self.planets.detail(body, v, time.time())
        if d:
            slug = self.mining_data.place_for(name)
            d["ores"] = [{"o": x["label"], "how": x["group"], "sig": x["sig"], "ground": x.get("ground")} for x in self.mining_data.chart(slug)
                         if x["group"] in ("Ship Mining", "Vehicle Mining", "FPS Mining")]
        return {"on": bool(self.settings.get("planet_track")), "live": bool(view), "now_on": now_on, "version": self.planet_data.version, "bodies": rows, "body": d,
                "guide": self.planets.guide()}

    def planets_act(self, b: dict) -> dict:
        """POST /api/planets: {do: paste | note | unnote | forget}. Turning the tracking on is a setting."""
        do, k = b.get("do"), str(b.get("body") or "")
        if do == "paste":
            return self.planets.paste(str(b.get("text") or "")[:400], time.time())
        if do == "here":                                     # you say where you are: a place you picked, or a spot on the map
            view = self._live_view() or {}
            on = self.planets.find((view.get("me") or {}).get("where") or [])[0]
            row = self.planets.by_id(str(b.get("id") or ""))
            body = row[0] if row else k
            if on != body:
                return {"ok": False, "error": "The game doesn't say you're on this one right now."}
            if row:
                return {"ok": self.planets.im_here(body, (row[1][3], row[1][4]))}
            try:
                at = (max(-90.0, min(90.0, float(b["lat"]))), (float(b["lon"]) + 180) % 360 - 180)
            except (KeyError, TypeError, ValueError):
                return {"ok": False, "error": "no spot picked"}
            return {"ok": self.planets.im_here(body, at, 20)}
        if do == "go":                                       # a place you picked, or a spot on the map. Only shows and says the way
            row = self.planets.by_id(str(b.get("id") or ""))
            if row:
                body, p = row
                seen = self.planets.visits(self._log_places()).get(body, {})
                if p[5] and p[0] not in seen:
                    return {"ok": False, "error": "You haven't been there yet."}
                return {"ok": self.planets.go(body, (p[3], p[4]), p[1], p[0])}
            try:
                at = (max(-90.0, min(90.0, float(b["lat"]))), (float(b["lon"]) + 180) % 360 - 180)
            except (KeyError, TypeError, ValueError):
                return {"ok": False, "error": "no spot picked"}
            return {"ok": self.planets.go(k, at, str(b.get("text") or "").strip() or "the spot you picked")}
        if do == "stop":
            self.planets.goal = None
            return {"ok": True}
        if do == "note":
            try:
                at = (max(-90.0, min(90.0, float(b["lat"]))), (float(b["lon"]) + 180) % 360 - 180)
            except (KeyError, TypeError, ValueError):
                return {"ok": False, "error": "no spot picked"}
            text = str(b.get("text") or "").strip()
            return {"ok": bool(text) and self.planets.note(text, time.time(), "note", at, k)}
        if do in ("unnote", "forget"):
            try:
                self.planets.forget("note" if do == "unnote" else "body", k, int(b.get("i", -1)))
            except (TypeError, ValueError):
                return {"ok": False}
            return {"ok": True}
        return {"ok": False, "error": "unknown action"}

    def daylight_here(self) -> dict:
        """GET /api/daylight: sunset or sunrise where you are. Shown on your own pages only."""
        view = self._live_view() or {}
        k, place = self.planets.find((view.get("me") or {}).get("where") or [])
        if not k:
            return {"ok": False}
        h = self.planets.here() or {}
        at = h.get("at") if h.get("body") == k else None
        at = at or ((place[3], place[4]) if place else None)
        b = self.planet_data.data["bodies"][k]
        s = daylight(b, at, time.time()) if at else None
        return {"ok": bool(s), "body": b["n"], "place": place[1] if place else None, **(s or {})}

    def standing_info(self) -> dict:
        """GET /api/standing"""
        self.standing.data.refresh_later()
        with self.servers.lock:
            done = [d for f in self.servers.files.values() for d in (f.get("career") or {}).get("done") or []] + list(self.servers.live_career.done)
        return self.standing.view(done)

    def standing_act(self, b: dict) -> dict:
        return {"ok": self.standing.put(str(b.get("key") or ""), b.get("value"))}

    def craft_plan_info(self, q: dict) -> dict:
        """GET /api/craft_plan?system="""
        c = self.craft_book
        return {**craft_plan(c.picks, c.have, self.craft_data.data.get("blueprints") or {}, self.mining_data, str(q.get("system") or "")), "picks": c.picks}

    def craft_plan_act(self, b: dict) -> dict:
        return {"ok": self.craft_book.act(b, self.craft_data.data.get("blueprints") or {})}

    def watch_memory(self, sample: dict):
        """Every sample of the game's process. Quiet in a fight: nobody can restart then anyway."""
        if not self.settings.get("mem_watch") or getattr(self, "mem", None) is None or self.clips.fight_active:
            return
        text = self.mem.feed(sample["t"], sample["ram_mb"], system_memory())
        if self.mem.info:
            sample["mem"] = self.mem.info
        if text:
            self.broadcaster.send("memory", {"text": text, **(self.mem.info or {})})

    def backup_act(self, b: dict) -> dict:
        """POST /api/backup: {do: list | make | look | restore}."""
        folder, do = self.root / "backups", b.get("do")
        name = str(b.get("name") or "")
        try:
            if do == "make":
                return {"ok": True, "name": backup.make(self.root, folder).name, "folder": str(folder)}
            if do == "list":
                folder.mkdir(parents=True, exist_ok=True)
                return {"ok": True, "folder": str(folder), "files": [{"name": p.name, "mb": round(p.stat().st_size / 1e6, 1), "t": int(p.stat().st_mtime * 1000)}
                                                                     for p in sorted(folder.glob("*.zip"), key=lambda p: -p.stat().st_mtime)[:30]]}
            p = next((p for p in folder.glob("*.zip") if p.name == name), None)
            if p is None:
                return {"ok": False, "error": "That backup isn't in the folder."}
            if do == "look":
                return {"ok": True, **{k: v for k, v in backup.look(p).items() if k != "names"}}
            if do == "restore":
                backup.stage(p, self.root)
                return {"ok": True}
        except Exception as e:  # noqa: BLE001 - a damaged zip, no room, no rights
            log.info("backup: %s", e)
            return {"ok": False, "error": f"That didn't work ({e})."}
        return {"ok": False, "error": "unknown action"}

    def rock_info(self, q: dict) -> dict:
        """GET /api/rock: which laser heads break a rock of this mass and resistance."""
        try:
            mass, res = float(q.get("mass") or 0), float(q.get("res") or 0)
        except ValueError:
            return {"ok": False, "error": "mass and resistance are numbers"}
        if not 0 < mass < 1e7 or not 0 <= res <= 100:
            return {"ok": False, "error": "mass above 0, resistance 0-100%"}
        m = self.craft_data.data.get("mining") or {}
        return {"ok": True, "lasers": can_break(mass, res, m), "modules": sorted(m.get("modules", {}).values(), key=lambda x: x["n"])}

    def _item_name(self, cls: str) -> str | None:
        return self.craft_data.item_name(cls) or self.ship_data.item_name(cls)

    def items_info(self) -> dict:
        """GET /api/items: where your things were last put, from the logs of the patch you're playing."""
        with self.servers.lock:
            logs = [(patch_of(f.get("branch")), f.get("items"))
                    for f in sorted(self.servers.files.values(), key=lambda f: f.get("mtime") or 0)]
            live = self.servers.live_items
            logs.append((patch_of(live.branch), live.result()))
            chunks, patch = patch_chunks(logs, patch_of(self.servers.current_build.get("branch")))
        d = merge_items(chunks, self._item_name, self.industry.d["items_since"])
        return {**d, "patch": patch, "since": self.industry.d["items_since"], "scan": self.servers.scan_status}

    def you_info(self) -> dict:
        """GET /api/you: what you have on, what you moved since you spawned, and what's stored where. All from the log.
        The game never lists your pockets or your backpack, so the page can't either."""
        with self.servers.lock:
            live = self.servers.live_items.result()
            here = self.servers.live_items.here
        with self.state.lock:
            worn = self.state.loadout.view(self.servers.prices())
        for g in worn["groups"]:
            for i in g["items"]:
                i["name"] = self._item_name(i["item"]) or i["name"]
        items, places = self.items_info(), {}
        for p in items["places"]:
            places[p["id"]] = p["name"]
        for pid, raw in live["places"].items():
            places.setdefault(pid, place_name(raw))
        since = ts_epoch(worn["since"]) if worn["since"] else 0.0
        moves = [{"ts": ts, "name": self._item_name(c) or pretty_item(c), "n": abs(n), "put": n > 0, "place": places.get(pid)}
                 for ts, pid, c, n in live["moves"] if worn["since"] and ts_epoch(ts) >= since]
        return {"worn": worn, "moves": moves[::-1][:30], "here": here, "here_name": places.get(here) if here else None,
                "places": items["places"], "patch": items["patch"], "first": items["since"] or items["first"]}

    def regear_info(self, prices: bool) -> dict:
        """GET /api/regear: what you had on when you last died (or have on now), and where to buy it again."""
        with self.state.lock:
            died = next((d for d in reversed(self.state.deaths) if d.get("gear")), None)
            items = list(died["gear"]) if died else [i["item"] for i in self.state.loadout.items]
        paid = self.servers.prices()
        shops = (self.uex.items() or {}).get("best", {}) if prices else {}
        rows: dict[str, dict] = {}
        for c in items:
            name = self._item_name(c) or pretty_item(c)
            r = rows.setdefault(name, {"name": name, "n": 0, "paid": paid.get(c.lower()), "shop": shops.get(name.lower())})
            r["n"] += 1
        out = sorted(rows.values(), key=lambda r: r["name"].lower())
        return {"from": "death" if died else "now", "ts": died["ts"] if died else None, "items": out,
                "error": self.uex.error if prices else "",
                "total": round(sum((r["shop"][0] if r["shop"] else r["paid"] or 0) * r["n"] for r in out)),
                "missing": sum(1 for r in out if not r["shop"] and not r["paid"])}

    # ---------------------------------------------------------------- career
    def career_info(self) -> dict:
        """GET /api/career: every log you have, added up."""
        with self.servers.lock:
            files = self.servers.used_files()
            chunks = [f.get("career") or {} for f in files] + [self.servers.live_career.result()]
            visits = self.servers._all_visits()
            vehicles = [v for f in files for v in f.get("ships", [])] + self.servers.live_ships.result()
        d = merge_career(chunks, visits, merge_ships([vehicles]), place_name)
        eco = summarize(self.servers.economy_chunks(), 0.0, float("inf"), max_rows=5000,
                        wallet=self.wallet_ledger.between(0.0, float("inf")))
        income = [{"ts": i["ts"], "amount": i["amount"]} for i in (eco["wallet"].get("items") or []) if i["kind"] == "income"]
        income += [{"ts": p["ts"], "amount": p["price"]} for p in eco["purchases"] if p.get("kind") == "sell"]
        costs = [{"ship": s["ship"], "amount": s["claim_cost"]} for s in eco.get("ships") or [] if s.get("claim_cost")]
        uniq = list({v["id"]: v for v in vehicles}.values())
        lands, marks, cards = self.landing_log.list(), self.marks.list(), self.death_log.list()
        return {**d, "worth": ship_worth(uniq, income, costs),
                "landings": [{k: v for k, v in x.items() if k != "trace"} for x in lands[::-1][:100]],
                "last_landing": lands[-1] if lands else None, "patterns": death_patterns(cards), "cards": cards[::-1][:50],
                "marks": marks[::-1][:50], "game": self.state.system.get("branch") or "", "scan": self.servers.scan_status}

    def career_act(self, body: dict) -> dict:
        a = body.get("action")
        if a == "mark":
            self.marks.add({"t": int(time.time() * 1000), "note": " ".join(str(body.get("note") or "").split())[:200],
                            "ship": self._current_ship_class(), "server": (self.servers.current_info() or {}).get("short"),
                            "place": self.state.location.get("jurisdiction")})
        elif a == "clear_marks":
            self.marks.clear()
        elif a == "draft":
            p = next((p for p in self.career_info()["problems"] if p["ts"] == body.get("ts")), None)
            return {"ok": bool(p), "text": issue_draft(p, self.state.system.get("branch") or "") if p else ""}
        else:
            return {"ok": False, "error": "unknown action"}
        return {"ok": True}

    def recap(self) -> dict:
        """GET /api/recap: the last session on one page - time, money, fights, landings, blueprints and its clips."""
        first = self.servers.live_first_ts
        lo = ts_epoch(first) if first else self.started
        with self.servers.lock:
            car = self.servers.live_career.result()
            ships = [r for r in merge_ships([self.servers.live_ships.result()]) if r["seconds"]]
            visits = list(self.servers.live.visits)
            cur = self.servers.live.current()
        secs = sum(max(0.0, ts_epoch(v.get("end") or v["start"]) - ts_epoch(v["start"])) for v in visits + ([cur] if cur else []))
        eco = self.economy("session")
        with self.state.lock:
            kills = sum(1 for k in self.state.kills if k.get("mine"))
            bps = [b["name"] for b in self.state.session_blueprints]
        end = ts_epoch(car["last"]) if car["last"] else time.time()
        lands = [x for x in self.landing_log.list() if lo <= x["t"] / 1000 <= end + 300]
        best = min(lands, key=lambda x: x["sink"], default=None)
        folder = self.clips.folder()
        clips = [c for c in (list_videos(folder) if folder else []) if lo <= datetime.fromisoformat(c["mtime"]).timestamp() <= end + 900][:24]
        cards = [c for c in self.death_log.list() if lo <= c["t"] / 1000 <= end + 300]
        return {"start": first, "minutes": round(secs / 60), "counts": car["c"],
                "ships": [[s["ship"], round(s["seconds"] / 60)] for s in ships[:6]], "net": eco.get("net"), "spent": eco.get("spent"),
                "income": (eco.get("income_unlogged") or 0) + (eco.get("sold") or 0) + (eco.get("received") or 0),
                "kills": kills, "blueprints": bps, "landings": len(lands), "clips": clips,
                "best": {k: best[k] for k in ("grade", "sink", "ship", "place")} if best else None,
                "deaths": [c["clues"][:1] for c in cards], "at": datetime.now(timezone.utc).isoformat()}

    # ---------------------------------------------------------------- quantum planner (docs/quantum.md, this PC only)
    def starmap(self) -> Starmap:
        d = self.starmap_data.data
        if self._starmap is None or self._starmap[0] is not d:
            self._starmap = (d, Starmap(d))
        return self._starmap[1]

    def _drives(self) -> list[dict]:
        """Ships with their stock drive: speed in Mm/s, and how far a full tank goes in Gm."""
        d, out = self.ship_data.data, []
        for cls, s in (d.get("ships") or {}).items():
            q = next((d["items"].get(x.get("i")) for x in s.get("slots") or [] if x["k"] == "qd"), None)
            if q and q.get("qspd"):
                own = getattr(self, "ranges", None) and self.ranges.full(cls)
                out.append({"c": cls, "n": s["n"], "speed": q["qspd"], "own": bool(own),
                            "range": own or (round(s["qfuel"] / q["fuel"], 1) if q.get("fuel") and s.get("qfuel") else None)})
        return sorted(out, key=lambda x: x["n"])

    def quantum_here(self) -> dict | None:
        """Where you are, as far as the starmap goes: the game's own telemetry when it's on, else the log's last arrival."""
        view = self._live_view() or {}
        hit = self.starmap().where((view.get("me") or {}).get("where") or [])
        place = self._place_now() if not hit else None
        if place:
            for s in self.starmap().systems:
                p = self.starmap().find(s, place)
                if p:
                    hit = (s, p)
                    break
        return {"system": hit[0], "place": hit[1].name} if hit else None

    def quantum_info(self) -> dict:
        """GET /api/quantum"""
        self.starmap_data.refresh_later()
        sm = self.starmap()
        with self.servers.lock:
            flying = (self.servers.live_ships.current() or {}).get("class")
        return {"game_version": self.starmap_data.version, "here": self.quantum_here(), "flying": flying, "ships": self._drives(),
                "zones": self.quantum_book.zones, "spots": self.quantum_book.spots,
                "systems": {s: [{"n": p.name, "k": p.kind, "x": round(p.pos[0], 4), "y": round(p.pos[1], 4), "z": round(p.pos[2], 4), "m": p.major}
                                for p in ps] for s, ps in sm.systems.items()}}

    def quantum_act(self, b: dict) -> dict:
        """POST /api/quantum: {do: reach | around | quiet | route | after | snare | lanes | keep}. Plans only; nothing reaches the game."""
        sm, do = self.starmap(), str(b.get("do") or "")
        if do == "keep":
            self.quantum_book.keep(b.get("zones"), b.get("spots"))
            return {"ok": True, "zones": self.quantum_book.zones, "spots": self.quantum_book.spots}
        system = str(b.get("system") or "")
        if system not in sm.systems:
            return {"ok": False, "error": "Pick a system first."}

        def point(v, sy=system):
            if not isinstance(v, dict):
                return None
            if v.get("place"):
                p = sm.find(sy, str(v["place"]))
                return p.pos if p else None
            try:
                xyz = tuple(float(v.get(k) or 0) for k in "xyz")
            except (TypeError, ValueError):
                return None
            return xyz if all(abs(c) < 500 for c in xyz) else None

        def legs(rows):
            out = []
            for r in rows[:8] if isinstance(rows, list) else []:
                p = sm.find(system, str(r.get("to") or "")) if isinstance(r, dict) else None
                if not p:
                    return None
                try:
                    out.append((p, None if r.get("left") in (None, "") else float(r["left"])))
                except (TypeError, ValueError):
                    return None
            return out

        if do == "lanes":
            return self._cargo_lanes(sm, system, b.get("scu"))
        if do == "snare":
            return self._snare(sm, system, b)
        start = point(b.get("start"))
        if not start:
            return {"ok": False, "error": "Say where you start: pick a place from the list."}
        drive = next((d for d in self._drives() if d["c"] == b.get("ship")), None)
        zones = self.quantum_book.active(sm, system)
        page = lambda jumps, sy=system, z=None: describe(sm, sy, jumps, zones if z is None else z, drive)     # noqa: E731
        if do == "reach":
            spot = point(b.get("spot"))
            if not spot:
                return {"ok": False, "error": "Click a spot on the map first."}
            found = reach(sm, system, start, spot, zones)
            ways = [{**page(w["jumps"]), "miss": round(w["miss"], 2), "slip": round(w["slip"], 2)} for w in found["ways"]]
            ways.sort(key=lambda w: (w.get("fuel") or 0) > 100)
            if not ways:
                return {"ok": True, "ways": [], "error": "No way there found from here. If a trouble area is in the way, switch it off or make it smaller."}
            return {"ok": True, "ways": ways, "count": len(ways[0]["jumps"]), "aim": dict(zip("xyz", found["aim"])), "moved": round(found["moved"], 1),
                    "near_only": ways[0]["miss"] > CLOSE}
        if do == "quiet":
            ways = [page(w["jumps"]) for w in quiet(sm, system, start, zones)]
            ways.sort(key=lambda w: (w.get("fuel") or 0) > 100)
            return {"ok": True, "ways": ways, "error": None if ways else "Nothing quiet within two jumps from here."}
        if do == "route":
            rows = legs(b.get("legs"))
            if not rows:
                return {"ok": False, "error": "Add a jump: pick where to jump toward."}
            return {"ok": True, "ways": [page(sm.route(system, start, rows))]}
        if do == "after":                                      # a stop came out a little off: the rest of the plan from there
            done, rest, spot = legs([b.get("done")]), legs(b.get("rest")), point(b.get("spot"))
            if not done or done[0][1] is None or rest is None:
                return {"ok": False, "error": "No stop to go on from."}
            jumps = after_stop(sm, system, start, done[0][0], done[0][1], rest, spot)
            r = {"ok": True, "jumps": page(jumps)["jumps"] if jumps else []}
            if spot and jumps:
                r["miss"] = round(dist(jumps[-1]["end"], spot), 2)
            return r
        if do == "around":
            goal = b.get("goal") if isinstance(b.get("goal"), dict) else {}
            to = str(goal.get("system") or system)
            path = system_path(sm, system, to) if to in sm.systems else None
            last = sm.find(to, str(goal.get("place") or "")) if path else None
            if not last:
                return {"ok": False, "error": "Pick where you want to go."}
            parts, at = [], start
            for i, sy in enumerate(path):
                end = last if i == len(path) - 1 else sm.find(sy, f"{path[i + 1]} Gateway")
                if dist(at, end.pos) < 0.5:
                    ways = {"direct": {"jumps": [sm.jump(sy, at, end, None)], "hits": []}, "ways": [], "inside": []}
                else:
                    ways = around(sm, sy, at, end, self.quantum_book.active(sm, sy))
                z = self.quantum_book.active(sm, sy)
                parts.append({"system": sy, "to": end.name, "inside": ways["inside"], "direct": {**page(ways["direct"]["jumps"], sy, z), "direct": True},
                              "ways": [{**page(w["jumps"], sy, z), "angle": round(w["angle"])} for w in ways["ways"]]})
                if i < len(path) - 1:
                    at = sm.find(path[i + 1], f"{sy} Gateway").pos
            return {"ok": True, "parts": parts}
        return {"ok": False, "error": "Unknown request."}

    def _snare(self, sm: Starmap, system: str, b: dict) -> dict:
        """Where to wait on the way to a place (app/snare.py). Positions only: nothing from the log or the telemetry goes in."""
        goal = sm.find(system, str(b.get("goal") or ""))
        names = b.get("from") if isinstance(b.get("from"), list) else []
        origins = list({p.name: p for p in (sm.find(system, str(n or "")) for n in names[:8]) if p and p is not goal and p.kind != "star"}.values())
        if not goal or goal.kind == "star" or not origins:
            return {"ok": False, "error": "Pick where the ships come from and where they're going."}
        left = _number(b.get("left"))
        if left is not None and not 0 < left < 500:
            return {"ok": False, "error": "The stop is a distance in Gm, like 0.5."}
        drive = next((d for d in self._drives() if d["c"] == b.get("ship")), None)
        p, ways = snare_plan(sm, system, origins, goal, left), []
        if p["shared"]:
            s = p["shared"]
            o = sm.find(system, s["toward"])
            ways.append({**describe(sm, system, [sm.jump(system, o.pos, goal, None)], [], drive),
                         "snare": {"shared": True, "from": s["from"], "toward": s["toward"], "out_km": int(s["out"] / KM)}})
        for o, x in p["lines"]:
            ways.append({**describe(sm, system, [x["jump"]], [], drive), "snare": {"from": [o.name], "catch_km": int(x["catch_km"]), "all": x["all"]}})
        return {"ok": True, "ways": ways, "goal": goal.name, "skipped": p["skipped"], "circles": p["circles"],
                "error": None if ways else "No snare here: " + "; ".join(f"{s['name']}: {s['why']}" for s in p["skipped"]) + "."}

    def _cargo_lanes(self, sm: Starmap, system: str, scu) -> dict:
        """The jumps well-paid cargo runs share, from UEX's public prices. Asked for on the player's click."""
        d = self.uex.commodities()
        if not d:
            return {"ok": False, "error": self.uex.error or "no prices yet"}
        bodies, on = self.planet_data.data["bodies"], {}
        for k, rows in self.planet_data.data["places"].items():
            for r in rows:
                on.setdefault((bodies[k]["s"], r[1].lower()), bodies[k]["n"])

        def where(t):                                         # a terminal: [name, system, planet]
            p = sm.find(t[1], t[0]) or sm.find(t[1], on.get((t[1], t[0].lower()))) or sm.find(t[1], t[2])
            return (t[1], p) if p else None
        hold = int(max(1, min(100000, _number(scu) or 696)))
        return {"ok": True, "scu": hold, "at": d["at"], "lanes": cargo_lanes(sm, routes(d, hold, legal=False, top=400), where, system)}

    # ---------------------------------------------------------------- languages (docs/languages.md)
    def languages(self) -> dict:
        """{code: name}: the bundled translations, and the player's own files in the data folder's "languages" folder.
        A file of your own with the same code wins, so a translation can be tried without building the app."""
        out = {}
        for folder in (resource_path("app", "static", "lang"), self.root / "languages"):
            for p in sorted(folder.glob("*.json")):
                d = _language(p)
                if d and LANG_RE.fullmatch(p.stem):
                    out[p.stem] = d["name"]
        return out

    def language_file(self, code: str) -> dict | None:
        if not LANG_RE.fullmatch(code or ""):
            return None
        return _language(self.root / "languages" / f"{code}.json") or _language(resource_path("app", "static", "lang", f"{code}.json"))

    def language_template(self) -> dict:
        """POST /api/language_template: a file with every English text and nothing beside it, ready to translate."""
        folder = self.root / "languages"
        folder.mkdir(parents=True, exist_ok=True)
        texts = {}
        for p in sorted(resource_path("app", "static", "lang").glob("*.json")):
            texts.update(dict.fromkeys((_language(p) or {"text": {}})["text"], ""))
        dst = folder / "my-language.json"
        if not dst.exists():
            dst.write_text(json.dumps({"name": "My language", "by": "", "text": texts}, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"ok": True, "folder": str(folder), "file": dst.name}

    # ---------------------------------------------------------------- the player's own themes (docs/themes.md)
    def themes_list(self) -> list[str]:
        try:
            return sorted(p.stem for p in self.themes_dir.glob("*.css") if THEME_RE.fullmatch(p.stem))
        except OSError:
            return []

    def theme_css(self, name: str) -> bytes | None:
        """One of the player's theme files, made safe: a style sheet someone downloaded may change how the app looks, but
        it can't load anything from outside the app (clean_css)."""
        if not THEME_RE.fullmatch(name or ""):
            return None
        p = self.themes_dir / f"{name}.css"
        try:
            if p.stat().st_size > MAX_THEME_BYTES:
                return None
            return clean_css(p.read_text(encoding="utf-8", errors="replace")).encode("utf-8")
        except OSError:
            return None

    def theme_template(self) -> dict:
        """POST /api/theme_template: puts the documented starter file in the themes folder and says where."""
        self.themes_dir.mkdir(parents=True, exist_ok=True)
        dst = self.themes_dir / "my theme.css"
        if not dst.exists():
            dst.write_bytes(resource_path("app", "static", "themes", "template.css").read_bytes())
        return {"ok": True, "folder": str(self.themes_dir), "file": dst.name}


def clean_css(css: str) -> str:
    """Take out everything that loads something: @import, url() except small built-in data: images and fonts, image-set."""
    plain = re.sub(r"\\([0-9a-fA-F]{1,6})\s?", lambda m: chr(int(m.group(1), 16)) if 0 < int(m.group(1), 16) < 0x110000 else "", css)
    if plain != css and re.search(r"@import|url\s*\(|image-set", plain, re.I):
        css = plain                                   # escapes were hiding something: work on the decoded text
    css = re.sub(r"/\*.*?(?:\*/|$)", "", css, flags=re.S)       # a comment can split a word: url/**/(
    css = re.sub(r"@import[^;]*;?", "", css, flags=re.I)
    css = re.sub(r"(?:-webkit-)?image-set\s*\(", "none(", css, flags=re.I)
    return re.sub(r"url\s*\(\s*(['\"]?)(?!data:(?:image|font)/)[^)]*\)", "none", css, flags=re.I)
