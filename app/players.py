"""Frequent flyers: players you keep running into, with your record against each of them,
plus their RSI organization (looked up on the public RSI citizen page, cached).

Combat data comes from <Vehicle Destroyed> lines (current builds do not log on-foot kills):
  * "killed you"  = they destroyed a ship you own (reason Combat)
  * "you killed"  = you destroyed a ship they own. The log only gives the owner's id, so the
                    name is resolved from ids seen elsewhere (kill lines, trams, deaths, login).
"""
from __future__ import annotations

import html
import json
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

from .parsers.common import entity_killer, is_kill, is_npc, local_day, pretty_ship

HANDLE_RE = re.compile(r"^[A-Za-z0-9_-]{2,60}$")
FRIENDLY_EVENTS = {"party_join", "party_leave", "party_leader", "friend_added", "crew_join", "crew_leave",
                   "qt_party", "qt_incoming", "uec_received", "uec_request", "uec_sent", "party_presence",
                   "party_invite"}
SEEN_EVENTS = FRIENDLY_EVENTS | {"carriage", "player_close", "player_zone", "player_tool", "qt_crew"}


class EncounterBuilder:
    """Per-log-file player facts. Results are cached per LogBackups file."""

    def __init__(self):
        self.me: str | None = None
        self.my_geid: str | None = None
        self.ids: dict[str, str] = {}
        self.players: dict[str, dict] = {}
        self._pending: list[tuple] = []  # (owner_id, ship, ts, shard, full) for ships you destroyed
        self._flown: list[tuple] = []    # (owner_id, ship) for every player ship destroyed/disabled near you
        self._flown_vids: set[str] = set()

    def _p(self, name: str) -> dict:
        p = self.players.get(name)
        if p is None:
            p = {"name": name, "killed_me": 0, "i_killed": 0, "disabled_me": 0, "i_disabled": 0, "seen": 0,
                 "first": None, "last": None, "days": set(), "my_ships_lost": Counter(), "their_ships": Counter(),
                 "shards": Counter(), "friendly_hits": 0, "events": [], "flies": Counter()}
            self.players[name] = p
        return p

    def _touch(self, p, ts, shard, what=None):
        if ts:
            p["first"] = min(filter(None, [p["first"], ts]))
            p["last"] = max(filter(None, [p["last"], ts]))
            d = local_day(ts)
            if d:
                p["days"].add(d)
        if shard:
            p["shards"][shard] += 1
        if what:
            p["events"].append({"ts": ts, "what": what, "shard": shard})
            del p["events"][:-15]

    def _ok(self, name: str | None) -> bool:
        return bool(name) and not is_npc(name) and name != self.me

    def feed(self, ev: dict, shard: str | None = None):
        t, ts = ev["type"], ev.get("ts")
        if t == "login":
            self.me, self.my_geid = ev["name"], ev["geid"]
            self.ids[ev["geid"]] = ev["name"]
        elif t == "nickname" and not self.me:
            self.me, self.my_geid = ev["name"], ev["geid"]
        elif t == "carriage":
            self.ids[ev["id"]] = ev["name"]
            if self._ok(ev["name"]):
                p = self._p(ev["name"])
                p["seen"] += 1
                self._touch(p, ts, shard)
        elif t == "actor_dead":
            self.ids[ev["actor_id"]] = ev["actor"]
        elif t == "player_entity":
            for pl in ev["players"]:
                self.ids[pl["id"]] = pl["name"]
                if self._ok(pl["name"]):
                    p = self._p(pl["name"])
                    p["seen"] += 1
                    self._touch(p, ts, shard)
        elif t == "vehicle_destroyed":
            killer, kid = ev["killer"], ev["killer_id"]
            if self._ok(killer) and not entity_killer(ev):
                self.ids[kid] = killer
            full = ev["to_level"] >= 2
            mine = bool(self.my_geid) and ev["owner_id"] == self.my_geid
            by_me = (self.my_geid and kid == self.my_geid) or (self.me and killer == self.me)
            ship = ev["ship"] or pretty_ship(ev.get("vehicle_class"))
            # Whatever happened to it, a player-owned ship means "this player flies that ship". The owner is
            # only an id here; it's resolved to a name in result() (ids get named by other lines).
            if ev["owner_id"] not in ("0", "") and not mine and ev["vehicle_id"] not in self._flown_vids:
                self._flown_vids.add(ev["vehicle_id"])
                self._flown.append((ev["owner_id"], ship))
            if not is_kill(ev):
                return
            if mine and not by_me and self._ok(killer):
                p = self._p(killer)
                p["killed_me" if full else "disabled_me"] += 1
                if full:
                    p["my_ships_lost"][ship] += 1
                self._touch(p, ts, shard, f"{'destroyed' if full else 'disabled'} your {ship}")
            elif by_me and not mine:
                self._pending.append((ev["owner_id"], ship, ts, shard, full))
            elif self._ok(killer):
                p = self._p(killer)
                p["seen"] += 1
                self._touch(p, ts, shard)
        elif t == "actor_death":  # legacy on-foot/ship kill line (older builds)
            victim, killer = ev["victim"], ev["killer"]
            if self.me and victim == self.me and self._ok(killer):
                p = self._p(killer)
                p["killed_me"] += 1
                self._touch(p, ts, shard, f"killed you ({ev['weapon']})")
            elif self.me and killer == self.me and self._ok(victim):
                p = self._p(victim)
                p["i_killed"] += 1
                self._touch(p, ts, shard, f"you killed them ({ev['weapon']})")
        elif t in SEEN_EVENTS and self._ok(ev.get("name")):
            p = self._p(ev["name"])
            p["seen"] += 1
            if t in FRIENDLY_EVENTS:
                p["friendly_hits"] += 1
            self._touch(p, ts, shard)

    def result(self) -> dict:
        """Resolve ships you destroyed to their owners and return JSON-safe per-player stats.
        Owners whose name is not known yet stay pending (the id may show up later in the log)."""
        still = []
        for owner_id, ship, ts, shard, full in self._pending:
            name = self.ids.get(owner_id)
            if self._ok(name):
                p = self._p(name)
                p["i_killed" if full else "i_disabled"] += 1
                if full:
                    p["their_ships"][ship] += 1
                self._touch(p, ts, shard, f"you {'destroyed' if full else 'disabled'} their {ship}")
            else:
                still.append((owner_id, ship, ts, shard, full))
        self._pending = still
        still = []
        for owner_id, ship in self._flown:
            name = self.ids.get(owner_id)
            if self._ok(name):
                self._p(name)["flies"][ship] += 1
            else:
                still.append((owner_id, ship))
        self._flown = still
        out = {}
        for n, p in self.players.items():
            out[n] = {**p, "days": sorted(p["days"]), "my_ships_lost": dict(p["my_ships_lost"]),
                      "their_ships": dict(p["their_ships"]), "shards": dict(p["shards"]), "flies": dict(p["flies"])}
        return out


