# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Your standing with the guilds and factions, and which contracts raise it fastest (docs/standing.md).

The game doesn't write your reputation anywhere an app may read. This adds up what your finished contracts gave, from your
own logs, so it's a floor: "at least". The player can type in what the mobiGlas says, and the app counts on from there.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from .parsers.common import ts_epoch
from .shipyard import DATA_URL, ShipData

WIPE = ts_epoch("2026-05-14T00:00:00.000Z")            # 4.8 reset every faction's reputation
GUILDS_FROM = ts_epoch("2026-12-18T00:00:00.000Z")     # guild ranks started with 5.0
SCOPES = {"FactionReputation": "Standing", "Guild": "Guild rank", "BountyHunter_BountyHuntersGuild": "Bounty hunting", "BountyHunter": "Bounty hunting",
          "Hauling": "Hauling", "Courier": "Courier", "Security": "Security", "HiredMuscle": "Hired muscle", "Assassination": "Assassination",
          "Emergency": "Emergency", "Wikelo": "Favour", "MissionProviderReputation_Battaglia": "Standing", "Technician": "Technician"}


class StandingData(ShipData):
    """app/data/standing.json, refreshed the same way as the ship data."""
    FILE, URL, PARTS = "standing.json", DATA_URL.replace("ships.json", "standing.json"), ("factions", "contracts", "prefix")


class Standing:
    def __init__(self, path: Path, data: StandingData):
        self.path, self.data = path, data
        self.lock = threading.Lock()
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            self.set = {k: [int(v[0]), float(v[1])] for k, v in d["set"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            self.set = {}

    def put(self, key: str, value) -> bool:
        """The number the mobiGlas shows, typed in by the player. None takes it back."""
        fac, _, scope = key.partition("|")
        if fac not in self.data.data["factions"] or not scope or len(scope) > 60:
            return False
        with self.lock:
            if value in (None, ""):
                self.set.pop(key, None)
            else:
                try:
                    v = int(float(value))
                except (TypeError, ValueError, OverflowError):
                    return False
                if not 0 <= v <= 10_000_000:
                    return False
                self.set[key] = [v, time.time()]
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"set": self.set}), encoding="utf-8")
            os.replace(tmp, self.path)
        return True

    def gains(self, done: list) -> list[tuple]:
        """Finished contracts [(ts, name, code, contract id, rep the notice said)] -> [(time, "faction|scope", amount, name)]."""
        d, out, seen = self.data.data, [], set()
        names: dict[str, list] = {}
        for c in d["contracts"].values():
            names.setdefault(c["n"].lower(), []).append(c)
        for ts, name, code, cid, rep in done:
            t = ts_epoch(ts)
            if (ts, name) in seen or t < WIPE:             # the live log can also be a backup
                continue
            seen.add((ts, name))
            c = d["contracts"].get(cid or "")
            if c is None:                                   # an id from an earlier patch: by its title, when only one has it
                same = names.get((name or "").lower()) or []
                c = same[0] if same and all(x["g"] == same[0]["g"] for x in same) else None
            if c:
                for fac, scope, amount in c["g"]:
                    if scope != "Guild" or t >= GUILDS_FROM:
                        out.append((t, f"{fac}|{scope}", amount, name))
            elif rep and code:
                fac = d["prefix"].get(code.split("_")[0])
                f = d["factions"].get(fac or "")
                if f and not f["guild"]:
                    out.append((t, f"{fac}|{f['main']}", rep, name))
        return out

    def view(self, done: list) -> dict:
        d, total, last, n = self.data.data, {}, {}, {}
        for t, key, amount, _ in self.gains(done):
            if key in self.set and t <= self.set[key][1]:
                continue
            total[key] = total.get(key, 0) + amount
            last[key] = max(last.get(key, 0), t)
            n[key] = n.get(key, 0) + 1
        offers: dict[str, list] = {}
        for c in d["contracts"].values():
            for fac, scope, amount in c["g"]:
                offers.setdefault(f"{fac}|{scope}", []).append((amount, c))
        have = {k: (self.set[k][0] if k in self.set else 0) + total.get(k, 0) for k in {*self.set, *total}}
        rows = []
        for fac, f in d["factions"].items():
            scopes = {s for s in (k.partition("|")[2] for k in offers if k.startswith(fac + "|"))} | ({"Guild"} if f["guild"] else set())
            for s in scopes:
                key = f"{fac}|{s}"
                typed = self.set.get(key)
                v = (typed[0] if typed else 0) + total.get(key, 0)
                ranks = f["r"].get(s) or []
                at = max((i for i, r in enumerate(ranks) if r[1] <= v), default=-1)
                nxt = ranks[at + 1] if ranks and at + 1 < len(ranks) else None
                best = {}
                for amount, c in offers.get(key, []):
                    lacks = [[q[0], SCOPES.get(q[1], q[1]), q[2], q[3] - have.get(f"{q[0]}|{q[1]}", 0)] for q in c["q"] if have.get(f"{q[0]}|{q[1]}", 0) < q[3]]
                    o = {"n": c["n"], "rep": amount, "pay": c["pay"], "asks": [[q[0], q[2], q[3]] for q in c["q"]], "lacks": lacks, "sys": c["sys"], "bp": c["bp"],
                         "ill": c["ill"], "also": [[x[0], x[2]] for x in c["g"] if f"{x[0]}|{x[1]}" != key]}
                    rank = (bool(lacks), sum(x[3] for x in lacks), -amount, -(c["pay"] or 0))       # what you can take now first
                    if c["n"] not in best or rank < best[c["n"]][0]:
                        best[c["n"]] = (rank, o)
                best = [o for _, o in sorted(best.values(), key=lambda x: x[0])]
                rows.append({"key": key, "n": fac, "what": SCOPES.get(s, s), "guild": f["guild"] and s == "Guild", "v": v, "typed": bool(typed),
                             "rank": ranks[at][0] if at >= 0 else None, "from": ranks[at][1] if at >= 0 else 0, "next": nxt, "top": bool(ranks) and nxt is None,
                             "ranks": ranks, "last": last.get(key), "n_done": n.get(key, 0), "offers": best[:14], "n_offers": len(best)})
        rows.sort(key=lambda r: (not r["guild"], -(r["last"] or 0), -r["v"], r["n"]))
        return {"game_version": self.data.version, "rows": rows}
