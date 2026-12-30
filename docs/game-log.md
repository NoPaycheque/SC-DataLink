# What `Game.log` contains (and doesn't)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Everything here was checked against real Star Citizen 4.x LIVE logs from May to Dec 2026 (build 4.10). CIG changes log lines between patches, so **when something stops working after a patch, check here first, then grep a fresh `Game.log`.**

**Star Citizen 5.0** (LIVE 2026-12-18): every rule below was re-checked by replaying a real 5.0 PTU session
(build 13416434, 2026-12-12) through the parser and state. Kills, your death, corpse lines, shops, kiosks, joins,
shards, disconnects, notifications (party, friends, jurisdiction, armistice, contracts), QT arrival and the level
summaries all still match. What changed: the login line (see Session), `DisconnectLight` (see Session), and the
upscaler line, which 5.0 no longer writes (see the PC advisor below). Not seen in that session, so **still unchecked
on 5.0**: leaving the pilot seat (`<Vehicle Control Flow>`), `<Player Selected Quantum Target - Local>` (the session
was spent crewing someone else's ship), `SetVehicleSpawningInformations`, `<EndMission>`, `<MED BED HEAL>` and
`<FatalCollision>`. Check those first on a LIVE 5.0 log.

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
- **Server pretty names** such as `helpful_restriction` (two words, sometimes three: `big_red_balloon`). They're only in the main-menu "Connecting to <name>." dialog, read with OCR (`ServerNameReader`).
- **Player count per server.** "Activity" means the players and kills the log mentions.
- **Hull and shield health, weapons used, contract payout amounts, scanner signature values.**

## Session
| Marker | Meaning | Rule |
|---|---|---|
| `<AccountLoginCharacterStatus_Character> ... geid <id> ... name <Handle> - state STATE_CURRENT` | Who you are (handle and account id) | `login` |
| `Requesting game mode Frontend_Main/SC_Frontend` | You're at the main menu. **Ends the current server visit** (since 0.16.0) | `game_mode` (`frontend=True`) |
| `<SystemQuit> CSystem::Quit invoked with - cause=30016, reason=Quit via console command, ...` | The game is closing (a normal quit; in 111 of 120 old logs, and a crash doesn't write it). Ends the visit too. A crash is covered by the process monitor: no `StarCitizen.exe` = no current server | `game_quit` |
| `<Join PU> address[..] port[..] shard[pub_use1b_11890775_160] ...` | Joined a server. Shard = `<env>_<region+zone>_<build>_<server no.>`; env is `pub` on LIVE and `ptu` on the PTU (`ptu_use1b_13416434_010`, 5.0) | `join_pu` |
| `<Channel Disconnected> cause=30076 reason="DisconnectLight" ... isRemote=0 ... gamerules="SC_Frontend" ... remoteAddr=<local>` | **5.0+**: the local main-menu connection closing as you join a server. Normal, not a server error (`NORMAL_DISCONNECT`) | `disconnect` |
| `<AccountLoginCharacterStatus_Character> ... - state STATE_UNSPECIFIED` | **5.0+**: the login line no longer says `STATE_CURRENT`, so it isn't read. The character comes from the connection line (`nickname="X" playerGEID=N`), which always wins | (not read) |
| `<Update Shard Id> New Shard Id: X. Old Shard Id` | Server transfer | `shard_update` |
| `<Error Popup Opened> errorCode=N`, `<Channel Disconnected>` / `<Channel Process Disconnection> cause=N reason="..."` | Server errors and disconnects. Normal quits are filtered out with `NORMAL_DISCONNECT` | servers.py |
| `Exception EXCEPTION_xxx(` | Game crash | `crash` |
| `CPU (WholeFrame) : 64.6 FPS` and the `=== Level Profile Statistics ===` block | Per-level FPS summary, written when a level unloads | parsers/__init__.py |
| Header lines (CPU, GPU, RAM, Performance Index...) | System info | `SYSINFO_RES` |
| `Reallocating render resources with scale factor 0.67 (2560x1440)` and (**4.x only**) `FSR initialized successfully` | Render scale and upscaler for the PC advisor (gameperf.py). **5.0 no longer writes the upscaler line**, so the advisor says "upscaling at 67%" without naming FSR / DLSS | gameperf.py |

## Contracts in 5.0
| Marker | Meaning |
|---|---|
| `<EndMission> ... MissionId[..] ... CompletionType[Complete/Fail/Abandon]` | How a contract ended. 5.0 writes **no `Contract Complete:` notice**, only the title alone, so `LineParser._contract_ends` makes the `contract` event from this line. It waits 5 s for either notice, so 4.x logs still count once |
| `<CLocalMissionPhaseMarker::CreateMarker> ... contract [code], contractDefinitionId[uuid]` | Which contract it is, by the game's own id. The line also has coordinates: not read |
| `<CEntityComponentCommodityUIProvider::SendCommodityBuyRequest / SellRequest> ... price / amount[..] ... resourceGUID[..] ... quantity[4600 cSCU / 46]` | What you asked a cargo counter for, never its answer. From other projects' examples, not in our logs yet |
| `Standby, Local Emergency Services...` | Shown twice for one downing, about two minutes apart: counted once |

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
- **The owner appears only as an account id.** It is resolved to a name only from lines that name that id openly: another ship kill where they were the killer, or the login line. Since 0.19.4 the elevator and entity clean-up lines are not used, so many of your kills stay "a player's ship" without a name.

## Your death, downs and injuries
- **`<[ActorState] Dead> ... Actor '<you>' [id] ejected from zone '<ship>' ...`**: you died together with a ship.
- **`<FatalCollision> Fatal Collision occured for vehicle <ship> ... after hitting entity: X`**: you crashed.
- **Notification `Standby, Local Emergency Services Are En Route`**: you're downed. **It also fires in the same second as a ship death.** Don't report that as a second "downed": `_on_downed` skips it if you died within 5 s.
- **`<MED BED HEAL> Actor: <you> ...`**: healed, including which limbs.
- **The corpse burst: `<Adding non kept item [CSCActorCorpseUtils::PopulateItemPortForItemRecoveryEntitlement]> Item '<class>_<id> - Class(<class>) ...'`**
  - The game writes it for **any body near you**, not only yours.
  - **It is written when the player respawns** (about 2 s before your new loadout's `AttachmentReceived` lines), not at the moment of death. Nothing is logged when you die on foot, so on-foot death clips are saved at once (`Clips.auto("foot_death")`).
  - **It is your death only when its `body_01_noMagicPocket_<id>` matches your body id.**
  - Your body id comes from `<AttachmentReceived> Player[you] Attachment[body_01_noMagicPocket_<id>, ...] Port[Body_ItemPort]` at spawn. It's tracked in `AppState._my_bodies`.

## Players the game shows you (sighting sources)
| Marker | Tag |
|---|---|
| Notifications: `New Member Joined` / `X has joined the party.`, `Friend Added`, `X has sent you: N aUEC`, `Quantum Travel Calibration Started By X` | friendly |
| Notifications `Party` / `X connected.` and `X disconnected.` | a party member logged in or out (friendly, `party_presence`) |
| Notification `X` / `Party Invite Received: Accept Invitation?` | party invite (friendly) |
| `You have joined channel '<Ship> : <owner>'` | boarding someone's ship (friendly). Boarding **your own** ship marks it as "flying now" |
| `<Vehicle Destroyed>` killer and owner | **only fights you were in** (`common.about_me`): your ship destroyed (the killer is hostile), or you destroying a ship. Since 0.19.5 every other destruction and `[ActorState] Dead` line is dropped before anything sees it - except a private buffer that explains your own death aboard someone's ship. (A group member saying \"X destroyed my ship\" also marks X hostile.) |

RSI handles have no spaces, so a "name" with whitespace is a ship or object (e.g. "MISC Hull C") and is rejected in `AppState._sight`.

## Ships
- **`<Vehicle Control Flow> CVehicleMovementBase::ClearDriver: Local client node [<your geid>] releasing control token for 'ESPR_Talon_978989663832' [978989663832]`**: you **left** the pilot seat of that ship. This is the most reliable "you flew this" marker.
- **`SetVehicleSpawningInformations - VehicleEntityId: [id]`**: a ship was retrieved at a terminal. The class isn't on this line.
- **`<Player Selected Quantum Target - Local> ... | NOT AUTH | ESPR_Talon_978989663832[978989663832]|...`** and **`<Quantum Drive Arrived ...>`**: quantum travel in that ship. This means you are in it. The select line also names the destination: `Player has selected point LOC_RR_S2_L1 as their destination` (`QT_DEST_RE`). Where you arrive is the Mining tab's location (`LOC_RR_S2_L1` = CRU-L1). **Mining itself (pings, scans, fracturing, ore) is not logged at all.**
- **Sitting down isn't logged.** "Flying now" is therefore a best guess, set by any of:
  - a QT jump;
  - boarding your own ship's channel;
  - otherwise, the "last piloted" ship.

  Leaving any seat clears it. Kills are credited to the ship you were in, within 20 minutes after leaving the seat (`KILL_AFTER_RELEASE_S`).

## Gear and money
| Marker | Use |
|---|---|
| `<AttachmentReceived> Player[X] Attachment[full_id, class, id] Status[..] Port[..]` | full loadout at spawn (that burst starts with `Port[Body_ItemPort]`), then one more for each piece put on, drawn or holstered. `Status[local]` is the game's guess, `persistent` is confirmed |
| `<EquipItem> ... Class[..] ... Port[..]`, `<StoreItem> ... Class[..]` | loadout changes |
| Shop terminals: `<CEntityComponentShopUIProvider::SendShopBuyRequest> ... shopId[S] ... client_price[P] ... itemName[<class>] quantity[Q]`, confirmed by `<...ShopUIProvider::RmShopFlowResponse> Response - shopId[S] ... result[Success] type[Buying]` | purchases (and sales: `Sell`). `client_price` is the **total**, so `P / Q` is the unit price (`PriceBook`) |
| Kiosks and dealerships (cargo offices, ship dealers): `<CEntityComponentShoppingProvider::SendStandardItemBuyRequest> ...` (same fields), confirmed by `<...ShoppingProvider::RmShopFlowResponse> Shop Flow Response - playerId[..] result[Success]`, **with no shop id**. The confirmation answers the request just before it (`common.take_shop_request`). Before 0.15.1 these were missed, including every ship purchase | purchases |
| `<OnRequestFetchVehicles> Fetching player vehicle list [Team_GameServices][ASOP]...` | a Fleet Manager (ASOP) terminal loaded your ship list: once per terminal open (and on refresh). Seen in logs since July 2026 (52 of 121 then), unchanged in 5.0. Only tells `WalletReader` (wallet.py) to read the terminal's screen for 2 minutes; the other `OnRequestFetchVehicles` lines (`Querying ...`) are ignored, as are the lines 5.0 adds after it (`<Vehicle info request sent>`, `<VehicleListQuery Future Resolved>`, `<CInsuranceComponent::ResolveInsurancePromise>`: the list loading, not a claim) |
| **Not logged:** ship claim / insurance / expedite fees, fines, repair / restock / refuel costs, mission payouts, wallet balance. A successful claim leaves **no** line (checked on a real claim on 2026-12-12: only the terminal-open line above, then `SetVehicleSpawningInformations` when the ship is retrieved). The only claim line seen is `<Claim Failed>` (ASOP errors). These now come from the screen instead: see "Read off the screen" below | |
| Notifications `Contract Accepted:`, `Contract Complete: <name> <EM4>[100 Rep] [BP]*</EM4>`, `New Objective:`, `Objective Complete:` | contracts and reputation. The payout isn't logged; the user can type it in |
| `<EndMission> ... CompletionType[Fail]` | failed contract |
| Notification `Received Blueprint: <name>: ` | blueprints, linked to the last contract |
| `Entered <X> Jurisdiction`, `Entering/Leaving Armistice Zone`, `Entered Monitored Space` | location context |
| Notification `You sent X:` / `250,000 aUEC` | money you sent (`uec_sent`); counted against net |
| Notifications `Crime Committed: Trespassing (First Degree)` then `CrimeStat Rating Increased` | alert, with the crime as the reason |
| Notifications `Item Bricking Initiated: Your <item or ship> is bricking it will stop functioning in 10s.` / `Item Bricked: Your <item> is now bricked ...` | gear or a ship taken out of the area it belongs to stops working. One notification per item, so one alert per 30 s burst |
| Notifications `Restricted Area - Vehicles Will Be Impounded` (alert) and `Restricted Area` / `For your safety, you've been relocated.` | restricted areas |
| Notification `Joined hangar queue.` / `Your place: 1. Max. estimated wait: 100.000000 s.` | hangar queue position |
| Notification `You've Earned: 12 Rewards` / `Access Them at Your Primary Residence's Inventory` | rewards waiting at home |
| `Monitored Space Down` / `Monitored Space Restored` | **noise, ignored:** always restored within about 0.2 s (2,166 pairs measured), not a comm array going down |

### Read off the screen instead (wallet.py)
What the log lacks about money is read with Windows OCR (checked on 4K screenshots of each screen):
- **Balance:** the mobiGlas bottom bar shows `Â¤ 1,234,567` above the handle on **every** mobiGlas page. The bar is found by its app buttons (HOME, HEALTH, COMMS, ...). The OCR reads `Â¤` as `Ã„`, `n`, ...
- **Claim fee:** the Fleet Manager's `CLAIM VEHICLE INSURANCE` page shows `REPLACEMENT FEE: Â¤ 4.8K`. It's **rounded** (the real fee was 4,847) and the page doesn't say which button you pressed ("Claim insured loadout" or the free "Claim default loadout"). `VEHICLE DELIVERY REQUEST` / `THE VEHICLE HAS BEEN DELIVERED` follows a claim.
- **Landing services:** mobiGlas -> Landing shows `Welcome to <place>. Please choose a service:` and `AUTO Â¤ <price>` for Repair, Restock, Refuel Quantum and Refuel Hydrogen. Opening that page logs nothing.
- **The font:** the game's fonts are thin and stylised (`V` reads as `U`, `8` as `B`, `K` as `H`, `0` as `O`), and a big read often skips a number entirely. So numbers are re-read from a tight crop with a few contrast settings (`wallet.prep`).
- **Exact amounts** come from the balance: the change between two readings, minus what the log explains (`economy.wallet_costs`).
| `Entity : 'MineableRock_<kind>_<Rock>_<size>_<id> - Class(...)'` | rocks streamed in near you. **Rare and unreliable:** a few lines in some sessions, none during a whole mining session on 2026-12-12 (4.10.3). Parsed but no longer shown; the Mining tab reads the screen instead ([mining.md](mining.md)) |

## Notifications span lines
`<SHUDEvent_OnNotification> Added notification "...text..." [N] to queue` can carry newlines inside the quotes. `LineParser` collects lines until the closing `" [N] to queue` and only then calls `parse_notification`.


## Not used on purpose (Terms of Service)
These lines are in the log and name **other players or ships the game doesn't show you**. Reading them works like an
a wallhack: the EULA forbids software that collects information from the game or gives an advantage over other players.
SC DataLink read them until 0.19.3; 0.19.4 removed them, and `tests/test_tos_compliance.py` fails if one comes back.
See [terms-of-service.md](terms-of-service.md).

| Line | What it gave |
|---|---|
| `<Player entered carriage> [TRANSPORT] Player Name[id] ...` (+ the `SCTransportCarriage` line after it) | anyone using an elevator anywhere in the station |
| `<CEntity::OnOwnerRemoved - ...> ... name = X ...` | passers-by, logouts, bodies being cleaned up (with account ids) |
| `<Too many actions> ... on entity 'X'`, `<Actor Position Divergence> [X] [AI 0] ...` | players on foot right next to you, through walls |
| `CPhysicalProxy::OnPhysicsPostStep ... the Entity is in: X` | players crossing zones near you |
| `<SetSalvageRepairAmmoCount_NoTarget> ... with user [X][id]` | players using a multi-tool / salvage beam near you |
| `<Trying to QT when not in Idle> ... User: X, Client: you` | crewmates (from an error line) |
| `<ATC_Reset_VehiclesBeingStoredCleared> ATC '<ship>_ShipATCDataManager_<id>'` | every player ship loading in around you |
