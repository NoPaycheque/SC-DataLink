# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Build app/data/planets.json: each planet and moon with its size, how it turns, and the places on its surface
(docs/planets.md), and put Nyx I in app/data/mining.json, which the Star Citizen Wiki has no spawn table for yet.

Sources: StarOrg Tools by voidput (github.com/voidput/starorg-lab, MIT) for the places, and Citizen Navigator by DayMan84
(github.com/DayMan84/Citizen-Navigator, MIT) for the frame /showlocation and the rotation tables use: microTech and all
of Pyro are turned by a fixed angle between the two. Checked against the Star Citizen Wiki's published
positions; the share of each ore per kind of ground on Nyx I is from scminer.rocks. Nothing is read from the game. Places
the starmap hides are marked: the app shows one only once the game has named it to you. Run once per patch:
    python tools/update_planet_data.py [--from DIR]      (in the .venv; DIR: already downloaded files)
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import statistics
import sys
import urllib.request
from pathlib import Path

LAB = "https://raw.githubusercontent.com/voidput/starorg-lab/HEAD/"
WIKI = "https://raw.githubusercontent.com/StarCitizenWiki/scunpacked-data/HEAD/starmap_positions.json"
NAV = "https://raw.githubusercontent.com/DayMan84/Citizen-Navigator/HEAD/public/data/systems/"
FILES = {"smap.json": LAB + "public/map.json", "sites.json": LAB + "public/map-sites.json",
         "turnOffsets.json": LAB + "src/snares/lib/turnOffsets.json", "starmap_positions.json": WIKI, "nav-stanton.json": NAV + "stanton.json", "nav-pyro.json": NAV + "pyro.json"}
DATA = Path(__file__).resolve().parent.parent / "app" / "data"
GAS = {"Stanton2", "Pyro5"}
KINDS = {"lz": "city", "outpost": "outpost", "poi": "place", "station": "outpost"}
SITES = {"hab": "settlement", "mining": "mining", "science": "science", "security": "security", "farm": "farm", "compound": "outpost",
         "logistics": "logistics", "construction": "construction", "survey": "outpost", "terraformer": "terraformer", "memorial": "place"}
GROUND = {"arid_01": "desert, beach", "granite_01": "mountains", "granite_02": "mountains, alpine", "semi_arid_01": "prairie",
          "balanced_01": "forest, swamp", "limestone_02": "alpine", "LooseRock": "loose rock", "Grass_Low": "short grass",
          "Grass_High": "tall grass", "Water_Stagnant": "still water"}
# % of the rocks on that ground (scminer.rocks, 2026-12-19)
SHARE = {("arid_01", "Copper"): 50.7, ("arid_01", "Aluminum"): 49.3, ("granite_01", "Hephaestanite"): 44.0, ("granite_01", "Torite"): 23.1,
         ("granite_01", "Gold"): 17.2, ("granite_01", "Bexalite"): 15.8, ("semi_arid_01", "Agricium"): 33.7, ("semi_arid_01", "Laranite"): 33.7,
         ("semi_arid_01", "Titanium"): 32.6, ("granite_02", "Quartz"): 49.0, ("granite_02", "Gold"): 26.6, ("granite_02", "Bexalite"): 24.4,
         ("balanced_01", "Tin"): 83.6, ("balanced_01", "Savrilium"): 16.4, ("limestone_02", "Aslarite"): 100, ("LooseRock", "Beryl"): 100,
         ("LooseRock", "Feynmaline"): 50, ("LooseRock", "Glacosite"): 50}
GROUPS = {"ship": "Ship Mining", "vehicle": "Vehicle Mining", "hand": "FPS Mining"}


