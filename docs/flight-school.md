# Beat your ghost, and flight school (app/school.py, app/static/school.js)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

You only ever race yourself. It needs the game's telemetry, and there's nothing to start.

## Your ghost
Your ghost is your own best landing in the ship you're flying, at this place if you've landed here before. Come down below
150 m and the Ship tab shows both of you on a rail, how many seconds you're ahead or behind, and whether you're coming down
faster or slower than it did at that height. After touchdown it says who won. Best means the grade first, then the
softest touchdown; being quicker doesn't beat a softer ghost.

A landing can be a ghost when its gear was out and it was recorded from at least 60 m up. Landings from before 0.30.0's
last builds kept only 25 seconds, so an old ghost may start lower.

## Flight school (Career > Flight school)
| Drill | Bronze | Silver | Gold |
|---|---|---|---|
| **Feather touch:** touch down gently, gear out | 2 m/s | 1 m/s | 0.5 m/s |
| **Express delivery:** from 100 m to the ground, still graded A or better | 40 s | 25 s | 15 s |
| **Hat trick:** three landings in a row at this grade | B | A | S |
| **Rock steady:** hold still 5 to 80 m up, within 2 m | 15 s | 30 s | 60 s |
| **Ghostbuster:** beat your ghost | once | 5 times | 20 times |
| **On a dime:** end a planned quantum jump close to the mark ([quantum.md](quantum.md)) | 1 Gm | 0.4 Gm | 0.1 Gm |

The marks are first guesses that haven't been flown yet. Tell us if one is far too easy or can't be done.

## For developers
- `landings.py` keeps an approach's last 150 m (`trace`: seconds before touchdown, height, vertical speed). `ghost_of` picks
  the one to beat, `compare` judges a landing against it (`vs` on the record), `School` keeps the best and the medals in
  `school.json`. The live comparison is `ghostTick` in `school.js`.
- `GET /api/school?ship=&place=`, `POST /api/school` (how close a planned jump ended), events `landing` and `medal`.
- Tests: `tests/test_ship_voice.py`.
