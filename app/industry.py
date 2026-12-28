# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The Industry tab: hauling plans, timers, trade prices and re-gearing (docs/industry.md).

- **Hauling:** your open contracts' "Deliver 0/6 SCU of X to Y" lines from Game.log, plus what you add by hand, put in
  an order that keeps the flying short. The log often leaves out the pickup, so the page lets the player fill it in.
- **Timers:** refinery jobs, ship rentals or anything else, typed in by the player.
- **Trade and shop prices:** UEX Corp's public API (uexcorp.space), fetched only when the player opens that page.
  The request carries nothing about the player.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.request
from itertools import permutations
from pathlib import Path

log = logging.getLogger(__name__)

DELIVER_RE = re.compile(r"^(?:Deliver|Drop off) (?:(\d+)/(\d+) )?(SCU of )?(.+?) (?:to|at) (.+?)[.:]?$", re.I)
PICKUP_RE = re.compile(r"^(?:Collect|Pick ?up|Retrieve) (?:(\d+)/(\d+) )?(SCU of )?(.+?) (?:from|at) (.+?)[.:]?$", re.I)
UEX = "https://api.uexcorp.space/2.0/"
PRICES_MAX_AGE_S = 3600
ITEMS_MAX_AGE_S = 24 * 3600


# ------------------------------------------------------------------ places
SPACEPORTS = {"riker memorial spaceport": "area 18", "teasa spaceport": "lorville", "august dunlow spaceport": "orison",
              "nb int. spaceport": "new babbage", "new babbage interstellar spaceport": "new babbage"}


class Places:
    """name -> [system, planet or None, kind] from craft.json, forgiving about how a contract spells it."""

    def __init__(self, places: dict):
        self.by = {k.lower(): (k, v) for k, v in places.items()}
        self.tight = {k.replace(" ", ""): v for k, v in self.by.items()}

    def find(self, name: str | None):
        s = (name or "").lower().strip()
        s = SPACEPORTS.get(s, s)
        if not s:
            return None
        if s in self.by:
            return self.by[s]
        if s.replace(" ", "") in self.tight:             # "Area 18" in one place, "Area18" in another
            return self.tight[s.replace(" ", "")]
        hits = [v for k, v in self.by.items() if len(k) > 4 and (k in s or s in k)]
        return max(hits, key=lambda h: len(h[0])) if hits else None

    def cost(self, a: str | None, b: str | None) -> float:
        """How far apart two places are, in rough steps (the log and the wiki give no positions): the same place 0, the
        same planet or moon 1, the same system 5, another system 30. Unknown places count as the same system."""
        if (a or "").lower() == (b or "").lower():
            return 0
        pa, pb = self.find(a), self.find(b)
        if not pa or not pb:
            return 5
        if pa[0] == pb[0]:
            return 0
        (sa, ba, _), (sb, bb, _) = pa[1], pb[1]
        if sa != sb:
            return 30
        fam_a, fam_b = {pa[0], ba} - {None}, {pb[0], bb} - {None}
        return 1 if fam_a & fam_b else 5


# ------------------------------------------------------------------ hauling
def lots_from_contracts(contracts: list[dict]) -> list[dict]:
    """The open contracts' deliveries, newest wording of each objective first. id is stable across refreshes."""
    out = []
    for c in contracts:
        if c.get("status") != "accepted":
            continue
        drops, picks = {}, {}
        for o in c.get("objectives") or []:
            text = " ".join((o.get("text") or "").split())
            for rx, box in ((DELIVER_RE, drops), (PICKUP_RE, picks)):
                m = rx.match(text)
                if m:
                    done, n, scu, item, place = m.groups()
                    key = (item.lower(), place.lower())
                    box[key] = {"item": item, "place": place, "n": int(n) if n else None, "have": int(done or 0),
                                "unit": "SCU" if scu else "", "done": o.get("status") in ("complete", "withdrawn")}
        for (item, place), d in drops.items():
            src = next((p["place"] for (i, _), p in picks.items() if i == item), None)
            out.append({"id": f"log:{c.get('name', '')[:60]}:{item}:{place}"[:200], "contract": c.get("name"), "item": d["item"],
                        "scu": d["n"] if d["unit"] else None, "count": d["n"] if not d["unit"] else None, "from": src,
                        "to": d["place"], "done": d["done"] or bool(d["n"] and d["have"] >= d["n"]), "log": True})
    return out


