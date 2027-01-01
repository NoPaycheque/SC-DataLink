# Testing

> **Unofficial third-party app.** DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## Unit tests
```
.venv\Scripts\python.exe -m unittest discover -s tests -q
```
- **Where:** everything is in `tests/test_parsers.py`. `build.bat` runs the tests and stops the build if any fail.
- **Real lines:** parser tests use **real lines copied from the user's logs**. When you add a rule, paste a real line into a test. Templates such as `DESTROYED`, `RELEASE`, `ATTACH` and `MY_BODY` near the bottom of the file help you build scenarios.
- **State tests** use `StateTests.feed(*lines)`, which runs each line through `LineParser` and `AppState.apply`. Then they check `snapshot()` or the returned feed items.
- **Regressions:** when a bug is found in live play, add a test that replays the exact lines from the user's `Game.log`. Tests like this exist for false deaths, kill crediting and double "downed".

## Replaying a real log (no app, no ports)
Feeding a whole log through the parser and state in-process is the safest way to check behaviour on real data:
```python
from app.config import Settings, JsonFile
from app.session_store import SessionStore
from app.state import AppState
from app.servers import ServerHistory
from app.parsers import LineParser
# build AppState with a temp folder, then: for line in lines: for ev in parser.feed(line): state.apply(ev, False)
```
- **Log size:** the user's longest session file is about 213k lines.
- **Logs are read-only:** reading `Game.log` and `LogBackups` is fine, but never write to them.

## Running the app itself
- **From source:** `.venv\Scripts\python.exe run.py --no-browser --log <file>` follows any file.
- **A throwaway copy:** set `LOCALAPPDATA` to a temp folder so it gets its own settings and data. It will take port 3971 if 3970 is in use.

### ⚠ Never start a second copy while the user's app is running
Check `Get-Process DataLink, SCDataLink, VerseLedger` first. If it's running, test with unit tests and replays only, or ask the user. This went wrong once:
- **The FPS counter died.** A test copy's startup ran `end_trace_session()`, which killed the running copy's PresentMon ETW session, so the user's FPS counter stopped mid-game.
- **The user's app was closed.** A window-automation test closed the user's control window.

**Restarting the user's own app is fine, any time, even mid-game.** The owner live-tests every change, so after a build, restart it straight away without asking:
- find its window **by process id**, never by title, because every copy has the same title;
- close it with `WM_CLOSE`, so the window position and settings get saved;
- start the new `dist\DataLink.exe`.

## Testing screen reading (OCR) without the game
Feed screenshots through the same functions the reader uses: crop the reader's region (`wallet.BAR`, `wallet.CENTER`) out of the screenshot with `wallet.region_of` and `wallet.crop`, then call `read_bar` / `read_center` with an `OcrReader`. Loading a PNG needs Pillow, which the app doesn't ship: install it into a scratch folder (`pip install --target <folder> pillow`) rather than the venv. Screenshots show the player's handle and balance, so they stay out of the repo; tests use the OCR text instead.

## Dashboard JS
There are no JS tests. At least run `node --check app/static/app.js` if Node is installed. Watch out for `let`/`const` used before their declaration: `setTheme()` runs at load time, so anything it touches must be declared above it.
