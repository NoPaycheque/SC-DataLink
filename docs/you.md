# You (app/static/you.js, app/items.py)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Everything about you on one page. It only shows things, and nothing on it leaves this PC.

- **Readings** come from the game's telemetry ([telemetry.md](telemetry.md)): health, oxygen, water, food, temperature, place, balance, contract, and a
  few of your ship's. Without telemetry this part says how to turn it on.
- **On you** follows the `<AttachmentReceived>` lines (`ships.Loadout`): the burst when you spawn starts with `Body_ItemPort`, and 5.0 writes one more
  line for each piece you put on. `local` lines are the game's guess and are skipped, `persistent` ones count. A `Store` move takes something off
  the list. Dropping something isn't logged. Moves in and out of storage since you spawned are listed below it.
- **In storage** is the same count as *Industry > Items*: item moves in the logs of the patch you're playing (`items.patch_chunks`), an estimate. The storage where you are now comes first
  (`<Update Inventory Location>`).
- The game never lists your pockets or your backpack, in the log or in telemetry, so the page can't show them.
- `GET /api/you` (`features.you_info`), on this PC only: a paired phone can't reach it.
