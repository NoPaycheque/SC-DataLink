# Mining (app/mining.py)

> **Unofficial third-party app.** DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

`Game.log` has **nothing** about mining: no pings, scans, fractures or ore (checked 2026-12-12 on 4.10.3, during a
Prospector session). So the Mining tab reads the screen (Windows OCR, like the wallet) and combines it with the
game's spawn data per location.

**Nyx I (5.0):** rocks for a ship's laser give about half the usual signature there: one copper rock reads 2,120, not 4,240. Without a known place both
readings are listed ("Copper (Ore), Nyx I"). Which ore is where depends on the ground, so the odds are per kind of ground and don't add up.
Most of the numbers come from game data, not from scans. The wiki has no table for Nyx I yet: `tools/update_planet_data.py` adds it.

## For players
- **Ping your radar** near a mining area. The number over a cluster is **base signature x number of rocks**:
  3 titanium rocks (3,855 each) show **11,565**. DataLink reads that number off your screen and lists what it can
  be **where you are**, with the odds, before you fly over:
  - "3 x Titanium (Ore), 100%" at CRU-L1;
  - 8,000 at CRU-L1 is **4 pieces of salvage debris** (2,000 each), not ore.
- **Where you are** is taken from your last quantum jump (`LOC_RR_S2_L1` in the log = CRU-L1). Fly somewhere else
  without quantum and pick the location on the Mining tab yourself.
- **What spawns here:** the tab shows a signature chart for the location: each deposit, its odds, the cluster sizes
  it spawns in, and the signature for 1-8 rocks.
