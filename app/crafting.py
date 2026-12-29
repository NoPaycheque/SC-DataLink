# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The crafting planner (docs/industry.md): the blueprints you picked, their materials added up, and the fewest places
that have what you're missing. Plain sums on the wiki's recipes and the mining data; nothing is read from the game."""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

MAX_PICKS = 60


def stem(name: str) -> str:
    """"Agricium (Ore)", "Raw Silicon" and "Silicon" are the same material."""
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\((?:ore|raw|r|pure)\)|^raw\s+", "", (name or "").lower()))


class CraftBook:
    """craft_plan.json: {"picks": {blueprint id: how many}, "have": {material: amount}}"""

    def __init__(self, path: Path):
        self.path, self.lock = path, threading.Lock()
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            self.picks = {str(k): max(1, min(99, int(v))) for k, v in d["picks"].items()}
            self.have = [str(x) for x in d["have"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.picks, self.have = {}, []

    def act(self, b: dict, known) -> bool:
        with self.lock:
            do, bid = b.get("do"), str(b.get("id") or "")
            if do == "pick" and bid in known and (bid in self.picks or len(self.picks) < MAX_PICKS):
                try:
                    n = int(b.get("n", 1))
                except (TypeError, ValueError):
                    return False
                if n < 1:
                    self.picks.pop(bid, None)
                else:
                    self.picks[bid] = min(99, n)
            elif do == "have":
                m = str(b.get("name") or "")[:80]
                if b.get("on") and m not in self.have:
                    self.have = [*self.have, m][-300:]
                elif not b.get("on"):
                    self.have = [x for x in self.have if x != m]
            elif do == "clear":
                self.picks, self.have = {}, []
            else:
                return False
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"picks": self.picks, "have": self.have}), encoding="utf-8")
            os.replace(tmp, self.path)
        return True


def plan(picks: dict, have: list, blueprints: dict, mining, system: str = "") -> dict:
    """{"items", "materials": [{name, scu, n, have, places}], "trip": [{name, system, gets}], "missing"}"""
    need: dict[str, list] = {}
    items = []
    for bid, k in picks.items():
        b = blueprints.get(bid)
        if not b:
            continue
        items.append({"id": bid, "n": b["n"], "t": b.get("t"), "k": k, "sec": (b.get("sec") or 0) * k})
        for name, scu, count in b["ing"]:
            r = need.setdefault(name, [0.0, 0])
            r[0] += (scu or 0) * k
            r[1] += (count or 0) * k
    ores = {}
    for o in mining.ores():
        ores.setdefault(stem(o), o)
    mats, where = [], {}
    for name in sorted(need):
        ore = ores.get(stem(name))
        rows = [r for r in mining.find_ore(ore, limit=400) if r.get("slug") and (not system or r["system"] == system)] if ore else []
        got = name in have
        mats.append({"name": name, "scu": round(need[name][0], 3) or None, "n": need[name][1] or None, "have": got, "mined": bool(ore), "places": len(rows)})
        if not got:
            for r in rows:
                w = where.setdefault(r["slug"], {"name": r["name"], "system": r["system"], "type": r["type"], "parent": r["parent"], "gets": {}})
                g = w["gets"].get(name)
                score = r["main"] + r["any"] / 10
                if g is None or score > g[0]:
                    w["gets"][name] = [score, r["group"], r["main"], r.get("ground")]
    left = {m["name"] for m in mats if not m["have"] and m["places"]}
    trip = []
    while left:                                      # always the place with the most of what's left; the better odds decide a tie
        slug = max(where, key=lambda s: (len(left & where[s]["gets"].keys()), sum(where[s]["gets"][m][0] for m in left & where[s]["gets"].keys())))
        w = where[slug]
        gets = sorted(left & w["gets"].keys())
        if not gets:
            break
        trip.append({**{k: w[k] for k in ("name", "system", "type", "parent")}, "slug": slug,
                     "gets": [{"name": m, "how": w["gets"][m][1], "main": w["gets"][m][2], "ground": w["gets"][m][3]} for m in gets]})
        left -= set(gets)
    return {"items": items, "materials": mats, "trip": trip, "missing": [m["name"] for m in mats if not m["have"] and not m["places"]]}
