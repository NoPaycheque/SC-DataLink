# Clips (OBS replay buffer)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

SC DataLink saves game clips through **OBS Studio**'s replay buffer. OBS keeps the last N seconds in memory, and
saving writes them to a file. OBS does the hard parts: hardware encoding (NVENC / AMF / Quick Sync), game and mic
sound, and quality. SC DataLink tells it when to save, and names the file after what happened.

## For players
1. **Install OBS Studio** (obsproject.com or Steam) and start it. It can stay minimised while you play.
2. **In OBS, once:** Tools -> WebSocket Server Settings -> tick **Enable WebSocket server**. You don't need to copy
   the password: SC DataLink reads it from OBS's own settings.
3. **In the dashboard:** Settings -> Clips -> tick **keep a replay buffer running**.

Then:
- **Starting OBS:** the Clips settings have a **Start OBS** button and **start OBS automatically with SC DataLink**.
  Both start it minimised to the tray. With several copies installed (the regular one from obsproject.com and the
  Steam one), the regular install is used unless you pick another under **Which OBS**. SC DataLink never closes
  OBS: OBS's game capture hooks into the game too, and closing such tools mid-game has crashed it before.
- **Recent clips browser** (Clips tab): the newest videos in OBS's recording folder, newest first, playable right in
  the page (mp4 / mov / webm; OBS's default .mkv can't play in a browser, so those get a warning and "Show in folder"), with search, "Show in folder" per clip and
  **Open clips folder** in the bar. The folder is what OBS reports when connected (`GetRecordDirectory`, kept as the
  `clip_dir` setting), else read from OBS's own config (`obs_record_dir`: the current profile's basic.ini).
- **The Save clip button in the small SC DataLink window** saves a clip without finding the dashboard tab. It's
  greyed out, with the reason, while clips are off or OBS isn't recording.
- **The hotkey** (default **Alt+F10**, Windows) saves the last N seconds, whenever something looked good.
  OBS's own hotkeys don't work inside Star Citizen, because the game runs as administrator and OBS doesn't. You
  don't need them: SC DataLink's hotkey works in game and tells OBS to save.
- **Automatic clips:** when you die, lose a ship or destroy one, a clip is saved **12 seconds later** (5-30, your
  choice), so it holds the lead-up and the aftermath.
  - **On-foot deaths are saved at once.** The game writes nothing when you die on foot: the only line (the corpse
    burst) comes about 2 s before you respawn. So that clip ends at your respawn, and holds your death only if you
    respawned within the clip length. If you wait on the death screen, use a longer clip (90-120 s).
  - A fight with several events becomes **one** clip. Each new event pushes the save back, but never more than 40 s
    after the first one, so the first event is still inside a 60 s clip.
- **Fight clips** (Clips tab > *Fight clips*, off by default; needs the game's telemetry, Star Citizen 5.0+):
  - A fight **starts** on a burst of damage: your health drops by the on-foot slider (default 10 %) within 3 s, or in a
    ship the hull (5 %) or shields (30 %) drop that much; being downed; your own gunfire (experimental, below).
  - It **keeps going** while something happens: another hit, healing (a medgun or medpen raises your health), being
    revived, the "taking hits" or missile warning, your gunfire. It's **over** after the quiet slider (15 s on foot,
    20 s in a ship) with nothing happening, and the clip is saved then. Dying ends it without a fight clip: the death
    clip holds it. A kill or a down during a fight goes into the fight clip's name instead of a clip of its own.
  - **Clip length can't vary:** OBS's replay buffer always saves its whole length. What a fight changes is when it's
    saved. A fight longer than the clip length minus 10 s is saved in parts ("part 2"), so use 120-180 s for long fights.
  - **At most one fight clip every N minutes** (slider, 0 = no limit).
  - **Your own gunfire** comes from the telemetry's controller-rumble value (`force_feedback.gunfire`). Whether it moves
    for hand-held guns isn't known yet; the card shows the highest value it saw this run, on foot and in a ship.
  - **Recording markers:** while OBS records (you start it in OBS), each fight gets a chapter marker
    (`CreateRecordChapter`: OBS 30.2+, Recording Format "Hybrid MP4"), and when the recording stops, a
    `<video>.markers.txt` with each fight's time in it is saved next to the video. Without chapter support the time
    is still kept.
- **Names:** clips are renamed after what happened, e.g. `2026-12-12 13-05-41 Killed by SomePirate.mp4`. They stay
  in OBS's recording folder (OBS: Settings -> Output -> Recording Path).
- **Length** (default 60 s) and **quality** are set from the dashboard. They're applied to OBS's **Simple** output mode
  (OBS: Settings -> Output -> Output Mode). In **Advanced** mode, quality stays as set in OBS; only the length is
  changed.
- **Linux:** the same works, except the global hotkey. Set one in OBS instead: Settings -> Hotkeys -> "Save Replay".

