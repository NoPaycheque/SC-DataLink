"""Single-line log rules, grouped by domain. Every pattern was matched against the
user's real 4.x Game.log backups (see tests/test_parsers.py for the sample lines).
Each handler returns an event dict (type + cat + fields) or None.

Adding a marker (docs/game-log.md lists every one we use, and what the log does NOT contain):
  1. copy a real line from Game.log into a test in tests/test_parsers.py;
  2. add a regex here and an entry (needle, regex, handler) to LINE_RULES - the needle is a cheap substring
     test before the regex runs, and the FIRST matching entry wins, so put specific needles before general ones;
  3. handle the new event type in AppState._on_<type> (state.py);
  4. if old logs should be re-read with it, bump servers.CACHE_VERSION."""
from __future__ import annotations

import re

from .common import is_npc, pretty_rock, pretty_ship, strip_entity_id

# ---------------------------------------------------------------- session ---
LOGIN_RE = re.compile(
    r"<AccountLoginCharacterStatus_Character> Character: .*?geid (\d+) .*?- name (\S+) - state STATE_CURRENT")
JOIN_PU_RE = re.compile(r"<Join PU> address\[([^\]]*)\] port\[(\d+)\] shard\[([^\]]+)\]")
NICK_RE = re.compile(r'nickname="([^"]+)" playerGEID=(\d+)')
# Back at the main menu (game start or after leaving a server). The "Connecting to <name>." dialog is
# only shown between this and the next <Join PU>, so that's when the server name is read off the screen.
GAME_MODE_RE = re.compile(r"^<[^>]+> Requesting game mode (\S+)")
# The game is closing (normal quit; a crash doesn't write it). Ends the current server visit.
SYSTEM_QUIT_RE = re.compile(r"<SystemQuit> CSystem::Quit invoked with - cause=(\d+), reason=([^,]*)")

SYSINFO_RES = [
    ("cpu", re.compile(r"Host CPU:\s*(.+)$")),
    ("cpu_threads", re.compile(r"Logical CPU Count:\s*(\d+)")),
    ("os", re.compile(r"(Windows \d+.*?)\s+\(build")),
    ("ram_mb", re.compile(r"(\d+)MB physical memory installed")),
    ("gpu", re.compile(r"D3D Adapter: Description:\s*(.+)$")),
    ("vram_mb", re.compile(r"DedicatedVidMem\s*=\s*(\d+)")),
    ("display", re.compile(r"Current display mode is\s*(.+)$")),
    ("resolution", re.compile(r"Change resolution:\s*(.+)$")),
    ("perf_index_cpu", re.compile(r"Performance Index:\s*([\d.]+)\s*\(CPU\)")),
    ("perf_index_gpu", re.compile(r"Performance Index:.*?,\s*([\d.]+)\s*\(GPU\)")),
    ("game_version", re.compile(r"FileVersion:\s*([\d.]+)")),
    ("branch", re.compile(r"^<[^>]+> Branch:\s*(.+)$")),
]

# ----------------------------------------------------------------- combat ---
VEHICLE_DESTROYED_RE = re.compile(
    r"<Vehicle Destroyed> Vehicle '([^']+)' \[(\d+)\] class '([^']+)' \(owner player \[(\d+)\], driver \[(\d+)\]\) "
    r"destroyed: reason \[(\w+)\] level \[(\d+)\] -> \[(\d+)\].*?killer '([^']*)' \[(\d+)\]")
ACTOR_DEAD_RE = re.compile(
    r"<\[ActorState\] Dead> .*?Actor '([^']+)' \[(\d+)\] ejected from zone '([^']+)' \[(\d+)\] to zone '([^']+)'")
FATAL_COLLISION_RE = re.compile(
    r"<FatalCollision> Fatal Collision occured for vehicle (\S+) \[Part: ([^,]+), .*?Zone: ([^,]+), PlayerPilot: (\d)\] "
    r"after hitting entity: (\S+)")
MEDBED_RE = re.compile(
    r"<MED BED HEAL> Actor: (\S+) .*?med bed name: ([^,]+), vehicle name: ([^,]+), head: (\w+) torso: (\w+) "
    r"leftArm: (\w+) rightArm: (\w+) leftLeg: (\w+) rightLeg: (\w+)")
