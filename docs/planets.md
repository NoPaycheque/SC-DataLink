# Planet maps (app/planets.py, app/static/planets.js)

> **Unofficial third-party app.** DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

A map of every planet and moon with where you've been, where you haven't, what you can mine there, and day and night.

## For players
Open **Planets** and pick a planet or moon.

- **Filled dots** are places you've been. They come from your old logs, so the map isn't empty on the first day.
- **Bright squares** are ground you've flown over below 15 km. Turn on **fill in while I fly** for these. It needs the game's
  telemetry (Settings > General > Game telemetry). The more time you spent there, the brighter the square.
- **Numbered circles** are the emptiest areas: the points farthest from anywhere you've been. *Where to look next* gives the
  way there as distance and heading, from a named place and from you.
- **What you can mine** lists the ores. On Nyx I it also says on which ground: copper in the desert, gold in the mountains.
- **Notes:** pick the **Note** tool on the map and click a spot. With **Move** you drag the map and click places. A rock you scan is added by itself while the app knows where you are.
- **Light:** how long it stays light or dark at every place, and where you are (also on the Overview).

**How does it know where I am?** The game doesn't tell apps where on a planet you are, only the name of the place, your heading
and your speed. The app works your way out from those between two named places. At the second one it sees how far off it
was and corrects the whole track. Expect to be within 5 to 20 km near named places, and further off after a long flight without
one. If a flight never reaches another named place, only the first 150 km count.

**When the game names only the planet** (often the case on Nyx I), the app can't tell where you are and the page says so. Pick the
closest place on the map, or any spot with the **Note** tool, and click **I'm here**. The map fills in from there, and up to 150 km
of what you flew just before is added too.

**To place yourself exactly**, type `/showlocation` in the game's chat and paste it on the page. You have to do both
yourself: the app never types in the game and doesn't watch your clipboard.

**What it can't do:** rovers and walking aren't tracked, because the game sends no speed for them. Flying sideways or
backwards counts as flying forwards. Places the starmap hides only show once you've been there.

Everything stays on this PC, in `planet_maps.json`. **Clear this map** forgets one planet. Your group never gets any of it.

### How sure are the times?
They match the community's VerseTime for Lorville, New Babbage, Area18 and Rustville. The turn of Nyx I was worked out by one
project and agrees with another player's tool to about 5 minutes. Mountains and your height shift sunrise by a few minutes.
Fuego has no times, because nobody has measured how it turns.

## Take me there
Pick a place on the map or in the list (or a spot with the Note tool) and click **Take me there**. The game doesn't let any app set a quantum
route, and mission sites such as the Onyx facilities aren't jump targets. So the app names the closest place you can jump to, then
guides you from there: heading, distance and which way to turn, on the page, spoken, and in the text HUD if you use it.

It works for places that aren't on your starmap **once you've been there**. Expect 40 to 250 km of flying to an Onyx facility on most moons, more
on the ones with few outposts. Your position gets less certain on the way, by about a tenth of the distance. Near the end, paste
`/showlocation` once and it leads you to the exact spot.

**What you'll find there isn't known to the app.** Whether guards and loot are still as you left them depends on the server you're on.

## For developers
- `app/data/planets.json` (`tools/update_planet_data.py`, once per patch): `bodies` {id: n, s(ystem), p(arent), k(ind), r(adius, km), pos,
  rot (hours a turn), off (degrees at 2020-01-01 UTC)}, `places` {body: [[id, name, kind, latitude, longitude, hidden]]}. The ids are the
  log's own (`<RequestLocationInventory> Location[...]`), so old logs match directly.
- **Two frames.** The files' frame of microTech is turned by 180 degrees, and all of Pyro by 85.23, from the one `/showlocation` and
  the rotation tables use. The tool turns them. Get this wrong and the sun is on the other side; `test_planets.py` checks four
  cities against VerseTime.
- Longitude is `-atan2(x, y)`, north is +z, and a heading of 90 is east. Squares are about 20 km wide everywhere (`grid`), so the
  percentage is ground, not degrees.
- `Tracker.feed` gets every telemetry view. `_known(point)` closes a track: with both ends known the error is spread over it, unless it's
  more than 35% of the way flown. Then only `ALONE_KM` from each end counts. `cells()` adds the flight you're on, which the book gets
  when it ends or the app closes (`close`). `im_here` is the player's own word for where they are.
- `Tracker.go` sets the goal, `guide()` says the next step; it travels in the telemetry view as `guide`. It has no way to act in the game.
- The telemetry's place never reaches the group: `mining_view_place` is for the player's page, `mining_place` for shared records.
