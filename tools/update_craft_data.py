# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Build app/data/craft.json: every blueprint (recipe, and the contracts that can award it), the mining lasers and
modules, and which system / planet each named place belongs to. docs/industry.md.

Source: the Star Citizen Wiki's public API (api.star-citizen.wiki). Nothing is read from the game. Run once per patch:
    .venv\\Scripts\\python.exe tools\\update_craft_data.py [--cache DIR]
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

API = "https://api.star-citizen.wiki/api/v2/"
OUT = Path(__file__).resolve().parent.parent / "app" / "data" / "craft.json"
PAUSE = 0.5          # s between requests: it's a volunteer-run service
cache: Path | None = None


def get(url: str) -> dict:
    f = cache / (hashlib.sha1(url.encode()).hexdigest() + ".json") if cache else None
    if f and f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "sc-datalink-data-tool", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.load(r)
            break
        except OSError as e:
            if attempt == 4:
                raise
            print("  retry", e)
            time.sleep(8 * (attempt + 1))
    time.sleep(PAUSE)
    if f:
        f.write_text(json.dumps(d), encoding="utf-8")
    return d


def pages(path: str, size: int = 200):
    n = 1
    while True:
        d = get(f"{API}{path}{'&' if '?' in path else '?'}page[size]={size}&page[number]={n}")
        yield from d["data"]
        if n >= (d.get("meta") or {}).get("last_page", 1):
            return
        n += 1


def system(name: str | None) -> str | None:
    return (name or "").replace(" System", "").strip() or None


def blueprints() -> dict:
    out = {}
    for b in pages("blueprints"):
        if not b.get("output_name"):
            continue
        o = b.get("output") or {}
        ing = [[i["name"], round(i["quantity_scu"], 3) if i.get("quantity_scu") else None, i.get("quantity")]
               for i in b.get("ingredients") or [] if i.get("name")]
        out[b["uuid"]] = {"n": b["output_name"], "c": b.get("output_class"), "t": o.get("type_label") or o.get("type") or "Other",
                          "s": o.get("sub_type"), "sec": b.get("craft_time_seconds"), "ing": ing,
                          **({"def": 1} if b.get("is_available_by_default") else {})}
    return out


def contracts(bps: dict) -> list:
    out = []
    todo = [m for m in pages("missions") if m.get("has_blueprints") and m.get("released") and not m.get("not_for_release")]
    print(len(todo), "contracts give blueprints")
    for n, m in enumerate(todo):
        d = get(f"{API}missions/{m['uuid']}")["data"]
        pools = []                       # [chance 0-1, [blueprints]]: each pool is rolled once per completion
        for pool in d.get("blueprints") or []:
            ids = [u for u in ((x.get("blueprint_link") or "").rsplit("/", 1)[-1] for x in pool.get("items") or []) if u in bps]
            if ids:
                pools.append([pool.get("drop_chance"), sorted(set(ids))])
        if pools:
            out.append({"n": d["title"], "g": d.get("mission_giver"), "sys": [s for s in map(system, d.get("star_systems") or []) if s],
                        "pay": d.get("reward_max") or d.get("reward_min") or None, "rank": (d.get("min_standing") or {}).get("name"),
                        "ill": 1 if d.get("illegal") else 0, "pools": pools})
        if n % 50 == 0:
            print(" ", n, d["title"])
    return out


def mining() -> dict:
    lasers, mods = {}, {}
    for i in pages("items?filter[type]=WeaponMining"):
        L = i.get("mining_laser") or {}
        p = L.get("laser_power") or {}
        if p.get("max"):
            lasers[i["class_name"]] = {"n": i["name"], "s": i.get("size"), "min": p.get("min"), "max": p["max"],
                                       "slots": L.get("module_slots") or 0, "opt": L.get("optimal_range"), "far": L.get("maximum_range"),
                                       "mod": L.get("modifier_map") or {}}
    for t in ("MiningModifier", "Gadget"):
        for i in pages(f"items?filter[type]={t}"):
            m = i.get("mining_modifier") or {}
            if m:
                mods[i["class_name"]] = {"n": i["name"], "k": m.get("item_type") or t, "act": m.get("type"),
                                         "uses": m.get("charges"), "sec": m.get("duration"), "pw": m.get("power_modifier"),
                                         "mod": m.get("modifier_map") or {}}
    return {"lasers": lasers, "modules": mods}


def places() -> dict:
    out = {}
    for x in pages("locations"):
        name = (x.get("name") or "").strip()
        s = system(x.get("system"))
        if not name or not s or name.startswith(("<", "@")) or x.get("hide_in_starmap") and name in out:
            continue
        par = x.get("parent") or {}
        out.setdefault(name, [s, par.get("name") if par.get("type_name") != "Star" else None, (x.get("type") or {}).get("name")])
    return out


def main():
    global cache
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path)
    a = ap.parse_args()
    if a.cache:
        a.cache.mkdir(parents=True, exist_ok=True)
        cache = a.cache
    sys.stdout.reconfigure(encoding="utf-8")
    ver = next(v["code"] for v in get(API + "game-versions")["data"] if v.get("is_default"))
    bps = blueprints()
    print(len(bps), "blueprints")
    d = {"game_version": ver, "built": datetime.date.today().isoformat(), "source": "api.star-citizen.wiki",
         "blueprints": bps, "contracts": contracts(bps), "mining": mining(), "places": places(),
         "goods": {c["uuid"]: c["name"] for c in pages("commodities") if c.get("name")}}
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(OUT, OUT.stat().st_size // 1024, "KB", ver, len(d["contracts"]), "contracts", len(d["mining"]["lasers"]), "lasers",
          len(d["mining"]["modules"]), "modules", len(d["places"]), "places")


if __name__ == "__main__":
    main()
