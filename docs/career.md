# Career (app/career.py, app/landings.py)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## For players
- **Last session:** time, money, contracts, landings, new blueprints and the clips you saved, with a *Copy as text*.
- **Record:** hours on servers, each ship's hours, favourite places and the work you do most, from every log you have.
- **Is each ship worth it?** Money that came in while you flew a ship, minus its claims and repairs.
- **Landings:** each one is graded by how fast you were coming down at the end, S (1 m/s or less), A (2), B (4), C (7), D.
  Gear up or sliding sideways costs a grade.
- **Deaths:** what they have in common: the side you're hit from, the kind of fire, the place, the ship.
- **What went wrong:** crashes and lost connections in plain words, with a bug report to copy. You read it, change it and
  post it yourself. *Mark* notes the moment something odd happened.

Landings and death patterns need the game's telemetry and start counting now. They're kept in `landings.json`,
`death_cards.json` and `moments.json` in the data folder, on this PC only.

## Honest limits
- Mission pay reaches your balance without a label, so it's credited to the ship you were in, or had left within half an hour.
- Death patterns say nothing below 5 deaths.
- An error code without a known meaning is shown as unknown. `KNOWN_PROBLEMS` only holds explanations the log's own text supports.

## For developers
`CareerBuilder` and `ItemBuilder` run over each old log once (`ServerHistory.scan_backups`). `LandingWatcher` gets every
telemetry frame through `TelemetryClient.on_full`. Nothing here goes to the group.
