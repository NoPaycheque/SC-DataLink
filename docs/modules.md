# Module map

> **Unofficial third-party app.** DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Every file, what it owns, and its main entry points. Each file also has a module docstring with more detail.

## Entry and wiring
| File | Owns | Key entry points |
|---|---|---|
| `run.py` | PyInstaller entry script | calls `app.main.main()` |
| `app/__init__.py` | `__version__`, `APP_NAME`, `APP_SLUG` (data folder name), `OLD_SLUGS` | Bump `__version__` for every release |
| `app/main.py` | Startup and shutdown, CLI flags (`--log <file>`, `--no-browser`, `--wait-pid <pid>`), reusing an open dashboard tab | `main()` |
| `app/core.py` | `Companion`: builds and connects every component, starts and stops threads, the HTTP API's backend methods | `start()`, `stop()`, `_on_lines()`, `_push_loop()`, `bootstrap()`, `health()`, `update_settings()` |
| `app/config.py` | `DEFAULT_SETTINGS` (every setting, with a comment), `Settings` (thread-safe JSON), `JsonFile`, `data_dir()`, `resource_path()` | Add new settings to `DEFAULT_SETTINGS`: unknown keys are dropped on load and on update |

## Reading the log
| File | Owns | Notes |
|---|---|---|
| `app/game_paths.py` | Finding installs on every drive (`LIVE`, `PTU`, `EPTU`, `TECHPREVIEW`, `HOTFIX`, custom) and their `Game.log` and `LogBackups` | `find_installs()`, `pick_install()` |
| `app/tailer.py` | `LogTailer`: polls the file and keeps partial lines until they're complete. Detects a new log by its creation time. Opens the file only for each read | Replay first, then live |
| `app/parsers/__init__.py` | `LineParser.feed(line) -> [events]`. Reassembles multi-line HUD notifications and the "Level Profile Statistics" block, and reads the system-info header | The first matching rule in `LINE_RULES` wins |
| `app/parsers/rules.py` | Single-line regex rules, as `LINE_RULES = [(needle, regex, handler)]`. `needle` is a cheap substring checked before the regex | Add new markers here, with a test using a real line |
| `app/parsers/notifications.py` | HUD notification text, e.g. contracts, blueprints, party, friends, money, armistice | `parse_notification(text, ts)` |
| `app/parsers/common.py` | Timestamps, NPC detection, `is_kill()` and `entity_killer()`, `pretty_ship()`, `pretty_item()`, `pretty_rock()` | Shared by state, players, ships and servers |

