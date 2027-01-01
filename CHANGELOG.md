# Changelog

Every release of DataLink, newest first. Each entry says **what** changed and **why**.

`tools/release.py publish` uses the section for the version being released as the GitHub release notes, and refuses to publish without one. Sections inside an entry: **Added**, **Changed**, **Fixed**, **Removed**, **Security**.

## [0.30.1] - 2027-01-01
**New name: SC DataLink is now DataLink**, an unofficial companion app for Star Citizen. CIG's terms ask community tools to use a name of their own and to mention the game only in plain text. "SC" wasn't clearly allowed or forbidden, so it's gone. Nothing moves and nothing is lost: your settings, builds, recordings, backups and group codes all keep working, and the app updates itself as before. The data folder keeps its old name (`SCDataLink`), and so does the MQTT topic (`sc_datalink/`), so your automations don't break.

### Added
- **Shipyard: suggestions.** Put in the parts you have, and the page shows the best next changes around them, most useful first, and works them out again after every change. Pick a goal (all-round fight, most damage, staying alive, low signature, quantum travel) and, if you like, shop parts only. **Keep** on a card tells it to leave a part alone. It counts the power your guns really get, guns that share an aim point, and only parts players can get.
- **Shipyard: missile locks.** Missiles show whether they lock on to IR (heat), EM or cross-section, with lock time, range and angle. You can narrow the list to one type and have the suggestions stick to it.
- **Shipyard: heat, EM and resistances.** Components show their EM and heat, their own health, the distortion they can take and what they resist, and the summary bar shows the ship's EM and heat for your parts and power split. The suggestions count them, and there's a goal for a low signature. Radars show their aim assist range and get suggestions too.
- **Mining: several ores in the ore finder.** Pick up to eight, and places are ranked by how many of them are there, with the odds for each and for any of them together. Ship, ROC and hand mining each have their own odds, and so has each kind of ground on Nyx I.
- **Planets: "I'm here".** Pick a place on the map, or any spot with the Note tool, and tell the app that's where you are. On Nyx I the game often names only the planet and never the outpost, so the app had nothing to go by and filled in nothing.

