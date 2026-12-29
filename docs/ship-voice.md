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

### The voice studio: a voice of your own
The studio makes voices that sound like people. It's a 3 GB download (**Download the studio**) and needs a graphics card with
Vulkan and about 5 GB free: most gaming cards of the last years. It runs on your PC only.

1. **Describe the voice:** who's speaking and how they sound. *"A gruff middle-aged American man, dry and tired of everything."*
   You get three takes. Play them, change the description, try again, and **Keep this voice**.
2. **Write its words.** *What it says* lists every moment it can speak: warnings, landing, quantum, gear, power. Change the
   words, say *how* they should sound (urgent, sleepy, amused), and add more versions: one is picked each time. Remove them all
   and it stays silent there.
   The voice stays the same person whatever you ask for: "urgent" picks a quicker, slightly higher take, "calm" a slower one.
   Want real shouting? Set *When a line is urgent or quick* to *act it out*. The voice can change a lot then.
3. **Render.** About 6 seconds a line on a fast card: it makes five takes and keeps the one closest to the voice. &#9654; always plays what the boxes say now: a changed
   line is saved and made first. &#8635; makes a line again, a little different. The words matter
   more than *how*: "Pull up, please." is calmer than "PULL UP!"
4. **Fly.** Only finished sound files are played then, so a warning comes at once and nothing works on your graphics card.

Your first voice speaks for all your ships. Pick another one per ship, or give a ship the quick voice.

**Remarks from your history** are rendered too, while you're not playing: after the app starts, after each session and once a
day. A ship with a studio voice only says what's ready.

**Sound booth:** type any words, say how, and hear them. *Use for...* adds the line to a moment.

**Sharing:** *Share it as a file* saves the voice, its words and finished lines as a `.scvoice` file. Someone else puts it in
their studio folder and clicks *Add a voice someone sent me*. They don't need the studio or a graphics card to use it. Your
remarks are never in the file, because they're about you.

**Storage:** a finished voice takes about 5 to 10 MB. The *Storage* card shows what each one uses and which ships use it.
- *Delete lines* removes the finished sounds and keeps the voice and its words, so you can render them again.
- *Delete remarks* removes the lines about your history. *Delete voice* removes everything.
- *Delete unused voices* removes every voice that no ship speaks with, after showing you their names.
- To remove a single line, use its &#10005; under *What it says*.
- Old takes and sound booth lines go when the app starts. A changed line's old sound goes at once, and so does a voice file
  once it's added. Remarks go when their ship changes its voice, the next time remarks are made.
- The studio itself is the big part (3 GB). Remove it when you're done making voices: they keep working.

**Describe voices, don't copy people.** Making a real person's voice without their consent isn't what this is for.

### The quick voice
Smaller (120 MB) and works on any PC, but it sounds more like a machine. Blend two of 14 voices, and set pace, expressiveness,
size and sound. For the most natural result, use one voice (*Blend* at first), expressiveness in the middle and *Clean*. The
voices marked *best* have the most training behind them. Without either download, your browser's own voice reads the lines.
In the sound booth, *Try every voice*, *Try blends* and *Try every sound* let you compare.

**English works best.** Names it doesn't know can come out odd: write them the way they sound.

## For developers
- **The studio** (`app/studio.py`): VoxCPM2 through audio.cpp's command line tool, one process per line, no port. `Engine._run`
  starts it with the desktop's normal token when the app runs as administrator, and refuses to run it otherwise. The graphics
  card is chosen **by name** (`find_card`): Windows can change the order, and the processor's own graphics is many times slower.
- A voice is `<data>/studio/voices/<id>/`: `voice.json`, `ref.wav` (the kept take) and `lines/<hash of words, how, retake>.wav`.
  `memory.json` holds the remarks and never goes into a pack. Imported recordings are read and written again.
- **Deleting while it renders:** `Studio._stale` drops jobs whose voice, words or lines are gone, and `_undo` removes what the last one
  wrote. `clean` runs at every start and may only delete what no voice, word or page points to.
- **Staying in character** (`app/voicefit.py`): asked for two words in a clone, the model often answered in another voice (a 230 Hz voice
  said "Pull up!" at 440 to 536 Hz; a speaker recognition model scored it 0.13 against its own recording, like a stranger). Now a line
  continues the voice's own recording (`ultimate_clone` with the recording's words, `words` in `voice.json`), after the lead-in
  "Listen to me.", which is cut off at its pause. Five takes, the closest in pitch wins, up to three rounds. In 60 test lines of five voices all
  stayed at the voice's pitch. Direction in brackets would be read out loud in this mode; only *act it out* uses it. A lead-in has to
  leave a clean pause: test a new one on many takes first.
- A line that's silent, far too long or too short is made again, up to three times. An engine error stops the queue.
- `static/studio.js`: `stAct` plays an action's line, `ACT_OF` maps the built-in callouts to actions, `stMoments` covers gear, power
  and the start of a jump. A new action goes in `ACTIONS` with words to start with.
- **Why VoxCPM2:** it keeps one voice while following directions, and it's Apache-2.0. The owner preferred it to Ming 3.0 in a blind
  comparison (2026-12-28). Breeze TTS 2 forbids commercial use even of its sound files, which would catch streamers.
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

## Volume
The slider in the top bar (`vol`, `speaker()` in `app.js`) sets the level of every sound the dashboard makes, in this browser only. New sounds must
connect to `speaker(ctx)`, never to `ctx.destination`; the browser's own speech gets `u.volume = Math.min(1, volGain())`.
