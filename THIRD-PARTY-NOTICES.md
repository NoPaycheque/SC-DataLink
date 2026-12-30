# Third-party notices

SC DataLink is licensed under the Apache License 2.0 (see `LICENSE` and `NOTICE`). The Windows executable bundles the components below, each under its own license.

| Component | Used for | License |
|---|---|---|
| [Intel PresentMon](https://github.com/GameTechDev/PresentMon) 2.6.1, © Intel Corporation | Measuring FPS (bundled as `vendor/PresentMon.exe`) | MIT. Full text in `vendor/PresentMon-LICENSE.txt` |
| [Python](https://www.python.org) runtime, © Python Software Foundation | Runs the app | PSF License Agreement |
| [psutil](https://github.com/giampaolo/psutil), © Giampaolo Rodola | Game process CPU and RAM | BSD-3-Clause |
| [cryptography](https://github.com/pyca/cryptography), © the cryptography developers | Encryption and signatures (groups, updates) | Apache-2.0 OR BSD-3-Clause |
| [cffi](https://github.com/python-cffi/cffi) and [pycparser](https://github.com/eliben/pycparser) | Used by cryptography | MIT-0; BSD-3-Clause |
| [websocket-client](https://github.com/websocket-client/websocket-client) | Relay connections | Apache-2.0 |
| [python-mss](https://github.com/BoboTiG/python-mss), © Mickaël Schoentgen | Screen capture | MIT |
| [PyWinRT](https://github.com/pywinrt/pywinrt) (`winrt-*` packages) | Windows OCR | MIT |
| [gRPC for Python](https://github.com/grpc/grpc) (`grpcio`), © the gRPC authors | Connecting to Star Citizen's game telemetry | Apache-2.0 |
| [Protocol Buffers](https://github.com/protocolbuffers/protobuf) (`protobuf`), © Google LLC | Reading game telemetry messages | BSD-3-Clause |
| Star Citizen telemetry schema (`app/sctelemetry`), from the [Star Citizen SDK](https://github.com/cig-oss/starcitizen-sdk), © Cloud Imperium Games | The message format of the game's telemetry service | Star Citizen Developer Terms and Licence. Full text in `app/sctelemetry/LICENSE`, CIG's notice in `app/sctelemetry/NOTICE`; what was changed is in `app/sctelemetry/README.md`. "This product includes software developed by Cloud Imperium Games." |
| Warning levels and indicator-to-action pairs, from the Star Citizen SDK's field catalog (`crates/sc-field-catalog/fields.toml`, sc-5.0.4), © Cloud Imperium Games | Colouring vitals and fuel like the game's own tools, and which Ship tab button lights up for which state (`CIG_LEVELS`, `IFCS_ACTION`, `WPN_ACTION` in `app/static/app.js`) | Star Citizen Developer Terms and Licence (`app/sctelemetry/LICENSE`). Changed: only the values were taken, re-written in JavaScript; no SDK code is included |
| [WebLLM](https://github.com/mlc-ai/web-llm) 0.2.89 (`@mlc-ai/web-llm`, unmodified npm build in `app/static/vendor/web-llm.js`), © the MLC LLM contributors; it bundles Apache TVM's web runtime, tokenizers-cpp and XGrammar (Apache-2.0), [loglevel](https://github.com/pimterry/loglevel) © Tim Perry (MIT) and tslib © Microsoft (0BSD) | Runs the Ask tab's optional AI in the browser | Apache-2.0. Full text in `app/static/vendor/web-llm-LICENSE.txt` |
| [Qwen2.5-1.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct), © Alibaba Cloud (Qwen team), compiled for the browser by [MLC](https://huggingface.co/mlc-ai/Qwen2.5-1.5B-Instruct-q4f16_1-MLC) | The Ask tab's model. **Not bundled**: downloaded from Hugging Face only when you click Download | Apache-2.0 |
| [ONNX Runtime Web](https://github.com/microsoft/onnxruntime) 1.30.0, © Microsoft Corporation | Runs the ship voice. Two unmodified scripts in `app/static/vendor/ort`; the `.wasm` file comes with the voice download | MIT. Full text in `app/static/vendor/ort/LICENSE.txt` |
| [audio.cpp](https://github.com/0xShug0/audio.cpp) 0.9.9, © 2026 ShugoAI LLC, with [ggml](https://github.com/ggml-org/ggml) (MIT) | Runs the voice studio's model. **Not bundled**: downloaded only when the player clicks Download | Apache-2.0 |
| [VoxCPM2](https://huggingface.co/openbmb/VoxCPM2), © OpenBMB, as converted for audio.cpp | The voice studio's model. **Not bundled**: part of the studio download | Apache-2.0 |
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), © hexgrad, as converted by [onnx-community](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX) | The ship voice and its 14 voices. **Not bundled**: downloaded only when the player clicks Download | Apache-2.0 |
| [misaki](https://github.com/hexgrad/misaki) word lists, © hexgrad | How English words sound. **Not bundled**: part of the voice download | Apache-2.0 |
| [segno](https://github.com/heuer/segno), © Lars Heuer | The QR code for connecting a phone | BSD-3-Clause |
| [PyInstaller](https://pyinstaller.org) bootloader (compiled from source) | Packs the app into one exe | GPL-2.0-or-later with the PyInstaller bootloader exception, which allows distributing the built program under any license |

**Ideas, not code:** some 0.30.0 features follow what other open-source Star Citizen telemetry projects found or built, written here from scratch (no code copied): the "no reading" values ([SpartanWolf723/sc-telemetry-api](https://github.com/SpartanWolf723/sc-telemetry-api)), redacting captures before sharing ([wpueschel/sc-telemetry-exporter](https://github.com/wpueschel/sc-telemetry-exporter), MIT), the ground warning and spoken callouts ([h2mCoreAi/mobiCockpit](https://github.com/h2mCoreAi/mobiCockpit), MIT, and others), fuel time at the current burn ([NickHolmes-de/quartermaster](https://github.com/NickHolmes-de/quartermaster), MIT) the lowered health maximum ([Sokren/sc-telemetry-deck](https://github.com/Sokren/sc-telemetry-deck)), telling ballistic from energy fire and the side hit by the shield and hull values ([sharxbyte/SC_FFB_FX](https://github.com/sharxbyte/SC_FFB_FX), GPL-3.0: the idea only, no code) and a "how you died" card ([dedmuus/sc-hud-extras](https://github.com/dedmuus/sc-hud-extras)). Thank you.

**Planet, reputation and Nyx I data:** the places, sizes and rotation of planets (`app/data/planets.json`), the rocks of Nyx I (in `mining.json`) and what the guild boards' contracts pay (in `app/data/standing.json`) are from [StarOrg Tools](https://github.com/voidput/starorg-lab), © 2026 voidput (MIT). The frame `/showlocation` uses is from [Citizen Navigator](https://github.com/DayMan84/Citizen-Navigator), © DayMan84 (MIT). Ranks and contracts are from the Star Citizen Wiki. The share of each ore per kind of ground is from [scminer.rocks](https://scminer.rocks). The sunrise method and Stanton's light position follow [VerseTime](https://github.com/dydrmr/VerseTime). The game facts themselves belong to Cloud Imperium.

**comtypes** (MIT License, https://github.com/enthought/comtypes): Windows speech for push-to-talk commands.

**Data:** the mining spawn data (`app/data/mining.json`) and the Shipyard's ship and part data (`app/data/ships.json`), and the starmap positions (`app/data/starmap.json`, from [its published game data](https://github.com/StarCitizenWiki/scunpacked-data)) come from the [Star Citizen Wiki API](https://api.star-citizen.wiki) (please credit api.star-citizen.wiki; non-commercial use). Shop prices in the Shipyard are [UEX Corp](https://uexcorp.space)'s, as relayed by the wiki. Thank you.

**Not bundled:**
- **RivaTuner Statistics Server** (© Unwinder / Guru3D) is installed from Microsoft's winget catalogue only if the user agrees. It is not distributed with SC DataLink.
- **Public Nostr relays** are third-party services the app connects to. No Nostr code is included; the protocol support is SC DataLink's own.

Star Citizen® is a trademark of Cloud Imperium Rights LLC. SC DataLink is an unofficial, third-party fan tool: it is not made by, affiliated with, endorsed or supported by Cloud Imperium Games or Roberts Space Industries. It reads the game's log file, the screen and (when you turn it on) the game's official telemetry service under CIG's Star Citizen Developer Terms, and never modifies or injects into the game. How it stays inside the game's Terms of Service: [docs/terms-of-service.md](docs/terms-of-service.md).
