<p align="center"><img src="branding/sc-datalink-github-banner-v2.svg" alt="SC DataLink - tactical network telemetry" width="100%"></p>

# SC DataLink

A companion app for **Star Citizen** on Windows, and now on Linux too (see below). It reads the game's `Game.log` while you play and shows what it finds on a live dashboard in your browser:
- kills and deaths;
- the players the game shows you (party, friends, crew, the fights you're in), and a **datalink with your group**: who
  destroyed a member's ship, a member's kills, deaths and downs, mining hauls - what you'd otherwise say over voice;
- the server you're on, and whether you've already been there this session;
- money (including your balance, claims and repairs, read off the screen), your ships' losses and claim costs, contracts, blueprints;
- a lightweight in-game FPS counter;
- **game clips** through OBS: a hotkey, plus automatic clips when you die or get a kill ([docs/clips.md](docs/clips.md)).

It never touches the game: no game memory, no game files, no input sent to the game. It reads the log file Star Citizen
writes and, for a few things, your own screen.

> **Adjusting to the Star Citizen Terms of Service (0.19.4).** We went through the whole app against the game's EULA and
> Terms of Service and removed everything that broke them or came close: reading log lines that reveal players and
> ships the game doesn't show you, "Nearby ships", reading other players' names and Global chat off the HUD, the
> 30-day hostile dossier, automatic sharing of who is around you, and looking players up on RSI's website. SC DataLink
> stays a datalink: your group shares what anyone would say over voice. Details: **[docs/terms-of-service.md](docs/terms-of-service.md)**.
> It's a fan-made tool, so you use it at your own risk; CIG hasn't approved it, or any other third-party tool.

## Get it
1. **Download** `SCDataLink.exe` from the [latest release](https://github.com/NoPaycheque/SC-DataLink/releases/latest). It's one file with nothing to install.
2. **Run it.** Windows asks for admin, which the FPS counter needs.
   - If SmartScreen says *"Windows protected your PC"*, click **More info → Run anyway**. The exe isn't signed with a paid certificate.
3. **The dashboard opens in your browser.** A small control window shows the current server and how many players you've seen on it, has **Open** next to the dashboard address, and a **Save clip** button. **Closing that window stops everything.**

The app updates itself. Each update is signed, and an update is only installed if its signature checks out.

### Linux
Playing through Wine / Proton (LUG Helper, Lutris, Steam)? Download `SCDataLink-x86_64.AppImage` from the same
[release](https://github.com/NoPaycheque/SC-DataLink/releases/latest), make it executable and run it. You can also run
it from source. It finds the game inside your Wine prefix. The FPS counter and screen reading are Windows-only for
now (use MangoHud for FPS). Details and building it yourself: **[docs/linux.md](docs/linux.md)**. It's new, so
reports from Linux players are very welcome.

## What's inside
| Tab | What it shows |
|---|---|
| Overview | Headline numbers and the live feed |
| Combat | Your deaths and downs, and the fights you were in: your ships destroyed and ships you destroyed (other people's fights aren't shown) |
| Sightings | Players the game shows you (party, friends, crew, fights you're in) and what your group tells you, plus the threat board (a member's ship destroyed in the last 30 minutes) |
| Frequent Flyers | Players you keep meeting (all your logs) and your ship-kill record and K/D against each |
| Servers | The server you're on and whether you've **already been there this session**, plus this session's servers |
| Economy | Where your money goes: purchases, your balance (read off the mobiGlas), claims, repairs and refuels, other income, what each of your ships has cost you in losses and claims, contracts |
| Blueprints | Every blueprint you've received, kept across sessions |
| Performance | Game CPU and RAM, FPS per level, system info, switches for the FPS counter and live charts |
| Mining | Signature decoding, the group mining tally, what spawns where and the ore finder |
| Clips | OBS replay buffer, automatic clips and a browser for your recent clips |
| Raw log | The `Game.log` lines as they arrive |
| Group | Create or join a group, members online, relay connections |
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

The app only goes online for these (it never contacts RSI's website or game services):
- group messages, which are encrypted;
- update checks with GitHub;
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

Star Citizen® is a trademark of Cloud Imperium Rights LLC. SC DataLink is a fan-made tool, not affiliated with or endorsed by Cloud Imperium Games.
