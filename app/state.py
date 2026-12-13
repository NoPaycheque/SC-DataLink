"""Session state: turns parsed events into tallies, the sightings roster, economy, etc.

`apply(event, replay)` returns a list of feed items (what the dashboard shows in the
live feed). `snapshot()` returns everything the UI needs to render every tab.
"""
from __future__ import annotations

import threading
import time
from collections import Counter, deque

from .config import JsonFile, Settings
from .hudreader import name_key, same_player
from .intel import pretty_dest
from .exechangar import config as exec_config
from .nostr import DEFAULT_RELAYS as DEFAULT_NOSTR_RELAYS
from .parsers.common import (entity_killer, is_kill, is_npc, pretty_item, pretty_ship, remember_shop_request,
                             take_shop_request, ts_epoch)
from .players import OrgLookup, flyer_rows, merge_players
from .servers import ServerHistory, is_shard, region_of
from .session_store import SessionStore
from .ships import Loadout, gear_value, merge_prices

HOSTILE, FRIENDLY, UNKNOWN = "hostile", "friendly", "unknown"


# Ship classes that mean a fight (fighters, gunships, bombers, interdiction, capitals): a nearby one raises an
# alert; anything else just goes in the feed. Matched as words in the class name (AEGS_Sabre_Raven -> Sabre).
COMBAT_SHIPS = ("Sabre", "Eclipse", "Gladius", "Gladiator", "Vanguard", "Hammerhead", "Redeemer", "Retaliator",
                "Hornet", "Arrow", "Scorpius", "Lightning", "Starfighter", "Buccaneer", "Talon", "Blade", "Khartu",
                "Glaive", "Scythe", "Prowler", "Cutlass", "Cutlass_Black", "Cutlass_Steel", "Perseus", "Polaris", "Idris",
                "Javelin", "Hurricane", "Mantis", "Defender", "Fury", "Harbinger", "Warden", "Sentinel", "Paladin",
                "Guardian", "Ironclad_Assault", "Inferno", "Ion", "Warlock", "Stalker", "Peregrine", "Corsair",
                "Valkyrie", "Hawk", "Super_Hornet", "Ares", "Meteor", "Hermes", "Corsair", "Wolf", "Shiv")


def is_combat_ship(cls: str) -> bool:
    """AEGS_Sabre_Raven -> True (Sabre); MISC_Hull_A -> False. Whole words of the class name only."""
    padded = "_" + (cls or "") + "_"
    return any(f"_{w}_" in padded for w in COMBAT_SHIPS)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())


