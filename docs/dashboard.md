# Dashboard (local web UI)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

The dashboard is served by `app/server.py` on `http://127.0.0.1:3970/`. If that port is busy it uses the first free one up to 3979, so a second copy of the app silently ends up on 3971. Static files are `app/static/{index.html,app.js,style.css}`, bundled in the exe. There's no build step and no framework: plain JS with template strings.

## Routes
| Route | What |
|---|---|
| `GET /` | `index.html` |
| `GET /static/<file>` | JS and CSS |
| (all) | `server.request_allowed`: Host must be 127.0.0.1 / localhost; a POST must be JSON and not from another site. Otherwise 403 |
| `GET /events` | SSE stream (below) |
| `GET /captures/<name>.png` | Screenshots from this session (death and injury captures) |
| `GET /api/health` | `Companion.health()`. The control window polls this every 3 s |
| `GET /api/bootstrap` | Same as the SSE bootstrap. `/?static` renders once from it (for screenshots) |
| `GET /api/installs` | Star Citizen installs found |
| `POST /api/game_actions` | `Companion.game_actions()`: the actions the game offers (asking sends none) |
| `POST /api/phone` | `Companion.phone_action(action, id)`: `status`, `pair` (a new one-time QR code), `remove`, `remove_all`. PC only |
| (phone server) | Paired phones only (`app/phone.py`): on the PC's private address, same port if free. `/pair?c=` sets the phone's key; then only `/`, `/static/*`, `/api/bootstrap` (phone version), `/events` (`tm` + `phone`), `POST /api/game_action(s)`. Everything else 403 (`server.phone_request_allowed`) |
| `POST /api/game_action` | `Companion.game_action(action)`: **one** game action, from a click on the Ship tab's Controls only |
| `POST /api/settings` | `Companion.update_settings(body)`. `fps_overlay` is handed to the control window instead (see below) |
| `POST /api/contact` | Mark a player friendly, hostile or reset |
| `POST /api/payout` | Type in a contract payout |
| `POST /api/server_name` | Name or rename a server |
| `POST /api/version` | Switch LIVE, PTU and the rest |
| `POST /api/update_check`, `/api/update_install` | Updater |
| `POST /api/party_forget` | Trust a group member's new key |
| `POST /api/group` | `{action: create\|join\|leave\|retry, code?, relay?}`, handled by `Companion.group_action` |
| `GET /api/economy` | The Economy tab's own range: `?range=session\|today\|7\|30\|all` or `?from=YYYY-MM-DD&to=YYYY-MM-DD`. Handled by `Companion.economy`, which runs `economy.summarize` over the indexed logs. It's separate from the History range |
| `POST /api/history` | `{from, to}` (local `YYYY-MM-DD`, inclusive) loads that range from the old logs; `{live: true}` goes back to the last session. See *History range* below |
| `POST /api/test_capture` | One test screenshot plus OCR |
| `POST /api/open_folder` | Open the session or data folder in Explorer |

## SSE stream (`/events`)
Each open tab gets a `Broadcaster` queue of up to 4000 messages; a tab that falls that far behind is dropped. Event types:

