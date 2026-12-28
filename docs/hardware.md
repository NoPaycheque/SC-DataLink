# Home cockpit and smart lights (app/mqtt.py)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## For players
Settings > General > **Home cockpit and smart lights** sends live readings to an MQTT broker, the post office most smart
homes use. Home Assistant, ESPHome displays and Node-RED can read them: dim the lights when your shields drop, or show your
fuel on a small screen.

Topics start with `sc_datalink/`: `ship/hull`, `ship/shields`, `ship/speed`, `ship/altitude`, `ship/fuel`,
`ship/quantum_fuel`, `ship/gear`, `ship/landed`, `ship/lights`, `ship/mode`, `ship/missile`, `ship/under_fire`,
`me/health`, `me/oxygen`, `me/armistice`, `me/on`, and `online`.

**The broker must be on this PC or your home network.** CIG's terms keep telemetry on your device and "connected local
peripherals", so any other address is refused. Your broker must not pass the readings on to the internet or to other players.

**It only sends.** SC DataLink never listens to the broker, so nothing there can control your ship.

Stream Deck, VoiceAttack and other programs on the same PC can use the [local API](local-api.md) instead.