# The game's older on-foot kill line (not written by the 4.x builds we have seen; kept for older/future logs).
ACTOR_DEATH_RE = re.compile(
    r"<Actor Death> CActor::Kill: '([^']+)' \[(\d+)\] in zone '([^']+)' killed by '([^']+)' \[(\d+)\] using '([^']+)' "
    r"\[Class ([^\]]+)\] with damage type '([^']+)'", re.I)

# ------------------------------------------------- not used on purpose (Terms of Service) ---
# Until 0.19.3 the app also read lines that name OTHER players and ships the game doesn't show you: elevator
# riders, entity clean-up, animation / desync warnings, zone crossings, multi-tool users, crewmate QT errors and
# ship ATC resets. That works like a wallhack (an unfair advantage, and collecting information from the game), which
# the EULA forbids - so 0.19.4 removed them. Don't add them back. See docs/game-log.md "Not used on purpose".


# ------------------------------------------------------------ your ships ---
# Leaving the pilot seat (the only "you were flying X" line 4.x writes).
VEHICLE_RELEASE_RE = re.compile(
    r"<Vehicle Control Flow> CVehicleMovementBase::ClearDriver: Local client node \[(\d+)\] releasing control "
    r"token for '([A-Za-z0-9_]+?)_(\d{9,})' \[(\d+)\]")
# Ship retrieved at an ASOP terminal (only the entity id; the class shows up in later lines with that id).
SHIP_SPAWN_RE = re.compile(r"SetVehicleSpawningInformations - VehicleEntityId: \[(\d+)\]")
# A Fleet Manager (ASOP) terminal loaded your ship list: once each time one is opened (or its list refreshed).
# Claims and their fees are NOT logged - this only tells the wallet reader (wallet.py) when to look at the screen.
ASOP_OPEN_RE = re.compile(r"<OnRequestFetchVehicles> Fetching player vehicle list")
# Client-side quantum travel of the ship you are in.
QT_RE = re.compile(r"<(Player Selected Quantum Target|Quantum Drive Arrived)[^>]*> .*?\| (?:NOT )?AUTH \| "
                   r"([A-Za-z0-9_]+?)_(\d{9,})\[\d+\]\|")
QT_DEST_RE = re.compile(r"selected point (\S+) as their destination")   # e.g. LOC_RR_S2_L1 (= CRU-L1)

# ------------------------------------------------------------- your gear ---
ATTACH_RE = re.compile(r"<AttachmentReceived> Player\[([^\]]+)\] Attachment\[[^,]*, ([^,\]]+), (\d+)\] "
                       r"Status\[(\w+)\] Port\[([^\]]+)\]")
EQUIP_RE = re.compile(r"<EquipItem> Request\[\d+\] equip from .*?Class\[([^\]]+)\].*?Port\[([^\]]+)\]")
STORE_RE = re.compile(r"<StoreItem> Request\[\d+\] store '[^']*' \[\d+\] by '([^']+)' \[(\d+)\].*?Class\[([^\]]+)\]")

# ---------------------------------------------------------------- economy ---
# Two shop flows: ShopUIProvider::SendShopBuyRequest (shop terminals) and ShoppingProvider::SendStandardItemBuyRequest
# (kiosks, e.g. cargo offices). client_price is the total for the quantity.
SHOP_BUY_RE = re.compile(
    r"<CEntityComponentShop(?:UI|ping)Provider::Send\w*?(Buy|Sell)Request> .*?shopId\[(\d+)\] shopName\[([^\]]*)\].*?"
    r"client_price\[([\d.]+)\].*?itemName\[([^\]]*)\] quantity\[(\d+)\]")
# Cargo counters. What you asked for; the game doesn't log the answer (trades.py). 100 cSCU is 1 SCU. A sale without the
# unit counts SCU. Line shape: published by the Quantum Wake and sc-telemetry projects, not seen in our own logs yet.
CARGO_RE = re.compile(r"<CEntityComponentCommodityUIProvider::SendCommodity(Buy|Sell)Request> .*?shopName\[([^\]]*)\].*?(?:price|amount)\[([\d.]+)\]"
                      r".*?resourceGUID\[([0-9a-fA-F-]{36})\].*?quantity\[([\d.]+)( cSCU)?")
