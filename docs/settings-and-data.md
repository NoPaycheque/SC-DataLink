# Settings and stored data

## Where things live
- **User data** goes in `%LOCALAPPDATA%\SCDataLink\` (`config.data_dir()`). It is moved over automatically from the folders of earlier names (`VerseLedger`, `SCCompanion`), once per PC. If the move fails because a file is in use, that run keeps using the old folder and tries again next start. The choice is made once per run (`config.data_dir`), so every part of the app uses the same folder.
- **To run a throwaway copy without touching the user's data**, point `LOCALAPPDATA` somewhere else (see [testing.md](testing.md)).

| Path | Written by | Holds |
|---|---|---|
| `settings.json` | `config.Settings` | Every setting (below). Written atomically, only when a value changes |
| `contacts.json` | `AppState.set_contact`, auto-hostiles | Friendly and hostile players: `{name: {status, origin, since}}` |
| `wallet.json` | `WalletLedger` (wallet.py) | Balance readings off the mobiGlas `[{ts, value, opened, first}]` and screens seen `[{ts, last, kind: claim_screen / claim_done / expedite / landing, vehicle, fee, location, prices}]`. Not in any log, so never rebuilt: keep it |
| `server_history.json` | `ServerHistory.save` | Per-`LogBackups`-file results: visits, errors, players, ships, prices. Dropped when `CACHE_VERSION` or the app version changes |
| `server_names.json` | `ServerNames` | Shard to pretty name, with source `user` or `screen`. A typed name always wins |
| `orgs.json` | `OrgLookup` | RSI org lookups, 7-day cache |
| `blueprints.jsonl` | `SessionStore.add_blueprint` | Every blueprint received, kept across runs |
| `sessions\<start time>\*.jsonl` | `SessionStore.write` | This run's events by category: `combat`, `economy`, `mining`, `perf`, `servers` and `session`. Only the newest `keep_sessions` folders are kept |
| `sessions\<start time>\captures\*.png` | `ScreenWatcher` | Death and injury screenshots |
| `identity.json` | `party.Identity` | This install's Ed25519 signing key for shared ESP. **Never sent anywhere** |
| `party_peers.json` | `party.Pins` | Group members' public keys (trust on first use) |
| `updates\` | `Updater` | Downloads in progress |
| `app.log` | `main._setup_logging` | Debug log, overwritten each run |

## Settings (`config.DEFAULT_SETTINGS`)
**To add a setting, add it to `DEFAULT_SETTINGS` with a comment.** Keys not listed there are dropped silently, both when loading and in `Settings.update`.

| Key | Default | Meaning |
|---|---|---|
| `port` | 3970 | Dashboard port. The next free one is used if it's busy |
| `version`, `custom_paths` | `LIVE`, [] | Which install to follow; extra install folders |
| `keep_sessions` | 10 | Session log folders to keep |
| `esp_active_minutes` | 15 | How long a player counts as "nearby now" |
| `alert_sound`, `theme` | true, dark | Dashboard |
| `count_noncombat` | false | Scoreboard also counts collisions, self-destructs and the like |
| `org_lookup` | true | Look up RSI orgs |
| `flyer_min_fights`, `flyer_min_days` | 2, 3 | Frequent-flyer thresholds |
| `screen_capture`, `capture_mode`, `capture_monitor` | true, game, 1 | Death and injury screenshots |
| `server_name_ocr` | true | Read server names off the connect dialog |
| `browser` | "" | Exe path of the browser that opens the dashboard (one of `browsers.installed()`); "" = Windows' default. Anything else is refused by `update_settings` |
| `log_scope` | "all" | Which old logs (LogBackups) feed Frequent Flyers, Servers and the Economy ranges: `all`, the newest `50`/`20`/`10`/`5` (by file time), `patch` (same `Branch:` major.minor as the followed install, e.g. 4.10) or `build` (same build number as in the file name). `ServerHistory.used_files()`; nothing is deleted |
| `wallet_ocr` | true | Read the balance off the mobiGlas, and claim fees and landing prices off the screen (`WalletReader`) |
| `window_pos` | null | Control window `[x, y]`, saved on close |
| `rtss_close_on_exit`, `rtss_prompted` | true, false | RivaTuner |
| `group_code` | null | Shared-ESP group code. `""` means no group; `null` means never set (copied once from `update_code` on first start) |
| `party_share` | true | Share with the group. "share with my group" on the Group tab |
| `nostr_relays` | null | Public Nostr relays to use. `null` means `nostr.DEFAULT_RELAYS` |
| `relay_url` | "" | The group's own relay (overrides Nostr), set by joining with a Relay address (Group tab → Join a group) |
| `update_code` | "" | Left over from earlier versions; only read once, to seed `group_code` |
| `crew` | [] | Unused since group rooms; kept so old files load |
| `fps_overlay`, `overlay_*` | false, ... | FPS counter (see [fps-and-overlay.md](fps-and-overlay.md)) |
| `overlay_panel_open` | false | Control window: FPS options expanded |
| `perf_live`, `perf_log_fps` | true, true | Send CPU, RAM and FPS readings to the dashboard |
