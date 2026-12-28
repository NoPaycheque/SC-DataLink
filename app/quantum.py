# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The Quantum tab: plan stops in empty space and ways around places you'd rather not meet people (docs/quantum.md).

A jump runs in a straight line, and you can end it early. So one jump can stop anywhere on the line to its target, and two
jumps can reach almost any point between the starmap's places. This file is that geometry, on published positions
(tools/update_starmap_data.py). It knows nothing about other players: "trouble areas" are places the player marks.
Distances are in Gm (a million km), as the game's quantum screen shows them. Nothing here talks to the game."""
from __future__ import annotations

import heapq
import json
import math
import os
import re
import threading
import time
from pathlib import Path

from .shipyard import DATA_URL, ShipData

ROUND = 1               # a stop is planned to 0.1 Gm: about what you can hit by watching the counter
MARGIN = 0.4            # Gm: no stop closer than this to a jump's start or end, there'd be no time to react
SLIP = 0.1              # Gm: how far off a stop usually is, for the "expect to land within" figure
SYSTEM_RE = re.compile(r"[A-Za-z]{2,20}")
# A starting list, off or on as the player likes. Ruin Station and Rat's Nest lead published 5.0 piracy guides; the gateways
# are the only door between systems. Not live: the app doesn't know where anyone is.
TROUBLE = [("Pyro", "Ruin Station", True), ("Pyro", "Rat's Nest", True), ("Pyro", "Checkmate", True),
           ("Pyro", "Stanton Gateway", True), ("Stanton", "Pyro Gateway", True), ("Stanton", "Grim HEX", False)]


class StarmapData(ShipData):
    """app/data/starmap.json, refreshed the same way as the ship data."""
    FILE, URL, PARTS = "starmap.json", DATA_URL.replace("ships.json", "starmap.json"), ("systems",)


def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def add(a, b, k=1.0): return (a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2])
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def dist(a, b): return math.dist(a, b)


def along(a, b, p) -> float:
    """How far along the line a->b (0..1) the nearest point to p is."""
    d = sub(b, a)
    n = dot(d, d)
    return max(0.0, min(1.0, dot(sub(p, a), d) / n)) if n else 0.0


def off_line(a, b, p) -> float:
    return dist(p, add(a, sub(b, a), along(a, b, p)))


class Place:
    __slots__ = ("name", "kind", "pos", "block", "arrive", "major")

    def __init__(self, row):
        self.name, self.kind = row[0], row[1]
        self.pos = (row[2] / 1e9, row[3] / 1e9, row[4] / 1e9)
        self.block, self.arrive = row[5] / 1e9, row[6] / 1e9
        # places people fly to all the time: the lines between them are the usual lanes
        self.major = self.kind in ("planet", "gateway") or (self.kind == "station" and not self.name.startswith(("Wikelo", "QV ")))


