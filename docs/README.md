# SC DataLink developer docs

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

These docs are for whoever works on the code next, a person or an LLM. They explain how the app fits together, what the game's log really contains, and the rules learned the hard way. For what the app does from a player's point of view, see the top-level [README](../README.md). For what changed in each release, see [CHANGELOG](../CHANGELOG.md).

**Start here if you're new:** read [architecture.md](architecture.md), then [gotchas.md](gotchas.md), then whichever page covers what you're changing.

| Page | Read it when you're... |
|---|---|
| [architecture.md](architecture.md) | getting oriented: processes, threads, how a log line becomes a dashboard update |
| [modules.md](modules.md) | looking for which file does what, and who calls it |
| [game-log.md](game-log.md) | adding or fixing anything parsed from `Game.log`: every marker we rely on, and what is *not* in the log |
| [dashboard.md](dashboard.md) | changing the web UI or the data the server sends it (SSE events, snapshot, performance rules) |
| [fps-and-overlay.md](fps-and-overlay.md) | touching the FPS counter, PresentMon, RivaTuner or the overlay window |
| [sharing-and-relay.md](sharing-and-relay.md) | touching groups and shared sightings (codes, encryption, Nostr relays, a group's own relay) or update downloads |
| [../AUDIT.md](../AUDIT.md) | auditing the app, or adding a feature that touches the game, telemetry or network: where each Terms of Service rule lives in the code, and its test |
| [terms-of-service.md](terms-of-service.md) | **read before adding a feature**: what the app may read, share and never do (Star Citizen EULA / ToS) |
| [intel.md](intel.md) | group intel: who hit a member today and the threat board (Group tab), and how those records are shared |
| [shipyard.md](shipyard.md) | the Shipyard tab: the ship builder, where its data comes from (and updating it each patch) |
| [mining.md](mining.md) | the Mining tab: signature decoding, spawn data per location (and updating it each patch), reading the mining HUD |
| [usercfg.md](usercfg.md) | the game's USER.cfg settings on Settings → Performance: what the game accepts, how "applied / ignored" is read from Game.log |
| [pc-advisor.md](pc-advisor.md) | Settings → PC advisor: the on-request PC scan, every check and why it matters |
| [telemetry.md](telemetry.md) | Star Citizen 5.0's official game telemetry: the protocol, what the app uses it for, and CIG's terms for it (local only; game actions only one per click) |
| [planets.md](planets.md) | the planet maps: where you've been, how a position is worked out, sunrise and sunset |
| [you.md](you.md) | the You tab: your readings, your gear, your storage |
| [standing.md](standing.md) | guild ranks and reputation, and what each contract pays |
| [quantum.md](quantum.md) | the quantum planner: stops in empty space, ways around trouble, the countdown |
| [ship-voice.md](ship-voice.md) | the ship that remembers you, making its voice, the sound booth |
| [flight-school.md](flight-school.md) | your ghost on approach, drills and medals |
| [industry.md](industry.md) | hauling, trade prices, timers, items, re-gearing, rocks and the blueprint collection |
| [career.md](career.md) | the Career tab: what old logs add up to, landing grades, death patterns, explained crashes |
| [alerts.md](alerts.md) | the player's own alerts, callout limits, and the braking warning |
| [voice.md](voice.md) | push-to-talk commands, and why they're one action per press |
| [hardware.md](hardware.md) | readings for Home Assistant and home cockpits over MQTT |
| [themes.md](themes.md) | **the stylesheet guide** for players who want their own look, and the built-in looks |
| [languages.md](languages.md) | translations of the dashboard |
| [microsoft-store.md](microsoft-store.md) | what publishing in the Microsoft Store would take |
| [local-api.md](local-api.md) | the read-only `GET /api/live` for other programs on the PC (VoiceAttack, Stream Deck scripts): what it returns, and why there's no way to send actions |
| [clips.md](clips.md) | game clips through OBS's replay buffer: setup, automatic clips, the OBS WebSocket protocol |
| [releasing.md](releasing.md) | building, signing and publishing a release, and the antivirus-safe build |
| [settings-and-data.md](settings-and-data.md) | adding a setting, or looking for where something is stored |
| [testing.md](testing.md) | running and writing tests, replaying logs, testing safely next to the user's running app |
| [gotchas.md](gotchas.md) | about to change something: mistakes already made once, and how to avoid them again |

## The 30-second version
- **What it is:** one Windows exe (Python, PyInstaller) that reads Star Citizen's `Game.log` live.
- **What you see:**
  - a small **Tk control window**; closing it stops everything;
  - a **local web dashboard** at `http://127.0.0.1:3970`, which gets live updates over Server-Sent Events.
- **Everything comes from the log**, plus the game's official telemetry when the player turns it on (5.0+, local only, [telemetry.md](telemetry.md)), plus a little screen OCR of your own screen (server names, death screenshots, mining scans, your balance) and process stats. The game itself is never touched, injected into or read from memory.
- **Sharing:** players in a group (the same group code, made with "Create group") share sightings through public Nostr relays. A group can also use its own relay. There's no server to run and no port forwarding. Messages are end-to-end encrypted and signed.
- **Updates** come from the public GitHub releases. They are signed with an Ed25519 key that never leaves the publisher's PC.