def merge_players(chunks: list[dict]) -> dict[str, dict]:
    """Combine per-file results into one record per player."""
    total: dict[str, dict] = {}
    for chunk in chunks:
        for name, p in chunk.items():
            t = total.get(name)
            if t is None:
                t = {"name": name, "killed_me": 0, "i_killed": 0, "disabled_me": 0, "i_disabled": 0, "seen": 0,
                     "first": None, "last": None, "days": set(), "my_ships_lost": Counter(),
                     "their_ships": Counter(), "shards": Counter(), "friendly_hits": 0, "events": [],
                     "flies": Counter()}
                total[name] = t
            for k in ("killed_me", "i_killed", "disabled_me", "i_disabled", "seen", "friendly_hits"):
                t[k] += p.get(k, 0)
            t["first"] = min(filter(None, [t["first"], p.get("first")]), default=None)
            t["last"] = max(filter(None, [t["last"], p.get("last")]), default=None)
            t["days"].update(p.get("days", []))
            t["my_ships_lost"].update(p.get("my_ships_lost", {}))
            t["their_ships"].update(p.get("their_ships", {}))
            t["shards"].update(p.get("shards", {}))
            t["flies"].update(p.get("flies", {}))
            t["events"].extend(p.get("events", []))
    return total


# --------------------------------------------------------------------- orgs
MAIN_ORG_RE = re.compile(r'<div class="main-org[^"]*visibility-(\w*)"(.*?)<span class="deco-separator', re.S)
ORG_NAME_RE = re.compile(r'<a href="/orgs/([A-Za-z0-9_-]+)" class="value[^"]*"[^>]*>([^<]+)</a>')
SID_RE = re.compile(r'Spectrum Identification \(SID\)</span>\s*<strong class="value[^"]*">([^<]+)</strong>')
RANK_RE = re.compile(r'Organization rank</span>\s*<strong class="value[^"]*">([^<]+)</strong>')
ENLISTED_RE = re.compile(r'<span class="label">Enlisted</span>\s*<strong class="value">([^<]+)</strong>')


def parse_citizen_page(page: str) -> dict:
    info = {"status": "unknown", "org": None, "sid": None, "rank": None, "enlisted": None}
    m = ENLISTED_RE.search(page)
    if m:
        info["enlisted"] = html.unescape(m.group(1)).strip()
    m = MAIN_ORG_RE.search(page)
    if not m:
        return info
    vis, body = m.group(1), m.group(2)
    if "NO MAIN ORG" in body:
        info["status"] = "none"
    elif vis == "V":
        n, s, r = ORG_NAME_RE.search(body), SID_RE.search(body), RANK_RE.search(body)
        info.update(status="visible", org=html.unescape(n.group(2)).strip() if n else None,
                    sid=html.unescape(s.group(1)).strip() if s else (n.group(1) if n else None),
                    rank=html.unescape(r.group(1)).strip() if r else None)
    elif vis == "H":
        info["status"] = "hidden"  # the player chose to hide it; we respect that and store nothing else
    elif vis == "R":
        info["status"] = "redacted"
    return info


