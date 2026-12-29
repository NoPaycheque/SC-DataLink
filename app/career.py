# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Career: what all your logs add up to (docs/career.md). Playtime, ships, places, contracts, deaths, crashes and
disconnects, whether each ship earns its keep, patterns in your deaths, and a recap of one session.

Everything comes from your own Game.log files (servers.ServerHistory caches one CareerBuilder.result() per file), your
own wallet ledger, and - for deaths and landings - what the telemetry said on this PC. Nothing is sent anywhere.
"""
from __future__ import annotations

import json
import os
import threading
from collections import Counter
from pathlib import Path

from .parsers.common import NORMAL_DISCONNECT, ts_epoch

# What a disconnect code or crash usually means, in plain words. Only what the log itself or CIG's own text backs up;
# anything else is shown as "no explanation yet" rather than guessed.
KNOWN_PROBLEMS = [
    ("crash", "EXCEPTION_ACCESS_VIOLATION", "The game crashed",
     "The game tried to use memory it no longer had. It's a bug in the game or a driver, not something you did.",
     ["If it happens at the same moment every time, report it with the draft below.",
      "Update your graphics driver, and undo any overclock (Settings > PC advisor checks both).",
      "Clear the shader cache after a patch: the PC advisor shows its size and folder."]),
    ("crash", "", "The game crashed", "The game stopped by itself. The log names the kind of crash but not the cause.",
     ["Report it with the draft below if it happens again."]),
    ("reason", "timed out after", "The server lost track of you",
     "The game's servers gave up waiting for one of their own services. It isn't your connection.",
     ["Join again: you usually come back where you were.", "If it repeats, pick another server region for a while."]),
    ("reason", "SEGV", "The game server crashed", "The server itself crashed, so everyone on it was dropped.",
     ["Join again. Server crash recovery often puts you back in place."]),
    ("reason", "GeneralSignal", "The game server crashed", "The server itself crashed, so everyone on it was dropped.",
     ["Join again. Server crash recovery often puts you back in place."]),
    ("reason", "Dup Login", "Your account signed in twice",
     "A second session with your account pushed this one out. It can be your own old session still closing.",
     ["Wait a minute and join again.", "If you didn't start another one, change your RSI password."]),
    ("reason", "Player Query failed", "The game couldn't load your character",
     "A service that holds your character didn't answer.", ["Wait a few minutes and try again."]),
]


def explain(kind: str, code: str, detail: str) -> dict:
    text = f"{detail} {code}"
    for k, needle, title, why, tips in KNOWN_PROBLEMS:
        if (k == "crash") == (kind == "game crash") and needle.lower() in text.lower():
            return {"title": title, "why": why, "tips": tips, "known": True}
    return {"title": f"Disconnected (error {code})" if code else "Disconnected", "known": False,
            "why": "SC DataLink has no explanation for this code yet.",
            "tips": ["Join again. If the same code comes back, report it with the draft below."]}


def issue_draft(p: dict, game: str = "") -> str:
    """Text for CIG's Issue Council, from the log only. The player reads it, edits it and posts it themselves."""
    where = f" near {p['place']}" if p.get("place") else ""
    ship = f" in a {p['ship']}" if p.get("ship") else ""
    return "\n".join([
        f"Title: {p['title']}{ship}{where}", f"Version: {game or 'unknown'}", f"When: {p.get('ts') or 'unknown'} (UTC)",
        f"Server: {p.get('server') or 'unknown'}", "", "What happened:",
        f"{p['title']} after {p.get('minutes') or '?'} minutes{ship}{where}.",
        f"The log says: {p.get('detail') or p.get('code') or 'nothing more'}", "", "Steps to reproduce:", "1. ", "2. ", "",
        "Workaround: "])


