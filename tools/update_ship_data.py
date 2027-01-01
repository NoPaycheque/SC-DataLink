# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Rebuild app/data/ships.json from the Star Citizen Wiki's game data (api.star-citizen.wiki). Run once per patch:

    .venv\\Scripts\\python.exe tools\\update_ship_data.py [--cache DIR] [--only NAME ...]

For every ship and ground vehicle it keeps the hardpoints a player can change (guns in their mounts and turrets,
missile racks and their missiles, shields, power plants, coolers, quantum drives, radars) with their sizes and the
stock loadout, plus the ship's own numbers. For every ship component it keeps the numbers the Ships tab shows (damage,
DPS, range, shield HP, power, ...) and where it's sold (UEX Corp's prices, as the wiki relays them).

This is public community data, not read from the game: the app never touches the game's files. The wiki asks to be
credited and allows non-commercial use (api.star-citizen.wiki/developers); the Ships tab credits it.
It reads ~320 pages one at a time with a pause between them. --cache keeps the raw answers, so a rerun while
working on this tool doesn't ask the wiki again. Players get a new file from GitHub without a new release (shipyard.py).
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.star-citizen.wiki/api/v2"
OUT = Path(__file__).resolve().parent.parent / "app" / "data" / "ships.json"
UA = "DataLink ship data builder (https://github.com/NoPaycheque/DataLink)"
PAUSE = 0.6
# The wiki's item type -> our slot kind.
ITEM_TYPES = {"WeaponGun": "gun", "Missile": "missile", "MissileLauncher": "rack", "Shield": "shield",
              "PowerPlant": "power", "Cooler": "cooler", "QuantumDrive": "qd", "Radar": "radar"}
OWN_POWER = {"FlightController": "flight", "WheeledController": "flight", "LifeSupportGenerator": "life", "TractorBeam": "tractor",
             "TowingBeam": "towing", "SalvageHead": "salvage", "WeaponMining": "mining", "QuantumInterdictionGenerator": "qed"}
COMPONENTS = ("Shield", "PowerPlant", "Cooler", "QuantumDrive", "Radar")
SKIP_CLASS = re.compile(r"_Display$|_Template|_Tutorial|_NoInterior|_Unmanned|_AI_|_PU_AI|_Wreck", re.I)
MAX_SHOPS = 8

cache_dir: Path | None = None


def get(url: str) -> dict:
    if cache_dir:
        f = cache_dir / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".json")
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.loads(r.read().decode("utf-8"))
            break
        except Exception:  # noqa: BLE001 - retry anything network-ish
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))
    time.sleep(PAUSE)
    if cache_dir:
        f.write_text(json.dumps(d), encoding="utf-8")
    return d


def pages(path: str, **params) -> list[dict]:
    out, n = [], 1
    while True:
        q = {"page[size]": 100, "page[number]": n, **params}
        d = get(f"{API}/{path}?{urllib.parse.urlencode(q)}")
        out += d["data"]
        if n >= d["meta"]["last_page"]:
            return out
        n += 1


def r1(v, nd=1):
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


def label(port: dict) -> str:
    """'port_NameWeaponLeftWing' -> 'Weapon Left Wing'; 'Weapon - Top Right' stays."""
    s = port.get("port_display_name") or port.get("name") or ""
    s = re.sub(r"^port_Name", "", s)
    s = re.sub(r"^hardpoint_", "", s).replace("_", " ")
    s = re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", s)
    s = s.strip().title() if s.islower() else s.strip()
    return re.sub(r"(?i)\bmountedgun\b", "Mounted Gun", s)


def power_use(item: dict) -> list | None:
    """[fewest segments it runs on, most it takes, [[from this many segments, output factor], ...]]. The steps are only
    kept where they matter (shields and coolers); radars, drives and guns have one level."""
    rn = item.get("resource_network") or {}
    p = (rn.get("usage") or {}).get("power") or {}
    if not p.get("max"):
        return None
    out = [r1(p.get("min") or 0, 2), r1(p["max"], 2)]
    steps = sorted({(r["start"], r["modifier"]) for s in rn.get("states") or [] if s.get("name") == "Online"
                    for r in s.get("power_ranges") or [] if r.get("register_range")})
    return out + [[list(x) for x in steps]] if len(steps) > 1 else out