# The confirmation. Shop terminals: "Response - shopId[..] kioskId[..] result[Success] type[Buying]".
# Kiosks / dealerships: "Shop Flow Response - playerId[..] result[Success]" - no shop id (it answers the request just
# before it; the pairing code falls back to the latest open request).
SHOP_RESP_RE = re.compile(
    r"<CEntityComponentShop\w*Provider::RmShopFlowResponse>(?:.*?shopId\[(\d+)\])?.*?result\[(\w+)\](?:\s*type\[(\w+)\])?")

# ---------------------------------------------------------------- mission ---
END_MISSION_RE = re.compile(
    r"<EndMission> Ending mission for player\. MissionId\[([^\]]+)\] Player\[([^\]]*)\] PlayerId\[(\d+)\] "
    r"CompletionType\[(\w+)\] Reason\[([^\]]*)\]")

# Your contract's own id, the same each time it's taken (standing.py: who it pays reputation with). The line also has
# coordinates: not read.
CONTRACT_DEF_RE = re.compile(r"CreateMarker> Creating objective marker: missionId \[([^\]]+)\], generator name \[[^\]]*\], "
                             r"contract \[(.+?)\], contractDefinitionId\[([0-9a-f-]{36})\]")

# Written in a burst for a dead body near you: first the body ('body_01_noMagicPocket_<id>'), then the gear on it.
# It is written for OTHER players' bodies too (dozens per evening in busy areas) - it's only YOUR death when the
# body id is your own body's id (from <AttachmentReceived> Player[you] ... Port[Body_ItemPort]). Verified on the
# user's logs, 2026-12-12.
CORPSE_ITEM_RE = re.compile(r"PopulateItemPortForItemRecoveryEntitlement\]> Item '([^']*?) - Class\(([^)]*)\)")

# ----------------------------------------------------------------- server ---
ERROR_POPUP_RE = re.compile(r"<Error Popup Opened> errorCode=(\d+)")
DISCONNECT_RE = re.compile(
    r"<Channel (?:Process )?Disconnect(?:ed|ion)> cause=(\d+) reason=\"([^\"]*)\".*?isRemote=(\d)")
SHARD_UPDATE_RE = re.compile(r"<Update Shard Id> New Shard Id: (\S+?)\.? Old Shard Id")
CRASH_RE = re.compile(r"Exception (EXCEPTION_\w+)\(")

# ----------------------------------------------------------------- mining ---
ROCK_RE = re.compile(r"Class\((MineableRock_[^)]+)\)")
ROCK_ID_RE = re.compile(r"'MineableRock_\S+?_(\d{9,}) ")


def _vehicle_destroyed(m):
    return {"type": "vehicle_destroyed", "cat": "combat",
            "vehicle": m.group(1), "vehicle_id": m.group(2), "vehicle_class": m.group(3),
            "ship": pretty_ship(m.group(3)), "owner_id": m.group(4), "driver_id": m.group(5),
            "reason": m.group(6), "from_level": int(m.group(7)), "to_level": int(m.group(8)),
            "killer": m.group(9), "killer_id": m.group(10)}


def _actor_dead(m):
    return {"type": "actor_dead", "cat": "combat", "actor": m.group(1), "actor_id": m.group(2),
            "from_zone": m.group(3), "from_zone_id": m.group(4), "to_zone": m.group(5),
            "ship": pretty_ship(m.group(3))}


def _fatal_collision(m):
    return {"type": "fatal_collision", "cat": "combat", "vehicle": m.group(1),
            "vehicle_id": (re.search(r"_(\d{9,})$", m.group(1)) or [None, None])[1],
            "ship": pretty_ship(m.group(1)), "part": m.group(2), "zone": m.group(3),
            "player_pilot": m.group(4) == "1", "hit": strip_entity_id(m.group(5))}


def _medbed(m):
    names = ["head", "torso", "left arm", "right arm", "left leg", "right leg"]
    healed = [n for n, v in zip(names, m.groups()[3:9]) if v.lower() == "true"]
    return {"type": "medbed", "cat": "combat", "actor": m.group(1), "bed": m.group(2),
            "vehicle": pretty_ship(m.group(3)) if m.group(3) != "none" else None, "healed": healed}


