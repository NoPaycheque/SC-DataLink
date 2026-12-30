# You (app/static/you.js, app/items.py)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Everything about you on one page. It only shows things, and nothing on it leaves this PC.

- **Readings** come from the game's telemetry ([telemetry.md](telemetry.md)): health, oxygen, water, food, temperature, place, balance, contract, and a
  few of your ship's. Without telemetry this part says how to turn it on.
- **On you** is the burst of `<AttachmentReceived>` lines the game writes when you spawn (`ships.Loadout`). 5.0 writes no line when you swap
  gear on your body afterwards, so the page says when the list is from. Items you put into a storage since then are taken off it
  (`Loadout.without`), and those moves are listed below.
- **In storage** is the same count as *Industry > Items*: item moves in your logs, an estimate. The storage where you are now comes first
  (`<Update Inventory Location>`).
- The game never lists your pockets or your backpack, in the log or in telemetry, so the page can't show them.
- `GET /api/you` (`features.you_info`), on this PC only: a paired phone can't reach it.