def shops(item: dict) -> list:
    rows = {}
    for p in ((item.get("uex_prices") or {}).get("purchase") or []):
        price = p.get("price_buy")
        if not price:
            continue
        loc = p.get("starmap_location") or {}
        where = p.get("terminal_name") or loc.get("name") or "?"
        key = where
        if key not in rows or price < rows[key][2]:
            rows[key] = [where, loc.get("star_system_name") or "", int(price)]
    return sorted(rows.values(), key=lambda r: r[2])[:MAX_SHOPS]


def item_record(it: dict) -> dict | None:
    kind = ITEM_TYPES.get(it.get("type"))
    if not kind:
        return None
    rec = {"k": kind, "n": it.get("name") or it.get("class_name"), "s": it.get("size") or 0,
           "m": (it.get("manufacturer") or {}).get("name") or "", "g": it.get("grade") or "",
           "c": it.get("class") or ""}
    if it.get("required_tags"):
        rec["tags"] = it["required_tags"]
    pw = power_use(it)
    if pw and kind != "power":
        rec["pw"] = pw[1]               # segments at full power
        rec["pr"] = pw
    if kind not in ("rack", "missile"):        # what it gives off at full power: EM, and a cooler's IR (heat)
        em = it.get("emission") or {}
        rec.update({k: round(em[f]) for k, f in (("em", "em_max"), ("ir", "ir")) if em.get(f)})
    if it.get("type") in COMPONENTS:           # the part itself: health, distortion it takes before it shuts down, share of damage it takes
        du, rs = it.get("durability") or {}, (it.get("durability") or {}).get("resistance") or {}
        rec.update({"php": r1(du.get("health"), 0), "emp": r1((it.get("distortion") or {}).get("max"), 0)})
        if rs:
            rec["take"] = [rs.get("physical"), rs.get("energy"), rs.get("distortion")]
    if kind == "gun":
        vw = it.get("vehicle_weapon") or {}
        mode = (vw.get("modes") or [{}])[0]
        dmg = {}
        for d in vw.get("damages") or []:
            dmg[(d.get("name") or "?").lower()] = round(dmg.get((d.get("name") or "?").lower(), 0) + (d.get("damage") or 0), 1)
        pellets = mode.get("pellets_per_shot") or 1
        alpha = round(sum(dmg.values()) * pellets, 1)
        rpm = mode.get("rpm") or vw.get("rpm") or 0
        dps = mode.get("damage_per_second") or (alpha * rpm / 60 if rpm else 0)
        ammo = it.get("ammunition") or {}
        rec.update({"wt": vw.get("type") or "", "dmg": dmg, "alpha": alpha, "dps": r1(dps), "rpm": rpm,
                    "rng": r1(vw.get("range") or ammo.get("range"), 0), "spd": r1(ammo.get("speed"), 0),
                    "ammo": vw.get("capacity") or None, "fire": mode.get("localised") or ""})
        if not dps and not alpha:
            return None              # tractor beams, mining heads and other non-damage guns
    elif kind == "missile":
        m = it.get("missile") or {}
        tl = m.get("target_lock") or {}
        rec.update({"dmg": r1(m.get("damage_total"), 0), "sig": m.get("signal_type") or "",
                    "lock": r1(m.get("lock_time") or tl.get("time")), "spd": r1(m.get("speed"), 0),
                    "rng": r1(m.get("lock_range_max") or tl.get("range_max"), 0),
                    "rmin": r1(m.get("lock_range_min"), 0), "ang": r1(m.get("lock_angle"), 0), "arm": r1((m.get("delays") or {}).get("arm_time"), 2)})
    elif kind == "rack":
        mr = it.get("missile_rack") or {}
        rec.update({"mc": mr.get("missile_count") or it.get("max_missiles") or 0,
                    "ms": mr.get("missile_size") or 0})
    elif kind == "shield":
        sh = it.get("shield") or {}
        rd = sh.get("regen_delay") or {}
        rec.update({"hp": r1(sh.get("max_health"), 0), "regen": r1(sh.get("regen_rate"), 0),
                    "delay": r1(rd.get("damage")), "down": r1(rd.get("downed"))})
        rs = sh.get("resistance") or {}
        if rs:                                 # [least, most] share of each damage type the shield shrugs off
            rec["sres"] = [[(rs.get(t) or {}).get("min"), (rs.get(t) or {}).get("max")] for t in ("physical", "energy", "distortion")]
    elif kind == "radar":
        ra = it.get("radar") or {}
        aim, sn = ra.get("aim_assist") or {}, ra.get("sensitivity") or {}
        rec.update({"aim": r1(aim.get("distance_max_assignment"), 0), "sens": [sn.get("infrared"), sn.get("electromagnetic"), sn.get("cross_section")]})
    elif kind == "power":
        rec["gen"] = r1((it.get("power_plant") or {}).get("power_segment_generation"))
    elif kind == "cooler":
        rec["cool"] = r1((it.get("cooler") or {}).get("coolant_segment_generation"))
    elif kind == "qd":
        q = it.get("quantum_drive") or {}
        sj = q.get("standard_jump") or {}
        rec.update({"qspd": r1((sj.get("drive_speed") or 0) / 1e6, 1), "cd": r1(sj.get("cooldown_time")),
                    "spool": r1(sj.get("spool_up_time")), "fuel": q.get("quantum_fuel_requirement")})
    buy = shops(it)
    if buy:
        rec["buy"] = buy
    return rec


