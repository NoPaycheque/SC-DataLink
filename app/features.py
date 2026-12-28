# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The parts of Companion (core.py) behind the Industry, Career and Blueprints tabs, voice control, home hardware, the
Discord status and themes. A mixin, so core.py stays about the log, the telemetry and the app's life cycle."""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone

from .career import JsonLog, death_patterns, issue_draft, merge_career, ship_worth
from .clips import Hotkey, list_videos, parse_hotkey
from .config import resource_path
from .discord_status import DiscordStatus
from .economy import summarize
from .industry import Industry, Places, UexPrices, can_break, lots_from_contracts, plan, routes
from .items import merge_items, place_name
from .landings import LandingWatcher
from .mqtt import MqttPublisher
from .osinfo import IS_WINDOWS
from .parsers.common import pretty_item, ts_epoch
from .ships import merge_ships
from .shipyard import CraftData
from .voice import VoiceControl, available, phrases_for

log = logging.getLogger(__name__)
THEME_RE = re.compile(r"[a-z0-9][a-z0-9 _-]{0,39}", re.I)
MAX_THEME_BYTES = 200_000


class FeatureMixin:
    def init_features(self):
        self.craft_data = CraftData(self.root / "craft_data.json")
        self.industry = Industry(self.root / "industry.json")
        self.uex = UexPrices(self.root)
        self.landing_log = JsonLog(self.root / "landings.json", 400)
        self.death_log = JsonLog(self.root / "death_cards.json", 300)
        self.marks = JsonLog(self.root / "moments.json", 200)
        self.landings = LandingWatcher(self._landing)
        self.voice = VoiceControl(self.settings, self.actions.press, self._voice_note)      # reached only from the talk key
        self._voice_key: Hotkey | None = None
        self.mqtt = MqttPublisher(self.stop_event, self._mqtt_config, self._live_view)
        self.discord = DiscordStatus(self.stop_event, self._discord_config, self._discord_info)
        self.themes_dir = self.root / "themes"
        self.state.timers_view = self.industry.timers

    def start_features(self):
        self.mqtt.start()
        self.sync_voice_key()
        if IS_WINDOWS:
            self.discord.start()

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

    def _landing(self, rec: dict):
        self.landing_log.add(rec)
        self.broadcaster.send("landing", {k: rec[k] for k in ("t", "ship", "place", "sink", "slide", "grade", "gear")})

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

    # ---------------------------------------------------------------- hardware and Discord
    def _mqtt_config(self) -> dict:
        s = self.settings
        return {"on": bool(s.get("mqtt_on")), "host": s.get("mqtt_host") or "", "port": s.get("mqtt_port") or 1883,
                "user": s.get("mqtt_user") or "", "password": s.get("mqtt_password") or ""}

    def _discord_config(self) -> dict:
        s = self.settings
        return {"on": bool(s.get("discord_on")), "app_id": s.get("discord_app_id") or "",
                "ship": bool(s.get("discord_ship")), "place": bool(s.get("discord_place"))}

    def _discord_info(self) -> dict:
        """From Game.log only: a Discord status leaves the PC, so nothing from the game's own feed belongs in it."""
        cur = self.servers.current_info()
        ship = None
        if cur:
            with self.servers.lock:
                ship = (self.servers.live_ships.current() or {}).get("ship")
        return {"playing": bool(cur), "ship": ship, "place": self.state.location.get("jurisdiction"),
                "since": ts_epoch(cur["start"]) if cur else None}

    def links_info(self) -> dict:
        return {"mqtt": self.mqtt.status, "discord": self.discord.status if IS_WINDOWS else "Windows only"}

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
        """GET /api/items: where your things were last put, from every log."""
        with self.servers.lock:
            chunks = [f.get("items") for f in sorted(self.servers.files.values(), key=lambda f: f.get("mtime") or 0)]
            chunks.append(self.servers.live_items.result())
        d = merge_items(chunks, self._item_name, self.industry.d["items_since"])
        return {**d, "since": self.industry.d["items_since"], "scan": self.servers.scan_status}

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
        eco = self.economy_range("session")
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
