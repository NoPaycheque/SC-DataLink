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
CARRIAGE_RE = re.compile(r"<Player (entered|exited) carriage> \[TRANSPORT\] Player ([^\[\]]+)\[(\d+)\]")
# The line right after names the car: in every log so far (901 lines) it's a station / spaceport ELEVATOR - Orison,
# Area18 and GrimHex spaceport hangars, Levski - never a tram. "NOT authoritative" = your game only mirrors it: it's
# anyone using an elevator of the same transport system (the whole spaceport), not necessarily your car.
CARRIAGE_INFO_RE = re.compile(
    r"class SCTransportCarriage entity StreamingSOC_transport_carriage_([a-z0-9]+)_([a-z]+)\w*?\[(\d+)\]\) "
    r"on manager \(([^)]*)\)")

# ---------------------------------------------------------- players near you ---
# Entity clean-up lines name the players whose character moved between zones or was removed near you (walked
# off, logged out, or their body was cleaned up after dying) - WITH their account id, which is what <Vehicle
# Destroyed> gives as a ship's owner. Elevators, NPCs and furniture show up here too and are filtered out.
OWNER_REMOVED_RE = re.compile(
    r"<CEntity::OnOwnerRemoved - ([^>]+)> .*? id = (\d+) name = (\S+) to unblock removal of parent id = (\d+) "
    r"name = (\S+)")
NOT_A_PLAYER_RE = re.compile(r"(?i)(^streamingsoc|spawnpoint|^bed|_bed|counter_|fridge|chair|seat|locker|_ht_|"
                             r"-\d{3}$|^body_|^default)")
HANDLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,59}$")


def player_name_ok(name: str) -> bool:
    return bool(HANDLE_RE.match(name)) and not is_npc(name) and not NOT_A_PLAYER_RE.search(name)


# Two animation / network warnings name characters your game is animating up close - players on foot right next
# to you, which no other line shows (verified on the user's 4.x logs: party members and strangers, never NPCs):
#   <Too many actions> Attempting to queue too many actions (11) on entity 'Someone'. Can't remove anything
#   <Actor Position Divergence> [Someone] [AI 0] diverging 75.7m (threshold 4m) for over 10.0s ...
TOO_MANY_ACTIONS_RE = re.compile(r"<Too many actions> Attempting to queue too many actions \(\d+\) on entity '([^']+)'")
DIVERGENCE_RE = re.compile(r"<Actor Position Divergence> \[([^\]]+)\] \[AI 0\]")


# A character crossing between physics grids near you (not a tagged line - the log writes it bare). Names players
# no other line shows (40 of ~180 in the user's logs), with the zone they were in:
#   CPhysicalProxy::OnPhysicsPostStep is trying to set position in the grid (null) that's different from the grid of
#   the current Zone (rs_entry_cru-leo1) the Entity is in: Someone	(manual grid transitions disabled)
# The entity is more often an elevator, shuttle, tool or NPC: those are filtered out (player_name_ok, id suffixes).
GRID_RE = re.compile(r"CPhysicalProxy::OnPhysicsPostStep is trying to set position in the grid \(([^)]*)\) that's "
                     r"different from the grid of the current Zone \(([^)]*)\) the Entity is in: (\S+)")
# A multi-tool / salvage beam used by a player whose game reported a beam without a target (salvage, repair):
#   <SetSalvageRepairAmmoCount_NoTarget> Weapon [grin_multitool_01_9718...][9718...] with user [Someone][2047...]
SALVAGE_USER_RE = re.compile(r"<SetSalvageRepairAmmoCount_NoTarget> Weapon \[([A-Za-z0-9_]+?)_\d{6,}\]\[\d+\] with user "
                             r"\[([^\]]+)\]\[(\d+)\]")
# Someone in YOUR ship started a quantum jump (the pilot or a crewmate): "..., User: Someone, Client: You, ..."
QT_CREW_RE = re.compile(r"<Trying to QT when not in Idle> .*?User: ([^,\s]+), Client: ([^,\s]+)")


# A ship's ATC (landing control) resetting as the ship loads in around you - every player ship near you, parked
# at a station or flying in (98 different ships in one evening's log; never an AI ship). The number is the same in
# every player's game, which lets the group merge reports of one ship. Station / outpost ATCs (no "Ship") are skipped.
#   <ATC_Reset_VehiclesBeingStoredCleared> ATC 'AEGS_Sabre_Raven_ShipATCDataManager_972...' [972...] clearing 0 ...
SHIP_ATC_RE = re.compile(r"<ATC_Reset_VehiclesBeingStoredCleared> ATC '([A-Za-z0-9_]+?)_ShipATCDataManager_(\d+)'")


