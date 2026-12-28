# Your own alerts, callout limits and the ground warning (app/alerts.py, app/static/live.js)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## For players
**Settings > General > Your own alerts.** Pick a reading (hull, shields, fuel, height, oxygen, balance, ping and more), a
limit, and what happens: spoken, a chime, an alarm or a pop-up only. An alert fires once when the line is crossed, and
again only after the value has come back.

**Limits for the built-in callouts** changes the numbers behind *shields low*, *hull critical*, *sink rate* and the others.

**The ground warning learns your ship.** SC DataLink notes the hardest each ship has slowed its fall while you flew it. From
then on TERRAIN and PULL UP count down to the last moment you can still brake. Until it has seen that, it uses the
simple time to impact. The Board has a *Brake in* panel with the seconds.

## For developers
`alerts.py` decides what may be saved; `live.js` watches (`ownAlerts`, `learnBrake`, `brakeIn`). Alerts only show, say or
play something. They can't send anything to the game. A test keeps the readings and limits in both files the same.
