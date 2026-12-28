# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Build app/data/starmap.json: where the starmap's jump targets are, for the Quantum tab (docs/quantum.md).

Source: the Star Citizen Wiki's published game data (github.com/StarCitizenWiki/scunpacked-data). Nothing is read from the
game. Only places the starmap itself shows and lets you jump to are kept: hidden mission places are left out, so the
planner can't point at something the game doesn't show. Run once per patch:
    .venv\\Scripts\\python.exe tools\\update_starmap_data.py [--from DIR]      (DIR: already downloaded files)
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import urllib.request
from pathlib import Path

BASE = "https://raw.githubusercontent.com/StarCitizenWiki/scunpacked-data/HEAD/"
VERSION_URL = "https://api.star-citizen.wiki/api/locations/hurston"
OUT = Path(__file__).resolve().parent.parent / "app" / "data" / "starmap.json"
KINDS = {"Star": "star", "Planet": "planet", "Moon": "moon", "Manmade": "station", "Manmade_VisibleOnInteraction": "station",
         "Asteroid_ValidQT": "asteroid"}
SKIP = re.compile(r"^Comm Array|uninitialized", re.I)


def fetch(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "sc-datalink-data-tool", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)


def build(positions: dict, starmap: list, version: str) -> dict:
    info = {x["UUID"]: x for x in starmap}
    systems: dict[str, list] = {}
    seen = set()
    for e in positions["entities"]:
        kind = KINDS.get(e["type"])
        if not kind or SKIP.search(e["name"]) or (kind != "star" and (e["hidden"] or not e["qt_valid"])):
            continue
        key = (e["system"], e["name"])
        if key in seen:
            continue
        seen.add(key)
        if kind == "station" and e["name"].endswith(" Gateway"):
            kind = "gateway"
        qt = (info.get(e["uuid"]) or {}).get("QuantumTravel") or {}
        # name, kind, x, y, z in metres, the radius no jump can pass through, and how far out a jump ends
        systems.setdefault(e["system"].capitalize(), []).append(
            [e["name"], kind, round(e["x"]), round(e["y"]), round(e["z"]), round(qt.get("ObstructionRadius") or 0), round(qt.get("ArrivalRadius") or 0)])
    order = list(dict.fromkeys(KINDS.values())) + ["gateway"]
    return {"game_version": version, "built": datetime.date.today().isoformat(), "source": "Star Citizen Wiki (scunpacked-data)",
            "systems": {s: sorted(v, key=lambda p: (order.index(p[1]), p[0])) for s, v in sorted(systems.items(), key=lambda kv: -len(kv[1]))}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", type=Path)
    a = ap.parse_args()
    load = (lambda n: json.loads((a.src / n).read_text(encoding="utf-8"))) if a.src else (lambda n: fetch(BASE + n))
    d = build(load("starmap_positions.json"), load("starmap.json"), fetch(VERSION_URL)["data"]["version"])
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("wrote", OUT, OUT.stat().st_size // 1024, "KB", d["game_version"], {k: len(v) for k, v in d["systems"].items()})


if __name__ == "__main__":
    main()