def _ship_near(m):
    cls, sid = m.groups()
    return {"type": "ship_near", "cat": "esp", "vehicle_class": cls, "ship": pretty_ship(cls), "ship_id": sid}


def _grid(m):
    grid, zone, ent = m.groups()
    if not player_name_ok(ent) or re.search(r"_\d{6,}$", ent) or "_tool_" in ent:
        return None
    return {"type": "player_zone", "cat": "esp", "name": ent, "zone": zone, "grid": grid}


def _salvage_user(m):
    tool, name, pid = m.groups()
    if name == "UNKNOWN" or not player_name_ok(name):
        return None
    what = "a multi-tool" if "multitool" in tool.lower() else "a salvage / repair beam"
    return {"type": "player_tool", "cat": "esp", "name": name, "id": pid, "tool": what}


def _qt_crew(m):
    user, client = m.groups()
    if user == client or not player_name_ok(user):
        return None
    return {"type": "qt_crew", "cat": "esp", "name": user}


def _player_close(how):
    def handler(m):
        name = m.group(1).strip()
        return {"type": "player_close", "cat": "esp", "name": name, "how": how} if player_name_ok(name) else None
    return handler


def _owner_removed(m):
    kind, cid, cname, pid, pname = m.groups()
    out = []
    if kind == "unblock removal" or kind == "entity attachment":
        out.append((cid, cname, "child"))
    if kind == "entity attachment" or kind == "Item":
        out.append((pid, pname, "parent"))
    players = [{"id": i, "name": n} for i, n, _ in out if player_name_ok(n)]
    if not players:
        return None
    # A player's body/character being removed = they were in your area until now (left, logged out or died)
    body = kind == "entity attachment" and cname == pname
    return {"type": "player_entity", "cat": "esp", "players": players, "body": body}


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
# The confirmation. Shop terminals: "Response - shopId[..] kioskId[..] result[Success] type[Buying]".
# Kiosks / dealerships: "Shop Flow Response - playerId[..] result[Success]" - no shop id (it answers the request just
# before it; the pairing code falls back to the latest open request).
SHOP_RESP_RE = re.compile(
    r"<CEntityComponentShop\w*Provider::RmShopFlowResponse>(?:.*?shopId\[(\d+)\])?.*?result\[(\w+)\](?:\s*type\[(\w+)\])?")

# ---------------------------------------------------------------- mission ---
END_MISSION_RE = re.compile(
    r"<EndMission> Ending mission for player\. MissionId\[([^\]]+)\] Player\[([^\]]*)\] PlayerId\[(\d+)\] "
    r"CompletionType\[(\w+)\] Reason\[([^\]]*)\]")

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
    ("carriage>", CARRIAGE_RE,
     lambda m: {"type": "carriage", "cat": "esp", "action": m.group(1), "name": m.group(2).strip(), "id": m.group(3)}),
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
    ("Request>", SHOP_BUY_RE, _shop),
    ("<EndMission>", END_MISSION_RE,
     lambda m: {"type": "end_mission", "cat": "mission", "mission_id": m.group(1), "player": m.group(2),
                "player_id": m.group(3), "completion": m.group(4), "reason": m.group(5)}),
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
    ("<CEntity::OnOwnerRemoved", OWNER_REMOVED_RE, _owner_removed),
    ("<Too many actions>", TOO_MANY_ACTIONS_RE, _player_close("actions")),
    ("<Actor Position Divergence>", DIVERGENCE_RE, _player_close("desync")),
    ("CPhysicalProxy::OnPhysicsPostStep", GRID_RE, _grid),
    ("<ATC_Reset_VehiclesBeingStoredCleared>", SHIP_ATC_RE, _ship_near),
    ("<SetSalvageRepairAmmoCount_NoTarget>", SALVAGE_USER_RE, _salvage_user),
    ("<Trying to QT when not in Idle>", QT_CREW_RE, _qt_crew),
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
    ("<EquipItem>", EQUIP_RE,
     lambda m: {"type": "equip", "cat": "gear", "item": m.group(1), "port": m.group(2).split(":")[-1]}),
    ("<StoreItem>", STORE_RE,
     lambda m: {"type": "store", "cat": "gear", "player": m.group(1), "player_id": m.group(2), "item": m.group(3)}),
]
