# Auditing SC DataLink

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. Star Citizen® is a trademark of Cloud Imperium Rights LLC.

This page is for anyone who wants to check that SC DataLink stays inside Star Citizen's **EULA**, its **Terms of
Service**, and CIG's **Star Citizen Developer Terms and Licence** (the terms for tools that use the game's official
telemetry, in [app/sctelemetry/LICENSE](app/sctelemetry/LICENSE)). It tells you **where each rule lives in the code**,
what to look for, and which test guards it, so you don't have to read the whole app.

The rules themselves, in plain words: [docs/terms-of-service.md](docs/terms-of-service.md). How the telemetry is used:
[docs/telemetry.md](docs/telemetry.md).

**How to read the references.** `app/<file>.py::Name` means the function or class `Name` in that file (search for
`def Name` or `class Name`). We don't use line numbers because they change. `tests/test_audit_map.py` checks that every
reference on this page still exists, so the map can't silently go stale.

## A 15-minute audit
1. **What talks to the game:** `app/game_actions.py` (whole file, ~130 lines) and `app/telemetry.py::TelemetryClient`.
   These are the only two files that open a connection to the game, and only to `127.0.0.1`.
2. **One click = one action:** `app/game_actions.py::GameActions.press`, its only caller
   `app/core.py::Companion.game_action`, the one route in `app/server.py::make_handler` (`/api/game_action`), and the
   one click handler in `app/static/app.js` (search for `THE ONLY PLACE AN ACTION IS SENT`).
