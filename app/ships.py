"""Your ships, your gear, and what it costs.

Built from lines the game already writes (checked on the user's 4.x logs):
  * <Vehicle Control Flow> ... ClearDriver ... releasing control token for 'ESPR_Talon_978989663832'
        -> you were piloting that ship (written when you leave the seat)
  * SetVehicleSpawningInformations - VehicleEntityId: [id]       -> ship retrieved at an ASOP terminal
  * <Player Selected Quantum Target> / <Quantum Drive Arrived> ... | NOT AUTH | <ship>_<id>[id]|
                                                                 -> quantum jumps in the ship you are in
  * <Vehicle Destroyed> ... (owner player [your id])             -> your ship was disabled / destroyed
  * <AttachmentReceived> Player[you] Attachment[.., class, ..] Port[..]  -> your full loadout when you spawn
  * <EquipItem> / <StoreItem>                                     -> loadout changes
  * shop purchases                                                -> what an item costs (for "gear lost")

"Time" for a ship = from when it was retrieved (or first seen in your hands) until you last left its seat,
so a little time spent walking to the pad counts too. The game doesn't log when you sit down.
"""
from __future__ import annotations

import re
from collections import Counter

from .parsers.common import is_kill, pretty_item, pretty_ship, ts_epoch

MAX_SESSION_S = 6 * 3600         # one ship "session" can't be longer than this (closed game mid-flight etc.)
# Sitting down isn't logged, only leaving the seat - so with no quantum jump in between, a kill is credited to
# the last ship you left within this window (you usually got back into it). Measured on the user's logs: a
# real kill came 13 min after the previous seat release.
KILL_AFTER_RELEASE_S = 20 * 60


class ShipBuilder:
    """Per-log-file facts about the ships YOU flew. Results are cached per LogBackups file."""

    def __init__(self):
        self.my_geid: str | None = None
        self.me: str | None = None
        self.vehicles: dict[str, dict] = {}
        self.active: str | None = None
        self.last_release: tuple[str, float] | None = None

    def _veh(self, vid: str, ts: str | None, cls: str | None = None) -> dict:
        v = self.vehicles.get(vid)
        if v is None:
            v = {"id": vid, "cls": None, "first": ts, "last": ts, "retrieved": 0, "flown": False, "qt": 0,
                 "kills": 0, "disables": 0, "victims": Counter(), "lost": 0, "disabled": 0}
            self.vehicles[vid] = v
        if cls and not v["cls"]:
            v["cls"] = cls
        if ts:
            if not v["first"] or ts < v["first"]:
                v["first"] = ts
            if not v["last"] or ts > v["last"]:
                v["last"] = ts
        return v

    def feed(self, ev: dict):
        t, ts = ev["type"], ev.get("ts")
        if t == "login":
            self.me, self.my_geid = ev["name"], ev["geid"]
        elif t == "nickname" and not self.my_geid:
            self.me, self.my_geid = ev["name"], ev["geid"]
        elif t == "ship_spawn":
            self._veh(ev["vehicle_id"], ts)["retrieved"] += 1
        elif t == "qt":
            v = self._veh(ev["vehicle_id"], ts, ev["vehicle_class"])
            v["flown"] = True
            if ev["stage"] == "select":
                v["qt"] += 1
            self.active = ev["vehicle_id"]
        elif t == "vehicle_release":
            if self.my_geid and ev["geid"] != self.my_geid:
                return
            v = self._veh(ev["vehicle_id"], ts, ev["vehicle_class"])
            v["flown"] = True
            self.last_release = (ev["vehicle_id"], ts_epoch(ts))
            self.active = None   # you left a pilot seat: you're not flying anything you were flying before
        elif t == "channel_join" and self.me and ev.get("owner", "").lower() == self.me.lower():
            # Boarding YOUR ship ("You have joined channel 'Drake Pitbull : You'") - the log gives the ship's
            # display name only, so match it to a vehicle of yours seen earlier with that model.
            match = [v for v in self.vehicles.values() if v["cls"] and pretty_ship(v["cls"]) == ev["ship"]]
            if match:
                # (an older vehicle of the same model may stand in for a fresh one: don't stretch its time)
                v = max(match, key=lambda v: v["last"] or "")
                self.active = v["id"]
                v["flown"] = True
        elif t == "fatal_collision" and ev.get("player_pilot") and ev.get("vehicle_id"):
            v = self._veh(ev["vehicle_id"], ts, re.sub(r"_\d{9,}$", "", ev["vehicle"]))
            v["flown"] = True
        elif t == "vehicle_destroyed":
            full = ev["to_level"] >= 2
            if self.my_geid and ev["owner_id"] == self.my_geid:
                # no ts: losing a parked ship later must not stretch its flying time
                v = self._veh(ev["vehicle_id"], None, ev["vehicle_class"])
                v["lost" if full else "disabled"] += 1
                if self.active == ev["vehicle_id"] and full:
                    self.active = None
                return
            by_me = (self.my_geid and ev["killer_id"] == self.my_geid) or (self.me and ev["killer"] == self.me)
            if by_me and is_kill(ev):
                vid = self._flying_at(ts)
                if vid:
                    v = self.vehicles[vid]
                    v["kills" if full else "disables"] += 1
                    if full:
                        v["victims"][ev["ship"]] += 1

    def _flying_at(self, ts) -> str | None:
        if self.active:
            return self.active
        if self.last_release and 0 <= ts_epoch(ts) - self.last_release[1] <= KILL_AFTER_RELEASE_S:
            return self.last_release[0]
        return None

    def current(self) -> dict | None:
        """The ship you're in (live log only). The game doesn't log sitting down - only quantum jumps and leaving
        the pilot seat - so with nothing newer this is the last ship you piloted ('confirmed': False)."""
        if self.active and (v := self.vehicles.get(self.active)) and v["cls"]:
            return {"ship": pretty_ship(v["cls"]), "class": v["cls"], "since": v["first"], "confirmed": True}
        if self.last_release and (v := self.vehicles.get(self.last_release[0])) and v["cls"] and not v["lost"]:
            return {"ship": pretty_ship(v["cls"]), "class": v["cls"], "since": v["last"], "confirmed": False}
        return None

    def result(self) -> list[dict]:
        """JSON-safe per-vehicle records. Ships retrieved but never seen again keep cls None and are skipped
        when merging (the log never named them)."""
        out = []
        for v in self.vehicles.values():
            if not v["cls"]:
                continue
            secs = max(0.0, ts_epoch(v["last"]) - ts_epoch(v["first"])) if v["flown"] else 0.0
            out.append({**v, "victims": dict(v["victims"]), "seconds": min(secs, MAX_SESSION_S)})
        return out


