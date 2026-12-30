# Industry and Blueprints (app/industry.py, app/items.py, app/static/work.js)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## For players
- **Hauling.** Open delivery contracts from your log become a list of cargo and an order of stops. The log often leaves
  out where to pick up and how much, so fill in what's missing. You can add cargo of your own.
- **Trade.** The best single runs for your hold, money and system, from UEX Corp's prices.
- **Timers.** Refinery jobs, rentals or anything else. You get a pop-up and a spoken reminder. There's a savings goal too.
- **My items.** Where your things were last put, from the item moves in the logs of the patch you're playing (4.10, 5.0). A new patch puts everything you own in one place, usually your home, so older moves say nothing any more.
- **Re-gear.** What was on you when you died, with the cheapest shop for each piece.
- **Rock breaker.** Type in a rock's mass and resistance and see which laser heads can break it.
- **Blueprints** (its own page). What you have and what's missing, the recipe, and which contracts can award it. *Made with* lists only blueprints that need one material, by its exact name in the recipe, yours first and then by amount.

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
  gives its id (5.0 writes `<Query Inventory> Request[n] Inventory[you:Location:id]` instead), `<Inventory Mgmt Request Queued>` is one move with item and amount. `items.ItemBuilder` runs once per log
  file, cached in `server_history.json`.
- `industry.plan` tries every order for up to 7 places, then nearest-next improved by moving stops.
- Update once per patch: `tools/update_craft_data.py --cache DIR`, then `tools/update_ship_data.py --cache DIR` and `tools/update_starmap_data.py`. The ship
  tool keeps the last patch's main numbers under `prev`, which is how the Shipyard shows what a patch did to a build.

## There and back, and what your runs earned
**Trade > There and back** finds two places that each sell what the other buys. *You need* is the most money you have out at any time:
the way back is paid from the first sale.

**What your runs earned** puts each cargo purchase in your log with its sale (`app/trades.py`). The log only says what you *asked* the
counter for, so a run is held against your balance: a request where the money didn't move is dropped, and one without a balance reading
says *unconfirmed*. Cargo sold without a purchase is counted apart, as mined or found.

The log line's shape comes from other projects' published examples. It hasn't been seen in our own logs yet, so check the first run.

## What I want to make
Click **Make it** on a blueprint (Blueprints tab). The materials are added up, you tick what you have, and the page lists the fewest
places to mine the rest (`app/crafting.py`): always the place with the most of what's left, the better odds deciding a tie.