| Event | When | Payload | Client does |
|---|---|---|---|
| `bootstrap` | On connect, after replay finishes, after a version switch | `{app, state, feed, raw, samples, health, installs}` | Replaces everything. A different `app.version` from the one loaded means the app was updated, so the page reloads |
| `state` | `StatePusher`, at most every 0.5 s, **only when `AppState.dirty`** | `AppState.snapshot()` | `S = data`, then re-renders the active tab |
| `event` | Each new feed item (live only) | one feed item `{ts, cat, kind, title, sev, alert, detail?}` | Appends to the feed; toast and beep for alerts |
| `raw` | Each batch of new log lines (live only) | list of strings | Settings → Raw log |
| `tm` | Game telemetry (telemetry.py), at most every 0.5 s while it changes (0.25 s while you're in a ship), never during replay | `TelemetryClient.info()`: `{status, live, view}` | `S.telemetry = data`; `shipTrack()` keeps the last 10 s of hull / shields; redraws only the Overview telemetry card, the Ship tab or the telemetry settings status. The Ship tab also redraws once a second (through `html()`, so only when something changed) for its "lost in the last 10 s" line |
| `sample` | Every 2 s while the game runs and `perf_live` is on | `{t, cpu, ram_mb, fps?, shown_fps?}` | Appends to `samples` (up to 1800); perf "now" numbers and status pill |

## Performance rules (important)
The dashboard usually sits on a second monitor next to the game, and it once cost the user frame rate (fixed in 0.13.10). Keep it cheap:

1. **Keep growing or bulky data out of `snapshot()`.** The full snapshot is re-sent on every change. Send it once in `bootstrap` and append with a small event, the way `samples` works.
2. **Don't mark the state dirty for things that change constantly** (CPU, RAM, FPS). Only log events and user actions should trigger a full push.
3. **Write HTML with `html(el, s)`, not `el.innerHTML = s`.** `html()` skips the write when nothing changed. Rewriting identical HTML still costs layout and paint.
4. **Throttle charts.** They redraw at most every `CHART_EVERY_MS` (5 s), downsampled with `thin()` to about one point per 2 px. Set `lastChart = 0` to force a redraw (tab switch, resize, theme).
5. **Don't render while hidden.** Handlers check `visible()`; `visibilitychange` catches up.
6. In the control window, `_set()` skips unchanged labels. Keep Tk updates to changes only.

## Snapshot keys (`AppState.snapshot()`)
| Key | Contents |
|---|---|
| `me`, `shard`, `location`, `game` | Session basics |
| `counts`, `my` | Event counts, and your tallies (kills, deaths, downs and so on) |
| `combat` | `{kills, scoreboard, ships, deaths}` |
| `ships` | `{current}`: the ship you're in, for the status bar. (The Ships tab was removed in 0.17.0: what players fly is on their Sightings card with `flies`, `killed_me`, `disabled_me`; your ships' losses and claims are `ships` in `/api/economy`) |
| `exec_hangar` | `{anchor, open_ms, close_ms, cycle_ms, synced_by_you}`: the top bar's executive hangar countdown, run in the page (`exechangar.py`) |
| `rocks_seen` | `[{rock, kind (hand / ROC / ship), n, first, last, places: [[place, count]]}]` (max 40): rocks the log named near you this session |
| `economy`, `blueprints` | Money, contracts and blueprints |
| `perf` | `{system, levels}`. No samples (see above) |
| `mining` | `core.mining_info`: status, location and its signature chart, the last ping decoded, the last rock scanned, cargo, your scans here (bounded). The location list is fetched once from `/api/mining_places` |
| `servers` | `{current, today, since, scan_status, named}`. Only today / this session (see below) |
| `party`, `update` | Group status (`state`, `connection`, `members`, `mode`, `relays`), updater status |
| `settings`, `default_nostr_relays` | All settings; the built-in relay list (Group tab placeholder) |
| `history` | `null` (last session, live), or `{from, to, status, files, done, loading}` while a range is shown |

**"Today / this session"** (`ServerHistory.window_start`) counts visits since the earlier of:
- local midnight;
- the start of the current gaming session, meaning visits with no break of `SESSION_GAP` (4 h) or more.

A session that runs past midnight still remembers the servers from before midnight. When you're not on a server, the window is seen from the end of your **last** session in the current Game.log, so right after launch the Servers tab still shows it.

## History range (Settings → History & old logs)
By default the session stats show the **last session**: the current `Game.log`, replayed on start and then followed live. To look further back:
- **Load:** `POST /api/history {from, to}` calls `Companion.load_history`. It stops the tailer, then a background thread (`_load_history`):
  1. picks the logs that overlap the range (`log_files_info`: every LogBackups file plus Game.log, each spanning its first timestamp to its last change);
  2. resets the state and feeds them oldest first;
  3. keeps only events inside the range, plus `login`/`nickname`, so you know who you are.