class Starmap:
    def __init__(self, data: dict):
        self.systems = {s: [Place(r) for r in rows] for s, rows in (data.get("systems") or {}).items()}
        self._lanes: dict[str, list] = {}
        self._spread: dict[str, list] = {}

    def places(self, system: str) -> list[Place]:
        return self.systems.get(system) or []

    def targets(self, system: str) -> list[Place]:
        return [p for p in self.places(system) if p.kind != "star"]

    def spread(self, system: str) -> list[Place]:
        """Jump targets worth offering: one per neighbourhood (a planet stands for its moons and orbiting stations)."""
        if system not in self._spread:
            rank = {"planet": 0, "gateway": 1, "station": 2, "moon": 3, "asteroid": 4}
            keep: list[Place] = []
            for p in sorted(self.targets(system), key=lambda p: rank.get(p.kind, 9)):
                if all(dist(p.pos, q.pos) > 0.5 for q in keep):
                    keep.append(p)
            self._spread[system] = keep
        return self._spread[system]

    def find(self, system: str, name: str | None) -> Place | None:
        """By name, forgiving: "HUR-L3" and "HUR L3" find "HUR-L3 Thundering Express Station"."""
        def flat(x): return re.sub(r"[^a-z0-9]", "", (x or "").lower())
        q = flat(name)
        if not q:
            return None
        rows = [(flat(p.name), p) for p in self.places(system)]
        return next((p for n, p in rows if n == q), None) or next((p for n, p in rows if len(q) > 3 and n.startswith(q)), None)

    def where(self, names: list[str]) -> tuple[str, Place] | None:
        """The innermost known place in a list like ["Stanton System", "Hurston", "Everus Harbor"] (outermost first)."""
        words = {re.sub(r" system$", "", str(n or ""), flags=re.I).lower() for n in names}
        system = next((s for s in self.systems if s.lower() in words), None)
        for n in reversed(names):
            for s in [system] if system else self.systems:
                p = self.find(s, n)
                if p and p.kind != "star":
                    return s, p
        return None

    # -------------------------------------------------------------- one jump
    def blocked(self, system: str, a, b, target: Place | None = None) -> str | None:
        """The star, planet or moon in the way of a->b. The body you start at or jump to doesn't count."""
        for p in self.places(system):
            # a station in orbit goes round its planet, so which side it's on isn't known: not counted either
            if p.block and p is not target and min(dist(a, p.pos), dist(b, p.pos)) > max(3 * p.block, p.arrive) * (1 if p.kind != "star" else 0.34) \
                    and off_line(a, b, p.pos) < p.block:
                return "The star" if p.kind == "star" else p.name
        return None

    def jump(self, system: str, a, target: Place, left: float | None) -> dict:
        """One jump from a toward target, ended with `left` Gm on the counter (None: all the way)."""
        full = dist(a, target.pos)
        shown = max(0.0, full - target.arrive)               # the counter runs to the edge of the target, not its middle
        out = {"to": target.name, "shown": shown, "left": left, "start": a}
        if left is None:
            out.update(gone=shown, end=target.pos)
        elif not 0 < left < shown:
            out.update(gone=shown, end=target.pos, left=None, error=f"That stop isn't on this jump: it starts with {shown:.1f} Gm on the counter.")
        else:
            out.update(gone=shown - left, end=add(a, sub(target.pos, a), (shown - left) / full))
        out["blocked"] = self.blocked(system, a, out["end"], target if left is None else None)
        return out

    def route(self, system: str, start, legs: list[tuple[Place, float | None]]) -> list[dict]:
        out, at = [], start
        for target, left in legs:
            j = self.jump(system, at, target, left)
            out.append(j)
            at = j["end"]
        return out

    # -------------------------------------------------------------- lanes and quiet places
    def lanes(self, system: str) -> list:
        if system not in self._lanes:
            seen = [p for p in self.spread(system) if p.major]      # stations around a planet share its lanes
            self._lanes[system] = [(a.pos, b.pos, a.name, b.name) for i, a in enumerate(seen) for b in seen[i + 1:]]
        return self._lanes[system]

    def seclusion(self, system: str, p, floor: float = 0.0) -> dict:
        """How far p is from the nearest usual lane and the nearest place. Stops early once it's under `floor`."""
        near = min(self.places(system), key=lambda q: dist(q.pos, p))
        d_near = dist(near.pos, p)
        lane, best = None, 1e9
        if d_near >= floor:
            for a, b, na, nb in self.lanes(system):
                d = off_line(a, b, p)
                if d < best:
                    best, lane = d, (na, nb)
                    if d < floor:
                        break
        return {"near": "the star" if near.kind == "star" else near.name, "near_gm": d_near, "lane": lane, "lane_gm": best}

    @staticmethod
    def hits(a, b, zones, skip=()) -> list[str]:
        return [z["name"] for z in zones if z["name"] not in skip and off_line(a, b, z["pos"]) < z["r"]]


def _rounded(x: float) -> float:
    return round(x, ROUND)


def _ends(jumps: list[dict]) -> float:
    return sum(j["gone"] for j in jumps)


