# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The Quantum tab's snare plans: where a Mantis has to sit so that ships on a route pass within its reach (docs/quantum.md).

Geometry on published positions, and public trade prices for which cargo routes pay. It knows nothing about other players:
nothing here reads the game's log or telemetry, and it can't tell whether anyone is coming. Distances are in Gm."""
from __future__ import annotations

from .quantum import Place, Starmap, dist, sub, system_path

KM = 1e-6                    # Gm
REACH = 20 * KM              # the Mantis' snare, each way (Star Citizen Wiki, "Quantum enforcement")
NEAREST = 100 * KM           # no plan closer to a place than this: a snare won't run where it touches a safe zone
SHORTEST = 1.0               # Gm: the snare only catches ships well into their jump
STOP = (0.3, 3.0)            # Gm: how close to and far from the target a stop is suggested
ORBIT = 0.03                 # Gm: a station this near a planet or moon circles it


def circles(sm: Starmap, system: str, p: Place) -> Place | None:
    """The planet or moon a station goes round."""
    if p.kind not in ("station", "asteroid"):
        return None
    near = min((q for q in sm.places(system) if q.kind in ("planet", "moon")), key=lambda q: dist(q.pos, p.pos), default=None)
    return near if near and dist(near.pos, p.pos) < ORBIT else None


def spread(sm: Starmap, system: str, p: Place) -> float:
    """How far from p's middle ships start their jump."""
    body = circles(sm, system, p)
    return max(p.arrive, dist(body.pos, p.pos) if body else 0.0)


def _why_not(sm: Starmap, system: str, a: Place, goal: Place) -> str | None:
    if dist(a.pos, goal.pos) < SHORTEST:
        return "too close: the snare only catches ships well into a jump"
    block = sm.blocked(system, a.pos, goal.pos, goal)
    return f"{block} is in the way, so nobody flies this in one jump" if block else None


def on_line(sm: Starmap, system: str, a: Place, goal: Place, left: float | None = None) -> dict:
    """A stop on the line from a to goal. All jumps to a place run to its middle, so the lines close up toward the goal: at a
    share f of the way out, someone who left x km beside you passes f*x km from you."""
    full = dist(a.pos, goal.pos)
    if left is None:                         # far enough in that everyone who left from around `a` passes within reach
        fits = REACH * full / max(spread(sm, system, a), REACH) - goal.arrive
        left = round(max(STOP[0], min(STOP[1], full / 4, int(fits * 10) / 10)), 1)
    j = sm.jump(system, a.pos, goal, left)
    return {"jump": j, "catch_km": REACH * full / (left + goal.arrive) / KM, "all": REACH * full / (left + goal.arrive) >= spread(sm, system, a)}


def shared(sm: Starmap, system: str, origins: list[Place], goal: Place) -> dict | None:
    """One place near the goal that catches ships from several origins. Fly from the goal straight back toward one of them;
    the others' lines pass `out * angle` away, so nearer in covers more. Picks the most origins, then the most distance."""
    way = {}
    for o in origins:
        d = dist(o.pos, goal.pos)
        way[o.name] = (tuple(c / d for c in sub(o.pos, goal.pos)), spread(sm, system, o) / d)
    least = max(NEAREST, goal.arrive + 2 * REACH)
    best = None
    for o in origins:
        reach = {n: REACH / max(1e-12, wide + dist(u, way[o.name][0])) for n, (u, wide) in way.items()}
        got = [n for n, r in reach.items() if r >= least]
        if len(got) > 1 and o.name in got:
            out = min(min(reach[n] for n in got), dist(o.pos, goal.pos) / 4)
            if best is None or (len(got), out) > (len(best["from"]), best["out"]):
                best = {"toward": o.name, "from": got, "out": out}
    return best


def plan(sm: Starmap, system: str, origins: list[Place], goal: Place, left: float | None = None) -> dict:
    """{"lines": [(origin, on_line)], "shared": ..., "skipped": [{name, why}], "circles": the body a moving goal goes round}"""
    good, skipped = [], []
    for o in origins:
        why = _why_not(sm, system, o, goal)
        if why:
            skipped.append({"name": o.name, "why": why})
        else:
            good.append(o)
    body = circles(sm, system, goal)
    return {"lines": [(o, on_line(sm, system, o, goal, left)) for o in good], "shared": shared(sm, system, good, goal) if len(good) > 1 else None,
            "skipped": skipped, "circles": body.name if body else None}


def cargo_lanes(sm: Starmap, runs: list[dict], where, system: str, top: int = 8) -> list[dict]:
    """The jumps that well-paid cargo runs share. `runs` come from public prices (industry.routes), so this is where a full hold
    pays, not where anyone is. `where(terminal)` gives (system, Place) or None. Runs between systems count in each one."""
    seen, lanes = set(), {}
    for r in runs:
        a, b = where(r["from"]), where(r["to"])
        key = (r["item"], a and a[1].name, a and a[0], b and b[1].name, b and b[0])
        if not a or not b or key in seen:
            continue
        seen.add(key)
        path, at = system_path(sm, a[0], b[0]) or [], a[1]
        for i, sy in enumerate(path):
            end = b[1] if i == len(path) - 1 else sm.find(sy, f"{path[i + 1]} Gateway")
            if sy == system and not _why_not(sm, sy, at, end):
                n = lanes.setdefault((at.name, end.name), {"from": at.name, "to": end.name, "runs": 0, "best": 0, "goods": []})
                n["runs"] += 1
                n["best"] = max(n["best"], r["profit"])
                if r["item"] not in n["goods"]:
                    n["goods"].append(r["item"])
            if i < len(path) - 1:
                at = sm.find(path[i + 1], f"{sy} Gateway")
    out = sorted(lanes.values(), key=lambda n: (-n["runs"], -n["best"]))[:top]
    for n in out:
        n["goods"] = n["goods"][:3]
    return out