## State and history
| File | Owns | Notes |
|---|---|---|
| `app/state.py` | `AppState`: everything for this session, including tallies, sightings roster, deaths and incidents, economy, contracts, the party outbox and perf samples | `apply(ev, replay)` dispatches to `_on_<type>`. `snapshot()` builds the dashboard's full view. Hold `self.lock` |
| `app/servers.py` | `ServerHistory` (scans and caches backups, server visits and errors), `ServerNames` (pretty names typed in or read off the screen), `VisitBuilder` | `CACHE_VERSION`: bump it when parsing of old logs changes. The cache is also dropped on every app version change |
| `app/economy.py` | `EconomyBuilder` (per-file confirmed buys/sells, money received, completed contracts; indexed with the backups), `category()` (spending categories from item class names), `summarize()` (any date range, de-duplicated), `wallet_costs()` (costs and income the log can't explain, from balance readings: claims, landing services, other) | Feeds the Economy tab's own range (`/api/economy`) |
| `app/players.py` | `EncounterBuilder` (per-file player facts), `merge_players`, `flyer_rows` (per-player encounter history; the Frequent Flyers page was removed in 0.19.8) | Owner ids are resolved to names using ids seen elsewhere |
| `app/ships.py` | `ShipBuilder` (your ships: time, QT jumps, retrievals, kills, losses; today only "flying now" is shown), `Loadout` (live gear; no longer shown since the Ships tab was removed), `PriceBook` (your purchase prices), `gear_value` | "Flying now" is a best guess. See [game-log.md](game-log.md#ships) |
| `app/session_store.py` | This run's `sessions/<time>/*.jsonl`, and `blueprints.jsonl` (kept across runs) | Files stay open in append mode and are flushed every 5 s |

## Dashboard
| File | Owns | Notes |
|---|---|---|
| `app/server.py` | `DashboardServer` (stdlib, binds 127.0.0.1 on the first free port from 3970 to 3979), `Broadcaster` (one queue per SSE client), routes | Routes are listed in [dashboard.md](dashboard.md) |
| `app/static/index.html` | Every tab's markup | |
| `app/static/app.js` | All UI logic: SSE handling, one `render<Tab>()` per tab, settings | See the performance rules in [dashboard.md](dashboard.md) |
| `app/static/style.css` | Dark and light themes | |
| `app/control_window.py` | The Tk window: status rows, FPS overlay panel, RivaTuner prompt, updates, window position | Runs on the main thread. Other threads must not call Tk; see `overlay_request` |

## Game process, FPS and screen
| File | Owns |
|---|---|
| `app/procmon.py` | `ProcessMonitor`: is the game running, plus its CPU and RAM every 2 s (psutil) |
| `app/fps.py` | `FrameMonitor` runs the bundled `vendor/PresentMon.exe` and computes base and shown FPS, including frame generation. `end_trace_session()` and the job object |
| `app/overlay.py` | `FpsOverlay`: the click-through Tk window over the game, and sending the same text to RTSS |
| `app/rtss.py` | `RtssOsd`: writes our line into RivaTuner's shared memory |
| `app/rtss_setup.py` | `RtssManager`: installs, updates, starts and stops RivaTuner through winget (only after the user agrees) |
| `app/screen.py` | Finds the game window (DPI-aware), captures it with `mss`, and reads it with Windows OCR (`winrt`; `OcrReader.lines_bgra` also gives each line's box). Contains `ScreenWatcher` (death screenshots) and `ServerNameReader` (connect dialog) |
| `app/clips.py` | Game clips via OBS's replay buffer over obs-websocket v5: `Clips` (thread: keeps the buffer on, saves, renames), `ObsConnection`, `Hotkey` (global RegisterHotKey), `obs_settings()` (reads OBS's own WebSocket config). See [clips.md](clips.md) | core starts it; `AppState` calls `clips.auto()` on deaths / ship losses / kills; `/api/clip_save` |
| `app/browsers.py` | Opens the dashboard: `installed()` (browsers Windows lists under `StartMenuInternet`), `open_url(url, browser)`. The app runs as admin, so a chosen browser starts with the desktop shell's non-admin token (`run_as_user`, `CreateProcessWithTokenW`; checked to run at Medium integrity), and the default browser through explorer.exe | control_window, main, core (`/api/browsers`, `/api/open_dashboard`) |
| `app/intel.py` | Group intel: `IntelLedger` (`intel.json`: who hit whom; `threats`, `is_foe`; kept one day), `clean_record` (remote records), `pretty_dest` (quantum destination ids to names). See [intel.md](intel.md) | Records from `AppState._intel`; `core.intel_remote`; snapshot `intel` |
| `app/mining.py` | Mining: `MiningData` (spawn data per location from `app/data/mining.json`, refreshed daily from GitHub; `place_for`, `decode`, `chart`, `find_ore`), OCR parsers (`parse_signature`, `parse_results`, `parse_cargo`), `MiningReader` (thread), `MiningLedger` (`mining.json`). See [mining.md](mining.md) | Started by core; `core.mining_info` feeds the snapshot; `/api/mining_places`, `/api/mining_decode`, `/api/mining_find` |
| `app/usercfg.py` | The game's `USER.cfg`: `UserCfg.info` / `save` edit only DataLink's marked block, back the file up, and read "Not Whitelisted ... IGNORING" from Game.log to show what applied. `CVARS` is the list on the card. See [usercfg.md](usercfg.md) | core: `/api/usercfg` (GET, POST) |
| `app/advisor.py` | PC advisor: `collect()` reads hardware and Windows settings, `evaluate()` turns them into suggestions, `open_target()` opens only whitelisted Windows pages. Changes nothing. See [pc-advisor.md](pc-advisor.md) | core: `/api/advisor`, `/api/advisor_scan`, `/api/advisor_open` |
| `app/gameperf.py` | Star Citizen settings advice: `parse_log` reads level summaries and render settings (resolution, upscaler, scale) from Game.log, `analyze` works out CPU / GPU / memory limits and suggests settings. See [pc-advisor.md](pc-advisor.md#star-citizen-settings) | advisor.scan |
| `app/phone.py` | `PhoneAccess`: the Ship tab on a paired phone (off by default). `lan_address()` (private addresses only), pairing codes (`new_code`, `pair`), paired phones (`device`, `remove`, `status`; only key hashes stored), `PHONE_GET` / `PHONE_POST` / `PHONE_SETTINGS` (what a phone may reach). `qr_svg` (segno) | core (`phone`, `phone_bootstrap`, `phone_action`), server (`PhoneServer`, `make_phone_handler`) |
| `app/static/obs.html`, `app/static/obs.js` | Stream overlays for an OBS Browser source (`?w=ship|vitals|flight|combat`); listen to `/events?overlay=1` and draw. [clips.md](clips.md#stream-overlays-appstaticobshtml-obsjs) |
| `app/features.py` | `FeatureMixin`: the glue in `Companion` for everything below | [industry.md](industry.md), [career.md](career.md) |
| `app/quantum.py`, `app/static/quantum.js` | The quantum planner: routes to a spot, around trouble, quiet spots; the map and the countdown | [quantum.md](quantum.md) |
| `app/planets.py`, `app/static/planets.js` | Planet maps: `PlanetData`, `Tracker` (position from heading and speed), `PlanetBook`, `daylight`, `show_location` | [planets.md](planets.md) |
| `app/items.py`, `app/ships.py` (`Loadout`), `app/static/you.js` | The You tab: your readings, your gear, your storage | [you.md](you.md) |
| `app/standing.py`, `app/static/standing.js` | Guild and faction ranks from your finished contracts | [standing.md](standing.md) |
| `app/crafting.py`, `app/trades.py` | Materials for the blueprints you picked and where to mine them; round trips and what your cargo runs earned | [industry.md](industry.md) |
| `app/snare.py` | Snare plans: where a Mantis covers a route, and which jumps paying cargo runs share. Positions and prices only | [quantum.md](quantum.md) |
| `app/memwatch.py`, `app/qtrange.py`, `app/backup.py` | The low memory warning; quantum range from your own jumps; backup and restore | [settings-and-data.md](settings-and-data.md) |
| `app/static/suggest.js` | The Shipyard's suggestions: the best next parts around the ones you keep, plain sums, no page | [shipyard.md](shipyard.md) |
| `app/static/power.js` | The Shipyard's power screen: plain sums, no page | [shipyard.md](shipyard.md) |
| `app/shipmind.py`, `app/static/shipvoice.js` | What a ship remembers and when it says so; the voice studio and playback | [ship-voice.md](ship-voice.md) |
| `app/studio.py`, `app/static/studio.js` | The voice studio: describe, write, render, share, and play finished files | [ship-voice.md](ship-voice.md) |
| `app/voicefit.py` | Keeps a studio voice the same person: pitch, cutting off the lead-in, choosing the best take | [ship-voice.md](ship-voice.md) |
| `app/static/voice-worker.js`, `say-words.js`, `melody.js` | The speech model, text to sounds, expressiveness | [ship-voice.md](ship-voice.md) |
| `app/school.py`, `app/static/school.js` | Your ghost, drills and medals | [flight-school.md](flight-school.md) |
| `app/industry.py`, `app/items.py` | Hauling plans, trade routes, timers, rock breaking; where your items are | [industry.md](industry.md) |
| `app/career.py`, `app/landings.py` | Career totals, explained problems, ship worth, death patterns; landing grades | [career.md](career.md) |
| `app/alerts.py`, `app/hud.py`, `app/voice.py` | What alerts may be saved; the text HUD; push-to-talk | [alerts.md](alerts.md), [voice.md](voice.md) |
| `app/mqtt.py`, `app/privacy.py` | Home hardware; streamer mode | [hardware.md](hardware.md) |
| `app/static/picker.js` | Search box for every `<select>` with more than five entries, outside Settings. Works by itself on new ones | [dashboard.md](dashboard.md) |
| `app/static/live.js`, `app/static/work.js` | Alerts, looks, languages, player links, the Board; the Industry, Career and Blueprints pages | plain scripts after `app.js`, using its helpers |
| `app/shipyard.py` | The Shipyard tab: `ShipData` (ships and parts from `app/data/ships.json`, built by `tools/update_ship_data.py` from the Star Citizen Wiki, refreshed daily from GitHub), `ShipBuilds` (`ship_builds.json`). The builder itself is `app/static/shipyard.js`. See [shipyard.md](shipyard.md). (Not `app/ships.py`, which is your ship history from the log) | core (`ships_info`, `ship_build_action`), server (`/api/ships_data`, `/api/ships_info`, `/api/ship_builds`) |
| `app/ai.py` | The Ask tab's optional AI: `AiPack` (pinned download with SHA-256 checks, status, remove, `file()` = what `/ai/...` may serve, `engine_config()` for WebLLM with SRI hashes); `search_help()` (BM25 over the player-facing docs, bundled in the exe); `mining_facts()` (the ore finder); `session_facts()` (the player's own numbers only); `build_brief()`. The model runs in `app/static/ai.js` + `ai-worker.js` (WebLLM, `vendor/web-llm.js`). Pinning: `tools/update_ai_models.py` -> `app/data/ai_models.json` | core (`ai_action`, `ai_brief`), server (`/api/ai`, `/api/ai_brief`, `/ai/<model>/resolve/main/<file>`) |
| `app/hits.py` | `HitReader.feed(t, hull, shields, faces)` -> ballistic / energy / hull hits and the shield face hit (`ship.hits`); `Trail` keeps the last 30 s; `death_clues(points, downed)` -> the death card's lines | telemetry (`TelemetryClient._hits`, `.death`, `info()["death"]`), recorder (`build_series` hits, fight `fire` / `side`) |
| `app/perfdiag.py` | `PerfDoctor`: `feed(perf)` with each frame's debug numbers (changed values only), `report()` -> verdict (server / network / pc / both), items with advice, 20 s averages. Thresholds in `RULES` | telemetry (`TelemetryClient.doctor`, `info()["diag"]`) |
| `app/recorder.py` | `FlightRecorder`: `feed(frame, in_game, has_events)` writes the telemetry frames (5 Hz + events) to `flights/<start>.sctm.gz` in the SDK capture format; `end()` per stream; `list()`, `series(id)` (via `build_series`: points a second, events, fights by re-running `FightWatcher`, hits), `delete()`, `export_shareable(id)` (a copy without the handle, balance, contract ids or server); `iter_messages()` reads a file even while it's being written | telemetry (`TelemetryClient.recorder`), core (`flights_list`, `flight`, `flight_action`) |
| `app/fights.py` | `FightWatcher`: fight clips from the telemetry. `feed(sample)` every frame; a burst of damage (or downed, or your gunfire) starts a fight, hits / heals / revives keep it going, quiet ends it -> `on_save`; long fights in parts; `on_mark` for recording chapters; `info()` (active, gunfire seen) | core (`fights`, `_telemetry_frame`), clips (`fight_save`, `mark`, `set_fight`) |
| `app/game_actions.py` | `GameActions`: the Ship tab's buttons -> the game's `TriggerGameAction` (5.0+). `list()` (what the game offers), `press(name)` (one tap, only listed actions, only when `ship_controls` is on). `SHIP_LAYOUTS`. **Only ever called from the dashboard's click** (CIG's terms; tests/test_tos_compliance.py) | core (`game_actions` / `game_action`), server (`POST /api/game_actions`, `/api/game_action`) |
| `app/telemetry.py` | Star Citizen's official game telemetry (5.0+, local gRPC on 127.0.0.1:2942): `TelemetryClient` (thread: stream, passphrase, reconnects; stops after a refused passphrase), `frame_view()` (frame -> small dict). Schema in `app/sctelemetry/` (CIG's, own licence). **Local only:** never feeds the group. See [telemetry.md](telemetry.md) | core starts it; feeds the dashboard (`tm` SSE, snapshot `telemetry`), `WalletLedger` (balance) and `Clips.telemetry_death` |
| `app/wallet.py` | Reads money off the screen: `read_bar` (mobiGlas balance), `read_center` (Fleet Manager claim fee, mobiGlas Landing prices), text parsers (`parse_balance`, `parse_fee`, `parse_price`), pure-Python image prep (`crop`, `prep`). `WalletReader` (thread) and `WalletLedger` (`wallet.json`) | Started by core; `AppState._on_asop_open` wakes it; `economy.wallet_costs` uses the ledger |

## Sharing and updates
| File | Owns |
|---|---|
| `app/party.py` | Group codes (`new_code`, `normalize_code`, `valid_code`), `GroupKeys` (scrypt → tag and key), `GroupNet` (envelope v2, presence, members), `RelayTransport` (a group's own relay), `ShareQueue` (deduplicating and batching), `Identity` (Ed25519 key), `Pins` (trust on first use) |
| `app/nostr.py` | `NostrTransport` (several public relays at once, de-duplicated), BIP-340 Schnorr in pure Python, `DEFAULT_RELAYS` |
| `app/update.py` | `Updater`: checks the public GitHub releases hourly, verifies the signed manifest and the exe hash, swaps the exe, and handles required updates. `restart_into()` |
| *(separate repo)* [DataLink-RelayServer](https://github.com/NoPaycheque/DataLink-RelayServer) | The self-hosted relay (`datalink_relay.py`) and its Cloudflare Worker version. It shares the wire protocol with `party.RelayTransport` |

## Tools and build
| File | Owns |
|---|---|
| `build.bat` | Installs requirements, makes sure the self-compiled launcher is used, runs the tests, writes version info, runs PyInstaller |
| `tools/build_bootloader.bat` | Rebuilds PyInstaller's launcher from source (VS 2022 C++ Build Tools) |
| `tools/check_bootloader.py` | Refuses to build with the stock launcher (antivirus false positives) |
| `tools/version_info.py` | Writes `build/version_info.txt`, the exe's version resource |
| `tools/probe_nostr_relays.py` | Checks which public Nostr relays forward our events. Run it before a release and update `nostr.DEFAULT_RELAYS` |
| `tools/release.py` | `genkey`, `publish`: signs, tags, pushes and creates the GitHub release with notes from CHANGELOG.md |
| `tests/test_parsers.py` | All tests: parser rules on real lines, state flows, ships, servers, updater, overlay helpers |
