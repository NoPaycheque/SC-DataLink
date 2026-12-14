# PC advisor (app/advisor.py)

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
