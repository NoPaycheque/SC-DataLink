# Reputation (app/standing.py, app/static/standing.js)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Your rank with each guild and faction, what the next one needs, and which contracts pay the most toward it.

## For players
Star Citizen 5.0 added guild ranks, and the better contracts ask for a guild rank **and** standing with the company. The
**Reputation** page shows both, how much you still need, and the contracts you can take now, best first.

**The number is a floor.** The game doesn't write your reputation where an app may read it. SC DataLink adds up the contracts
in the logs you still have, since the reset in 4.8. Open a card and type in what your mobiGlas says: it counts on from there.

Failed contracts can cost reputation. That isn't counted, so correct the number now and then.

## For developers
- `app/data/standing.json` (`tools/update_standing_data.py`, once per patch): `factions` with the ranks of each track, `contracts`
  {id: n(ame), c(ode), g: [[faction, track, amount]], q: [[faction, track, rank, reputation]] (what it asks for), pay, sys, ill, bp}, `prefix`.
- A finished contract is matched by its own id, from `<CLocalMissionPhaseMarker::CreateMarker> ... contractDefinitionId[...]`. Ids change
  between patches: then its title decides, and last the first part of its code name (`FoxwellEnforcement_...`) with the `[150 Rep]` from the notice.
- 5.0 writes no "Contract Complete:". `LineParser._contract_ends` makes that event from `<EndMission>` ([game-log.md](game-log.md)).