def slots_of(ship: dict) -> list[dict]:
    """The hardpoints a player can change, flattened: guns (in mounts and turrets), missile racks, components."""
    out = []
    # Turrets the pilot can slave (fire from the pilot's seat) count as pilot guns, as on the wiki.
    slaved = {m.get("port_id") for m in ship.get("mounting_positions") or [] if m.get("is_pilot_slaveable")}

    def tags(*ports) -> dict:
        t = sorted({x for p in ports for x in (p.get("port_tags") or [])})
        return {"pt": t} if t else {}

    def is_turret(p) -> bool:
        return p.get("type") in ("TurretBase", "WeaponMount") or p.get("mount_type") == "Turret"

    def gun(c, chain):
        """One gun port, wherever it sits: its group is the nearest turret above it, else the pilot's."""
        e = c.get("equipped_item") or {}
        if not (c.get("editable") or e):
            return
        tur = next((p for p in reversed(chain) if is_turret(p)), None)
        group, pf = "Pilot", False
        if tur:
            role = tur.get("turret_role") or ("Manned" if "Manned" in (tur.get("sub_type") or "")
                                              or tur.get("type") == "WeaponMount" else "Remote")
            pf = tur["port_id"] in slaved
            group = f"{label(tur)} ({role.lower()}{', pilot can fire' if pf else ''})"
        parent = chain[-1] if chain else c
        out.append({"id": c["port_id"], "g": group, "l": label(parent), "h": parent.get("name") or "", "k": "gun",
                    "s": [c["sizes"]["min"], c["sizes"]["max"]], "i": e.get("class_name"),
                    **({"lock": 1} if not c.get("editable") else {}), **({"pf": 1} if pf else {}),
                    **tags(*chain, c)})

    def find_guns(p, chain=()):
        if p.get("type") == "WeaponGun":
            gun(p, chain)
            return
        for c in p.get("ports") or []:
            find_guns(c, (*chain, p))

    for p in ship.get("ports") or []:
        t, e = p.get("type"), p.get("equipped_item") or {}
        if t not in COMPONENTS and t != "MissileLauncher":
            find_guns(p)
        if t == "MissileLauncher":
            ms = [c for c in p.get("ports") or [] if c.get("type") == "Missile"]
            m0 = (ms[0].get("equipped_item") or {}) if ms else {}
            out.append({"id": p["port_id"], "g": "Missiles", "l": label(p), "h": p.get("name") or "", "k": "rack",
                        "s": [p["sizes"]["min"], p["sizes"]["max"]], "i": e.get("class_name"),
                        "mi": m0.get("class_name"), "mc": len(ms),
                        "ms": ms[0]["sizes"]["max"] if ms else 0,
                        **({"lock": 1} if not p.get("editable") else {})})
        elif t in COMPONENTS:
            out.append({"id": p["port_id"], "g": "Components", "l": label(p), "h": p.get("name") or "", "k": ITEM_TYPES[t],
                        "s": [p["sizes"]["min"], p["sizes"]["max"]], "i": e.get("class_name"),
                        **({"lock": 1} if not p.get("editable") else {})})
    # Two slots with the same label in a group (the Arrow's four "Missile Rack 01/02"): use the hardpoint's name.
    seen: dict[tuple, int] = {}
    for sl in out:
        seen[(sl["g"], sl["l"])] = seen.get((sl["g"], sl["l"]), 0) + 1
    for sl in out:
        h = sl.pop("h", "")
        if seen[(sl["g"], sl["l"])] > 1 and sl["k"] != "gun" and h:
            sl["l"] = label({"name": h})
    return out


