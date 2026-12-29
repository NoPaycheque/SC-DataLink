# Staying inside the Star Citizen Terms of Service

> **Unofficial third-party app.** SC DataLink is a fan-made tool. It is not made by, affiliated with, endorsed or
> supported by Cloud Imperium Games (CIG) or Roberts Space Industries (RSI). Star Citizen® is a trademark of Cloud
> Imperium Rights LLC. CIG has no list of approved tools, so players use it at their own risk.

SC DataLink is a companion app, not a cheat. Since 0.19.4 every feature has to fit the rules below. Check a new
feature against this page **before** building it. `tests/test_tos_compliance.py` guards the parts that can be tested.
Where each rule lives in the code, for auditors: [AUDIT.md](../AUDIT.md). **Add a row there for every new feature that
touches the game, the telemetry or the network.**

## In short
- **One click = one action.** The only thing ever sent to the game is one documented game action per click or tap on
  the Ship tab's Controls (off by default). No macros, no sequences, no holding, no repeating, no timers.
- **Nothing automatic reaches the game.** Telemetry updates the screen; it never presses anything. Automatic clips only
  talk to OBS.
- **Official interfaces only.** The game's own telemetry service, under CIG's Developer Terms, which the author has
  accepted. No game memory, game files, input injection, network interception or hidden data.
