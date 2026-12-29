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

from .parsers.common import (MANUFACTURERS, is_npc, pretty_item, pretty_ship, remember_shop_request, take_shop_request,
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
    """Per-log-file money events: confirmed buys/sells, money received, completed contracts, and your own ships
    destroyed or disabled (what a ship costs you = its losses + the claims read off the screen, wallet.py)."""

    def __init__(self):
        self.events: list[dict] = []
        self._pending: dict[str, dict] = {}
        self._at: str | None = None     # the last storage you opened: where a cargo counter is (trades.py)
        self._me: str | None = None     # your character id: from the connection line (or the login line)

    def feed(self, ev: dict):
        t = ev["type"]
        if t in ("login", "nickname"):
            self._me = ev["geid"]
        elif t == "vehicle_destroyed" and self._me and ev.get("owner_id") == self._me and ev.get("vehicle_class"):
            self.events.append({"ts": ev.get("ts"), "k": "ship_lost", "ship": pretty_ship(ev["vehicle_class"]),
                                "full": ev["to_level"] >= 2, "by": ev.get("killer") or ""})
        elif t == "shop_request":
            remember_shop_request(self._pending, ev)
        elif t == "shop_response":
            req = take_shop_request(self._pending, ev["shop_id"])
            if req and ev["result"].lower() == "success":
                self.events.append({"ts": req.get("ts"), "k": req["kind"], "item": req["item"],
                                    "qty": req["quantity"], "price": req["price"], "shop": req["shop"]})
        elif t == "inv_place":
            self._at = ev["place"]
        elif t == "cargo_request":
            self.events.append({"ts": ev.get("ts"), "k": "cargo_" + ev["kind"], "guid": ev["guid"], "scu": ev["scu"], "price": ev["price"], "at": self._at})
        elif t == "uec_received":
            self.events.append({"ts": ev.get("ts"), "k": "recv", "from": ev["name"], "amount": ev["amount"]})
        elif t == "uec_sent":
            self.events.append({"ts": ev.get("ts"), "k": "sent", "to": ev["name"], "amount": ev["amount"]})
        elif t == "contract" and ev.get("status") in ("complete", "completed"):
            self.events.append({"ts": ev.get("ts"), "k": "contract", "name": ev.get("name"), "rep": ev.get("rep") or 0})

    def result(self) -> list[dict]:
        return list(self.events)


WALLET_CATS = {
    "claim": "Insurance claims",
    "landing": "Landing services (repair, restock, refuel)",
    "other": "Other costs not in the log (fines, fees...)",
}
CLAIM_KINDS = ("claim_screen", "claim_done", "expedite")


def _fmt_k(n: int) -> str:
    return f"{n / 1000:.1f}K" if n >= 1000 else str(n)


def wallet_costs(readings: list[dict], sightings: list[dict], buys: list[dict], sells: list[dict],
                 recv: list[dict]) -> dict:
    """Money the log can't explain, from balance readings off the mobiGlas (wallet.py).

    Between two readings: unexplained = balance change - (logged sales + money received - logged purchases).
    Spending is labelled by what was on screen in between: a Fleet Manager claim (its rounded fee decides how much
    of it was the claim), the Landing page (repair / restock / refuel), or neither ("other" - fines and the like).
    More money than the log explains is income the log doesn't show (mission rewards, mostly)."""
    rs = sorted(readings, key=lambda r: r["ts"])
    money = ([(ts_epoch(e["ts"]), -e["price"]) for e in buys] + [(ts_epoch(e["ts"]), e["price"]) for e in sells]
             + [(ts_epoch(e["ts"]), e["amount"]) for e in recv])
    items = []
    for a, b in zip(rs, rs[1:]):
        ta, tb = ts_epoch(a["ts"]), ts_epoch(b["ts"])
        u = round(b["value"] - a["value"] - sum(v for t, v in money if ta < t <= tb))
        if abs(u) < 1:
            continue
        if u > 0:
            items.append({"ts": b["ts"], "since": a["ts"], "kind": "income", "amount": u,
                          "note": "more than the log explains - mission rewards or other income"})
            continue
        spend = -u
        seen = [s for s in sightings if ta < ts_epoch(s.get("last") or s["ts"]) and ts_epoch(s["ts"]) <= tb]
        claims = [s for s in seen if s["kind"] in CLAIM_KINDS]
        landing = [s for s in seen if s["kind"] == "landing"]
        if b.get("first") and b.get("opened"):
            # b is the first reading after the mobiGlas opened, so the change happened while it was closed: the
            # Landing page seen in this same mobiGlas session can't have caused it.
            landing = [s for s in landing if ts_epoch(s["ts"]) < ts_epoch(b["opened"]) - 1]
        fees: dict[str, int] = {}
        for s in claims:
            if s["kind"] == "claim_screen" and s.get("fee") is not None:
                key = s.get("vehicle") or "?"
                fees[key] = max(fees.get(key, 0), s["fee"])
        est = sum(fees.values()) if fees else None
        if claims and not landing:
            parts = [("claim", spend)] if est is None or spend <= est * 1.1 + 100 else [("claim", est), ("other", spend - est)]
        elif claims:
            c = min(spend, est) if est else 0
            parts = [("claim", c), ("landing", spend - c)]
        elif landing:
            parts = [("landing", spend)]
        else:
            parts = [("other", spend)]
        ships = sorted({s["vehicle"] for s in claims if s.get("vehicle")})
        where = sorted({s["location"] for s in landing if s.get("location")})
        notes = {"claim": ", ".join(ships) + (f" (the terminal showed {_fmt_k(est)})" if est is not None else ""),
                 "landing": ", ".join(where), "other": "nothing on screen explained it"}
        for kind, amount in parts:
            if amount >= 1:
                items.append({"ts": b["ts"], "since": a["ts"], "kind": kind, "amount": round(amount),
                              "note": notes[kind].strip(", "), **({"ships": ships} if kind == "claim" else {})})
    totals = defaultdict(int)
    counts = defaultdict(int)
    for it in items:
        totals[it["kind"]] += it["amount"]
        counts[it["kind"]] += 1
    return {"items": items, "totals": dict(totals), "counts": dict(counts),
            "balance": dict(rs[-1]) if rs else None, "readings": len(rs)}


def ship_costs(losses: list[dict], wallet_items: list[dict]) -> list[dict]:
    """Per ship of yours: times destroyed / disabled (log) and insurance claims with what they cost (balance).
    A claim that covered several ships at once is split evenly between them."""
    rows: dict[str, dict] = {}

    def row(ship: str) -> dict:
        return rows.setdefault(ship.lower(), {"ship": ship, "lost": 0, "disabled": 0, "claims": 0, "claim_cost": 0,
                                              "last_lost": None, "by": Counter()})
    for e in losses:
        r = row(e["ship"])
        r["lost" if e["full"] else "disabled"] += 1
        if e["full"] and (not r["last_lost"] or e["ts"] > r["last_lost"]):
            r["last_lost"] = e["ts"]
        if e.get("by") and e["by"] != "unknown":
            r["by"]["NPCs" if is_npc(e["by"]) else e["by"]] += 1
    for it in wallet_items:
        if it["kind"] != "claim" or not it.get("ships"):
            continue
        for ship in it["ships"]:
            r = row(ship)
            r["claims"] += 1
            r["claim_cost"] += round(it["amount"] / len(it["ships"]))
    out = []
    for r in rows.values():
        r["by"] = [n for n, _ in r["by"].most_common(3)]
        out.append(r)
    return sorted(out, key=lambda r: (r["claim_cost"], r["lost"], r["disabled"]), reverse=True)[:50]


def _key(e: dict) -> tuple:
    """What makes two events the same event (the same log read as live and as a backup). A fixed set of the
    fields that identify one - no `or` chains: a 0 price or full=False must not fall through to another
    field and merge unrelated events. Two genuinely identical purchases in the same second still collapse -
    the log gives no way to tell those apart."""
    return (e["k"], e.get("ts"), e.get("item"), e.get("from"), e.get("to"), e.get("name"), e.get("ship"),
            e.get("price"), e.get("amount"), e.get("rep"), e.get("full"), e.get("qty"), e.get("shop"),
            e.get("by"))


def summarize(chunks: list[list[dict]], lo: float, hi: float, max_rows: int = 500, wallet: dict | None = None) -> dict:
    """Everything the Economy tab shows for [lo, hi) (epochs). Duplicates (the same log read as live and as a
    backup) are dropped. wallet = WalletLedger.between() for the same range: balance readings and what was on
    screen, which add the costs the log doesn't record (wallet_costs)."""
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
    sent = [e for e in events if e["k"] == "sent"]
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
    w = wallet_costs(wallet.get("readings", []), wallet.get("sightings", []), buys, sells, recv) if wallet else None
    extra = 0
    if w:
        for kind, label in WALLET_CATS.items():
            if w["totals"].get(kind):
                by_cat[label]["spent"] += w["totals"][kind]
                by_cat[label]["buys"] += w["counts"][kind]
                extra += w["totals"][kind]
        for it in w["items"]:
            if it["kind"] != "income":
                by_day[datetime.fromtimestamp(ts_epoch(it["ts"])).strftime("%Y-%m-%d")] += it["amount"]
    total = spent + extra
    cats = sorted(({"category": k, "spent": round(v["spent"]), "buys": v["buys"],
                    "from_balance": k in WALLET_CATS.values(),
                    "share": round(100 * v["spent"] / total, 1) if total else 0} for k, v in by_cat.items()),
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
    income = w["totals"].get("income", 0) if w else 0
    ships = ship_costs([e for e in events if e["k"] == "ship_lost"], w["items"] if w else [])
    return {
        "spent": round(total), "spent_shops": round(spent), "spent_unlogged": extra, "sold": round(sold),
        "received": received, "income_unlogged": income,
        "sent": sum(e["amount"] for e in sent),
        "net": round(sold + received + income - total - sum(e["amount"] for e in sent)), "purchases_count": len(buys),
        "contracts_done": len(contracts), "rep": sum(e["rep"] for e in contracts),
        "categories": cats, "top_items": items[:25], "repeat_items": [r for r in items if r["times"] > 1][:25],
        "by_day": [{"day": d, "spent": round(v)} for d, v in sorted(by_day.items())],
        "purchases": rows[:max_rows], "purchases_total": len(rows),
        "transfers": sorted([{"ts": e["ts"], "from": e["from"], "amount": e["amount"]} for e in recv]
                            + [{"ts": e["ts"], "to": e["to"], "amount": -e["amount"]} for e in sent],
                            key=lambda e: e["ts"] or "", reverse=True)[:200],
        "first": events[0]["ts"] if events else None, "last": events[-1]["ts"] if events else None,
        "ships": ships,
        "wallet": {"balance": w["balance"], "readings": w["readings"],
                   "items": list(reversed(w["items"]))[:200]} if w else None,
    }