def merge_ships(chunks: list[list[dict]]) -> list[dict]:
    """Per-vehicle records from all logs -> one row per ship model, most used first."""
    seen: dict[str, dict] = {}
    for chunk in chunks:
        for r in chunk:
            seen[r["id"]] = r   # the same vehicle can be in a backup and the live log: keep the later copy
    rows: dict[str, dict] = {}
    for r in seen.values():
        row = rows.setdefault(r["cls"], {"class": r["cls"], "ship": pretty_ship(r["cls"]), "seconds": 0.0,
                                         "retrievals": 0, "sessions": 0, "qt": 0, "kills": 0, "disables": 0,
                                         "lost": 0, "disabled": 0, "victims": Counter(), "last": None})
        row["seconds"] += r["seconds"]
        row["retrievals"] += r["retrieved"]
        row["sessions"] += 1 if r["flown"] else 0
        for k in ("qt", "kills", "disables", "lost", "disabled"):
            row[k] += r[k]
        row["victims"].update(r["victims"])
        row["last"] = max(filter(None, [row["last"], r["last"]]), default=None)
    out = []
    for row in rows.values():
        out.append({**row, "hours": round(row["seconds"] / 3600, 1), "victims": dict(row["victims"].most_common())})
    out.sort(key=lambda r: (r["seconds"], r["sessions"], r["last"] or ""), reverse=True)
    return out


# ------------------------------------------------------------------- gear
COSMETIC_PORT = re.compile(r"(?i)^(body_itemport|.*_itemport|helmet_visor|.*mobiglas.*|lens_itemport|radar|"
                           r"universal_necksock.*|teeth.*)$")


def gear_group(port: str) -> str | None:
    p = port.lower()
    if COSMETIC_PORT.match(port):
        return None
    if p.startswith(("armor_", "backpack", "helmethook")):
        return "Armor"
    if p.startswith("weapon_attach_hand"):
        return "In your hands"
    if p.startswith("wep_"):
        return "Weapons"
    if p.startswith(("magazine", "optics", "barrel", "underbarrel")):
        return "Attachments & ammo"
    if p.startswith(("medpen", "grenade", "oxypen", "consumable")):
        return "Consumables"
    if p.startswith(("utility", "module", "tool", "gadget")):
        return "Tools"
    return "Other"


# Ports on a gun or tool, not on your body: "magazine_attach" sits in a gun, "magazine_attach_1" on your armor.
_ON_ITEM = re.compile(r"(?i)^(magazine|module|optics|barrel|underbarrel)_?(attach)?$")


