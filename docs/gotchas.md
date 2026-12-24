# Gotchas and lessons learned

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

These are short rules, each one learned from a real bug or incident.

## Parsing
- **Same-looking lines aren't always about you.** The corpse-burst lines are written for every body near you, so check body ids (`_my_bodies`). The "Emergency Services" notification fires at ship deaths too. Always check whose id or name the line carries.
- **`SelfDestruct` is usually a kill.** With flags 2022 and a player as killer who isn't the owner, it's a player finishing a ship off. Use `is_kill()`; don't compare `reason == "Combat"`.
- **A "killer" can be an object.** Use `entity_killer()`.
- **Names with spaces are ships, not players.** RSI handles have no whitespace.
- **The first matching rule in `LINE_RULES` wins.** Put more specific needles before general ones.
- **When you change how old logs are parsed, bump `servers.CACHE_VERSION`.** Old logs are also re-indexed automatically on every app version change.
- **Sitting down isn't logged.** Anything about "the ship you're in" is a best guess. Say so in the UI ("last piloted").

## Threads
- **Tk only on the main thread.** Other threads hand requests to the control window through attributes it polls in `refresh()`, e.g. `Companion.overlay_request` and `quit_requested`.
- **Hold `AppState.lock`** when touching state from outside `apply()` (callbacks from OCR, party or the process monitor).

## Performance
- **The dashboard shares the GPU with the game.** Follow the rules in [dashboard.md](dashboard.md#performance-rules-important): keep the snapshot bounded, push only on real changes, skip identical DOM writes, and throttle charts.
- **A window over a borderless game adds about 6-7 ms of latency.** That's why the FPS counter prefers RivaTuner.

## Windows specifics
- **A running exe can be renamed, but not overwritten.** The updater and the build both rely on this (`*.old.exe`).
- **Elevated processes.** The app runs as admin, so open browsers through `explorer.exe` (`control_window.open_url`). Otherwise the dashboard opens in an elevated browser.
- **DPI.** Screen capture must be DPI-aware (`screen._make_dpi_aware`), or window rectangles are scaled wrongly at 125% or 150%.
- **Encodings.** PowerShell's `Set-Content` writes ANSI and `Out-File` writes a UTF-8 BOM. Python reads settings with `utf-8-sig` for that reason. Write commit message files as UTF-8 **without** a BOM.
- **ETW sessions outlive the process that started them.** See [fps-and-overlay.md](fps-and-overlay.md).

## Process and collaboration
- **Don't run a second copy next to the user's app.** See [testing.md](testing.md). The user plays while we work.
- **Automate instead of asking the user to type things.** If data is missing, look in the log, use OCR, or ask the user for a test capture session.
- **Be a good citizen on public Nostr relays.**
  - Bundle and de-duplicate; one message per ~5 s at most.
  - Only use ephemeral kinds, which relays don't store.
  - Keep everything identifying inside the encryption. Version 0.13.x sent handles in plaintext, which was fine on a private relay but not on public ones.
- **A server visit ends at its own last event, not at the next join.** Otherwise menu time and overnight breaks count as time on the server, and two sessions look like one. Fixed in 0.14.0.
- **Secrets never go into the repo, chat or commands:** the signing key, `GITHUB_TOKEN` and the relay secrets. Don't pipe secrets into `wrangler`.
- **Privacy.** The user doesn't want server locations shared with the group beyond what shared sightings already does. Ask before sharing anything new.
- **Every release gets a CHANGELOG entry** that says what changed and why. `release.py` enforces this.
