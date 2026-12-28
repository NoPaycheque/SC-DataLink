# A ship that remembers you (app/shipmind.py, app/static/shipvoice.js)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Now and then your ship says something about what you two have been through: *"Everus Harbor. You died here 12 days ago. I'm
sure it's fine now."* Each ship has its own voice and character. Off until you switch it on: **Settings > Ship voice**.

## For players
- **When it talks:** when you get in, when you arrive somewhere, after a landing worth mentioning, and after a close call.
  *How often* sets the least time between two remarks: 25, 10 or 3 minutes. The same line doesn't come back for days.
- **When it doesn't:** in a fight, within 25 seconds of being hit, or below 150 m unless you're landed. It needs the game's
  telemetry and an open dashboard.
- **It can't make things up.** No AI writes the lines. Each is a fixed sentence with a number or place from your own logs,
  landings and wallet. It never mentions another player.
- **Four characters:** warm, dry, formal, cheeky. Every ship starts with one that suits its maker, and one plain, untouched
  voice.
- **What do you remember?** shows and says what a ship has on you right now.

### Making a voice
Without the download, your browser's own voice reads the lines, with pace and size. For the rest, click **Download the
voice** (120 MB, once). Then:

| Setting | What it does |
|---|---|
| First and second voice, **Blend** | Mixes two of the 14 voices into a new one |
| **Pace** | How fast it talks |
| **Expressiveness** | How much the melody goes up and down, from flat to lively |
| **Size** | A bigger or smaller speaker, deeper or higher |
| **Sound** | Clean, cockpit speaker, radio, or old computer |

**For the most natural sound,** use one voice (*Blend* at first), expressiveness in the middle and *Clean*. The three voices
marked *best* have the most training behind them. Everything you add on top costs a little naturalness.

*Surprise me* rolls the dice, *As built* goes back to the maker's voice. It's kept per ship when you press **Save**.

**Sound booth:** type any words and hear them. *Try every voice*, *Try blends of my two voices* and *Try every sound* say the
same words one after another and list them, so you can play them again side by side and pick one with **Use this**.

**Warnings too:** with *use this voice for warnings and callouts too*, "Pull up" and the others come in your ship's voice.
They're made ahead of time and kept, so they play at once. Until one is ready, the browser's voice says it.

**How heavy is it?** It runs on one core of your processor and leaves the graphics card alone. A sentence takes a few
seconds to make, longer next to the game, so a remark starts a little after its moment.

**English only.** Names it doesn't know are read from their letters, so some come out odd. Tell us which.

## For developers
- **Memory:** `facts()` collects what there is, `remarks()` returns what's true at this moment, `ShipMind.choose` picks the most
  personal line that hasn't been said lately (`shipmind.json`). `ShipMind.feed` gets every telemetry view and decides on
  the moment. The text goes to the page as the `ship_says` event. A new line belongs in `LINES`, for all four characters.
- **The voice:** `tools/update_voice_model.py` pins every file in `app/data/voice_model.json`; `ai.py::AiPack` downloads and
  checks them (`<data>/voice`). `voice-worker.js` runs Kokoro on ONNX Runtime Web. A voice is 256 numbers per text length,
  so a blend is a weighted average. The smaller `q8f16` model gives broken sound on the processor: don't switch to it.
- **Text to sounds:** `say-words.js`, with misaki's word list and our own spellings of the game's names. The usual package
  (phonemizer) contains eSpeak NG, which is GPL: don't add it.
- **Say a remark in one go.** Made sentence by sentence, it had stops in the wrong places. Defaults leave blend, melody, size and
  effects off: a listener found the processed voices robotic. The full-precision model (326 MB) measured barely cleaner.
- **Expressiveness:** `melody.js` finds the pitch and moves the pitch periods (overlap-add). Scaling the voice's own numbers
  was tried first; it changed who was speaking instead.
- **Settings:** `ship_talk`, `ship_talk_how`, `ship_talk_you`, `ship_voices`, `ship_voice_all`. Routes: `GET` / `POST /api/ship_voice`,
  files under `/ai/<id>/...`. Not on the phone. Tests: `tests/test_ship_voice.py`.
