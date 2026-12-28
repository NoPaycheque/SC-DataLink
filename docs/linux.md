# SC DataLink on Linux (not supported)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

**SC DataLink has no Linux version.** Star Citizen itself isn't built for Linux: Linux players run the Windows game
inside a Wine / Proton prefix (the community's [LUG Helper](https://github.com/starcitizen-lug/lug-helper), Lutris or
Steam). SC DataLink follows the game, so it's a Windows app too, and releases only carry the Windows exe.

That prefix is yours. SC DataLink never installs anything into it, changes it, or asks you to.

If you want to try anyway, there are two ways. Neither is tested or supported, and reports of what you find are welcome.

## Option 1: the Windows exe, in your own prefix
Putting `SCDataLink.exe` in the same Wine prefix as the game is the closest match to how it runs on Windows. It's your
call, done with your own tools (for example `WINEPREFIX=~/Games/star-citizen wine SCDataLink.exe`), and nobody has
checked how well it works. The parts that use Windows itself (the FPS counter, screen reading) are the most likely to
fail under Wine. Back up your prefix first.

## Option 2: build a native AppImage with `build.sh`
The repository has an experimental `build.sh` that builds a native Linux AppImage from the source code:
```
git clone https://github.com/NoPaycheque/SC-DataLink.git
cd SC-DataLink
./build.sh                         # -> dist/SCDataLink-x86_64.AppImage
./dist/SCDataLink-x86_64.AppImage
```
- **What it needs:** Python 3.10 or newer with `venv` and `tkinter`, plus `curl`.
  - Debian / Ubuntu: `sudo apt install git curl python3-venv python3-tk`
  - Fedora: `sudo dnf install git curl python3-tkinter`
  - Arch: `sudo pacman -S git curl python tk`
- **What it does:** runs the tests, builds with PyInstaller, then wraps the result with
  [appimagetool](https://github.com/AppImage/appimagetool).
- **If it says FUSE is missing:** install `libfuse2` (Debian / Ubuntu: `sudo apt install libfuse2`), or run it with
  `APPIMAGE_EXTRACT_AND_RUN=1`.
- **To update:** `git pull`, then build again.
- **A build check:** `.github/workflows/linux.yml` runs the tests and `build.sh` on Ubuntu when someone starts it by hand on
  GitHub (Actions > Linux build > Run workflow) and keeps the AppImage for 14 days. It says the app builds, not that it
  works next to the game.

The native build only reads files from the prefix. It doesn't write to it.
- **What works:** it finds `Game.log` and reads it live. The dashboard, group sightings, economy, contracts and
  servers work.
- **What doesn't:** the FPS counter (use [MangoHud](https://github.com/flightlessmango/MangoHud)) and screen reading.
- **Updates:** it never installs updates itself. It only says when a new version is out.

### Where it looks for the game
It searches these Wine prefixes for `drive_c/Program Files/Roberts Space Industries/StarCitizen/<LIVE|PTU|...>`:
- `$WINEPREFIX`, if set;
- `~/Games/star-citizen` (the default for LUG Helper and Lutris), and any other folder in `~/Games`;
- `~/.wine`;
- Lutris prefixes in `~/.local/share/lutris/prefixes`;
- Steam / Proton prefixes.

Is your prefix somewhere else? In the dashboard, go to Settings, then custom paths. Add the prefix (for example
`/mnt/games/sc-prefix`), its `drive_c`, or the `StarCitizen` folder itself.

### Where it keeps its data
Settings, your group, contacts and the old-log index go in `~/.local/share/SCDataLink` (or
`$XDG_DATA_HOME/SCDataLink`). Each run's log is `app.log` in that folder.

## For developers
- `app/osinfo.py`:
  - `IS_WINDOWS` and `IS_LINUX`, the data folder, and `child_env()`.
  - `child_env()` exists because the PyInstaller build sets `LD_LIBRARY_PATH` to its bundled libraries, and a browser
    started with that can crash. `child_env()` puts it back for programs the app starts.
- Windows-only parts are switched off with `IS_WINDOWS`:
  - `NoRtss` in core.py;
  - the FPS panel in control_window.py;
  - `screen.available()`;
  - `Updater.frozen`.
- **The process name under Wine is still `StarCitizen.exe`.** Linux keeps the first 15 characters of a process name,
  and that name is exactly 15.
- **No CI for Linux.** Only the tests in `build.bat` (Windows) gate a release. Windows-only tests are marked
  `@unittest.skipUnless(os.name == "nt", ...)`, so the suite still runs on Linux.