### Changed
- **Shipyard: shop prices are for 5.0** now that the wiki has them.
- **Mining: the spawn data is for 5.0** and now comes straight from the extracted game files instead of the wiki's pages. Every share was checked against a second source (329 of 329 the same). The odds themselves didn't change from 4.10.3, apart from the new Nyx I.
- **Mining: Jaclium and Saldynium have a place** in the ore finder (Hathor's Align & Mine caves), and Savrilium shows the Breaker Stations' geode.

### Fixed
- **Mining: best quality on Nyx I** was shown as 490 at most. It's up to 1000 there too.
- **Mining: the ore finder hid good places.** Mining bases in one asteroid belt each took a row and filled the list, so Quantainium showed none of the moons it's on, and Riccite, Stileron, Beryl and others missed places too. A belt is one row now.
- **Mining: wrong odds for Terminus and for caves.** Terminus had the rocks of Yela's asteroid belt mixed in, and caves showed chances like 458%. Yela's belt is a place of its own now, and caves are one place per system.
- **Mining: wrong rarity** on Corundum (it's Common) and Bexalite (it's Rare).
- **Mining: the ore finder's list is no longer empty** after the app restarts while its page is open. One failed request left "Pick an ore" without ores until you reloaded the page. It now tries again by itself. The list of mining locations had the same problem.
- **Planets: the map fills in while you fly.** Squares used to appear only when a flight ended at a named place, in a jump or in space.
- **Planets: closing the app no longer loses the flight you're on.**
- **Planets: the page says plainly when nothing is being filled in**, and how much of your flying will be added once you say where you are. "Ground seen" shows hundredths of a percent below 1%, so a first flight no longer reads as 0%.

## [0.30.0] - 2026-12-30
For Star Citizen 5.0. There was no 0.29.0 release: everything since 0.28.1 is in here.

**Known problem:** the CARGO line on the 5.0 mining HUD often can't be read, so what you mined from a rock may not be counted.

### Added
- **You** (new tab): your health, oxygen, food, water, place, money, contract and ship readings on one page, next to what you're wearing right now and what you've stored where. The game never lists your pockets or backpack, so the page can't either. Storage counts only what you moved in the current patch, because a new patch puts everything you own in one place.
- **Shield faces drawn around a ship** (Ship tab: Status, MFD and Board): a ship from above with each shield side as an arc and its percentage. The arc shrinks and changes colour as that side goes down, and lights up red when it's hit.
  - **Why:** four boxes of numbers took too long to read in a fight.
- **Thrust and brake** (Ship tab, Board): how hard you're speeding up or slowing down, as a bar with braking to the left and thrust to the right, and the time and distance you need to stop. It learns each ship from your own flying. The game doesn't send your throttle or brake, so this comes from your speed.
- **Server FPS in the FPS counter:** a line under your own, amber below 20 and red below 10. Needs telemetry with *Game Telemetry Debug Info* on in the game. You can turn it off in the small window or in Settings.
  - **Why:** when the game stutters, you see at once whether it's you or the server.
- **Mining: reads your screen three times as often, and only while the Mining tab is open.** Before, it read every 1.5 s, slowed down to every 4 s, and only in a ship it knew as a mining ship. Now the ship doesn't matter, and with another tab open it doesn't read at all.
  - **Why:** pings and rocks that were on screen for a moment got missed, and reading while you don't mine is wasted work.
- **Blueprints made with an ore:** type an ore in *Made with* (Blueprints) and get every blueprint that needs it, how much each takes, and the ones you own first.
- **Rock scans on the 5.0 HUD:** the composition moved to its own panel, which mixed up mass, resistance and the ore list. Each column is now read on its own, several times over, and the readings vote. Red text on a blue sky is read much better. One rock is one entry now, also when its numbers were misread along the way.
- **Keep the FPS counter up when you alt-tab** (off by default, small window or Settings), and **opacity sliders** for its text and the box behind it.
- **Long dropdowns are search fields now,** like the ship finder in the Shipyard: ships, places, planets, ores, blueprint kinds and every other list with more than five entries. Click and type a few letters: `arcl3` finds ARC-L3. Lists in Settings stay as they were.
- **Settings > General, tidied up:** sections on the left, one setting per line, and a box to find a setting by name.
  - **Why:** it had grown into one long page of tick boxes in no order.
- **Volume in the top bar:** a slider, quieter and louder buttons, and mute. It only changes SC DataLink's own voices and sounds, not your browser or your PC. It goes up to 150% for when the game is loud.
- **Planet maps** (new Planets tab): every planet and moon with the places you've been, the ground you've flown over, and the emptiest areas to look at next with distance and heading. It also lists what you can mine there. Your old logs fill in the places at once. *Fill in while I fly* adds the ground (off by default, this PC only).
  - **Take me there:** pick any place you've been, also mission sites that aren't on your starmap, like the Onyx facilities. You're told the closest jump, then guided in by heading and distance.
  - The game never tells an app where on a planet you are. Your track is worked out from heading and speed between named places, and corrected at each one. Paste `/showlocation` to place yourself exactly.
  - **Why:** when you're mining or exploring, you want to know where you haven't looked yet.
- **Reputation** (new tab): your rank with the 5.0 guilds and every faction, what the next rank needs, and the contracts you can take now that pay the most. Counted from your logs, so it's "at least"; type in the real number and it counts on.
- **Sunrise and sunset:** how long it stays light where you are, and at every place on the planet maps.
- **Memory warning:** 5.0 can use more than 55 GB, and grows. You're told before memory runs out, so you can restart somewhere safe.
- **What I want to make** (Blueprints): pick blueprints, get the materials added up and the fewest places to mine them.
- **Trade there and back,** and what your own cargo runs really earned.
- **Quantum range from your own jumps,** and a warning when a jump is longer than your tank.
- **Backup:** settings, voices, looks, maps and records in one file, without passwords.
- **Nyx I in the mining data,** with the ground each ore is on. Its rocks give half the usual signature, so nothing there was recognised before.
- **A new look, and seven more to choose from** (Settings > General > Look). The menu moved to the left side and is grouped (Fly, Plan, You, App), text is larger, tables fill their cards. Pick **Tactical**, **Bridge** (calm, rounded), **Cockpit** (grey metal, dark screens, real keys), **Racer** (petrol, pale blue, an orange stripe), **Velvet** (deep wine, thin type), **Phosphor** (green terminal), **Glass** or **Ledger** (made for reading). Each works in Dark, OLED and Light.
- **Make your own look.** *Make my own look* gives you a commented CSS file. [docs/themes.md](docs/themes.md) explains every setting. A look someone sends you can't load anything from the internet.
- **Quantum tab: plan stops in empty space.** Click a spot on the map and get "jump toward ARC-L3, stop with 23.3 Gm left, jump toward CRU-L5, stop with 8.4 Gm left", always with the fewest jumps that get there. It also finds **ways around trouble**, also through the gateways to another system, that stay out of areas you mark and arrive off the lines people usually wait on, and **quiet spots** far from everything. *Guide me* counts you down to each stop from the game's telemetry and corrects the next jump if you stopped a little early or late. Name and save your spots.
  - **Why:** an interdictor has to sit on the line you fly. Working out a line nobody expects was paper and a calculator until now. The app doesn't know where players are, and you end each jump yourself.
- **Quantum tab: set a snare.** For Mantis pilots: pick a route and get where to sit so ships on it pass within the snare's 20 km, or one spot near a gateway or station that covers several routes at once. *Show cargo routes that pay* lists the jumps the best-paid runs share, from UEX's prices.
  - **Why:** you asked for it. 20 km is tiny on a line millions of km long, so guessing doesn't work. It's map geometry and public prices: the app doesn't know where anyone is, and uses no telemetry for this.
- **A ship that remembers you** (Settings > Ship voice, off by default). Now and then your ship says something about your history together: hours flown, the place you died last week, a new best landing. Every word comes from your own logs and landings, so it can't make things up. It stays quiet in a fight and near the ground.
- **Make each ship's voice.** In the **voice studio** you describe a voice ("a gruff American man, dry and tired of everything"), choose from three takes, and write what it says for each moment: warnings, landing grades, quantum, gear, power. You also say how: urgent, sleepy, amused. It stays the same person either way: every line is made five times and the take closest to the voice is kept. Render it once and the app only plays sound files in flight, so warnings are instant and your graphics card stays free. Share a voice as a file, and others can use it without the studio. The studio is a 3 GB download and needs a graphics card with about 5 GB free. A smaller **quick voice** (120 MB) works on any PC. The **sound booth** says any words you type. **Storage** shows what each voice takes up and deletes voices, lines, remarks or everything no ship uses. Old takes clear themselves. The play button always plays the words as you just typed them, and makes them first when they're new.
  - **Why:** phones now let you tune their assistant's voice. Your ship deserves one more than your phone does. The first version read everything live with a small model, and it sounded like a robot.
- **Beat your ghost.** On approach, the Ship tab shows you against your own best landing in that ship. **Flight school** (Career) gives medals for soft touchdowns, quick landings, hovering, precise quantum stops and beating your ghost.
- **Shipyard: share out the power.** Click segments onto weapons, thrusters, shields, coolers, radar and the rest, or start from Balanced, Fight, Get away, Travel or Low signature. You see shield regen, gun power and cooling change, and your split is saved with the build.
- **Industry tab:** a hauling planner fed by your contracts, trade runs with UEX prices, refinery and rental timers, where you left your items, what re-gearing costs after a death, and which mining laser breaks a rock.
- **Career tab:** your last session on one page with its clips, hours and records from all your old logs, whether each ship earns its keep, graded landings, what your deaths have in common, and crashes and lost connections explained, with a bug report to copy.
- **Blueprint collection:** everything you have and don't, the recipe, and which contracts can award it. Blueprints named in old logs count too.
- **The Board** (Ship tab): your own layout. Drag panels, resize them, and give a ship its own layout.
- **Your own alerts,** spoken or with a sound, and your own limits for the built-in callouts.
- **A ground warning that knows your ship.** It learns how hard each ship brakes and counts down to the last moment you can still stop.
- **Voice commands:** press a key, say "landing gear", one action is sent. Offline, off by default.
- **HUD over the game,** off by default: hull, height, jump time, warnings, timers.
- **Streamer mode** hides your name, group code, servers and money. **Five more overlays:** money made, death counter, jump, contract, and where you are, shown two minutes late.
- **Readings for home cockpits and smart lights** over MQTT, on your home network only.
- **Translations by the community.** *Translate it yourself* (Settings > General) gives you a file with every English text. Fill it in, pick it, and share it on GitHub. German, French and Spanish starting points are included.
- **Shipyard on Star Citizen 5.0 data,** with what the patch did to your build, a rough time to destroy any ship, armour, and heat and electromagnetic signatures.
- **Player names are links** to their public page on Star Citizen's website. SC DataLink never reads that page.
  - **Why all this:** we compared SC DataLink with 60 other Star Citizen tools and closed the gaps that fit the rules. What we left out breaks CIG's terms: sharing party shields, nearby-ship alerts, automatic player lookups.
- **Ground warning** (on by default; Settings > General): *TERRAIN*, then a blinking **PULL UP** on the Ship tab when you're descending fast close to the ground. It's worked out from your height above the ground and how fast you're sinking. Quiet when landed, in quantum, or landing with the gear down.
- **Themes: Dark, OLED dark, Light, or Follow Windows** (Settings > General > Theme; the ◐ button in the top bar steps through Dark, OLED and Light). **OLED** is true black with thin borders between panels.
  - **Why:** you asked for it. On an OLED monitor or phone, black pixels are switched off: less glare beside the game at night, and less burn-in from panels that sit still for hours. The choice is kept per browser, so your phone can use OLED while the PC stays on Dark.
- **Spoken callouts** (off by default): pop-ups, fuel and ground warnings said out loud in your browser's own voice, on the PC or your paired phone. With them on, three more sets you can switch off one by one (Settings > General):
  - **landing:** your height on the way down (500, 100, 50, 20, 10), *check gear* when you're low and slow with the gear up, *sink rate* when you come down too fast with the gear out, and *touchdown*;
  - **combat:** *shields low*, *shields down*, *hull at fifty percent*, *hull critical*, *missile* and *shields powered off*;
  - **quantum:** *quantum ready*, *arriving* and *quantum travel complete*.
  - **Why:** of the 17 community telemetry tools, only one free tool talks to you on approach; the other voice pack costs about $33 a year. The game already sends everything needed, and the browser's voice costs nothing and stays on your PC. It only speaks: you still lower the gear yourself.
- **Landing view** (Ship tab, on by default): below 150 m it shows your height above the ground, how fast you're coming down (and how many seconds to the ground), the gear and your speed, big, and goes back to hull and shields once you've landed or climbed away. There's also a *Landing* page for the MFD screens.
  - **Why:** on a pad you look at three numbers, not at the shield faces. Other dashboards switch views like this by themselves, and it's display only.
- **Stream overlays for OBS** (Clips tab): four see-through pages for an OBS Browser source: your ship (hull, shields, faces, missile warning), your vitals, your flight numbers, and your latest deaths and kills. Copy the address into OBS and size it.
  - **Why:** other telemetry tools ship dozens of stream widgets; SC DataLink already has the numbers and talks to OBS. Only your own ship and your own fights are shown.
- **A read-only local API** (`http://127.0.0.1:3970/api/live`, [docs/local-api.md](docs/local-api.md)) for VoiceAttack, Stream Deck scripts and similar programs on your PC: the live telemetry view, your ship and the game's version, as JSON.
  - **Why:** other tools publish one so you can build your own panels. Ours only reads: CIG allows one game action per click, so there is no way for a script to press anything, and its page reminds you that a program which sends the telemetry off your PC breaks CIG's terms.
- **Fuel time left:** "~12 min at this burn" under Fuel and on the MFD, from how fast your hydrogen fell over the last minute, with a pop-up at 10 and 5 minutes once the tank is half empty.
- **Lost health maximum:** when an injury lowers your maximum health, the health gauge, the MFD and Overview say "max 80% until treated".
- **Ballistic or energy fire, and from which side** (Ship tab, Overview, MFD, Replay). When your hull loses health with the shields still up, it says **BALLISTIC FIRE**: ballistic rounds go straight through shields (a collision can do it too). When the shields drain and the hull holds, it's **ENERGY FIRE**; with the shields down, **HULL HITS**. On ships with shield faces, the face that took the hit lights up and the banner names the side (front, back, left or right). Each fight on the Replay tab gets a **Fire** column.
- **Death card:** when you die, a card on Overview and the Ship tab says what your own last 30 seconds show: "went down after ballistic fire from the left (hull 87% to 0%)", "hit the ground at about 170 m/s", "blood oxygen ran out", "you'd been downed before this". It draws hull, shields and health over those 30 seconds, and adds the log's cause when the log has one. Dismiss it when you're done.
- **Ask tab (experimental, optional AI).** Ask SC DataLink in plain words: "where can I mine Hadanite?", "how do I pair my phone?", "how is this session going?". A small AI (Qwen2.5 1.5B) runs on your own graphics card, inside your browser, and answers from the app's help pages, its mining data and your own session's numbers, with the pages it used listed under each answer. Nothing is downloaded until you click Download (about 880 MB, checked against pinned SHA-256 hashes). Nothing you ask leaves your PC, it can't press anything or change settings, and it frees its graphics memory after 5 idle minutes. It shows which graphics chip it's using and how fast it writes. On a slower chip, such as the graphics built into your CPU (a good choice while playing, since the AI then takes nothing from the game), it gets shorter notes so answers come in about 15-25 seconds instead of 30-40. Not on a paired phone.
  - **Why:** to make the help and the mining data quicker to reach. We tested three small models on the same questions. The two smallest ignored the help they were given and made up tabs, keys and places, so only the 1.5B is offered. It can still be wrong, so check what it says on the tab it points to.
- **Shipyard tab: a ship builder.** Pick any of 307 ships and vehicles (the one you're flying comes up first), then swap guns, turret guns, missile racks, missiles, shields, power plants, coolers, quantum drives and radars. Only parts that fit are offered: the right size and type, and ship-only parts only on their own ship. It adds up pilot DPS and alpha, turret DPS, missiles and their damage, shield HP and regen, power use against the power plants' output, and quantum speed. Each total shows the change from the stock loadout, and a bar shows the pilot guns' physical / energy / distortion split. Each part shows the cheapest shop that sells it, and the ship shows where to buy or rent it. Save builds on your PC, or copy a build code (`SCDL1:...`) to paste in Discord or into someone else's SC DataLink. Not on a paired phone.
  - **Why:** you can try loadouts next to the game without opening a website, and the numbers work offline. The data is the Star Citizen Wiki's public game data (credited on the tab), refreshed from GitHub at most once a day so a new patch's numbers arrive without a new release. Shop prices are UEX Corp's. SC DataLink doesn't read the game's own files for this, even though the data would stay on your PC: the EULA forbids software that collects information "from or through the Game" whether it's shared or not. For pilot DPS, a turret the pilot can fire counts as the pilot's, as on the wiki; our totals match the wiki's on 606 of 614 checks.
- **Save a copy to share** (Replay tab): a copy of a recording without your handle, aUEC balance, contract ids or server, so you can share a fight without sharing who you are. It goes in `flights\shareable\` and is only made when you click.
### Changed
- **Shipyard: a note when your game is newer than the data.** Right after a patch the Star Citizen Wiki needs a few days to catch up. The Shipyard says so above the ship whenever your game (from the log) is a newer patch than its numbers, and the app picks up the new data by itself once it's out.
  - **Why:** without it, a 4.10 DPS number looks like a 5.0 one.
- **Economy: the balance says where it came from.** With the game's telemetry on, the balance tile says "from the game's telemetry" instead of "read from your mobiGlas", and the hint for claims and repairs no longer tells you to open the mobiGlas. Reading the screen was already switched off while the telemetry gives the balance; the setting now says so.
  - **Why:** the telemetry's number is exact, and CIG hasn't said yet whether reading the screen is fine, so the app prefers the telemetry whenever it can.
### Removed
- **SC DataLink no longer closes itself after an hour without Star Citizen**, and the setting is gone. It stays open until you close it.
  - **Why:** the voice studio renders while you're not playing, and the timer could close the app in the middle of it. The timer was there so old versions didn't keep running. Required updates already install by themselves once the game is closed. While the app is open, your group sees you as online.
- **Building for Linux.** `build.sh`, its page and the check on GitHub are gone. It was never supported or tested. SC DataLink is a Windows app.
### Fixed
- **The ship's voice stayed silent while the volume buttons beeped.** Browsers keep a page quiet until you click in it, also after it reloads itself, and the first click only woke the beep. Now it wakes every sound. If your browser blocks the voice, the page says so. A new headset or a slept screen can't leave the voice playing into nothing either.
- **Where I left my things** names storages again: 5.0 writes a different line for them.
- An open page now reloads itself after an update of any of its files, not only the main ones.
- **Finished contracts counted as zero in 5.0.** The game stopped writing "Contract Complete". Contracts, reputation, Economy and Career count again, also from old logs.
- **Switching to NAV looked like an attack.** NAV turns the shields off. That showed "ENERGY FIRE", said "shields down", and could save a fight clip.
- **False warnings:** thrusters during every quantum jump, and weapons whenever the guns had less than full power.
- **The ground warning came too late on a fast dive,** because the game sends no height above ground when you're high up.
- **Smaller ones:** objectives reading "Waves Defeated: %ls", a compass stuck in deep space, the server name vanishing after a second, and one downing counted twice.
  - **Why:** most of this was fixed before we could fly in 5.0 ourselves. Other projects found these in real sessions and wrote them down. They're credited in docs/telemetry.md.
- **Group messages meant for someone else** were logged as a bug.
- **Shipyard power and shields were too high on many ships.** Two power plants were simply added up (the Hammerhead showed 48, it makes 30), and spare shield generators that can't run at the same time counted as shield health.
- **False low-fuel warning.** Some ships report an empty tank with the engines off. The app then said "0 minutes of hydrogen left" on a full ship. It now shows no reading until the engines run.
- **Weapon names on the MFD** read "CF-227 Badger Repeater" instead of "KLWE_LaserRepeater_S2_1003628226818".
- **The weapons light goes out with the ship.** The game keeps reporting weapons as powered after a shutdown.
- **Jumps to a station say the game doesn't name the stop,** and vehicles the game sends no readings for say so too. The door-lock button left the default set, because the game ignores it.
- **Shipyard data versions compared as numbers,** so a 4.10 data file counts as newer than a 4.9 one (it was compared as text).
- **Readings the game sends when it has none.** Radar altitude reads 3.4e38 with no ground below, and outside temperature reads -273.15 °C in space and just after spawning. They now show as no reading, so there's no absurd "above ground" figure and no cold warning on the Outside tile in space.
- **Why:** we couldn't play-test at the time, so these come from what other open-source telemetry projects found in real sessions. No code was copied; they're credited in THIRD-PARTY-NOTICES.md.

## [0.28.1] - 2026-12-25
### Changed
- **Updating internal documents on how releases and updates are handled in the future.** Each version now gets its GitHub release before work on the next version starts, so no release is ever published ahead of an unpublished one. `tools/release.py` refuses to publish if a newer version in this changelog has no release yet. The rule is in `docs/releasing.md`. Nothing in the app itself changed.
- **Why:** 0.28.0 went out before 0.27.0 had a release page. Keeping the rule in the repository means it comes along to any computer the project is worked on.

## [0.28.0] - 2026-12-24
### Added
- **"Is it me or the server?"** (Settings > Performance, and a line under Game FPS on Overview). Turn on *Game Telemetry Debug Info* in the game, and SC DataLink reads the game's own numbers over the last 20 seconds and says plainly what's holding the game back:
  - **the server** (its FPS is low, or it hitches): rubber-banding, late hits, slow doors. Not your PC; another server can be better;
  - **your connection** (packet loss, a high or jumpy ping);
  - **your PC** (low FPS), and which part: the game's main thread, the render thread, the graphics card, or video memory filling up. Each comes with what to do about it.
  - **Why:** when the game feels bad, you can't tell whether to change settings, your connection or your server. The game already measures all of this; now you can see it in one place.
  - The limits are rules of thumb (listed in `app/perfdiag.py`), not CIG's.
### Changed
- **Checked against CIG's licence, trademark page and asset licence again**, line by line ([docs/terms-of-service.md](docs/terms-of-service.md)):
  - **The licences are visible in the app** (Settings > General > *About, licences and privacy*) and **attached to every release**: SC DataLink's, the third-party notices, and CIG's Star Citizen Developer Terms and Licence with its NOTICE, which now ships with the telemetry schema. **Why:** CIG's terms say to include the licence and notices "with every copy", and inside an exe nobody could see them.
  - **The flight recorder is now off until you turn it on** (it was never released on). **Why:** CIG's terms say a tool should process only what the player chose.
  - The README, the About card and every release carry CIG's own wording: "This project is unofficial and independent. It is neither endorsed nor supported by Roberts Space Industries or Cloud Imperium Games."
  - The README's *Your data* now lists what's kept, for how long and how to delete it, and the app's limitations; **SECURITY.md** says how to report a security or privacy problem privately, and what the maintainer does (including telling RSI within 24 hours if players are at risk).
  - The banner's tagline says "group telemetry" instead of "squadron telemetry", so it doesn't echo CIG's *Squadron 42* name.
  - The exe's Windows file properties now say "unofficial companion app for Star Citizen" and carry the trademark line.
  - Fixed: the data docs said group intel is kept 30 days; it's been one day since 0.19.4.
- **Linux is no longer supported.** Releases no longer carry an AppImage, and the Linux build on GitHub is turned off. There is one unsupported `build.sh` left in the repository for people who want to try a native build; `packaging/linux/run_from_source.sh` is gone. **Why:** Star Citizen isn't built for Linux. It runs inside a Wine / Proton prefix, so a companion app belongs in that same Windows world, and SC DataLink won't push itself into a player's prefix. See docs/linux.md.

## [0.27.0] - 2026-12-24
### Added
- **Flight recorder and the new Replay tab.** While the game's telemetry is on, SC DataLink keeps what it sends, and the Replay tab plays a flight back as a timeline: your hull, shields and health over time, the fights shaded (found with your Fight clip thresholds), missile and taking-hits warnings, downs and deaths. Move over it to see the exact moment: time, ship, place, hull, shields, health, speed. Each fight gets a row with how much hull, shields and health it cost, a zoom, and **Play clip** when an OBS clip covers it, which opens the clip at that moment.
  - **Why:** after a fight you want to know what happened: how fast the shields went, when you were downed, whether the clip caught it.
  - **Stays on your PC:** the recordings are in SC DataLink's data folder (`flights\`), never shared or uploaded, and a paired phone can't open them. About 3-6 MB an hour; the oldest go above the size limit (1 GB by default).
  - **Off until you turn it on** (Replay tab > *record my flights*): CIG's terms say a tool should process only what the player chose.
  - The files use the Star Citizen SDK's own capture format (gzip-compressed), so developers can replay them in the SDK's mock server.

## [0.26.0] - 2026-12-24
### Added
- **Game notices:** a pop-up when you get a new contract, complete an objective or get a new one, finish or drop a contract, when your CrimeStat goes up or is cleared, when you enter a new place, and when you enter or leave an armistice zone. Also when a timed contract has 5 and 1 minutes left. On a paired phone too, with an optional short sound (Settings > General > Game telemetry).
  - **Why:** the game sends no event for these, so you'd only notice by watching the tiles. The rules follow CIG's own Telemetry Viewer: nothing that's already there when the app connects is announced, and a count moving inside an objective ("2/5 boxes") isn't a new objective.
- **Contract countdown:** the time left on a timed contract, ticking every second, on Overview, the Ship tab's Status view and the MFD nav page. The game sent the deadline already; it just wasn't shown.
- **Peak G** next to the G-meter on the MFD flight page, and a **Reset peak G** button in the SCM controls (one click = one action, as always).
### Changed
- **Warning colours now use CIG's own levels** from the Star Citizen SDK's field catalog, the same as the Telemetry Viewer and StarDeck: health and blood oxygen (50 / 25 / 10 %), body temperature (35.5 / 35 / 34 and 38 / 39 / 40 °C), outside temperature (-20 / 40 °C), radiation (0.3 / 0.7 / 1.5) and fuel (50 / 20 %). A radiation alert shows on the Status view.
- **More Controls buttons light up** when they're on: every flight assist (stick precision, gravity and wind compensation, stability, IFCS core, cruise, command behaviour), night vision, the weapon HUD toggles, and "Ship power" only when everything is powered. The pairs come from CIG's field catalog.

## [0.25.2] - 2026-12-23
### Added
- **[AUDIT.md](AUDIT.md): a map for anyone auditing SC DataLink** against Star Citizen's Terms of Service and CIG's Developer Terms. For each rule (one click = one action, no macros, official interfaces only, telemetry stays local, the phone, never touching the game, the log, the screen, the group, clips, what goes online, free and independent) it says which file and function to read, what you should see there, what to search for, and which test checks it. A 15-minute audit path is at the top.
  - **Why:** the owner wants the app fully auditable, and pointing straight at the code makes an audit fast.
  - A new test (`tests/test_audit_map.py`) checks that every file, function and test the page names still exists, so the map can't go out of date when code moves.
### Fixed
- The README's "goes online" list now includes the mining spawn data download from this repository.

## [0.25.1] - 2026-12-23
### Changed
- **Clear about the rules, everywhere.** The README has a new **Fair play** section: how SC DataLink stays inside Star Citizen's Terms of Service and CIG's Developer Terms for the official telemetry (one click = one game action, no macros or automation, nothing sent to the game on its own, telemetry stays on your PC and your own phone, official interfaces only, free).
  - **Why:** the author has accepted CIG's Star Citizen Developer Terms for the telemetry features (0.20.0+), and players should be able to see exactly what the app does and doesn't do.
- **Unofficial third-party app, said plainly:** the README, every page in `docs/`, THIRD-PARTY-NOTICES and every GitHub release now say SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium Games or Roberts Space Industries. The Developer Terms ask community releases to say so.
- `docs/terms-of-service.md` has a rule-by-rule table of CIG's Developer Terms and how the app follows each one, plus fight clips and the MFD view. A test checks that the notice stays on every page.

## [0.25.0] - 2026-12-23
### Added
- **Fight clips** (Clips tab, off by default, needs the game's telemetry): a clip of each fight, saved when it's over.
  - **A fight starts** when you take a burst of damage (on foot: 10 % of your health within 3 s; in a ship: 5 % hull or 30 % shields), when you're downed, or when you shoot (experimental, below).
  - **It keeps going** while things happen: more hits, healing with a medgun, being revived, the taking-hits or missile warning, your gunfire. Once it's been quiet for a while (15 s on foot, 20 s in a ship), the clip is saved, so the clip ends just after the fight does.
  - **Sliders** for every threshold: how much damage starts a fight, how long it must be quiet before it's over (on foot and in a ship), and at most one fight clip every N minutes.
  - **OBS clips can't change length** (the replay buffer always saves all of it), so a fight longer than the clip length is saved in parts. For long fights, set the clip length to 120-180 s.
  - A kill or a down during a fight goes into the fight clip's name instead of a clip of its own. Dying ends the fight: the death clip already holds it.
  - **Your own shooting** as a trigger is a test: the game sends a gunfire value for controller rumble, and whether it moves for hand-held guns isn't known yet. The card shows what it saw this run, so one fight tells you.
  - **Recording a whole session?** Start the recording in OBS: each fight gets a chapter marker (OBS 30.2+, Hybrid MP4), and a `.markers.txt` with each fight's time is saved next to the video.

## [0.24.0] - 2026-12-23
### Added
- **MFD view on the Ship tab:** four screens like the cockpit's, and you pick a page for each (the arrows or the name). Pages:
  - **Power:** the warning panel (PWR, WPN, THR, SHLD, COOL, QDRV, RADR, PROX, HIT, MISL, lit like in the cockpit) and each system group on or off.
  - **Flight / IFCS:** every flight assist (coupled, G-safe, stick precision, speed limiter, proximity assist...) and the instruments (speed, G, altitude, height above ground, vertical speed, heading, air density, boost, gear, VTOL).
  - **Weapons:** preset, each weapon ready / not ready / no power, gimbals, staggered fire, countermeasures.
  - **Shields & hull,** **Nav & quantum** (drive, destination, arrival, fuel, doors) and **Self** (your vitals).
  - Two screens across, one on a phone, four in a row on a 32:9 screen. They only show: buttons that act are still under **Controls**.
- **Your vitals on foot:** when you're not in a vehicle, the Status view shows health and blood oxygen big, plus hydration, food, body temperature, heart rate, the temperature outside and whether the air is breathable, radiation and gravity. Warnings for low health, low oxygen, thirst, hunger, overheating or too cold, and intoxication. (The thresholds are SC DataLink's own; the game doesn't send any.)
### Changed
- **More Controls buttons light up:** decoupled, G-safety, speed limiter, proximity assist, staggered fire, VTOL, doors, door locks and ship power now show ON / OFF from the game's telemetry.

## [0.23.0] - 2026-12-21
### Added
- **The Ship tab on your phone or tablet.** Settings > General > *Phone or tablet*: turn it on, click **Connect a phone** and scan the QR code with your phone's camera. The phone then shows the Ship tab, status and Controls, over your home Wi-Fi, so a phone or tablet next to your keyboard works like a button box.
  - **Pairing:** the QR code works once, for 5 minutes. Each phone gets its own key, and you can remove a phone any time (it stops working at once). Up to 8 phones.
  - **A phone sees only the Ship tab.** No settings, files, clips, history or group; the app only sends it the telemetry and the few settings that tab needs. Buttons on the phone work like on the PC: one tap, one action.
  - **Only on your home network:** SC DataLink opens the phone address only on a private network address (like 192.168.x.x), never a public one. The game stays on *Local Only*. Windows may ask whether SC DataLink may use the network: allow it on private networks.
  - **Why it's allowed:** CIG's terms keep telemetry on the player's devices unless their documentation permits a transfer and the player turns it on, and the game's own docs offer other devices on a trusted network (*Local Services Access = External*). Like that setting, the connection isn't encrypted, so use it only on a network you trust.
### Changed
- **Ship controls fill the width** of the screen (bigger buttons on a second monitor or a phone), and **Edit buttons** shows the whole list instead of a small scroll box.

## [0.22.0] - 2026-12-21
### Added
- **Ship controls** on the Ship tab: big buttons for your ship's switches, for a second monitor or a touch screen.
  - Shield, weapon and thruster power, lights, gimbal lock, staggered fire, decoupled, G-safety, speed limiter, landing gear, VTOL, doors, and **any other action the game offers** (the game decides the list, depending on your seat; MFD screens too if the game offers them).
  - **A set of buttons for each mode:** Always, SCM, NAV, landing, quantum, mining, salvage and scanning. The right set comes up by itself when your mode changes, or pick one. "Edit buttons" lists everything your game offers.
  - Buttons light up when the game says that thing is on (lights, power, gimbal lock, gear).
  - **Each click sends exactly one action. Nothing is ever sent on its own,** and there are no multi-action presets. CIG's terms for the game's telemetry allow commands "that the player deliberately initiates" and forbid automation and prohibited macros.
  - **Off by default.** It needs *Game Telemetry Actions* = Yes in the game's options (Comms, FOIP, VR & Head Tracking) and "Turn on Ship controls" on the Ship tab. **New and not yet tested with the live game.**
### Security
- **Only the dashboard can use SC DataLink's local API now.** Any website open in your browser could send requests to `127.0.0.1:3970` and, for example, change settings or start an update. With game actions behind the API, that had to stop: requests must now come from the dashboard itself (requests from other sites, and from site names that point at your PC, get refused).
### Changed
- The project's rule on game actions went from "never" to "only one per click", and the ToS tests check that.

## [0.21.0] - 2026-12-20
### Added
- **The Ship tab is back, this time with live hull and shields.** It was removed in 0.17.0 because the game log never had them. Star Citizen 5.0's game telemetry does, so the tab now shows what you'd want to glance at on a second monitor in a busy fight:
  - **hull and shields** in big numbers and colour-coded bars that flash when they drop, plus how much you lost in the last 10 seconds;
  - **shields per side** (front, back, left, right, or front/back or a bubble, depending on the ship);
  - **the cockpit's warning lights as big banners**, missile and "taking hits" first, blinking when they blink in the cockpit, and a banner when the shields are powered off;
  - countermeasures left (decoys / noise), guns ready, boost reserve, fuel, speed and G, systems switched off, and server FPS (so you can tell lag from your PC);
  - a **Full screen** button, and `http://127.0.0.1:3970/#ship` opens straight to it.
  - It needs Game Telemetry on in the game (see 0.20.0). **New and not yet tested with the live game.**
### Changed
- In a ship, the telemetry reaches the dashboard 4 times a second instead of twice, so hull and shields keep up with a fight. Out of a ship it stays at twice a second.

## [0.20.0] - 2026-12-20
### Added
- **Live from the game: Star Citizen 5.0's official telemetry.** Star Citizen 5.0 can send your ship and character to companion apps while you play, and SC DataLink can now use it. Turn on **Game Telemetry** in the game (Options > Comms, FOIP, VR & Head Tracking, at the end of the list), copy its passphrase, and paste it under Settings > General > Game telemetry. Then:
  - **Overview** gets a "Live from the game" card: your ship's hull and shields, quantum travel (destination and ETA), fuel and speed, warning lights, your health and oxygen, where you are, the jurisdiction and armistice, your CrimeStat, your tracked contract and your balance. With **Game Telemetry Debug Info** on in the game, it also shows FPS, ping, server FPS and the server's name.
  - **Your balance is exact.** The Economy tab gets it straight from the game instead of reading the mobiGlas off the screen (that reading pauses while the telemetry gives the balance).
  - **Death clips hold the fight, on foot too.** The game log only writes an on-foot death when you respawn, so those clips came too late (see 0.19.11). The telemetry reports your death when it happens, and the clip is saved like a ship death.

  Why: CIG added this service in 5.0 for exactly this kind of app, and it's the game's own data rather than guesses from the log or the screen. **It stays on your PC:** nothing from it is shared with your group, and SC DataLink never sends anything to the game. That's what CIG's terms for the service require. Everything else works as before without it.

  **New and not yet tested with the live game** (it was built from CIG's documentation and tested against a stand-in for the game). If the card says it's waiting or the passphrase was refused while the game runs with Game Telemetry on, please report it.

### Changed
- **Checked against Star Citizen 5.0.** 5.0 went LIVE on 18 December. A real 5.0 session (from the PTU) was replayed through SC DataLink, and everything it reads still works: kills, your deaths, ship losses, shops and kiosks, server joins and errors, party, friends, jurisdiction, armistice and contract notifications, quantum arrivals, and the PC advisor's performance summaries. The 5.0 changes to the login line and the main-menu disconnect were already handled in 0.16.0. A few lines didn't come up in that session, so they're still unchecked on 5.0: leaving the pilot seat, choosing a quantum destination, retrieving a ship, med bed heals and failed contracts. If one of those stops showing, that's why.
- **The PC advisor no longer names your upscaler on 5.0.** 5.0 stopped writing which upscaler it uses (the "FSR initialized" line) to Game.log. The advice still works, but says "upscaling at 67%" instead of "FSR at 67%".
- **Sharpening in the USER.cfg editor** now notes that 5.0 took Sharpening out of the game's graphics menu, so the game may ignore that setting now. The card already says so after a launch if it does.

### Fixed
- **Linux: the history from older logs could be missing.** The game names its old-log folder `logbackups` (lower case). Windows doesn't care about case, but Linux does, and SC DataLink only looked for `LogBackups`. It now finds either.
- **Fixes from a full code review** (not released before):
  - an update could download twice, or start while Star Citizen was still running if Windows briefly failed to list processes;
  - one bad batch of log lines could stop the app following Game.log for the rest of the session;
  - two genuine purchases in the same second were merged into one, so spending was undercounted;
  - the PC advisor's CPU FPS was a copy of the overall FPS;
  - opening folders didn't work on Linux;
  - smaller crash guards for deleted clips, hand-edited settings and malformed group messages.

## [0.19.11] - 2026-12-14
### Fixed
- **Clips of on-foot deaths showed the death screen and respawn instead of the fight.** The game doesn't log an on-foot death when it happens. The only line it writes comes about 2 s before you respawn, which can be a minute later. SC DataLink then waited another 12 s, so the clip held the time after your death. On-foot death clips are now saved as soon as that line appears. If you stay on the death screen longer than your clip length, the death is still too far back: use a longer clip (90-120 s). Deaths in ships, ship kills and downs keep the 12 s delay, because the game logs those when they happen.

## [0.19.10] - 2026-12-14
### Added
- **Star Citizen settings advice in the PC advisor.** The scan now also reads the performance summary the game writes to Game.log each time a level unloads, along with the resolution, upscaler and render scale it was using. It works out whether the CPU, the graphics card or memory held the game back in your slowest areas and in lighter ones, then suggests settings for that:
  - less upscaling when the graphics card has room to spare and upscaling only softens the picture;
  - upscaling on, or one step further, when the graphics card is the limit;
  - view distance, lights and particles when the CPU is the limit;
  - your FPS cap and VSync, hitches, and memory.

  Why: the right settings depend on what limits your PC. Lowering the resolution does nothing on a CPU-limited PC, and upscaling you don't need costs sharpness for nothing. The game only times the graphics card while its info overlay is on, so when that's missing the advice says so and infers the CPU limit from the CPU figures.

## [0.19.9] - 2026-12-14
### Added
- **PC advisor** (Settings -> PC advisor). Click "Scan my PC" and SC DataLink checks what most often makes Star Citizen run slower than it could, then lists suggestions with the gain to expect and a button that opens the right Windows page. It checks:
  - RAM: amount, sticks, and whether it runs at the speed it's sold at (XMP / EXPO off is common and costs a lot of FPS);
  - the page file, the drive the game is on and free space;
  - the CPU, the graphics driver's age and video memory;
  - the power plan, Game Mode, GPU scheduling, Xbox Game Bar background recording and Memory integrity;
  - monitors running below their refresh rate, and old shader caches;
  - OBS recording on the CPU, and big programs in memory.

  It only reads settings and changes nothing, so every change stays your decision. Why: players asked how to make the game run faster, and most of the big wins are settings Windows or the BIOS leave at slow defaults.

## [0.19.8] - 2026-12-13
### Removed
- **The Sightings and Frequent Flyers pages, and Known contacts.** Without the features removed for the Terms of Service, they had little left to show: your party and friends, which you already know, and the few players you fought. The "Hostiles nearby" and "Players seen" tiles, the "players nearby" lists on your deaths and the "HOSTILE / Unknown player nearby" alerts are gone with them, as are the settings that only applied to them ("nearby now" window, frequent-flyer thresholds). The dashboard also no longer computes them on every update.
- **The player name in the top bar.** You know who you are, and it's still in the SC DataLink window.

### Changed
- **The threat board moved to the Group tab**, with its red strip when a member lost a ship in the last 30 minutes. It's the group datalink, so it belongs there.
- **Losing your ship to a player now raises an alert itself** ("Your X was destroyed by Y", with the alert sound if it's on). Before, that came from the removed sightings alert.
- The live feed's "Sightings" filter is now "Party & group", and the alert-sound option covers all important events.

## [0.19.7] - 2026-12-13
### Fixed
- **Three-word server names are read too.** Most server names are two words ("helpful_restriction"), but some have three ("big_red_balloon"). The "Connecting to …" reader only accepted two, so those servers stayed unnamed. It now reads two to four words, and still accepts the dashes OCR sometimes produces instead of underscores.

## [0.19.6] - 2026-12-13
### Changed
- **Updates are optional again.** 0.19.4 and 0.19.5 were required updates that installed themselves. This release isn't, so new versions are offered with the "Update now" button in the app instead of installing automatically, which avoids confusing anyone.

## [0.19.5] - 2026-12-13
### Removed
- **Other people's fights.** The log also records ship destructions and deaths near you that you weren't part of. The game doesn't show you those, so they're no longer used anywhere: not in the ship log, the scoreboard, the live feed, server history or Frequent Flyers, and they aren't saved. SC DataLink now only uses fights you were in: your ship destroyed, or you destroying a ship. One exception: when you die aboard someone else's ship, your death still says what destroyed it, just as your death screen does. That line is kept only for that and shown nowhere else.

### Changed
- This is a required update (like 0.19.4). Older versions install it automatically once Star Citizen is closed, and older releases have been removed from GitHub.
- Old logs are indexed again once (server history cache version 15), so your history drops other people's fights too.

## [0.19.4] - 2026-12-13
### Removed
- **Adjusting SC DataLink to the Star Citizen Terms of Service.** We checked the whole app against the game's EULA and Terms of Service. They forbid third-party software that gives "an advantage over other players" or "collects information from or through the Game", and scraping "information about other users". Everything that broke those rules or came close is gone:
  - **Sightings from hidden log lines.** Elevator riders, entity clean-up, the "on foot, close" animation and desync warnings, zone crossings, multi-tool users and crewmate error lines named players the game doesn't show you. That worked like an ESP.
  - **Nearby ships** (ships loading in around you), for the same reason.
  - **Reading other players off the HUD:** your target's name and the Global chat tally.
  - **The 30-day hostile dossier**, a long-term list of players and their kills. Group records now live one day.
  - **Automatic sharing of who and what is around you** (sightings, nearby ships, the "nearby" list on deaths). Such messages from older versions are ignored.
  - **RSI profile look-ups (org lookup)**, which scraped information about other users from RSI's website. Its cache (`orgs.json`) is deleted on start.
  - **Sightings from other people's fights.** They stay in the Combat tab's ship log, but no longer create sightings.

### Changed
- **SC DataLink stays a datalink.** Your group shares what anyone would say over voice: a member's ship destroyed by X, a member destroying X's ship, deaths, downs, injuries and mining hauls. A player who hit a member today still shows as hostile when the game shows them to you. Sightings come only from what the game shows you: your party, friends, crew channels, money transfers, party quantum travel, and fights you were in.
- **Fewer of your kills are named.** The game logs a destroyed ship's owner only as a number, and the name usually came from the removed clean-up and elevator lines. Now a kill is named only when that player appears openly elsewhere in the log, so many show as "a player's ship".
- The Sightings page has **Threats** (today's group losses) instead of the dossier. Frequent Flyers no longer shows orgs. The small window counts only players the game showed you.
- New [docs/terms-of-service.md](docs/terms-of-service.md): what the app may read, share and never do, and the questions to ask before adding a feature. A new test suite (`tests/test_tos_compliance.py`) fails if a removed line or kind of sharing comes back.

## [0.19.3] - 2026-12-13
### Changed
- **The Clips tab no longer offers to change OBS's recording format.** 0.19.2 had a "save as MP4" option that switched OBS to fragmented MP4. Now clips that can't play in the page (OBS's default .mkv) just show a warning: only .mp4, .mov and .webm play here, so use "Show in folder" for the rest.

## [0.19.2] - 2026-12-13
### Added
- **Recent clips browser** on the Clips tab. It shows the newest videos in OBS's recording folder, newest first, and plays them right in the page. Each has a "Show in folder" button, and there's a search box. An **Open clips folder** button sits in the bar. SC DataLink asks OBS for the folder when connected and remembers it. Before OBS has ever connected, it reads the folder from OBS's own settings. Clips play straight from that folder and seeking works in big files. Only video files inside that folder can be opened. OBS's default .mkv files can't play in a browser, so they get "Show in folder" instead. A new option, "save as MP4 so clips play here", switches OBS to fragmented MP4 (as crash-safe as MKV) for new clips. It's off by default because it also changes OBS's normal recordings, and the browser offers it when it finds MKV clips.

### Changed
- **The Clips tab** is laid out like the other tabs: a bar with the replay buffer status, "Save a clip now" and "Open clips folder", then the clip browser beside the clip settings.
- **Frequent Flyers redone.** One bar holds the filters (All / Fought / Hostile), the search and your all-time PvP numbers as chips. The flyers are compact rows you click for details. A side panel shows **Top rivals** (the most ship fights with you) and **Orgs you meet most**, which is new: how many players of each org you keep running into, with fights and hostiles.

## [0.19.1] - 2026-12-13
### Fixed
- **The grid background fills the whole window again.** It stopped just below the content, so short pages had a hard edge halfway down. The page now always takes at least the full window height.

## [0.19.0] - 2026-12-13
### Changed
- **Mining and Economy tabs redone** to match Sightings and Combat, with one slim bar of sub-tabs and the long explanations moved into "?" tooltips.
  - **Mining:**
    - **Live** (the default): your last ping and the last rock scanned on the left; your cargo hold and the rocks seen near you on the right. Your mining location picker is in the bar.
    - **Group tally**.
    - **This location**: what spawns here, the rocks you scanned here and your recent scans.
    - **Ore finder**.
  - **Economy:**
    - the time range buttons are in the bar, with the summary tiles below;
    - **Overview**: where the money went and spending per day on the left; biggest purchases and things bought again and again on the right;
    - **Ships & costs**: ship losses, claims and costs from your balance;
    - **Purchases & transfers**;
    - **Contracts**.
  - Each tab remembers which sub-tab you had open.

## [0.18.10] - 2026-12-13
### Changed
- **Servers tab moved after Clips:** Overview, Combat, Sightings, Mining, Blueprints, Economy, Frequent Flyers, Group, Clips, Servers, Settings.

## [0.18.9] - 2026-12-13
### Changed
- **Tabs reordered** to how they're used: Overview, Combat, Sightings, Mining, Blueprints, Economy, Frequent Flyers, Servers, Group, Clips, Settings.

## [0.18.8] - 2026-12-13
### Changed
- **The Combat tab is redone to match Sightings.** One slim bar holds the **Overview / Deaths & downs / Ship log** sub-tabs, your session numbers as small chips (ship kills, PvP, disabled, ships lost, deaths, downs, injuries), and a "?" with the explanations that used to fill the top of the page. The Overview shows a **Latest** timeline on the left: your deaths and downs and the ship destructions, newest first, with the background NPC wrecks left out. On the right are the **scoreboard** and **ships destroyed** as compact lists. The full deaths table (click a row for details and screenshots) and the full destruction log with its filters each have their own sub-tab.

## [0.18.7] - 2026-12-13
### Changed
- **The Sightings page is redone.** It was cluttered at the top: an explanation, the group card, the threat board and the whole hostile dossier all came before any players. Now it has:
  - one slim bar: **Sightings / Hostile dossier / Group** sub-tabs, a search box that covers players and ships, the "nearby now only" switch, and a "?" with the explanation;
  - a red threat strip that only appears when a group member lost a ship to a player in the last 30 minutes;
  - two halves. On the left, one **Players** list sorted hostile first, then unknown, then friendly, with the counts in its header. On the right, **Nearby ships** and **Global chat** as compact lists;
  - the full threat board and hostile dossier on their own sub-tab, and the group links on another.
- **Nearby ships no longer sort ships into combat and non-combat.** Every ship is simply listed, like the unknown players, with no alerts.

## [0.18.6] - 2026-12-13
### Added
- **Nearby ships** card on the Sightings tab: every player ship that loads in around you, named by type (the log has no owner). Out in the field each new ship is a feed item, and fighters, gunships, bombers, interdictors and capitals raise an alert. Ships parked at a station, including the ones that keep loading in for 3 minutes after you leave, are listed quietly (tick "show parked ships"). The header sums up what's around right now, for example "nearby now: 5 × Aegis Gladius, 2 × Anvil Arrow". Every ship counts separately, so five identical ships are five cards, and a pilot who respawns and comes back counts as a new ship. The source is a log line no other tool uses, found by comparing other log readers' markers against our logs: 98 ships in one evening, and never an AI ship.
- **Nearby ships are shared with your group:** everyone gets "Esperia Prowler near PartialLaugh" as soon as one of you sees it. The same ship carries the same id in every player's game, so a ship a group member already reported isn't sent again. Ten crew in one capital ship send it once, not ten times. Reports that cross in flight show as one ship, "seen by" each of you. Parked station ships are never shared.
- **Executive hangar timer** in the top bar: "exec hangar: OPEN, closes in 41m" or "closed, opens in 1h 12m". It uses the Pyro executive hangar's 185-minute cycle (open about 65 min, closed 120) with the community's shared timing. If it drifts, click it the moment you see the doors open to re-sync. Right-click returns to the shared timing.

## [0.18.5] - 2026-12-13
> **Re-published.** The first 0.18.5 upload had other players' names in its code comments, docs and release notes (examples read off the chat while testing). That commit was removed from the history and force-pushed over, and this release was rebuilt from the clean code. The names are replaced with made-up ones.

### Added
- **Players in Global chat** is a separate card on the Sightings tab: everyone who has talked on [GLOBAL] on your current server, with their status (hostile, friendly or unknown), when you first and last heard them, and whether the log also saw them nearby. Its header shows the server's player count: "N players known on this server, X friendly, Y in Global chat, Z seen nearby".
- **Rocks seen near you** is a new card on the Mining tab. The game log names some rocks as they load in around you, such as Carinite (ROC), Jaclium (hand) or Gold. The app already noticed these lines but never showed them. The card counts them per type and notes where you were. The log doesn't say where a rock is, and it doesn't name every rock.
- **First seen** time on each Sightings card, next to the last time.

### Fixed
- **One chat name no longer counts as two players.** Chat text sits on a moving background, so a name can read slightly differently between passes ("Wingrider" and "Wingrkder" on the first live test). Names that are 80% or more alike now count as one player, and the spelling read most often is shown. Clearly different names such as "Pilot_One" and "Pilot_Two" stay apart.

## [0.18.4] - 2026-12-13
### Fixed
- **Travel points are no longer taken for players.** The label under your crosshair also names nav points (an "OLP" orbital laser platform showed up as a player in 0.18.3). Two checks now stop that:
  - the label is read in the red colour channel only. White (neutral) and red (hostile) labels stay, while blue ones (travel points and friendlies) vanish before the text is read;
  - a target only counts when the target panel shows a FACTION line, which only ships have.

## [0.18.3] - 2026-12-13
### Added
- **Who you target goes on Sightings.** The log never says who you targeted, but the game prints the pilot's name and distance under your crosshair, and the ship in the target panel. SC DataLink now reads them, for example "you targeted them in Aegis Idris-P, 8.8 km away". The sighting is shared with your group like the others.
- **A real player count for your server, from Global chat.** Global chat is per server, so everyone who talks there is on your server. SC DataLink keeps a tally of who has spoken on [GLOBAL]. The window now shows "N players known on this server (X seen nearby, Y in Global chat)", each player counted once. It's still a minimum, since the game doesn't log the real population, but it covers the many players who never come near you.
- **Alert when a hostile is on your server:** if someone on your hostile dossier, or marked hostile, talks on Global chat, you get one alert per server.
- **Three new log sources for Sightings,** found by searching all 123 of your logs for every known player name:
  - players moving between zones near you, with the place (for example "moved through CRU-L1 station"). This adds 40 players no other line showed in your logs;
  - players using a multi-tool or salvage beam near you;
  - crewmates in your ship when it jumps.

Screen reading only runs while you're on a server and the game is the window in front. It costs about 12 ms a second for the target and about 90 ms every 3 s for chat. It can be turned off in Settings. Names are matched with OCR's usual mix-ups in mind (l/1, O/0, g/9), so "Pilotl 122" and "Pilot1122" count as the same player. The details are in `docs/screen-reading.md`.

## [0.18.2] - 2026-12-13
### Fixed
- **The ore finder lists every mineable, including Carinite.** Five mineables were missing: Carinite, Carinite (Pure), Jaclium, Saldynium and Sadaryx. The game data the finder is built from has no spawn table for them, because they come from event caves and station asteroids rather than regular location spawns. They're now in the picker with what's known: Carinite and Carinite (Pure) come from the Hathor Align & Mine caves on Daymar and Aberdeen (hand mining, and ROC for big Carinite rocks). Sadaryx comes from the cave sections of the QV Breaker Station asteroids in Nyx's Keeger Belt. For Jaclium and Saldynium the location isn't known yet, and the finder says so instead of leaving them out. There are no odds or quality numbers for these, since the data has none.

## [0.18.1] - 2026-12-13
### Changed
- **A tidier SC DataLink window.**
  - The dashboard address has an **Open** button right next to it, which replaces the separate Open Dashboard button.
  - The "Game log" line is gone: it always shows the same file.
  - The "already been here / first time on this server" banner is gone from the window, which now just shows what you're connected to. The dashboard's Servers tab still has it.
- **Players on this server:** under the server and region, the window shows how many players your log has shown you on this server this visit, and how many are friendly. Star Citizen doesn't write the server's real population anywhere (checked across 123 logs), so this counts everyone the app saw around you, which is a lower bound.
- The Save clip button is dark and readable while it's greyed out, and turns bright only when it can save.

## [0.18.0] - 2026-12-13
### Added
- **Start OBS from SC DataLink.** The Clips settings have a **Start OBS** button and a **start OBS automatically with SC DataLink** option. Both start OBS minimised to the tray, so clips work without opening OBS yourself first. SC DataLink looks for every OBS on the PC: the regular install (obsproject.com / winget), the registry, and every Steam library. If there are several, the regular install is used, since most people use that one, unless you pick another under **Which OBS**. SC DataLink never closes OBS: OBS's game capture hooks into the game, and closing such tools mid-game has crashed it before.
- **Save clip button in the small SC DataLink window**, above Open Dashboard. You can save a clip with one click when you're not on the dashboard tab. It shows your hotkey, and while clips are off or OBS isn't recording it's greyed out with the reason.

## [0.17.10] - 2026-12-13
### Fixed
- **The live feed uses the new name for sightings.** The tab was renamed to Sightings earlier, because the old name sounded like a wallhack, but feed items still showed their internal category in capitals. They now say "SIGHTINGS". The leftover mentions in the app's texts, the README, the docs and the relay server's README are gone too. Everything here comes from the game log and your own screen.

## [0.17.9] - 2026-12-13
### Added
- **Players on foot right next to you now show up as sightings** (source "on foot, close"). On-foot encounters were the biggest gap: kills on foot aren't logged and nobody has a name over their head. Two warnings the game writes for characters it animates up close name them. In your logs these were party members and strangers, never NPCs. Each player is reported at most once every 2 minutes, and shared with your group like other sightings.
- **Party members coming online and going offline** ("X came online (party)"), and **party invites**. Both mark the player friendly.
- **CrimeStat alert**, with the crime that caused it (for example "CrimeStat increased for Trespassing (First Degree)"), so you notice before security or bounty hunters do.
- **Gear bricking alert**: when gear or a ship you took out of its area starts bricking, you get one alert with 10 s to react, instead of finding it dead later.
- **Restricted area alert** ("leave now or your vehicle will be impounded"), plus a note when the game relocates you.
- **Hangar queue position and wait**, **rewards waiting at home**, and **withdrawn objectives** in the feed.
- **Money you send** is now tracked (Economy: "to <name>" rows, counted against net). Before, only money received was counted.

### Fixed
- **Closing SC DataLink mid-game no longer touches RivaTuner.** In 0.17.8 closing the app asked RivaTuner to exit even while you played. That froze Star Citizen on the owner's PC, and Windows closed the game. RivaTuner's hooks live inside the game, so no way of closing it under the game is safe. Now it's left running while Star Citizen runs and closed only when the game isn't. If you leave SC DataLink open, its auto-close after the game ends takes RivaTuner with it, so nothing stays running.

### Changed
- The previous run's log is kept as `app.prev.log`, so restarting after a problem doesn't erase what happened.
- Old logs are indexed again once (server history cache version 12), so player and server history include the new markers.
- `docs/game-log.md` lists the new markers. It also records that "Monitored Space Down" is ignored on purpose: it is always restored within about 0.2 s, so it doesn't mean a comm array went down.

## [0.17.8] - 2026-12-12
### Changed
- **Closing SC DataLink closes RivaTuner again, even mid-game, but gently.** SC DataLink now asks RivaTuner to exit the way its own tray menu does. RivaTuner then unhooks from the game itself, and its helpers close with it, so nothing is left running. Before 0.17.7 it was ended by force, which could crash the game. Force is now only a fallback when the game isn't running. If RivaTuner ever ignores the request while you're playing, it's left alone rather than risk the game. When SC DataLink restarts to update, RivaTuner stays, because the new version uses it right away.

## [0.17.7] - 2026-12-12
### Fixed
- **Updating SC DataLink could crash Star Citizen.** When SC DataLink closed, including when it restarts to install an update, it ended RivaTuner (the in-game FPS counter). RivaTuner's hooks are loaded inside the running game, and ending it there can take the game down with it: a player's game crashed this way. Now RivaTuner is never ended while Star Citizen is running, or when SC DataLink restarts into a new version. It stays in the tray instead, and closes with SC DataLink next time the game isn't running.
- **A required update no longer installs itself mid-game.** It waits until you close Star Citizen. The update button still installs it any time, and that's now safe.
- **Ore finder: hand mining was missing most places.** The game data skipped the 21 outposts, which is where most hand-mining spots are. They're in now, with their system. The ore list also follows the kind of mining you pick, grouped as ship, ROC and hand ores. Apps already on 0.17.6 get the new data from GitHub within a day.

## [0.17.6] - 2026-12-12
### Added
- **Hostile dossier (Sightings tab).** Everyone who has destroyed or disabled a group member's ship in the last 30 days, built from every member's own log and shared in the group's encrypted messages. For each player: how often they hit the group, who and which ships, how often you got them back and what they fly, where it happened, and when they were last seen. Before you take on someone, check whether they've been hunting your friends.
  - **Hostile on sight:** a player on the dossier counts as hostile the moment the log names them near you. The alert says how many times they've hit your group.
  - Members of your group never show up on it (friendly fire), and neither do your friendlies.
- **Threat board and live threat alerts.** When a group member loses a ship to a player, everyone gets "THREAT: X destroyed Dave's Golem at CRU-L1 on use1b #350" straight away, red when it's your server. Everyone knows a hostile is at that spot before they jump in. The board on the Sightings tab lists the last 30 minutes. A member's kill shows as a green line.
  - Where it happened is the member's last quantum destination (a mining spot, station, city or jump point), so it can be a little off.
  - Only ship destructions count: the game doesn't log on-foot kills.
  - Older versions ignore these records, and the relay server needs no update. Each app re-sends its records of the last day every 30 minutes, so members who were offline catch up.
- **Ore finder (Mining tab).** Pick an ore, and optionally ship, ROC or hand mining, and see where it spawns, ranked by how many of the rocks there are mainly that ore, with the best quality it comes in. Click a place to make it your mining location.
- **Automatic clips when you're downed**, as well as when you die, lose a ship or get a kill (setting "clip when I die").

### Fixed
- **Mining locations had no star system** (the wiki's data leaves it empty), so the location picker grouped everything under "?". The system now comes from the planet or moon.

## [0.17.5] - 2026-12-12
This release also brings **0.17.4, which wasn't published on its own: game clips through OBS Studio's replay buffer** (a hotkey that works inside Star Citizen, and automatic clips when you die, lose a ship or get a kill). See its notes below.

### Added
- **Mining tab: know what a cluster is before you fly over.**
  - **Pings decoded:** when you ping your radar, SC DataLink reads the signature number off your screen and lists what it can be at your location, with the odds. The number is base signature x rocks, so 11,565 at CRU-L1 is "3 x Titanium". 8,000 there is 4 pieces of salvage debris, not ore.
  - **Where you are** comes from your last quantum jump (e.g. CRU-L1, Yela, PYR2-L4). You can also pick it on the tab.
  - **What spawns here:** a signature chart for the location, with each deposit's odds, the cluster sizes it spawns in, and the number for 1-8 rocks.
  - **Rock scans:** scan a rock and its RESULTS panel is kept: ore, mass, resistance, instability, difficulty, SCU, and each material's share and quality. The tab counts what the rocks at each location turned out to be.
  - **Cargo:** what's in your mining ship's hold.
  - **Decode by hand:** type any signature into the tab.
- **Group mining tally:** how much each player mined, and who found the good rocks, as a running tally for the night.
  - **Mined:** each player's app watches their cargo hold. What came in after a rock scan is credited to that rock once they move on.
  - **Quality rocks only:** a rock goes in the group's rock log only if one of its ores is quality **700 or better** (adjustable with a slider right on the Mining tab), and only after it's mined, with the SCU they actually got, e.g. "Bob mined a quality 784 Titanium rock at CRU L1: 9.0 SCU of it (12.5 SCU in all)". Ordinary rocks still count toward everyone's SCU mined.
  - **The tally:** per player the quality rocks and the SCU got from them, and all SCU mined per ore, plus the group's totals, counted from "Start a new tally" (or the last 12 hours). "Download CSV" exports the quality rocks for your books, and "Copy summary" copies the totals and the rock list for Discord.
  - **Sharing:** records go through your group like sightings, end-to-end encrypted. Each app re-sends its own records every 30 minutes, so someone who joins late or drops out still ends up with the same tally. Older versions simply ignore them, and the relay server needs no update.
- **Where the odds come from:** the Star Citizen Wiki's game data for this build (4.10.3), for 211 locations. It's packed into the app, and the app checks this project's GitHub for a newer copy once a day. A new patch's data arrives without a new release.
- **Save clip in the top bar:** while OBS's replay buffer is running, a "Save clip" button sits next to "live", so you can grab a replay from any tab.
- **Why screen reading:** the game writes nothing about mining to its log. Screen reading is Windows only, like the wallet.

- **Game settings (USER.cfg), a new sub-tab under Settings:** sliders, switches and lists for a few of the game's own settings, which take effect the next time you start Star Citizen:
  - an FPS cap, and an **FPS cap while the game is in the background** (frees your graphics card for a second monitor while you're alt-tabbed);
  - about 35 settings in six groups: frame rate; renderer (Vulkan or DirectX 11, texture memory, shader quality); view distance and detail (including lights and lit projectiles, which weigh on big fights); image and effects (motion blur, bloom, lens flares, colour grading and more); camera and mouse (on-foot FOV in combat and social areas, mouse acceleration and smoothing); overlays and the console.
  - **Your own lines:** a box for any other setting you've read about, checked the same way.
  - **You can see what worked:** CIG only accepts some settings, and the game logs the ones it refuses. After your next launch, each setting shows "accepted" or "ignored by the game", read from your Game.log.
  - **Your own lines are safe:** SC DataLink only edits its own section at the end of the file, and backs the file up first.

- **Closes itself after an hour without Star Citizen** (Settings → General; any number of minutes, 0 = never). Someone who quits the game but forgets SC DataLink no longer shows as online to the group all evening. The control window counts down while the game isn't running.

### Changed
- **The Group tab's number is calmer:** a small blue count of members online, shown only when someone besides you is online (it used to look like a red alert).
- **The player list is now called "Sightings".** It only ever shows what the game log and your own screen showed you; the old name sounded like a wallhack.
- **A tidier dashboard:**
  - **Clips** has its own tab now (it was inside Settings).
  - **Settings has sub-tabs:** General, History & old logs, Game settings, Performance, and Raw log at the end. Performance and Raw log were tabs of their own; few people need them during play.

## [0.17.4] - 2026-12-12
### Added
- **Game clips, through OBS Studio's replay buffer** (Settings -> Clips):
  - **Your choices:** turn the replay buffer on or off from SC DataLink, and pick the clip length (default 60 s) and quality.
  - **The hotkey** (default **Alt+F10**) saves the last minute whenever something looked good. It works inside Star Citizen, where OBS's own hotkeys don't (the game runs as administrator, so OBS can't see the keys).
  - **Automatic clips:** saved when you die, lose a ship or destroy one. SC DataLink waits **12 seconds** first (adjustable), so the clip shows the whole fight and its aftermath. A fight with several kills becomes one clip.
  - **Names:** clips are named after what happened, e.g. "2026-12-12 13-05-41 Killed by SomePirate.mp4".
  - **Setup:** OBS must be running with its WebSocket server enabled (OBS: Tools -> WebSocket Server Settings). SC DataLink reads the password from OBS itself, so there's nothing to type in.
- **Why OBS:** it already records very well, with hardware encoding, game and mic sound, and quality settings. SC DataLink adds what OBS can't know: when you died or got a kill, and who it was.

## [0.17.3] - 2026-12-12
### Added
- **Linux version (new, lightly tested):**
  - **How to get it:** `SCDataLink-x86_64.AppImage` is attached to every release from now on. You can also run it from the source code with one script, or build the AppImage yourself. See docs/linux.md.
  - **What works:** it finds Star Citizen inside your Wine / Proton prefix (LUG Helper and Lutris `~/Games/star-citizen`, Steam/Proton, `$WINEPREFIX`, or a custom path), and the log reading, dashboard, group sightings and economy all work.
  - **Windows-only for now:** the FPS counter (use MangoHud) and screen reading. The AppImage also tells you about updates instead of installing them.
  - **Checks:** every release is now also tested on Linux, and the AppImage is started once to check the dashboard answers.
- **Why:** plenty of Star Citizen players are on Linux.

### Fixed
- **A custom install folder could be silently ignored.** If the same version (e.g. LIVE) had already been found automatically, the one you added didn't show up. It's now listed too, as e.g. "LIVE-CUSTOM1".

## [0.17.2] - 2026-12-12
### Added
- **Choose which browser opens the dashboard** (Settings -> "Open the dashboard in"):
  - lists the browsers Windows knows are installed, e.g. Brave, Edge, Chrome or Firefox, or leave it on Windows' default;
  - "Open a tab now" tries it straight away.
- **Why:** not everyone wants the dashboard in their default browser.
- **Safety:** SC DataLink runs as administrator (the FPS counter needs it), but the chosen browser is started as you, never as administrator. If that fails, the default browser opens as before.

## [0.17.1] - 2026-12-12
### Added
- **Choose which old logs count** (Settings -> History -> "Use old logs"):
  - all of them, the newest 50, 20, 10 or 5, only this patch (e.g. every 4.10 build), or only this exact build (the micro-patch you're on);
  - Frequent Flyers, Servers and the Economy tab's ranges then use just those, plus the current Game.log;
  - nothing is deleted, so switching back to "All" brings everything back straight away.
- **Why:** stats from months-old patches drown out what's true for the game you're playing now.

## [0.17.0] - 2026-12-12
### Removed
- **The Ships tab.**
  - It showed hours, quantum jumps and kills per ship, your loadout, and what other players fly. Mostly trivia.
  - What was hoped for, live ship health (hull, shields, components), isn't in the game log at all. That was checked across 121 logs.
  - The ship you're flying still shows at the top.

### Added
- **Your ships: losses and claims** (Economy tab), for any date range:
  - per ship, how often it was destroyed or disabled, and who did it (players by name; NPCs as "NPCs");
  - how many times you claimed it and what the claims cost, from your balance.
  - **Why:** "what is this ship costing me?" is the useful part of ship stats.
- **Sightings show who's dangerous:** a player's card now says "destroyed your ship ×2" (or "disabled") next to what they fly. Before, this was buried in the Ships tab's "Ships your enemies fly".

## [0.16.1] - 2026-12-12
### Fixed
- **Sightings said people "rode the same tram/train car" while you stood in your hangar.**
  - That log line is about elevators. In every log checked (901 lines) it was a station or spaceport elevator: Orison, the Area18 and GrimHex spaceport hangars, Levski. It was never a tram.
  - It also covers anyone using *any* elevator in that spaceport, not just yours.
  - Sightings now say "used an elevator at Area18 spaceport hangars" (or wherever it was). Only when you were in that same elevator car does it say "rode the same elevator as you".

## [0.16.0] - 2026-12-12
### Added
- **Your balance, read off the mobiGlas.** Whenever you open the mobiGlas, SC DataLink reads the aUEC balance at the bottom (it's on every mobiGlas page) and shows it in the Economy tab.
- **The costs the game log never records:**
  - Between two balance readings, whatever changed that the log can't explain (purchases, sales and money sent to you are subtracted) is worked out and labelled by what you had on screen:
    - **Insurance claims:** a Fleet Manager claim screen. Its replacement fee is read too, but it's rounded ("4.8K"), so the exact amount comes from your balance.
    - **Landing services** (repair, restock, refuel): the mobiGlas Landing page.
    - **Other costs** (fines and the like): nothing on screen explained it.
  - They appear in "Where the money went" (marked *balance*), in Spent and Net, and in the new "Costs and income from your balance" table.
  - Money you gained that the log doesn't show, mostly mission rewards, is counted as **Other income**.
- **Why:** the game writes no line for a claim, its fee, repairs, refuels, fines or mission payouts, and never your balance. A real claim (Crusader Intrepid, fee shown as 4.8K) cost exactly 4,847 aUEC by the balance, and none of it was in the log.
- **How it stays light:**
  - a small read of the bottom of the screen every 1.5 s, only while Star Citizen is the window in front;
  - a bigger read only while the mobiGlas is open, or for 2 minutes after a Fleet Manager terminal opens (the log does record that);
  - a balance only counts once two reads agree.
- **Setting:** Settings -> "read my aUEC balance off the mobiGlas..." (on by default). Everything stays on your PC, in `wallet.json`.
- **Tip:** open your mobiGlas before and after a claim or a repair to keep it accurate.
- **Follows the game you're playing.** Start the PTU (or LIVE, EPTU, ...) and SC DataLink switches to that install's Game.log by itself; before, it stayed on the version picked in Settings until you changed it. It checks once per game launch, so choosing a version by hand while the game runs still sticks.

### Fixed
- **The app kept saying you were on a server after you'd left it.**
  - A visit only ended when the server reported a "Player requested" disconnect. Going back to the main menu or quitting the game didn't end it.
  - Now each of these ends it: the main menu, the game quitting (its `SystemQuit` line), or the game no longer running, which also covers crashes.
  - Old logs are re-read once, so past visits end at the right time too.
- **PTU servers** (`ptu_...` ids) now show their region and number, like "PTU use1b #010" (US East), instead of "Unknown". Server-name suggestions stay within LIVE or the PTU, so a LIVE server's name is never offered for a PTU server.
- **A false "Disconnect 30076" error on every PTU join.** Star Citizen 5.0 closes its local main-menu connection when you join a server ("DisconnectLight"). That's normal, and it's no longer counted as a server error.
- **Switching between LIVE and the PTU kept the old character.** Star Citizen 5.0 (PTU) no longer marks the current character in its login line, and the app never replaced a character it already knew. Your own deaths and ship losses would then have been matched to the wrong character id. Now the character in the connection line always wins, and a new Game.log (the game restarted) also clears the old location and server.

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
  - **Sightings:** players the log reveals near you.
  - **Frequent flyers:** your record against players you keep meeting.
  - **Ships:** hours, loadout and gear value.
  - **Servers:** whether you've already been on this server this session.
  - **Economy, blueprints, performance, mining.**
- **Groups (shared sightings):**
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
