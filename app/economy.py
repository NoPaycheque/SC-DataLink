# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Economy over any date range - "where is my money going?".

Built from what Game.log records (checked against real 4.x logs):
  * shop purchases and sales - <CEntityComponentShopUIProvider::SendShopBuyRequest> (shop terminals) and
    <CEntityComponentShoppingProvider::SendStandardItemBuyRequest> (kiosks such as cargo offices), each confirmed by
    a RmShopFlowResponse result[Success]. client_price is the total paid for the quantity.
  * money other players send you ("X has sent you: N aUEC"), completed contracts (rep; payouts aren't logged).
NOT in the log: ship claim / insurance / expedite fees, fines, refuel/repair costs, your wallet balance. What
re-equipping after a claim costs DOES show up - as the purchases you make afterwards.

Each LogBackups file is indexed once (EconomyBuilder results cached in server_history.json next to ships and
prices), the live log is fed as it grows, and summarize() answers any range instantly.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime

from .parsers.common import (MANUFACTURERS, pretty_item, pretty_ship, remember_shop_request, take_shop_request,
                             ts_epoch)

SHIP_MAKERS = set(MANUFACTURERS) | {"GLSN", "HRST", "MRAI", "CNOU", "BANU", "XIAN", "AOPOA"}

# Checked in this order (first match wins). Built from the items in real purchase logs.
CATEGORIES = [
    ("Ammo & grenades", re.compile(r"_mag(_|$)|ammo|_gren_|gren_frag|_battery_")),
    ("Personal weapons & attachments", re.compile(r"_(rifle|pistol|smg|shotgun|sniper|lmg|launcher|knife)_|optics|"
                                                  r"_barrel_|_underbarrel|_compensator|_suppressor|_stock_")),
    ("Ship components", re.compile(r"^(qdrv|jdrv|shld|powr|cool|radr|qed|emp|mining_laser|salvage_head)_|scitem$")),
    ("Ship weapons & missiles", re.compile(r"^misl_|cannon|repeater|gatling|scattergun|torpedo|rocketpod|"
                                           r"massdriver|distortion|_s\d{1,2}$")),
    ("Armor & clothing", re.compile(r"_(core|helmet|legs|arms|backpack|undersuit|armor|flightsuit|jacket|pants|shirt|"
                                    r"boots|gloves|hat|vest)(_|$)")),
    ("Medical", re.compile(r"crlf_|medgun|medpen|healing|_med_|oxypen")),
    ("Tools (mining, salvage, tractor)", re.compile(r"multitool|tractor|salvage|mining|tool_resource|^grin_")),
    ("Food & drink", re.compile(r"drink|food|bottle|burrito|sandwich|noodle|pizza|hotdog|_bar_|candy|coffee|^can_")),
    ("Cargo & base building", re.compile(r"container|carryable|basebuilding|fabricator|crate")),
]


def is_ship(item: str) -> bool:
    """'DRAK_Clipper', 'RSI_Ursa_Medivac' - a maker code then CapitalisedWords, no size/part suffix."""
    parts = item.split("_")
    return (len(parts) >= 2 and parts[0] in SHIP_MAKERS and parts[0].isupper() and parts[1][:1].isupper()
            and not re.search(r"_S\d+$|SCItem|Cannon|Repeater|Gatling|Scattergun|Torpedo|Missile", item))


def category(item: str) -> str:
    if is_ship(item):
        return "Ships"
    i = item.lower()
    for name, rx in CATEGORIES:
        if rx.search(i):
            return name
    return "Other"


def nice_name(item: str) -> str:
    return pretty_ship(item) if is_ship(item) else pretty_item(item)


class EconomyBuilder:
    """Per-log-file money events: confirmed buys/sells, money received, completed contracts."""

    def __init__(self):
        self.events: list[dict] = []
        self._pending: dict[str, dict] = {}

    def feed(self, ev: dict):
        t = ev["type"]
        if t == "shop_request":
            remember_shop_request(self._pending, ev)
        elif t == "shop_response":
            req = take_shop_request(self._pending, ev["shop_id"])
            if req and ev["result"].lower() == "success":
                self.events.append({"ts": req.get("ts"), "k": req["kind"], "item": req["item"],
                                    "qty": req["quantity"], "price": req["price"], "shop": req["shop"]})
        elif t == "uec_received":
            self.events.append({"ts": ev.get("ts"), "k": "recv", "from": ev["name"], "amount": ev["amount"]})
        elif t == "contract" and ev.get("status") in ("complete", "completed"):
            self.events.append({"ts": ev.get("ts"), "k": "contract", "name": ev.get("name"), "rep": ev.get("rep") or 0})

    def result(self) -> list[dict]:
        return list(self.events)


def _key(e: dict) -> tuple:
    return (e["k"], e.get("ts"), e.get("item") or e.get("from") or e.get("name"), e.get("price") or e.get("amount"))


def summarize(chunks: list[list[dict]], lo: float, hi: float, max_rows: int = 500) -> dict:
    """Everything the Economy tab shows for [lo, hi) (epochs). Duplicates (the same log read as live and as a
    backup) are dropped."""
    seen, events = set(), []
    for chunk in chunks:
        for e in chunk:
            ts = ts_epoch(e.get("ts")) if e.get("ts") else None
            if ts is None or not lo <= ts < hi:
                continue
            k = _key(e)
            if k in seen:
                continue
            seen.add(k)
            events.append(e)
    events.sort(key=lambda e: e.get("ts") or "")
    buys = [e for e in events if e["k"] == "buy"]
    sells = [e for e in events if e["k"] == "sell"]
    recv = [e for e in events if e["k"] == "recv"]
    contracts = [e for e in events if e["k"] == "contract"]

    spent = sum(e["price"] for e in buys)
    by_cat: dict[str, dict] = defaultdict(lambda: {"spent": 0.0, "buys": 0})
    by_item: dict[str, dict] = {}
    by_day: dict[str, float] = defaultdict(float)
    for e in buys:
        c = category(e["item"])
        by_cat[c]["spent"] += e["price"]
        by_cat[c]["buys"] += 1
        it = by_item.setdefault(e["item"], {"item": e["item"], "name": nice_name(e["item"]), "category": c,
                                            "spent": 0.0, "qty": 0, "times": 0})
        it["spent"] += e["price"]
        it["qty"] += e["qty"]
        it["times"] += 1
        by_day[datetime.fromtimestamp(ts_epoch(e["ts"])).strftime("%Y-%m-%d")] += e["price"]
    cats = sorted(({"category": k, "spent": round(v["spent"]), "buys": v["buys"],
                    "share": round(100 * v["spent"] / spent, 1) if spent else 0} for k, v in by_cat.items()),
                  key=lambda r: -r["spent"])
    items = sorted(by_item.values(), key=lambda r: -r["spent"])
    for r in items:
        r["spent"] = round(r["spent"])
    rows = [{"ts": e["ts"], "kind": e["k"], "item": e["item"], "name": nice_name(e["item"]), "category": category(e["item"]),
             "quantity": e["qty"], "price": e["price"], "shop": e.get("shop", "")}
            for e in reversed(buys + sells)]
    rows.sort(key=lambda r: r["ts"] or "", reverse=True)
    received = sum(e["amount"] for e in recv)
    sold = sum(e["price"] for e in sells)
    return {
        "spent": round(spent), "sold": round(sold), "received": received,
        "net": round(sold + received - spent), "purchases_count": len(buys),
        "contracts_done": len(contracts), "rep": sum(e["rep"] for e in contracts),
        "categories": cats, "top_items": items[:25], "repeat_items": [r for r in items if r["times"] > 1][:25],
        "by_day": [{"day": d, "spent": round(v)} for d, v in sorted(by_day.items())],
        "purchases": rows[:max_rows], "purchases_total": len(rows),
        "transfers": [{"ts": e["ts"], "from": e["from"], "amount": e["amount"]} for e in reversed(recv)][:200],
        "first": events[0]["ts"] if events else None, "last": events[-1]["ts"] if events else None,
    }