# ------------------------------------------------------------------ to a spot
CLOSE = 0.3             # Gm: a route that ends this near counts as reaching the spot
FRONTIER = 160          # stops kept per round while looking for longer routes
SEARCH_S = 6.0          # give up looking for more jumps after this long and offer the nearest found


def nearest_reachable(sm: Starmap, system: str, start, spot):
    """The point nearest to spot that jumps can reach at all. A jump ends between where it starts and a place, so however
    many you make, you stay inside the shape spanned by the start and the places (their convex hull)."""
    pts = [start] + [p.pos for p in sm.targets(system)]
    k = min(range(len(pts)), key=lambda i: dist(pts[i], spot))
    x, weight = pts[k], {k: 1.0}
    for _ in range(3000):                       # move weight from the worst corner in use to the best one
        g = sub(x, spot)
        if dot(g, g) < 1e-8:
            break
        to = min(range(len(pts)), key=lambda i: dot(g, pts[i]))
        frm = max(weight, key=lambda i: dot(g, pts[i]))
        d = sub(pts[to], pts[frm])
        gain, n = -dot(g, d), dot(d, d)
        if gain < 1e-7 or not n:
            break
        t = min(weight[frm], gain / n)
        x = add(x, d, t)
        weight[to] = weight.get(to, 0.0) + t
        weight[frm] -= t
        if weight[frm] <= 1e-12:
            del weight[frm]
    return x


