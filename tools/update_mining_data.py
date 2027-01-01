# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Rebuild the spawn tables in app/data/mining.json for a new patch:

    .venv\\Scripts\\python.exe tools\\update_mining_data.py [--from DIR]      (DIR: already downloaded files)

The Star Citizen Wiki's extract of the game files (github.com/StarCitizenWiki/scunpacked-data, resources/) has each spawn
table ("provider"): the odds of a kind of rock, each rock's share, its cluster sizes and what's in it. Which place uses which
table is written down in PLACES below. The wiki's own pages aren't read any more: for 4.10.3 they added tables of different
places together (Terminus had Yela's belt in it, a cave's table counted up to eight times), and for 5.0 they have none.

Every share is then checked against StarOrg Tools' separate extract (github.com/voidput/starorg-lab, MIT). The tool stops,
and writes nothing, when a table is missing, new, doesn't add up to 100% or differs there. Nyx I has no table like this: its
rocks follow the ground. tools/update_planet_data.py adds them, so run that one first; this one then fills in what's in them. Names of places, salvage and harvestables are kept from
the file that's there. Players get the new file without a release (mining.py fetches it from this repo once a day).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "app" / "data" / "mining.json"
WIKI = "https://raw.githubusercontent.com/StarCitizenWiki/scunpacked-data/HEAD/resources/"
FILES = {"locations.json": WIKI + "locations.json", "resources.json": WIKI + "resources.json",
         "starorg.json": "https://raw.githubusercontent.com/voidput/starorg-lab/HEAD/public/map.json",
         "commits.json": "https://api.github.com/repos/StarCitizenWiki/scunpacked-data/commits?per_page=1"}
GROUPS = {"SpaceShip_Mineables": "Ship Mining", "GroundVehicle_Mineables": "Vehicle Mining",
          "FPS_Mineables": "FPS Mining", "FPS mineables": "FPS Mining"}
TIERS = ("Common", "Uncommon", "Rare", "Epic", "Legendary")


def pts(body: str, *n: int) -> list[str]:
    return [f"{body}-l{i}" for i in n]


# table -> the places that use it. The Lagrange points were checked against scminer.rocks (5.0) too.
PLACES = {
    "HPP_Stanton1": ["hurston"], "HPP_Stanton1a": ["arial"], "HPP_Stanton1b": ["aberdeen"], "HPP_Stanton1c": ["magda"],
    "HPP_Stanton1d": ["ita"], "HPP_Stanton2a": ["cellin"], "HPP_Stanton2b": ["daymar"], "HPP_Stanton2c": ["yela"],
    "HPP_Stanton2c_Belt": ["yela-belt"], "HPP_Stanton3a": ["lyria"], "HPP_Stanton3b": ["wala"], "HPP_Stanton4": ["microtech"],
    "HPP_Stanton4a": ["calliope"], "HPP_Stanton4b": ["clio"], "HPP_Stanton4c": ["euterpe"], "HPP_AaronHalo": ["aaron-halo"],
    "HPP_Lagrange_A": pts("hur", 1, 4), "HPP_Lagrange_B": ["cru-l4", "arc-l5", "mic-l3"],
    "HPP_Lagrange_C": ["hur-l5", "cru-l3", *pts("mic", 1, 2, 5)], "HPP_Lagrange_D": ["cru-l5", "arc-l3", "mic-l4"],
    "HPP_Lagrange_E": ["hur-l3", *pts("cru", 1, 2)], "HPP_Lagrange_F": ["hur-l2", *pts("arc", 1, 2, 4)],
    "HPP_Pyro1": ["pyro-i"], "HPP_Pyro2": ["monox"], "HPP_Pyro3": ["bloom"], "HPP_Pyro4": ["pyro-iv"], "HPP_Pyro6": ["terminus"],
    "HPP_Pyro5a": ["ignis"], "HPP_Pyro5b": ["vatra"], "HPP_Pyro5c": ["adir"], "HPP_Pyro5d": ["fairo"], "HPP_Pyro5e": ["fuego"],
    "HPP_Pyro5f": ["vuur"], "HPP_Pyro_AkiroCluster": ["akiro-cluster"], "HPP_Pyro_DeepSpaceAsteroids": ["pyro-deep-space"],
    "HPP_Pyro_Warm01": [*pts("pyr1", 1, 2, 3, 4, 5), *pts("pyr2", 1, 2, 3, 4, 5)], "HPP_Pyro_Warm02": pts("pyr3", 1, 2, 3, 4, 5),
    "HPP_Pyro_Cool01": pts("pyr5", 1, 2, 3, 4, 5), "HPP_Pyro_Cool02": pts("pyr6", 1, 2, 3, 4, 5),
    "HPP_Nyx_KeegerBelt": ["keeger-belt"], "HPP_Nyx_GlaciemRing": ["glaciem-ring"],
    "Loot_Caves_Unoccupied_Rock_Stanton": ["caves-stanton"], "Loot_Caves_Unoccupied_Rock_Pyro": ["caves-pyro"],
}
# Tables no place is known for: events, wrecks, and the small asteroid clusters some missions make. Every other cave
# table has the same rocks as the two above (checked below).
# Which outposts have a cave next to them isn't reliable (the wiki named other ones for 4.10.3 and 5.0), so caves are one place per system.
NO_PLACE = {"HPP_ShipGraveyard_001", "HPP_SpaceDerelict_General", "HPP_ResourceRush_Gold", "HPP_ResourceRush_Gold_HighDensity",
            "HPP_Lagrange_G", "HPP_Lagrange_Occupied", "AsteroidCluster_Medium_Yield", "AsteroidCluster_Low_Yield"}
