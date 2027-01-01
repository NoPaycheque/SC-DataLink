# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The Planets tab: a map of each planet and moon with where you've been, where you haven't, and day and night
(docs/planets.md).

The game never says where on a planet you are: only the name of the place, your heading, speed and height. So:

- **Places** you've been to come from your logs (every storage you opened) and from the names the game gives.
- **Your track** is worked out between two named places from heading and speed ("dead reckoning"). At the second place the
  error is known, so it's spread back over the track. A track that never reaches a second place counts only near the first.
- **/showlocation** gives your exact position. The player pastes it; the app never types it or watches the clipboard.

Kept on this PC (planet_maps.json), off until the player turns it on, never sent to the group (test_tos_compliance.py).
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .shipyard import DATA_URL, ShipData

CELL_KM = 20.0                 # the map's squares: about this wide everywhere on the body
EPOCH = datetime(2020, 1, 1, tzinfo=timezone.utc).timestamp()      # the rotation tables count from here
LIGHT = {"Stanton": (136_049_870.0, 1_294_427_400.0, 2_923_345_368.0)}      # Stanton's light isn't at the exact centre
STAR_KM = {"Stanton": 696_000.0, "Pyro": 599_256.0, "Nyx": 600_000.0}
LOW_M = 15_000                 # higher than this and you didn't see the ground
MIN_MS = 12.0                  # slower than this isn't travel
ALONE_KM = 150.0               # a track with one known end counts this far from it
STEP_S = 2.0
MAX_STEPS = 12_000
MAX_NOTES = 500
SHOW_RE = re.compile(r"x\s*:\s*(-?\d+(?:\.\d+)?)[\s,]+y\s*:\s*(-?\d+(?:\.\d+)?)[\s,]+z\s*:\s*(-?\d+(?:\.\d+)?)", re.I)


class PlanetData(ShipData):
    """app/data/planets.json, refreshed the same way as the ship data."""
    FILE, URL, PARTS = "planets.json", DATA_URL.replace("ships.json", "planets.json"), ("bodies", "places")


# ------------------------------------------------------------------ on a ball
def arc_km(a, b, r: float) -> float:
    la, lb = math.radians(a[0]), math.radians(b[0])
    h = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def bearing(a, b) -> float:
    la, lb, d = math.radians(a[0]), math.radians(b[0]), math.radians(b[1] - a[1])
    return math.degrees(math.atan2(math.sin(d) * math.cos(lb), math.cos(la) * math.sin(lb) - math.sin(la) * math.cos(lb) * math.cos(d))) % 360


def move(p, brg: float, km: float, r: float):
    """The point `km` away from p in the direction brg (0 = north, 90 = east)."""
    a, la, b = km / r, math.radians(p[0]), math.radians(brg)
    lat = math.asin(max(-1.0, min(1.0, math.sin(la) * math.cos(a) + math.cos(la) * math.sin(a) * math.cos(b))))
    lon = math.radians(p[1]) + math.atan2(math.sin(b) * math.sin(a) * math.cos(la), math.cos(a) - math.sin(la) * math.sin(lat))
    return math.degrees(lat), wrap(math.degrees(lon))


def wrap(d: float) -> float:
    return (d + 180) % 360 - 180


def grid(r: float) -> tuple[int, list[int]]:
    """(rows, columns in each row): squares of about CELL_KM, so each covers the same amount of ground."""
    rows = max(8, round(math.pi * r / CELL_KM))
    return rows, [max(1, round(2 * math.pi * r * math.cos(math.radians(90 - (i + 0.5) * 180 / rows)) / CELL_KM)) for i in range(rows)]


def cell_of(p, g) -> str:
    rows, cols = g
    i = min(rows - 1, max(0, int((90 - p[0]) / 180 * rows)))
    return f"{i}.{int((p[1] + 180) % 360 / 360 * cols[i]) % cols[i]}"


def cell_mid(key: str, g) -> tuple[float, float]:
    i, j = (int(x) for x in key.split("."))
    return 90 - (i + 0.5) * 180 / g[0], (j + 0.5) * 360 / g[1][i] - 180


# ------------------------------------------------------------------ turning and light
def turn_deg(b: dict, t: float) -> float | None:
    """How far the body has turned at time t. None where nobody has measured it."""
    if not b.get("rot") or b.get("off") is None:
        return None
    return (b["off"] + 360 * (t - EPOCH) / (b["rot"] * 3600)) % 360