class CareerBuilder:
    """One log file -> what it adds to your career."""

    def __init__(self):
        self.first = self.last = None
        self.c = Counter()
        self.places, self.givers = Counter(), Counter()
        self.deaths: list[dict] = []
        self.problems: list[dict] = []
        self.blueprints: list[list] = []
        self.done: list[list] = []                     # finished contracts, for your standing (standing.py)
        self._defs: dict[str, tuple] = {}
        self.place = self.ship = self.server = None
        self.joined = self._downed = None

    def feed(self, ev: dict):
        t, ts = ev["type"], ev.get("ts")
        if ts:
            self.first = self.first or ts
            self.last = ts
        if t == "contract":
            st = ev["status"]
            key = {"accepted": "accepted", "complete": "done", "completed": "done", "failed": "failed"}.get(st)
            if key:
                self.c["contracts_" + key] += 1
            if key == "done":
                code, cid = self._defs.get(ev.get("mission_id") or "", ("", ""))
                self.done.append([ts, ev["name"], code, cid, ev.get("rep") or 0])
                self.c["rep"] += ev.get("rep") or 0
                self.givers[ev["name"].split(":")[0].split(" - ")[0][:48]] += 1
        elif t == "contract_def":
            self._defs[ev["mission_id"]] = (ev["code"], ev["def"])
        elif t == "qt" and ev["stage"] == "arrive":
            self.c["jumps"] += 1
        elif t == "inv_place":
            self.place = ev["place"]
            self.places[ev["place"]] += 1
        elif t == "vehicle_release" or t == "qt":
            self.ship = ev.get("ship") or self.ship
        elif t == "downed":
            if self._downed is None or ts_epoch(ts) - self._downed > 135:       # the notice comes twice, 2 minutes apart
                self.c["downed"] += 1
            self._downed = ts_epoch(ts)
        elif t == "actor_dead":
            self.c["deaths"] += 1
            self.deaths.append({"ts": ts, "place": self.place, "ship": self.ship})
        elif t == "blueprint":
            self.c["blueprints"] += 1
            self.blueprints.append([ts, ev["name"]])
        elif t == "join_pu":
            self.server, self.joined = ev.get("shard"), ts
        elif t in ("client_crash", "disconnect", "error_popup"):
            if t == "disconnect" and NORMAL_DISCONNECT.search(ev.get("reason") or ""):
                return
            kind = {"client_crash": "game crash", "disconnect": "disconnect", "error_popup": "error popup"}[t]
            code = str(ev.get("cause") or ev.get("code") or "")
            for p in self.problems[-4:]:                  # several lines about one problem
                if p["code"] == code and abs(ts_epoch(p["ts"]) - ts_epoch(ts)) < 60:
                    return
            self.problems.append({"ts": ts, "kind": kind, "code": code,
                                  "detail": (ev.get("detail") or ev.get("reason") or "")[:300], "place": self.place,
                                  "ship": self.ship, "server": self.server,
                                  "minutes": round((ts_epoch(ts) - ts_epoch(self.joined)) / 60) if ts and self.joined else None})

    def result(self) -> dict:
        return {"first": self.first, "last": self.last, "c": dict(self.c), "places": dict(self.places),
                "givers": dict(self.givers), "deaths": self.deaths[-60:], "problems": self.problems[-60:], "blueprints": self.blueprints, "done": self.done}


def merge_career(chunks: list[dict], visits: list[dict], ships: list[dict], place_name) -> dict:
    """All logs -> the Career tab. Playtime is time on a server (visits), as the menus aren't play."""
    seen, c, places, givers, deaths, problems = set(), Counter(), Counter(), Counter(), [], []
    sessions = 0
    for x in chunks:
        key = (x or {}).get("first")
        if not key or key in seen:                 # the live log can also be a backup
            continue
        seen.add(key)
        c.update(x["c"])
        places.update(x["places"])
        givers.update(x["givers"])
        deaths += x["deaths"]
        problems += x["problems"]
    by_day, total, longest = Counter(), 0.0, 0.0
    for v in visits:
        s = max(0.0, ts_epoch(v.get("end") or v["start"]) - ts_epoch(v["start"]))
        total += s
        longest = max(longest, s)
        by_day[(v["start"] or "")[:10]] += s
        sessions += 1
    problems.sort(key=lambda p: p["ts"] or "", reverse=True)
    out = []
    for p in problems[:60]:
        e = explain(p["kind"], p["code"], p["detail"])
        out.append({**p, **e, "place": place_name(p["place"]) if p.get("place") else None})
    return {"hours": round(total / 3600, 1), "longest_h": round(longest / 3600, 1), "days": len(by_day), "sessions": sessions,
            "counts": dict(c), "by_day": [[d, round(s / 3600, 2)] for d, s in sorted(by_day.items())][-365:],
            "ships": [{k: r[k] for k in ("ship", "class", "hours", "sessions", "qt", "kills", "lost", "last")} for r in ships[:40]],
            "places": [[place_name(p), n] for p, n in places.most_common(12)],
            "givers": [[g, n] for g, n in givers.most_common(12)], "problems": out,
            "deaths": sorted(deaths, key=lambda d: d["ts"] or "", reverse=True)[:200],
            "since": min(seen, default=None), "logs": len(seen)}