NEW = {"aaron-halo": ("Aaron Halo", "Belt", "Stanton", "Stanton"), "yela-belt": ("Yela Belt", "Belt", "Yela", "Stanton"),
       "pyro-deep-space": ("Pyro deep space asteroids", "Belt", "Pyro", "Pyro"),
       "caves-stanton": ("Caves in Stanton", "Cave", "Stanton", "Stanton"),
       "caves-pyro": ("Caves in Pyro", "Cave", "Pyro", "Pyro")}
BELTS = (("mining-base-", "aaron-halo"), ("rmb-", "pyro-deep-space"))      # bases inside a belt: the finder lists the belt once


def short(v: float):
    return int(v) if float(v).is_integer() else round(v, 2)


def contents(r: dict, physics: dict) -> list[dict]:
    """What's in a rock, the biggest part first."""
    comp = sorted((r.get("Composition") or {}).get("Parts") or [], key=lambda c: -c["MaxPercentage"])
    if any(c["Probability"] != 1 for c in comp):
        sys.exit(f"{r['Key']}: an ore that isn't always in it. find_ore's 'some' has to learn that first")
    rows = []
    for c in comp:
        q = c.get("QualityRange") or {}
        row = {"ore": c["Name"], "pct": [short(c["MinPercentage"]), short(c["MaxPercentage"])],
               "q": [q["EffectiveMin"], q["EffectiveMax"]] if q.get("EffectiveMax") else None, **physics.get(c["Name"], {})}
        if row not in rows:
            rows.append(row)
    return rows


def nyx(loc: dict, res: dict, physics: dict) -> dict:
    """Nyx I's rocks (their names end in _v5): signature and contents from the same files. The shares stay as they are."""
    v5 = {(k.split("_")[1][:3], plain(r["Composition"]["DepositName"] if k.split("_")[1][:3] == "Sur" else k.split("_")[2])): r
          for r in res.values() if (k := r["Key"]).startswith("MineableRock_") and k.endswith("_v5")}
    for g in loc["groups"]:
        kind = {"Ship Mining": "Sur", "Vehicle Mining": "Gro", "FPS Mining": "FPS"}.get(g["group"])
        for d in g["deposits"] if kind else ():
            r = v5.get((kind, plain(d["name"])))
            if not r:
                sys.exit(f"Nyx I: no rock for {d['name']}. Known: {sorted(v5)}")
            if int(r["Signature"]) != d["sig"]:
                print(f"Nyx I {d['name']}: signature {d['sig']} -> {int(r['Signature'])}")
            d["sig"], d["comp"] = int(r["Signature"]), contents(r, physics)
    return loc


def table(p: dict, res: dict, physics: dict) -> list[dict]:
    """A provider's mining groups, as the app keeps them."""
    out = []
    for g in p["Groups"]:
        if g["GroupName"] not in GROUPS or not g["Deposits"]:
            continue
        deps = []
        for d in g["Deposits"]:
            r = res[d["ResourceUUID"]]
            rows = contents(r, physics)
            sizes = [x for x in (d.get("Clustering") or {}).get("Params") or [] if x["RelativeProbability"]]
            dep = {"name": rows[0]["ore"], "sig": int(r["Signature"]), "cls": r["Key"], "p": short(100 * d["RelativeProbability"]), "comp": rows}
            tier = next((t for t in TIERS if re.search(f"(Surface|Asteroid){t}_", r["Key"])), None)      # Beryl's record says both
            if tier:
                dep["rarity"] = tier
            if sizes:
                dep["cluster"] = [min(x["MinSize"] for x in sizes), max(x["MaxSize"] for x in sizes)]
                dep["cluster_p"] = short(100 * d["Clustering"]["ProbabilityOfClustering"])
            deps.append(dep)
        total = sum(d["p"] for d in deps)
        if abs(total - 100) > 0.5 or len({d["cls"] for d in deps}) != len(deps):
            sys.exit(f"{p['Provider']['Name']} {g['GroupName']}: the shares add up to {total:.1f}%")
        out.append({"group": GROUPS[g["GroupName"]], "p": short(100 * g["GroupProbability"]), "deposits": sorted(deps, key=lambda d: d["name"])})
    return out