def plan(lots: list[dict], places: Places, start: str | None = None, capacity: int | None = None) -> dict:
    """-> {"stops": [{place, system, load: [...], drop: [...], aboard}], "cost", "over": bool}. A lot is loaded before it
    is dropped; without a known pickup it counts as already aboard. Exact for up to 7 places, else nearest-next then
    improved by moving stops around."""
    todo = [x for x in lots if not x.get("done") and x.get("to")]
    names: dict[str, str] = {}
    for x in todo:
        for p in (x.get("from"), x["to"]):
            if p:
                names.setdefault(p.lower(), p)
    nodes = list(names)
    before = [(x["from"].lower(), x["to"].lower()) for x in todo if x.get("from") and x["from"].lower() != x["to"].lower()]

    def ok(order) -> bool:
        pos = {n: i for i, n in enumerate(order)}
        return all(pos[a] < pos[b] for a, b in before)

    def cost(order) -> float:
        t, at = 0.0, start
        for n in order:
            t += places.cost(at, names[n]) if at else 0
            at = names[n]
        return t
    cyclic = False
    if len(nodes) <= 7:
        best = min((o for o in permutations(nodes) if ok(o)), key=cost, default=None)
        cyclic = best is None and bool(nodes)
        order = list(best or nodes)
    else:
        order, left, at = [], list(nodes), start
        while left:
            free = [n for n in left if not any(b == n and a in left for a, b in before)]
            cyclic = cyclic or not free
            n = min(free or left, key=lambda m: places.cost(at, names[m]) if at else 0)
            order.append(n)
            left.remove(n)
            at = names[n]
        better = True
        while better and not cyclic:
            better = False
            for i in range(len(order)):
                for j in range(len(order)):
                    o = order[:i] + order[i + 1:]
                    o.insert(j, order[i])
                    if ok(o) and cost(o) < cost(order) - 1e-9:
                        order, better = o, True
    aboard = sum(x.get("scu") or 0 for x in todo if not x.get("from"))
    stops, over = [], bool(capacity and aboard > capacity)
    for n in order:
        load = [x for x in todo if (x.get("from") or "").lower() == n]
        drop = [x for x in todo if x["to"].lower() == n]
        aboard += sum(x.get("scu") or 0 for x in load) - sum(x.get("scu") or 0 for x in drop)
        over = over or bool(capacity and aboard > capacity)
        info = places.find(names[n])
        stops.append({"place": names[n], "system": info[1][0] if info else None, "body": info[1][1] if info else None,
                      "load": [_short(x) for x in load], "drop": [_short(x) for x in drop], "aboard": max(0, aboard)})
    return {"stops": stops, "over": over, "cyclic": cyclic, "capacity": capacity}


def _short(x: dict) -> dict:
    return {k: x.get(k) for k in ("id", "item", "scu", "count", "contract")}


