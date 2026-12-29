# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Build app/data/standing.json: every guild and faction with its ranks, and what each contract pays (docs/standing.md).

Sources: the Star Citizen Wiki's public API and its published game data; what the guild boards' contracts pay and ask for, which the
wiki leaves open, is from StarOrg Tools by voidput (github.com/voidput/starorg-lab, MIT). Nothing is read from the game. Run once per patch:
    python tools/update_standing_data.py [--cache DIR]      (in the .venv)
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import update_craft_data as wiki

RAW = "https://raw.githubusercontent.com/StarCitizenWiki/scunpacked-data/HEAD/"
LIST = "https://api.github.com/repos/StarCitizenWiki/scunpacked-data/contents/factions"
LAB = "https://raw.githubusercontent.com/voidput/starorg-lab/HEAD/public/missions.json"
GUILDS = {"Guild Industrial": "United Resource Workers", "Guild Mercenary": "Mercenary Guild", "Guild Science": "Academy of Science",
          "Guild Transport": "Interstellar Transport Guild", "Guild Sports": "Imperial Sports Federation"}
OUT = Path(__file__).resolve().parent.parent / "app" / "data" / "standing.json"


def ranks(scope: dict | None) -> list:
    out = [[s["DisplayName"], s["MinReputation"]] for s in (scope or {}).get("Standings") or []
           if s.get("DisplayName") and not s["DisplayName"].startswith("<") and s["MinReputation"] >= 0]
    return sorted({r[1]: r for r in out}.values(), key=lambda r: r[1])


def factions() -> dict:
    """name -> {"n", "guild", "r": {scope name: [[rank, reputation needed], ...]}}"""
    out = {}
    for f in wiki.get(LIST):
        if not f["name"].endswith(".json"):
            continue
        d = wiki.get(RAW + "factions/" + f["name"])
        rep = d.get("Reputation") or {}
        name = rep.get("DisplayName") or ""
        if not name or name.startswith("<"):
            continue
        ctx, by = rep.get("Context") or {}, {}
        for sc in [ctx.get("PrimaryScope"), *(ctx.get("AdditionalScopes") or []), (rep.get("Hostility") or {}).get("Scope"),
                   (rep.get("Allied") or {}).get("Scope")]:
            r = ranks(sc)
            if sc and len(r) > 1:
                by.setdefault(sc["ScopeName"], r)
        if by:
            f = out.setdefault(name, {"n": name, "guild": 0, "r": {}})      # some have a company and a security branch
            f["r"] = {**by, **f["r"]}
            f["guild"] = 1 if "Guild" in f["r"] else 0
    return out


def lab() -> tuple[dict, dict]:
    """contract id -> [[faction, scope, amount]] it pays, and [[faction, scope, rank, reputation]] it asks for."""
    d = wiki.get(LAB)
    fac = [GUILDS.get(f[1], f[1]) for f in d["factions"]]
    pays, asks = {}, {}
    for x in d["rows"]:
        pays[x["id"]] = [[fac[f], d["scopes"][s], n] for f, s, n in x.get("rep") or [] if f is not None and n and n > 0]
        q = []
        for row in x.get("rq") or []:
            f, s, lo = row[0], row[1], row[2]
            st = d["standings"][lo] if isinstance(lo, int) and 0 <= lo < len(d["standings"]) else None
            if isinstance(f, int) and f >= 0 and st and st[0] and st[1] > 0:
                q.append([fac[f], d["scopes"][s], st[0], st[1]])
        asks[x["id"]] = q
    return pays, asks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path)
    a = ap.parse_args()
    if a.cache:
        a.cache.mkdir(parents=True, exist_ok=True)
        wiki.cache = a.cache
    sys.stdout.reconfigure(encoding="utf-8")
    ver = next(v["code"] for v in wiki.get(wiki.API + "game-versions")["data"] if v.get("is_default"))
    fac = factions()
    print(len(fac), "factions")
    pays, asks = lab()
    contracts, codes, scopes = {}, defaultdict(Counter), defaultdict(Counter)
    for m in wiki.pages("missions"):
        if m.get("not_for_release") or m.get("work_in_progress") or not m.get("released"):
            continue
        gain, more = [], {(f, s): n for f, s, n in pays.get(m["uuid"], [])}
        for g in m.get("reputation_gained") or []:
            g["amount"] = g.get("amount") or more.get((g.get("faction"), g["scope"]))
            if g.get("amount") and g["amount"] > 0 and g.get("faction") in fac and g["scope"] != "Affinity":      # Affinity: not shown in game
                gain.append([g["faction"], g["scope"], g["amount"]])
                scopes[g["faction"]][g["scope"]] += 1
        if not gain:
            continue
        ms = m.get("min_standing") or {}
        contracts[m["uuid"]] = {"n": m["title"], "c": m.get("debug_name") or "", "g": gain,
                                "pay": m.get("reward_max") or m.get("reward_min") or None,
                                "q": asks[m["uuid"]] if m["uuid"] in asks else [[*gain[0][:2], ms["name"], ms["min_reputation"]]] if (ms.get("min_reputation") or 0) > 0 and not ms["name"].startswith("<") else [],
                                "sys": [s for s in map(wiki.system, m.get("star_systems") or []) if s],
                                "ill": 1 if m.get("illegal") else 0, "bp": 1 if m.get("has_blueprints") else 0,
                                "t": m.get("reward_scope") or ""}
        codes[(m.get("debug_name") or "").split("_")[0]].update(x[0] for x in gain[:1])
    # contracts from earlier patches have other ids: who a contract's code name belongs to, when that's clear
    prefix = {k: c.most_common(1)[0][0] for k, c in codes.items() if len(k) > 3 and c.most_common(1)[0][1] >= 0.8 * sum(c.values())}
    used = {x[0] for c in contracts.values() for x in c["g"]}
    d = {"game_version": ver, "built": datetime.date.today().isoformat(), "source": "Star Citizen Wiki",
         "factions": {u: dict(f, main=(scopes[u].most_common(1) or [(next(iter(f["r"])), 0)])[0][0]) for u, f in fac.items() if u in used or f["guild"]},
         "contracts": contracts, "prefix": prefix}
    if len(contracts) < 200:
        sys.exit(f"only {len(contracts)} contracts: not written")
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(OUT, OUT.stat().st_size // 1024, "KB", len(d["factions"]), "factions", len(contracts), "contracts", len(prefix), "code names")


if __name__ == "__main__":
    main()