def _latlon(x, y, z) -> tuple[float, float]:
    r = math.hypot(x, y, z) or 1
    return math.degrees(math.asin(z / r)), math.degrees(-math.atan2(x, y))


def _spin(x, y, deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return x * c - y * s, x * s + y * c


def sun_over(b: dict, t: float) -> tuple[float, float] | None:
    """The point on the ground with the sun straight above."""
    turn = turn_deg(b, t)
    if turn is None:
        return None
    L = LIGHT.get(b["s"], (0.0, 0.0, 0.0))
    x, y = _spin(L[0] - b["pos"][0], L[1] - b["pos"][1], -turn)
    return _latlon(x, y, L[2] - b["pos"][2])


def daylight(b: dict, p, t: float) -> dict | None:
    """Is the sun up at p, the local time, and the seconds to the next sunset or sunrise (None where it never sets)."""
    s = sun_over(b, t)
    if s is None:
        return None
    hour = wrap(p[1] - s[1])                         # how far the sun is past its highest point
    la, de = math.radians(p[0]), math.radians(s[0])
    high = math.asin(max(-1.0, min(1.0, math.sin(la) * math.sin(de) + math.cos(la) * math.cos(de) * math.cos(math.radians(hour)))))
    edge_at = -math.asin(min(1.0, STAR_KM.get(b["s"], 6e5) * 1000 / (math.hypot(*b["pos"]) or 1)))
    up = high > edge_at
    c = (math.sin(edge_at) - math.sin(la) * math.sin(de)) / ((math.cos(la) * math.cos(de)) or 1e-9)
    left = None
    if abs(c) < 1:
        edge = math.degrees(math.acos(c))
        left = ((edge - hour) if up else (-edge - hour) % 360) / 360 * b["rot"] * 3600
    clock = (12 + hour / 15) % 24
    return {"up": up, "clock": f"{int(clock):02d}:{int(clock * 60) % 60:02d}", "high": round(math.degrees(high)),
            "left": None if left is None else round(max(0.0, left))}


def show_location(text: str, bodies: dict, t: float) -> dict | None:
    """What /showlocation put on the clipboard -> {"body", "at", "km" above the ground}, or None when it isn't near a body."""
    m = SHOW_RE.search(text or "")
    if not m:
        return None
    p = [float(v) for v in m.groups()]
    best = None
    for k, b in bodies.items():
        d = math.dist(p, b["pos"]) / 1000
        if d < b["r"] * 1.5 and (best is None or b["r"] < bodies[best[0]]["r"]):
            best = (k, d)
    if not best:
        return None
    b = bodies[best[0]]
    turn = turn_deg(b, t)
    if turn is None:
        return {"body": best[0], "at": None, "km": round(best[1] - b["r"], 1)}
    x, y = _spin(p[0] - b["pos"][0], p[1] - b["pos"][1], -turn)
    return {"body": best[0], "at": _latlon(x, y, p[2] - b["pos"][2]), "km": round(best[1] - b["r"], 1)}


# ------------------------------------------------------------------ what's kept
class PlanetBook:
    """planet_maps.json: {body: {"cells": {cell: [seconds, day]}, "seen": {place: [times, first, last]}, "notes": [...]}}"""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self._saved = 0.0
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            self.d = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            self.d = {}

    def body(self, k: str) -> dict:
        b = self.d.setdefault(k, {})
        for n, v in (("cells", {}), ("seen", {}), ("notes", [])):
            b.setdefault(n, v)
        return b

    def add_time(self, k: str, cell: str, s: float, t: float):
        c = self.body(k)["cells"].setdefault(cell, [0, 0])
        c[0], c[1] = round(c[0] + s, 1), int(t // 86400)

    def add_visit(self, k: str, place: str, t: float) -> bool:
        s = self.body(k)["seen"].setdefault(place, [0, int(t), 0])
        fresh = t - s[2] > 600
        if fresh:
            s[0] += 1
        s[2] = int(t)
        return fresh

    def save(self, force: bool = False):
        with self.lock:
            if not force and time.time() - self._saved < 20:
                return
            self._saved = time.time()
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.d, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, self.path)


class Tracker:
    """Fed with every telemetry frame's view: works out where you are and fills the map in."""

    def __init__(self, data: PlanetData, book: PlanetBook, on=lambda: True):
        self.data, self.book, self.on = data, book, on
        self._of = None
        self._grids: dict = {}
        self._gaps: tuple = (None, [])
        self.goal: dict | None = None                 # where the player wants to go: {"body", "at", "name", "id", "jump"}
        self.reset()

    def reset(self):
        self.body_id: str | None = None
        self.start = self.at = None                   # the last known point, and the estimate since then
        self.slack = 5                                # km the last known point may be off
        self.exact = False                            # the last known point came from /showlocation
        self.steps: list = []                         # [km, bearing, low, seconds, time] since the start
        self.flown = 0.0
        self.place = None
        self._t = self._acc = None
        self._dest = None

    # ---- names
    def _index(self):
        d = self.data.data
        if self._of is not d:
            self._of = d
            self._body = {b["n"].lower(): k for k, b in d["bodies"].items()}
            self._place = {k: {p[1].lower(): p for p in v} for k, v in d["places"].items()}
            self._by_id = {p[0]: (k, p) for k, v in d["places"].items() for p in v}
        return d

    def grid(self, k: str):
        if k not in self._grids:
            self._grids[k] = grid(self.data.data["bodies"][k]["r"])
        return self._grids[k]

    def by_id(self, pid: str):
        self._index()
        return self._by_id.get(pid)

    def find(self, where: list[str]):
        """The game's place names, outermost first -> (body id, place row or None)."""
        self._index()
        k = next((self._body[n.lower()] for n in reversed(where) if n and n.lower() in self._body), None)
        if not k:
            return None, None
        return k, next((self._place.get(k, {})[n.lower()] for n in reversed(where) if n and n.lower() in self._place.get(k, {})), None)

    # ---- frames
    def feed(self, t: float, view: dict):
        if not self.on() and not self.goal:               # a guide needs to know where you are; the map only grows when it's on
            if self.body_id:
                self.reset()
            return
        me, sh = view.get("me") or {}, view.get("ship")
        where = me.get("where") or []
        q = (sh or {}).get("qt") or {}
        with self.book.lock:
            if q.get("state") == "traveling":
                self._dest = q.get("dest") or self._dest or "?"
                self._finish(None)
                self.start = self.at = None
                self._t = t
                return
            k, place = self.find(where)
            if k != self.body_id:
                self._finish(None)
                dest = self._dest
                self.reset()
                self.body_id, self._dest = k, dest
            if not k:
                self._t = t
                return
            if self._dest:                            # a jump that ended above a place on this body
                hit = self._place.get(k, {}).get(self._dest.lower())
                self._dest = None
                if hit:
                    self._known((hit[3], hit[4]))
                elif self.goal and self.goal["body"] == k and self.goal["jump"] and not self.at:
                    # the game doesn't always say where a jump went (SDK issue #33): take it that you made the one we planned
                    self._known(tuple(self.goal["jump"]["at"]), slack=20)
            if place and place[0] != self.place:
                self.place = place[0]
                if self.on():
                    self.book.add_visit(k, place[0], t)
                self._known((place[3], place[4]))
            elif place and self.on():
                self.book.add_visit(k, place[0], t)
            if not place:
                self.place = None
            self._step(t, k, sh)
        self.book.save()

    def _step(self, t: float, k: str, sh: dict | None):
        last, self._t = self._t, t
        b = self.data.data["bodies"][k]
        if last is None or not 0 < t - last < 3 or not sh or sh.get("heading") is None or b.get("gas"):
            return
        dt, v, up = t - last, sh.get("speed") or 0, sh.get("vsi") or 0
        alt = sh.get("alt")
        low = sh.get("ralt") is not None or (alt is not None and alt < LOW_M)
        ground = math.sqrt(max(0.0, v * v - up * up)) if v > MIN_MS and not sh.get("landed") else 0.0
        a = self._acc = self._acc or [0.0, 0.0, 0.0, low]          # north and east km, seconds
        h = math.radians(sh["heading"])
        km = ground * dt / 1000 * b["r"] / (b["r"] + max(0, alt or 0) / 1000)
        a[0] += km * math.cos(h)
        a[1] += km * math.sin(h)
        a[2] += dt
        a[3] = a[3] and low
        if a[2] >= STEP_S:
            d = math.hypot(a[0], a[1])
            brg = math.degrees(math.atan2(a[1], a[0])) % 360
            if len(self.steps) < MAX_STEPS:
                self.steps.append((d, brg, a[3], a[2], t))
            self.flown += d
            if self.at and d:
                self.at = move(self.at, brg, d, b["r"])
            self._acc = None

    def _known(self, p, exact: bool = False, slack: int = 5):
        """You're at p for certain."""
        self._finish(p)
        self.start = self.at = p
        self.exact, self.slack = exact, slack

    def _finish(self, end):
        """The track since the last known point goes on the map: up to `end`, or loose when it's None."""
        for cell, s, t in self._track(end):
            self.book.add_time(self.body_id, cell, s, t)
        self.steps, self.flown, self._acc = [], 0.0, None

    def close(self):
        """The app is closing: what you flew since the last known point is kept."""
        with self.book.lock:
            self._finish(None)
            self.start = self.at
            self.book.save(True)

    def cells(self, k: str) -> dict:
        """The squares of one body, with the flight you're on now: it isn't in the book until it ends."""
        with self.book.lock:
            out = {c: list(v) for c, v in ((self.book.d.get(k) or {}).get("cells") or {}).items()}
            if k == self.body_id:
                for cell, s, t in self._track(None):
                    c = out.setdefault(cell, [0, 0])
                    c[0], c[1] = round(c[0] + s, 1), int(t // 86400)
        return out

    def _track(self, end) -> list[tuple]:
        """The low part of the track since the last known point, as [(square, seconds, time)]."""
        k, steps, start, flown = self.body_id, self.steps, self.start, self.flown
        out: list[tuple] = []
        if not k or not steps or not (start or end) or not self.on():
            return out
        r, g = self.data.data["bodies"][k]["r"], self.grid(k)

        def put(p, s):
            if s[2]:
                out.append((cell_of(p, g), s[3], s[4]))
        if start:
            pts, p = [], start
            for s in steps:
                p = move(p, s[1], s[0], r)
                pts.append(p)
            off = arc_km(p, end, r) if end else None
            if end and off <= max(40.0, 0.35 * flown):       # spread the error over the way flown
                brg, gone = bearing(p, end), 0.0
                for q, s in zip(pts, steps):
                    gone += s[0]
                    put(move(q, brg, off * (gone / flown if flown else 1), r), s)
                return out
            gone = 0.0
            for q, s in zip(pts, steps):
                gone += s[0]
                if gone > ALONE_KM:
                    break
                put(q, s)
            if not end:
                return out
            near = max(0.0, flown - ALONE_KM)                # don't count a stretch from both ends
        else:
            near = 0.0
        p, left = end, flown
        for s in reversed(steps):
            if flown - left > ALONE_KM or left < near:
                break
            put(p, s)
            p = move(p, (s[1] + 180) % 360, s[0], r)
            left -= s[0]
        return out

    # ---- what the page asks for
    def here(self) -> dict | None:
        """Where you are now, and how far off that may be."""
        if not self.body_id:
            return None
        off = None if not self.at else round((0.1 if self.exact else self.slack) + 0.1 * self.flown)
        return {"body": self.body_id, "at": [round(x, 3) for x in self.at] if self.at else None, "off": off, "place": self.place,
                "waiting": 0 if self.start else round(min(self.flown, ALONE_KM))}       # km flown that go on the map once you say where you are

    # ---- the way to a spot
    def jumps_near(self, k: str, at, n: int = 3) -> list[dict]:
        """The places on this body the starmap lets you jump to, nearest to the spot first."""
        r = self.data.data["bodies"][k]["r"]
        rows = [{"id": p[0], "n": p[1], "at": [p[3], p[4]], "km": round(arc_km(p[3:5], at, r)), "brg": round(bearing(p[3:5], at))}
                for p in self.data.data["places"].get(k, []) if not p[5]]
        return sorted(rows, key=lambda x: x["km"])[:n]

    def go(self, k: str, at, name: str, pid: str = "") -> bool:
        if k not in self.data.data["bodies"]:
            return False
        near = self.jumps_near(k, at)
        self.goal = {"body": k, "at": [float(at[0]), float(at[1])], "name": name[:80], "id": pid, "jump": near[0] if near else None, "near": near}
        return True

    def guide(self, heading=None) -> dict | None:
        """What to do next. step: "jump" (make this quantum jump first), "fly" (heading and distance), "there"."""
        g = self.goal
        if not g:
            return None
        b, j = self.data.data["bodies"][g["body"]], g["jump"]
        out = {"name": g["name"], "body": g["body"], "body_name": b["n"], "jump": j and j["n"], "jump_km": j and j["km"], "jump_brg": j and j["brg"],
               "at": g["at"], "direct": bool(j and j["id"] == g["id"])}
        h = self.here()
        if not h or h["body"] != g["body"] or not h["at"]:
            return {**out, "step": "jump", "lost": bool(h and h["body"] == g["body"])}
        km = arc_km(h["at"], g["at"], b["r"])
        if j and km > max(60, 1.6 * j["km"]):                   # jumping is quicker than flying there from here
            return {**out, "step": "jump", "lost": False, "km": round(km)}
        brg = bearing(h["at"], g["at"])
        out.update({"km": round(km, 1) if km < 10 else round(km), "brg": round(brg) % 360, "off": h["off"], "exact": self.exact and h["off"] < 3,
                    "turn": None if heading is None else round(wrap(brg - heading))})
        return {**out, "step": "there" if km <= max(2.0, min(12, h["off"])) else "fly"}

    def paste(self, text: str, t: float) -> dict:
        d = self._index()
        r = show_location(text, d["bodies"], t)
        if not r:
            return {"ok": False, "error": "That isn't a /showlocation line near a planet or moon."}
        name = d["bodies"][r["body"]]["n"]
        if r["at"] is None:
            return {"ok": False, "error": f"Nobody has measured how {name} turns yet, so this can't be placed on its map."}
        with self.book.lock:
            if self.body_id != r["body"]:
                self.reset()
                self.body_id = r["body"]
            self._known(r["at"], exact=True)
            if self.on():
                self.book.add_time(r["body"], cell_of(r["at"], self.grid(r["body"])), STEP_S, t)
            self.book.save(True)
        return {"ok": True, "body": r["body"], "at": [round(x, 3) for x in r["at"]], "km": r["km"], "name": name}

    def im_here(self, k: str, at, slack: int = 5) -> bool:
        """The player picked where they are on the map: the game often names only the planet (all of Nyx I, 5.0)."""
        if k not in self.data.data["bodies"]:
            return False
        with self.book.lock:
            if self.body_id != k:
                self.reset()
                self.body_id = k
            self._known((float(at[0]), float(at[1])), slack=slack)
            self.book.save(True)
        return True

    def visits(self, log_places) -> dict:
        """{body: {place id: [times, last]}} from the map and from every log you have ([(raw place id, times, last time)])."""
        out: dict = {}
        for raw, n, last in log_places:
            hit = self.by_id(raw)
            if hit:
                v = out.setdefault(hit[0], {}).setdefault(raw, [0, 0])
                v[0], v[1] = v[0] + n, max(v[1], int(last or 0))
        with self.book.lock:
            for k, b in self.book.d.items():
                for pid, (n, _, last) in (b.get("seen") or {}).items():
                    v = out.setdefault(k, {}).setdefault(pid, [0, 0])
                    v[0], v[1] = max(v[0], n), max(v[1], last)
        return out

    def summary(self, visits: dict) -> list[dict]:
        d, out = self._index(), []
        for k, b in d["bodies"].items():
            open_ = [p for p in d["places"].get(k, []) if not p[5]]
            seen = visits.get(k, {})
            cells = self.cells(k)
            g = self.grid(k)
            out.append({"id": k, "n": b["n"], "s": b["s"], "p": b["p"], "k": b["k"], "places": len(open_), "seen": sum(1 for p in open_ if p[0] in seen),
                        "pct": round(100 * len(cells) / sum(g[1]), 1 if len(cells) * 100 >= sum(g[1]) else 2), "hours": round(sum(c[0] for c in cells.values()) / 3600, 1)})
        return out

    def detail(self, k: str, visits: dict, t: float) -> dict | None:
        """One body's map. A place the starmap hides is only sent once you've been there."""
        d = self._index()
        b = d["bodies"].get(k)
        if not b:
            return None
        seen, g = visits.get(k, {}), self.grid(k)
        with self.book.lock:
            mine = json.loads(json.dumps(self.book.d.get(k) or {}))
        cells = [[*(round(x, 2) for x in cell_mid(c, g)), round(180 / g[0], 3), round(360 / g[1][int(c.split(".")[0])], 3), round(v[0]), v[1]]
                 for c, v in self.cells(k).items()]
        places = [{"id": p[0], "n": p[1], "k": p[2], "at": [p[3], p[4]], "x": (seen.get(p[0]) or [0])[0], "last": (seen.get(p[0]) or [0, 0])[1],
                   "sun": daylight(b, (p[3], p[4]), t)} for p in d["places"].get(k, []) if not p[5] or p[0] in seen]
        open_ids = {p[0] for p in d["places"].get(k, []) if not p[5]}
        h = self.here()
        h = h if h and h["body"] == k else None
        sun = sun_over(b, t)
        for p in places:
            if p["x"]:
                near = next((j for j in self.jumps_near(k, p["at"], 2) if j["id"] != p["id"]), None)
                p["jump"] = near and {"n": near["n"], "km": near["km"], "brg": near["brg"]}
        for p in places:
            p["qt"] = p["id"] in open_ids
        return {"id": k, "n": b["n"], "s": b["s"], "p": b["p"], "k": b["k"], "r": b["r"], "gas": bool(b.get("gas")), "rot": b.get("rot"),
                "regions": b.get("regions") or [], "cells": cells, "places": places, "notes": mine.get("notes") or [], "here": h,
                "here_sun": daylight(b, h["at"], t) if h and h["at"] else None,
                "sun": [round(x, 2) for x in sun] if sun else None, "gaps": self.gaps(k, cells, places, h)}

    def gaps(self, k: str, cells: list, places: list, here: dict | None, n: int = 3) -> list[dict]:
        """The emptiest areas: the points farthest from anywhere you've flown low or been."""
        b = self.data.data["bodies"][k]
        r = b["r"]
        if b.get("gas"):
            return []
        been = [(c[0], c[1]) for c in cells] + [tuple(p["at"]) for p in places if p["x"]]
        key = (k, len(been))                                 # only worked out again when the map has grown: the page asks every 5 s
        if self._gaps[0] != key:
            self._gaps = (key, self._empty(been, places, r, n))
        out = [dict(g) for g in self._gaps[1]]
        if here and here["at"]:
            for g in out:
                g.update({"you_km": round(arc_km(here["at"], g["at"], r)), "you_brg": round(bearing(here["at"], g["at"]))})
        return out

    @staticmethod
    def _empty(been: list, places: list, r: float, n: int) -> list[dict]:
        if not been:
            return []
        been = been[::len(been) // 300 + 1]                  # enough to know which side is empty
        pts, N, out = [], 300, []
        for i in range(N):
            lat = math.degrees(math.asin(1 - 2 * (i + 0.5) / N))
            pts.append((lat, wrap(i * 137.50776405)))
        for _ in range(n):
            best = max(pts, key=lambda p: min(arc_km(p, q, r) for q in been))
            far = min(arc_km(best, q, r) for q in been)
            if far < 3 * CELL_KM:
                break
            ref = min(places, key=lambda p: arc_km(best, p["at"], r), default=None)
            g = {"at": [round(x, 1) for x in best], "far": round(far)}
            if ref:
                g.update({"near": ref["n"], "km": round(arc_km(ref["at"], best, r)), "brg": round(bearing(ref["at"], best))})
            out.append(g)
            been.append(best)
        return out

    def note(self, text: str, t: float, kind: str = "note", at=None, body: str | None = None) -> bool:
        """A note at a point: yours, or a rock the scanner read while you were there."""
        k = body or self.body_id
        p = at or self.at
        if not k or not p or k not in self.data.data["bodies"]:
            return False
        with self.book.lock:
            L = self.book.body(k)["notes"]
            L.append({"at": [round(float(p[0]), 3), round(float(p[1]), 3)], "k": kind, "text": " ".join(str(text).split())[:120], "t": int(t)})
            del L[:-MAX_NOTES]
            self.book.save(True)
        return True

    def forget(self, what: str, body: str, i: int = -1) -> None:
        with self.book.lock:
            if what == "note":
                L = self.book.body(body)["notes"]
                if 0 <= i < len(L):
                    L.pop(i)
            elif what == "body":
                self.book.d.pop(body, None)
                if self.body_id == body:
                    self.reset()
            self.book.save(True)
