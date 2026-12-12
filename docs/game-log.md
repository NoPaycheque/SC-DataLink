# What `Game.log` contains (and doesn't)

Everything here was checked against real Star Citizen 4.x LIVE logs from May to Dec 2026 (build 4.10). CIG changes log lines between patches, so **when something stops working after a patch, check here first, then grep a fresh `Game.log`.**

- **Locations:**
  - live log: `<install>\StarCitizen\LIVE\Game.log`
  - older sessions: `<install>\StarCitizen\LIVE\LogBackups\*.log`
- **Line shape:** `<2026-12-11T23:30:37.013Z> [Notice] <Tag> ...`. Timestamps are UTC.
- **Where rules live:** `app/parsers/rules.py` (single lines) and `app/parsers/notifications.py` (HUD notifications).
- **Tests:** each rule has a test in `tests/test_parsers.py` that uses a real line.

## Not in the log at all
Don't build features that assume these exist; we have looked:
- **On-foot kills.** No `<Actor Death>` lines since at least May 2026, so kill parsing based on that line no longer works. The legacy rule is kept, in case it comes back or for old logs.
- **Damage, hits, targeting, missile locks.** The **killer's ship** is never logged.
- **Who killed you on foot.** The death screen is captured with OCR instead (`ScreenWatcher`).
- **Sitting down in a pilot seat.** Only leaving the seat is logged.
- **Server pretty names** such as `helpful_restriction`. They're only in the main-menu "Connecting to <name>." dialog, read with OCR (`ServerNameReader`).
- **Player count per server.** "Activity" means the players and kills the log mentions.
- **Hull and shield health, weapons used, contract payout amounts, scanner signature values.**

## Session
| Marker | Meaning | Rule |
|---|---|---|
| `<AccountLoginCharacterStatus_Character> ... geid <id> ... name <Handle> - state STATE_CURRENT` | Who you are (handle and account id) | `login` |
| `Requesting game mode Frontend_Main/SC_Frontend` | You're at the main menu | `game_mode` (`frontend=True`) |
| `<Join PU> address[..] port[..] shard[pub_use1b_11890775_160] ...` | Joined a server. Shard = `pub_<region+zone>_<build>_<server no.>` | `join_pu` |
| `<Update Shard Id> New Shard Id: X. Old Shard Id` | Server transfer | `shard_update` |
| `<Error Popup Opened> errorCode=N`, `<Channel Disconnected>` / `<Channel Process Disconnection> cause=N reason="..."` | Server errors and disconnects. Normal quits are filtered out with `NORMAL_DISCONNECT` | servers.py |
| `Exception EXCEPTION_xxx(` | Game crash | `crash` |
| `CPU (WholeFrame) : 64.6 FPS` and the `=== Level Profile Statistics ===` block | Per-level FPS summary, written when a level unloads | parsers/__init__.py |
| Header lines (CPU, GPU, RAM, Performance Index...) | System info | `SYSINFO_RES` |

## Ship destruction (kills)
```
<Vehicle Destroyed> Vehicle 'ANVL_Hornet_F7A_Mk2_Exec_Military_980505442289' [980505442289] class 'ANVL_Hornet_F7A_Mk2_Exec_Military'
  (owner player [203240362114], driver [0]) destroyed: reason [SelfDestruct] level [0] -> [2] flags [2022] killer 'Wingman_Orrin' [204821709028] ...
```
- **Level:** `level [0] -> [1]` means disabled (soft death); `-> [2]` means destroyed.
- **Reasons:** `Combat`, `Collision`, `SelfDestruct`, `ShipItemCritical`, `GameRules`, `Ejection`.
- **Player kills are often logged as `SelfDestruct`, with flags `2022`, credited to the attacker.** This happens when a player finishes a ship off, and it is **more common than `[Combat]`**.

  `common.is_kill()` treats a destruction as a kill when either:
  - the reason is `Combat`, or
  - the reason is `SelfDestruct` or `ShipItemCritical`, the killer is a real player, and the killer isn't the owner.
- **The killer can be an object** (the ship itself, a turret) rather than a player. `common.entity_killer()` detects this.
- **The owner appears only as an account id.** It is resolved to a name from other lines: kills, trams, login, `OnOwnerRemoved`. About half resolve.

## Your death, downs and injuries
- **`<[ActorState] Dead> ... Actor '<you>' [id] ejected from zone '<ship>' ...`**: you died together with a ship.
- **`<FatalCollision> Fatal Collision occured for vehicle <ship> ... after hitting entity: X`**: you crashed.
- **Notification `Standby, Local Emergency Services Are En Route`**: you're downed. **It also fires in the same second as a ship death.** Don't report that as a second "downed": `_on_downed` skips it if you died within 5 s.
- **`<MED BED HEAL> Actor: <you> ...`**: healed, including which limbs.
- **The corpse burst: `<Adding non kept item [CSCActorCorpseUtils::PopulateItemPortForItemRecoveryEntitlement]> Item '<class>_<id> - Class(<class>) ...'`**
  - The game writes it for **any body near you**, not only yours.
  - **It is your death only when its `body_01_noMagicPocket_<id>` matches your body id.**
  - Your body id comes from `<AttachmentReceived> Player[you] Attachment[body_01_noMagicPocket_<id>, ...] Port[Body_ItemPort]` at spawn. It's tracked in `AppState._my_bodies`.

