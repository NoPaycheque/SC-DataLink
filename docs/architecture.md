# Architecture

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## One process, many threads
`run.py` → `app/main.py:main()` builds one `Companion` (`app/core.py`), starts it, then runs the Tk `ControlWindow` on the main thread. **When the control window closes, `Companion.stop()` runs and the process calls `os._exit(0)`.** Nothing is left behind: PresentMon sits in a kill-on-close job object, and RivaTuner is stopped if `rtss_close_on_exit` is on.

| Thread | Class (file) | Job |
|---|---|---|
| main (Tk) | `ControlWindow` (control_window.py) | Status window. Refreshes once a second from `Companion.health()`. Owns the FPS overlay window |
| `LogTailer` | `LogTailer` (tailer.py) | Polls `Game.log` every 0.5 s and hands new complete lines to `Companion._on_lines` |
| `StatePusher` | `Companion._push_loop` (core.py) | Every 0.5 s: if the state is dirty, sends one full snapshot to the dashboards. Also runs the hourly update check and the daily RTSS check, and flushes session logs every 5 s |
| HTTP server | `DashboardServer` (server.py) | stdlib `ThreadingHTTPServer`: static files, JSON API, the SSE stream (one thread per open tab) |
| `ProcessMonitor` | procmon.py | Every 2 s: is `StarCitizen.exe` running, plus its CPU and RAM |
| `PartyLoop` / `GroupNet` / `Nostr <url>` | core.py / party.py / nostr.py | Shared group sightings: one WebSocket per public Nostr relay (or one to the group's own relay) |
| `BackupScan` | `ServerHistory.scan_backups` (servers.py) | Reads every `LogBackups` file once at start (cached) for servers, players, ships and prices |
| `ScreenWatcher` | screen.py | Screenshot and OCR when you're downed, injured or killed |
| `ServerNameReader` | screen.py | At the main menu: OCRs the "Connecting to <name>." dialog |
| `WalletReader` | wallet.py | Every 1.5 s while the game is in front: OCRs the mobiGlas bottom bar for your balance. While the mobiGlas is open, and for 2 minutes after a Fleet Manager terminal opens, it also reads the middle of the screen (claim fee, landing prices). Saves to `wallet.json` |
| PresentMon reader | `FrameMonitor` (fps.py) | Only while the FPS counter is on: reads PresentMon's CSV output |

All parsed state lives in **one** `AppState` (state.py), guarded by `AppState.lock` (an RLock). Anything that reads or changes the state takes that lock.

## How a log line reaches the dashboard
```
Game.log ──LogTailer──> Companion._on_lines(lines, replay)
                           │  for each line: LineParser.feed(line) -> [event dicts]      (app/parsers)
                           │  for each event: AppState.apply(event, replay) -> [feed items]
                           │        ├─ dispatches to AppState._on_<event type>()
                           │        ├─ ServerHistory.feed_live(event)  (server visits/errors)
                           │        ├─ SessionStore.write(event)       (this run's jsonl logs)
                           │        └─ sets AppState.dirty = True
                           └─ live only: Broadcaster.send("raw", lines) and send("event", item) per feed item
StatePusher (every 0.5 s): if dirty and a tab is open -> Broadcaster.send("state", AppState.snapshot())
Browser (app/static/app.js): EventSource("/events") -> re-renders the active tab
```

- **Replay vs live.**
  - At start, the tailer reads the existing `Game.log` from the beginning (`replay=True`). Alerts, sounds, sharing and screenshots are skipped during replay.
  - When replay finishes, `replay_done` sends a full `bootstrap` to every tab.
  - After that, new lines are processed live.
- **Game restart.** A new `Game.log` is detected by its creation time, and the parser and state are reset.
- **Event shape.** Every event dict has:
  - `type`: chooses the `_on_<type>` handler;
  - `cat`: chooses the session log file and the feed filter;
  - `ts`: ISO UTC string from the line's timestamp.

  Everything else depends on the rule.

## History vs this session
There are two kinds of data:
1. **This session.** Built live from the current `Game.log` into `AppState`. Reset when the game restarts.
2. **All history.** `ServerHistory` (servers.py) reads every `LogBackups\*.log` once. It caches per-file results in `server_history.json`, and drops that cache whenever `CACHE_VERSION` or the app version changes. Those results feed:
   - the Servers tab,
   - per-player encounter history (`players.EncounterBuilder`; no longer shown since 0.19.8),
   - your ships (`ships.ShipBuilder`),
   - prices (`ships.PriceBook`).

   The live log is fed through the same builders too (`feed_live`), so history plus now is merged in one place.

## Shutdown order (`Companion.stop`)
1. Set the stop event; every thread waits on it.
2. Stop PresentMon.
3. Stop RTSS if the setting says so.
4. Stop the party connection.
5. Close the SSE streams and the HTTP server.
6. Flush and close the session logs.
7. Save the server history.

`main.shutdown` adds a 2 s `os._exit` timer as a last resort.

## Elevation
The exe is built with `--uac-admin`, because PresentMon's ETW frame-timing session needs admin. `control_window.open_url` opens the dashboard through `explorer.exe` so the browser runs **non-elevated**.