def ship_worth(vehicles: list[dict], income: list[dict], costs: list[dict]) -> list[dict]:
    """Does each ship earn its keep? Money that came in while you were flying it, minus its claims and repairs.
    vehicles: ships.ShipBuilder records; income: [{ts, amount}]; costs: [{ship, amount}]. An income inside the time you
    had two ships out goes to the one you took last."""
    from .parsers.common import pretty_ship
    spans = sorted(((ts_epoch(v["first"]), ts_epoch(v["last"]), pretty_ship(v["cls"])) for v in vehicles
                    if v.get("flown") and v.get("cls") and v.get("first") and v.get("last")), reverse=True)
    rows: dict[str, dict] = {}

    def row(ship):
        return rows.setdefault(ship, {"ship": ship, "income": 0, "cost": 0, "hours": 0.0, "n": 0})
    for a, b, ship in spans:
        row(ship)["hours"] += min(b - a, 6 * 3600) / 3600
    loose = 0
    for i in income:
        t = ts_epoch(i["ts"])
        hit = next((s for a, b, s in spans if a <= t <= b + 1800), None)      # paid within half an hour of leaving it
        if hit:
            row(hit)["income"] += i["amount"]
            row(hit)["n"] += 1
        else:
            loose += i["amount"]
    for k in costs:
        row(k["ship"])["cost"] += k["amount"]
    out = [{**r, "net": round(r["income"] - r["cost"]), "hours": round(r["hours"], 1),
            "per_hour": round((r["income"] - r["cost"]) / r["hours"]) if r["hours"] >= 0.5 else None}
           for r in rows.values() if r["income"] or r["cost"]]
    out.sort(key=lambda r: r["net"], reverse=True)
    return out + ([{"ship": "Not in a ship", "income": round(loose), "cost": 0, "net": round(loose), "hours": None,
                    "per_hour": None, "n": 0}] if loose else [])


class JsonLog:
    """A small list on disk, newest last, capped: landings, death cards, marked moments. Written atomically."""

    def __init__(self, path: Path, cap: int = 500):
        self.path, self.cap = path, cap
        self.lock = threading.Lock()
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            self.rows = [r for r in d if isinstance(r, dict)][-cap:] if isinstance(d, list) else []
        except (OSError, ValueError):
            self.rows = []

    def add(self, rec: dict):
        with self.lock:
            self.rows.append(rec)
            del self.rows[:-self.cap]
            self._save()

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.rows), encoding="utf-8")
        os.replace(tmp, self.path)

    def list(self) -> list[dict]:
        with self.lock:
            return list(self.rows)

    def clear(self):
        with self.lock:
            self.rows = []
            self._save()


def death_patterns(cards: list[dict]) -> dict:
    """What your deaths have in common, from the kept death cards. Says nothing under 5: too few to mean anything."""
    n = len(cards)
    if n < 5:
        return {"n": n, "need": 5, "lines": []}
    in_ship = [c for c in cards if c.get("in_ship")]
    kinds, sides, places, ships = (Counter(c.get(k) for c in src if c.get(k)) for k, src in
                                   (("fire", cards), ("side", in_ship), ("place", cards), ("ship", in_ship)))
    lines = []

    def top(counter, base, text):
        if counter and base >= 3:
            k, v = counter.most_common(1)[0]
            if v >= 2 and v / base >= 0.4:
                lines.append(text.format(k=k, v=v, n=base, p=round(100 * v / base)))
    top(sides, sum(sides.values()), "When the side is known, the last fire came from the {k} in {v} of {n}. Keep that shield face turned away.")
    names = {"ballistic": "ballistic fire, which goes through shields", "energy": "energy fire", "hull": "hits with the shields already down"}
    top(Counter({names.get(k, k): v for k, v in kinds.items()}), sum(kinds.values()), "{v} of {n} came with {k}.")
    down = sum(1 for c in in_ship if (c.get("shields") or 0) <= 5)
    if len(in_ship) >= 3 and down / len(in_ship) >= 0.5:
        lines.append(f"Your shields were down for the last seconds in {down} of {len(in_ship)} ship deaths. Leave the fight earlier, at 25%.")
    top(places, n, "{v} of {n} happened at {k}.")
    top(ships, len(in_ship), "{v} of {n} ship deaths were in the {k}.")
    foot = n - len(in_ship)
    lines.append(f"{foot} on foot, {len(in_ship)} in a ship.")
    return {"n": n, "need": 5, "lines": lines}
