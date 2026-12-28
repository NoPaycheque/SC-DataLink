"""Shared helpers: timestamps, NPC detection, ship names."""
from __future__ import annotations

import re
from datetime import datetime

TS_RE = re.compile(r"^<(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)>")
TS_PREFIX_RE = re.compile(r"^<\d{4}-\d{2}-\d{2}T[^>]+> ?")
ID_SUFFIX_RE = re.compile(r"_\d{9,}$")

# Name shapes the game uses for things that aren't players - surveyed from every killer / victim / entity name in
# the user's 4.x logs (893 distinct names, Dec 2026): NPCs are "PU_..." (PU_Pilots-Human-Criminal-Pilot_Light_...,
# PU_Human-Populace-...), drones and turrets "AIModule_...", ground NPCs "..._NPC_...", map objects
# "StreamingSOC_..."; items, markers and ship parts end in an entity id (handled in is_npc).
NPC_INDICATORS = ("PU_", "AIModule_", "_NPC_", "NPC_", "StreamingSOC_")
HANDLE_RE = re.compile(r"[A-Za-z0-9_-]{2,60}")   # characters an RSI handle can contain

MANUFACTURERS = {
    "AEGS": "Aegis", "ANVL": "Anvil", "ARGO": "Argo", "BANU": "Banu", "CNOU": "C.O.",
    "CRUS": "Crusader", "DRAK": "Drake", "ESPR": "Esperia", "GAMA": "Gatac",
    "GRIN": "Greycat", "KRIG": "Kruger", "KLWE": "Kruger", "MISC": "MISC", "MRAI": "Mirai",
    "ORIG": "Origin", "RSI": "RSI", "TMBL": "Tumbril", "VNCL": "Vanduul", "XIAN": "Aopoa",
    "XNAA": "Aopoa", "CRSD": "Crusader",
}


def parse_ts(line: str) -> str | None:
    m = TS_RE.match(line)
    return m.group(1) if m else None


def ts_epoch(ts: str | None) -> float:
    if not ts:
        return 0.0
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def local_day(ts: str | None) -> str | None:
    """'2026-12-11T04:24:49.199Z' -> local calendar day 'YYYY-MM-DD'."""
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d")
    except ValueError:
        return None


def is_npc(name: str | None) -> bool:
    if not name:
        return True
    n = name.strip()
    if not n or n.lower() in ("unknown", "none", "n/a"):
        return True
    if any(ind in n for ind in NPC_INDICATORS):
        return True
    if not HANDLE_RE.fullmatch(n):      # spaces, dots, brackets...: an object or ship name, not a handle
        return True
    if re.search(r"_\d{6,}", n):        # entity id suffix: an item, marker, ship part or spawned NPC
        return True
    return False


KILL_REASONS_IF_CREDITED = ("SelfDestruct", "ShipItemCritical")


FIGHT_EVENTS = ("vehicle_destroyed", "actor_dead", "actor_death")


def about_me(ev: dict, name: str | None, geid: str | None) -> bool:
    """Is this fight / death line about YOU? Since 0.19.4 SC DataLink only uses fights you were in - your ship
    destroyed, you destroying a ship, your own death. Other people's fights near you are information the game
    doesn't show you, so they're dropped (docs/terms-of-service.md). Other event types: always True."""
    t = ev.get("type")
    n = (name or "").lower()
    if t == "vehicle_destroyed":
        return bool(geid and geid in (ev.get("owner_id"), ev.get("killer_id"))) or bool(n and (ev.get("killer") or "").lower() == n)
    if t == "actor_dead":
        return bool(geid and ev.get("actor_id") == geid) or bool(n and (ev.get("actor") or "").lower() == n)
    if t == "actor_death":
        return bool(geid and geid in (ev.get("victim_id"), ev.get("killer_id"))) or             bool(n and n in ((ev.get("victim") or "").lower(), (ev.get("killer") or "").lower()))
    return True


def entity_killer(ev: dict) -> bool:
    """The 'killer' of a <Vehicle Destroyed> is an object (the ship itself, a turret...), not a player."""
    k, kid = ev.get("killer") or "", ev.get("killer_id") or ""
    return bool(k) and (kid == ev.get("vehicle_id") or k.endswith("_" + kid))


