# Industry and Blueprints (app/industry.py, app/items.py, app/static/work.js)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## For players
- **Hauling.** Open delivery contracts from your log become a list of cargo and an order of stops. The log often leaves
  out where to pick up and how much, so fill in what's missing. You can add cargo of your own.
- **Trade.** The best single runs for your hold, money and system, from UEX Corp's prices.
- **Timers.** Refinery jobs, rentals or anything else. You get a pop-up and a spoken reminder. There's a savings goal too.
- **My items.** Where your things were last put, from the item moves in every log you have.
- **Re-gear.** What was on you when you died, with the cheapest shop for each piece.
- **Rock breaker.** Type in a rock's mass and resistance and see which laser heads can break it.
- **Blueprints** (its own page). What you have and what's missing, the recipe, and which contracts can award it.

## Where the numbers come from
| What | Source | When it's fetched |
|---|---|---|
| Blueprints, contracts, mining gear, places | Star Citizen Wiki API, packed into `app/data/craft.json` by `tools/update_craft_data.py` | from this project's GitHub, at most once a day |
| Commodity and shop prices | UEX Corp's public API | when you open Trade or click *Find the cheapest shops*; kept an hour (commodities) or a day (items) |
| Items, contracts | your own `Game.log` files | never leaves the PC |

The request to UEX holds nothing about you: a fixed address and the app's name.

## What it can't know
- **Item counts are an estimate.** The log shows moves, not what you had before, what a kiosk sold, what the freight
  elevator took or what a wipe removed. *Start over from today* resets the count.
- **Route order uses rough steps:** same planet, same system, other system. Nobody publishes exact positions.
- **Breaking power is the community's rule of thumb,** `mass / (1 - resistance) / 5`. CIG doesn't publish the formula.

## For developers
- Log lines (`parsers/rules.py`): `<RequestLocationInventory>` names the storage you open, `<RequestOrCreatePersonalInventoryData>`
  gives its id, `<Inventory Mgmt Request Queued>` is one move with item and amount. `items.ItemBuilder` runs once per log
  file, cached in `server_history.json`.
- `industry.plan` tries every order for up to 7 places, then nearest-next improved by moving stops.
- Update once per patch: `tools/update_craft_data.py --cache DIR`, then `tools/update_ship_data.py --cache DIR` and `tools/update_starmap_data.py`. The ship
  tool keeps the last patch's main numbers under `prev`, which is how the Shipyard shows what a patch did to a build.