- **What it doesn't touch:** events go in with `replay=True` (no alerts, sharing or screenshots) and `record=False`, so nothing is written into this run's session logs.
- **Servers tab:** shows the range (`ServerHistory.view_range`).
- **Progress:** in `history.status`, which shows in a banner on every tab. State pushes are allowed while loading.
- **Back to live:** `POST /api/history {live: true}` calls `back_to_live()`, which restarts the tailer on Game.log. A restart of the app is always "last session".
- **Speed, on real logs:** a day takes about 0.2 s and a week about 0.6 s. The largest single log seen (578 MB, 9.3M lines) takes about 13 s.

Each Sightings player is `{name, status, auto, manual, first_seen, last_seen, count, sources, events, org, via, active, flies}`.

When you add a key, keep it bounded: deques with `maxlen`, or `[-N:]` slices.

## Tabs and their render functions
Group `renderGroup` (+ `renderThreats`, `renderGroupBadge` on every render), Overview `renderOverview` + `renderFeed`, Combat `renderCombat`: sub-tabs Overview (`renderCombatLatest`, `renderScoreboard`), Deaths & downs (`renderDeaths`) and Ship log (`renderKillLog`), plus `renderCombatStats` in the bar, Servers `renderServers`, Economy `renderEconomy` (sub-tabs Overview / Ships & costs / Purchases & transfers / Contracts, `initSubtabs`), Blueprints `renderBlueprints`, Mining `renderMining` (sub-tabs Live / Group tally / This location / Ore finder, switched by `initSubtabs` - every panel keeps its ids and is filled whether or not it's showing), Clips `renderClips` (+ `renderClipBrowser`: the recent clips grid, re-read via `/api/clips_list` when a clip is saved), Settings `renderSettings`. `render()` only renders what's **on screen**.

**Long dropdowns** (`picker.js`): write a normal `<select>` and listen for `change`. With more than five entries, outside `#tab-settings`, it's shown as a search field like the Shipyard's ship finder. The select stays on the page, hidden, and both follow each other. The field gets the select's id plus `-pick`, and the class `pick-in`: use those for its width. If the page redraws the select while its list is open, the list moves to the new one.

**Settings > General** shows one `.set-pane` at a time (`showSettings` in `app.js`). One setting is one `.set` line: name and a short explanation on the left, the control on the right. A new section needs a pane and a button in `#set-nav`; the search box finds it by its text.

**Settings has sub-tabs** (0.17.5): General, History & old logs, Game settings (USER.cfg, loaded from `/api/usercfg` when opened), Performance, PC advisor (0.19.9, the last scan from `/api/advisor`), Raw log. `view()` is what's on screen: the active tab, or for Settings its sub-tab (`settingsSub`, kept in localStorage `scc-sub`). Render checks use `view()`: Performance `renderPerf` (+ `renderPerfOptions`) when it's `"perf"`, Raw `renderRaw` when it's `"raw"`, `renderSettings` for `"general"` / `"history"`. `showTab("perf")` / `showTab("raw")` still work and open the sub-tab; a saved old tab name is moved over on load.

**Top bar:** the **Save clip** button (`#top-clip`) shows only while OBS's replay buffer runs (`S.clips.buffer_on`, set in `renderStatus`) and does what the Clips tab's button does.

## Settings changed from the page
`saveSettings({key: value})` posts to `/api/settings`. Only keys in `config.DEFAULT_SETTINGS` are kept, and the next `state` push carries the new values back.

The FPS counter is special: the control window owns the overlay (Tk is not thread-safe). The API sets `Companion.overlay_request`, and `ControlWindow.refresh()` applies it within about 1 s.

## Themes
Two choices: colours (`data-theme` = `dark`, `oled`, `light`, `localStorage["scc-theme"]`) and look (`data-skin`,
`localStorage["scc-skin"]`). [themes.md](themes.md) lists every setting. New CSS uses those, never fixed colours.
