# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Pin the ship voice's files: writes app/data/voice_model.json (exact revisions, sizes and SHA-256), which app/ai.py's
AiPack downloads from and checks against, and copies the runtime's two small scripts to app/static/vendor/ort.

    .venv\\Scripts\\python.exe tools\\update_voice_model.py <folder>     # downloads into <folder>\\<id>\\ and hashes

- Kokoro 82M v1.0 (Apache-2.0), the 8-bit version: the smaller q8f16 one gives broken sound on the processor (tested
  2026-12-27).
- ONNX Runtime Web (MIT), the plain WebAssembly build: it runs on the processor and leaves the graphics card to the game.
- misaki's American English word list (Apache-2.0). The usual way to turn text into sounds (phonemizer / espeak-ng) is
  GPL, so it isn't used: static/voice-worker.js does it with this list.
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.shipmind import VOICES  # noqa: E402

OUT = ROOT / "app" / "data" / "voice_model.json"
VENDOR = ROOT / "app" / "static" / "vendor" / "ort"
MID = "kokoro-82m-v1.0-q8"
MODEL = "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/1939ad2a8e416c0acfeecc08a694d14ef25f2231/"
WORDS = "https://raw.githubusercontent.com/hexgrad/misaki/fba1236595f2d2bf21d414ba6e57d25256afada3/misaki/data/"
ORT = "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.30.0/dist/"
FILES = [("model_quantized.onnx", MODEL + "onnx/model_quantized.onnx"), ("tokenizer.json", MODEL + "tokenizer.json"),
         ("ort-wasm-simd-threaded.wasm", ORT + "ort-wasm-simd-threaded.wasm"), ("us_gold.json", WORDS + "us_gold.json"),
         ("us_silver.json", WORDS + "us_silver.json")] + [(f"{v}.bin", f"{MODEL}voices/{v}.bin") for v in VOICES]


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "SC-DataLink-tools"}), timeout=300) as r:
        return r.read()


def main(folder: str) -> int:
    d = Path(folder) / MID
    d.mkdir(parents=True, exist_ok=True)
    files = []
    for name, url in FILES:
        p = d / name
        if not p.exists():
            p.write_bytes(get(url))
        b = p.read_bytes()
        files.append({"name": name, "url": url, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()})
        print(f"{name}: {len(b)}")
    VENDOR.mkdir(parents=True, exist_ok=True)
    for name in ("ort.wasm.min.mjs", "ort-wasm-simd-threaded.mjs"):
        (VENDOR / name).write_bytes(get(ORT + name))
    OUT.write_text(json.dumps({"models": [{"id": MID, "label": "Kokoro 82M", "lib": "ort-wasm-simd-threaded.wasm", "vram_mb": 0, "context": 0,
                                           "licence": "Apache-2.0 (model, voices, word list), MIT (runtime)",
                                           "source": "hexgrad/Kokoro-82M", "files": files}]}, indent=1), encoding="utf-8")
    print("total MB", round(sum(f["size"] for f in files) / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