class OrgLookup(threading.Thread):
    """Looks up players' main org on the public RSI citizen page. Throttled and cached."""
    URL = "https://robertsspaceindustries.com/citizens/{}"
    MAX_AGE = 7 * 86400
    NOT_FOUND_AGE = 86400

    def __init__(self, path: Path, stop: threading.Event, enabled, on_update, interval: float = 3.0):
        super().__init__(name="OrgLookup", daemon=True)
        self.path = path
        self.stop_event = stop
        self.enabled = enabled          # callable -> bool (setting)
        self.on_update = on_update
        self.interval = interval
        self.q: queue.Queue = queue.Queue()
        self.queued: set[str] = set()
        self.failed_until: dict[str, float] = {}
        self.lock = threading.Lock()
        try:
            self.cache: dict[str, dict] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.cache = {}

    def get(self, name: str) -> dict | None:
        return self.cache.get(name.lower())

    def _fresh(self, name: str) -> bool:
        c = self.cache.get(name.lower())
        if not c:
            return False
        age = time.time() - c.get("fetched", 0)
        return age < (self.NOT_FOUND_AGE if c["status"] == "not_found" else self.MAX_AGE)

    def request(self, names):
        if not self.enabled():
            return
        with self.lock:
            for n in names:
                if (n and HANDLE_RE.match(n) and n.lower() not in self.queued and not self._fresh(n)
                        and self.failed_until.get(n.lower(), 0) < time.time()):
                    self.queued.add(n.lower())
                    self.q.put(n)

    def _fetch(self, name: str) -> dict:
        req = urllib.request.Request(self.URL.format(name), headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SCDataLink",
            "Accept": "text/html"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                page = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {"status": "not_found", "org": None, "sid": None, "rank": None, "enlisted": None}
            raise
        return parse_citizen_page(page)

    def run(self):
        while not self.stop_event.is_set():
            try:
                name = self.q.get(timeout=1)
            except queue.Empty:
                continue
            if not self.enabled():
                with self.lock:
                    self.queued.discard(name.lower())
                continue
            try:
                info = self._fetch(name)
                info["fetched"] = time.time()
                with self.lock:
                    self.cache[name.lower()] = info
                    self.queued.discard(name.lower())
                    tmp = self.path.with_suffix(".tmp")
                    tmp.write_text(json.dumps(self.cache), encoding="utf-8")
                    os.replace(tmp, self.path)
                self.on_update()
            except Exception:  # offline, RSI down, layout changed: try again in an hour
                with self.lock:
                    self.queued.discard(name.lower())
                    self.failed_until[name.lower()] = time.time() + 3600
            self.stop_event.wait(self.interval)


def flyer_rows(merged: dict[str, dict], contacts: dict, orgs: OrgLookup | None, min_fights: int = 2,
               min_days: int = 3) -> tuple[list[dict], dict]:
    rows, totals = [], Counter()
    for name, p in merged.items():
        fights = p["killed_me"] + p["i_killed"] + p["disabled_me"] + p["i_disabled"]
        days = len(p["days"])
        totals["killed_me"] += p["killed_me"]
        totals["i_killed"] += p["i_killed"]
        if fights:
            totals["fought"] += 1
        if fights < min_fights and days < min_days:
            continue
        c = contacts.get(name) or {}
        org = orgs.get(name) if orgs else None
        ev = sorted(p["events"], key=lambda e: e["ts"] or "", reverse=True)[:10]
        rows.append({
            "name": name, "fights": fights, "killed_me": p["killed_me"], "i_killed": p["i_killed"],
            "disabled_me": p["disabled_me"], "i_disabled": p["i_disabled"], "seen": p["seen"], "days": days,
            "first": p["first"], "last": p["last"],
            "kd": round(p["i_killed"] / p["killed_me"], 2) if p["killed_me"] else None,
            "my_ships_lost": dict(Counter(p["my_ships_lost"]).most_common()),
            "their_ships": dict(Counter(p["their_ships"]).most_common()),
            "flies": dict(Counter(p.get("flies") or {}).most_common()),
            "shards": [s for s, _ in Counter(p["shards"]).most_common(5)],
            "status": c.get("status") or ("friendly" if p["friendly_hits"] else None),
            "org": org, "events": ev})
    rows.sort(key=lambda r: (r["fights"], r["days"], r["last"] or ""), reverse=True)
    return rows, dict(totals)
