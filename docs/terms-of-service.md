# Staying inside the Star Citizen Terms of Service

SC DataLink is a companion app, not a cheat. Since 0.19.4 every feature has to fit the rules below. Check a new
feature against this page **before** building it. `tests/test_tos_compliance.py` guards the parts that can be tested.

## The rules that matter (read 2026-12-13)
- **EULA** (US 1.2), Section I. You may not use:
  - "cheats, automation software (bots), hacks, mods or any other unauthorized third party software designed to
    modify the Game experience **and/or give you an advantage over other players**";
  - "unauthorized third party software that intercepts, 'mines', or **otherwise collects information from or through
    the Game**". That includes reading game memory. RSI "may, at its sole and absolute discretion, allow the use of
    certain third party user interfaces".
- **Terms of Service** (2026-10-30), Section IV. No "bots, spiders, scrapers… data scraping or harvesting", including
  "**scraping or harvesting information about other users**", and no "auto" / "macro" / "cheat utility" software.
- **Precedent.** In 2023 CIG called SCGameLink (one pilot controlling several turrets) forbidden under the
  "advantage over other players" clause.
- **In practice.** Log readers and screen-reading tools (mining scanners, kill trackers, overlays) are posted openly on
  RSI's own forums and community hub. That is tolerance, not approval: CIG has no approved-tools list.

## What SC DataLink does
| Does | Why it's fine |
|---|---|
| Reads `Game.log`, the plain text file the game writes for you | It's not game memory, and nothing in the game is changed. Same as every public log tool |
| Uses only lines about **you**, or things the game **shows you** on your HUD: your party, friends, crew channels, money transfers, party quantum travel, your deaths, downs and injuries, fights **you** were in, contracts, shops, mining | It's information you already have, kept as stats |
| Shares with your group what a member would say **out loud**: "X destroyed my ship", "I destroyed X's ship", "I died / was downed", mining records | It's word of mouth, end-to-end encrypted, and kept for one day |
| Reads **your own screen** for your balance, mining scans, the server name and death screenshots | It reads what you're looking at, the way mining tools do |
| FPS counter (PresentMon / Windows events), RivaTuner overlay through RTSS's own interface, OBS clips, USER.cfg editor, power plan and process priority | Standard PC tools. Nothing touches the game's files or memory. USER.cfg is the game's own user config |
| PC advisor: on request, reads hardware info, Windows settings, OBS's config, the size of the game's shader cache folders and the performance summaries in your own Game.log, and suggests changes | It only reads the PC's own settings and changes nothing; the player makes every change. Nothing about the game's memory, files or other players ([pc-advisor.md](pc-advisor.md)) |
| Reads Star Citizen's **official game telemetry** (5.0+) when the player turns it on in the game and pastes its passphrase: your ship, your character, your balance, your tracked contract | CIG made it for companion apps and publishes its terms (Star Citizen Developer Terms, `app/sctelemetry/LICENSE`). Those terms add rules: telemetry stays on the PC (never shared with the group), no automated game actions, only documented data. See [telemetry.md](telemetry.md) |
| **Phone or tablet** (off by default): the Ship tab on the player's own paired phone over their home network | CIG: telemetry stays on "the player's device and connected local peripherals unless the documentation expressly permits a specific transfer and the player enables it"; the game's docs permit devices on a trusted network (Local Services Access = External). Pairing by QR code, private addresses only, Ship tab only, nothing to anyone else. See [telemetry.md](telemetry.md) |
| Ship tab **Controls** (off by default): buttons that send the game's own documented actions (`TriggerGameAction`) | Each click sends one action the game lists; nothing is sent on its own, no macros (several actions per click), no holding or repeating. The game's own switch (Game Telemetry Actions) must be on too. That's what CIG's terms allow: commands "that the player deliberately initiates". See [telemetry.md](telemetry.md) |
| Uses community data: the Star Citizen Wiki for mining spawns, the exec hangar cycle | It's public data that doesn't come from the game |

## What SC DataLink does NOT do (removed in 0.19.4)
- **Log lines naming players or ships the game doesn't show you:** elevator riders, entity clean-up, animation and
  desync warnings, zone crossings, multi-tool users, crewmate error lines, ship ATC resets ("Nearby ships"). That
  works like an ESP. The full list is in [game-log.md](game-log.md#not-used-on-purpose-terms-of-service).
- **Other people's fights** (0.19.5): ship destructions and deaths where you were neither the owner nor the killer.
  They aren't shown, counted, stored or shared anywhere: not in the ship log, scoreboard, feed, server or flyer history.
  The only exception is a short private buffer that explains **your own** death when you were aboard someone's ship,
  which the game shows on your death screen anyway (`AppState._note_others_destruction`, `common.about_me`).
- **Automatic sharing of who or what is around you** (`sight` / `ship` group messages, and the "nearby" list on
  incidents). Messages like that from older versions are ignored.
- **Reading other players off the HUD:** your target's name and the Global chat tally.
- **The 30-day hostile dossier,** a long-term list of players and their kills. Group records now live one day.
- **RSI profile look-ups** (org lookup). That was scraping information about other users from RSI's website. The old
  cache (`orgs.json`) is deleted on start.
- **Never:** reading or writing game memory, changing game files, sending keypresses or mouse input to the game,
  touching game network traffic.

## Before adding a feature
Ask three questions:
1. Is it information the game already **shows you**, or is it about **you**?
2. Would sharing it be the same as a player **saying it** in voice chat?
3. Does it leave the game's memory, files, input and network alone, and RSI's website too? (The one exception is the
   game's own telemetry service, used only the way CIG's terms for it allow: [telemetry.md](telemetry.md).)

If any answer is no, don't build it.
