"""Group intel: who has been killing your group, and who your group has been killing (docs/intel.md).

Every app writes a record when the log shows a player destroying or disabling its player's ship (e="lost"), or its
player destroying or disabling another player's ship (e="kill"). Records go to the group in the same encrypted
batches as sightings ({"k": "intel", ...}), are re-sent like mining records so members who were offline catch up,
and are kept in intel.json for 30 days. From them:
  * the hostile dossier - per enemy player: how often they hit the group, who, in what, where, when last;
  * the threat board  - the group's losses of the last 30 minutes, newest first.
Only what the players' own logs showed - no positions, nothing read from the game's memory."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import Counter
from pathlib import Path

from .parsers.common import ts_epoch

log = logging.getLogger(__name__)

KEEP_S = 30 * 86400          # records older than this are dropped
THREAT_S = 30 * 60           # the threat board shows the last half hour
RESEND_S = 24 * 3600         # own records of the last day are re-sent to the group
EVENTS = ("lost", "kill")


def _sys(s: str) -> str:
    return {"stan": "Stanton"}.get(s.lower(), s.capitalize())


# quantum destination ids seen in the user's 4.x logs -> readable names (first match wins)
DEST_RULES = [
    (r"^(PartyMemberMarker|NavPoint_Dynamic)", None),                  # a marker: says nothing about the place
    (r"^MISSION_QT_Distress", "a distress beacon"),
    (r"^MISSION_QT", "a mission beacon"),
    (r"rs_(?:ext|entry|int)_(\w+?)-leo(\d)", lambda m: f"{m[1].upper()}-L{m[2]} station"),
    (r"(?i)^spaceport_", "a spaceport"),
    (r"(?i)^reststop_|^rs_entry", "a rest stop"),
    (r"rs_ext_pyro(\d)_l(\d)", lambda m: f"Pyro {m[1]} L{m[2]} station"),
    (r"rs_ext_pyro(\d)_leo", lambda m: f"Pyro {m[1]} station"),
    (r"rs_ext_(\w+?)-(\w+?)_jp\d", lambda m: f"{_sys(m[1])}-{_sys(m[2])} jump point"),
    (r"^ObjectContainer_RestStop", "a rest stop"),
    (r"(?i)grimhex", "GrimHEX"), (r"(?i)levski", "Levski"), (r"(?i)orison", "Orison"), (r"(?i)area18", "Area18"),
    (r"(?i)lorville", "Lorville"), (r"(?i)new_?babbage", "New Babbage"),
    (r"(?i)^rayari_cluster", "a Rayari cluster"),
    (r"(?i)^ab_mine_(stanton|pyro)(\d)", lambda m: f"a mining base ({m[1].capitalize()} {m[2]})"),
    (r"(?i)^ab_collector_gas", "a gas collector"),
    (r"^OOC_[A-Za-z]+_\w+?_([A-Za-z]+)$", lambda m: m[1].capitalize() if m[1].islower() or m[1][1:].islower() else m[1]),
    (r"^LOC_RR_S(\d)_L(\d)", lambda m: f"S{m[1]} L{m[2]}"),
]


def pretty_dest(dest: str) -> str | None:
    """A quantum destination id from the log, readable (OOC_Stanton_2c_Yela -> Yela, rs_ext_cru-leo1 ->
    CRU-L1 station). Mining locations are named by MiningData.place_for first. None for party / nav markers."""
    for pat, name in DEST_RULES:
        m = re.search(pat, dest)
        if m:
            return name(m) if callable(name) else name
    d = re.sub(r"\{[^}]*\}|\.socpak$", "", dest)
    d = re.sub(r"^(LOC_|OOC_)", "", d)
    return re.sub(r"\s+", " ", d.replace("_", " ")).strip()[:40] or None


def clean_record(p: dict, player: str) -> dict | None:
    """A group member's intel record, checked and trimmed (it came over the network)."""
    def s(v, n=60):
        return str(v).strip()[:n] if isinstance(v, (str, int, float)) and str(v).strip() else None
    e, foe = p.get("e"), s(p.get("foe"), 40)
    if e not in EVENTS or not foe or any(c.isspace() for c in foe) or not s(p.get("id"), 100) \
            or not ts_epoch(s(p.get("ts"), 30)):
        return None
    what = p.get("what") if p.get("what") in ("destroyed", "disabled") else "destroyed"
    return {"id": s(p["id"], 100), "by": player[:40], "e": e, "ts": s(p["ts"], 30), "foe": foe, "what": what,
            "ship": s(p.get("ship")), "place": s(p.get("place")), "server": s(p.get("server"), 30),
            "shard": s(p.get("shard"), 80)}


