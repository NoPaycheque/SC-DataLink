# Group intel: who hit the group today, and the threat board

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

`app/intel.py` (`IntelLedger`, `clean_record`, `pretty_dest`), wired in `AppState` and `core.Companion`. Shown on the
**Group** tab (threat board) and in the live feed.

## What makes a record
Only `<Vehicle Destroyed>` lines (see [game-log.md](game-log.md)), in `AppState._on_vehicle_destroyed`:

| `e` | When | `foe` |
|---|---|---|
| `lost` | **your** ship destroyed or disabled in combat by a player (not you, not an NPC or entity, not a friendly/party member) | the killer |
| `kill` | you destroyed or disabled a **player's** ship in combat | the owner, once a line names their account id (`_owner_sighting`) |

A record is `{id, by, e, ts, foe, what: destroyed|disabled, ship, place, server, shard}`.
- `id` = `<you>-<e>-<ts>-<foe>`, so reading the same log again (restart, history) adds nothing.
- `place` = `Companion._place_now()`: your last quantum arrival, named by `MiningData.place_for` (mining spots), or
  `pretty_dest` (stations, cities, jump points). Party and nav markers give no place. It's "where you last jumped to",
  so it can be a little off.
- On-foot kills aren't in the 4.x log, so they never make a record.

## Sharing
- `{"k": "intel", ...}` items in the encrypted `batch` messages (no `by`: the sender is known from the signature).
  Older apps ignore the kind; the relay server needs no change.
- Kept while disconnected (with `mine` records, up to 300 together).
- Own records of the last 24 h are re-sent every 30 min and when a member comes online (`intel_resend`).
- Receivers check them with `intel.clean_record` and keep each `id` once (`core.intel_remote`).

## What it shows
- **Threat board:** the group's `lost` records of the last 30 min.
- **No dossier.** Until 0.19.3 the records built a 30-day "hostile dossier", a long-term list of players and
  their kills. It was removed to stay well inside the Terms of Service ([terms-of-service.md](terms-of-service.md)).
- **Live:** a fresh (< 15 min) remote `lost` record makes a `THREAT:` feed alert (red when it's your server). A remote
  `kill` makes a green feed line.
- **No "hostile nearby" alerts** since 0.19.8 (the Sightings page was removed): a foe is only remembered internally.

## Storage
`intel.json` in the data folder: `{records: [...]}`, newest 4000, one day (`KEEP_S`). Written by the push loop at most every
5 s (`IntelLedger.flush`), not on every record.
