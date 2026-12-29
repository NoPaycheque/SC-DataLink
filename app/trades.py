# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Round trips from UEX's prices, and what your own cargo runs really earned (docs/industry.md).

The log writes what you asked a cargo counter for, never its answer. So each request is held against your balance: when
that moved by the same amount, it counts as paid. Without balance readings a run says it's unconfirmed."""
from __future__ import annotations

from collections import defaultdict

from .parsers.common import ts_epoch

HOLD_DAYS = 7
PAID_S = 180.0


def round_trips(data: dict, scu: int, budget: int | None = None, system: str = "", start: str = "", legal: bool = True, same_system: bool = False,
                top: int = 30) -> list[dict]:
    """The best there-and-back pairs: what to carry each way, and both profits added up."""
    terms, at = data["terminals"], defaultdict(dict)
    for name, tid, pb, ps, stock, want, ill, _ in data["rows"]:
        if not (legal and ill):
            at[tid][name] = (pb, ps, stock, want)
    ids = [t for t in at if str(t) in terms]
    sells = {t: [(n, r) for n, r in at[t].items() if r[1] > 0 and r[3] > 0] for t in ids}

    def leg(a, b):
        best = None
        for n, (_, ps, _, want) in sells[b]:
            pb, _, stock, _ = at[a].get(n) or (0, 0, 0, 0)
            if pb <= 0 or stock <= 0 or ps <= pb:
                continue
            k = min(scu, stock, want, int(budget // pb) if budget else scu)
            if k > 0 and (best is None or k * (ps - pb) > best["profit"]):
                best = {"item": n, "scu": int(k), "buy": pb, "sell": ps, "cost": round(k * pb), "profit": round(k * (ps - pb))}
        return best
    out = []
    for i, a in enumerate(ids):
        ta = terms[str(a)]
        for b in ids[i + 1:]:
            tb = terms[str(b)]
            if (same_system and ta[1] != tb[1]) or (system and system not in (ta[1], tb[1])):
                continue
            if start and start.lower() not in ta[0].lower() and start.lower() not in tb[0].lower():
                continue
            go, back = leg(a, b), leg(b, a)
            if not go or not back:
                continue
            x, y, g, h = (ta, tb, go, back)
            if (start and start.lower() in tb[0].lower()) or (not start and system and tb[1] == system and ta[1] != system):
                x, y, g, h = tb, ta, back, go
            out.append({"from": x, "to": y, "go": g, "back": h, "profit": go["profit"] + back["profit"], "jump": ta[1] != tb[1],
                        "cost": max(g["cost"], h["cost"] - round(g["scu"] * g["sell"]))})      # the way back is paid from the first sale
    out.sort(key=lambda r: r["profit"], reverse=True)
    return out[:top]


def _paid(ts: str, amount: float, readings: list) -> bool | None:
    """Did the balance move by this much (+ sold, - bought) around then? None when nothing was read."""
    t = ts_epoch(ts)
    before = next((r for r in reversed(readings) if ts_epoch(r["ts"]) <= t), None)
    after = next((r for r in readings if t < ts_epoch(r["ts"]) <= t + PAID_S), None)
    if not before or not after:
        return None
    return abs((after["value"] - before["value"]) - amount) <= max(50, abs(amount) * 0.02)


def runs(chunks: list, readings: list, names: dict, place_name) -> dict:
    """Every purchase of cargo put with its sale: the oldest load first, and none older than HOLD_DAYS."""
    seen, events = set(), []
    for c in chunks:
        for e in c:
            if e.get("k") in ("cargo_buy", "cargo_sell"):
                key = (e["ts"], e["k"], e["guid"], e["price"])
                if key not in seen:
                    seen.add(key)
                    events.append(e)
    events.sort(key=lambda e: e["ts"] or "")
    readings = sorted(readings, key=lambda r: r["ts"])
    hold: dict[str, list] = defaultdict(list)
    done = []
    for e in events:
        sell = e["k"] == "cargo_sell"
        paid = _paid(e["ts"], e["price"] if sell else -e["price"], readings)
        if paid is False:                               # the counter refused it: the money never moved
            continue
        who = names.get(e["guid"]) or "Unknown cargo"
        at = place_name(e["at"]) if e.get("at") else None
        if not sell:
            hold[e["guid"]].append({"ts": e["ts"], "scu": e["scu"], "left": e["scu"], "price": e["price"], "at": at, "paid": paid, "name": who})
            continue
        t, need, cost, first, frm, sure = ts_epoch(e["ts"]), e["scu"], 0.0, None, None, paid
        loads = [h for h in hold[e["guid"]] if h["left"] > 0 and t - ts_epoch(h["ts"]) < HOLD_DAYS * 86400]
        for h in loads:
            k = min(need, h["left"]) if need else h["left"]
            cost += h["price"] * k / (h["scu"] or 1)
            h["left"] -= k
            first, frm = first or h["ts"], frm or h["at"]
            sure = sure and h["paid"]
            need = max(0, need - k) if need else 0
            if not need:
                break
        done.append({"ts": e["ts"], "name": who, "scu": e["scu"], "sold": round(e["price"]), "cost": round(cost) if loads else None, "from": frm, "to": at,
                     "profit": round(e["price"] - cost) if loads else None, "hours": round((t - ts_epoch(first)) / 3600, 2) if first else None, "sure": bool(sure)})
    aboard = [{k: h[k] for k in ("ts", "name", "left", "at")} | {"cost": round(h["price"] * h["left"] / (h["scu"] or 1))} for v in hold.values() for h in v
              if h["left"] > 0 and events and ts_epoch(events[-1]["ts"]) - ts_epoch(h["ts"]) < HOLD_DAYS * 86400]
    traded = [d for d in done if d["profit"] is not None]
    by: dict[tuple, list] = {}
    for d in traded:
        r = by.setdefault((d["name"], d["from"] or "?", d["to"] or "?"), [0, 0])
        r[0], r[1] = r[0] + 1, r[1] + d["profit"]
    h = sum(d["hours"] or 0 for d in traded)
    return {"runs": done[::-1][:200], "hold": aboard, "profit": sum(d["profit"] for d in traded), "found": sum(d["sold"] for d in done if d["profit"] is None),
            "n": len(traded), "per_hour": round(sum(d["profit"] for d in traded) / h) if h > 0.2 else None,
            "best": [{"name": k[0], "from": k[1], "to": k[2], "n": v[0], "profit": v[1]} for k, v in sorted(by.items(), key=lambda x: -x[1][1])[:8]]}