- **Telemetry stays local:** the player's PC and their own paired phone. Never the group, never a server, never pooled.
- **Only what the game shows you, or what's about you.** The group shares only what a member would say over voice.
- **Free:** no fees, ads, sponsorships or paywalls.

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
| **Fight clips** and death clips (off by default): when the telemetry shows a fight or a death, ask **OBS** to save its replay buffer, and add a chapter marker to a running OBS recording | Saving a video is not a game action and touches nothing in the game; the telemetry stays on the PC. See [clips.md](clips.md) |
| **Ask tab** (optional AI, experimental): a small language model in the player's browser answers questions from the app's help pages, its mining data and the player's own session (log and telemetry numbers) | CIG: "Process only what the player needs for their chosen function. Keep telemetry on the player's device". It runs only when the player asks, on their own graphics card; questions, answers and the notes stay in the browser tab. The model is downloaded once from Hugging Face on a click and nothing is uploaded. It only writes text: no game actions, nothing to the group, never on a phone. No player data is used to train anything |
| **Flight recorder** (Replay tab): keeps the player's own telemetry on disk to replay fights | CIG: "Keep telemetry on the player's device". The files stay in the app's data folder; nothing uploads or shares them, and the phone can't reach them. See [telemetry.md](telemetry.md) |
| The Ship tab's **MFD** and **vitals** views | Display only, of the player's own ship and character, from documented telemetry fields |
| **Ground warning, fuel time left, spoken callouts** (0.29.0) | Display and sound only, on the player's own screen: worked out from the player's own radar altitude, sink rate and fuel. The voice is the browser's own speech. Nothing is sent to the game or anywhere else, and nothing presses a button |
| **Quantum planner** (0.29.0) | Your own route on published positions. It knows nothing about other players, leaves out places the starmap hides, and never ends or starts a jump: it only counts down. See [quantum.md](quantum.md) |
| **Snare plans** (0.29.0) | Geometry for the game's own interdiction ship, on published positions, plus public trade prices. Community tools for this are posted on RSI's own community hub. No log, no telemetry (so no countdown), nothing about where any player is, and nothing shared with the group. See [quantum.md](quantum.md) |
| **Ship voice, ghost, flight school** (0.29.0) | Speech, a comparison and medals on this PC, from the player's own logs and telemetry. Nothing is sent and nothing is pressed. See [ship-voice.md](ship-voice.md), [flight-school.md](flight-school.md) |
| **Ballistic / energy fire, hit side, death card** (0.29.0) | Display only, from the player's own ship's hull, shield and vitals values and the player's own death in the log. Nothing about other players: the log's killer is shown only where the game's own death screen names them |
| **Save a copy to share** of a flight recording (0.29.0) | Only when the player clicks it. The copy leaves out the handle, aUEC balance, contract ids and server, and stays in the data folder; whether to share it is the player's choice |
| **Landing and combat callouts, landing view** (0.29.0) | Sound and display only, from the player's own ship's height, sink rate, gear, hull, shields, missile annunciator and quantum state. Nothing presses a button: the player still lowers the gear |
| **Stream overlays for OBS** (0.29.0) | Pages on the PC that show the player's own ship, vitals and flight, and the player's own deaths and kills from the log (the Combat tab's feed). Streaming them is the player's own choice, like streaming the game itself; SC DataLink sends nothing anywhere |
| **Voice commands** (0.29.0, off by default) | One press of the talk key, one phrase, one documented action: the player "deliberately initiates" it, as with a click. Offline, and eject, self-destruct and leaving the seat are excluded. See [voice.md](voice.md) |
| **Links to a player's public page** (0.29.0) | Names the app already shows (who destroyed you, your group, who paid you) can be clicked, and the player's own browser opens that player's page on RSI's website. SC DataLink never opens, reads or stores the page, and there's no search box: it's the same as typing the address. This replaces the lookup other tools do, which harvests information about other users |
| **Item tracker, hauling, career, re-gear** (0.29.0) | The player's own item moves, contracts, deaths and playtime from their own Game.log |
| **UEX prices** (0.29.0) | Community prices, fetched when the player opens the page. Nothing about the player is in the request |
| **MQTT for home hardware** (0.29.0, off by default) | CIG: telemetry stays on "the player's device and connected local peripherals". Only this PC or a private address is accepted, it only sends, and it never takes commands. See [hardware.md](hardware.md) |
| **HUD over the game** (0.29.0, off by default) | A see-through window of the player's own readings. Nothing is put in the game and it takes no input |
| **Landing grades, own alerts, braking warning, streamer mode, death patterns** (0.29.0) | Display, sound or local notes only, from the player's own data |
| **Read-only local API** (0.29.0, `GET /api/live`) | For other programs on the same PC; the dashboard listens on 127.0.0.1 only and a phone can't reach it. Read-only: there is no route for a script to send game actions (CIG: one action per player click). Its page says that a program which forwards the telemetry off the PC breaks section 5. See [local-api.md](local-api.md) |
| **Shipyard** (0.29.0): a ship builder showing DPS, shields, power and shop prices for the parts you pick | Community data (the Star Citizen Wiki's published game data, UEX Corp's prices), never the game's files: the EULA's "collects information from or through the Game" doesn't depend on whether the data is shared, so `Data.p4k` stays untouched. Display only; builds stay on the PC unless the player copies a code. See [shipyard.md](shipyard.md) |
| Uses community data: the Star Citizen Wiki for mining spawns and ships, the exec hangar cycle | It's public data that doesn't come from the game |

## What SC DataLink does NOT do (removed in 0.19.4)
- **Log lines naming players or ships the game doesn't show you:** elevator riders, entity clean-up, animation and
  desync warnings, zone crossings, multi-tool users, crewmate error lines, ship ATC resets ("Nearby ships"). That
  works like a wallhack. The full list is in [game-log.md](game-log.md#not-used-on-purpose-terms-of-service).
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

## CIG's Developer Terms for the official telemetry (accepted 2026-12-23)
Star Citizen 5.0's telemetry comes with the **Star Citizen Developer Terms and Licence** (`app/sctelemetry/LICENSE`).
Sections 4-5 bind whoever builds or distributes a tool that connects to the game; the author accepted them before
releasing the telemetry features (0.20.0+). Players using the finished app don't need to register. Each rule, and how
the app follows it:

| The terms say | SC DataLink |
|---|---|
| Use only interfaces RSI designates for third parties; follow the published fields, purposes and commands | Only `GameTelemetryService` on `127.0.0.1`, only documented fields, only the game's listed actions ([telemetry.md](telemetry.md)) |
| "The player controls each action… Send only documented commands that the player deliberately initiates" | One `TriggerGameAction` per click or tap (`app/game_actions.py`); clicks closer than 0.15 s are dropped |
| "A display may update automatically in response to telemetry. That update must never trigger a gameplay action" | Telemetry only decides which buttons show and which are lit. No code path sends an action from telemetry, a timer or a rule (`tests/test_tos_compliance.py`) |
| "Do not automate gameplay, use bots or prohibited macros" | No multi-action buttons, presets, holds, repeats or schedules. The owner chose one action per click when Controls were built (0.22.0) |
| "Keep telemetry on the player's device and connected local peripherals… Do not… pool telemetry across players" | PC only, plus the player's own phone paired by QR code on a private home address (Ship tab only). Nothing from telemetry reaches the group, logs or any server |
| "Display only permitted data to the player it concerns" | Only the player's own ship and character |
| Never change game files or game state directly, bypass security, intercept communications, scrape services, or access hidden data or other players' information | None of these; see the lists above and below |
| Never collect players' passwords or share credentials | The telemetry passphrase stays in the local `settings.json` and is never sent to the dashboard, the group or logs |
| Keep the tool and all features free: no fees, advertising, sponsorship, paywalls | Free and open source (Apache-2.0), no ads |
| Use your own name and branding; make clear the project is independent and not endorsed or supported by RSI or CIG | README, THIRD-PARTY-NOTICES, these docs and every release say so |
| No game artwork or logos; include the licence and notices with every copy; identify changes | No game art is used (our own icon and banner). CIG's LICENSE and NOTICE ship with the schema in `app/sctelemetry/`, inside the exe (shown at Settings > General > *About, licences and privacy*, `server.LICENSE_FILES`) and attached to every release (`tools/release.py`). Changes are listed in `app/sctelemetry/README.md`; values taken from the SDK's field catalog are listed in THIRD-PARTY-NOTICES |
| Forks of the SDK: a different name, marked unofficial, and the line "This project is unofficial and independent. It is neither endorsed nor supported by Roberts Space Industries or Cloud Imperium Games." (TRADEMARKS.md) | We're not a fork, but the README and the About card carry that exact line anyway. We say "for Star Citizen" in plain text and never use CIG's names or logos as our branding |
| "Process only what the player needs for their chosen function" | Everything that keeps telemetry is opt-in: the flight recorder is off until the player turns it on; the phone is off until paired |
| "Before installation, explain what the tool does, its limitations and how it uses data. Give a support and privacy contact" | README: what it does, *Fair play*, *Your data* (what's kept, how long, how to delete), *Limitations*, and the contacts (issues; private reports through GitHub's Security page) |
| Security: secure data, keep secrets out of code, fix promptly, MFA, report incidents to RSI Support within 24 hours | [SECURITY.md](../SECURITY.md) |
| RSI may change or retire interfaces, or end permission after a breach | If that happens: stop using what was retired, and tell users what stopped working |

## Before adding a feature
Ask three questions:
1. Is it information the game already **shows you**, or is it about **you**?
2. Would sharing it be the same as a player **saying it** in voice chat?
3. Does it leave the game's memory, files, input and network alone, and RSI's website too? (The one exception is the
   game's own telemetry service, used only the way CIG's terms for it allow: [telemetry.md](telemetry.md).)
4. If it sends anything to the game: is it **one** documented action from **one** click by the player?

If any answer is no, don't build it.