def plain(name: str) -> str:
    """ "Raw Ouratite" and "Ouratite", "Gold (Ore)" and "Gold": the two sources don't name them the same."""
    return " ".join(w for w in name.lower().split() if w != "raw" and not w.startswith("("))


def rocks(groups: list[dict]) -> dict:
    return {(g["group"], d["cls"]): d["p"] for g in groups for d in g["deposits"]}


def compare(name: str, p: dict, groups: list[dict], other: dict) -> int:
    """Each rock's share of everything that spawns there, against StarOrg's number for it. How many were compared."""
    want = {}
    for r in (other.get(name.replace("HPP_", "")) or {}).get("rows") or []:
        kind = {"ship": "Ship Mining", "vehicle": "Vehicle Mining", "hand": "FPS Mining"}[r["kind"]]
        want[kind, plain(r["dep"])] = want.get((kind, plain(r["dep"])), 0) + (r.get("share") or 0)
    have = {(g["group"], plain(d["name"])): d["p"] * g["p"] / 100 for g in groups for d in g["deposits"]}
    if not want:
        return 0
    # StarOrg leaves the belts' shares a hundred times smaller (their group odds are per asteroid field): compare the proportions
    for kind in {k for k, _ in have}:
        a, b = ({d: v for (k, d), v in t.items() if k == kind} for t in (have, want))
        sa, sb = sum(a.values()), sum(b.values())
        if set(a) != set(b) or any(abs(100 * a[d] / sa - 100 * b[d] / sb) > 0.3 for d in a):
            sys.exit(f"{name} {kind}: the two sources differ\n  wiki    {a}\n  starorg {b}")
    return len(have)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", type=Path)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    def load(name):
        if a.src:
            return json.loads((a.src / name).read_text(encoding="utf-8"))
        with urllib.request.urlopen(urllib.request.Request(FILES[name], headers={"User-Agent": "datalink-data-tool"}), timeout=90) as r:
            return json.load(r)
    version = re.search(r"\d+\.\d+\.\d+-LIVE\.\d+", load("commits.json")[0]["commit"]["message"])
    if not version:
        sys.exit("the wiki's extract isn't a LIVE build right now")
    prov = {p["Provider"]["Name"]: p for p in load("locations.json")}
    res = {r["UUID"]: r for r in load("resources.json")}
    other = {p["key"]: p for p in load("starorg.json")["mining"]["providers"]}
    old = json.loads(OUT.read_text(encoding="utf-8"))["locations"]
    physics = {c["ore"]: {k: c[k] for k in ("inst", "res") if c.get(k) is not None}
               for l in old.values() for g in l["groups"] for d in g["deposits"] for c in d.get("comp", [])}
    if gone := set(PLACES) - set(prov):
        sys.exit(f"tables that are gone: {sorted(gone)}")
    caves = {n for n in prov if n.startswith("Loot_Caves_")}
    if new := set(prov) - set(PLACES) - NO_PLACE - caves:
        sys.exit(f"new tables, put them in PLACES: {sorted(new)}")
    cave = rocks(table(prov["Loot_Caves_Unoccupied_Rock_Stanton"], res, physics))
    if odd := [n for n in caves if rocks(table(prov[n], res, physics)) != cave]:
        sys.exit(f"these caves have other rocks now: {odd}")

    out, n = {}, 0
    for name, slugs in PLACES.items():
        groups = table(prov[name], res, physics)
        n += compare(name, prov[name], groups, other)
        for slug in slugs:
            was = old.get(slug) or dict(zip(("name", "type", "parent", "system"), NEW[slug]))
            rest = [g for g in was.get("groups") or [] if "Mining" not in g["group"] and not (slug == "terminus" and g["group"] == "Salvage")]
            out[slug] = {**{k: was.get(k) for k in ("name", "type", "parent", "system")}, "groups": groups + rest}
    for slug, l in old.items():                              # the bases in the belts, for when the game names one
        belt = next((b for start, b in BELTS if slug.startswith(start)), None)
        if belt:
            rest = [g for g in l["groups"] if "Mining" not in g["group"]]
            out[slug] = {**{k: l.get(k) for k in ("name", "type", "parent", "system")}, "belt": belt,
                         "groups": [g for g in out[belt]["groups"] if "Mining" in g["group"]] + rest}
            if not any("Mining" not in g["group"] for g in out[belt]["groups"]):
                out[belt]["groups"] = out[belt]["groups"] + rest
    out["nyx-i"] = nyx(old["nyx-i"], res, physics)
    data = {"game_version": version.group(), "built": time.strftime("%Y-%m-%d"), "source": "StarCitizenWiki/scunpacked-data", "locations": dict(sorted(out.items()))}
    OUT.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"{version.group()}: {len(PLACES)} tables, {n} shares the same in both sources, {len(out)} places. Gone: {sorted(set(old) - set(out))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
