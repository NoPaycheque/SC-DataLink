# Settings and stored data

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## Where things live
- **User data** goes in `%LOCALAPPDATA%\SCDataLink\` (`config.data_dir()`). It is moved over automatically from the folders of earlier names (`VerseLedger`, `SCCompanion`), once per PC. If the move fails because a file is in use, that run keeps using the old folder and tries again next start. The choice is made once per run (`config.data_dir`), so every part of the app uses the same folder.
- **To run a throwaway copy without touching the user's data**, point `LOCALAPPDATA` somewhere else (see [testing.md](testing.md)).

| Path | Written by | Holds |
|---|---|---|
| `settings.json` | `config.Settings` | Every setting (below). Written atomically, only when a value changes |
| `contacts.json` | `AppState.set_contact`, auto-hostiles | Friendly and hostile players: `{name: {status, origin, since}}` |
| `usercfg_backups/` | `UserCfg.save` (usercfg.py) | A copy of the game's USER.cfg before each change from Settings → Game settings (the newest 20) |
| `mining.json` | `MiningLedger` (mining.py) | Rocks you scanned `{scans: [...]}` (newest 2000), and the group mining log `{group: [...]}` (yours and your group's found / mined records, newest 5000). Not in any log: keep it |
| `intel.json` | `IntelLedger` (intel.py) | Group intel `{records: [...]}`: whose ships were hit by whom, yours and your group's, one day (`intel.KEEP_S`; newest 4000). See [intel.md](intel.md) |
| `ship_data.json` | `ShipData.refresh` | The latest Shipyard data from GitHub (`app/data/ships.json`), at most a day old. Used when newer than the bundled copy; safe to delete |
| `craft_data.json` | `CraftData.refresh` | The latest blueprint and mining data from GitHub; safe to delete |
| `voice\` | `AiPack` | The ship voice, if you downloaded it (120 MB). Remove it in Settings > Ship voice |
| `studio\\` | `Studio` | The voice studio: `voices\\` (yours: keep them), `shared\\`, `download\\` and `engine\\` (3 GB, can be downloaded again) |
| `shipmind.json` | `ShipMind` | Which remarks were said when, so they don't repeat. Safe to delete |
| `school.json` | `School` | Your medals and bests. Not in any log: keep it |
| `quantum.json` | `QuantumBook` | Your trouble areas and saved spots ([quantum.md](quantum.md)). Not in any log: keep it |
| `planet_maps.json` | `PlanetBook` | Your planet maps: squares flown over, visits, notes ([planets.md](planets.md)). Not in any log: keep it |
| `standing.json` | `Standing` | Reputation you typed in ([standing.md](standing.md)) |
| `craft_plan.json` | `CraftBook` | The blueprints you want to make and the materials you have |
| `qt_range.json` | `RangeBook` | How far a full quantum tank took each ship, from your last 7 jumps |
| `planet_data.json`, `standing_data.json` | `ShipData.refresh` | Newer copies of the bundled data. Safe to delete |
| `backups` (folder) | `backup.make` | Your backups. Copy them somewhere else |
| `restore-old` (folder) | `backup.unpack` | What a restore replaced. Safe to delete |
| `starmap_data.json` | `StarmapData` | A newer copy of the starmap positions. Safe to delete |
| `languages\` | `FeatureMixin.languages` | Your own translations ([languages.md](languages.md)) |
| `industry.json` | `Industry` | Your timers, cargo and savings goal. Not in any log: keep it |
| `landings.json`, `death_cards.json`, `moments.json` | `JsonLog` | Landing grades, death cards and marked moments. Not in any log: keep them |
| `uex_commodities.json`, `uex_items.json` | `UexPrices` | Cached community prices; safe to delete |
| `themes/` | the player | Your own looks ([themes.md](themes.md)) |
| `ship_builds.json` | `ShipBuilds` | Your saved Shipyard builds (at most 300): name, ship, the parts you changed. Not in any log: keep it |
| `mining_data.json` | `MiningData.refresh` | The latest spawn data from GitHub (`app/data/mining.json`), at most a day old. Used when newer than the bundled copy; safe to delete |
| `wallet.json` | `WalletLedger` (wallet.py) | Balance readings off the mobiGlas `[{ts, value, opened, first}]` and screens seen `[{ts, last, kind: claim_screen / claim_done / expedite / landing, vehicle, fee, location, prices}]`. Not in any log, so never rebuilt: keep it |
| `server_history.json` | `ServerHistory.save` | Per-`LogBackups`-file results: visits, errors, players, ships, prices. Dropped when `CACHE_VERSION` or the app version changes |
| `server_names.json` | `ServerNames` | Shard to pretty name, with source `user` or `screen`. A typed name always wins |
| `blueprints.jsonl` | `SessionStore.add_blueprint` | Every blueprint received, kept across runs |
| `sessions\<start time>\*.jsonl` | `SessionStore.write` | This run's events by category: `combat`, `economy`, `mining`, `perf`, `servers` and `session`. Only the newest `keep_sessions` folders are kept |
| `sessions\<start time>\captures\*.png` | `ScreenWatcher` | Death and injury screenshots |
| `flights\<start>.sctm.gz` | `FlightRecorder` (recorder.py) | The flight recorder: the game's telemetry frames (5 a second, plus every frame with an event, only in game) in the Star Citizen SDK's capture format, gzip-compressed; one file per game run. The oldest go above `tm_record_keep_mb`. Never shared |
| `flights\shareable\<start>-shareable.sctm.gz` | `FlightRecorder.export_shareable` | A copy of a recording made with **Save a copy to share**: no handle, aUEC balance, contract ids or server. Only made on a click, never deleted by the size limit; delete them yourself |
| `ai\<model>\` | `AiPack` (ai.py) | The Ask tab's AI model (about 880 MB), only after you click Download; Remove on the Ask tab deletes it. The browser also keeps a copy in its own storage, which Remove clears too |
| `flights\<start>.json` | `FlightRecorder.series` | The replay of a finished recording (one point a second, events, fights), so it opens at once next time. Safe to delete |
| `identity.json` | `party.Identity` | This install's Ed25519 signing key for shared sightings. **Never sent anywhere** |
| `party_peers.json` | `party.Pins` | Group members' public keys (trust on first use) |
| `updates\` | `Updater` | Downloads in progress |
| `app.log` | `main._setup_logging` | Debug log of this run. The previous run's is kept as `app.prev.log` |

## Backup
**Settings > General > Backup** puts your settings, voices, looks, builds, maps, notes and records in one zip in `backups`. The telemetry
passphrase, the MQTT password, your group code, paired phones and this PC's folders are left out (`backup.NEVER`), so enter those again
on a new PC. To restore, put the zip in that folder, click **Restore**, then close and start the app. It happens at the start, because the
running app would write its own files over them. Only file names on the list (`backup.FILES`, `backup.TREES`) are taken from a zip.

## Settings (`config.DEFAULT_SETTINGS`)
**To add a setting, add it to `DEFAULT_SETTINGS` with a comment.** Keys not listed there are dropped silently, both when loading and in `Settings.update`.

| Key | Default | Meaning |
|---|---|---|
| `port` | 3970 | Dashboard port. The next free one is used if it's busy |
| `version`, `custom_paths` | `LIVE`, [] | Which install to follow; extra install folders |
| `keep_sessions` | 10 | Session log folders to keep |
| `alert_sound`, `theme` | true, dark | Dashboard |
| `count_noncombat` | false | Scoreboard also counts collisions, self-destructs and the like |
| `screen_capture`, `capture_mode`, `capture_monitor` | true, game, 1 | Death and injury screenshots |
| `server_name_ocr` | true | Read server names off the connect dialog |
| `exec_anchor` | null | A moment the executive hangar doors opened (you clicked the top-bar timer); null = the shared community timing in `exechangar.py` |
| `clip_dir` | null | OBS's recording folder, as OBS reported it when connected (the clip browser lists it) |
| `obs_path`, `obs_autostart` | "", off | Which OBS the Clips tab starts ("" = the first found: the regular install before Steam's; only a found install is accepted) and whether to start it with SC DataLink while clips are on |
| `clips_on`, `clip_seconds`, `clip_quality`, `clip_hotkey`, `clip_on_death`, `clip_on_kill`, `clip_delay` | off, 60, "Small", "alt+f10", on, on, 12 | Clips through OBS ([clips.md](clips.md)). The hotkey is checked by `parse_hotkey`; length 10-600 s, delay 5-30 s |
| `browser` | "" | Exe path of the browser that opens the dashboard (one of `browsers.installed()`); "" = Windows' default. Anything else is refused by `update_settings` |
| `log_scope` | "all" | Which old logs (LogBackups) feed Servers and the Economy ranges: `all`, the newest `50`/`20`/`10`/`5` (by file time), `patch` (same `Branch:` major.minor as the followed install, e.g. 4.10) or `build` (same build number as in the file name). `ServerHistory.used_files()`; nothing is deleted |
| `mining_hq_quality` | 700 | A mined rock with an ore of this quality or better is a "quality rock" in the group's log, CSV and feed (0-1000; the Mining tab's slider) |
| `mining_tally_since` | "" | Start of the group mining tally (UTC ISO), set by "Start a new tally"; "" = the last 12 hours |
| `mining_ocr`, `mining_place` | true, "auto" | Read mining pings, rock scans and cargo off the screen; where you mine ("auto" = your last quantum jump, or a location slug) ([mining.md](mining.md)) |
| `telemetry_on` | true | Follow the game's telemetry (5.0+) when it's on in the game ([telemetry.md](telemetry.md)) |
| `telemetry_passphrase` | "" | The passphrase from the game's options. **A secret:** `Settings.public()` sends the dashboard `telemetry_passphrase_set` instead |
| `telemetry_port` | 2942 | The game's local services port |
| `ship_controls` | false | The Ship tab's Controls: buttons send game actions, one per click (game_actions.py). The game's *Game Telemetry Actions* must be on too |
| `fight_clips` | false | A clip of each fight, saved when it's over (fights.py) |
| `fight_foot_dmg` | 10 | % of your health lost within 3 s that starts a fight (2-80) |
| `fight_ship_hull` / `fight_ship_shields` | 5 / 30 | % hull or shields lost within 3 s that starts a ship fight |
| `fight_quiet_foot` / `fight_quiet_ship` | 15 / 20 | Seconds of nothing happening before a fight is over and saved |
| `fight_gap` | 2 | Minutes between fight clips at least (0 = no limit) |
| `fight_gunfire` | true | Your own gunfire starts a fight too (experimental) |
| `fight_markers` | true | Chapter markers in a running OBS recording, and a `.markers.txt` next to it |
| `phone_access` | false | The Ship tab on paired phones over the home network (phone.py) |
| `tm_notices` | true | Pop-ups for contract, objective, CrimeStat, location and armistice changes (telemetry) |
| `tm_notice_sound` | false | ...with a short chime |
| `tm_voice` | false | Say pop-ups, fuel and ground warnings out loud (the browser's speech) |
| `alerts`, `callout_limits` | [], {} | The player's own alerts and changed callout limits ([alerts.md](alerts.md)) |
| `streamer_mode` | false | Hide the handle, group code, servers and money from pages and overlays |
| `voice_control`, `voice_key`, `voice_phrases` | false, "ctrl+space", {} | Push-to-talk commands ([voice.md](voice.md)) |
| `hud_on`, `hud_items`, `hud_corner`, `hud_size` | false, ... | The text HUD over the game |
| `mqtt_on`, `mqtt_host`, `mqtt_port`, `mqtt_user`, `mqtt_password` | false, ... | Readings for home hardware ([hardware.md](hardware.md)). The password is a secret like the passphrase |
| `language` | "en" | The dashboard's language ([languages.md](languages.md)) |
| `tm_voice_land` | true | With `tm_voice`: landing callouts (height on the way down, check gear, sink rate, touchdown) |
| `tm_voice_combat` | true | With `tm_voice`: shields low / down, hull at fifty percent / critical, missile, shields powered off |
| `ship_talk`, `ship_talk_how`, `ship_talk_you` | false, "normal", "Captain" | Your ship talks to you; how often (rare, normal, chatty); what it calls you ([ship-voice.md](ship-voice.md)) |
| `planet_track` | false | Fill in the planet maps while you fly (opt-in, this PC only) |
| `mem_watch` | true | Warn before the game runs out of memory |
| `ship_voice_default` | "" | The studio voice of every ship without its own |
| `ship_voices`, `ship_voice_all` | {}, true | Each ship's voice; use it for the built-in callouts too |
| `tm_voice_qt` | true | With `tm_voice`: quantum ready, arriving, quantum travel complete |
| `tm_land_view` | true | The Ship tab leads with height, descent rate and gear below 150 m |
| `tm_gpws` | true | Ground warning: TERRAIN / PULL UP from radar altitude and sink rate |
| `tm_record` | false | The flight recorder (Replay tab). Opt-in: CIG's terms say to process only what the player chose |
| `tm_record_keep_mb` | 1000 | The flight recorder's size limit (100-20000 MB) |
| `phone_devices` | [] | Paired phones: `{id, hash, name, added, seen}`. Only a hash of each phone's key. Never sent to any page; only pairing adds one |
| `ship_layouts` | {} | `{layout: [action names]}` for the Controls (layouts: always, scm, nav, landing, quantum, mining, salvage, scanning). Missing layouts use the built-in buttons |
| `wallet_ocr` | true | Read the balance off the mobiGlas, and claim fees and landing prices off the screen (`WalletReader`) |
| `window_pos` | null | Control window `[x, y]`, saved on close |
| `rtss_close_on_exit`, `rtss_prompted` | true, false | RivaTuner |
| `group_code` | null | Shared-sightings group code. `""` means no group; `null` means never set (copied once from `update_code` on first start) |
| `party_share` | true | Share with the group. "share with my group" on the Group tab |
| `nostr_relays` | null | Public Nostr relays to use. `null` means `nostr.DEFAULT_RELAYS` |
| `relay_url` | "" | The group's own relay (overrides Nostr), set by joining with a Relay address (Group tab → Join a group) |
| `update_code` | "" | Left over from earlier versions; only read once, to seed `group_code` |
| `crew` | [] | Unused since group rooms; kept so old files load |
| `fps_overlay`, `overlay_*` | false, ... | FPS counter (see [fps-and-overlay.md](fps-and-overlay.md)) |
| `overlay_panel_open` | false | Control window: FPS options expanded |
| `perf_live`, `perf_log_fps` | true, true | Send CPU, RAM and FPS readings to the dashboard |