def reach(sm: Starmap, system: str, start, spot, zones=(), limit: int = 4) -> dict:
    """Routes to `spot` with the fewest jumps possible: {"ways": [...], "aim": where they go, "moved": how far that is from
    the spot asked for}. Tries one jump, then two, and so on: each round starts from every stop the last one could make."""
    aim = nearest_reachable(sm, system, start, spot)
    moved = dist(aim, spot)
    if moved < 0.05:
        aim, moved = spot, 0.0
    targets, held, until = sm.spread(system), _holding(zones, start, aim), time.monotonic() + SEARCH_S

    def clear(j) -> bool:
        return not (j.get("error") or j["blocked"] or sm.hits(j["start"], j["end"], zones, held))

    def stop(a, target: Place, p):
        """The counter's reading at the point of a->target nearest to p, or None if there's no room for it."""
        full = dist(a, target.pos)
        if full < 2 * MARGIN:
            return None
        left = _rounded(full * (1 - along(a, target.pos, p)) - target.arrive)
        return left if MARGIN <= left <= full - target.arrive - MARGIN else None

    def last_one(a):
        for t in targets:
            if dist(a, t.pos) < 2 * MARGIN:
                continue
            if dist(t.pos, aim) < MARGIN + CLOSE:
                yield [(t, None)]
            if off_line(a, t.pos, aim) < 1.0:
                left = stop(a, t, aim)
                if left is not None:
                    yield [(t, left)]

    rays = []
    for t in targets:                           # the stop before the last lies on this line, on the spot's far side
        back = sub(aim, t.pos)
        n = math.sqrt(dot(back, back))
        if n > MARGIN:
            rays.append((t, (back[0] / n, back[1] / n, back[2] / n)))

    def last_two(a):
        for first in targets:
            if dist(a, first.pos) < 2 * MARGIN:
                continue
            for second, ray in rays:
                p = _crossing(a, first.pos, aim, ray) if first is not second else None
                left = stop(a, first, p) if p else None
                if left is not None:
                    at = sm.jump(system, a, first, left)["end"]
                    left2 = stop(at, second, aim)
                    if left2 is not None:
                        yield [(first, left), (second, left2)]

    def polish(legs):
        """Nudges the stops, a tenth at a time in the end, while that brings the route nearer to the spot."""
        def score(ls):
            js = sm.route(system, start, ls)
            return (dist(js[-1]["end"], aim), js) if all(clear(j) for j in js) else (1e9, js)
        best, js = score(legs)
        for step in (1.6, 0.8, 0.4, 0.2, 0.1):
            for _ in range(6):
                better = False
                for i, (t, left) in enumerate(legs):
                    for d in (-step, step) if left is not None else ():
                        if left + d < MARGIN:
                            continue
                        trial = legs[:i] + [(t, _rounded(left + d))] + legs[i + 1:]
                        if i < len(legs) - 1 and legs[-1][1] is not None:       # an earlier stop moved: aim the last one again
                            a = sm.route(system, start, trial[:-1])[-1]["end"]
                            again = stop(a, legs[-1][0], aim)
                            if again is None:
                                continue
                            trial[-1] = (legs[-1][0], again)
                        got, k = score(trial)
                        if got < best - 1e-4:
                            best, js, legs, better = got, k, trial, True
                            left = legs[i][1]
                if not better:
                    break
        return best, js

    frontier, seen, nearly = [(start, [])], set(), []
    before: list = []                           # the stops one round back: from there, two more jumps
    while frontier or before:
        found = []
        for source, finish in ((frontier, last_one), (before, last_two)):
            for at, legs in source:
                if time.monotonic() > until or len(found) > 4000:
                    break
                for end in finish(at):
                    js = sm.route(system, at, end)
                    if all(clear(j) for j in js):
                        miss = dist(js[-1]["end"], aim)
                        found.append((miss + 0.02 * _ends(js), miss, legs + end))
        found.sort(key=lambda x: x[0])
        # the best few of each first target, so the options differ
        per: dict = {}
        for _, miss, legs in found:
            if miss < 6 and len(per.setdefault(legs[0][0].name, [])) < 2 and len(per) <= 24:
                per[legs[0][0].name].append((miss, legs))
        ready = []
        for miss, legs in (x for rows in per.values() for x in rows):
            miss, js = polish(legs) if miss > 0.08 else (miss, sm.route(system, start, legs))
            ready.append((miss + 0.02 * _ends(js), miss, js))
        ready.sort(key=lambda x: x[0])
        nearly += ready[:3]
        good, used = [], set()
        for _, miss, js in ready:
            if miss <= CLOSE and js[0]["to"] not in used:
                used.add(js[0]["to"])
                good.append({"jumps": js, "miss": miss, "slip": miss + _slip(js)})
        if good:
            return {"ways": good[:limit], "aim": aim, "moved": moved}
        if time.monotonic() > until:
            break
        # Nothing with this many jumps: every new neighbourhood a jump can end in is a start for the next round.
        fresh = []
        for at, legs in frontier:
            for t in targets:
                shown = dist(at, t.pos) - t.arrive
                if shown < 2 * MARGIN:
                    continue
                for part in (None, 0.2, 0.35, 0.5, 0.65, 0.8):
                    left = None if part is None else _rounded(shown * (1 - part))
                    j = sm.jump(system, at, t, left)
                    cell = tuple(round(c / 1.5) for c in j["end"])
                    if cell not in seen and clear(j):
                        seen.add(cell)
                        fresh.append((j["end"], legs + [(t, left)]))
            if time.monotonic() > until:
                break
        fresh.sort(key=lambda x: dist(x[0], aim))
        skip = max(1, len(fresh) // FRONTIER)
        before, frontier = frontier, fresh[::skip][:FRONTIER]
    nearly.sort(key=lambda x: x[1])
    return {"ways": [{"jumps": js, "miss": miss, "slip": miss + _slip(js)} for _, miss, js in nearly[:1]], "aim": aim, "moved": moved}


def _slip(jumps) -> float:
    """Being SLIP late on a stop moves the next line sideways, by more the sharper the turn."""
    out = SLIP
    for one, two in zip(jumps, jumps[1:]):
        a, b = sub(one["end"], one["start"]), sub(two["end"], two["start"])
        c = dot(a, b) / max(1e-9, math.sqrt(dot(a, a) * dot(b, b)))
        if one["left"] is not None:
            out += SLIP * math.sqrt(max(0.0, 1 - c * c))
    return out


def _crossing(a, b, origin, ray):
    """The point of a->b nearest to the half line from `origin` along `ray`, if the two really pass each other."""
    d = sub(b, a)
    w = sub(a, origin)
    A, B, C, D, E = dot(d, d), dot(d, ray), 1.0, dot(d, w), dot(ray, w)
    den = A * C - B * B
    if den < 1e-9 * A or not A:
        return None                                           # parallel
    s, t = (B * E - C * D) / den, (A * E - B * D) / den
    if not 0 < s < 1 or t < 2 * MARGIN:
        return None
    p, q = add(a, d, s), add(origin, ray, t)
    return p if dist(p, q) < 6.0 else None


def _holding(zones, *points) -> set:
    """Zones that hold the start or the goal: those can't be flown around."""
    return {z["name"] for z in zones for p in points if dist(z["pos"], p) < z["r"]}


def after_stop(sm: Starmap, system: str, start, target: Place, left: float, rest: list[tuple[Place, float | None]], spot=None) -> list[dict]:
    """You stopped with `left` on the counter, not quite where planned: the jumps still to come, from where you really are.
    With a spot to reach, the last stop moves to the new nearest point."""
    at = sm.jump(system, start, target, left)["end"]
    legs = list(rest)
    if spot and legs and legs[-1][1] is not None:
        before = sm.route(system, at, legs[:-1])
        a = before[-1]["end"] if before else at
        t = legs[-1][0]
        full = dist(a, t.pos)
        legs[-1] = (t, max(MARGIN, _rounded(full * (1 - along(a, t.pos, spot)) - t.arrive)))
    return sm.route(system, at, legs)


# ------------------------------------------------------------------ around trouble
def lane_angle(sm: Starmap, system: str, a, goal) -> float:
    """Degrees between coming in from a and the nearest usual way in to goal."""
    v = sub(goal, a)
    n = math.sqrt(dot(v, v))
    best = 180.0
    for p in sm.targets(system):
        if p.major and dist(p.pos, goal) > 0.3:
            u = sub(goal, p.pos)
            c = dot(u, v) / max(1e-9, n * math.sqrt(dot(u, u)))
            best = min(best, math.degrees(math.acos(max(-1.0, min(1.0, c)))))
    return best


def around(sm: Starmap, system: str, start, goal: Place, zones, limit: int = 3) -> dict:
    """The straight jump, and ways to come in from an angle nobody waits on, clear of the marked areas. A route is only as
    long as it needs to be; the last jump always starts at a stop in empty space."""
    held = _holding(zones, start, goal.pos)
    direct = sm.jump(system, start, goal, None)
    out = {"direct": {"jumps": [direct], "hits": sm.hits(start, goal.pos, zones, held)}, "ways": [], "inside": sorted(held & _holding(zones, goal.pos))}
    free = [t for t in sm.spread(system) if dist(t.pos, start) > 2 and dist(t.pos, goal.pos) > 0.5]
    found = []

    def last(at, legs, jumps):
        end = sm.jump(system, at, goal, None)
        if end["blocked"] or sm.hits(at, goal.pos, zones, held) or dist(at, goal.pos) < 1.5:
            return
        angle = lane_angle(sm, system, at, goal.pos)
        if angle < 2.0:
            return
        found.append((_ends(jumps) + end["gone"] - min(angle, 25.0) * 0.12 + 4 * len(legs), angle, jumps + [end]))

    def stops(at, target):
        shown = dist(at, target.pos) - target.arrive
        for f in (0.2, 0.35, 0.5, 0.65, 0.8):
            left = _rounded(shown * (1 - f))
            if left >= MARGIN and shown - left >= MARGIN:
                j = sm.jump(system, at, target, left)
                if not j["blocked"] and not sm.hits(at, j["end"], zones, held):
                    yield j

    firsts = [(t, j) for t in free for j in stops(start, t)]
    for t, j in firsts:
        last(j["end"], [t], [j])
    if not found:                                             # boxed in: allow one more stop
        firsts.sort(key=lambda tj: dist(tj[1]["end"], goal.pos))
        for t, j in firsts[:60]:
            for t2 in free:
                if t2 is not t and dist(t2.pos, j["end"]) > 2:
                    for j2 in stops(j["end"], t2):
                        last(j2["end"], [t, t2], [j, j2])
    found.sort(key=lambda f: f[0])
    used = set()
    for _, angle, jumps in found:
        if jumps[0]["to"] in used:
            continue
        used.add(jumps[0]["to"])
        out["ways"].append({"jumps": jumps, "angle": angle})
        if len(out["ways"]) >= limit:
            break
    return out


# ------------------------------------------------------------------ somewhere quiet
def quiet(sm: Starmap, system: str, start, zones=(), limit: int = 4) -> list[dict]:
    """Two-jump stops far from every usual lane and every place, not too far to fly."""
    majors = [p for p in sm.spread(system) if p.major and dist(p.pos, start) > 3]
    best: list = []
    n = 0
    for first in majors:
        for f in (0.35, 0.65):
            shown = dist(start, first.pos) - first.arrive
            j = sm.jump(system, start, first, _rounded(shown * (1 - f)))
            if j.get("error") or j["blocked"] or sm.hits(start, j["end"], zones, _holding(zones, start)):
                continue
            for second in majors:
                if second is first:
                    continue
                shown2 = dist(j["end"], second.pos) - second.arrive
                for f2 in (0.3, 0.55):
                    left = _rounded(shown2 * (1 - f2))
                    if left < MARGIN or shown2 - left < 2:
                        continue
                    j2 = sm.jump(system, j["end"], second, left)
                    gone = j["gone"] + j2["gone"]
                    cost = 0.012 * gone                       # a little further is worth it only if it's a lot quieter
                    floor = (best[0][0] + cost) if len(best) >= 40 else 0.0
                    s = sm.seclusion(system, j2["end"], floor)
                    score = min(s["lane_gm"], s["near_gm"] / 2) - cost
                    if len(best) >= 40 and score <= best[0][0]:
                        continue
                    if j2["blocked"] or sm.hits(j["end"], j2["end"], zones) or any(dist(z["pos"], j2["end"]) < z["r"] * 2 for z in zones):
                        continue
                    n += 1
                    heapq.heappush(best, (score, n, [j, j2], s))
                    if len(best) > 40:
                        heapq.heappop(best)
    out: list = []
    for score, _, jumps, s in sorted(best, key=lambda b: -b[0]):
        if all(dist(jumps[-1]["end"], o["jumps"][-1]["end"]) > 3 for o in out):
            out.append({"jumps": jumps, **s})
            if len(out) >= limit:
                break
    return out


# ------------------------------------------------------------------ between systems
def gates(sm: Starmap) -> dict:
    """{(system, other system): the gateway to use}: "Pyro Gateway" in Stanton leads to "Stanton Gateway" in Pyro."""
    out = {}
    for s in sm.systems:
        for o in sm.systems:
            if s != o and sm.find(s, f"{o} Gateway") and sm.find(o, f"{s} Gateway"):
                out[(s, o)] = sm.find(s, f"{o} Gateway")
    return out


def system_path(sm: Starmap, a: str, b: str) -> list[str] | None:
    links, todo, seen = gates(sm), [[a]], {a}
    while todo:
        p = todo.pop(0)
        if p[-1] == b:
            return p
        for s, o in links:
            if s == p[-1] and o not in seen:
                seen.add(o)
                todo.append(p + [o])
    return None


# ------------------------------------------------------------------ what the player keeps
def _num(v, lo, hi, default=None):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v)) if math.isfinite(v) else default