## Players near you (ESP sources)
| Marker | Tag |
|---|---|
| `<Player entered carriage> [TRANSPORT] Player Name[id] ...` | same tram or train. Also teaches us that player's id |
| `<CEntity::OnOwnerRemoved - (unblock removal\|entity attachment\|Item)> ... id = N name = X to unblock removal of parent id = M name = Y` | a player's entity moved or removed nearby: a passer-by. Also gives the account id, which names ship owners. **Filter out** `StreamingSOC_*`, `PU_*`, beds and furniture, `*-000` and `body_*` names (`rules.NOT_A_PLAYER_RE`, `player_name_ok`). Child name equal to parent name means that player's body was removed |
| Notifications: `New Member Joined` / `X has joined the party.`, `Friend Added`, `X has sent you: N aUEC`, `Quantum Travel Calibration Started By X` | friendly |
| `You have joined channel '<Ship> : <owner>'` | boarding someone's ship (friendly). Boarding **your own** ship marks it as "flying now" |
| `<Vehicle Destroyed>` killer and owner | hostile when they killed you or a friend, or you or a friend killed them in a fight |

RSI handles have no spaces, so a "name" with whitespace is a ship or object (e.g. "MISC Hull C") and is rejected in `AppState._sight`.

## Ships
- **`<Vehicle Control Flow> CVehicleMovementBase::ClearDriver: Local client node [<your geid>] releasing control token for 'ESPR_Talon_978989663832' [978989663832]`**: you **left** the pilot seat of that ship. This is the most reliable "you flew this" marker.
- **`SetVehicleSpawningInformations - VehicleEntityId: [id]`**: a ship was retrieved at a terminal. The class isn't on this line.
- **`<Player Selected Quantum Target - Local> ... | NOT AUTH | ESPR_Talon_978989663832[978989663832]|...`** and **`<Quantum Drive Arrived ...>`**: quantum travel in that ship. This means you are in it.
- **Sitting down isn't logged.** "Flying now" is therefore a best guess, set by any of:
  - a QT jump;
  - boarding your own ship's channel;
  - otherwise, the "last piloted" ship.

  Leaving any seat clears it. Kills are credited to the ship you were in, within 20 minutes after leaving the seat (`KILL_AFTER_RELEASE_S`).

## Gear and money
| Marker | Use |
|---|---|
| `<AttachmentReceived> Player[X] Attachment[full_id, class, id] Status[..] Port[..]` | full loadout at spawn |
| `<EquipItem> ... Class[..] ... Port[..]`, `<StoreItem> ... Class[..]` | loadout changes |
| Shop terminals: `<CEntityComponentShopUIProvider::SendShopBuyRequest> ... shopId[S] ... client_price[P] ... itemName[<class>] quantity[Q]`, confirmed by `<...ShopUIProvider::RmShopFlowResponse> Response - shopId[S] ... result[Success] type[Buying]` | purchases (and sales: `Sell`). `client_price` is the **total**, so `P / Q` is the unit price (`PriceBook`) |
| Kiosks and dealerships (cargo offices, ship dealers): `<CEntityComponentShoppingProvider::SendStandardItemBuyRequest> ...` (same fields), confirmed by `<...ShoppingProvider::RmShopFlowResponse> Shop Flow Response - playerId[..] result[Success]`, **with no shop id**. The confirmation answers the request just before it (`common.take_shop_request`). Before 0.15.1 these were missed, including every ship purchase | purchases |
| **Not logged:** ship claim / insurance / expedite fees, fines, refuel and repair costs, wallet balance. The only claim line seen is `<Claim Failed>` (ASOP errors) | |
| Notifications `Contract Accepted:`, `Contract Complete: <name> <EM4>[100 Rep] [BP]*</EM4>`, `New Objective:`, `Objective Complete:` | contracts and reputation. The payout isn't logged; the user can type it in |
| `<EndMission> ... CompletionType[Fail]` | failed contract |
| Notification `Received Blueprint: <name>: ` | blueprints, linked to the last contract |
| `Entered <X> Jurisdiction`, `Entering/Leaving Armistice Zone`, `Entered Monitored Space` | location context |
| `Entity : 'MineableRock_<kind>_<Rock>_<size>_<id> - Class(...)'` | rocks streamed in near you (Mining tab) |

## Notifications span lines
`<SHUDEvent_OnNotification> Added notification "...text..." [N] to queue` can carry newlines inside the quotes. `LineParser` collects lines until the closing `" [N] to queue` and only then calls `parse_notification`.