def latlon(loc) -> list[float]:
    x, y, z = loc
    r = math.hypot(x, y, z) or 1
    return [round(math.degrees(math.asin(z / r)), 3), round(math.degrees(-math.atan2(x, y)), 3)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", type=Path)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    def load(name):
        if a.src:
            return json.loads((a.src / name).read_text(encoding="utf-8"))
        with urllib.request.urlopen(urllib.request.Request(FILES[name], headers={"User-Agent": "sc-datalink-data-tool"}), timeout=90) as r:
            return json.load(r)
    m, sites, turn = load("smap.json"), load("sites.json")["bodies"], load("turnOffsets.json")
    wiki = {(e["system"], e["name"]): e for e in load("starmap_positions.json")["entities"]}
    by = {x["id"]: x for x in m["locations"]}
    nav_pos, nav_at = {}, {}
    for sy in ("Stanton", "Pyro"):
        d = load(f"nav-{sy.lower()}.json")
        nav_pos.update({(sy, b["name"]): b["position"] for b in d["bodies"]})
        nav_at.update({(sy, x["containerName"], x["name"]): latlon(x["localKm"]) for x in d["pois"] if x.get("localKm") and x.get("containerName")})
    shifts: dict = {}
    for x in m["locations"]:                                      # how far each body's frame is turned from the players' one
        k = by.get(x.get("tw") or "")
        if k and x.get("loc") and (n := nav_at.get((x["s"], k["n"], x["n"]))) and "Derelict" not in x["n"]:
            shifts.setdefault(k["id"], []).append((n[1] - latlon(x["loc"])[1] + 180) % 360 - 180)
    med = {k: statistics.median(v) if max(v) - min(v) < 5 or len(v) > 4 else None for k, v in shifts.items()}
    med.update({k: 180.0 for k, v in shifts.items() if statistics.median(abs(x) for x in v) > 179})
    pyro = statistics.median(v for k, v in med.items() if k.startswith("Pyro") and v is not None)
    shift = {x["id"]: pyro if x["s"] == "Pyro" else round(med.get(x["id"]) or 0, 1) for x in m["locations"] if x.get("body")}
    print("frames:", {by[k]["n"]: round(v, 2) for k, v in shift.items() if v})

    def at(loc, bid):
        la, lo = latlon(loc)
        return [la, round((lo + shift.get(bid, 0) + 180) % 360 - 180, 3)]
    bodies, places = {}, {}
    for x in m["locations"]:
        b = x.get("body")
        if x["k"] not in ("planet", "moon") or not b or x["n"] == "Green":
            continue
        w = wiki.get((x["s"].lower(), x["n"]))
        if w and abs(math.hypot(*x["pos"]) - math.hypot(w["x"], w["y"], w["z"])) > 5000:
            print("position differs from the wiki's:", x["n"])
        top = by.get(x.get("p") or "", {})
        bodies[x["id"]] = {"n": x["n"], "s": x["s"], "p": top.get("n") if top.get("k") == "planet" else None, "k": x["k"],
                           "r": round(b["radius"] / 1000, 2), "pos": [round(v) for v in nav_pos.get((x["s"], x["n"]), x["pos"])], "rot": b.get("rot"), "off": turn.get(x["id"]),
                           **({"gas": 1} if x["id"] in GAS else {}),
                           **({"regions": [[g["n"], g["b"], *at(g["loc"], x["id"])] for g in sites[x["id"]]["regions"]]}
                              if sites.get(x["id"], {}).get("regions") else {})}
    for x in m["locations"]:
        bid = x.get("tw") or x.get("p")
        if x["k"] not in KINDS or not x.get("loc") or bid not in bodies:
            continue
        up = math.hypot(*x["loc"]) / 1000 - bodies[bid]["r"]
        if up > (120 if bid in GAS else 15):                      # in orbit
            continue
        w = wiki.get((x["s"].lower(), x["n"]))
        places.setdefault(bid, []).append([x["id"], x["n"], KINDS[x["k"]], *at(x["loc"], bid), 1 if not w or w["hidden"] else 0])
    for s in sites["Nyx1"]["sites"]:                              # the wiki lists no place on Nyx I
        kind = "settlement" if s.get("hub") else SITES.get(s["c"])
        if kind:
            places.setdefault("Nyx1", []).append([s["id"], s["n"], kind, *at(s["loc"], "Nyx1"), 0 if s.get("hub") else 1])
    out = {"game_version": m["build"], "built": datetime.date.today().isoformat(), "source": "StarOrg Tools (voidput), Star Citizen Wiki",
           "bodies": bodies, "places": {k: sorted(v, key=lambda p: p[1]) for k, v in places.items()}}
    (DATA / "planets.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("planets.json", (DATA / "planets.json").stat().st_size // 1024, "KB", len(bodies), "bodies",
          {bodies[k]["n"]: (len(v), sum(p[5] for p in v)) for k, v in places.items()})

    # ---- Nyx I for the mining pages
    names = {k: v["full"] for k, v in m["mining"]["ores"].items()}
    row = next(p for p in m["mining"]["providers"] if p["key"] == "Nyx1")
    f = DATA / "mining.json"
    mining = json.loads(f.read_text(encoding="utf-8"))
    comp = {}                                                     # quality, instability and resistance don't change with the place
    for loc in mining["locations"].values():
        for g in loc["groups"]:
            for d in g["deposits"]:
                for c in d.get("comp") or []:
                    comp.setdefault(c["ore"], c)
    usual = {d["name"]: d["sig"] for loc in mining["locations"].values() if loc["name"] != "Nyx I" for g in loc["groups"] for d in g["deposits"]}
    groups: dict[str, list] = {}
    for r in row["rows"]:
        d = {"name": r["dep"], "sig": r["sig"], "ground": GROUND.get(r.get("g"), r.get("g")),
             "p": SHARE.get((r.get("g"), r["dep"].split(" (")[0]), 100 if r["kind"] == "hand" else 0),
             "comp": [{"ore": names.get(o, o), "pct": [lo, hi], **{k: v for k, v in comp.get(names.get(o, o), {}).items() if k in ("q", "inst", "res")}}
                      for o, lo, hi in r["ores"]]}
        if r.get("tier"):
            d["rarity"] = r["tier"]
        if usual.get(d["name"], d["sig"]) != d["sig"]:
            d["half"] = usual[d["name"]]
        groups.setdefault(GROUPS[r["kind"]], []).append(d)
    mining["locations"]["nyx-i"] = {"name": "Nyx I", "type": "Planet", "parent": None, "system": "Nyx", "ground": 1,
                                    "groups": [{"group": g, "p": None, "deposits": v} for g, v in groups.items()]}
    mining["built"] = datetime.date.today().isoformat()
    f.write_text(json.dumps(mining, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print("mining.json: Nyx I", {g: len(v) for g, v in groups.items()})


if __name__ == "__main__":
    main()
