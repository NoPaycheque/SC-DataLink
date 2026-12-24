# The game's USER.cfg (app/usercfg.py)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Settings → **Game settings** (its own sub-tab) writes a few console variables to the game's `USER.cfg`.

## How the game treats the file
- **Where:** `<install>/USER.cfg`, next to `Game.log` (e.g. `LIVE/USER.cfg`). Each install (LIVE, PTU) has its own;
  the card edits the one SC DataLink follows.
- **When:** the game reads it once, when it starts. Changes apply at the next launch.
- **What it accepts:** only variables CIG whitelists. Everything else is refused, and the game logs each refusal
  near the start of `Game.log` (real 4.10 line):
  `[CVARS]: [CHANGED] CXConsole::LoadConfigVar(): variable [r_Foo] is marked [Not Whitelisted] with a value of [1]; config file attempting to change to [0] - IGNORING`.
  Accepted variables are **not** logged.
- **Launcher options don't belong here.** Lines like `-high`, `-useAllCores` are command-line options, and the game
  logs `Legacy Arguments Used ... in user.cfg`. The card points them out and leaves them alone.

## What SC DataLink does
- **Its own block only:** it writes between two marker lines at the end (`BEGIN` / `END`). Everything else in the
  file is the player's and is kept byte for byte; a variable from the list that the player's own lines set too is
  flagged on the card (the later line wins).
- **Backup** of the whole file before each change, to `usercfg_backups/` in the data folder (the newest 20).
- **Checked values:** each variable has a type and range (`CVARS`); anything else is refused.
- **Status per setting**, from the log of a launch that started **after** the last save (first log timestamp vs
  the file's modified time): "accepted" (not refused), "ignored by the game" (refused), or "next launch".
  This is how a patch that changes the whitelist shows up without anyone keeping a list current.

## The list (`CVARS`)
Collected 2026-12-12 from the community configs for 4.x / 5.0, which disagree with each other a lot:
[troubleNZ](https://gist.github.com/troubleNZ/6cd32da6eabaaf9d20492d6eeda221af) (4.10 / 5.0, VR),
[Konshu](https://gist.github.com/Konshu/7f4f61ce9ec893fad8921be87f4571c7) (4.5),
[yerts-SCCT](https://github.com/scubamount/yerts-SCCT) (about 90 variables, many of them terrain debug switches) and
[Chadarius](https://github.com/Chadarius/sc-config). `src` on each entry is how many of the four set it.
Kept: what a player would want to change and the menu doesn't offer, grouped as on the card:
- **Frame rate:** FPS cap, FPS cap in the background (`sys_MaxIdleFPS`: frees the GPU for a second monitor while
  alt-tabbed), VSync.
- **Renderer:** Vulkan / DirectX 11 (`r.graphicsRenderer`), texture streaming pool, shader quality (one control for
  the eight `q_Shader*` variables).
- **View distance and detail:** object / detail / vegetation / light view distances, most dynamic lights, most lit
  projectiles (heavy fights), particle quality, tessellation, decal lifetime.
- **Image and effects:** motion blur, depth of field, sharpening, film grain, vignette, SSDO, screen-space
  reflections, colour grading, eye adaptation, bloom, lens flares, particle motion blur.
- **Camera and mouse:** on-foot FOV in combat and in social areas (the menu sets only the general FOV), mouse
  acceleration and smoothing.
- **Overlays and console:** info overlay, frame-time graph, session QR code, `Con_Restricted`.

Left out: what the game menu already sets (resolution, window mode, the general FOV, quality tiers - stored in
`USER/client/0/Profiles/default/attributes.xml`), debug and logging switches, VR settings, and variables the
sources themselves say no longer work (`r_MultiThreaded`, `r_AntialiasingMode`, `r_TexMaxAnisotropy`,
`r_ChromaticAberration`, ...).

**"Your own lines"** (a text box under the list): anything else, one `name = value` per line with a single value
token, up to 60 lines. Written after the catalogue in our block, with the same accepted / ignored status. A variable
from the catalogue must be set with its control, so the two can't disagree.

"Accepted" means the game didn't refuse it: a misspelled or removed variable isn't logged either, so it would look
the same. "Ignored by the game" is certain.

To add a catalogue entry: a dict in `CVARS` (cat, name, label, kind, its range or options, src, help).

Is it allowed? `USER.cfg` is the game's own, long-standing way to set these; CIG's whitelist decides what applies.
SC DataLink only edits the text file while the game isn't reading it - nothing touches the running game.
