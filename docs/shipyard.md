# Shipyard (app/shipyard.py, app/static/shipyard.js)

> **Unofficial third-party app.** DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

**When the game is a newer patch than the data** (the log's `Branch:` says 5.0 and the data is 4.10), a line above
the ship says so: until the Star Citizen Wiki publishes the new patch's numbers, damage, shields and armour can differ
from the game. `shipyard.py::data_behind` compares major.minor; `ships_info` sends it as `game_newer`.

A ship builder: pick a ship, swap its guns, missiles and components, and see what that does to its DPS, shields,
power and quantum speed. It works like the community loadout sites, but on DataLink's own copy of the data, so it
works offline and keeps your builds on your PC.

## For players
- **Shipyard tab.** Type in the box at the top to find a ship by name, maker or role (arrow keys and Enter work).
  The ship you're flying (from the log) is picked first and marked *flying now*. Your saved builds are in the menu
  next to it.
- **The header** shows the ship's size, career, role and crew, its hull, speed, cargo and fuel, and where to buy or
  rent it.
- **The summary bar** stays at the top while you scroll: alpha (one shot of every pilot gun), pilot DPS, turret DPS,
  missiles and their damage, shield HP and regen, power made against what everything together wants, quantum speed, and the pilot guns' damage
  split (physical / energy / distortion). Each total shows the change from the stock loadout.
- **Weapons on the left** (pilot guns, each turret, missile racks), **components on the right** (shields, power
  plants, coolers, quantum drive, radar). Each part is a card: size and grade, name and maker, its main number (DPS,
  damage, shield HP...), the other numbers, the slot, and the cheapest shop. Changed parts have an orange edge.
- **Click a card to change it.** A list opens with everything that fits there (the right size and type, and ship-only
  parts only on their own ship), strongest first, with the change each one makes and where it's sold. Type to filter
  it. A missile rack card has its missiles inside it: click the rack to change the rack, or the missiles to change
  them.
- **Power** works like the ship's own power screen: the power plants make a number of segments, and you decide who gets
  them. Click a segment to set a system, or start from **Balanced, Fight, Get away, Travel** or **Low signature**. You see
  what each split does: shield health and regen, how much of their power the guns get, cooling made against cooling needed.
  Your split is saved with the build and is part of the build code. It only plans: it never touches your ship's power.
- **Suggestions** show the best next changes for this build, most useful first, with what each one does. Pick a goal
  (**All-round fight, Most damage, Staying alive, Low signature, Quantum travel**) and take one step with *Use it*, or all of them.
  - **Put in what you have:** a part you pick yourself is kept, and the suggestions work around it. *Keep* on a card does the
    same for a part that's already there; click it again to let it go. What you keep is saved with the build and its code.
  - **Shop parts only** leaves out parts you can only craft from a blueprint.
- **Missiles** show what they lock on to: **IR** (heat), **EM** (electronics) or **CS** (cross-section: size), plus lock time, range and angle,
  speed and arming time. The list can be narrowed to one lock type, and *Missiles* in the suggestions sets the one you want.
- **Every component** shows its EM signature, a cooler's IR (heat), its own health, the distortion it takes before it shuts down, and what
  it resists. The summary bar has the ship's **EM** and **IR** at the power split you set: lower is harder to detect and lock on to.
- **Builds:** *Save build* keeps it in your data folder. *Copy build code* gives a short code (`SCDL1:...`) to paste
  in Discord; *Paste a code* opens one. Nothing is shared any other way.
- **The numbers are community data,** so a new patch can change things before the data catches up. The tab says which
  game version the data is from. Parts that share a name (event or ship-only versions) get what their class name adds,
  e.g. *Tempest II Missile (CitCon)*.
- The layout follows the community loadout calculators (erkul.games among them); no code or data is taken from them.

## Where the data comes from, and why not the game files
- **The Star Citizen Wiki's game data** (api.star-citizen.wiki): every vehicle's hardpoints with sizes and stock
  parts, and every ship component's numbers. The wiki asks to be credited and allows non-commercial use; DataLink
  is free, and the tab credits it. Shop prices are **UEX Corp**'s (uexcorp.space), as the wiki relays them.
- **DataLink never reads the game's files** (`Data.p4k`), even though the data would stay on the PC. The EULA
  forbids software that "collects information from or through the Game"; keeping it local doesn't change that, and
  [terms-of-service.md](terms-of-service.md) rules out game files. Community sites do that extraction themselves; we
  use their published result, like the mining data.
- We don't copy other loadout sites' data either (no API, their own terms).

## Power: how it's worked out (app/static/power.js)
- **Several power plants don't add up.** Each gives an equal share of its output plus its size for every other plant: two
  24-segment size 3 plants make 30, not 48. This matches the wiki's own total on every ship whose plants are listed.
- **Only so many shield generators run at once** (two, on nearly every ship). Others are spares, so they aren't in the totals.
- **The guns share a pool** that belongs to the ship: the Hammerhead's 24 guns want 21.6 segments and share 10.
- **Each part has a minimum.** Below it, it's off. Between the minimum and full, shields and coolers give their share of the
  output times the step's factor from the game's data (0.7, 0.85, 1). How the game combines the two isn't published, so
  the numbers below full power are estimates.
- **Cooling needed** is every segment used, plus those of the shields, radar, drive, life support and tools again: the wiki's
  own sum, matched on all ships.
- Thrusters, life support and tools aren't parts you can change here, so their needs come from the ship's record (`pwr.own`).

## Suggestions: how they're worked out (app/static/suggest.js)
- It looks for the fit with the best score around the kept parts: slots that take the same parts change together, one kind at a
  time, until nothing improves by about one percent. That's a good answer, not a proof that nothing beats it.
- **A goal is a set of weights** (`GOALS`). Gains count by their share, so 10% more DPS weighs the same as 10% more shield.
- **Guns** count with the power they get at the *Fight* split. Distortion counts for nothing (it doesn't hurt a hull), guns with
  less than three quarters of the usual range for their size count less, and turrets count half. Pilot guns whose projectile speed is more than
  5% off the rest count 75%, as they need their own aim point. These weights are our own judgement, not game data.
- **Only parts a player can get:** sold in a shop (in the patch before, from `prev`, while a new patch's data has no prices yet), or with a
  blueprint (`ships_info` sends which). The slot's own stock part is always allowed. Event, alien and capital ship versions, rocket pods
  and ground launchers' missiles are left out.
- **Cooling** is judged twice: at the goal's own split and at the power split set on the page, both with what the coolers make now and
  with what they could make at full power. Running short weighs more than anything else. The panel says when the split is too hot,
  and why no cooler is offered: it's kept, it has too little power, or none that fits is enough.
- **Signature, part health and distortion limits** count a little in the fighting goals and most in *Low signature*. Resistances don't
  change a suggestion: in the 5.0 data they're the same on every part of a kind.
- **Missiles** go by damage. With a lock type chosen, others count half, so they're swapped for the chosen type.
- **Radars** go by aim assist range times sensitivity. Spare shield generators are left alone.

## Signature: how it's worked out (app/static/power.js, `signature`)
- **EM** = every powered part's EM times its output at its power, plus the power plants' EM for the share of their segments in use, plus
  life support; times the armour's factor. **IR** = the coolers' IR times the share of their cooling in use, times the armour's factor.
- At full power this is the wiki's own total within 2% on over 95% of spaceships (tested). The page uses the real power split instead, so
  its number is usually lower than the wiki's, which powers everything at once.

## Updating the data each patch
- `tools/update_ship_data.py` reads the wiki's item lists (guns, missiles, racks, shields, power plants, coolers,
  quantum drives, radars) and every vehicle's page (~320 requests, one at a time with a pause) and writes
  `app/data/ships.json`. `--cache DIR` keeps the raw answers while working on the tool; `--only NAME ...` for a few
  ships.
- **Per patch:** run it, check the diff, commit and push to `main`. Players get it without a new release: the app
  fetches `app/data/ships.json` from GitHub (raw.githubusercontent.com) **at most once a day**, when the Shipyard tab
  is opened, and uses it if its `game_version` is newer. The copy is kept as `ship_data.json` in the data folder.

## For developers
- `app/data/ships.json`: `{game_version, built, source, prices, ships: {class: ship}, items: {class: item}}`.
  - ship: `n` name, `m` maker, `role`, `career`, `size`, `ground`, `crew`, `hp`, `shp` (stock shields), `scm`, `max`,
    `boost`, `pitch`/`yaw`/`roll`, `cargo`, `hfuel`, `qfuel`, `pgen`, `dps` (the wiki's stock totals), `pt` (port
    tags), `sm` (the armour's IR and EM factors), `oem` (EM of parts that can't be changed), `pwr` (`guns` pool, `shields` that run at once, `own` systems' segments), `buy`/`rent` (`[shop, system, aUEC]`), `slots`.
  - slot: `id` (the wiki's port path), `g` group (Pilot, a turret, Missiles, Components), `l` label, `k` kind (gun,
    rack, shield, power, cooler, qd, radar), `s` [min, max] size, `i` stock part, `lock` (can't be changed), `pf` (a turret
    the pilot can slave: counted in pilot DPS, as on the wiki), `pt` (port tags); racks also `mi` stock missile, `mc` count, `ms` missile size.
  - item: `k`, `n`, `s` size, `m` maker, `g` grade, `c` class, `tags` (only fits ports with these tags), `pw` power
    at full, `pr` ([fewest segments, most, [[from, output factor], ...]]), `buy`; guns `wt`, `dmg` per type, `alpha`, `dps`, `rpm`, `rng`, `spd`, `ammo`; missiles `dmg`, `sig` (what it locks on to),
    `lock` s, `spd`, `rmin`-`rng` lock range, `ang`, `arm` s; racks `mc`, `ms`; shields `hp`, `regen`, `delay`, `down`, `sres` ([least, most] resisted: physical, energy, distortion); power `gen`; coolers `cool`;
    quantum drives `qspd` (Mm/s), `spool`, `cd`, `fuel`; radars `aim` (m), `sens` (IR, EM, CS). Components also `em`, `ir`,
    `php` (own health), `emp` (distortion limit), `take` (share of physical, energy and distortion damage the part takes).
- `ShipData`: loads the bundled file or the newer cached one; `refresh()` / `refresh_later()`.
- `ShipBuilds`: `ship_builds.json`, at most 300 builds; `save()` keeps only a known ship and slot / part names that
  look like class names. `keep`: the slots the suggestions leave alone (missing in older builds: the changed ones are kept).
- Routes: `GET /api/ships_data` (the file as is), `GET /api/ships_info` (version, the ship you're flying, your
  builds), `POST /api/ship_builds` (`save` / `delete` / `list`). Not on the phone.
- `tests/test_shipyard.py`.