def _actor_death(m):
    return {"type": "actor_death", "cat": "combat", "victim": m.group(1), "victim_id": m.group(2),
            "zone": m.group(3), "killer": m.group(4), "killer_id": m.group(5), "weapon": m.group(6),
            "weapon_class": m.group(7), "damage_type": m.group(8)}


def _shop(m):
    return {"type": "shop_request", "cat": "economy", "kind": m.group(1).lower(), "shop_id": m.group(2),
            "shop": m.group(3).replace("SCShop_", "").replace("_", " "), "price": float(m.group(4)),
            "item": m.group(5), "quantity": int(m.group(6))}


def _rock(m):
    idm = ROCK_ID_RE.search(m.string)
    return {"type": "rock_nearby", "cat": "mining", "rock_class": m.group(1),
            "rock": pretty_rock(m.group(1)), "entity_id": idm.group(1) if idm else None}


# Your own storage (items.py): which one you opened, its id, and each move with the item and how many.
INV_PLACE_RE = re.compile(r"<RequestLocationInventory> Player\[[^\]]+\] requested inventory for Location\[([^\]]+)\]")
INV_ID_RE = re.compile(r"<RequestOrCreatePersonalInventoryData> .*?inventoryID\[\d+:Location:(\d+)\]")
INV_QUERY_RE = re.compile(r"<Query Inventory> Request\[\d+\] Inventory\[\d+:Location:(\d+)\]")      # 5.0 has this one instead
INV_HERE_RE = re.compile(r"<Update Inventory Location> .*? Location \[\d+\] -> \[(\d+)\]")             # the storage where you are
INV_MOVE_RE = re.compile(
    r"<Inventory Mgmt Request Queued> Queued Request\[\d+\] Type\[(Store|Move|Interaction|Stack|Drop)\] for '[^']+' \[\d+\] "
    r"Source Inventory\[([^\]]*)\] Target Inventory\[([^\]]*)\]\. Source\[([^\]]*)\] amount\[(\d+)\].*?\. Item\[([^\]]*)\]")


def _inv_move(m):
    kind, src, dst, moved, n, stored = m.groups()
    src, dst = (s.rsplit(":", 1)[-1] if ":Location:" in s else None for s in (src, dst))
    item = re.sub(r"_\d{9,}$", "", stored) if kind == "Store" else moved
    if src == dst or item in ("NULL", "NONE", ""):
        return None                      # moved inside one storage, or between your pockets
    return {"type": "inv_move", "cat": "gear", "src": src, "dst": dst, "item": item, "n": int(n) or 1,
            "worn": kind == "Store"}       # put away from your body or hands, not out of a pocket