class Loadout:
    """What you're wearing and carrying right now (live log only), from <AttachmentReceived>.

    Spawning writes one burst that starts with your body (Body_ItemPort). After that 5.0 writes each piece you put on:
    first as "local" (the game's guess, often class Default), then as "persistent" when the server agrees. Taking
    something off is only seen as a Store into a storage. Dropping something isn't in the log."""

    def __init__(self):
        self.items: list[dict] = []     # {"item", "port", "group", "id", "on": id of the gun or tool it sits on}
        self.since: str | None = None
        self._last_item: str | None = None

    def feed(self, ev: dict, me: str | None):
        t = ev["type"]
        if t == "attach":
            if not me or ev["player"].lower() != me.lower():
                return False
            if ev["port"].lower() == "body_itemport" or self.since is None:
                self.items, self.since, self._last_item = [], ev.get("ts"), None
            if ev.get("status") == "local":
                return False
            self._add(ev["item"], ev["port"], ev.get("entity_id"))
            return True
        if t == "equip":
            self._add(ev["item"], ev["port"])
            return True
        if t == "store" or (t == "inv_move" and ev.get("worn") and ev["dst"]):
            if t == "store" and me and ev["player"].lower() != me.lower():
                return False
            for it in self.items:
                if it["item"].lower() == ev["item"].lower():
                    self._remove(it)
                    return True
        return False

    def _remove(self, it: dict):
        self.items = [x for x in self.items if x is not it and not (it["id"] and x["on"] == it["id"])]

    def _add(self, item: str, port: str, eid: str | None = None):
        group = gear_group(port)
        if not group:
            return
        part = bool(_ON_ITEM.match(port))
        for it in list(self.items):
            if eid and it["id"] == eid:                              # the same thing on another port: a helmet on its hook
                self.items = [x for x in self.items if x is not it]
            elif eid and it["port"].lower() == port.lower() and (not part or it["on"] == self._last_item):
                self._remove(it)                                     # something new in its place
        if not part:
            self._last_item = eid if group in ("Weapons", "Tools", "In your hands") else self._last_item
        if item.lower() != "default":
            self.items.append({"item": item, "port": port, "group": group, "id": eid, "on": self._last_item if part else None})

    def view(self, prices: dict[str, float]) -> dict:
        groups: dict[str, Counter] = {}
        for it in self.items:
            groups.setdefault(it["group"], Counter())[it["item"]] += 1
        order = ["In your hands", "Weapons", "Armor", "Attachments & ammo", "Consumables", "Tools", "Other"]
        out = []
        total, priced, count = 0.0, 0, 0
        for g in order:
            if g not in groups:
                continue
            rows = []
            for item, n in groups[g].most_common():
                p = price_of(prices, item)
                rows.append({"item": item, "name": pretty_item(item), "count": n, "price": p})
                count += n
                if p is not None:
                    total += p * n
                    priced += n
            out.append({"group": g, "items": rows})
        return {"groups": out, "since": self.since, "value": round(total), "priced": priced, "count": count}


def price_of(prices: dict[str, float], item: str) -> float | None:
    return prices.get(item.lower())


def gear_value(prices: dict[str, float], items: list[str]) -> dict:
    total, priced = 0.0, 0
    for it in items:
        p = price_of(prices, it)
        if p is not None:
            total += p
            priced += 1
    return {"value": round(total), "priced": priced, "count": len(items)}


class PriceBook:
    """Unit prices you paid, per item class (lower-case), from shop purchases. Latest purchase wins."""

    def __init__(self):
        self.prices: dict[str, tuple[str, float]] = {}

    def feed(self, ev: dict):
        if ev["type"] == "shop_request" and ev.get("kind") == "buy" and ev.get("quantity"):
            self._pending = ev
        elif ev["type"] == "shop_response":
            req = getattr(self, "_pending", None)
            self._pending = None
            # kiosk confirmations carry no shop id: they answer the request just before them
            if req and ev["shop_id"] in (req["shop_id"], None) and ev["result"].lower() == "success":
                self.add(req["item"], req["price"] / max(1, req["quantity"]), req.get("ts"))

    def add(self, item: str, unit: float, ts: str | None):
        k = item.lower()
        old = self.prices.get(k)
        if not old or (ts or "") >= old[0]:
            self.prices[k] = (ts or "", round(unit, 2))

    def result(self) -> dict:
        return {k: list(v) for k, v in self.prices.items()}


def merge_prices(chunks: list[dict]) -> dict[str, float]:
    best: dict[str, tuple[str, float]] = {}
    for chunk in chunks:
        for k, (ts, p) in chunk.items():
            if k not in best or ts >= best[k][0]:
                best[k] = (ts, p)
    return {k: v[1] for k, v in best.items()}
