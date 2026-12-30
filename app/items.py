# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Where you left your things: your own item moves, as the game's log writes them (docs/industry.md).

The log names the storage when you open it (<RequestLocationInventory> Location[RR_CRU_LEO], then an inventory id
"<you>:Location:<id>") and every move you make (<Inventory Mgmt Request Queued> Type[Store|Move|Interaction|...] with
the source, the target, the item and how many). ItemBuilder turns one log into net changes per place and item;
merge_items() adds the logs up in order.

A new patch gathers everything you own in one place, usually your home, so only moves made in the patch you're playing
count (patch_chunks). Older logs still help to name a storage.

It's an estimate, and the page says so: things you haven't touched since the patch, sold at a kiosk, lost to a wipe or
moved by the freight elevator aren't in those lines. A count never goes below zero.
"""
from __future__ import annotations

import re
from collections import defaultdict

from .parsers.common import pretty_item, ts_epoch

_REST = {"LEO": "", "L1": "L1", "L2": "L2", "L3": "L3", "L4": "L4", "L5": "L5"}
_BODY = {"CRU": "Crusader", "HUR": "Hurston", "ARC": "ArcCorp", "MIC": "microTech"}
_STATION = {"RR_CRU_LEO": "Seraphim Station", "RR_HUR_LEO": "Everus Harbor", "RR_ARC_LEO": "Baijini Point",
            "RR_MIC_LEO": "Port Tressler", "GrimHEX": "Grim HEX", "Stanton3_Area18": "Area 18",
            "Stanton4_NewBabbage": "New Babbage"}
_SYSTEM = {"Stanton": "Stanton", "Pyro": "Pyro", "Nyx": "Nyx", "Magnus": "Magnus", "Castra": "Castra"}


def place_name(raw: str) -> str:
    """The log's storage name as a person would say it: "Stanton2_Orison" -> "Orison", "RR_CRU_L1" -> "Crusader L1"."""
    if raw in _STATION:
        return _STATION[raw]
    m = re.fullmatch(r"RR_JP_([A-Z][a-z]+)([A-Z][a-z]+)", raw)
    if m:
        return f"{m.group(2)} Gateway ({m.group(1)})"
    m = re.fullmatch(r"RR_(\w+?)_(LEO|L\d)", raw)
    if m:
        body = _BODY.get(m.group(1)) or re.sub(r"^P(\d)$", r"Pyro \1", m.group(1))
        return f"{body} {_REST[m.group(2)] or 'orbit station'}".strip()
    s = re.sub(r"^(Stanton|Pyro|Nyx)(\d?[a-f]?)_", "", raw)
    s = s.replace("DistributionCentre_", "Distribution Centre ").replace("RayariHydro_", "Rayari ")
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s.replace("_", " ")).strip() or raw


class ItemBuilder:
    """One log file -> {"places": {id: name}, "moves": [[ts, place id, item class, +/- n]]}."""
    MAX_MOVES = 4000

    def __init__(self):
        self.places: dict[str, str] = {}
        self.moves: list[list] = []
        self.branch: str | None = None    # the game version this log is from ("sc-alpha-5.0.0")
        self.here: str | None = None      # the storage id of the place you're at; None in space
        self._opened: str | None = None

    def feed(self, ev: dict):
        t = ev["type"]
        if t == "system_info" and ev["key"] == "branch":
            self.branch = ev["value"]
        elif t == "inv_place":
            self._opened = ev["place"]
        elif t == "inv_id" and self._opened:
            self.places.setdefault(ev["id"], self._opened)
        elif t == "inv_here":
            self.here = None if ev["id"] == "0" else ev["id"]
        elif t == "inv_move" and len(self.moves) < self.MAX_MOVES:
            if ev["src"]:
                self.moves.append([ev["ts"], ev["src"], ev["item"], -ev["n"]])
            if ev["dst"]:
                self.moves.append([ev["ts"], ev["dst"], ev["item"], ev["n"]])

    def result(self) -> dict:
        return {"places": dict(self.places), "moves": self.moves}


def patch_chunks(chunks: list[tuple], current: str | None) -> tuple[list[dict], str | None]:
    """[(patch or None, ItemBuilder.result())], oldest first, and the installed game's patch -> (the chunks with only
    this patch's moves, the patch). Without an installed patch it's the newest log's. The names of all storages stay.
    A log that doesn't say its version is left out, unless no patch is known at all."""
    patch = current or next((p for p, _ in reversed(chunks) if p), None)
    return [c if p == patch else {"places": (c or {}).get("places") or {}} for p, c in chunks], patch


def merge_items(chunks: list[dict], names=None, since: str = "") -> dict:
    """-> {"places": [{id, name, last, items: [{item, name, n, last}]}], "total"}; newest place first.
    names(class) -> a real item name or None. since: ignore moves before this time (after a wipe)."""
    places: dict[str, str] = {}
    moves = []
    for c in chunks:
        places.update((c or {}).get("places") or {})
        moves.extend((c or {}).get("moves") or [])
    seen, count, last = set(), defaultdict(int), {}
    for ts, pid, item, n in sorted(moves, key=lambda m: m[0] or ""):
        key = (ts, pid, item, n)
        if key in seen or (since and (ts or "") < since):       # the same log can be a backup and the live one
            continue
        seen.add(key)
        k = (pid, item)
        count[k] = max(0, count[k] + n)
        last[k] = ts
    rows: dict[str, dict] = {}
    for (pid, item), n in count.items():
        if n <= 0:
            continue
        r = rows.setdefault(pid, {"id": pid, "name": place_name(places[pid]) if pid in places else "Unnamed storage",
                                  "last": "", "items": []})
        r["items"].append({"item": item, "name": (names(item) if names else None) or pretty_item(item), "n": n,
                           "last": last[(pid, item)]})
        r["last"] = max(r["last"], last[(pid, item)] or "")
    out = sorted(rows.values(), key=lambda r: r["last"], reverse=True)
    for r in out:
        r["items"].sort(key=lambda i: i["name"].lower())
    return {"places": out, "total": sum(len(r["items"]) for r in out),
            "first": min((m[0] for m in moves if m[0]), key=ts_epoch, default=None)}
