# FPS counter, PresentMon and RivaTuner

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## Measuring (`app/fps.py`)
- **PresentMon.** Intel PresentMon 2.6.1 (MIT, signed by Intel) is bundled as `vendor/PresentMon.exe`. It reads Windows ETW frame-timing events, so nothing is injected into the game, which keeps it safe with Easy Anti-Cheat.
- **When it runs.** `FrameMonitor` starts it only while the FPS counter is on and reads its CSV from stdout.
- **Base FPS** is the frames the game rendered.
- **Shown FPS** is 1000 ÷ the average time each frame stays on screen. Frame generation (AFMF, XeFG, Smooth Motion, Lossless Scaling) makes shown higher than base.
- **Admin.** ETW needs admin, which is why the exe requests it (`--uac-admin`).
- **Job object.** PresentMon runs in a kill-on-close job object, so it dies with the app.
- **The ETW session outlives PresentMon.** Killing PresentMon does **not** end its ETW session (`SESSION` name). `end_trace_session()` ends it. At startup, if the FPS counter is off, `Companion.start()` runs it to clean up after a crash.

  **Caution:** a second copy of the app starting up runs that cleanup too, and kills the *running* copy's FPS session. This has happened. See [testing.md](testing.md).

## Showing it
- **RivaTuner (RTSS), the preferred way.** RTSS draws inside the game's own frames.
  - `rtss.py` writes our text into RTSS's shared memory (`RTSSSharedMemoryV2`, our own OSD slot).
  - `rtss_setup.py` installs, updates and starts RTSS through `winget` (`Guru3D.RTSS`), **only after asking the user once**. It is never bundled or redistributed.
  - The app checks for RTSS updates once a day.
  - `RtssManager.stop()` ends `RTSS.exe`, `RTSSHooksLoader(64).exe` and `EncoderServer(64).exe` on exit when `rtss_close_on_exit` is on.
    - **Never while Star Citizen runs.** RTSS's hooks live inside the game. Ending RTSS by force crashed a player's
      game when an update restarted SC DataLink (0.17.6 and older), and even the gentle close below froze the owner's
      game (0.17.8, 2026-12-13: Windows closed it as "stopped interacting"). Mid-game, RTSS is left running; the
      next close without the game takes it down.
    - **Without the game, gently:** WM_CLOSE to RTSS's own `Afx:` windows (`_close_windows`), which is what "Exit" in
      its tray menu does; its hook loader and encoder exit with it (0.6 s on the owner's PC). Force is the fallback.
    - Not at all when restarting into an update: the new version uses RTSS right away.
- **Window overlay, the fallback.** `app/overlay.py` shows a click-through, always-on-top Tk window over the game, visible only while the game is in the foreground.
  - Measured: any window over a borderless game forces Windows to compose the game. That costs about 6-7 ms of latency and worse frame pacing.
  - That's why RTSS is the default in `overlay_mode=auto`.
- **Who switches it.** The control window owns the overlay. The dashboard's Performance tab can switch it through `Companion.overlay_request`.

## Settings
- `fps_overlay`: on or off.
- `overlay_mode`: `auto`, `rtss` or `window`.
- `overlay_corner`, `overlay_x` and `overlay_y`: position as a fraction of the game window.
- `overlay_size`, `overlay_color`.
- `overlay_opacity` (text) and `overlay_bg_opacity` (the box, 0 = none), for the window only. Unless both are 1, the box is a second window right behind the text's (`FpsOverlay._apply_back`).
- `overlay_always` (off by default): the window overlay stays up while another window is active, until the game is minimized or closed.
- `overlay_server` (on by default): a second line with the server's FPS, amber below 20 and red below 10. It comes from the game's telemetry
  (`perf.server_fps`), so it needs *Game Telemetry Debug Info* in the game, and it isn't there in menus.
- `perf_live`, `perf_log_fps`: whether readings are sent to the dashboard (see [dashboard.md](dashboard.md)).