class AppState:
    """Everything known about this game session (plus merged history for Flyers/Ships/Servers).

    * apply(ev, replay) - one parsed event in, feed items out; dispatches to _on_<ev['type']>(ev, replay).
      replay=True while the existing log is read at start: no alerts, sharing or screenshots then.
    * snapshot()        - the dashboard's full view; re-sent on every change, so keep it bounded (docs/dashboard.md).
    * self.lock         - RLock; hold it when touching state from other threads (OCR, party, process monitor).
    * self.dirty        - set when something visible changed; Companion._push_loop then sends a snapshot.
    To handle a new event type: add a rule that emits {'type': 'x', ...} and a method _on_x(self, ev, replay)."""

    def __init__(self, settings: Settings, store: SessionStore, contacts: JsonFile, servers: ServerHistory,
                 orgs: OrgLookup | None = None):
        self.settings = settings
        self.store = store
        self.contacts = contacts
        self.servers = servers
        self.orgs = orgs
        self.screen = None          # ScreenWatcher, set by core when available
        self.namer = None           # ServerNameReader, set by core
        self.wallet = None          # WalletReader, set by core
        self.clips = None           # Clips (OBS replay buffer), set by core
        self.mining_view = None     # callable -> the Mining tab's data (core.mining_info), set by core
        self.mining_remote = None   # callable (peer, payload) -> the stored record if new (core.mining_remote)
        self.mining_resend = False  # a member came online: re-send our mining records (core's party loop)
        self.clips_view = None      # callable -> the Clips card's data (core.clips_info), set by core
        self.intel = None           # IntelLedger (group intel: dossier + threat board, intel.py), set by core
        self.intel_remote = None    # callable (peer, payload) -> the stored record if new (core.intel_remote)
        self.intel_resend = False   # a member came online: re-send our intel records (core's party loop)
        self.place_now = lambda: None   # set by core: a readable name for where you are (last quantum arrival)
        self.party_status = lambda: {}  # set by core: shared-sightings link status for the snapshot
        self.update_info = lambda: {}   # set by core: updater status
        self._outbox: list[dict] = []   # things to share with linked party members
        self._flyer_base_key = None
        self._flyer_base: dict = {}
        self._merged_players: dict = {}
        self._prices_base: dict = {}
        self._pending_items: list[dict] = []
        self.history_info = lambda: None  # set by core: the history range being shown (None = last session)
        self.lock = threading.RLock()
        self.dirty = True
        self.reset()

    # ------------------------------------------------------------------ setup
    def reset(self):
        with self.lock:
            self.me = {"name": None, "geid": None}
            self.shard = None
            self._my_car = None        # the elevator car you're in (from your own carriage lines)
            self._close_seen: dict[str, float] = {}   # player_close: last time each name was reported
            self.chat_players: dict[str, dict[str, dict]] = {}  # shard -> {name_key: {name, first, last}} on [GLOBAL]
            self._chat_alerted: set[tuple[str, str]] = set()     # (shard, name_key) hostiles already alerted
            self._brick_alert = 0.0    # bricking: one alert per burst (each item has its own notification)
            self.location = {"jurisdiction": None, "armistice": None, "monitored": None, "ship": None,
                             "qt_dest": None, "arrived": None}
            self.feed: deque = deque(maxlen=600)
            self.counts = Counter()
            self.kills: deque = deque(maxlen=2000)
            self.scoreboard: dict[str, dict] = {}
            self.ships: dict[str, Counter] = {}
            self.deaths: deque = deque(maxlen=300)
            self.my = Counter()
            self.esp: dict[str, dict] = {}
            self.purchases: deque = deque(maxlen=1000)
            self.transfers: deque = deque(maxlen=500)
            self.money = Counter()
            self.contracts: dict[str, dict] = {}
            self.contract_order: list[str] = []
            self.session_blueprints: list[dict] = []
            self.system: dict[str, str] = {}
            self.levels: deque = deque(maxlen=200)
            self.samples: deque = deque(maxlen=1800)
            self.rocks = Counter()
            self.rock_ids: set = set()
            self.rock_recent: deque = deque(maxlen=60)
            self.rock_seen: dict[str, dict] = {}
            self.ships_near: dict[str, dict] = {}   # ship id -> {id, ship, cls, first, last, place, shard, parked, by}   # rock type -> {rock, kind, n, first, last, places: Counter}
            self._pending_shop: dict[str, dict] = {}
            self._recent_destroyed: deque = deque(maxlen=80)
            self._last_collision: dict | None = None
            self._last_death: dict | None = None
            self._incident_seq = 0
            self.party: set[str] = set()   # current in-game party (best effort, from notifications)
            self.game_running = False
            self.game_proc = {}
            self.at_menu = False
            self.loadout = Loadout()
            self.ids: dict[str, str] = {}             # account id -> handle (from any line that names both)
            self._pending_owners: list[dict] = []    # destroyed ships whose owner id isn't named yet
            self._my_bodies: set[str] = set()         # entity ids of your character's body
            self._corpse_mine = False                 # the corpse burst being read is yours
            self._corpse_ts = 0.0
            self.servers.reset_live()
            self.dirty = True

    # ------------------------------------------------------------- helpers
    def _feed(self, ev: dict, title: str, sev: str = "info", alert: bool = False, **extra) -> dict:
        item = {"ts": ev.get("ts") or _now_iso(), "cat": ev.get("cat", "info"), "kind": ev.get("type"),
                "title": title, "sev": sev, "alert": alert, **extra}
        self.feed.append(item)
        return item

    def _is_me(self, name: str | None = None, geid: str | None = None) -> bool:
        if geid and self.me["geid"] and geid == self.me["geid"]:
            return True
        return bool(name and self.me["name"] and name.lower() == self.me["name"].lower())

    def contact_status(self, name: str) -> str | None:
        c = self.contacts.data.get(name)
        return c.get("status") if c else None

    def _status_for(self, e: dict) -> str:
        c = self.contacts.data.get(e["name"])
        if c and c.get("status") in (HOSTILE, FRIENDLY):
            return c["status"]
        return e["auto"]

    def _sight(self, name: str | None, ts: str | None, source: str, detail: str,
               hint: str | None = None, persist: bool = False, replay: bool = False,
               shard: str | None = None, remote: str | None = None) -> dict | None:
        """Record that a player showed up in the log (or in a party member's log, remote=<their handle>).
        Returns an alert feed item if warranted."""
        if not name or is_npc(name) or self._is_me(name):
            return None
        name = name.strip()
        if any(c.isspace() for c in name):
            return None   # RSI handles have no spaces: this is a ship/object name (e.g. "MISC Hull C")
        shard = shard or self.shard
        foe = self.intel is not None and self.intel.is_foe(name)
        if foe and hint is None and not self._friendly(name):
            hint = HOSTILE          # has destroyed a group member's ship (the hostile dossier)
        e = self.esp.get(name)
        prev_status = None
        new = e is None
        if new:
            e = {"name": name, "first_seen": ts, "last_seen": ts, "count": 0, "sources": Counter(),
                 "events": deque(maxlen=12), "auto": UNKNOWN, "shard": shard, "via": set()}
            self.esp[name] = e
        else:
            prev_status = self._status_for(e)
        prev_last = ts_epoch(e["last_seen"])
        if not e["last_seen"] or ts_epoch(ts) >= prev_last:
            e["last_seen"] = ts or e["last_seen"]
            e["shard"] = shard
        if remote:
            e.setdefault("via", set()).add(remote)
        elif not replay:
            self._outbox.append({"k": "sight", "name": name, "status": None, "shard": shard,
                                 "server": self._server_label(shard), "ts": ts, "detail": detail, "source": source,
                                 "hint": hint})
        e["count"] += 1
        e["sources"][source] += 1
        e["events"].append({"ts": ts, "source": source, "detail": detail})
        if hint == HOSTILE:
            e["auto"] = HOSTILE
        elif hint == FRIENDLY and e["auto"] != HOSTILE:
            e["auto"] = FRIENDLY
        if persist and hint:
            c = self.contacts.data.get(name)
            if not c or (c.get("origin") == "auto" and c.get("status") != hint and hint == HOSTILE) or not c.get("status"):
                self.contacts.data[name] = {"status": hint, "origin": "auto", "reason": detail, "since": ts}
                self.contacts.save()
        status = self._status_for(e)
        if not remote and not replay and self._outbox and self._outbox[-1].get("name") == name:
            self._outbox[-1]["status"] = status
        if replay:
            return None
        if remote and shard != self.shard:
            return None  # a friend's sighting on another server: shown in Sightings, but no alert for you
        gap = ts_epoch(ts) - prev_last if prev_last else 0
        if status != FRIENDLY and (new or status != prev_status or gap > 300):
            sev = "bad" if status == HOSTILE else "warn"
            via = f" (seen by {remote})" if remote else ""
            if foe:
                n = self.intel.hits(name)
                detail = f"{detail} - on the dossier: has hit your group {n} time{'s' if n != 1 else ''}"
            return self._feed({"ts": ts, "cat": "esp", "type": "esp_alert"},
                              f"{'HOSTILE' if status == HOSTILE else 'Unknown player'} nearby: {name}{via}",
                              sev, alert=True, detail=detail)
        return None

    def _server_label(self, shard: str | None) -> str | None:
        if not shard:
            return None
        return self.servers.names.get(shard) or region_of(shard)["short"]

    # party ---------------------------------------------------------------------
    def apply_remote(self, peer: str, p: dict) -> None:
        """A linked party member sent us something (already decrypted and verified)."""
        with self.lock:
            k = p.get("k")
            items = []
            if k == "sight" and p.get("name"):
                hint = HOSTILE if p.get("status") == HOSTILE else None  # only trust a friend's 'hostile'
                where = p.get("server") or "?"
                items.append(self._sight(p["name"], p.get("ts"), "shared",
                                         f"seen by {peer} on {where}: {p.get('detail') or ''}".rstrip(": "),
                                         hint=hint, shard=p.get("shard"), remote=peer))
            elif k == "mine" and self.mining_remote:
                rec = self.mining_remote(peer, p)
                # only a high-quality rock is announced, and not when it's a re-send of an old record
                min_q = self.settings.get("mining_hq_quality")
                min_q = 700 if min_q is None else int(min_q)
                if rec and rec.get("q") is not None and rec["q"] >= min_q and rec.get("hq_ore") \
                        and (time.time() - (ts_epoch(rec["ts"]) or 0)) < 900:
                    where = f" at {rec['place_name']}" if rec.get("place_name") else ""
                    text = (f"{peer} mined a quality {rec['q']} {rec['hq_ore']} rock{where}: "
                            f"{rec.get('hq_scu')} SCU of it ({rec.get('scu')} SCU in all)")
                    items.append(self._feed({"ts": rec["ts"], "cat": "mining", "type": "party_mining"}, text, "good"))
            elif k == "intel" and self.intel_remote:
                rec = self.intel_remote(peer, p)
                if rec:
                    items.extend(self._remote_intel(peer, rec))
            elif k == "ship":
                items.extend(self._remote_ship(peer, p))
            elif k == "incident":
                same = p.get("shard") == self.shard
                near = ", ".join(p.get("nearby") or []) or "nobody logged nearby"
                items.append(self._feed({"ts": p.get("ts"), "cat": "esp", "type": "party_incident"},
                                        f"{peer}: {p.get('how')} on {p.get('server') or '?'}"
                                        f"{' (YOUR server)' if same else ''}", "bad" if same else "warn",
                                        alert=same, detail=f"nearby: {near}"))
                for n in p.get("nearby") or []:
                    items.append(self._sight(n, p.get("ts"), "shared", f"near {peer} when they were {p.get('kind')}",
                                             shard=p.get("shard"), remote=peer))
            self.dirty = True
            self._pending_items.extend(i for i in items if i)

    def _remote_intel(self, peer: str, rec: dict) -> list:
        """A member's ship was hit by a player (the threat feed), or they hit one. Old re-sent records only
        update the dossier; fresh ones (under 15 min) are announced."""
        fresh = time.time() - (ts_epoch(rec["ts"]) or 0) < 900
        if self._friendly(rec["foe"]) or self._is_me(rec["foe"]):
            return []
        where = f" at {rec['place']}" if rec.get("place") else ""
        same = bool(rec.get("shard")) and rec.get("shard") == self.shard
        srv = f" on {rec.get('server') or '?'}" + (" (YOUR server)" if same else "")
        items = []
        if rec["e"] == "lost":
            items.append(self._sight(rec["foe"], rec["ts"], "shared", f"{rec['what']} {peer}'s {rec.get('ship') or 'ship'}",
                                     hint=HOSTILE, shard=rec.get("shard"), remote=peer))
            if fresh:
                n = self.intel.hits(rec["foe"]) if self.intel else 1
                items.append(self._feed({"ts": rec["ts"], "cat": "esp", "type": "party_threat"},
                                        f"THREAT: {rec['foe']} {rec['what']} {peer}'s {rec.get('ship') or 'ship'}"
                                        f"{where}{srv}", "bad" if same else "warn", alert=True,
                                        detail=f"hits on your group in the last 30 days: {n}"))
        elif fresh:
            items.append(self._feed({"ts": rec["ts"], "cat": "esp", "type": "party_kill"},
                                    f"{peer} {rec['what']} {rec['foe']}'s {rec.get('ship') or 'ship'}{where}{srv}",
                                    "good"))
        return items

    def _intel(self, e: str, foe: str | None, ts: str, ship: str | None, what: str, replay: bool):
        """Your ship was hit by a player (e="lost"), or you hit one's (e="kill"): a record for the group's intel.
        Also written while the log is read at start (same id, so nothing doubles); shared only when live - older
        ones reach the group with the regular re-send."""
        if self.intel is None or not foe or is_npc(foe) or self._is_me(foe) or any(c.isspace() for c in foe) \
                or self._friendly(foe):
            return
        me = self.me["name"] or "you"
        rec = {"id": f"{me}-{e}-{ts}-{foe}", "by": me, "e": e, "ts": ts, "foe": foe, "what": what, "ship": ship,
               "place": self.place_now(), "server": self._server_label(self.shard), "shard": self.shard}
        if self.intel.add(rec) and not replay:
            self._outbox.append({"k": "intel", **{k: v for k, v in rec.items() if k != "by"}})

    def party_event(self, kind: str, peer: str, info: dict):
        with self.lock:
            if kind == "member_online":
                self.mining_resend = True
                self.intel_resend = True
                self._pending_items.append(self._feed({"ts": _now_iso(), "cat": "esp", "type": "party_member"},
                                                      f"Shared sightings: {peer} is online", "muted"))
            elif kind == "key_changed":
                self._pending_items.append(self._feed(
                    {"ts": _now_iso(), "cat": "esp", "type": "party_key"},
                    f"Shared sightings: {peer}'s key changed - refused", "bad", alert=True,
                    detail="If they reinstalled SC DataLink or changed PC, press 'Trust new key' on the Sightings tab. "
                           "Otherwise someone in the group may be pretending to be them."))
            self.dirty = True

    def share_mining(self, rec: dict):
        """A mining record of yours for the group (MiningReader, another thread)."""
        with self.lock:
            self._outbox.append(rec)

    def take_outbox(self) -> list[dict]:
        with self.lock:
            out, self._outbox = self._outbox, []
            return out

    def _on_party_reset(self, ev, replay):
        self.party.clear()
        return [self._feed(ev, "The party was disbanded" if "Disbanded" in (ev.get("notification") or "")
                           else "You left / were removed from the party", "muted")]

    # --------------------------------------------------------------- apply
    def apply(self, ev: dict, replay: bool = False, record: bool = True) -> list[dict]:
        """Apply one parsed event. Returns the feed items it produced (the live feed / alerts). Every event is
        also fed to the live server history and - unless record=False (old logs loaded for a history range) -
        written to this run's session log."""
        with self.lock:
            self.dirty = True
            self.counts[ev["type"]] += 1
            server_err = self.servers.feed_live(ev)
            handler = getattr(self, "_on_" + ev["type"], None)
            items = handler(ev, replay) if handler else None
            items = [i for i in (items or []) if i]
            if server_err:
                where = f" on {region_of(server_err['shard'])['short']} ({server_err['region_label']})" \
                    if server_err["shard"] else ""
                items.append(self._feed({"ts": ev["ts"], "cat": "server", "type": "server_error"},
                                        f"{server_err['kind'].capitalize()} {server_err['code']}{where}", "bad",
                                        detail=server_err["reason"]))
            if record and not (ev["type"] in ("player_close", "player_zone") and self._is_me(ev["name"])):
                self.store.write(ev)      # (your own character shows up in those lines constantly)
            return items

    # session ---------------------------------------------------------------
    def _on_login(self, ev, replay):
        self.me = {"name": ev["name"], "geid": ev["geid"]}
        self.ids[ev["geid"]] = ev["name"]
        self.esp.pop(ev["name"], None)
        return [self._feed(ev, f"Logged in as {ev['name']}", "good")]

    def _on_nickname(self, ev, replay):
        # The connection line names the character actually playing. It wins over an older one: after the game
        # restarts on another install (LIVE -> PTU) the character id differs, and since 5.0 the login line says
        # STATE_UNSPECIFIED instead of STATE_CURRENT, so it isn't read at all.
        if self.me.get("geid") != ev["geid"]:
            self.me = {"name": ev["name"], "geid": ev["geid"]}
            self.ids[ev["geid"]] = ev["name"]

    def new_game_log(self):
        """The game restarted and wrote a new Game.log: where you were and which server you were on are gone."""
        with self.lock:
            self.shard = None
            self.at_menu = False
            self.location = {"jurisdiction": None, "armistice": None, "monitored": None, "ship": None,
                             "qt_dest": None, "arrived": None}
            self.dirty = True

    def _on_game_mode(self, ev, replay):
        self.at_menu = bool(ev.get("frontend"))
        if self.at_menu:
            self.shard = None     # back at the main menu: not on a server any more
        if self.namer is not None:
            self.namer.menu(self.at_menu)

    def _on_game_quit(self, ev, replay):
        self.shard = None
        self.at_menu = False
        if self.namer is not None:
            self.namer.menu(False)

    def _on_join_pu(self, ev, replay):
        self.shard = ev["shard"]
        self.at_menu = False
        if self.namer is not None:
            self.namer.menu(False)
        r = region_of(ev["shard"])
        name = self.servers.names.get(ev["shard"])
        label = f"'{name}' ({r['label']} {r['short']})" if name else f"{r['label']} server {r['short']}"
        prev = self.servers.earlier_today(ev["shard"], ev["ts"])
        if prev:
            last = max(v["start"] for v in prev)
            items = [self._feed(ev, f"Joined {label} - ALREADY BEEN HERE this session ({len(prev)}x)", "warn",
                                detail=f"last joined {last}", last_visit=last)]
        else:
            items = [self._feed(ev, f"Joined {label} - first time this session", "good")]
        if not replay and self.namer is not None and self.servers.names.source(ev["shard"]) != "user":
            # Read (or confirm) the name from the connect dialog. If that fails, server_name_read()
            # asks the user to type it in instead.
            self.namer.joined(ev["shard"])
        elif not name:
            items.append(self._unnamed_item(ev["ts"], ev["shard"], alert=not replay))
        return items

    def _unnamed_item(self, ts, shard, alert: bool) -> dict:
        r = region_of(shard)
        sug = self.servers.names.suggest(shard)
        hint = f" - maybe '{sug['name']}' (same server number before a patch)?" if sug else ""
        return self._feed({"ts": ts, "cat": "server", "type": "server_unnamed"},
                          f"Unknown server name for {r['short']} - type it in on the Servers tab{hint}",
                          "warn", alert=alert, shard=shard)

    def server_name_read(self, shard: str, name: str | None):
        """ServerNameReader callback: the name shown in the connect dialog for this join (None = not read)."""
        with self.lock:
            names = self.servers.names
            if names.source(shard) == "user":
                return
            r = region_of(shard)
            if name is None:
                if not names.get(shard):
                    self._pending_items.append(self._unnamed_item(_now_iso(), shard, alert=True))
                self.dirty = True
                return
            old = names.get(shard)
            if old == name:
                return
            names.set(shard, name, source="screen")
            self.dirty = True
            self.store.write({"type": "server_name", "cat": "server", "ts": _now_iso(), "shard": shard,
                              "name": name, "old": old, "source": "screen"})
            title = f"Server name read from the connect screen: '{name}' ({r['label']} {r['short']})"
            if old:
                title += f" - was saved as '{old}'"
            self._pending_items.append(self._feed({"ts": _now_iso(), "cat": "server", "type": "server_named"},
                                                  title, "good", shard=shard))

    def _on_shard_update(self, ev, replay):
        if is_shard(ev["shard"]):
            self.shard = ev["shard"]

    def _on_system_info(self, ev, replay):
        self.system[ev["key"]] = ev["value"]

    def _on_level_profile(self, ev, replay):
        self.levels.append(ev)
        return [self._feed(ev, f"Level summary: {ev.get('fps_whole', 0):.0f} FPS avg "
                               f"({ev.get('ms_whole', 0):.1f} ms), {ev.get('frames', 0):,} frames", "muted")]

    # location ---------------------------------------------------------------
    def _on_jurisdiction(self, ev, replay):
        self.location["jurisdiction"] = ev["name"]
        return [self._feed(ev, f"Entered {ev['name']} jurisdiction", "muted")]

    def _on_armistice(self, ev, replay):
        self.location["armistice"] = ev["inside"]
        if not ev["inside"]:
            self._left_station = ts_epoch(ev["ts"])   # nearby ships: the station keeps loading in for a bit
        return [self._feed(ev, "Entered armistice zone" if ev["inside"] else "Left armistice zone - combat allowed",
                           "muted" if ev["inside"] else "warn")]

    def _on_impound_warning(self, ev, replay):
        return [self._feed(ev, "Restricted area - leave now or your vehicle will be impounded", "bad", alert=True)]

    def _on_relocated(self, ev, replay):
        return [self._feed(ev, "Moved out of a restricted area by the game", "warn")]

    def _on_crime(self, ev, replay):
        self._last_crime = (ts_epoch(ev["ts"]), ev["crime"])
        return [self._feed(ev, f"Crime committed: {ev['crime']}", "warn")]

    def _on_crimestat(self, ev, replay):
        where = self.location.get("jurisdiction")
        t, crime = getattr(self, "_last_crime", (0, None))
        why = f" for {crime}" if crime and abs(ts_epoch(ev["ts"]) - t) < 10 else ""
        if ev["change"] == "increased":
            return [self._feed(ev, f"CrimeStat increased{why}" + (f" ({where} jurisdiction)" if where else ""), "bad",
                               alert=True, detail="security forces and bounty hunters can now target you")]
        return [self._feed(ev, f"CrimeStat {ev['change']}", "good")]

    def _on_bricking(self, ev, replay):
        if ev["done"]:
            return [self._feed(ev, f"{ev['item']} is now bricked (no longer works)", "warn")]
        t = ts_epoch(ev["ts"])
        first = t - self._brick_alert > 30
        if first:
            self._brick_alert = t
        return [self._feed(ev, f"{ev['item']} is bricking - stops working in {ev['secs']}s", "bad" if first else "warn",
                           alert=first, detail="it was taken out of the area it belongs to - take it back or drop it")]

    def _on_hangar_queue(self, ev, replay):
        wait = f", up to {ev['wait_s'] // 60} min {ev['wait_s'] % 60} s" if ev["wait_s"] >= 60 else             f", up to {ev['wait_s']} s"
        return [self._feed(ev, f"Hangar queue: you are number {ev['place']}{wait}", "info")]

    def _on_rewards(self, ev, replay):
        return [self._feed(ev, f"Earned {ev['what']} - collect at your home location's inventory", "good")]

    def _on_monitored(self, ev, replay):
        self.location["monitored"] = ev["inside"]

    # combat -----------------------------------------------------------------
    def _on_vehicle_destroyed(self, ev, replay):
        ts, killer = ev["ts"], ev["killer"]
        # The killer can be an entity (the ship itself, a turret, a collision object) instead of a player.
        by_entity = entity_killer(ev)
        if by_entity:
            killer = f"{pretty_ship(killer)} (the ship itself)" if ev["killer_id"] == ev["vehicle_id"] \
                else pretty_ship(killer)  # an entity (turret, ship, environment), not a player
        elif killer and not is_npc(killer):
            self._learn_id(ev["killer_id"], killer)
        full = ev["to_level"] >= 2
        mine = self._is_me(geid=ev["owner_id"])
        by_me = self._is_me(killer, ev["killer_id"])
        killer_npc = is_npc(killer) or by_entity
        combat = is_kill(ev)
        # NPC ships have owner 0 in the log (verified on the user's logs), plus AI/unmanned class names.
        victim_npc = ev["owner_id"] == "0" or "_AI_" in ev["vehicle_class"] or "Unmanned" in ev["vehicle_class"]
        rec = {"ts": ts, "ship": ev["ship"], "vehicle_class": ev["vehicle_class"], "vehicle_id": ev["vehicle_id"],
               "reason": ev["reason"], "full": full, "level": f"{ev['from_level']}->{ev['to_level']}",
               "killer": killer, "killer_npc": killer_npc, "victim_npc": victim_npc, "mine": mine, "by_me": by_me,
               "self_inflicted": ev["killer_id"] == ev["owner_id"], "combat": combat}
        self.kills.append(rec)
        self._recent_destroyed.append(rec)
        s = self.ships.setdefault(ev["ship"], Counter())
        s["destroyed" if full else "disabled"] += 1
        if by_me:
            s["by_me"] += 1
        if killer:
            sb = self.scoreboard.setdefault(killer, {"name": killer, "npc": killer_npc, "kills": 0, "disables": 0,
                                                     "other": 0, "ships": Counter(), "last": ts})
            sb["last"] = ts
            if combat:
                sb["kills" if full else "disables"] += 1
                sb["ships"][ev["ship"]] += 1
            else:
                sb["other"] += 1
        items = []
        if by_me and not mine and combat:
            self.my["kills" if full else "disables"] += 1
            if full:
                self.my["pve_kills" if victim_npc else "pvp_kills"] += 1
        if mine and full:
            self.my["ships_lost"] += 1
        if not replay and self.clips is not None:   # automatic clips (saved ~12 s later, see clips.py)
            if mine and full:
                who = "" if ev["killer_id"] == ev["owner_id"] else f" by {killer}" if killer else ""
                self.clips.auto("ship_lost", f"{ev['ship']} destroyed{who}")
            elif by_me and not mine and combat and full:
                self.clips.auto("kill", f"Destroyed {ev['ship']}")
        what = "destroyed" if full else "disabled"
        if mine and not by_me and combat:
            sev, title = "bad", f"Your {ev['ship']} was {what} by {killer}"
        elif by_me and not mine:
            owner = self.ids.get(ev["owner_id"])
            whose = "an NPC" if victim_npc else (f"{owner}'s" if owner else "a player's")
            how = "" if ev["reason"] == "Combat" else \
                " - finished off (logged as self-destruct)" if ev["reason"] == "SelfDestruct" else f" ({ev['reason']})"
            sev, title = "good", f"You {'killed' if full else 'disabled'} {whose} {ev['ship']}{how}"
        elif mine:
            sev, title = "warn", f"Your {ev['ship']} was {what} ({ev['reason']})"
        else:
            sev, title = "info", f"{ev['ship']} {what} by {killer or 'unknown'} ({ev['reason']})"
        items.append(self._feed(ev, title, sev, killer=killer, killer_npc=killer_npc,
                                alert=bool(by_me and not mine and combat and not victim_npc and not replay)))
        if mine and combat and killer and not killer_npc and not by_me and not rec["self_inflicted"]:
            self._intel("lost", killer, ts, ev["ship"], what, replay)
        if killer and not killer_npc and not by_me:
            hostile = mine and combat and self.contact_status(killer) != FRIENDLY
            items.append(self._sight(killer, ts, "ship kill",
                                     f"{what} {'YOUR ' if mine else ''}{ev['ship']} ({ev['reason']})",
                                     hint=HOSTILE if hostile else None, persist=hostile, replay=replay))
        # The ship's OWNER is only an id here. Name them now or as soon as a later line names that id
        # (body / character clean-up lines usually follow within a minute).
        if not mine and not victim_npc and ev["owner_id"] not in ("", "0") and ev["killer_id"] != ev["owner_id"]:
            pend = {"owner_id": ev["owner_id"], "ship": ev["ship"], "ts": ts, "what": what, "killer": killer,
                    "combat": combat, "by_me": by_me, "killer_friendly": by_me or self._friendly(killer),
                    "replay": replay}
            name = self.ids.get(ev["owner_id"])
            if name:
                items.append(self._owner_sighting(name, pend))
            else:
                self._pending_owners.append(pend)
                del self._pending_owners[:-200]
        return items

    # player ids -> names --------------------------------------------------------------
    def _friendly(self, name: str | None) -> bool:
        if not name:
            return False
        if name in self.party or self.contact_status(name) == FRIENDLY:
            return True
        e = self.esp.get(name)
        return bool(e and self._status_for(e) == FRIENDLY)

    def _learn_id(self, pid: str | None, name: str | None) -> list:
        """Remember which account id belongs to which handle; name ship owners that were waiting for it."""
        if not pid or not name or pid == "0" or is_npc(name):
            return []
        self.ids[pid] = name
        out = []
        if self._pending_owners:
            keep = []
            for p in self._pending_owners:
                if p["owner_id"] == pid:
                    out.append(self._owner_sighting(name, p))
                else:
                    keep.append(p)
            self._pending_owners = keep
        return out

    def _owner_sighting(self, name: str, p: dict) -> dict | None:
        """Someone whose ship was destroyed / disabled near you. Killed by you or a friend in a fight -> hostile."""
        if self._is_me(name):
            return None
        if p["by_me"] and p["combat"]:
            self._intel("kill", name, p["ts"], p["ship"], p["what"], p["replay"])
        hostile = p["combat"] and p["killer_friendly"] and not self._friendly(name)
        by = "you" if p["by_me"] else (p["killer"] or "unknown")
        detail = f"their {p['ship']} was {p['what']} by {by}" + ("" if p["combat"] else " (not combat)")
        return self._sight(name, p["ts"], "ship lost", detail, hint=HOSTILE if hostile else None,
                           persist=False, replay=p["replay"])

    def _on_player_entity(self, ev, replay):
        """A player's character was moved / removed in your area (they walked off, logged out, or their body was
        cleaned up). Names nearby players the other lines miss, and gives their account id."""
        items, names = [], []
        for p in ev["players"]:   # learn every id first: naming a ship owner can make them hostile before the alert
            if self._is_me(p["name"]):
                continue
            items.extend(self._learn_id(p["id"], p["name"]))
            if p["name"] not in names:
                names.append(p["name"])
        for n in names:
            items.append(self._sight(n, ev["ts"], "nearby",
                                     "their body was removed near you" if ev.get("body") else "was in your area",
                                     replay=replay))
        return items

    def _cause_for(self, vehicle_id: str | None, ts: str | None) -> dict | None:
        t = ts_epoch(ts)
        for rec in reversed(self._recent_destroyed):
            if vehicle_id and rec["vehicle_id"] == vehicle_id and abs(t - ts_epoch(rec["ts"])) < 15:
                return rec
        return None

    def _on_actor_dead(self, ev, replay):
        if self._is_me(ev["actor"], ev["actor_id"]):
            vid = ev["from_zone_id"]
            last = self._last_death
            if last and last.get("reason") == "on foot" and abs(ts_epoch(ev["ts"]) - ts_epoch(last["ts"])) < 90:
                # Your corpse burst came first (seen on the user's logs ~30 s before this line): same death.
                self.my["foot_deaths"] -= 1
                self.my["deaths"] -= 1
                self.deaths.remove(last)
                self._last_death = None
                gear = last["gear"]
            else:
                gear = []
            # The emergency-services notification can come a moment BEFORE this line: same event, not a down.
            for d in [d for d in self.deaths if d["kind"] == "downed"
                      and abs(ts_epoch(ev["ts"]) - ts_epoch(d["ts"])) <= 5]:
                self.deaths.remove(d)
                self.my["downs"] -= 1
            self.my["deaths"] += 1
            cause = self._cause_for(vid, ev["ts"])
            coll = self._last_collision if self._last_collision and self._last_collision.get("vehicle_id") == vid else None
            if cause and not cause["self_inflicted"] and cause.get("combat"):
                why = f"{ev['ship']} destroyed by {cause['killer']}"
            elif coll:
                why = f"{ev['ship']} crashed into {coll['hit']}"
            elif cause:
                why = f"{ev['ship']} destroyed ({cause['reason']})"
            else:
                why = f"died with {ev['ship']}"
            d = self._record_incident(ev, "death", why, replay, ship=ev["ship"],
                                      killer=cause["killer"] if cause else None,
                                      reason=cause["reason"] if cause else ("Collision" if coll else None))
            d["gear"].extend(gear)
            return [self._feed(ev, f"You died: {why}", "bad", detail=self._nearby_text(d))]
        return self._learn_id(ev["actor_id"], ev["actor"]) + \
            [self._sight(ev["actor"], ev["ts"], "death", f"died when {ev['ship']} was destroyed", replay=replay)]

    def _on_fatal_collision(self, ev, replay):
        self._last_collision = ev
        if ev["player_pilot"]:
            return [self._feed(ev, f"Fatal collision: {ev['ship']} hit {ev['hit']}", "warn")]

    def _on_downed(self, ev, replay):
        # "Emergency Services Are En Route" is also shown the moment you DIE in a ship (same second as
        # [ActorState] Dead on the user's logs) - that's part of the death, not a separate down.
        last = self._last_death
        if last and abs(ts_epoch(ev["ts"]) - ts_epoch(last["ts"])) <= 5:
            return None
        self.my["downs"] += 1
        d = self._record_incident(ev, "downed", "Downed - emergency services en route", replay, reason="downed")
        return [self._feed(ev, "You were downed - emergency services en route", "bad", detail=self._nearby_text(d))]

    def _on_injury(self, ev, replay):
        self.my["injuries"] += 1
        sev = f"{ev['severity']} " if ev.get("severity") else ""
        how = f"{sev}injury - {ev['part']} (tier {ev['tier']} treatment)"
        d = self._record_incident(ev, "injury", how.capitalize(), replay, reason="injury")
        return [self._feed(ev, f"Injured: {how}", "warn", detail=self._nearby_text(d))]

    def _on_corpse_item(self, ev, replay):
        """The game lists a dead body's gear in a burst: the body first, then each item. It does this for any body
        near you - only a burst for YOUR body (its id is one of your body ids) means you died. On foot, that's
        the only death marker the game writes."""
        t = ts_epoch(ev["ts"])
        if ev.get("body"):
            self._corpse_mine = bool(ev.get("entity_id")) and ev["entity_id"] in self._my_bodies
            self._corpse_ts = t
        elif t - self._corpse_ts > 5:
            self._corpse_mine = False   # stray item line without its body line
        if not self._corpse_mine:
            return None                 # someone else's body
        last = self._last_death
        if last and abs(t - ts_epoch(last["ts"])) < 90:
            if ev["item"] not in last["gear"] and len(last["gear"]) < 60:
                last["gear"].append(ev["item"])
            return None
        downed = next((d for d in reversed(self.deaths) if d["kind"] == "downed"
                       and 0 <= t - ts_epoch(d["ts"]) < 600), None)
        how = "Died on foot after being downed" if downed else "Died (on foot / no ship involved)"
        self.my["deaths"] += 1
        self.my["foot_deaths"] += 1
        d = self._record_incident(ev, "death", how, replay, reason="on foot")
        d["gear"].append(ev["item"])
        return [self._feed(ev, f"You died: {how.lower().replace('died ', '', 1)}", "bad", detail=self._nearby_text(d))]

    # incidents (deaths / downs / injuries) -------------------------------------
    def _nearby(self, ts: str | None, minutes: float = 10) -> list[dict]:
        """Players the log mentioned on your server in the minutes before an incident.
        Not proof of anything - the game does not log who shot you on foot."""
        t = ts_epoch(ts)
        foes = self._foes()
        out = []
        for e in self.esp.values():
            last = ts_epoch(e["last_seen"])
            if e["shard"] == self.shard and 0 <= t - last <= minutes * 60:
                st = self._status_for(e)
                out.append({"name": e["name"], "status": st, "ago_s": round(t - last),
                            "past_killer": e["name"] in foes,
                            "why": e["events"][-1]["detail"] if e["events"] else ""})
        rank = {HOSTILE: 0, UNKNOWN: 1, FRIENDLY: 2}
        out.sort(key=lambda p: (rank.get(p["status"], 1), not p["past_killer"], p["ago_s"]))
        return out[:15]

    def _foes(self) -> set[str]:
        """Players who have destroyed your ship before (all history)."""
        names = {n for n, p in self._flyer_base.items() if p.get("killed_me")}
        names |= {k["killer"] for k in self.kills if k["mine"] and k["reason"] == "Combat"}
        return names

    @staticmethod
    def _nearby_text(d: dict) -> str:
        sus = [p for p in d["nearby"] if p["status"] != FRIENDLY]
        if not d["nearby"]:
            return "no other players logged nearby"
        if not sus:
            return f"only friendlies logged nearby ({', '.join(p['name'] for p in d['nearby'][:4])})"
        return "nearby: " + ", ".join(f"{p['name']} ({p['status']}{', has killed you before' if p['past_killer'] else ''})"
                                      for p in sus[:4])

    def _record_incident(self, ev, kind: str, how: str, replay: bool, **extra) -> dict:
        self._incident_seq += 1
        d = {"id": f"{kind[:1]}{self._incident_seq}", "kind": kind, "ts": ev["ts"], "how": how,
             "ship": extra.get("ship"), "killer": extra.get("killer"), "reason": extra.get("reason"),
             "shard": self.shard, "server": self.servers.names.get(self.shard) or region_of(self.shard)["short"],
             "nearby": self._nearby(ev["ts"]), "gear": [], "screen": None}
        self.deaths.append(d)
        if kind == "death":
            self._last_death = d
            if not replay and self.clips is not None:
                self.clips.auto("death", f"Killed by {d['killer']}" if d.get("killer") else "Died")
        elif kind == "downed" and not replay and self.clips is not None:
            self.clips.auto("downed", "Downed")
        if not replay and kind in ("death", "downed", "injury"):
            self._outbox.append({"k": "incident", "kind": kind, "how": how, "ts": ev["ts"], "shard": self.shard,
                                 "server": d["server"],
                                 "nearby": [p["name"] for p in d["nearby"] if p["status"] != FRIENDLY][:6]})
        if not replay and self.screen is not None:
            d["screen"] = {"pending": True}
            self.screen.request(d["id"], kind)
        return d

    def attach_capture(self, rec_id: str, result: dict):
        """Called by the ScreenWatcher thread with what was read off the screen."""
        with self.lock:
            d = next((x for x in self.deaths if x.get("id") == rec_id), None)
            if not d:
                return
            d["screen"] = result
            self.dirty = True
            self.store.write({"type": "screen_capture", "cat": "combat", "ts": d["ts"], "incident": d["how"],
                              **{k: result.get(k) for k in ("names", "files", "error")}, "text": (result.get("text") or "")[:1500]})
            names = result.get("names") or []
            if names:
                item = self._feed({"ts": d["ts"], "cat": "combat", "type": "screen_names"},
                                  f"Read on your screen after '{d['how']}': " + ", ".join(n["name"] for n in names),
                                  "warn", alert=True)
                self._pending_items.append(item)

    # ----- read off the HUD (hudreader.py, another thread) -----------------------------------------------------
    def _canonical(self, read: str) -> str:
        """A handle as OCR read it ("SOMEPILOT99", "Pilotl122") -> the spelling we already know, if any."""
        k = name_key(read)
        for n in list(self.esp) + list(self.contacts.data):
            if name_key(n) == k:
                return n
        if self.intel is not None:
            for r in self.intel.dossier():
                if name_key(r["name"]) == k:
                    return r["name"]
        return read

    def screen_target(self, name: str, dist: str, ship: str | None, faction: str | None):
        """You targeted a player: the handle under the crosshair (and their ship from the target panel)."""
        with self.lock:
            name = self._canonical(name)
            if self._is_me(name):
                return
            detail = "you targeted them" + (f" in {ship}" if ship else "") + f", {dist} away"
            if faction and faction.lower() not in ("unknown", ""):
                detail += f" ({faction})"
            item = self._sight(name, _now_iso(), "target", detail)
            if item:
                self._pending_items.append(item)
            self.dirty = True

    def screen_chat(self, names: list[str]):
        """Names that spoke on [GLOBAL] chat: they are on your server. Tallied per server; a player on the hostile
        dossier (or marked hostile) talking there raises one alert per server."""
        with self.lock:
            shard = self.shard
            if not shard:
                return
            seen = self.chat_players.setdefault(shard, {})
            now = _now_iso()
            for read in names:
                name = self._canonical(read)
                k = name_key(name)
                if self._is_me(name):
                    continue
                if k not in seen:   # a misread of someone already heard? (OCR varies between reads)
                    k = next((key for key, c in seen.items() if same_player(name, c["name"])), k)
                if k in seen:
                    c = seen[k]
                    c["last"] = now
                    c["variants"][name] += 1
                    c["name"] = c["variants"].most_common(1)[0][0]   # the spelling read most often wins
                    continue
                if len(seen) >= 500:
                    continue      # bounded (a full server is ~100 players)
                seen[k] = {"name": name, "first": now, "last": now, "variants": Counter({name: 1})}
                hostile = (self.intel is not None and self.intel.is_foe(name)) or                     (self.contacts.data.get(name) or {}).get("status") == HOSTILE
                if hostile and (shard, k) not in self._chat_alerted:
                    self._chat_alerted.add((shard, k))
                    hits = self.intel.hits(name) if self.intel is not None else 0
                    self._pending_items.append(self._feed(
                        {"ts": _now_iso(), "cat": "esp", "type": "chat_hostile"},
                        f"HOSTILE on your server: {name} (talked in Global chat)", "bad", alert=True,
                        detail=f"has hit your group {hits} time(s)" if hits else "marked hostile"))
            self.dirty = True

    def players_here(self) -> dict:
        """How many players we know are on the current server: seen by the log (sightings on this shard) plus
        everyone who talked on Global chat here, each counted once."""
        with self.lock:
            return self._players_here()

    def _players_here(self) -> dict:
        shard = self.shard
        if not shard:
            return {"total": 0, "chat": 0, "seen": 0, "friendly": 0}
        here = {name_key(n): n for n, e in self.esp.items() if e.get("shard") == shard}
        chat = self.chat_players.get(shard) or {}
        everyone = {**{k: c["name"] for k, c in chat.items()}, **here}
        friendly = sum(1 for n in everyone.values() if self._status_of(n) == FRIENDLY)
        return {"total": len(everyone), "chat": len(chat), "seen": len(here), "friendly": friendly}

    def _status_of(self, name: str) -> str:
        e = self.esp.get(name)
        if e:
            return self._status_for(e)
        c = (self.contacts.data.get(name) or {}).get("status")
        if c in (HOSTILE, FRIENDLY):
            return c
        return HOSTILE if self.intel is not None and self.intel.is_foe(name) else UNKNOWN

    def _chat_view(self) -> dict:
        """Who talked on Global chat on the current server (newest first) and the server's player tally."""
        chat = self.chat_players.get(self.shard) or {} if self.shard else {}
        nearby = {name_key(n) for n, e in self.esp.items() if e.get("shard") == self.shard}
        rows = [{"name": c["name"], "first": c["first"], "last": c["last"], "status": self._status_of(c["name"]),
                 "nearby": k in nearby} for k, c in chat.items()]
        rows.sort(key=lambda r: r["last"] or "", reverse=True)
        return {"players": rows[:200], "here": self._players_here()}

    def known_names(self) -> set[str]:
        with self.lock:
            return set(self.esp) | set(self.contacts.data) | set(self._flyer_base)

    def take_pending_items(self) -> list[dict]:
        with self.lock:
            items, self._pending_items = self._pending_items, []
            return items

    def _on_medbed(self, ev, replay):
        if self._is_me(ev["actor"]):
            healed = ", ".join(ev["healed"]) or "general"
            where = f" ({ev['vehicle']})" if ev.get("vehicle") else ""
            return [self._feed(ev, f"Med bed treatment{where}: {healed}", "good")]

    def _on_actor_death(self, ev, replay):
        """The game's older <Actor Death> kill line (older builds); full PvP/PvE/FPS classification."""
        victim, killer = ev["victim"], ev["killer"]
        vnpc, knpc = is_npc(victim), is_npc(killer)
        fps = ev["damage_type"].lower() == "bullet"
        if victim == killer:
            kind = "suicide"
        elif knpc and not vnpc:
            kind = "fps_death" if fps else "death"
        elif not knpc and vnpc:
            kind = "fps_pve_kill" if fps else "pve_kill"
        elif not knpc and not vnpc:
            kind = "fps_pvp_kill" if fps else "pvp_kill"
        else:
            kind = "npc_kill"
        self.counts["actor_death:" + kind] += 1
        if self._is_me(killer, ev["killer_id"]) and victim != killer:
            self.my["fps_kills" if fps else "kills"] += 1
        if self._is_me(victim, ev["victim_id"]):
            self.my["deaths"] += 1
            self._record_incident(ev, "death", f"Killed by {killer} ({ev['weapon']})", replay, killer=killer,
                                  reason=ev["damage_type"])
        sb = self.scoreboard.setdefault(killer, {"name": killer, "npc": knpc, "kills": 0, "disables": 0, "other": 0,
                                                 "ships": Counter(), "last": ev["ts"]})
        sb["kills"] += 1
        items = [self._feed(ev, f"{killer} killed {victim} ({kind.replace('_', ' ')}, {ev['weapon']})",
                            "bad" if self._is_me(victim) else "info")]
        hostile = self._is_me(victim) and not knpc
        items.append(self._sight(killer, ev["ts"], "kill", f"killed {victim}", hint=HOSTILE if hostile else None,
                                 persist=hostile, replay=replay))
        items.append(self._sight(victim, ev["ts"], "killed", f"killed by {killer}", replay=replay))
        return items

    # esp ----------------------------------------------------------------------
    def _on_carriage(self, ev, replay):
        """Someone stepped into / out of an elevator car the game has loaded: one in the same station or spaceport
        (all its hangar elevators), so nearby - but only "with you" when you were in that very car."""
        name = ev["name"].strip()
        items = self._learn_id(ev["id"], name)
        if self._is_me(name):
            self._my_car = ev.get("car") if ev["action"] == "entered" else None
            return items
        if ev["action"] == "entered":
            kind, place = ev.get("kind") or "elevator", ev.get("place")
            if ev.get("car") and ev.get("car") == self._my_car:
                detail = f"rode the same {kind} as you" + (f" ({place})" if place else "")
            else:
                detail = f"used an {kind} at {place}" if place else f"used an {kind} nearby"
            items.append(self._sight(name, ev["ts"], "lift", detail, replay=replay))
        return items

    def _on_party_presence(self, ev, replay):
        """'Party: X connected / disconnected' - a party member logged in or out of the game."""
        if self._is_me(ev["name"]):
            return None
        self.party.add(ev["name"])
        on = ev["online"]
        return [self._sight(ev["name"], ev["ts"], "party", "came online" if on else "went offline", FRIENDLY, on,
                            replay),
                self._feed(ev, f"{ev['name']} {'came online' if on else 'went offline'} (party)", "muted")]

    def _on_party_invite(self, ev, replay):
        return [self._sight(ev["name"], ev["ts"], "party", "invited you to their party", FRIENDLY, False, replay),
                self._feed(ev, f"Party invite from {ev['name']}", "info")]

    def _rate_ok(self, name: str, ts: str | None, gap: float = 120) -> bool:
        """At most one sighting per player per `gap` s from the chatty sources (they come in bursts)."""
        t = ts_epoch(ts)
        if t - self._close_seen.get(name, 0) < gap:
            return False
        self._close_seen[name] = t
        return True

    def _on_player_zone(self, ev, replay):
        """A player's character crossing between zones near you (CPhysicalProxy lines)."""
        if self._is_me(ev["name"]) or not self._rate_ok("zone:" + ev["name"], ev["ts"]):
            return None
        where = pretty_dest(ev["zone"]) if ev.get("zone") and ev["zone"] != "null" else None
        return [self._sight(ev["name"], ev["ts"], "nearby", f"moved through {where}" if where else "was in your area",
                            replay=replay)]

    def _on_player_tool(self, ev, replay):
        items = self._learn_id(ev["id"], ev["name"]) if ev.get("id") else []
        if self._is_me(ev["name"]) or not self._rate_ok("tool:" + ev["name"], ev["ts"]):
            return items
        return list(items or []) + [self._sight(ev["name"], ev["ts"], "nearby", f"using {ev['tool']} near you",
                                                replay=replay)]

    def _on_qt_crew(self, ev, replay):
        if self._is_me(ev["name"]) or not self._rate_ok("qt:" + ev["name"], ev["ts"], 600):
            return None
        return [self._sight(ev["name"], ev["ts"], "crew", "in your ship when it jumped", replay=replay)]

    SHIP_FRESH_S = 10 * 60   # a nearby ship counts as "nearby now" for this long

    def _on_ship_near(self, ev, replay):
        """A player ship loaded in around you (its ATC reset). At a station (armistice zone) these are the parked
        ships - listed quietly, not shared. Out in the field each one is a ship arriving near you: feed, alert for
        combat ships, and shared with the group unless someone there reported this very ship first."""
        sid = ev["ship_id"]
        if sid in self.ships_near:
            self.ships_near[sid]["last"] = ev["ts"]
            return None
        if self.location.get("ship") and ev["ship"] == self.location["ship"]:
            return None          # the ship you're in / just boarded
        # In a station / landing zone (or not known yet), or within 3 minutes of leaving one: the station's parked
        # ships keep loading in as you fly off (seen leaving Orison: four more ships in the next two minutes).
        parked = self.location.get("armistice") is not False or             0 <= ts_epoch(ev["ts"]) - getattr(self, "_left_station", -1e12) < 180
        where = self.place_now() or self.location.get("jurisdiction")
        combat = is_combat_ship(ev["vehicle_class"])
        self.ships_near[sid] = {"id": sid, "ship": ev["ship"], "cls": ev["vehicle_class"], "first": ev["ts"],
                                "last": ev["ts"], "place": where, "shard": self.shard, "parked": parked,
                                "combat": combat, "by": ["you"]}
        if len(self.ships_near) > 400:   # bounded: drop the oldest
            for k in sorted(self.ships_near, key=lambda k: self.ships_near[k]["first"] or "")[:100]:
                self.ships_near.pop(k, None)
        if parked:
            return None
        if not replay:
            self._outbox.append({"k": "ship", "id": sid, "ship": ev["ship"], "cls": ev["vehicle_class"],
                                 "ts": ev["ts"], "place": where, "shard": self.shard,
                                 "server": self._server_label(self.shard)})
        return [self._feed(ev, f"Nearby ship: {ev['ship']}" + (f" at {where}" if where else ""),
                           "warn" if combat else "info", alert=combat and not replay,
                           detail="a combat ship" if combat else None)]

    def _remote_ship(self, peer: str, p: dict) -> list:
        """A group member's nearby ship. The same ship reported by several members (crew of one capital ship, or
        two of you at one place) is one entry, "seen by" each of them."""
        sid = str(p.get("id") or "")[:20]
        ship = str(p.get("ship") or "")[:60]
        if not sid.isdigit() or not ship or not ts_epoch(p.get("ts")):
            return []
        e = self.ships_near.get(sid)
        if e:
            if peer not in e["by"]:
                e["by"].append(peer)
            return []
        cls = str(p.get("cls") or "")[:60]
        place = (str(p["place"])[:60] if p.get("place") else None)
        combat = is_combat_ship(cls)
        self.ships_near[sid] = {"id": sid, "ship": ship, "cls": cls, "first": p["ts"], "last": p["ts"],
                                "place": place, "shard": p.get("shard"), "parked": False, "combat": combat,
                                "by": [peer]}
        same = p.get("shard") == self.shard
        fresh = time.time() - ts_epoch(p["ts"]) < self.SHIP_FRESH_S
        if not fresh:
            return []
        where = f" at {place}" if place else ""
        return [self._feed({"ts": p["ts"], "cat": "esp", "type": "party_ship"},
                           f"{ship} near {peer}{where}" + ("" if same else f" ({p.get('server') or 'another server'})"),
                           "warn" if combat and same else "info", alert=combat and same,
                           detail="a combat ship" if combat else None)]

    def _ships_view(self) -> list:
        now = time.time()
        rows = []
        for e in self.ships_near.values():
            rows.append({"id": e["id"], "ship": e["ship"], "first": e["first"], "last": e["last"], "place": e["place"],
                         "parked": e["parked"], "combat": e["combat"], "by": list(e["by"]),
                         "here": e["shard"] == self.shard,
                         "active": e["shard"] == self.shard and now - ts_epoch(e["last"]) < self.SHIP_FRESH_S})
        rows.sort(key=lambda r: r["first"] or "", reverse=True)
        return rows[:150]

    def _on_player_close(self, ev, replay):
        """A player on foot right next to you (their character's animation / position warnings). Written in bursts:
        reported at most once every 2 minutes per player."""
        name, t = ev["name"], ts_epoch(ev["ts"])
        if self._is_me(name) or t - self._close_seen.get(name, 0) < 120:
            return None
        self._close_seen[name] = t
        return [self._sight(name, ev["ts"], "close", "on foot right next to you", replay=replay)]

    def _on_party_join(self, ev, replay):
        self.party.add(ev["name"])
        return [self._sight(ev["name"], ev["ts"], "party", "joined your party", FRIENDLY, True, replay),
                self._feed(ev, f"{ev['name']} joined the party", "good")]

    def _on_party_leave(self, ev, replay):
        self.party.discard(ev["name"])
        return [self._sight(ev["name"], ev["ts"], "party", "left your party", FRIENDLY, False, replay)]

    def _on_party_leader(self, ev, replay):
        if not self._is_me(ev["name"]):
            self.party.add(ev["name"])
        return [self._sight(ev["name"], ev["ts"], "party", "became party leader", FRIENDLY, True, replay)]

    def _on_friend_added(self, ev, replay):
        return [self._sight(ev["name"], ev["ts"], "friend", "added as friend", FRIENDLY, True, replay),
                self._feed(ev, f"Friend added: {ev['name']}", "good")]

    def _on_crew_join(self, ev, replay):
        return [self._sight(ev["name"], ev["ts"], "crew", f"joined channel {ev['channel']}", FRIENDLY, True, replay)]

    def _on_crew_leave(self, ev, replay):
        return [self._sight(ev["name"], ev["ts"], "crew", f"left channel {ev['channel']}", FRIENDLY, False, replay)]

    def _on_channel_join(self, ev, replay):
        self.location["ship"] = ev["ship"]
        if self._is_me(ev["owner"]):
            return [self._feed(ev, f"Boarded your {ev['ship']}", "muted")]
        return [self._sight(ev["owner"], ev["ts"], "crew", f"you boarded their {ev['ship']}", FRIENDLY, True, replay),
                self._feed(ev, f"Boarded {ev['owner']}'s {ev['ship']}", "muted")]

    def _on_channel_leave(self, ev, replay):
        if self.location.get("ship") == ev["ship"]:
            self.location["ship"] = None

    # your ships & gear -----------------------------------------------------------
    def _on_vehicle_release(self, ev, replay):
        if self.me["geid"] and ev["geid"] != self.me["geid"]:
            return None
        return [self._feed(ev, f"Left the pilot seat of {ev['ship']}", "muted")]

    def _on_attach(self, ev, replay):
        if ev["port"] == "Body_ItemPort" and self.me["name"] and ev["player"].lower() == self.me["name"].lower():
            self._my_bodies.add(ev.get("entity_id"))   # lets us tell YOUR corpse from other bodies near you
        self.loadout.feed(ev, self.me["name"])

    def _on_equip(self, ev, replay):
        self.loadout.feed(ev, self.me["name"])

    def _on_store(self, ev, replay):
        self.loadout.feed(ev, self.me["name"])

    def _ships(self, merged: dict) -> dict:
        """The ship you're in (status bar), and known item prices (gear value of a death)."""
        srv = self.servers
        with srv.lock:
            key = (len(srv.files), srv.scan_status)
            if key != getattr(self, "_ship_base_key", None):
                self._prices_base = merge_prices([f.get("prices", {}) for f in srv.files.values()])
                self._ship_base_key = key
            prices = {**self._prices_base, **merge_prices([srv.live_prices.result()])}
            current = srv.live_ships.current()
        # (The Ships tab with per-ship hours, the loadout and "what players fly" was removed in 0.17.0: what other
        # players fly is on their Sightings card, and your ships' losses and claim costs are on the Economy tab.)
        return {"current": current, "_prices": prices}

    def _on_qt(self, ev, replay):
        """Your own quantum jumps: where you arrived is where you are (the Mining tab's location, mining.py)."""
        if ev["stage"] == "select" and ev.get("dest"):
            self.location["qt_dest"] = ev["dest"]
        elif ev["stage"] == "arrive" and self.location.get("qt_dest"):
            self.location["arrived"] = self.location["qt_dest"]

    def _on_qt_party(self, ev, replay):
        return [self._sight(ev["name"], ev["ts"], "quantum", f"party quantum calibration {ev['stage']}", FRIENDLY,
                            False, replay)]

    def _on_qt_incoming(self, ev, replay):
        return [self._sight(ev["name"], ev["ts"], "quantum", "quantum travelling to your location", FRIENDLY, False,
                            replay), self._feed(ev, f"{ev['name']} is QT-ing to your location", "info")]

    # economy ------------------------------------------------------------------
    def _on_asop_open(self, ev, replay):
        """A Fleet Manager terminal opened: the wallet reader watches the screen for a claim and its fee."""
        if not replay and self.wallet is not None:
            self.wallet.asop_opened()

    def _on_uec_request(self, ev, replay):
        return [self._sight(ev["name"], ev["ts"], "money", f"offered you {ev['amount']:,} aUEC", FRIENDLY, False,
                            replay)]

    def _on_uec_received(self, ev, replay):
        self.money["received"] += ev["amount"]
        self.transfers.append({"ts": ev["ts"], "from": ev["name"], "amount": ev["amount"]})
        return [self._sight(ev["name"], ev["ts"], "money", f"sent you {ev['amount']:,} aUEC", FRIENDLY, True, replay),
                self._feed(ev, f"Received {ev['amount']:,} aUEC from {ev['name']}", "good")]

    def _on_uec_sent(self, ev, replay):
        self.money["sent"] += ev["amount"]
        self.transfers.append({"ts": ev["ts"], "to": ev["name"], "amount": -ev["amount"]})
        return [self._sight(ev["name"], ev["ts"], "money", f"you sent them {ev['amount']:,} aUEC", FRIENDLY, True,
                            replay),
                self._feed(ev, f"Sent {ev['amount']:,} aUEC to {ev['name']}", "muted")]

    def _on_shop_request(self, ev, replay):
        remember_shop_request(self._pending_shop, ev)

    def _on_shop_response(self, ev, replay):
        req = take_shop_request(self._pending_shop, ev["shop_id"])
        if not req:
            return None
        ok = ev["result"].lower() == "success"
        rec = {"ts": req["ts"], "shop": req["shop"], "item": req["item"], "quantity": req["quantity"],
               "price": req["price"], "kind": req["kind"], "ok": ok}
        self.store.write({"type": "purchase", "cat": "economy", **rec})
        if not ok:
            return [self._feed(ev, f"Shop {req['kind']} failed: {req['item']}", "warn")]
        self.purchases.append(rec)
        if req["kind"] == "sell":
            self.money["sold"] += req["price"]
        else:
            self.money["spent"] += req["price"]
        return [self._feed(ev, f"{'Sold' if req['kind'] == 'sell' else 'Bought'} {req['quantity']}x {req['item']} "
                               f"for {req['price']:,.0f} aUEC", "info")]

    # missions -----------------------------------------------------------------
    def _contract_for(self, ev, create: bool = True) -> dict | None:
        mid = ev.get("mission_id")
        if mid and mid in self.contracts:
            return self.contracts[mid]
        name = ev.get("name")
        if name:
            for key in reversed(self.contract_order):
                c = self.contracts[key]
                if c["name"] == name and c["status"] == "accepted":
                    if mid and c["key"] != mid:  # learn the mission id
                        self.contracts[mid] = c
                    return c
        if not create or not name:
            return None
        key = mid or f"{name}@{ev.get('ts')}"
        c = {"key": key, "name": name, "status": "accepted", "rep": ev.get("rep"), "bp": ev.get("bp", False),
             "accepted": ev.get("ts"), "ended": None, "objectives": [], "blueprints": [], "payout": None}
        self.contracts[key] = c
        self.contract_order.append(key)
        return c

    def _on_contract(self, ev, replay):
        st = ev["status"]
        if st == "shared":  # a party member shared it with you: same as accepting it
            st = "accepted"
        if st == "accepted":
            c = self._contract_for(ev)
            c["rep"] = ev.get("rep") or c["rep"]
            c["bp"] = ev.get("bp") or c["bp"]
            return [self._feed(ev, f"Contract accepted: {ev['name']}", "info")]
        c = self._contract_for(ev)
        c["status"] = "complete" if st in ("complete", "completed") else st
        c["ended"] = ev["ts"]
        if ev.get("rep"):
            c["rep"] = ev["rep"]
        c["bp"] = c["bp"] or ev.get("bp", False)
        if c["status"] == "complete":
            self.money["contracts_done"] += 1
            self.money["rep"] += c["rep"] or 0
        sev = {"complete": "good", "failed": "bad"}.get(c["status"], "warn")
        rep = f" (+{c['rep']} rep)" if c["rep"] and c["status"] == "complete" else ""
        return [self._feed(ev, f"Contract {c['status']}: {c['name']}{rep}", sev)]

    def _on_objective(self, ev, replay):
        c = self._contract_for(ev, create=False)
        if c:
            c["objectives"].append({"ts": ev["ts"], "status": ev["status"], "text": ev["text"]})

    def _on_end_mission(self, ev, replay):
        c = self.contracts.get(ev["mission_id"])
        if c and c["status"] == "accepted":
            c["status"] = ev["completion"].lower()
            c["ended"] = ev["ts"]

    def _on_blueprint(self, ev, replay):
        t = ts_epoch(ev["ts"])
        linked = None
        for key in reversed(self.contract_order):
            c = self.contracts[key]
            if c["status"] == "complete" and c["ended"] and t - ts_epoch(c["ended"]) < 180:
                linked = c
                break
        if not linked:
            for key in reversed(self.contract_order):
                c = self.contracts[key]
                if c["status"] == "accepted" and c["bp"]:
                    linked = c
                    break
        rec = {"ts": ev["ts"], "name": ev["name"], "contract": linked["name"] if linked else None,
               "location": self.location.get("jurisdiction")}
        if linked:
            linked["blueprints"].append(ev["name"])
        self.session_blueprints.append(rec)
        self.store.add_blueprint(rec)
        src = f" from '{linked['name']}'" if linked else ""
        return [self._feed(ev, f"Blueprint received: {ev['name']}{src}", "good")]

    # mining -------------------------------------------------------------------
    def _on_rock_nearby(self, ev, replay):
        key = ev.get("entity_id") or (ev["rock_class"], ev["ts"])
        if key in self.rock_ids:
            return None
        self.rock_ids.add(key)
        self.rocks[ev["rock"]] += 1
        self.rock_recent.append({"ts": ev["ts"], "rock": ev["rock"],
                                 "location": self.location.get("jurisdiction")})
        # the log names the type ("MineableRock_FPS_Jaclium_small") but only now and then (when its effect streams
        # in) and not where - so we note where you were: your mining place / last quantum target, else jurisdiction
        mineral = ev["rock"].split(" (")[0]
        kind = ev["rock_class"].replace("MineableRock_", "").split("_")[0]
        kind = "hand" if kind == "FPS" else "ROC" if kind == "GroundVehicle" else "ship"
        r = self.rock_seen.setdefault(f"{mineral}|{kind}", {"rock": mineral, "kind": kind, "n": 0, "first": ev["ts"],
                                                            "last": ev["ts"], "places": Counter()})
        r["n"] += 1
        r["last"] = max(r["last"] or "", ev["ts"] or "")
        where = (self.place_now() if self.place_now else None) or self.location.get("jurisdiction")
        if where:
            r["places"][where] += 1

    # ---------------------------------------------------------- external input
    def set_contact(self, name: str, status: str | None):
        with self.lock:
            if status in (HOSTILE, FRIENDLY):
                self.contacts.data[name] = {"status": status, "origin": "manual", "since": _now_iso()}
            else:
                self.contacts.data.pop(name, None)
            self.contacts.save()
            self.dirty = True

    def set_payout(self, key: str, amount: int | None):
        with self.lock:
            c = self.contracts.get(key)
            if not c:
                return False
            c["payout"] = amount
            self.store.write({"type": "contract_payout", "cat": "economy", "ts": _now_iso(),
                              "contract": c["name"], "amount": amount})
            self.dirty = True
            return True

    def add_sample(self, sample: dict):
        # Not "dirty": samples reach the dashboard one at a time as their own small event, so a
        # 2-second CPU/RAM tick doesn't resend the whole state (that used to include all 1800 samples).
        with self.lock:
            self.samples.append(sample)

    def clear_samples(self, fps_only: bool = False):
        with self.lock:
            if fps_only:
                kept = [{k: v for k, v in s.items() if k not in ("fps", "shown_fps")} for s in self.samples]
                self.samples.clear()
                self.samples.extend(kept)
            else:
                self.samples.clear()

    def sample_list(self) -> list[dict]:
        with self.lock:
            return list(self.samples)

    def set_game(self, running: bool, proc: dict):
        with self.lock:
            if running != self.game_running:
                self.dirty = True   # CPU/RAM changes alone travel with the sample event
            self.game_running, self.game_proc = running, proc
            self.servers.game_running = running   # no game = no current server, even if the log never said so

    # ------------------------------------------------------------- flyers
    def _flyers(self) -> dict:
        srv = self.servers
        with srv.lock:
            key = srv.files_key()
            if key != self._flyer_base_key:  # old-log part only changes when the scan adds files / the scope changes
                self._flyer_base = merge_players([f.get("players", {}) for f in srv.used_files()])
                self._flyer_base_key = key
            live = srv.live_players.result()
        merged = merge_players([self._flyer_base, live])
        self._merged_players = merged
        rows, totals = flyer_rows(merged, self.contacts.data, self.orgs,
                                  int(self.settings.get("flyer_min_fights")), int(self.settings.get("flyer_min_days")))
        if self.orgs:
            self.orgs.request([r["name"] for r in rows[:80]])
        return {"rows": rows, "totals": totals, "known_players": len(merged),
                "org_lookup": bool(self.settings.get("org_lookup"))}

    def _org(self, name: str) -> dict | None:
        return self.orgs.get(name) if self.orgs else None

    # ------------------------------------------------------------- snapshot
    def snapshot(self) -> dict:
        """The dashboard's complete view (keys listed in docs/dashboard.md). Sent up to twice a second while
        things change: every list here must be bounded, and nothing that grows by the second belongs here."""
        with self.lock:
            active_win = float(self.settings.get("esp_active_minutes")) * 60
            newest = max([ts_epoch(e["last_seen"]) for e in self.esp.values()] + [time.time() - 3600 * 24 * 365])
            now = max(time.time(), newest) if self.game_running else newest
            esp = []
            for e in self.esp.values():
                last = ts_epoch(e["last_seen"])
                esp.append({"name": e["name"], "status": self._status_for(e), "auto": e["auto"],
                            "manual": (self.contacts.data.get(e["name"]) or {}).get("origin") == "manual",
                            "first_seen": e["first_seen"], "last_seen": e["last_seen"], "count": e["count"],
                            "sources": dict(e["sources"]), "events": list(e["events"]),
                            "org": self._org(e["name"]), "via": sorted(e.get("via") or []),
                            "active": (now - last) <= active_win and (e["shard"] == self.shard)})
            esp.sort(key=lambda x: x["last_seen"] or "", reverse=True)
            if self.orgs:
                self.orgs.request([p["name"] for p in esp if p["active"]] + [p["name"] for p in esp[:40]])
            contracts = [self.contracts[k] for k in self.contract_order]
            seen = set()
            clist = []
            for c in reversed(contracts):
                if id(c) in seen:
                    continue
                seen.add(id(c))
                clist.append(c)
            payouts = sum((c.get("payout") or 0) for c in clist)
            flyers = self._flyers()
            merged = self._merged_players
            for p in esp:
                m = merged.get(p["name"]) or {}
                f = m.get("flies")
                p["flies"] = dict(Counter(f).most_common(4)) if f else {}
                p["killed_me"], p["disabled_me"] = m.get("killed_me", 0), m.get("disabled_me", 0)
            ships = self._ships(merged)
            prices = ships.pop("_prices")
            deaths = []
            for d in list(self.deaths)[::-1]:
                d = dict(d)
                if d.get("gear"):
                    d["gear_value"] = gear_value(prices, d["gear"])
                    d["gear_named"] = [pretty_item(g) for g in d["gear"]]
                deaths.append(d)
            sb = sorted(({**v, "ships": dict(v["ships"])} for v in self.scoreboard.values()),
                        key=lambda v: (v["kills"], v["disables"], v["other"]), reverse=True)
            return {
                "me": self.me, "shard": self.shard, "location": self.location,
                "game": {"running": self.game_running, **self.game_proc},
                "counts": dict(self.counts), "my": dict(self.my),
                "combat": {"kills": list(self.kills)[-500:][::-1], "scoreboard": sb,
                           "ships": [{"ship": k, **v} for k, v in sorted(self.ships.items(),
                                                                         key=lambda kv: -sum(kv[1].values()))],
                           "deaths": deaths},
                "ships": ships,
                "esp": esp,
                "chat": self._chat_view(),
                "ships_near": self._ships_view(),
                "exec_hangar": exec_config(self.settings.get("exec_anchor")),
                "rocks_seen": sorted(({"rock": r["rock"], "kind": r["kind"], "n": r["n"], "first": r["first"],
                                       "last": r["last"], "places": [[p, c] for p, c in r["places"].most_common(3)]}
                                      for r in self.rock_seen.values()), key=lambda r: r["last"] or "", reverse=True)[:40],
                "contacts": self.contacts.data,
                "economy": {"purchases": list(self.purchases)[::-1], "transfers": list(self.transfers)[::-1],
                            "spent": self.money["spent"], "sold": self.money["sold"],
                            "received": self.money["received"], "payouts": payouts,
                            "sent": self.money["sent"],
                            "net": self.money["received"] + self.money["sold"] + payouts - self.money["spent"]
                            - self.money["sent"],
                            "contracts_done": self.money["contracts_done"], "rep": self.money["rep"],
                            "contracts": clist},
                "blueprints": {"session": self.session_blueprints[::-1], "all": self.store.blueprints[::-1]},
                "perf": {"system": self.system, "levels": list(self.levels)[::-1]},   # samples: bootstrap + "sample" events
                "mining": self.mining_view() if self.mining_view else None,
                "servers": self.servers.summary(),
                "logs": self.servers.scope_info(),
                "clips": self.clips_view() if self.clips_view else None,
                "intel": {"threats": self.intel.threats(), "dossier": self.intel.dossier()} if self.intel else None,
                "flyers": flyers,
                "party": self.party_status(),
                "update": self.update_info(),
                "settings": self.settings.values,
                "history": self.history_info(),
                "default_nostr_relays": DEFAULT_NOSTR_RELAYS,
            }

    def feed_list(self, n: int = 400) -> list[dict]:
        with self.lock:
            return list(self.feed)[-n:]
