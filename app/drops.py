# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Dead drops (docs/quantum.md): a spot in empty space, a clue and a note, packed into a code you give to someone. Several
in a row make a trail: each note holds the code of the next.

- **You type and pick everything in it.** Nothing is filled in from the game, so a code can't carry where you are.
- **The app sends it to nobody.** You copy the code and paste it where you like.
- **With a word,** a drop is encrypted (scrypt, ChaCha20-Poly1305): without the word the code says nothing but its clue.
  Without one, anyone who has the code can read all of it; the page keeps the note closed until you say you're there.
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import os
import re
import zlib

PREFIX = "SCDROP1:"
MAX_STEPS = 10
MAX_CODE = 60_000
SYSTEM_RE = re.compile(r"[A-Za-z]{2,20}")


def _text(v, n: int) -> str:
    return re.sub(r"[ \t]+", " ", re.sub(r"[\x00-\x08\x0b-\x1f]", "", str(v or ""))).strip()[:n]


def _word(w) -> str:
    return re.sub(r"[^a-z0-9]", "", str(w or "").lower())


def _pack(d: dict) -> str:
    return PREFIX + base64.urlsafe_b64encode(zlib.compress(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode(), 9)).decode().rstrip("=")


def _unpack(code: str) -> dict:
    code = re.sub(r"\s+", "", str(code or ""))
    i = code.find(PREFIX)
    if i < 0:
        raise ValueError(f"That isn't a drop code: they start with {PREFIX}")
    m = re.match(r"[A-Za-z0-9_-]+", code[i + len(PREFIX):])
    if not m or len(m[0]) > MAX_CODE:
        raise ValueError("That code is damaged.")
    try:
        z = zlib.decompressobj()
        raw = z.decompress(base64.urlsafe_b64decode(m[0] + "=" * (-len(m[0]) % 4)), 200_000)      # never more than this, whatever it claims
        if not z.eof:
            raise ValueError("cut short")
        d = json.loads(raw.decode("utf-8"))
    except (ValueError, zlib.error, binascii.Error) as e:
        raise ValueError("That code is damaged. Copy the whole of it.") from e
    if not isinstance(d, dict):
        raise ValueError("That code is damaged.")
    return d


def _key(word: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=2 ** 14, r=8, p=1).derive(word.encode())


def _cipher(key: bytes):
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    return ChaCha20Poly1305(key)


def _step(s: dict) -> dict:
    if not isinstance(s, dict) or not SYSTEM_RE.fullmatch(str(s.get("system") or "")):
        raise ValueError("Each drop needs a spot on the map.")
    try:
        xyz = [round(float(s.get(k) or 0), 4) for k in "xyz"]
    except (TypeError, ValueError) as e:
        raise ValueError("Each drop needs a spot on the map.") from e
    if not all(math.isfinite(v) and abs(v) < 500 for v in xyz):
        raise ValueError("Each drop needs a spot on the map.")
    return {"t": _text(s.get("title"), 60) or "Dead drop", "s": s["system"], "p": xyz, "n": _text(s.get("note"), 600)}


def make(steps: list) -> str:
    """The code of the first drop. steps: [{title, clue, note, word, system, x, y, z}] in the order to be found."""
    if not isinstance(steps, list) or not steps:
        raise ValueError("Pick a spot first.")
    if len(steps) > MAX_STEPS:
        raise ValueError(f"A trail can have {MAX_STEPS} drops at most.")
    code = None
    for i, s in reversed(list(enumerate(steps))):
        inner = {**_step(s), "i": [i + 1, len(steps)]}
        if code:
            inner["next"] = code
        outer = {"c": _text(s.get("clue"), 400)}
        word = _word(s.get("word"))
        if word:
            salt, nonce = os.urandom(12), os.urandom(12)
            blob = _cipher(_key(word, salt)).encrypt(nonce, zlib.compress(json.dumps(inner, ensure_ascii=False).encode(), 9), b"scdrop1")
            outer["x"] = [base64.b64encode(b).decode() for b in (salt, nonce, blob)]
        else:
            outer["d"] = inner
        code = _pack(outer)
    if len(code) > MAX_CODE:
        raise ValueError("That trail is too long. Shorten the notes.")
    return code


def read(code: str, word: str = "", there: bool = False) -> dict:
    """What the finder sees. The note and the next code only once they say they're there."""
    d = _unpack(code)
    out = {"clue": _text(d.get("c"), 400)}
    if "x" in d:
        out["locked"] = True
        w = _word(word)
        if not w:
            return out
        try:
            salt, nonce, blob = (base64.b64decode(b) for b in d["x"])
            z = zlib.decompressobj()
            inner = json.loads(z.decompress(_cipher(_key(w, salt)).decrypt(nonce, blob, b"scdrop1"), 200_000))
        except Exception as e:  # noqa: BLE001 - a wrong word and a damaged code look the same
            raise ValueError("That's not the word.") from e
        out["locked"] = False
    else:
        inner = d.get("d")
    if not isinstance(inner, dict) or not isinstance(inner.get("p"), list) or len(inner["p"]) != 3:
        raise ValueError("That code is damaged.")
    s = _step({"system": inner.get("s"), "title": inner.get("t"), "note": inner.get("n"), **dict(zip("xyz", inner["p"]))})
    i = inner.get("i") if isinstance(inner.get("i"), list) and len(inner["i"]) == 2 and all(isinstance(v, int) and 0 < v <= MAX_STEPS for v in inner["i"]) else [1, 1]
    out.update(title=s["t"], system=s["s"], x=s["p"][0], y=s["p"][1], z=s["p"][2], step=i[0], steps=i[1])
    if there:
        out["note"] = s["n"]
        nxt = inner.get("next")
        if isinstance(nxt, str) and nxt.startswith(PREFIX):
            out["next"] = nxt
    return out