## Stream overlays (app/static/obs.html, obs.js)
For streamers: four see-through overlays for an OBS **Browser** source, listed with Copy buttons on the Clips tab:
`/static/obs.html?w=ship` (hull, shields, shield faces, missile warning), `?w=vitals` (health, oxygen, water, food),
`?w=flight` (speed, height above the ground, G, fuel, quantum) and `?w=combat` (your latest deaths and kills from the log,
as on the Combat tab: other people's fights are never in the feed). `&bare` drops the dark panel, `&solid` gives a dark
page for previewing in a browser.

- They read the app's own SSE stream as `/events?overlay=1`. `Broadcaster.tabs` leaves overlays out, so an OBS
  overlay left running doesn't stop the app opening the dashboard at start, or make the control window think a tab is
  open. `Broadcaster.count` still includes them, so the telemetry is pushed while only an overlay listens.
- Display only, like the rest of the dashboard: nothing in `obs.js` posts anything. What OBS streams is the player's
  choice; the telemetry itself never leaves the PC through SC DataLink.

## For developers (app/clips.py)
- **Finding OBS** (`find_obs_installs`, Windows): `Program Files\obs-studio` (all Program Files folders, and
  `%LOCALAPPDATA%\Programs`), the registry (`HKLM\SOFTWARE\OBS Studio` default value, and every "OBS Studio" uninstall
  entry's InstallLocation / DisplayIcon / UninstallString) and every Steam library (`libraryfolders.vdf`). Deduplicated,
  regular installs before Steam's. Note: when a Steam copy exists, the regular installer reuses its folder (it reads
  the registry), so both can be the same files. `pick_obs` uses the `obs_path` setting if that install still exists.
- **Serving clips** (`server._clipfile`, `GET /clipfile/<name>`): only a plain file name inside the clips folder
  (`clips.video_path` refuses paths, `..`, hidden files and non-video extensions), streamed in 1 MB pieces with HTTP
  range support so the player can seek in big files. `GET /api/clips_list`, `POST /api/clips_open {name?}` (Explorer,
  with the clip selected).
- **Starting OBS** (`launch_obs`): `obs64.exe --minimize-to-tray --disable-shutdown-check`, with the working folder set to
  its `bin\64bit` (OBS won't start from another folder). The process scan is cached for 5 s, the install scan for 60 s.
- **obs-websocket v5:**
  - Hello (op 0) -> Identify (op 1) with `auth_string()`, which is base64(sha256(base64(sha256(password + salt)) + challenge)) and is tested against the protocol docs' example -> Identified (op 2).
  - Requests are op 6, responses op 7, events op 5. Subscribed to `Outputs` (1 << 6) for `ReplayBufferSaved` and `ReplayBufferStateChanged`.
- **Port and password** come from `%APPDATA%\obs-studio\plugin_config\obs-websocket\config.json` (Linux:
  `~/.config/obs-studio/...`). SC DataLink never writes OBS's files.
- **The `Clips` thread owns the connection.** Saves from the hotkey, the API and automatic clips go through its queue.
  It checks the replay buffer every 5 s and restarts it if it was stopped while clips are on.
- **Settings it sets** (`SetProfileParameter`): `RecRB=true`, `RecRBTime` = clip length, and in Simple mode
  `RecQuality` (Stream / Small / HQ / Lossless). The buffer is restarted so they apply.
- **Renaming:** each save we ask for queues its reason, and the next `ReplayBufferSaved` takes it. A save made in
  OBS itself has no reason and keeps OBS's name.
- **The hotkey reads the keyboard state every 20 ms** (`GetAsyncKeyState`, in `Hotkey`). It runs only while clips are
  on, and restarts when the hotkey changes. `parse_hotkey` takes "alt+f10", "ctrl+shift+s", "f9".
  - **Why not RegisterHotKey or OBS's hotkeys:** neither fires inside Star Citizen. The game reads the keyboard
    through raw input, and **it runs as administrator**. A normal-user program (OBS) can't see keys while an
    administrator window is in front (checked 2026-12-12: StarCitizen.exe elevated, obs64.exe not).
  - **Why reading the key state works:** SC DataLink runs as administrator too, so it can. The game still receives
    the keys. There's one save per press, at most one every 2 s.
- **Fight clips** (`app/fights.py`): `TelemetryClient` calls `on_frame` with a small sample on every frame (health, hull,
  shields, lit warnings, gunfire, events); `FightWatcher.feed` decides, and calls `Clips.fight_save` (saved at once, joined
  with a waiting clip), `Clips.mark` (queued; `GetRecordStatus` then `CreateRecordChapter`) and `Clips.set_fight`
  (while a fight runs, `auto("kill" / "downed")` only adds to its name). Markers file: on `RecordStateChanged` stopped.
- **Hooks:** `AppState._record_incident` (death, downed) and `_on_vehicle_destroyed` (your ship lost, a ship you destroyed)
  call `clips.auto()`. They never fire during replay.