# ------------------------------------------------------------------ kept on disk
def _text(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


class Industry:
    """The player's own entries: timers, lots added by hand, fixes to log lots, savings goal. One small JSON file."""
    MAX = 200

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.d = {"timers": [], "lots": [], "fixes": {}, "goal": 0, "items_since": ""}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            for k, v in self.d.items():
                if isinstance(raw.get(k), type(v)):
                    self.d[k] = raw[k]
        except (OSError, ValueError, AttributeError):
            pass

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d), encoding="utf-8")
        os.replace(tmp, self.path)

    def timers(self) -> list[dict]:
        with self.lock:
            return sorted((dict(t) for t in self.d["timers"]), key=lambda t: t["ends"])

    def lots(self, from_log: list[dict]) -> list[dict]:
        with self.lock:
            out = []
            for x in from_log + [dict(v) for v in self.d["lots"]]:
                fix = self.d["fixes"].get(x["id"]) or {}
                if not fix.get("hide"):
                    out.append({**x, **{k: v for k, v in fix.items() if v not in (None, "")}})
            return out

    def act(self, action: str, a: dict) -> dict:
        """One change by the player on the Industry tab."""
        with self.lock:
            d = self.d
            if action == "timer_add":
                try:
                    mins = float(a.get("minutes"))
                except (TypeError, ValueError):
                    return {"ok": False, "error": "How long? Give hours or minutes."}
                if not 0 < mins <= 60 * 24 * 60:
                    return {"ok": False, "error": "Between 1 minute and 60 days."}
                kind = a.get("kind") if a.get("kind") in ("refinery", "rental", "other") else "other"
                now = time.time()
                d["timers"].append({"id": secrets.token_hex(5), "kind": kind, "label": _text(a.get("label"), 80) or kind.title(),
                                    "place": _text(a.get("place"), 60), "start": now, "ends": now + mins * 60})
                del d["timers"][:-self.MAX]
            elif action == "timer_del":
                d["timers"] = [t for t in d["timers"] if t["id"] != a.get("id")]
            elif action == "lot_add":
                item, to = _text(a.get("item"), 60), _text(a.get("to"), 80)
                if not item or not to:
                    return {"ok": False, "error": "Say what it is and where it goes."}
                d["lots"].append({"id": secrets.token_hex(5), "item": item, "to": to, "from": _text(a.get("from"), 80) or None,
                                  "scu": _num(a.get("scu")), "count": None, "contract": _text(a.get("contract"), 80) or "Added by you",
                                  "done": False})
                del d["lots"][:-self.MAX]
            elif action == "lot_fix":
                lid = _text(a.get("id"), 200)
                fix = d["fixes"].setdefault(lid, {})
                if "from" in a:
                    fix["from"] = _text(a["from"], 80)
                if "scu" in a:
                    fix["scu"] = _num(a["scu"])
                if "done" in a:
                    fix["done"] = bool(a["done"])
                if a.get("hide"):
                    fix["hide"] = True
                    d["lots"] = [x for x in d["lots"] if x["id"] != lid]
                for k in list(d["fixes"])[:-2 * self.MAX]:
                    del d["fixes"][k]
            elif action == "lots_clear":
                d["lots"], d["fixes"] = [], {}
            elif action == "goal":
                d["goal"] = _num(a.get("amount")) or 0
            elif action == "items_since":
                d["items_since"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) if a.get("now") else ""
            else:
                return {"ok": False, "error": "unknown action"}
            self._save()
        return {"ok": True}


def _num(v) -> int | None:
    try:
        return max(0, min(10 ** 12, int(float(v))))
    except (TypeError, ValueError, OverflowError):
        return None


# ------------------------------------------------------------------ UEX prices
class UexPrices:
    """UEX Corp's community prices, cached in the data folder. Asked for only when the player opens a page that shows
    them, at most once an hour (commodities) or once a day (shop items)."""

    def __init__(self, folder: Path, opener=None):
        self.folder = folder
        self._open = opener or urllib.request.urlopen
        self.lock = threading.Lock()
        self.error = ""

    def _get(self, path: str):
        req = urllib.request.Request(UEX + path, headers={"User-Agent": "SC-DataLink", "Accept": "application/json"})
        with self._open(req, timeout=40) as r:
            d = json.loads(r.read().decode("utf-8"))
        if d.get("status") != "ok" or not isinstance(d.get("data"), list):
            raise ValueError(d.get("status") or "unexpected answer")
        return d["data"]

    def _cached(self, name: str, max_age: float, build) -> dict | None:
        f = self.folder / name
        with self.lock:
            old = None
            try:
                old = json.loads(f.read_text(encoding="utf-8"))
                if 0 <= time.time() - old["at"] < max_age:
                    return old
            except (OSError, ValueError, KeyError, TypeError):
                pass
            try:
                new = {"at": time.time(), **build()}
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(new), encoding="utf-8")
                os.replace(tmp, f)
                self.error = ""
                return new
            except Exception as e:  # noqa: BLE001 - offline, or UEX down: keep the old prices
                self.error = f"UEX didn't answer ({e.__class__.__name__})"
                log.info("uex: %s", e)
                return old

    def commodities(self) -> dict | None:
        def build():
            terms = {t["id"]: t for t in self._get("terminals?type=commodity")}
            goods = {c["id"]: c for c in self._get("commodities")}
            rows = []
            for p in self._get("commodities_prices_all"):
                t = terms.get(p["id_terminal"])
                if not t or not (p.get("price_buy") or p.get("price_sell")):
                    continue
                g = goods.get(p["id_commodity"]) or {}
                rows.append([p["commodity_name"], p["id_terminal"], p.get("price_buy") or 0, p.get("price_sell") or 0,
                             p.get("scu_buy") or 0, p.get("scu_sell") or p.get("scu_sell_stock") or 0, 1 if g.get("is_illegal") else 0,
                             p.get("date_modified") or 0])
            used = {r[1] for r in rows}
            return {"rows": rows, "terminals": {str(i): [t.get("displayname") or t.get("nickname") or t["name"], t.get("star_system_name") or "",
                                                         t.get("planet_name") or t.get("orbit_name") or ""] for i, t in terms.items() if i in used}}
        return self._cached("uex_commodities.json", PRICES_MAX_AGE_S, build)

    def items(self) -> dict | None:
        """{item name lower: [price, shop, item name]}: the cheapest shop for each item."""
        def build():
            best: dict[str, list] = {}
            for p in self._get("items_prices_all"):
                b, n = p.get("price_buy") or 0, p.get("item_name") or ""
                if b > 0 and n and (n.lower() not in best or b < best[n.lower()][0]):
                    best[n.lower()] = [b, p.get("terminal_name") or "?", n]
            return {"best": best}
        return self._cached("uex_items.json", ITEMS_MAX_AGE_S, build)


