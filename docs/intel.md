# Group intel: hostile dossier and threat board

`app/intel.py` (`IntelLedger`, `clean_record`, `pretty_dest`), wired in `AppState` and `core.Companion`. Shown on the
**Sightings** tab.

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
- **Hostile dossier** (`IntelLedger.dossier`, cached per `version`): one row per player who has hit the group in
  the last 30 days: hits (destroyed + disabled), which members, which of their ships, how often the group got them
  back and in what, where, last seen. Anyone who reported a record is a member and never listed (friendly fire).
- **Live:** a fresh (< 15 min) remote `lost` record makes a `THREAT:` feed alert (red when it's your server) and a
  hostile sighting of the foe. A remote `kill` makes a green feed line.
- **Hostile on sight:** any later sighting of a dossier player (`_sight`) counts as hostile, and the alert says how
  many times they hit the group.

## Storage
`intel.json` in the data folder: `{records: [...]}`, newest 4000, 30 days. Written by the push loop at most every
5 s (`IntelLedger.flush`), not on every record.