- **Scan a rock** in mining mode: its RESULTS panel (ore, mass, resistance, instability, difficulty, SCU, each
  material's share and quality) is read and kept, with where you were and the ping before it. "Rocks you scanned
  here" counts them per location.
- **Cargo:** the CARGO panel of a mining ship's HUD (used / capacity, the ore in it).
- **Ore finder:** pick an ore to see where it spawns. Add more (up to eight) to rank places for a session: *has* is how many of them
  have rocks of their own there, *yours* how many of the rocks are mostly one of your ores (per kind of mining, and on Nyx I per
  kind of ground). "A little" means it's only a few percent of other rocks.
- Type any signature into the box on the tab to decode it without pinging.

## Group tally
"Who found a good rock, and how much did they actually get from it" - a running tally for the night, for the
group's records.
- **Only high-quality rocks are logged** (the owner's rule): a rock with an ore of at least the cutoff quality,
  **700** by default, recorded **after** it's mined, with the SCU actually got from it. The cutoff is setting
  `mining_hq_quality` (0-1000), with a slider and a box on the Mining tab's tally card. Records carry the quality
  (`q`, `hq_ore`), so the cutoff is applied when counting (`is_hq`): changing it re-sorts every record already in,
  and each member can use their own. Ordinary rocks still count
  towards each player's SCU mined, but aren't in the rock log. A scan alone is never shared.
- **Each haul record** carries the rock's best ore and its quality from the scan (`q`, `hq_ore`, `hq`), the SCU of
  that ore actually mined (`hq_scu`), the whole haul (`scu`, `ores`), the rock's mass and the place.
- **Mined:** `HaulTracker` watches your CARGO panel. Growth of its total after a scan is credited to that rock
  (per ore from the item rows). The haul is closed when you scan the next rock or the hold hasn't grown for 30 s,
  then it becomes one `haul` record (shared whether or not it's high quality: it counts in the SCU totals). A smaller total (unloaded, sold, jettisoned) only resets the baseline; a jump
  bigger than the hold is a misread and ignored. Cargo is only read while the panel is on screen, so mining with
  the HUD hidden is credited when it's next read.
- **Shared** as `mine` items in the group's encrypted batches (docs/sharing-and-relay.md). Received ones are checked
  and trimmed by `clean_record`; the player is the verified sender, never a field of the message.
- **Re-sent** every 30 min and when someone comes online (your own records of the last 12 h), so everyone's tally
  converges. Duplicates are dropped by `id`.
- **The tally** (`MiningLedger.group_tally`): per player the quality rocks and the SCU got from them, all SCU mined
  per ore, the group's totals, and the newest 40 quality rocks, since "Start a new tally" (setting `mining_tally_since`) or the last 12 hours. "Download
  CSV" (`/api/mining_csv`) exports the quality rocks (time, player, place, rock, best ore, quality, SCU of it,
  SCU in all, what was mined); "Copy summary" copies a text summary for Discord.
- Without a group, the tally holds only your own mining.

## Where the data comes from
- **The Star Citizen Wiki's extract of the game files** (github.com/StarCitizenWiki/scunpacked-data, per build) has every spawn table:
  the odds of each kind of rock, each rock's share, its cluster sizes and what's in it. `tools/update_mining_data.py` turns those
  into `app/data/mining.json`:
  `{game_version, built, source, locations: {slug: {name, type, parent, system, belt?, groups: [{group, p, deposits: [{name, sig, rarity, cls, cluster, cluster_p, p, comp: [{ore, pct, q, inst, res}]}]}]}}}`.
- **Which place uses which table** is written down in the tool (`PLACES`). The wiki's own pages aren't used any more: for 4.10.3
  they put Yela's belt into Terminus and counted a cave's rocks up to eight times, and for 5.0 they have no spawns (2026-12-31).
- **Checked against a second source:** every share is compared with StarOrg Tools' separate extract (github.com/voidput/starorg-lab).
  The tool writes nothing when one differs, when a table is new or gone, or when shares don't add up to 100%. For 5.0 all 329 are the
  same. scminer.rocks' 5.0 pages agree on Terminus, Yela, Aaron Halo and the Lagrange points looked at; they count wrecks as rocks,
  so their numbers are lower where there's salvage (CRU-L4 gold: 10.2% there, 18% of the rocks you can mine).
- **Not certain:** Nyx I's shares hold on one kind of ground, and which biome has which ground is the community's best guess. CIG's
  notes say ship ore can now also appear on more kinds of ground there, which no table shows yet. Nothing here is counted in the
  game: these are the files' odds.
- **Belts and caves:** the 51 mining bases of Aaron Halo and the 86 of Pyro's deep space share one table each. `belt` marks them
  and the ore finder lists the belt once. Which outposts have a cave isn't reliable, so caves are one place per system.
- **Per patch:** run the tool, check the diff, commit and push to `main`. Players get it without a new release:
  the app fetches `app/data/mining.json` from GitHub (raw.githubusercontent.com) **at most once a day** and uses it
  if its `game_version` is newer than the one it shipped with. The copy is kept as `mining_data.json` in the data
  folder. Every player fetching one static file from GitHub costs the wiki nothing, which is why the app doesn't read
  the wiki itself.
- **Rocks the log names:** `Entity : 'MineableRock_FPS_Jaclium_small_<id> - Class(...)` lines name some rocks as their
  effects load in near you: not every rock, and not where. The Mining tab's "Rocks seen near you" card counts them
  per type and notes where you were (your mining place / last quantum target, else the jurisdiction). In the owner's
  logs this is how Jaclium (near mission beacons in Crusader / Hurston) and Saldynium (near Daymar) showed up at all.
- **Placed by hand:** Carinite, Carinite (Pure), Jaclium and Saldynium are only in the Hathor Align & Mine caves, and Sadaryx and one
  large Savrilium geode are in the QV Breaker Stations (the 5.0 files' slot presets). `mining.SPECIAL_ORES` lists them, and the
  ore finder shows them as a note row without odds.
- Other community tools (Starvein, Prospector Index, Strata) show the same base values. Strata's data needs a site
  key; we don't use it.

## For developers
- `MiningData`: the data file. `place_for(dest)` maps a quantum destination to a location slug:
  - `LOC_RR_S<n>_L<k>` -> `hur|cru|arc|mic-l<k>`;
  - `rs_ext_pyro<n>_l<k>` -> `pyr<n>-l<k>`;
  - `OOC_<System>_<id>_<Name>` -> the location named Name;
  - anything else (mission beacons, party markers, stations) -> None.
- `decode(total, slug)`: at a location, every deposit whose signature divides the number (1-32 rocks), weighted by
  group odds x share within the group, and x0.1 when the count is outside the deposit's cluster size (`fits`).
  Salvage debris with the same signature is merged into one row.
- `chart(slug)`: the per-location chart the tab shows.
- **OCR** (`MiningReader`, a thread):
  - It reads the middle 70% x 82% of the game window with a pause of 0.4 s between reads (about 1.7 reads a second at 4K), and
    only while the game is in front **and the Mining tab is open** on any dashboard page (`Broadcaster.showing`; a browser
    behind the game counts). With the tab closed it reads nothing. It doesn't matter which ship you're in: a ROC from someone's hold and
    hand mining count too. A read takes ~0.2 s at 4K, of which ~0.13 s is one CPU core.
  - The page tells the app its tab with `POST /api/page` when it changes and after every reconnect. A closed page is forgotten.
  - `parse_signature`: grouped numbers like "8,000" that some deposit can make, nearest the middle.
  - `parse_results` is anchored on the word RESULTS. Lines are grouped into screen rows (`rows_of`). It tolerates
    misreads: NASS/HASS for MASS, and ø/e/O for the HUD's slashed zero (`fix_digits`).
  - **5.0 moved the composition** into its own COMP. panel right of RESULTS, with a copy further down. `parse_results` reads the
    columns one by one (their rows are at the same height) and keeps the copy whose shares add up to 100%. RES and INST show
    the laser's change with a sign first and the value last. With no rock scanned the panel says NO DATA.
  - The panel is read three more times from enlarged crops (`_reread_results`), with the strongest of red, green and blue instead of
    grey: in grey, red text on a blue sky lost its thin strokes (70197 became 7097). Crops are measured from the width of the word RESULTS.
  - One rock is one entry: `same_rock` compares the shares (two decimals each), and `MiningLedger.add_scan` updates the entry when the same
    rock is read better or looked at again within 30 minutes. Doubles from before are merged when the file is loaded (`fold`).
  - `RockVotes` adds all reads of a rock together, over several frames: each value is what most reads say. Resistance and
    instability come from the newest frames, since they change with the laser and its modules.
  - Known gap: on the 5.0 HUD the CARGO line is small and tilted, and "0.00" often can't be read.
  - `parse_cargo` is anchored on "CARGO x / y SCU" (the "/" is often read as "1"), **from the word CARGO
    rightwards** (`cargo_anchor`): the mining laser's panel sits at the same height on the left, and joining the
    two rows broke every ore name but Inert Materials (fixed 2026-12-12). It follows the list down until a gap,
    up to 40 rows (a trip's hold can hold many ores). The amount before "SCU" is read as digits only
    (Ø/O/E -> 0, I/L/| -> 1, B -> 8). The normal and the enlarged read are combined per ore (`merge_cargo`).
  - `HaulTracker` remembers each ore's last known amount, so a row that one read missed isn't counted as mined
    again when it reappears. Quality in the cargo list's
    small red boxes reads badly and is only kept when it's a believable 100-1000.
  - A reading must repeat once before it counts.
- `MiningLedger`: `mining.json` in the data folder, `{scans: [{ts, place, sig, rock, mass, res, inst, difficulty,
  scu, comp}], group: [{id, player, e, ts, place, place_name, rock, scu, mass, sig, comp | scan, ores}]}`, the newest
  2000 scans and 5000 group records. The same rock still on screen is not added twice.
- Test data: `tests/test_mining.py` uses OCR lines really returned for 4K Prospector screenshots, misreads included.