def _text(v, n=60) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


class QuantumBook:
    """quantum.json in the data folder: trouble areas and saved spots. This PC only."""

    def __init__(self, path: Path):
        self.path, self._lock = path, threading.Lock()
        d = None
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        self.zones = self.clean_zones(d.get("zones")) if isinstance(d, dict) and "zones" in d else \
            [{"name": n, "system": s, "place": n, "r": 1.0, "on": on} for s, n, on in TROUBLE]
        self.spots = self.clean_spots(d.get("spots")) if isinstance(d, dict) else []

    @staticmethod
    def clean_zones(rows) -> list[dict]:
        out = []
        for z in rows if isinstance(rows, list) else []:
            if not isinstance(z, dict) or not SYSTEM_RE.fullmatch(str(z.get("system") or "")) or not _text(z.get("name")):
                continue
            rec = {"name": _text(z["name"]), "system": z["system"], "r": _num(z.get("r"), 0.1, 50, 1.0), "on": bool(z.get("on", True))}
            if z.get("place"):
                rec["place"] = _text(z["place"])
            elif all(_num(z.get(k), -500, 500) is not None for k in "xy"):
                rec.update(x=_num(z["x"], -500, 500), y=_num(z["y"], -500, 500))
            else:
                continue
            out.append(rec)
        return out[:60]

    @staticmethod
    def clean_spots(rows) -> list[dict]:
        out = []
        for p in rows if isinstance(rows, list) else []:
            if isinstance(p, dict) and SYSTEM_RE.fullmatch(str(p.get("system") or "")) and _text(p.get("name")) \
                    and all(_num(p.get(k), -500, 500) is not None for k in "xyz"):
                out.append({"name": _text(p["name"]), "system": p["system"], **{k: _num(p[k], -500, 500) for k in "xyz"}})
        return out[:200]

    def keep(self, zones=None, spots=None) -> None:
        with self._lock:
            if zones is not None:
                self.zones = self.clean_zones(zones)
            if spots is not None:
                self.spots = self.clean_spots(spots)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"zones": self.zones, "spots": self.spots}, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)

    def active(self, sm: Starmap, system: str) -> list[dict]:
        out = []
        for z in self.zones:
            if not z["on"] or z["system"] != system:
                continue
            p = sm.find(system, z["place"]) if z.get("place") else None
            pos = p.pos if p else (z["x"], z["y"], 0.0) if "x" in z else None
            if pos:
                out.append({"name": z["name"], "r": z["r"], "pos": pos})
        return out


