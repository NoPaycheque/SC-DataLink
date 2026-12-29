# Quantum planner (app/quantum.py, app/static/quantum.js)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Plan a stop in empty space, or a way around places you'd rather not meet people. A jump runs in a straight line and you
can end it early. So one jump can stop anywhere on its line, and a few jumps can reach any point between the planets and
stations: *"Jump toward ARC-L3. Stop with 23.3 Gm left. Jump toward CRU-L5. Stop with 8.4 Gm left."*

## For players
Pick the system, where you start and your ship, then one of five ways to plan:

- **Reach a spot.** Click an empty part of the map. You get up to four routes with the **fewest jumps** that get there: usually
  one or two, more when the star or one of your trouble areas is in the way. Each says how close it lands. The dashed line
  on the map is the edge: every jump ends between you and a place, so no number of jumps gets outside it. Click out there
  and you get routes to the closest point you can reach.
- **Avoid trouble.** Pick where you're going. Routes stay out of your trouble areas and arrive from an angle off the lines
  people usually fly, because an interdictor has to wait *on* a line (the Mantis' snare reaches 20 km). Trips to another
  system are planned leg by leg through the gateways.
- **Find a quiet spot.** Points far from every place and every line between busy places. Good for logging off, moving cargo
  between ships, or meeting friends.
- **Build it myself.** Choose each jump and its stop. The page says when a star or planet is in the way.
- **Set a snare.** For Mantis pilots: where to sit so that ships on a route pass within the snare's reach. See below.

**"44 Gm left"** is the distance the game shows on your quantum screen while you travel. End the jump when it gets there.

**Guide me** puts the route on top of the page. With the game's telemetry on, it counts you down ("10", "5", "Stop now")
from the distance the game reports. It says so if you jumped toward the wrong place, and if you stop early or late it works
out the next jump again from where you really are. It only speaks and shows: you end every jump yourself.

**Trouble areas** are yours to edit: tick them, change their size, add one on the map. The list starts with likely ambush
places: Ruin Station, Rat's Nest and Checkmate, and both ends of the Stanton - Pyro jump point (Grim HEX is there, switched
off). **It isn't live. SC DataLink never knows where other players are.** A quiet spot is unlikely to be on anyone's way, not
guaranteed to be empty.

**Your spots:** name a stop and save it to plan to it, or from it, later.

### Setting a snare
Pick where ships are going and where they come from. *Show cargo routes that pay* lists the jumps that the best-paid cargo
runs have in common, from UEX's public prices. That says where hauling pays, **not where anyone is**.

- **On the line.** Set off from where the ships set off, jump toward the same target, and stop where the plan says. Every
  jump to a place runs to its middle, so the lines close up on the way in: with 0.6 Gm left on Hurston to Crusader, the 20 km
  snare reaches everyone who left within about 1,050 km of where you did. Further out it reaches fewer. Type your own stop to compare.
- **One spot for several routes.** Close to the target, lines from different places run side by side. The plan sends you to the target
  and then a set distance back out, for example 134 km from the Stanton Gateway for Checkmate, Patch City and Monox together.

Good to know: only the Mantis has a snare (20 km, about 90 seconds to charge). It stops everyone, friends too, and is a
crime under the law. It catches ships well into a jump only, and won't run where it touches a safe zone; how big those are isn't
published, so move further out if it refuses. Stations that circle a planet drift off the line: gateways and L stations
don't. Figures are from the Star Citizen Wiki, and **the plans haven't been flown in the live game yet**.

There's no *Guide me* for a snare: CIG doesn't allow telemetry to be used "to gain an unfair advantage", so these plans use
map positions and public prices only. Watch the distance on your own quantum screen.

### How exact is it?
- At 200 Mm/s, half a second is 0.1 Gm (100,000 km). Stops are planned to 0.1 Gm, and each route says how close it should
  land. Meet friends by joining their party marker, not by flying to the same numbers.
- Time and fuel use your ship's **stock** quantum drive and tank until you've made a jump of 3 Gm or more with the telemetry on. Then the range is
  what your own jumps used (`app/qtrange.py`), and you're told when a jump is longer than your tank. Times leave out spooling, speeding up and slowing down.
- A station that circles a planet moves with it, so whether the planet is in the way isn't checked for those.
- The positions are the game's own, published by the Star Citizen Wiki. They were checked against the distances players
  report to UEX, but the planner hasn't been flown in the live game yet. Tell us if a counter starts somewhere else.

## For developers
- `app/data/starmap.json`: `{game_version, built, source, systems: {name: [[place, kind, x, y, z, obstruction radius, arrival
  radius], ...]}}`, metres. Built by `tools/update_starmap_data.py` once per patch from the wiki's published game data.
  **Hidden places are left out**: only what the player's starmap shows. `StarmapData` refreshes it from this project's GitHub
  at most once a day, when the page is opened.
- `quantum.py` is plain geometry, no network and no game. `reach` tries one jump, then two, and so on, and stops at the first
  count that works. The last two jumps are exact (the line back from the last target through the spot must cross the jump
  before it); earlier stops are sampled, so beyond two jumps a shorter route could in rare cases be missed. It gives up after
  6 seconds and offers the nearest it found. `nearest_reachable` finds the closest point inside the shape the places span. `around` tries stops along every first jump and keeps those whose last jump
  arrives at least 2 degrees off every usual line and outside the marked areas. `quiet` scores stops by their distance to
  lanes and places. `after_stop` plans on from a stop that came out a little off.
- `app/snare.py`: `on_line` (a stop on one route, and how wide it reaches back at the start), `shared` (one ray out from the target that
  the most routes pass within 20 km of), `cargo_lanes` (the jumps the best 400 runs share). It must never take in anything from the log or telemetry.
- `GET /api/quantum` (map, ships, your areas and spots), `POST /api/quantum` (`do`: `reach`, `around`, `quiet`, `route`,
  `after`, `snare`, `lanes`, `keep`). Not on the phone. Areas and spots are kept in `quantum.json`.
- The countdown is `quantumGuide` in `quantum.js`. It reads `ship.qt` from the telemetry view and has no way to act.
- Tests: `tests/test_quantum.py`.