class IntelLedger:
    MAX = 4000

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        try:
            self.records: list[dict] = json.loads(path.read_text(encoding="utf-8")).get("records", [])
        except (OSError, ValueError, AttributeError):
            self.records = []
        self._prune()
        self._ids = {r.get("id") for r in self.records}
        self._foes = {r["foe"].lower() for r in self.records if r.get("e") == "lost"}
        self._dirty = False
        self.version = 0            # bumped on every change (the dossier is cached per version)
        self._cache = (-1, [])

    def _prune(self):
        cut = time.time() - KEEP_S
        self.records = [r for r in self.records if (ts_epoch(r.get("ts")) or 0) >= cut][-self.MAX:]

    def add(self, rec: dict) -> bool:
        """Yours or a member's. False if already known (re-sends, several relays, a log read again)."""
        with self.lock:
            if not rec or not rec.get("id") or rec["id"] in self._ids:
                return False
            if (ts_epoch(rec.get("ts")) or 0) < time.time() - KEEP_S:
                return False
            self.records.append(rec)
            self.records.sort(key=lambda r: r.get("ts") or "")
            if len(self.records) > self.MAX:
                self._prune()
                self._ids = {r.get("id") for r in self.records}
            self._ids.add(rec["id"])
            if rec.get("e") == "lost":
                self._foes.add(rec["foe"].lower())
            self._dirty = True
            self.version += 1
            return True

    def flush(self):
        """Written from the push loop, not on every add (a log read at start can add hundreds)."""
        with self.lock:
            if not self._dirty:
                return
            self._dirty = False
            data = json.dumps({"records": self.records}, separators=(",", ":"))
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(data, encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            log.exception("saving intel.json failed")

    def own(self, player: str, max_age: float = RESEND_S) -> list[dict]:
        cut = time.time() - max_age
        with self.lock:
            return [r for r in self.records if r.get("by") == player and (ts_epoch(r.get("ts")) or 0) >= cut]

    def is_foe(self, name: str | None) -> bool:
        """Has this player destroyed or disabled a group member's ship (last 30 days)?"""
        return bool(name) and name.lower() in self._foes

    def hits(self, name: str) -> int:
        with self.lock:
            return sum(1 for r in self.records if r["e"] == "lost" and r["foe"].lower() == name.lower())

    def threats(self, now: float | None = None, window: float = THREAT_S) -> list[dict]:
        """The group's ship losses to players in the last half hour, newest first."""
        now = now or time.time()
        with self.lock:
            rows = [dict(r) for r in self.records if r["e"] == "lost" and 0 <= now - (ts_epoch(r["ts"]) or 0) <= window]
        return rows[::-1][:30]

    def dossier(self, limit: int = 60) -> list[dict]:
        """One row per enemy, most dangerous first: [{name, hits, destroyed, lost_to_us, victims, our_ships,
        their_ships, places, servers, first, last, last_place, last_server}]. Members of the group (anyone who
        reported a record) are never on it, so friendly fire doesn't list a friend."""
        with self.lock:
            if self._cache[0] == self.version:
                return self._cache[1]
            recs, version = list(self.records), self.version
        group = {r["by"].lower() for r in recs}
        rows: dict[str, dict] = {}
        for r in recs:
            if r["foe"].lower() in group:
                continue        # friendly fire / a member: not an enemy
            d = rows.setdefault(r["foe"], {"name": r["foe"], "hits": 0, "destroyed": 0, "lost_to_us": 0,
                                           "victims": Counter(), "our_ships": Counter(), "their_ships": Counter(),
                                           "places": Counter(), "servers": Counter(), "first": r["ts"],
                                           "last": r["ts"], "last_place": None, "last_server": None})
            if r["e"] == "lost":
                d["hits"] += 1
                d["destroyed"] += r.get("what") == "destroyed"
                d["victims"][r["by"]] += 1
                if r.get("ship"):
                    d["our_ships"][r["ship"]] += 1
            else:
                d["lost_to_us"] += 1
                if r.get("ship"):
                    d["their_ships"][r["ship"]] += 1
            if r.get("place"):
                d["places"][r["place"]] += 1
            if r.get("server"):
                d["servers"][r["server"]] += 1
            if (r["ts"] or "") >= (d["last"] or ""):
                d["last"] = r["ts"]
                d["last_place"] = r.get("place") or d["last_place"]
                d["last_server"] = r.get("server") or d["last_server"]
        out = []
        for d in rows.values():
            if not d["hits"]:
                continue        # only people who have hit the group are on the dossier
            for k in ("victims", "our_ships", "their_ships", "places", "servers"):
                d[k] = [[n, c] for n, c in d[k].most_common(5)]
            out.append(d)
        out.sort(key=lambda d: (-d["hits"], -(ts_epoch(d["last"]) or 0)))
        out = out[:limit]
        with self.lock:
            self._cache = (version, out)
        return out