# (quick substring prefilter, regex, handler(match))
LINE_RULES = [
    ("<Vehicle Destroyed>", VEHICLE_DESTROYED_RE, _vehicle_destroyed),
    ("<[ActorState] Dead>", ACTOR_DEAD_RE, _actor_dead),
    ("<FatalCollision>", FATAL_COLLISION_RE, _fatal_collision),
    ("<MED BED HEAL>", MEDBED_RE, _medbed),
    ("<Actor Death>", ACTOR_DEATH_RE, _actor_death),
    ("ItemRecoveryEntitlement]>", CORPSE_ITEM_RE,
     lambda m: {"type": "corpse_item", "cat": "combat", "item": m.group(2),
                "entity_id": (re.search(r"_(\d{9,})$", m.group(1)) or [None, None])[1],
                "body": m.group(2).startswith("body_")}),
    ("<AccountLoginCharacterStatus_Character>", LOGIN_RE,
     lambda m: {"type": "login", "cat": "session", "geid": m.group(1), "name": m.group(2)}),
    ("<SystemQuit>", SYSTEM_QUIT_RE,
     lambda m: {"type": "game_quit", "cat": "session", "reason": m.group(2).strip()}),
    ("<Join PU>", JOIN_PU_RE,
     lambda m: {"type": "join_pu", "cat": "server", "address": m.group(1), "shard": m.group(3)}),
    ("Requesting game mode", GAME_MODE_RE,
     lambda m: {"type": "game_mode", "cat": "session", "mode": m.group(1),
                "frontend": m.group(1).lower().startswith("frontend")}),
    ("ShopFlowResponse", SHOP_RESP_RE,
     lambda m: {"type": "shop_response", "cat": "economy", "shop_id": m.group(1), "result": m.group(2), "kind": m.group(3)}),
    ("<CEntityComponentCommodityUIProvider::SendCommodity", CARGO_RE,
     lambda m: {"type": "cargo_request", "cat": "economy", "kind": m.group(1).lower(), "shop": m.group(2), "price": float(m.group(3)),
                "guid": m.group(4).lower(), "scu": round(float(m.group(5)) / (100 if m.group(6) else 1), 2)}),
    ("Request>", SHOP_BUY_RE, _shop),
    ("<EndMission>", END_MISSION_RE,
     lambda m: {"type": "end_mission", "cat": "mission", "mission_id": m.group(1), "player": m.group(2),
                "player_id": m.group(3), "completion": m.group(4), "reason": m.group(5)}),
    ("<CLocalMissionPhaseMarker::CreateMarker>", CONTRACT_DEF_RE,
     lambda m: {"type": "contract_def", "cat": "mission", "mission_id": m.group(1), "code": m.group(2), "def": m.group(3)}),
    ("<Error Popup Opened>", ERROR_POPUP_RE,
     lambda m: {"type": "error_popup", "cat": "server", "code": m.group(1)}),
    ("<Channel ", DISCONNECT_RE,
     lambda m: {"type": "disconnect", "cat": "server", "cause": m.group(1), "reason": m.group(2),
                "remote": m.group(3) == "1"}),
    ("<Update Shard Id>", SHARD_UPDATE_RE,
     lambda m: {"type": "shard_update", "cat": "session", "shard": m.group(1)}),
    ("Exception EXCEPTION_", CRASH_RE,
     lambda m: {"type": "client_crash", "cat": "server", "detail": m.group(1)}),
    ("MineableRock_", ROCK_RE, _rock),
    ("<Vehicle Control Flow>", VEHICLE_RELEASE_RE,
     lambda m: {"type": "vehicle_release", "cat": "ship", "geid": m.group(1), "vehicle_class": m.group(2),
                "vehicle_id": m.group(4), "ship": pretty_ship(m.group(2))}),
    ("<OnRequestFetchVehicles>", ASOP_OPEN_RE, lambda m: {"type": "asop_open", "cat": "economy"}),
    ("SetVehicleSpawningInformations", SHIP_SPAWN_RE,
     lambda m: {"type": "ship_spawn", "cat": "ship", "vehicle_id": m.group(1)}),
    ("Quantum", QT_RE,
     lambda m: {"type": "qt", "cat": "ship", "stage": "select" if m.group(1).startswith("Player") else "arrive",
                "vehicle_class": m.group(2), "vehicle_id": m.group(3), "ship": pretty_ship(m.group(2)),
                "dest": (QT_DEST_RE.search(m.string) or [None, None])[1]}),
    ("<AttachmentReceived>", ATTACH_RE,
     lambda m: {"type": "attach", "cat": "gear", "player": m.group(1), "item": m.group(2).strip(),
                "entity_id": m.group(3), "status": m.group(4), "port": m.group(5)}),
    ("<RequestLocationInventory>", INV_PLACE_RE, lambda m: {"type": "inv_place", "cat": "gear", "place": m.group(1)}),
    ("<RequestOrCreatePersonalInventoryData>", INV_ID_RE, lambda m: {"type": "inv_id", "cat": "gear", "id": m.group(1)}),
    ("<Query Inventory>", INV_QUERY_RE, lambda m: {"type": "inv_id", "cat": "gear", "id": m.group(1)}),
    ("<Update Inventory Location>", INV_HERE_RE, lambda m: {"type": "inv_here", "cat": "gear", "id": m.group(1)}),
    ("<Inventory Mgmt Request Queued>", INV_MOVE_RE, _inv_move),
    ("<EquipItem>", EQUIP_RE,
     lambda m: {"type": "equip", "cat": "gear", "item": m.group(1), "port": m.group(2).split(":")[-1]}),
    ("<StoreItem>", STORE_RE,
     lambda m: {"type": "store", "cat": "gear", "player": m.group(1), "player_id": m.group(2), "item": m.group(3)}),
]