# ------------------------------------------------------------------ for the page
def describe(sm: Starmap, system: str, jumps: list[dict], zones, drive: dict | None) -> dict:
    """A route as the page and the guide use it: numbers rounded, time and fuel for the ship, what it passes."""
    out, held = [], _holding(zones, *(p for j in jumps[:1] + jumps[-1:] for p in ((j["start"],) if j is jumps[0] else ()) + ((j["end"],) if j is jumps[-1] else ())))
    for j in jumps:
        rec = {"to": j["to"], "shown": round(j["shown"], 2), "left": j["left"], "gone": round(j["gone"], 2),
               "start": [round(x, 4) for x in j["start"]], "end": [round(x, 4) for x in j["end"]]}
        if j.get("error"):
            rec["error"] = j["error"]
        if j["blocked"]:
            rec["blocked"] = j["blocked"]
        h = sm.hits(j["start"], j["end"], zones, held)
        if h:
            rec["hits"] = h
        if drive:
            rec["secs"] = round(1000 * j["gone"] / drive["speed"])
        out.append(rec)
    gone = _ends(jumps)
    r = {"jumps": out, "gone": round(gone, 1)}
    if drive:
        r["secs"] = sum(x["secs"] for x in out)
        if drive.get("range"):
            r["fuel"] = round(100 * gone / drive["range"])
    end = jumps[-1]
    if end["left"] is not None:
        s = sm.seclusion(system, end["end"])
        r["spot"] = {"near": s["near"], "near_gm": round(s["near_gm"], 1), "lane": s["lane"], "lane_gm": round(s["lane_gm"], 2)}
    return r
