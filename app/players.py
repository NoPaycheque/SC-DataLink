"""Frequent flyers: players you keep running into, with your record against each of them.
(Until 0.19.3 it also looked up each player's RSI organization from their public profile page - removed: the RSI
Terms of Service forbid scraping information about other users.)

Combat data comes from <Vehicle Destroyed> lines (current builds do not log on-foot kills):
  * "killed you"  = they destroyed a ship you own (reason Combat)
  * "you killed"  = you destroyed a ship they own. The log only gives the owner's id, so the
                    name is resolved from ids seen elsewhere (kill lines, deaths, login).
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from .parsers.common import FIGHT_EVENTS, about_me, entity_killer, is_kill, is_npc, local_day, pretty_ship

HANDLE_RE = re.compile(r"^[A-Za-z0-9_-]{2,60}$")
FRIENDLY_EVENTS = {"party_join", "party_leave", "party_leader", "friend_added", "crew_join", "crew_leave",
                   "qt_party", "qt_incoming", "uec_received", "uec_request", "uec_sent", "party_presence",
                   "party_invite"}
SEEN_EVENTS = FRIENDLY_EVENTS     # only what the game shows you (0.19.4: no elevator / entity / desync lines)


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
        if t in FIGHT_EVENTS and not about_me(ev, self.me, self.my_geid):
            return      # someone else's fight (0.19.4, Terms of Service)
        if t == "login":
            self.me, self.my_geid = ev["name"], ev["geid"]
            self.ids[ev["geid"]] = ev["name"]
        elif t == "nickname" and not self.me:
            self.me, self.my_geid = ev["name"], ev["geid"]
        elif t == "actor_dead":
            self.ids[ev["actor_id"]] = ev["actor"]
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


def flyer_rows(merged: dict[str, dict], contacts: dict, min_fights: int = 2,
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
            "events": ev})
    rows.sort(key=lambda r: (r["fights"], r["days"], r["last"] or ""), reverse=True)
    return rows, dict(totals)
