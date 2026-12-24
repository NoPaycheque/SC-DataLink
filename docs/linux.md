# SC DataLink on Linux

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Star Citizen runs on Linux through Wine / Proton (most people use the community's
[LUG Helper](https://github.com/starcitizen-lug/lug-helper) or Lutris). SC DataLink reads the game's `Game.log`
inside that Wine prefix, so the same app works there.

> **Status: new and lightly tested.** It builds, passes every test, and starts on Ubuntu (checked automatically on
> every change), but it hasn't been played with on Linux much yet. Please report what works and what doesn't.
>
> **You build it yourself.** Releases only carry the Windows exe. Run it from the source code (option 1) or build
> the AppImage (option 2); GitHub builds and starts the same thing on every change, so both are known to work.

## What works, and what doesn't (yet)

| Works on Linux | Windows only, for now |
|---|---|
| Reading `Game.log` live, the dashboard, all its tabs | The **FPS counter** (PresentMon / RivaTuner). On Linux, use [MangoHud](https://github.com/flightlessmango/MangoHud) |
| Group sighting sharing (Nostr relays, your group's own relay) | **Screen reading**: the balance off the mobiGlas, claim fees, the server name off the connect screen. (A Tesseract OCR version could come later; on Wayland, screen capture is blocked anyway) |
| Economy (from the log), contracts, servers | **Installing updates itself.** It tells you when a new version is out; `git pull` and start (or build) it again |
| Choosing a browser for the dashboard | |

## Getting it

### Option 1: run it from the source code (easiest)
Needs Python 3.10 or newer with `venv` and `tkinter`:
- Debian / Ubuntu: `sudo apt install git python3-venv python3-tk`
- Fedora: `sudo dnf install git python3-tkinter`
- Arch: `sudo pacman -S git python tk`

```
git clone https://github.com/NoPaycheque/SC-DataLink.git
cd SC-DataLink
./packaging/linux/run_from_source.sh          # sets itself up the first time, then starts
./packaging/linux/run_from_source.sh --menu   # also adds "SC DataLink" to your applications menu
```
To update: `git pull`, then start it again.

### Option 2: build the AppImage yourself
```
./packaging/linux/build_appimage.sh     # -> dist/SCDataLink-x86_64.AppImage
chmod +x dist/SCDataLink-x86_64.AppImage
./dist/SCDataLink-x86_64.AppImage
```
It needs the same packages as option 1, plus `curl`. It runs the tests, builds with PyInstaller, then wraps the
result with [appimagetool](https://github.com/AppImage/appimagetool). If it says FUSE is missing: install `libfuse2`
(Ubuntu/Debian: `sudo apt install libfuse2`), or run it with `APPIMAGE_EXTRACT_AND_RUN=1`. To update: `git pull`,
then build it again.

## Where it looks for the game
It searches these Wine prefixes for `drive_c/Program Files/Roberts Space Industries/StarCitizen/<LIVE|PTU|...>`:
- `$WINEPREFIX`, if set;
- `~/Games/star-citizen` (the LUG Helper's and Lutris's default), and any other folder in `~/Games`;
- `~/.wine`, Lutris prefixes in `~/.local/share/lutris/prefixes`, Steam/Proton prefixes.

Somewhere else? In the dashboard: Settings -> custom paths. Add the prefix (e.g. `/mnt/games/sc-prefix`), its
`drive_c`, or the `StarCitizen` folder itself.

## Where it keeps its data
`~/.local/share/SCDataLink` (or `$XDG_DATA_HOME/SCDataLink`): settings, your group, contacts, the old-log index.
The log of each run is `app.log` there.

## For developers
- `app/osinfo.py`: `IS_WINDOWS` / `IS_LINUX`, the data folder, and `child_env()`. The PyInstaller build sets
  `LD_LIBRARY_PATH` to its bundled libraries, and a browser started with that can crash, so it's put back.
- Windows-only parts are switched off with `IS_WINDOWS`: `NoRtss` in core.py, the FPS panel in control_window.py,
  `screen.available()`, `Updater.frozen`.
- **The process name under Wine is still `StarCitizen.exe`.** Linux keeps 15 characters of a process name, and
  that one is exactly 15.
- **CI:** `.github/workflows/linux.yml` runs on every push and pull request: the tests on Ubuntu, then it builds the
  AppImage with `packaging/linux/build_appimage.sh` (the script players use), starts it on a virtual screen
  (`xvfb-run`) and checks that the dashboard answers. **It publishes nothing**: no release asset, no artifact. A red
  Linux check means the Linux build is broken. Built on Ubuntu 22.04, the oldest supported, so newer distros work too.
- Tests that are Windows only are marked `@unittest.skipUnless(os.name == "nt", ...)`.
