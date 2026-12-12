# Changelog

Every release of SC DataLink, newest first. Each entry says **what** changed and **why**.

`tools/release.py publish` uses the section for the version being released as the GitHub release notes, and refuses to publish without one. Sections inside an entry: **Added**, **Changed**, **Fixed**, **Removed**, **Security**.

## [0.15.1] - 2026-12-12
### Added
- **The Economy tab has its own date range:** Last session, Today, 7 days, 30 days, All, or your own dates. It's separate from Settings → History. For any range it shows:
  - spent, sold, received and net;
  - **where the money went**, by category (ships, ship weapons, ship components, ammo, personal weapons, armor, medical, tools, cargo, food);
  - your biggest purchases;
  - **what you keep buying again** (restocking ammo, meds and gear after losing it);
  - spending per day, and every purchase.
- **Why:** so when you're saving up, you can see where the money is going.
- **How it stays fast:** purchases from old logs are indexed once in the background, so changing the range is instant.

### Fixed
- **Purchases at kiosks and dealerships were never counted.** That includes cargo offices and ship dealerships. Their confirmation line has no shop id, so they were never matched to the purchase. On a real set of logs that left out 54 purchases, including every ship bought, about 12 million aUEC. They're counted now, in the session view too.
- **An open dashboard tab now reloads whenever the app's page changed,** not only when the version number did. A tab left open across a rebuild kept showing the old page, which still had the removed "Reset statistics" option.

### Changed
- **The dashboard now opens on `http://127.0.0.1:3970`** (was 3111). Installs still on the old default move over by themselves. A port you picked yourself in Settings stays.
- **Old logs are re-read once after this update** (in the background), so the Economy history and kiosk purchases cover everything.

### Not possible
- **Ship claim, insurance and expedite fees aren't in the game log,** and neither are fines, refuel and repair costs, or your wallet balance. What re-equipping after a claim costs does show up, as the purchases you make afterwards.

## [0.15.0] - 2026-12-12
First public release.

### What's in it
- **Live dashboard from `Game.log`.**
  - **Combat:** ship kills and deaths, including kills the game logs as "self-destruct".
  - **ESP:** players the log reveals near you.
  - **Frequent flyers:** your record against players you keep meeting.
  - **Ships:** hours, loadout and gear value.
  - **Servers:** whether you've already been on this server this session.
  - **Economy, blueprints, performance, mining.**
- **Groups (shared ESP):**
  - Create a group and share its code, with no server to run.
  - Messages travel through several public Nostr relays, end-to-end encrypted and signed.
  - Groups can also run their own relay with the [SC DataLink Relay Server](https://github.com/NoPaycheque/SC-DataLink-RelayServer).
- **In-game FPS counter:** RivaTuner, or a window overlay, fed by Intel PresentMon. It recognises frame generation.
- **History:** the stats show your last session (the current Game.log) by default. Under **Settings → History** you can load any date range of your older logs instead (today, the last 7 or 30 days, or your own dates). **Back to last session** returns to the live view.
- **Joining a group** takes two fields, **Group code** and **Relay address**. The address stays empty unless the group runs its own relay server.
- **Signed automatic updates** from this repository's releases.

### Changed (for anyone coming from the private test versions)
- **New name and look:** Verse Ledger is now **SC DataLink**, with a new icon and colours.
  - Your data moves from `%LOCALAPPDATA%\VerseLedger` to `%LOCALAPPDATA%\SCDataLink` by itself. If that move can't happen yet, the app keeps using the old folder and tries again next start, so nothing goes missing.
- **Group codes:** new codes start with `DL-`. Existing `VL-` codes keep working, so groups stay together.
- **Updates** now come straight from GitHub releases. The private update server and update code are gone.
- **NPC detection** is built from a survey of real player and object names in game logs.
- **Licensed under Apache 2.0** (`LICENSE`, `NOTICE`). The licenses of bundled components are in `THIRD-PARTY-NOTICES.md`, and all three ship inside the exe.

### Fixed
- **Moving to the new data folder can't start you empty.** When the app restarts after an update, it now waits for the previous version to exit before it opens (or moves) its data folder.
