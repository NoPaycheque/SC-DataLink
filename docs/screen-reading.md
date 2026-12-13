# Reading the HUD (app/hudreader.py)

The log never says who you targeted, and it has no player count. Both are on the screen, so `HudReader` reads them
with Windows' built-in OCR (the same `screen.OcrReader` as the server-name and wallet readers). It runs only while
you're on a server **and** Star Citizen is the foreground window. Setting: `hud_ocr` (Settings, on by default).

## What it reads
| Region (fraction of the game window) | What's there | Result |
|---|---|---|
| `TARGET_BOX` 0.44-0.56 × 0.53-0.60, every 1 s | the label under the crosshair: the target's handle, then its distance (`SOMEPILOT99` / `8.8km`) | a sighting, source `target`: "you targeted them in Aegis Idris-P, 8.8 km away". The same target isn't reported again within 60 s |
| `PANEL_BOX` 0.80-0.99 × 0.15-0.26, only after a target was read | the target panel: ship name, `FACTION ▸ UNKNOWN`, velocity | ship and faction for that sighting |
| `CHAT_BOX` 0.0-0.30 × 0.30-0.75, every 3 s | the chat box, middle left (0.04-0.23 × 0.40-0.58 on the test screenshot): `[GLOBAL] Name: message` | a per-server tally of who talked on Global (`AppState.chat_players`). Global chat is per server, so they're all on yours. A dossier / hostile player talking raises one alert per server |

The Sightings tab lists the Global chat speakers ("Players in Global chat": status, first / last heard, whether the
log also saw them nearby). The window's player count (`AppState.players_here`) is the sightings on this shard plus the Global chat speakers,
each counted once. The game doesn't log the server's population, so this is still a lower bound, but chat adds
the many players who are never near you.

## How the reading is made reliable
- **Only bright pixels are kept** (`bright_only`, brightest channel ≥ 225): the HUD text is near-white, the terrain
  and space behind it aren't. On the test screenshot this turned `SOMEPILOTgg` into `SOMEPILOT99` and `IGLOBAI-I` into
  `[GLOBAL]`. Enlarging the image didn't help.
- **Handles are compared with `name_key`**, which folds what OCR confuses (l/i/1, o/0, g/9, s/5, z/2, b/8) and drops
  spaces, `_` and `-`. "Pilotl 122" and "Pilot1122" are the same player. A read is matched to the spelling the
  app already knows (sightings, contacts, dossier) before it's stored (`AppState._canonical`). The crosshair label
  is upper case.
- **Chat reads of one name vary** (moving background): "Wingrider" / "Wingrkder". `same_player` treats names of 5+
  characters that are 80%+ alike as one player, and the spelling read most often is shown (each read is a vote).
- The target label must be a one-word handle on the line right above a distance (`parse_target`), so HUD words such
  as "NO POWER" or "CAVE" never become players.
- **The target label is read in the red channel only:** white (neutral) and red (hostile) labels stay; blue ones
  (friendlies, travel points) vanish before OCR.
- **The target panel must show a FACTION line.** The crosshair label also names nav markers and places ("OLP",
  218 km: an orbital laser platform, seen live on 2026-12-13); only ship targets have a faction.

Measured on a 3840×2160 screenshot (2026-12-13): target 4 ms clean + 8 ms OCR, panel 10 + 13 ms, chat 61 + 29 ms.

## Not read (yet)
- Whether the target is outlined white (neutral) or red (hostile): the outline is around the ship in the world, not
  in a fixed place.
- The chat box at another position or size than the default. Moving it in the game's HUD settings breaks the chat
  tally (the target still works).
