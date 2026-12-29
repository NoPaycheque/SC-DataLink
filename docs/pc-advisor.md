# PC advisor (app/advisor.py)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Settings → **PC advisor**. When the player clicks **Scan my PC**, SC DataLink checks the things that most often make
Star Citizen run slower than it could, and lists suggestions with a button that opens the right Windows page.

**It only reads.** Nothing on the PC or in the game is changed: every change is the player's to make. That keeps it
inside the Terms of Service ([terms-of-service.md](terms-of-service.md)) and avoids surprises.

## How it works
- `collect()` gathers facts (about 2-5 s): one PowerShell call for CIM / WMI (CPU, RAM sticks, page file, GPUs and
  driver dates, physical disks and partitions, Device Guard), the registry (Game Mode, GPU scheduling, Game Bar
  background recording, power mode, per-app GPU preference, video memory), `powercfg /getactivescheme`, display modes
  (`EnumDisplaySettingsW`), the shader cache folders in `%LOCALAPPDATA%\Star Citizen`, OBS's `basic.ini` and the
  biggest programs in memory (psutil, added up per program).
- `evaluate(facts)` turns them into items: `{id, status: bad | warn | info | good, title, found, advice, impact,
  action, link}`. It's pure, so `tests/test_advisor.py` covers it with made-up facts.
- `open_target(key)` opens only the pages in `OPENERS` (ms-settings: pages, Power Options, Performance Options for the
  page file, Core isolation, Task Manager, the shader cache folder). The dashboard sends the key, never a command.
- Routes: `POST /api/advisor_scan` (one scan at a time), `GET /api/advisor` (the last result), `POST /api/advisor_open`.

## The checks
| Check | Flags | Why it matters for Star Citizen |
|---|---|---|
| Game drive | hard disk (bad), USB (warn) | The game streams the universe from disk |
| Free space | game drive < 15 GB (bad), < 40 GB (warn); Windows drive < 15 GB | Patches, page file, shader cache |
| RAM amount | < 16 GB (bad), < 32 GB (warn) | The game alone often uses 14-20 GB |
| RAM speed | slower than the kit's part number says (bad); DDR5 ≤ 4800 / DDR4 ≤ 2400 (warn) | XMP / EXPO off; the game leans on memory speed |
| RAM sticks | one stick (warn) | Single channel halves the bandwidth |
| Page file | off (bad), small with < 32 GB RAM (warn) | Out-of-memory crashes |
| CPU | fewer than 6 cores (warn) | The CPU usually limits FPS in cities |
| GPU driver | > 1 year (bad), > 5 months (warn); no driver (bad) | Crash fixes and Vulkan performance |
| Video memory | < 8 GB (warn) | Texture stutters |
| Laptop | on battery, game not set to the fast GPU | Throttling, wrong GPU |
| Power plan | Power saver / Best power efficiency (bad), Balanced (info) | CPU clocks held down |
| Game Mode | off (warn) | Background work gets priority |
| GPU scheduling | off (info) | Needed for frame generation |
| Game Bar background recording | on (warn) | Records the whole time you play |
| Memory integrity | on (info, security trade-off) | Costs some games 5-10% |
| Monitor | running below its highest refresh rate (warn) | You can't see more FPS than the refresh rate |
| Shader cache | folders from old game versions (info) | Wasted space; a clean rebuild after patches helps stutters |
| OBS | x264 / CPU encoder (bad), 4K output (info) | Encoding on the CPU costs FPS |
| Background programs | any program using ≥ 1.5 GB | Memory the game could use |

## Star Citizen settings
`app/gameperf.py` adds a second card to the same scan, from the player's own Game.log and the newest LogBackups
(up to 8 files from the last 21 days). What the game writes there:

| Log line | Used for |
|---|---|
| `=== Level Profile Statistics===` block: Frames, Memory (Committed / WorkingSet), `CPU (MainThread)`, `CPU (WholeFrame)`, `GPU`, each with FPS, ms and frame-time buckets `<16 <20 <25 <30 <35 <40 <45 <50 slower` | What limited each level, hitches, memory use |
| `Change resolution: 3840x2160 (Borderless at 240.000Hz)` | Output resolution, window mode, refresh |
| `FSR initialized successfully` (or DLSS / XeSS / TSR) | Which upscaler |
| `Reallocating render resources with scale factor 0.67 (2560x1440)` | The render scale (1.00 = native) |
| `31831MB physical memory installed, 18974MB available` | Memory free when the game started |

- **The GPU row is only written while the game's info overlay is on** (`r_DisplayInfo` ≥ 1). Without it a level
  still counts as CPU-limited when the main thread takes ≥ 90% of the frame time; otherwise "unknown", and the advice
  asks for one session with the overlay on.
- A level is **GPU-limited** when GPU time ≥ 85% of the frame time, **CPU-limited** at ≤ 70%, in between "both".
  Levels under 3000 frames or with the GPU idling above 400 FPS (menu, loading) are skipped.
- It looks at the **slowest quarter of play** (by frames) and the **faster half**, using levels with the current
  resolution and render scale when there are at least 15 000 frames of them.
- Suggestions: less upscaling when the CPU is the limit and the graphics card would still keep up at a higher render
  scale in both busy and light areas (GPU time scaled by the pixel count, a rough estimate); upscaling on / one step
  further and GPU-heavy settings when the graphics card limits; view distance, lights and particles (USER.cfg) when
  the CPU limits; the FPS cap; VSync in USER.cfg; hitches (frames over 50 ms); memory; windowed mode.

## Memory warning
Players measured Star Citizen 5.0 asking for more than 55 GB, growing the longer they played. When Windows has none left, the game
stutters and then crashes. SC DataLink says so before that (`app/memwatch.py`; Settings > General turns it off): when memory plus page
file is 93% used, or when it will run out within 20 minutes at the rate it's growing. It's quiet in a fight and repeats at most every 20
minutes. Restarting the game in a safe place gives the memory back. The app only watches: it closes nothing.