def ship_record(v: dict) -> dict:
    sp, ag, wp = v.get("speed") or {}, v.get("agility") or {}, v.get("weaponry") or {}
    q, fu, crew = v.get("quantum") or {}, v.get("fuel") or {}, v.get("crew") or {}
    buy = []
    for p in ((v.get("uex_prices") or {}).get("purchase") or []):
        if p.get("price_buy"):
            buy.append([p.get("terminal_name") or "?", ((p.get("starmap_location") or {}).get("star_system_name") or ""),
                        int(p["price_buy"])])
    rent = []
    for p in ((v.get("uex_prices") or {}).get("rental") or (v.get("uex_prices") or {}).get("rent") or []):
        if p.get("price_rent"):
            rent.append([p.get("terminal_name") or "?", ((p.get("starmap_location") or {}).get("star_system_name") or ""),
                         int(p["price_rent"])])
    rec = {"n": v.get("name"), "m": (v.get("manufacturer") or {}).get("name") or "", "role": v.get("role") or "",
           "career": v.get("career") or "", "size": v.get("size_class"), "ground": 0 if v.get("is_spaceship") else 1,
           "crew": crew.get("max") or crew.get("min"), "hp": v.get("health"), "shp": v.get("shield_hp"),
           "scm": sp.get("scm"), "max": sp.get("max"), "boost": sp.get("boost_forward"),
           "pitch": ag.get("pitch"), "yaw": ag.get("yaw"), "roll": ag.get("roll"),
           "cargo": v.get("cargo_capacity"), "hfuel": fu.get("capacity"), "qfuel": q.get("quantum_fuel_capacity"),
           "pgen": (v.get("power") or {}).get("generation_segments"),
           "dps": {"pilot": wp.get("pilot_dps"), "turret": wp.get("turret_dps")},
           "slots": slots_of(v)}
    # The power screen: how many segments the guns share, how many shield generators can run at once (-1: all), and the
    # segments of the parts that aren't in the builder (thrusters, life support, tools), as the wiki adds them up.
    pools, used = v.get("power_pools") or {}, (v.get("power") or {}).get("used_segments_grouped") or {}
    own = {k: used[g] for g, k in OWN_POWER.items() if used.get(g)}
    if not any(s["k"] == "radar" for s in rec["slots"]) and used.get("Radar"):
        own["radar"] = used["Radar"]
    rec["pwr"] = {"guns": (pools.get("WeaponGun") or {}).get("size") or -1, "shields": (pools.get("Shield") or {}).get("size") or -1, "own": own}
    ar, em = v.get("armor") or {}, v.get("emission") or {}
    if ar.get("health"):                    # 5.0: armour has its own health and takes less from each damage type
        rec["arm"] = [round(ar["health"]), ar.get("damage_physical"), ar.get("damage_energy"), ar.get("damage_distortion")]
    if em.get("ir") or em.get("em_max"):
        rec["sig"] = [em.get("ir"), em.get("em_idle"), em.get("em_max")]
        rec["sm"] = [ar.get("signal_infrared") or 1, ar.get("signal_electromagnetic") or 1]      # the armour's share of it that gets out
        fixed = {k: n for k, n in ((v.get("signature") or {}).get("em_groups_shields") or {}).items() if k not in ("PowerPlant", "WeaponGun", *COMPONENTS)}
        rec["oem"] = round(sum(fixed.values()) / rec["sm"][1])      # EM of parts the builder doesn't change (life support)
    vital = [x.get("HP") for x in (v.get("damage_limits") or {}).get("before_destruction") or [] if x.get("HP")]
    if vital:
        rec["body"] = min(vital)            # the part whose loss destroys the ship ("hp" is every part together)
    if v.get("port_tags"):
        rec["pt"] = v["port_tags"]
    if buy:
        rec["buy"] = sorted(buy, key=lambda r: r[2])[:MAX_SHOPS]
    if rent:
        rec["rent"] = sorted(rent, key=lambda r: r[2])[:MAX_SHOPS]
    return {k: val for k, val in rec.items() if val not in (None, "", []) or k == "slots"}


