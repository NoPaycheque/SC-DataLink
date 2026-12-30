<p align="center"><img src="branding/sc-datalink-github-banner-v2.svg" alt="SC DataLink - tactical network telemetry" width="100%"></p>

# SC DataLink

A companion app for **Star Citizen** on Windows. It reads the game's `Game.log` while you play and shows what it finds on a live dashboard in your browser:
- kills and deaths;
- the players the game shows you (party, friends, crew, the fights you're in), and a **datalink with your group**: who
  destroyed a member's ship, a member's kills, deaths and downs, mining hauls - what you'd otherwise say over voice;
- the server you're on, and whether you've already been there this session;
- money (including your balance, claims and repairs, read off the screen), your ships' losses and claim costs, contracts, blueprints;
- a lightweight in-game FPS counter;
- **game clips** through OBS: a hotkey, plus automatic clips when you die or get a kill ([docs/clips.md](docs/clips.md)).

It reads the log file Star Citizen writes, a few things off your own screen, and (Star Citizen 5.0+, only if you turn
it on) the game's **official telemetry service**. It never reads or changes the game's memory or files, and never sends
keypresses or mouse input to the game.

> [!IMPORTANT]
> **Unofficial third-party app.** SC DataLink is a fan-made companion app, made by a player. It is **not** made by,
> affiliated with, endorsed or supported by **Cloud Imperium Games** or **Roberts Space Industries**. Star Citizen® is a
> trademark of Cloud Imperium Rights LLC. CIG doesn't approve third-party tools, so you use it at your own risk.
> Questions or problems go to this repository's [issues](https://github.com/NoPaycheque/SC-DataLink/issues), never to CIG support.

## Fair play: how SC DataLink stays inside the Terms of Service
SC DataLink is built to follow Star Citizen's **EULA**, its **Terms of Service**, and the **Star Citizen Developer
Terms and Licence**: CIG's terms for tools that use the game's official telemetry. The author has accepted those
Developer Terms. In plain words:

| Rule | What SC DataLink does |
|---|---|
| **One click = one action** | The Ship tab's **Controls** send exactly **one** game action per click or tap, using the game's own documented list (`TriggerGameAction`). Off by default, and the game's own *Game Telemetry Actions* switch must be on too |
| **No macros, no automation** | No button sends several actions. Nothing is held down, repeated or put on a timer. No bots. **Nothing is ever sent to the game on its own:** the screen updates from the telemetry, but an update never presses anything |
| **Official interfaces only** | The only way it talks to the game is the telemetry service CIG built for companion apps and devices, on your own PC (`127.0.0.1`), after **you** turn it on in the game and paste its passphrase. It uses only the documented data, for the documented purposes |
| **Your telemetry stays with you** | It stays on your PC, plus your own phone if you pair one over your home Wi-Fi (Ship tab only). It is **never** shared with your group, uploaded anywhere, or pooled with other players' |
| **Never touches the game** | No reading or writing game memory, no changes to game files, no injecting, no keypresses or mouse input, no game network traffic, no hidden data |
| **Nothing about other players the game doesn't show you** | No information the game hides from you, no scraping of RSI's website, no long-term lists of players. Your group shares only what you'd say over voice, end-to-end encrypted |
| **Automatic clips aren't game actions** | Death, kill and fight clips only tell **OBS** to save a video. They never touch the game |
| **Free** | No fees, ads, sponsorships or paywalls, as the Developer Terms require |

In 0.19.4 we went through the whole app against these rules and removed everything that broke them or came close: log
lines that reveal players and ships the game doesn't show you, "Nearby ships", reading other players' names and Global
chat off the HUD, the 30-day hostile dossier, automatic sharing of who is around you, and RSI website look-ups.
Every new feature is checked against these rules before it's built, and `tests/test_tos_compliance.py` checks the parts
that can be tested.
Full details: **[docs/terms-of-service.md](docs/terms-of-service.md)** and **[docs/telemetry.md](docs/telemetry.md)**.
**Auditing the app?** **[AUDIT.md](AUDIT.md)** shows exactly where in the code each of these rules lives, and which test checks it.

## Get it
1. **Download** `SCDataLink.exe` from the [latest release](https://github.com/NoPaycheque/SC-DataLink/releases/latest). It's one file with nothing to install.
2. **Run it.** Windows asks for admin, which the FPS counter needs.
   - If SmartScreen says *"Windows protected your PC"*, click **More info → Run anyway**. The exe isn't signed with a paid certificate.
3. **The dashboard opens in your browser.** A small control window shows the current server and how many players you've seen on it, has **Open** next to the dashboard address, and a **Save clip** button. **Closing that window stops everything.**

The app updates itself. Each update is signed, and an update is only installed if its signature checks out.

SC DataLink is a Windows app, and so are its releases.

## What's inside
| Tab | What it shows |
|---|---|
| Overview | Headline numbers, the live feed, and **Live from the game** (Star Citizen 5.0+ telemetry, when you turn it on: your ship's hull, shields, quantum travel and fuel, your health, location, CrimeStat, tracked contract and balance) |
| You | Your health, oxygen, food, water, place, money, contract and ship readings (5.0+ telemetry), what you wore when you spawned, and what you've stored where |
| Ship | **MFD** view: four cockpit-style screens, pick a page for each (power and warning lights, flight assists, weapons, shields, nav and quantum, your vitals). **On foot**, the Status view shows your health, oxygen, hydration, food, body temperature and the air around you. **Your ship's hull and shields, live and big** (Star Citizen 5.0+ telemetry), to keep on a second monitor during a fight: shields per side, missile and hit warnings, how much you lost in the last 10 seconds, countermeasures, guns ready, boost, fuel and server FPS. Full-screen button; open `http://127.0.0.1:3970/#ship` to go straight to it. **Landing view:** below 150 m it shows your height, descent rate and gear big. **Spoken callouts** (off by default): landing heights, *check gear*, *sink rate*, *shields low*, *hull critical*, *missile*, *quantum ready*. **Controls** (off by default): big buttons for your ship's switches (shield and weapon power, lights, gimbal lock, gear, doors, flight assists, and anything else the game offers), with a set for each mode (SCM, NAV, landing, quantum, mining, salvage, scanning) that comes up by itself. **One click = one action**, never anything on its own |
| Combat | Your deaths and downs, and the fights you were in: your ships destroyed and ships you destroyed (other people's fights aren't shown) |
| Servers | The server you're on and whether you've **already been there this session**, plus this session's servers |
| Economy | Where your money goes: purchases, your balance (read off the mobiGlas), claims, repairs and refuels, other income, what each of your ships has cost you in losses and claims, contracts |
| Blueprints | What you have of all 1,700 or so, what's missing, the recipe, and which contracts can award it |
| Performance | Game CPU and RAM, FPS per level, system info, switches for the FPS counter and live charts |
| Shipyard | A ship builder: pick a ship, swap guns, missiles and components, and see DPS, alpha, shields and quantum speed change against stock. **Share out the power** like on the ship's own screen, with presets for fighting, travel and staying quiet. Only parts that fit are offered, with the cheapest shop for each. Save builds on your PC or copy a build code for Discord. Community data from the Star Citizen Wiki, never the game's files |
| Planets | A **map of every planet and moon**: where you've been, the ground you've flown over, the emptiest areas to try next, what you can mine there, and how long it stays light |
| Reputation | Your rank with each **guild and faction**, what the next one needs, and which contracts pay the most toward it |
| Quantum | **Plan stops in empty space** ("jump toward HUR-L4, stop with 6.2 Gm left"), ways **around places you'd rather avoid**, and quiet spots off the usual lines. **Snare plans** for Mantis pilots. With the game's telemetry on, it counts you down to each stop |
| Ship voice | In Settings. **A ship that remembers you:** remarks from your own history, in a voice you **describe in words**. Write what it says for each action, render it once, and the app plays finished files in flight. Share voices as files |
| Industry | **Hauling** routes from your contracts, the best **trade** runs, refinery and rental **timers**, **where you left your items**, what it costs to **re-gear** after a death, and which laser breaks a rock |
| Career | Your **last session** on one page, hours and records from every old log, whether each ship **earns its keep**, **graded landings**, **flight school** with medals, what your deaths have in common, and crashes explained |
| Mining | Signature decoding, the group mining tally, what spawns where and the ore finder |
| Clips | OBS replay buffer, automatic clips, a browser for your recent clips, and **stream overlays** for OBS (ship, vitals, flight, your kills and deaths) |
| Ask | Optional, experimental: a small AI on your own graphics card that answers from the app's help, its mining data and your session. An 880 MB download only if you want it; nothing you ask leaves your PC |
| Raw log | The `Game.log` lines as they arrive |
| Group | Create or join a group, members online, relay connections, and the threat board (a member's ship destroyed in the last 30 minutes) |
| Settings | Options, saved contacts, and **History**: load any date range of your old logs into the stats |

The game log doesn't contain everything. For example, there are no on-foot kills, damage or targeting, so the app shows what the log really has. [docs/game-log.md](docs/game-log.md) lists exactly what that is.

## Groups (the datalink)
Share what you'd otherwise say over voice: a member's ship destroyed by someone, a member's kills, deaths, downs and
injuries, and mining hauls. There's no server to run and no port forwarding. Who or what is around you is **not**
shared (Terms of Service).

1. One person clicks **Create group**, in the control window or on the **Group** tab. They get a code like `DL-7K3M-Q9XD-2HWT-P4NB-R8CF`.
2. Friends enter it under **Join a group**: the **Group code** field on the Group tab, or **Join…** in the control window. They leave **Relay address** empty. The app reconnects to your group on every start.

- **How messages travel:** through several public [Nostr](https://nostr.com) relays at once. Each app connects out to them, which works behind any router.
- **Your own relay:** if you'd rather have a relay you control, run the **[SC DataLink Relay Server](https://github.com/NoPaycheque/SC-DataLink-RelayServer)** on a Raspberry Pi, any PC, Docker, or Cloudflare's free plan. Its host gives you a group code and a **relay address** such as `ws://their-address:8787`, which goes in the Relay address field.
- **Private by design:**
  - Everything is end-to-end encrypted with the group code. Relays see only ciphertext: not who's in the group, and not what they shared.
  - Each install signs its messages, and a member's key is pinned, so nobody can post as someone else.
  - The app shares kills and losses, incidents, mining records and which server you're on. Never who's around you, screenshots, chat or PC details.
- **Anyone with the code can join**, so share it only with people you trust. **Start a new group** gives you a fresh code.

## FPS counter
Turn it on in the control window or on the Performance tab.
- **How it's drawn:** RivaTuner Statistics Server (RTSS) draws it inside the game's own frames, which adds no latency. The app offers to install RTSS from winget (it asks once), keeps it updated, and can close it when the app closes.
- **Fallback:** a click-through window over the game.
- **Measurement:** [Intel PresentMon](https://github.com/GameTechDev/PresentMon) reads Windows' frame-timing events. Nothing is injected into the game. It recognises frame generation: AMD AFMF, Intel XeSS-FG, Lossless Scaling and NVIDIA Smooth Motion.

## Your data
Everything stays on your PC, in `%LOCALAPPDATA%\SCDataLink\`. That's your settings, contacts, server names, blueprint log, and a log folder for each run, of which the newest 10 are kept.

**Phone or tablet:** Settings > General > *Phone or tablet* puts the Ship tab (status and Controls) on your phone over your home Wi-Fi. Scan the QR code once to pair it; a phone sees only the Ship tab, and you can remove it any time. Off by default.

**Game telemetry (Star Citizen 5.0+):** if you turn on *Game Telemetry* in the game and paste its passphrase into SC DataLink, the app reads the game's official local telemetry service (on your own PC, `127.0.0.1`). It uses it for the "Live from the game" card, the Ship tab, game notices, your exact balance on the Economy tab, death and fight clips, "Is it me or the server?", and (only if you turn it on) the flight recorder. **None of it is shared with your group or sent anywhere,** the passphrase stays in your settings file, and SC DataLink never sends commands to the game on its own. The only exception is the Ship tab's **Controls**, if you turn them on (off by default, and the game needs *Game Telemetry Actions* on too): each button you click sends that one action to the game, nothing more. Turn it off any time in Settings, or in the game.

**What's kept, and for how long** (all on this PC; delete any of it by deleting the file or folder):

| What | Kept | Delete it |
|---|---|---|
| Settings, including the telemetry passphrase | until you change them | Settings, or `settings.json` |
| A folder per app run (events, death screenshots) | the newest 10 runs | `sessions\` |
| Flight recordings (only if you turn the recorder on) | until the folder reaches your size limit (1 GB by default) | the Replay tab's **Delete**, or `flights\` |
| Your balance readings (mobiGlas or telemetry), blueprints, mining scans | kept, so the Economy and Mining tabs have history | `wallet.json`, `blueprints.jsonl`, `mining.json` |
| Group intel (whose ship a player destroyed) | one day | `intel.json`, or leave the group |
| Group mining records | the newest 5000 | `mining.json`, or leave the group |
| Players you or the app marked friendly / hostile | until you change them (the app marks a player who destroys your ship as hostile) | Settings > contacts, or `contacts.json` |
| Paired phones | until you remove them | Settings > General > Phone or tablet |

**Limitations:** the game's log doesn't contain everything (no on-foot kills, damage or targeting: [docs/game-log.md](docs/game-log.md)), screen reading depends on your resolution and HUD, and the game's telemetry can change with each patch (CIG says so), so a patch can break a feature until SC DataLink is updated. Telemetry features need Star Citizen 5.0 or newer.

**Support and privacy contact:** questions and bugs at https://github.com/NoPaycheque/SC-DataLink/issues. For anything private (a security or privacy problem), use **Report a vulnerability** on the repository's [Security](https://github.com/NoPaycheque/SC-DataLink/security) page: only the maintainer sees it. See [SECURITY.md](SECURITY.md).

The app only goes online for these (it never contacts RSI's website or game services):
- group messages, which are encrypted;
- update checks with GitHub;
- fresh mining, ship and blueprint data from this repository on GitHub;
- community prices from UEX Corp (uexcorp.space), only when you open Trade or ask for shop prices. Nothing about you is sent;
- RivaTuner installs, only if you agree.

## Build from source
Requirements: Windows, Python 3.12 or newer, and the Visual Studio 2022 C++ Build Tools (for PyInstaller's launcher).
```
build.bat                                              # venv, requirements, tests, then dist\SCDataLink.exe
.venv\Scripts\python.exe run.py                        # or run straight from source
.venv\Scripts\python.exe -m unittest discover -s tests # tests
```
Developer docs: [docs/](docs/README.md) covers architecture, every log marker, the dashboard protocol, releasing and testing. What changed in each version is in [CHANGELOG.md](CHANGELOG.md).

## License
- **SC DataLink:** © 2026 PartialLaugh, licensed under the [Apache License 2.0](LICENSE).
- **Credit:** if you redistribute it or build on it, include the [NOTICE](NOTICE) file and credit SC DataLink with a link to this repository.
- **Bundled components:** see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

## Not affiliated with Cloud Imperium Games
**This project is unofficial and independent. It is neither endorsed nor supported by Roberts Space Industries or
Cloud Imperium Games.**

SC DataLink is an **unofficial, third-party** fan project. It is not made by, affiliated with, endorsed or supported by
Cloud Imperium Games, Roberts Space Industries or any of their companies. Star Citizen® and Roberts Space Industries®
are trademarks of Cloud Imperium Rights LLC. SC DataLink uses its own name and branding and no game artwork or logos.
The telemetry schema in `app/sctelemetry/` comes from CIG's Star Citizen SDK and is under the Star Citizen Developer
Terms and Licence (see that folder, with CIG's NOTICE), not under SC DataLink's licence. The app shows all licences
and notices under Settings > General > *About, licences and privacy*, and each release attaches them.