3. **What leaves the PC:** search the `app/` folder for `urlopen`, `create_connection` and `socket.socket`. Every hit is
   listed in [What goes online](#what-goes-online) below.
4. **What the group receives:** `app/state.py::AppState.take_outbox`. The outbox is filled in three places, listed in
   [The group](#the-group-only-what-youd-say-over-voice).
5. **Run the tests:** `python -m unittest tests.test_tos_compliance tests.test_phone tests.test_audit_map -v`.

## 1. Game actions: one click, one action, no macros
The only thing SC DataLink ever **sends to the game** is a game action from the Ship tab's **Controls**, through the
game's documented `TriggerGameAction` call. CIG's terms: "Send only documented commands that the player deliberately
initiates… A display may update automatically in response to telemetry. That update must never trigger a gameplay
action." and "Do not automate gameplay, use bots or prohibited macros".

| Check | Where | What you should see |
|---|---|---|
| Only one place calls the game's action API | `app/game_actions.py::GameActions.press` | A single `self._call("TriggerGameAction", ...)`. No loops, timers, threads, sleeps or holds in `press` |
| Only documented actions | `app/game_actions.py::GameActions.list`, `app/game_actions.py::GameActions.press` | The name must be in the list the game returns (`ListTriggerableActions`), or it's refused before anything is sent |
| Off unless the player turns it on twice | `app/core.py::Companion._actions_config`, `app/config.py::Settings` (`"ship_controls": False`) | Needs SC DataLink's *Ship controls* setting **and** the game's own *Game Telemetry Actions* switch |
| No double sends | `app/game_actions.py` (`MIN_GAP_S`) | Clicks closer than 0.15 s apart are dropped |
| Voice: one press, one phrase, one action | `app/voice.py::VoiceControl.on_press`, `app/voice.py::VoiceControl._once`, `app/features.py::FeatureMixin.sync_voice_key` | Only the talk key calls `on_press`. `_once` calls `press` once, with no loop. `NEVER` keeps eject and self-destruct out. Off by default; needs Ship controls and the game's switch |
| Reached only from a click (or that key) | `app/core.py::Companion.game_action` → `app/server.py::make_handler` (`do_POST`, path `/api/game_action`) | `game_action` is never called from inside the app; only the HTTP POST calls it |
| The browser side | `app/static/app.js`: the one `post("/api/game_action", ...)`, inside a `click` listener | One click sends one action name. The button is disabled until the answer comes back |
| Telemetry never presses anything | `app/telemetry.py::TelemetryClient`, `app/fights.py::FightWatcher`, `app/core.py::Companion._telemetry_frame` | These only update the screen, or tell OBS to save a clip. None of them imports or calls `GameActions` |
| "Is it me or the server?" is display only | `app/perfdiag.py::PerfDoctor` | Reads the game's debug numbers and returns text. No network or file access |
| Game notices and the contract countdown are display only | `app/static/app.js::tmNotices` | Compares telemetry values and shows a pop-up; it never posts anything |
| The Shipyard tab is a display on community data, never the game's files | `app/shipyard.py::ShipData`, `app/shipyard.py::ShipBuilds`, `app/static/shipyard.js`, `app/server.py::phone_request_allowed` | Ship and part numbers come from the Star Citizen Wiki's published data (`tools/update_ship_data.py`), not `Data.p4k`; builds stay in `ship_builds.json` and leave the PC only as a code the player copies; `shipyard.js` calls only `/api/ships_data`, `/api/ships_info` and `/api/ship_builds`, no game actions; a phone can't reach it. Tests: `tests/test_shipyard.py` |
| The Ask tab's AI stays on the PC and only writes text | `app/ai.py::build_brief`, `app/ai.py::session_facts`, `app/static/ai.js`, `app/server.py::phone_request_allowed` | The model runs in the browser from files this app serves (`/ai/...`); the brief holds only the player's own facts (never the deaths' `nearby` list or the group); `ai.js` calls only `/api/ai` and `/api/ai_brief`, no outside address, no game actions; a phone can't reach it. Tests: `tests/test_ai.py` |
| Hit reading and the death card are display only | `app/hits.py::HitReader`, `app/hits.py::death_clues`, `app/static/app.js::deathCard` | Read the player's own hull, shields and vitals and show text; no network, file or game access |
| Ground warning, fuel time left and spoken callouts are display only | `app/static/app.js::tmCallouts`, `app/static/app.js::gpws`, `app/static/app.js::calloutsSpoken`, `app/static/app.js::approach`, `app/telemetry.py::FuelBurn` | Work out a warning from the player's own values and show or say it in the browser; they never post anything |
| Mode layouts only change which buttons show | `app/game_actions.py` (`SHIP_LAYOUTS`), `app/static/app.js::renderShipControls` | The page switches the button set by ship mode; it never presses a button |

**Tests:** `tests/test_tos_compliance.py::GameTelemetryTerms.test_game_actions_only_from_a_click` checks all of this
from the source: that only `game_actions.py` uses `TriggerGameAction`, that `press(` has exactly one caller, that the
server has exactly one route to it inside `do_POST`, that `press` has no loop, timer, sleep or thread, and that the
JavaScript sends it from exactly one click handler.

## 2. Official interfaces only, and only on your own PC
| Check | Where | What you should see |
|---|---|---|
| Telemetry is read from the game's own service | `app/telemetry.py::TelemetryClient._stream` | gRPC to `127.0.0.1:<port>` (default 2942), proxies disabled, the player's passphrase as the game's documented header |
| Schema is CIG's, unchanged | `app/sctelemetry/` and its [README](app/sctelemetry/README.md) | The `.proto` files are copied as is from CIG's SDK; the generated Python has one import fixed |
| Only documented fields are used | `app/telemetry.py::frame_view` | Every value read comes from a named field in CIG's schema |
| Nothing listens beyond the PC (except a paired phone) | `app/server.py::DashboardServer`, `app/server.py::PhoneServer` | The dashboard binds to `127.0.0.1` only. The phone server binds only to a private home address (section 4) |
| Home hardware gets readings on the local network only | `app/mqtt.py::private_host`, `app/mqtt.py::MqttPublisher` | Refuses any address that isn't this PC or private. Publishes only: no SUBSCRIBE packet exists. Off by default |
| The HUD only draws | `app/hud.py::Hud`, `app/hud.py::hud_lines` | A click-through window on top; no input, nothing inside the game |
| Landing grades, death patterns and own alerts are local and display only | `app/landings.py::LandingWatcher`, `app/career.py::JsonLog`, `app/alerts.py::clean_alerts`, `app/static/live.js` | Written to the data folder or shown on the page; no network and no action |
| The ship's remarks come from the player's own history and never act | `app/shipmind.py::remarks`, `app/shipmind.py::ShipMind`, `app/features.py::FeatureMixin._ship_facts`, `app/static/shipvoice.js` | Fixed sentences filled in from the player's logs, landings and wallet; no other player, no AI, off by default. Text to the page, sound on the PC |
| The voice engine runs apart, without administrator rights | `app/studio.py::Engine`, `app/browsers.py::start_as_user` | Gets words, writes a sound file. No port, no network, nothing from the game. If it can't start as a normal user it isn't started. In flight only finished files play |
| Planet maps are opt-in and stay here | `app/planets.py::Tracker`, `app/planets.py::PlanetBook` | Off until ticked (`planet_track`). Kept in `planet_maps.json`, never in the outbox. Shared mining records use `app/core.py::Companion.mining_place` (your pick or the log), never `app/core.py::Companion.mining_view_place` |
| Your position is only pasted by you | `app/planets.py::show_location` | The app never types `/showlocation` and doesn't read the clipboard |
| A backup holds no secrets | `app/backup.py::make` | `NEVER` leaves out the passphrase, MQTT password, group code and phones. A restored zip can only write files on the list |
| The memory watch only looks | `app/memwatch.py::system_memory`, `app/memwatch.py::MemoryWatch` | Windows' own totals and the game's process size, as Task Manager shows them. It never opens the game's memory |
| A shared voice holds no history | `app/studio.py::Studio.export`, `app/studio.py::Studio.load_packs` | `memory.json` is left out. Only recordings and plain text are taken from a pack |
| Ghost and flight school use only the player's own flying | `app/school.py::ghost_of`, `app/school.py::School`, `app/static/school.js` | Compared with yourself, kept in the data folder, never sent |
| Snare plans use published positions and public prices only | `app/snare.py::plan`, `app/snare.py::cargo_lanes`, `app/features.py::FeatureMixin._snare` | No log, no telemetry, nothing about other players or where they are. No countdown. UEX's prices are asked for on a click (`app/industry.py::UexPrices`) and nothing is sent |
| The quantum planner is geometry on published positions and only counts you down | `app/quantum.py::reach`, `app/quantum.py::around`, `app/static/quantum.js`, `tools/update_starmap_data.py` | No network, no game action, nothing about other players: trouble areas are typed in by the player. Places the starmap hides are left out. The countdown reads the telemetry's distance left and speaks |
| The Shipyard's power screen only plans | `app/static/power.js`, `app/static/shipyard.js` | Sums on community data. It can't send a power setting to the game |
| Streamer mode cleans everything a page gets | `app/privacy.py::scrubber`, `app/core.py::Companion._streamer_clean`, `app/server.py::Broadcaster` | Handle, group code, server ids and names are replaced before the page or an overlay gets them |
| A player's theme file can't load anything | `app/features.py::clean_css` | Takes out `@import` and every `url()` except built-in data |
| Thrust, brake and server FPS only show | `app/telemetry.py::SpeedChange`, `app/overlay.py::server_line`, `app/static/live.js` | Your own ship's change in speed and the game's own server number, on your screen only |
| The mining reader runs only with its tab | `app/mining.py::MiningReader`, `app/server.py::Broadcaster.showing` | The page says which tab is open (`POST /api/page`). With the Mining tab closed the screen isn't read for mining |
| Stream overlays only show | `app/static/obs.js`, `app/server.py::Broadcaster` | `obs.js` only listens to `/events?overlay=1` and draws; it has no `fetch` or `post`. An overlay isn't counted as a dashboard tab (`Broadcaster.tabs`) |
| Other programs on the PC can read, not act | `app/server.py::make_handler` (path `/api/live`), `app/core.py::Companion.live_api`, `app/server.py::phone_request_allowed` | A GET that returns the current telemetry view and a few log facts. Nothing to send actions; no CORS header; the phone can't reach it. [docs/local-api.md](docs/local-api.md) says that forwarding the telemetry off the PC breaks CIG's section 5 |
| Other websites can't use the dashboard's API | `app/server.py::request_allowed` | Refuses requests whose Host isn't 127.0.0.1 / localhost (DNS rebinding), and POSTs that aren't JSON or come from another site |

**Tests:** `GameTelemetryTerms.test_only_localhost`, `GameTelemetryTerms.test_dashboard_api_refuses_other_sites`.

## 3. Telemetry stays local (never shared, never pooled)
CIG: "Keep telemetry on the player's device and connected local peripherals… Do not… pool telemetry across players."

| Check | Where | What you should see |
|---|---|---|
| Group code never sees telemetry | `app/party.py`, `app/nostr.py`, `app/state.py`, `app/intel.py`, `app/mining.py`, `app/servers.py`, `app/players.py` | None of these files mention telemetry, except the dashboard's local display hook `telemetry_info` in `state.py` |
| Flight recordings stay on the PC | `app/recorder.py::FlightRecorder`, `app/core.py::Companion.flights_list`, `app/core.py::Companion.flight` | Written only to `flights/` in the data folder; read back only by the PC's dashboard. No network code in `recorder.py`. `/api/flights` isn't a phone route (`tests/test_phone.py`) |
| A copy to share leaves out who the player is | `app/recorder.py::redact_frame`, `app/recorder.py::FlightRecorder.export_shareable` | Only on the player's click; handle, balance, contract ids, server and entity ids removed; written to `flights/shareable/`, never uploaded (`tests/test_recorder.py`) |
| What telemetry is used for | `app/core.py::Companion._telemetry_view`, `app/core.py::Companion._telemetry_event`, `app/core.py::Companion._telemetry_frame`, `app/core.py::Companion._telemetry_balance` | The dashboard (`tm` message), death clips, fight clips, and the local wallet ledger. Nothing is put in the outbox |
| The passphrase is a secret | `app/config.py::Settings.public` | Secrets are blanked and replaced by `*_set` before settings go to the dashboard |

**Tests:** `GameTelemetryTerms.test_group_code_never_touches_telemetry`.

## 4. The phone or tablet (the player's own, home network only)
The game's own docs allow other devices on a trusted network (*Local Services Access = External*). SC DataLink keeps
the game on Local Only and serves the Ship tab itself, under tighter limits.

| Check | Where | What you should see |
|---|---|---|
| Off by default | `app/config.py::Settings` (`"phone_access": False`) | |
| Private addresses only | `app/phone.py::private_address`, `app/phone.py::lan_address` (`HOME_NETWORKS`) | Only 10.x, 172.16–31.x and 192.168.x; never a public address, never "every address" |
| Pairing | `app/phone.py::PhoneAccess.new_code`, `app/phone.py::PhoneAccess.pair` | A one-time QR code, valid 5 minutes, limited tries; the phone gets its own key, and only its hash is stored |
| A phone gets the Ship tab only | `app/phone.py` (`PHONE_GET`, `PHONE_POST`, `PHONE_SETTINGS`), `app/server.py::phone_request_allowed`, `app/core.py::Companion.phone_bootstrap` | Only the page, the telemetry, four settings and the two game-action routes (still one action per tap). Everything else is refused |
| Live updates to a phone | `app/server.py::make_phone_handler` (`_phone_sse`) | Only the telemetry message and a small settings message |

**Tests:** `GameTelemetryTerms.test_phone_only_on_a_private_address`, and all of `tests/test_phone.py`.

## 5. Never touching the game
SC DataLink never reads or writes game memory, never changes game files, never injects into the game, never sends
keypresses or mouse input, and never touches the game's network traffic. To confirm, search `app/` for:

| Search for | Expect |
|---|---|
| `ReadProcessMemory`, `WriteProcessMemory`, `VirtualAllocEx`, `CreateRemoteThread` | No hits |
| `SendInput`, `keybd_event`, `mouse_event`, `pynput`, `pyautogui`, `PostMessage` | One hit: `app/rtss_setup.py` sends `WM_CLOSE` to **RivaTuner's** window when you choose to close RivaTuner with the app. Nothing targets the game |
| `OpenProcess` | Only `app/browsers.py::run_as_user`, which opens **Explorer** (not the game) so the dashboard can be opened in your normal browser without admin rights |
| `Data.p4k`, `robertsspaceindustries`, writes inside the game folder | Only `USER.cfg`, the game's own user config file, and only when you press Save: `app/usercfg.py::UserCfg` (it keeps a backup first) |

What the app does read from the PC: `Game.log` (`app/tailer.py`), CPU and RAM of the game process through `psutil`
(`app/procmon.py`), frame timing from Windows' own events through Intel PresentMon (`app/fps.py`), and your own screen
for a few things (section 7).

## 6. The game log: only what the game shows you, or what's about you
| Check | Where | What you should see |
|---|---|---|
| Lines that reveal hidden players or ships are not read | `app/parsers/rules.py` (section `not used on purpose (Terms of Service)`) and [docs/game-log.md](docs/game-log.md#not-used-on-purpose-terms-of-service) | No rules for elevator riders, entity clean-up, desync warnings, zone crossings, multi-tool users or ATC resets |
| Other people's fights leave no trace | `app/parsers/common.py::about_me`, `app/state.py::AppState._note_others_destruction` | Deaths and ship losses where you were neither owner nor killer are dropped. The short private buffer only explains your own death aboard someone else's ship |
| No RSI website look-ups | search `app/` for `robertsspaceindustries.com` | One hit: `app/static/live.js`, function `who`, which makes a **link** to a player's public page. The browser opens it when the player clicks; the app never requests it (the old org look-up cache is deleted on start) |

**Tests:** `tests/test_tos_compliance.py::HiddenLinesTests` (all of it).

## 7. Reading your own screen
`app/screen.py` reads only **your own screen**, with Windows' built-in OCR, for: the server name
(`app/screen.py::ServerNameReader`), your balance on the mobiGlas (`app/wallet.py`), mining scans (`app/mining.py`) and
death screenshots (`app/screen.py::ScreenWatcher`). On a death screen it reads the name the game shows you
(`app/screen.py::ScreenWatcher.match_names`). It doesn't read other players' names or chat off the HUD; that was removed
in 0.19.4.

## 8. The group: only what you'd say over voice
Everything shared goes through `app/state.py::AppState.take_outbox`, drained by the group thread in `app/core.py`. The
outbox is filled in exactly three places in `app/state.py`:
- **intel** (`{"k": "intel", ...}`): your ship was destroyed by someone, or you destroyed someone's ship ([docs/intel.md](docs/intel.md));
- **mining** (`app/state.py::AppState.share_mining`): mining records;
- **incident** (`{"k": "incident", ...}`): you died, were downed or injured.

Sightings of who is around you are **not** shared (see the comment `Sightings are NOT shared` in `app/state.py`). Messages
are end-to-end encrypted with the group code and signed per install: `app/party.py`, `app/nostr.py`
([docs/sharing-and-relay.md](docs/sharing-and-relay.md)). **Tests:**
`HiddenLinesTests.test_nobody_from_hidden_lines_and_nothing_shared`,
`HiddenLinesTests.test_visible_sightings_are_kept_but_not_shared`.

## 9. Automatic clips aren't game actions
Death, kill and fight clips only talk to **OBS** on `127.0.0.1` (obs-websocket): `app/clips.py::Clips.save`,
`app/clips.py::Clips.fight_save`, and chapter markers in `app/clips.py::Clips.mark`. The OBS requests used are
`SaveReplayBuffer`, `CreateRecordChapter` and status queries. Fight detection (`app/fights.py::FightWatcher`) only reads
telemetry and decides **when** to save. It has no access to `GameActions`.

## What goes online
Every outgoing connection in `app/` (search `urlopen`, `create_connection`, `socket.socket`):

| Where | To | Why |
|---|---|---|
| `app/nostr.py`, `app/party.py` | Public Nostr relays, or the group's own relay | Group messages, encrypted (section 8). Only if you join a group |
| `app/update.py` | `api.github.com` (this repository's releases) | Update checks. An update is installed only if its Ed25519 signature checks out (`app/update.py::verify_manifest`) |
| `app/mining.py` | `raw.githubusercontent.com` (this repository) | Fresh mining spawn data |
| `app/industry.py::UexPrices` | `api.uexcorp.space` | Community prices, when the player opens Trade or asks for shop prices. Kept an hour or a day. A fixed address and the app's name; nothing about the player |
| `app/studio.py::Engine` (list: `SOURCES`) | `github.com/0xShug0/audio.cpp/releases`, `huggingface.co/audio-cpp/audio.cpp-gguf` | The voice studio, only when you click Download. Pinned versions, each file checked against its SHA-256. Your words are never sent |
| `app/ai.py::AiPack` (list: `VOICE_SOURCES` in `app/features.py`) | `huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX`, `cdn.jsdelivr.net/npm/onnxruntime-web`, `raw.githubusercontent.com/hexgrad/misaki` | The ship voice, only when you click Download. Exact pinned revisions, each file checked against its SHA-256. What it says is never sent |
| `app/quantum.py::StarmapData` | `raw.githubusercontent.com` (this repository) | Fresh starmap positions, at most once a day when the Quantum tab is opened. Nothing is sent |
| `app/shipyard.py::CraftData` | `raw.githubusercontent.com` (this repository) | Fresh blueprint, contract and mining gear data, at most once a day |
| `app/mqtt.py` | The player's own broker, private addresses only | Live readings for home hardware. Off by default |
| `app/shipyard.py::ShipData` | `raw.githubusercontent.com` (this repository) | Fresh ship and part data for the Shipyard tab, at most once a day when the tab is opened. Nothing is sent |
| `app/rtss_setup.py` | Microsoft's winget | Installs RivaTuner, only if you agree |
| `app/ai.py::AiPack` | `huggingface.co/mlc-ai/...` and `raw.githubusercontent.com/mlc-ai/binary-mlc-llm-libs/...` | The Ask tab's optional AI model, only when you click Download. Exact pinned revisions; every file's SHA-256 is checked (`app/data/ai_models.json`; `app/ai.py::AiPack` refuses any other address). Nothing is uploaded |
| `app/clips.py`, `app/telemetry.py`, `app/game_actions.py`, `app/control_window.py` | `127.0.0.1` only | OBS, the game's telemetry, and the app's own dashboard |
| `app/phone.py::lan_address` | Nothing is sent | A UDP "connect" to a reserved test address only asks Windows which local address it would use |

Nothing contacts RSI's website or game services.

## Free, independent, credited
| CIG's terms ask | Where |
|---|---|
| Free, no ads, sponsorship or paywalls | [LICENSE](LICENSE) (Apache-2.0); the code has no payment, ad or licence-key logic |
| Say the project is independent | The notice at the top of [README.md](README.md), every page in `docs/`, [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md), and every GitHub release (`tools/release.py` `RELEASE_FOOTER`) |
| Ship CIG's licence and notice with their files | [app/sctelemetry/LICENSE](app/sctelemetry/LICENSE), [app/sctelemetry/NOTICE](app/sctelemetry/NOTICE); shown in the app (`app/server.py::make_handler`, `LICENSE_FILES`), attached to each release (`tools/release.py`) |
| Process only what the player chose | `app/config.py::Settings` (`"tm_record": False`, `"phone_access": False`) |
| Security and incident duties | [SECURITY.md](SECURITY.md) |
| No game artwork or logos | `branding/` and `app/static/` hold only SC DataLink's own art |

**Tests:** `tests/test_tos_compliance.py::IndependenceNoticeTests`.

## Checking a release matches this source
- Build it yourself: `build.bat` (tests, then `dist\SCDataLink.exe`); see [docs/releasing.md](docs/releasing.md).
- Each release's `latest.json` is signed with the publisher's Ed25519 key. The public key is in `app/update.py`
  (`RELEASE_PUBLIC_KEY`), and `app/update.py::verify_manifest` is how the app checks it.
- What changed in each version, and why: [CHANGELOG.md](CHANGELOG.md).

Found something that looks wrong? Please open an issue: https://github.com/NoPaycheque/SC-DataLink/issues