def routes(data: dict, scu: int, budget: int | None = None, system: str = "", start: str = "", legal: bool = True,
           same_system: bool = False, top: int = 40) -> list[dict]:
    """The best single buy-and-sell runs for a hold of `scu`: limited by the stock, the demand and your money."""
    terms = data["terminals"]
    buys, sells = {}, {}
    for name, tid, pb, ps, stock, want, ill, at in data["rows"]:
        if legal and ill:
            continue
        t = terms.get(str(tid)) or ["?", "", ""]
        if pb > 0 and stock > 0 and (not system or t[1] == system) and (not start or start.lower() in t[0].lower()):
            buys.setdefault(name, []).append((pb, t, stock, at))
        if ps > 0 and want > 0:
            sells.setdefault(name, []).append((ps, t, want, at))
    out = []
    for name, bs in buys.items():
        for ps, ts, want, at2 in sells.get(name, ()):
            for pb, tb, stock, at1 in bs:
                if ps <= pb or (same_system and tb[1] != ts[1]):
                    continue
                n = min(scu, stock, want, int(budget // pb) if budget else scu)
                if n > 0:
                    out.append({"item": name, "scu": int(n), "buy": pb, "sell": ps, "from": tb, "to": ts,
                                "cost": round(n * pb), "profit": round(n * (ps - pb)), "roi": round(100 * (ps - pb) / pb),
                                "jump": tb[1] != ts[1], "at": min(at1, at2)})
    out.sort(key=lambda r: r["profit"], reverse=True)
    return out[:top]


# ------------------------------------------------------------------ mining
def break_power(mass: float, resistance_pct: float, laser_mod_pct: float = 0.0) -> float:
    """The laser power a rock needs before it starts to charge: mass / (1 - resistance) / 5, the community's rule of thumb
    (CIG publishes no formula). A laser or gadget changes the rock's resistance by its own percentage."""
    r = max(0.0, min(0.99, resistance_pct / 100 * (1 + laser_mod_pct / 100)))
    return mass / (1 - r) / 5


def can_break(mass: float, resistance_pct: float, mining: dict) -> list[dict]:
    """Each laser head against one rock, alone and with 2 or 3 of the same firing together."""
    out = []
    for cls, L in (mining.get("lasers") or {}).items():
        if L["max"] < 50:                       # hand tools: the data has no real power for them
            continue
        need = break_power(mass, resistance_pct, float((L.get("mod") or {}).get("resistance") or 0))
        heads = next((n for n in (1, 2, 3) if L["max"] * n >= need), None)
        out.append({"class": cls, "name": L["n"] if "_" not in L["n"] else L["n"].replace("mining_laser_", "").replace("_", " ").title(), "size": L.get("s"), "power": L["max"], "need": round(need), "heads": heads,
                    "pct": round(100 * need / L["max"]) if L["max"] else None, "range": L.get("opt")})
    out.sort(key=lambda r: (r["heads"] or 9, r["size"] or 0, r["pct"] or 0))
    return out
