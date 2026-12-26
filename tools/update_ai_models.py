# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Pin the optional AI pack's model files: writes app/data/ai_models.json (exact revisions, sizes and SHA-256 of
every file), which app/ai.py downloads from and checks against. Run it when changing models or the WebLLM version.

    .venv\\Scripts\\python.exe tools\\update_ai_models.py <folder>     # downloads into <folder>\\<model-id>\\ and hashes

<folder> can be your data folder's ai\\ (then the pack is installed on this PC too) or any scratch folder.
The model library (.wasm) must match the WebLLM build in app/static/vendor/web-llm.js (its `modelVersion`).
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "app" / "data" / "ai_models.json"

WEBLLM_VERSION = "0.2.89"
LIB_VERSION = "v0_2_87/base"                                    # modelVersion in that WebLLM build
LIB_COMMIT = "b8abdcc3cf23f1ad9ad72c865377d246961ffdc4"         # mlc-ai/binary-mlc-llm-libs
# Only Apache-2.0 models (no extra terms to pass on). The first one is the default.
# Tested 2026-12-26 on the same questions: SmolLM2 360M and Qwen2.5 0.5B ignored the notes and made things up (tabs,
# keys, places); Qwen2.5 1.5B answered from them. So only the 1.5B is offered.
MODELS = [
    {"id": "Qwen2.5-1.5B-Instruct-q4f16_1-MLC", "label": "Qwen2.5 1.5B",
     "rev": "9bd564b064631febf14deadcac492efb761d60c3", "lib": "Qwen2-1.5B-Instruct-q4f16_1_cs1k-webgpu.wasm",
     "vram_mb": 1630, "context": 4096, "licence": "Apache-2.0", "source": "Qwen/Qwen2.5-1.5B-Instruct"},
]
# The files WebLLM reads (tokenizer.json, not vocab/merges; tensor-cache.json, not the older ndarray-cache.json).
WANT = ("mlc-chat-config.json", "tokenizer.json", "tensor-cache.json")
UA = {"User-Agent": "SC-DataLink-tools"}


def _get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


def _fetch(url: str, dest: Path) -> tuple[int, str]:
    h, n = hashlib.sha256(), 0
    if dest.is_file():                                   # already here: just hash it
        data = dest.read_bytes()
        return len(data), hashlib.sha256(data).hexdigest()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            h.update(chunk)
            n += len(chunk)
            f.write(chunk)
    tmp.replace(dest)
    return n, h.hexdigest()


def main(folder: str) -> None:
    base = Path(folder)
    out = {"webllm": WEBLLM_VERSION, "lib_version": LIB_VERSION, "models": []}
    for m in MODELS:
        tree = json.loads(_get(f"https://huggingface.co/api/models/mlc-ai/{m['id']}/tree/{m['rev']}"))
        names = [e["path"] for e in tree if e["path"] in WANT or (e["path"].startswith("params_shard_")
                                                                  and e["path"].endswith(".bin"))]
        files = []
        for name in sorted(names, key=lambda s: (not s.endswith(".json"), s)):
            url = f"https://huggingface.co/mlc-ai/{m['id']}/resolve/{m['rev']}/{name}"
            size, sha = _fetch(url, base / m["id"] / name)
            files.append({"name": name, "url": url, "size": size, "sha256": sha})
            print(f"{m['id']}/{name}  {size:>10}  {sha[:12]}")
        lib_url = (f"https://raw.githubusercontent.com/mlc-ai/binary-mlc-llm-libs/{LIB_COMMIT}/web-llm-models/"
                   f"{LIB_VERSION}/{m['lib']}")
        size, sha = _fetch(lib_url, base / m["id"] / m["lib"])
        files.append({"name": m["lib"], "url": lib_url, "size": size, "sha256": sha})
        print(f"{m['id']}/{m['lib']}  {size:>10}  {sha[:12]}")
        rec = {k: m[k] for k in ("id", "label", "lib", "vram_mb", "context", "licence", "source")}
        rec["files"] = files
        out["models"].append(rec)
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
