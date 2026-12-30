# Game telemetry (Star Citizen 5.0+)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Star Citizen 5.0 added an **official** local telemetry service for companion apps and hardware: `GameTelemetryService`,
a gRPC server the game client hosts on the player's PC. CIG documents it in the Star Citizen SDK
([developers.robertsspaceindustries.com/sc/sdk/5.0.0/telemetry](https://developers.robertsspaceindustries.com/sc/sdk/5.0.0/telemetry/),
SDK source and schema: [github.com/cig-oss/starcitizen-sdk](https://github.com/cig-oss/starcitizen-sdk)).
`app/telemetry.py` follows it.

## How the player turns it on
1. In the game: **Options > Comms, FOIP, VR & Head Tracking**, end of the list: **Game Telemetry** = Yes.
   **Game Telemetry Debug Info** = Yes adds FPS, ping, server FPS and the shard name. **Local Services Access** stays
   **Local Only**.
2. **Game Telemetry Passphrase** copies the passphrase. The player pastes it into Settings > General > Game telemetry.

The same switches exist as cvars (`server.game.telemetry.enabled`, `server.game.telemetry.passphrase`,
`server.game.telemetry.debug.displayinfo`, `grpc.client.server.port`). SC DataLink doesn't set them: the player does,
in the game.

## Protocol (schema `sc.game.telemetry.v1`, SDK sc-5.0.4)
- **Where:** `127.0.0.1:2942` (port: `grpc.client.server.port`). Plain gRPC, no TLS.
- **Passphrase:** every call sends the metadata `authorization: Bearer <passphrase>`.
  - `UNAUTHENTICATED`: missing or wrong. **Don't retry the same one** (it fails again). The client waits until the
    player saves another passphrase. "Regenerate" in the game also closes open streams with this.
  - `RESOURCE_EXHAUSTED`: a burst of wrong passphrases; every call fails for up to a second.
  - `UNAVAILABLE`: the game isn't running / serving, or has no passphrase yet.
- **RPCs:** `TelemetryStream` (server streaming, ~20 frames a second), `ListTriggerableActions` and `TriggerGameAction`.
  SC DataLink streams with `TelemetryStream`. The Ship tab's **Controls** (off by default) use
  `ListTriggerableActions` and `TriggerGameAction`, one action per click (see below).
- **Actions** need the game's switch **Game Telemetry Actions** (`server.game.telemetry.trigger.actions.enabled`, off
  by default). The game accepts only the actions `ListTriggerableActions` returns (they depend on the seat), refuses
  the same action again within 200 ms (`RATE_LIMITED`), and blocks actions in menus and cutscenes (`FILTERED`).
- **A frame** (`TelemetryStreamResponse`): `header` (sequence, game time), `game` (state, menu, mode, optional `debug`),
  and, while they apply, `actor` (vitals, locomotion, seat, crew role, operator mode, balance, location hierarchy,
  jurisdiction, armistice, CrimeStat, tracked contract, handle), `vehicle` (name, class, health, shields, master mode,
  quantum travel, fuel, flight state, power, warning lights), `weapons`, `turret`, `force_feedback`, and `events`
  (spawn, death, downed, respawn, enter / leave seat).
- **Tracked contract:** the details come once per revision; keep the last ones until the revision changes.
- **Compatibility:** CIG promises none between patches. After a patch, refresh the schema
  (`tools/update_telemetry_proto.py <unpacked SDK>`, see `app/sctelemetry/README.md`) and run `tests/test_telemetry.py`.

## What SC DataLink does with it
| Use | Where |
|---|---|
| The **Live from the game** card on Overview: ship (hull, shields, master mode), quantum travel (state, destination, ETA), fuel and speed, warning lights, your health, oxygen, location, jurisdiction, CrimeStat, tracked contract, balance, FPS / ping / server FPS / shard name | `TelemetryClient.info()` -> snapshot `telemetry`, and the small `tm` SSE message (at most twice a second) |
| **Exact balance** for the Economy tab, recorded once it has held for 3 s (so the purchase's log line is already in). While it's live, the mobiGlas isn't read for the balance | `Companion._telemetry_balance` -> `WalletLedger.add_balance`; `WalletReader` paused by `balance_live()` |
| **"Is it me or the server?"** (0.28.0, Settings > Performance, and a line on Overview): with *Game Telemetry Debug Info* on, the game's own numbers over the last 20 s say whether the server (low FPS, hitches), the connection (loss, ping, jitter) or this PC (low FPS, and which of main thread / render thread / GPU limits it, or video memory filling up) holds the game back, with what to do. The levels are rules of thumb in `perfdiag.RULES`, not CIG's. Display only | `perfdiag.PerfDoctor` (fed in `TelemetryClient._frame`, reported in `info()["diag"]`); `renderDiag()` |
| **Flight recorder** (0.27.0, Replay tab, **off until the player turns it on**, `tm_record`; CIG: "Process only what the player needs for their chosen function"): the frames are kept in `flights/` in the data folder (5 a second plus every frame with an event, only in game; one file per game run; SDK capture format, gzip). The Replay tab draws hull, shields and your health over time, shades the fights (found by running `FightWatcher` over the frames with the player's thresholds), marks warnings, downs and deaths, and lines up the OBS clips by their file time so a click plays the moment. **Local only:** the files never leave the PC, and a phone can't reach `/api/flights` | `recorder.py` `FlightRecorder`, `build_series`; `Companion.flights_list` / `flight` / `flight_action`; `renderReplay()`, `renderFlight()` |
| **Readings the game sends when it has none** (0.29.0): radar altitude reads the largest float (3.4e38) with no ground below, and outside temperature reads -273.15 °C in vacuum and for the first frames after spawning. Both are shown as no reading instead (no 3.4e38 m "above ground", no cold warning on the Outside tile in space). From other players' captures, collected in the community's [field notes](https://github.com/SpartanWolf723/sc-telemetry-api) | `telemetry.py` `_reading`, `NO_READING`, `ABSOLUTE_ZERO_C` |
| **Lights that are no warning** (0.29.0): the thruster light is on for every quantum jump and some seconds after; amber weapons means the guns have less than full power; NAV switches the shields off. None of these is a warning, a hit or a fight any more; the MFD's panel still shows the lamps as the game sends them. Found by players in real sessions ([Starglance](https://github.com/bradqui/starglance), [StarScreen](https://github.com/jade-on-mesh/StarScreen), [Citizen Telemetry](https://github.com/sammgelfond/citizen-telemetry)) | `telemetry.py` `_quiet`, `shields_idle` |
| **Height when the game sends none** (0.29.0): high up there's no radar altitude, so a fast dive was warned about too late. The ground warning then uses the altitude above the last ground measured there, else above sea level | `telemetry.py` `_height` -> `ship.hgt` |
| **Compass, server name, counters** (0.29.0): the heading is stuck without a planet below (no reading); the shard's name comes for one second after joining (kept for that shard, SDK #43); "Waves Defeated: %ls" loses the `%ls` (SDK #29); one downing is sent several times (counted once) | `telemetry.py`, `notifications.objective_text` |
| **Thrust and brake** (0.29.0, Board): the game sends no throttle or brake position, so this is the change in speed over the last 0.6 s. It says how fast you gain or lose speed, not which thrusters fire. The hardest each ship has done for about a second (kept in the browser) sets the bar's ends and the stopping distance | `telemetry.py` `SpeedChange` -> `ship.acc`, `live.js` `learnThrust`, `thrustPanel` |
| **Planet maps** (0.29.0, off until the player turns it on, `planet_track`): your track over a planet, worked out from heading, speed and place names | [planets.md](planets.md) |
| **Lost health maximum** (0.29.0): an injury can lower the health maximum. "Health" stays current / max (as CIG's viewer shows it), and "max 80% until treated" says how much of a healthy maximum is left (the highest maximum seen) | `frame_view` `me.health_cap`; `capTxt()` |
| **Fuel time left** (0.29.0): minutes of hydrogen at the current burn, from how fast the tank fell over the last minute. Shown under Fuel and on the MFD; a pop-up at 10 and 5 minutes once the tank is half empty | `telemetry.py` `FuelBurn` -> `ship.fuel_h_min`; `tmCallouts()` |
| **Ground warning** (0.29.0, on by default, `tm_gpws`): TERRAIN, then a blinking PULL UP on the Ship tab. Once the app has seen how hard this ship can brake, from the seconds left to brake; before that, from time to impact ([alerts.md](alerts.md)). Quiet when landed, in quantum, with no ground reading, or on a gear-down landing | `gpws()`, `tmCallouts()` in `app.js` |
| **Spoken callouts** (0.29.0, off by default, `tm_voice`): the pop-ups, fuel and ground warnings said out loud by the browser's own speech, on the PC or the paired phone. With it on, three more sets (each on by default, `tm_voice_land` / `tm_voice_combat` / `tm_voice_qt`): **landing** (height above the ground on the way down at 500, 100, 50, 20 and 10 m below 200 m/s, *check gear* below 100 m with the gear up under 60 m/s, *sink rate* below 100 m with the gear down faster than 8 m/s, *touchdown*; quiet while the ground warning speaks or in quantum), **combat** (*shields low* at 25 %, *shields down* at 5 %, *hull at fifty percent*, *hull critical* at 25 %, each again only after coming back 10 points above its line; *missile* while the missile annunciator is lit, at most every 6 s; *shields powered off*) and **quantum** (*quantum ready* when spool and calibration reach 100 %, *arriving* at 10 s, *quantum travel complete*). Nothing is said for what's already true when you take a seat. Free alternatives to paid voice packs, the idea from the community's telemetry tools; our own code | `say()`, `calloutsSpoken()` in `app.js` |
| **Landing view** (0.29.0, on by default, `tm_land_view`): below 150 m above the ground (under 150 m/s, not in quantum) the Ship tab's Status view leads with height above the ground, descent rate (green / amber / red, tighter with the gear down) and time to the ground, gear, and speed; it goes away once landed or above 250 m. Also a *Landing* page for the MFD. Display only | `approach()`, `landPanel()`, `MFD_RENDER.landing` in `app.js` |
| **Save a copy to share** (0.29.0, Replay tab): a copy of a recording in `flights/shareable/` without the handle, aUEC balance, contract ids, server (shard) or the entity ids on names, in the same capture format. Only on a click; nothing is uploaded | `recorder.py` `redact_frame`, `FlightRecorder.export_shareable`; `Companion.flight_action("share")` |
| **Ballistic or energy fire, and from which side** (0.29.0): ballistic rounds go through shields, so a hull loss with the shields still up reads as *ballistic fire (or a collision)*; shields draining with the hull holding reads as *energy fire*; with the shields down, *hull hits*. On a ship with shield faces, the face that lost most says the side (front / back / left / right); a bubble can't tell. A banner on the Ship tab, the hit face lit, a line on Overview and the MFD shields page, and a **Fire** column for each fight on the Replay tab. The idea is from the SC_FFB_FX project; our own code. Only the player's own ship's values | `hits.py` `HitReader` -> `ship.hits`; `build_series` `hits`, fight `fire` / `side`; `HIT_NAME`, `hitText()` |
| **Death card** (0.29.0): when you die, a card on Overview and the Ship tab says what your own last 30 s show (ship destroyed after ballistic fire from the left, hit the ground at 170 m/s, oxygen ran out, too cold, radiation, downed before) with hull, shields and health drawn over those 30 s, and the log's cause when it has one (an on-foot death is only written at respawn). Stays until dismissed or 30 minutes old. On a phone, only the telemetry part | `hits.py` `Trail`, `death_clues`; `TelemetryClient.death`; `deathCard()`, `logDeathFor()` |
| **Game notices** (0.26.0): pop-ups when the tracked contract, an objective, your CrimeStat, your location (a deeper or different place) or the armistice zone changes, and when a contract has 5 and 1 minutes left. The rules follow CIG's Telemetry Viewer (`watchers.ts`): every rule compares values, and nothing that's already there when the app connects is announced. A new contract revision without its details yet (`contract_pending`) isn't "no contract". On a paired phone too. Settings: `tm_notices`, `tm_notice_sound`. Display only | `tmNotices()` in `app.js`, fed by every `tm` message |
| **Contract countdown**: time left on the tracked contract (`ends_at_unix_ms`), ticking every second, on Overview, the Status view and the MFD nav page | `cdSpan()` in `app.js` |
| **CIG's warning levels and lit buttons** (0.26.0): health, blood oxygen, body temperature, outside temperature, radiation and fuel use the warning / danger / critical levels of CIG's SDK field catalog, so the colours match the Telemetry Viewer and StarDeck. Every Controls button the catalog pairs with a state lights up (all flight assists, night vision, weapon HUD toggles, "all power"). **Peak G** shows next to the G-meter, and *Reset peak G* (`v_ifcs_reset_gmeter_max`) is in the SCM buttons | `CIG_LEVELS`, `IFCS_ACTION`, `WPN_ACTION`, `actionLit()`; `frame_view` `ship.g_max`, `light_amp`, `wpn_set` |
| The Ship tab's **MFD** view: four screens, a page each (power and warning panel, flight assists and instruments, weapons, shields and hull, nav and quantum, self). Display only. And the **Status** view's **vitals** while on foot or in EVA (health, blood oxygen, hydration, food, body temperature, heart rate, outside temperature and air, radiation, gravity) | `frame_view` (`me`: gravity, pressure, rad; `ship`: power, ann, ifcs, weapons, alt / ralt / vsi / heading, vtol, doors) -> `renderMfd()`, `renderSelf()` |
| The **Ship** tab, for a second monitor: hull and shields in big numbers and bars, shields per face (front / back / left / right, as the ship has them), the warning lights as big banners (missile and hits first, blinking when they blink in the cockpit), how much hull and shields you lost in the last 10 s, countermeasures, guns ready, boost, fuel, systems switched off, server FPS. Sent 4 times a second while you're in a ship | `frame_view()` `ship` (incl. `boost`, `g`, `power_off`, `guns`, `preset`, `cm` from the weapons frame) -> `renderShip()` |
| The Ship tab's **Controls** (off by default): buttons for the actions the game offers, a layout per mode (always, SCM, NAV, landing, quantum, mining, salvage, scanning; the page switches by itself), lit when the telemetry knows the state (lights, shield / weapon / thruster power, gimbal lock, gear). Editable from the game's own list; saved in `ship_layouts` | `renderShipControls()` -> `POST /api/game_action` -> `GameActions.press` (one `TriggerGameAction` tap) |
| **The Ship tab on a phone or tablet** (off by default): paired once with a QR code, then the phone shows the Ship tab (status and Controls) over the home network | `app/phone.py`, `server.make_phone_handler`; Settings > General > *Phone or tablet* |
| **Fight clips**: a clip of each fight, saved when it's over (damage bursts start it; hits, heals, revives and gunfire keep it going), and chapter markers in a running OBS recording. Sliders for the thresholds. Saving a clip isn't a game action | `TelemetryClient.on_frame` -> `fights.FightWatcher` -> `Clips.fight_save` / `Clips.mark`; [clips.md](clips.md) |
| **Death clips at the moment you die**, on foot too (the log only writes an on-foot death at respawn). The log's later on-foot death line then adds no clip | `Companion._telemetry_event` -> `Clips.telemetry_death` |

Everything else (kills, deaths in the stats, server history, the group) still comes from `Game.log`, so the app works
the same without telemetry.

## CIG's terms (the Star Citizen Developer Terms and Licence, `app/sctelemetry/LICENSE`)
These are binding for any tool that connects to the game. **The author accepted them on 2026-12-23**, before the
telemetry features (0.20.0+) were released. A rule-by-rule table is in
[terms-of-service.md](terms-of-service.md#cigs-developer-terms-for-the-official-telemetry-accepted-2026-12-23). What they mean here:
- **Telemetry stays on the player's PC** (and the player's own paired phone, below). "Keep telemetry on the player's
  device… Do not… pool telemetry across players." **Nothing from the telemetry may reach the group**: not into AppState's outbox, intel, mining records,
  server names or the location / ship that group records carry. That's why the shard name is only shown, not saved as
  the server's name, and why "flying now" still comes from the log. `tests/test_tos_compliance.py` checks that the
  group code never touches it.
- **No automated game actions.** "Send only documented commands that the player deliberately initiates, including
  through a physical button... A display may update automatically in response to telemetry. That update must never
  trigger a gameplay action." and "Do not automate gameplay, use bots or prohibited macros". So the Ship tab's
  Controls (`app/game_actions.py`):
  - send **one action per click**: no presets that fire several actions, no holding, no repeating, no timers;
  - are reached only from the dashboard's click (`POST /api/game_action` -> `Companion.game_action` ->
    `GameActions.press`); the telemetry only picks which buttons are on screen and which are lit;
  - send only what the game lists, and are off until the player turns them on in the game **and** in SC DataLink;
  - drop clicks closer than 0.15 s.
  `tests/test_tos_compliance.py` checks all of this. Saving an OBS clip isn't a game action.
- **A phone or tablet** (`app/phone.py`) is allowed because the terms continue "...and connected local peripherals
  unless the documentation expressly permits a specific transfer and the player enables it", and the game's own docs
  permit other devices on a trusted network (*Local Services Access = External*: "Use this setting only on a network
  that you trust"). SC DataLink keeps the game on Local Only and does it tighter:
  - off by default (`phone_access`); then it listens on the PC's **private** address only (10.x, 172.16-31.x,
    192.168.x; never a public one, never every address);
  - a phone must be **paired** with a one-time QR code (5 minutes, once). It gets its own key (an HttpOnly cookie);
    only the key's hash is stored (`phone_devices`, never sent to any page), and the player can remove phones;
  - a phone reaches **only the Ship tab**: the page, `/api/bootstrap` cut down to the telemetry and four settings
    (`Companion.phone_bootstrap`), `/events` with only `tm` and a small `phone` settings event, and the two
    game-action routes (still one action per click). Everything else is 403 (`server.phone_request_allowed`);
  - like the game's External mode the connection isn't encrypted, so the page says to use it only on a trusted network.
  `tests/test_phone.py` and `tests/test_tos_compliance.py` check this.
- **Only the dashboard may use the API.** Any web page in the browser can send requests to `127.0.0.1`, so the server
  refuses requests whose Host isn't 127.0.0.1 / localhost (DNS rebinding) and POSTs that aren't JSON or come from
  another site (`server.request_allowed`).
- **Only documented data and purposes,** "for hardware integration and for companion applications and devices", never
  "to automate gameplay, to gain an unfair advantage".
- **Secrets:** the passphrase is stored only in `settings.json` on the PC, never sent to the dashboard (it gets
  `telemetry_passphrase_set` instead, see `Settings.public()`), the group, logs or anywhere else.
- **Free, no ads; say we're independent;** keep the SDK licence with the schema (`app/sctelemetry/`); explain what the
  tool does and how it uses data before install (README "Your data"), with a support and privacy contact (GitHub issues).
