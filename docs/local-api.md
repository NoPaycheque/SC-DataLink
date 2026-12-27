# Local read-only API (GET /api/live)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Other programs on **this PC** can read what SC DataLink knows right now, for example a VoiceAttack profile, a Stream
Deck or Touch Portal script, or a Home Assistant bridge you run yourself. Several community tools publish an API like
this; ours is deliberately **read-only**.

## For players
Open `http://127.0.0.1:3970/api/live` while SC DataLink runs. Any program on your PC can read it the same way. It
works only on this PC: the dashboard listens on `127.0.0.1`, a paired phone can't reach it, and other websites in your
browser can't read it (no CORS header, and the Host check in `request_allowed`).

**What you connect is your responsibility under CIG's terms.** The game's telemetry is meant to stay on your device:
a program that forwards it to a server, a friend or an org breaks the Developer Terms (section 5), whoever wrote it.
And a script must never drive the game: CIG allows one game action per player click, so there is no API for sending
actions. The app's other `/api/...` addresses are the dashboard's own internals, change without notice, and aren't
for scripts.

## For developers
`app/server.py::make_handler` (`do_GET`, path `/api/live`) -> `app/core.py::Companion.live_api`.

```json
{
  "v": 1,
  "app": "0.29.0",
  "game": {"running": true, "branch": "sc-alpha-5.0.0", "ship_class": "DRAK_Cutlass_Black"},
  "telemetry": {"live": true, "status": "live", "view": { "...": "the same view the dashboard gets" }}
}
```

- `v` changes only when a field is removed or renamed; new fields can appear at any time.
- `game` comes from `Game.log` (the `Branch:` header line and your current ship).
- `telemetry.view` is `TelemetryClient.view` (`telemetry.py::frame_view`): `me` (health, oxygen, location, CrimeStat,
  balance...), `ship` (hull, shields, faces, fuel, speed, radar altitude, gear, warnings, quantum...), `contract`,
  `perf`. It is `null` while the telemetry isn't live. Field meanings: [telemetry.md](telemetry.md).
- Poll it at most a few times a second; for live updates the dashboard's own Server-Sent Events stream is
  `/events?overlay=1` (what the OBS overlays use), with the same caveat about internals.