def is_kill(ev: dict) -> bool:
    """Was this ship destruction a kill by a player? reason Combat - or a self-destruct / critical failure the game
    credits to ANOTHER player (4.x logs a ship finished off after being disabled like that; on the user's logs it's
    more common than 'Combat')."""
    if ev.get("reason") == "Combat":
        return True
    return (ev.get("reason") in KILL_REASONS_IF_CREDITED and not entity_killer(ev)
            and ev.get("killer_id") not in (None, "", "0", ev.get("owner_id")) and not is_npc(ev.get("killer")))


def remember_shop_request(pending: dict, ev: dict):
    """Keep a purchase/sale request until its confirmation arrives (newest last)."""
    pending.pop(ev["shop_id"], None)
    pending[ev["shop_id"]] = ev


def take_shop_request(pending: dict, shop_id: str | None) -> dict | None:
    """The request a confirmation answers: by shop id, or - kiosk confirmations carry none - the latest open one."""
    if shop_id:
        return pending.pop(shop_id, None)
    return pending.pop(next(reversed(pending)), None) if pending else None


def strip_entity_id(name: str) -> str:
    return ID_SUFFIX_RE.sub("", name or "")


def pretty_ship(class_name: str | None) -> str:
    """'ANVL_Hornet_F7CM_Mk2' -> 'Anvil Hornet F7CM Mk2'."""
    if not class_name:
        return "Unknown"
    c = strip_entity_id(class_name)
    if c.startswith("@vehicle_Name"):
        c = c[len("@vehicle_Name"):]
    parts = c.split("_")
    if parts and parts[0].upper() in MANUFACTURERS:
        parts[0] = MANUFACTURERS[parts[0].upper()]
    return " ".join(p for p in parts if p)


ITEM_MAKERS = {"behr": "Behring", "klwe": "Klaus & Werner", "volt": "VOLT", "ksar": "Kastak Arms", "grin": "Greycat",
               "crlf": "CureLife", "rsi": "RSI", "basl": "Basilisk", "cds": "Clark Defense", "omc": "Overlord",
               "nvtc": "NV-TAC", "rrs": "RRS", "clda": "CDS", "gmni": "Gemini", "apar": "Apocalypse Arms",
               "lbco": "Lightning Bolt", "hdgw": "Hedeby", "sasu": "Sakura Sun", "kegr": "Kel-To", "doc": "Doomsday",
               "scu": "", "slaver": "Slaver", "cbh": "CBH", "mrai": "Mirai"}
ITEM_WORDS = {"lmg": "LMG", "smg": "SMG", "mag": "magazine", "gren": "grenade", "medgun": "medgun",
              "consumable": "", "healing": "MedPen", "optics": "optic", "holo": "holo", "x1": "1x",
              "core": "core", "arms": "arms", "legs": "legs", "helmet": "helmet", "undersuit": "undersuit"}


def pretty_item(class_name: str | None) -> str:
    """'behr_rifle_ballistic_03_mag' -> 'Behring rifle ballistic 03 magazine'. Trailing colour/variant
    numbers ('_01_01_12') are dropped. Not a perfect in-game name, but readable."""
    if not class_name:
        return "?"
    parts = strip_entity_id(class_name).split("_")
    maker = ITEM_MAKERS.get(parts[0].lower())
    if maker is not None:
        parts = ([maker] if maker else []) + parts[1:]
    while len(parts) > 2 and parts[-1].isdigit() and parts[-2].isdigit():  # variant/colour suffix
        parts.pop()
    out = [ITEM_WORDS.get(p.lower(), p) for p in parts]
    return " ".join(p for p in out if p) or class_name


def pretty_rock(class_name: str) -> str:
    """'MineableRock_GroundVehicle_Carinite_large' -> 'Carinite (ground vehicle, large)'."""
    c = strip_entity_id(class_name).replace("MineableRock_", "")
    parts = c.split("_")
    if len(parts) >= 2:
        kind, mineral, extra = parts[0], parts[1], parts[2:]
        kind_txt = {"FPS": "hand", "GroundVehicle": "ground vehicle", "Ship": "ship",
                    "Asteroid": "asteroid"}.get(kind, kind.lower())
        bits = [kind_txt] + [e.lower() for e in extra]
        return f"{mineral} ({', '.join(bits)})"
    return c


# Disconnects that are normal (you quit / changed server), not server problems.
# DisconnectLight (5.0+): the local main-menu connection closing as you join a server.
NORMAL_DISCONNECT = re.compile(r"Player requested disconnect|ExitToMenu|Nub destroyed|DisconnectLight", re.I)
