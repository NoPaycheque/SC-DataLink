# Quantum planner (app/quantum.py, app/static/quantum.js)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Plan a stop in empty space, or a way around places you'd rather not meet people. A jump runs in a straight line and you
can end it early. So one jump can stop anywhere on its line, and a few jumps can reach any point between the planets and
stations: *"Jump toward ARC-L3. Stop with 23.3 Gm left. Jump toward CRU-L5. Stop with 8.4 Gm left."*

## For players
Pick the system, where you start and your ship, then one of four ways to plan:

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

**"44 Gm left"** is the distance the game shows on your quantum screen while you travel. End the jump when it gets there.

**Guide me** puts the route on top of the page. With the game's telemetry on, it counts you down ("10", "5", "Stop now")
from the distance the game reports. It says so if you jumped toward the wrong place, and if you stop early or late it works
out the next jump again from where you really are. It only speaks and shows: you end every jump yourself.

**Trouble areas** are yours to edit: tick them, change their size, add one on the map. The list starts with likely ambush
places: Ruin Station, Rat's Nest and Checkmate, and both ends of the Stanton - Pyro jump point (Grim HEX is there, switched
off). **It isn't live. SC DataLink never knows where other players are.** A quiet spot is unlikely to be on anyone's way, not
guaranteed to be empty.

**Your spots:** name a stop and save it to plan to it, or from it, later.

**Dead drops:** hide a note at a spot and give someone the code. Pick a spot, write a title, a clue and a note, and click
**Make the code**. Whoever gets it pastes it under *Find one*, plans the way there, and opens the note when they arrive (it
opens by itself when *Guide me* gets them there). **Add to a trail** before the last one makes a treasure hunt of up to 10
drops: each note holds the next code. Lock a drop with a word, and only someone who knows the word can read it, so a clue can
ask for the word. Without a word, anyone with the code can read all of it. A code holds only what you typed and the spot
you picked, never where you are, and the app sends it to nobody: you do. Nothing is placed in the game, so there's no crate to
find, unless you leave one.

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
- `GET /api/quantum` (map, ships, your areas and spots), `POST /api/quantum` (`do`: `reach`, `around`, `quiet`, `route`,
  `after`, `keep`). Not on the phone. Areas and spots are kept in `quantum.json`.
- The countdown is `quantumGuide` in `quantum.js`. It reads `ship.qt` from the telemetry view and has no way to act.
- Dead drops: `app/drops.py` (`make`, `read`), `app/static/drops.js`, `POST /api/drop`. A code is `SCDROP1:` + packed JSON; a word
  encrypts it (scrypt, ChaCha20-Poly1305). Never fill the spot in from the telemetry (tested).
- Tests: `tests/test_quantum.py`, `tests/test_ship_voice.py`.