PREV_ITEM = ("dps", "alpha", "dmg", "hp", "regen", "gen", "cool", "qspd", "pw")
PREV_SHIP = ("hp", "shp", "scm", "max", "cargo", "arm")


def previous(old: dict, version: str) -> dict:
    """The last patch's main numbers, kept beside the new ones so the Shipyard can say what a patch did to a build."""
    if old.get("game_version") == version:
        return old.get("prev") or {}            # the same patch built again: keep what it was compared with
    pick = lambda rec, keys: {**{k: rec[k] for k in keys if rec.get(k) is not None}, **({"aUEC": rec["buy"][0][2]} if rec.get("buy") else {})}
    return {"v": old.get("game_version"), "items": {c: pick(r, PREV_ITEM) for c, r in (old.get("items") or {}).items()},
            "ships": {c: pick(r, PREV_SHIP) for c, r in (old.get("ships") or {}).items()}}


def main(argv: list[str]) -> int:
    global cache_dir
    only = []
    if "--cache" in argv:
        cache_dir = Path(argv[argv.index("--cache") + 1])
        cache_dir.mkdir(parents=True, exist_ok=True)
    if "--only" in argv:
        only = [a.lower() for a in argv[argv.index("--only") + 1:] if not a.startswith("--")]
    items = {}
    for t in ITEM_TYPES:
        rows = pages("items", **{"filter[type]": t})
        kept = 0
        for it in rows:
            rec = item_record(it)
            if rec and it.get("class_name"):
                items[it["class_name"]] = rec
                kept += 1
        print(f"{t}: {kept} of {len(rows)}")
    listing = pages("vehicles")
    version = next((r.get("version") for r in listing if r.get("version")), None)
    keep = [r for r in listing if not SKIP_CLASS.search(r.get("class_name") or "")]
    if only:
        keep = [r for r in keep if (r.get("name") or "").lower() in only]
    print(f"{len(listing)} vehicles, {len(keep)} kept, game data {version}")
    ships = {}
    for i, r in enumerate(sorted(keep, key=lambda r: r["class_name"])):
        v = get(r["link"].replace("/api/vehicles/", "/api/v2/vehicles/"))["data"]
        rec = ship_record(v)
        ships[r["class_name"]] = rec
        print(f"  [{i + 1}/{len(keep)}] {rec['n']}: {len(rec.get('slots', []))} slots")
    # Two entries with the same name (the PYAM Exec variants...): add what differs in the class name.
    by_name: dict[str, list[str]] = {}
    for cls, rec in ships.items():
        by_name.setdefault(rec["n"], []).append(cls)
    for name, classes in by_name.items():
        if len(classes) > 1:
            base = min(classes, key=len)                      # DRAK_Cutlass_Black keeps "Cutlass Black"
            for cls in classes:
                if cls != base or sum(len(c) == len(base) for c in classes) > 1:
                    tail = cls.split("_")[-1]
                    ships[cls]["n"] = f"{name} ({tail.replace('Milt', 'Military')})"
    # Two parts with the same name (an event or ship-only version, like Tempest II Missile and its CitizenCon
    # edition): the plainest class keeps the name, the others get what their class name adds ("(CitCon)").
    by_item: dict[tuple, list[str]] = {}
    for cls, rec in items.items():
        by_item.setdefault((rec["k"], rec["n"]), []).append(cls)
    for (_k, name), classes in by_item.items():
        if len(classes) < 2:
            continue
        base = min(classes, key=lambda c: (len(c), c))
        base_tokens = set(base.lower().split("_"))
        for cls in classes:
            if cls == base:
                continue
            extra = [t for t in cls.split("_") if t.lower() not in base_tokens] or [cls.split("_")[-1]]
            items[cls]["n"] = f"{name} ({' '.join(extra)})"
    missing = sorted({s["i"] for rec in ships.values() for s in rec.get("slots", []) if s.get("i") and s["i"] not in items})
    try:
        prev = previous(json.loads(OUT.read_text(encoding="utf-8")), version)
    except (OSError, ValueError):
        prev = {}
    data = {"game_version": version, "built": time.strftime("%Y-%m-%d"), "source": "api.star-citizen.wiki",
            "prices": "UEX Corp (uexcorp.space), as relayed by api.star-citizen.wiki", "ships": ships, "items": items, "prev": prev}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB, {len(ships)} vehicles, {len(items)} items, "
          f"{len(missing)} stock items not in the item lists)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
