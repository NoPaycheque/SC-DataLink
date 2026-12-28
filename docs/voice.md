# Voice commands (app/voice.py)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## For players
Settings > General > **Voice commands**. Press the talk key (Ctrl+Space unless you change it) and say one phrase, like
"landing gear" or "night vision". SC DataLink sends that one action to the game.

It needs three switches: this one, **Ship controls** (Ship tab, Controls), and the game's own *Game Telemetry Actions*.

- **Offline.** Windows' own speech engine listens for the phrases on the list and nothing else. No sound is kept or sent.
- **Only after the key.** The microphone is open for four seconds per press.
- **Not sure means no.** Below 55% confidence nothing is sent.
- **Eject, self-destruct and leaving the seat can't be said,** and can't be added.

## Why it's inside the rules
CIG allows actions "that the player deliberately initiates" and no macros. One press of the key and one phrase is one
action, the same as one click. Telemetry, timers and alerts can't start it: `Hotkey` is the only thing that calls
`VoiceControl.on_press`, and `tests/test_tos_compliance.py` checks that.

## For developers
SAPI 5 through `comtypes`. Its events arrive as window messages, so `listen()` runs a small message loop on its own
thread. `listen(..., wav=...)` takes a sound file, which is how it was tested: five commands recognised at 94-98%,
an ordinary sentence ignored.
