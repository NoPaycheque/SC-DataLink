# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Reads two things off the game's HUD with Windows OCR (screen.OcrReader), while Star Citizen is in front:

  * your TARGET - the handle the game prints under the crosshair ("SOMEPILOT99" / "8.8km") and the ship name from the
    target panel at the top right ("AEGIS IDRIS-P" / "FACTION > UNKNOWN"). The log never says who you targeted.
  * GLOBAL CHAT - every "[GLOBAL] Name: message" line in the chat box. Global chat is per server, so everyone who
    talks there is on your server: a running tally gives a far better player count than the log alone.

Both regions were measured on a real 4K screenshot (docs/screen-reading.md). Each read is a small crop: the target
~8 ms every second, the chat ~55 ms every 3 s - and nothing at all while the game isn't the foreground window.
Only bright pixels are kept before OCR (the HUD text is near-white; terrain and space behind it are not), which
turned "SOMEPILOTgg" into "SOMEPILOT99" and "IGLOBAI-I" into "[GLOBAL]" on the test screenshot.

OCR confuses l/1/I, O/0, g/9 and S/5 in handles, so names are compared by name_key() (those folded together,
spaces dropped): "Pilotl 122" and "Pilot1122" are the same player."""
from __future__ import annotations

import logging
import re
import threading
import time

from .screen import OcrReader, available, find_game_window, game_is_foreground, mss

log = logging.getLogger("scdatalink.hud")

# regions as fractions of the game window: (left, top, right, bottom)
TARGET_BOX = (0.44, 0.53, 0.56, 0.60)      # the label under the crosshair: handle, then distance
PANEL_BOX = (0.80, 0.15, 0.99, 0.26)       # target panel: ship name, FACTION, VELOCITY
CHAT_BOX = (0.0, 0.30, 0.30, 0.75)         # the chat box: middle left (0.04-0.23 x 0.40-0.58 on the test screenshot)
BRIGHT = 225                               # keep pixels at least this bright (0-255) - the HUD text
TARGET_RED = 210                           # the target label, red channel only (200-215 read cleanly; 235+ nothing)

DIST_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(k?m)\s*$", re.I)
HANDLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,30}$")
GLOBAL_RE = re.compile(r"\[?\s*GL[O0]BA[LI1]\s*[\]\)I1l|\-]{0,3}\s*([A-Za-z0-9][A-Za-z0-9_\- ]{1,32}?)\s*:")
_FOLD = str.maketrans({"l": "1", "i": "1", "|": "1", "o": "0", "g": "9", "s": "5", "z": "2", "b": "8"})


def name_key(name: str) -> str:
    """A handle as OCR might misread it, folded so the variants match ("Pilotl 122" == "pilot1122")."""
    return re.sub(r"[\s_-]", "", (name or "").lower()).translate(_FOLD)


def same_player(a: str, b: str) -> bool:
    """Two OCR reads of (probably) the same handle: equal after name_key, or - for names of 5+ characters - at
    least 80% alike. Chat text sits on a moving background, so one name comes out as "Wingrider" and "Wingrkder", or
    "Starhopper" and "Starhoppcr", on consecutive reads (seen live, 2026-12-13). Different names that happen to be
    this close ("Pilot_One" / "Pilot_Two" is 75%) stay apart."""
    ka, kb = name_key(a), name_key(b)
    if ka == kb:
        return True
    if min(len(ka), len(kb)) < 5 or abs(len(ka) - len(kb)) > 2:
        return False
    from difflib import SequenceMatcher
    return SequenceMatcher(None, ka, kb).ratio() >= 0.8


def parse_target(lines: list[str]) -> tuple[str, str] | None:
    """(handle, distance) from the crosshair label: a one-word handle on the line right above a distance."""
    for i, t in enumerate(lines):
        m = DIST_RE.match(t)
        if m and i > 0:
            name = lines[i - 1].strip()
            if HANDLE_RE.match(name) and re.search(r"[A-Za-z]", name) and not DIST_RE.match(name):
                return name, f"{m.group(1).replace(',', '.')} {m.group(2).lower()}"
    return None


def parse_panel(lines: list[str]) -> tuple[str | None, str | None]:
    """(ship, faction) from the target panel: the line above "FACTION ..." is the ship."""
    ship = faction = None
    for i, t in enumerate(lines):
        m = re.match(r"\s*FACTION\W*(\w[\w ]*?)\W*$", t, re.I)
        if m:
            faction = m.group(1).strip().title()
            if i > 0 and re.search(r"[A-Za-z]{3}", lines[i - 1]):
                ship = re.sub(r"\s+", " ", lines[i - 1]).strip().title()
            break
    return ship, faction


def parse_chat(lines: list[str]) -> list[str]:
    """Every handle that spoke on [GLOBAL] in these chat lines (spaces OCR put inside a name removed)."""
    out = []
    for t in lines:
        m = GLOBAL_RE.search(t)
        if m:
            name = m.group(1).replace(" ", "")
            if HANDLE_RE.match(name) and re.search(r"[A-Za-z]", name):
                out.append(name)
    return out


def bright_only(raw: bytes, w: int, h: int, lo: int = BRIGHT, red: bool = False) -> bytes:
    """BGRA -> white text on black: a pixel is kept when its brightest channel is >= lo. red=True looks at the red
    channel only: white (neutral) and red (hostile) target text stays, blue text (friendlies, travel points) goes."""
    mv = memoryview(raw)
    v = (bytes(mv[2::4]) if red else bytes(map(max, mv[0::4], mv[1::4], mv[2::4])))         .translate(bytes(255 if c >= lo else 0 for c in range(256)))
    out = bytearray(len(raw))
    out[0::4] = v
    out[1::4] = v
    out[2::4] = v
    out[3::4] = b"\xff" * (len(raw) // 4)
    return bytes(out)


class HudReader(threading.Thread):
    TARGET_EVERY = 1.0
    CHAT_EVERY = 3.0
    SAME_TARGET_S = 60.0     # the same target again within this is not reported again

    def __init__(self, stop: threading.Event, enabled, in_game, on_target, on_chat):
        super().__init__(name="HudReader", daemon=True)
        self.stop_event, self.enabled, self.in_game = stop, enabled, in_game
        self.on_target, self.on_chat = on_target, on_chat
        ok, why = available()
        self._ok = ok
        self.status = why if not ok else "idle"
        self.reads = 0
        self._last_target: tuple[str, float] = ("", 0.0)

    def _grab(self, sct, win: dict, box, red: bool = False) -> tuple[bytes, int, int]:
        w, h = win["width"], win["height"]
        region = {"left": win["left"] + int(w * box[0]), "top": win["top"] + int(h * box[1]),
                  "width": int(w * (box[2] - box[0])), "height": int(h * (box[3] - box[1]))}
        img = sct.grab(region)
        return bright_only(bytes(img.bgra), img.width, img.height, TARGET_RED if red else BRIGHT, red=red),             img.width, img.height

    def run(self):
        if not self._ok:
            return
        try:
            reader = OcrReader()
        except Exception as e:  # pragma: no cover
            self.status = f"OCR unavailable: {e}"
            return
        if not reader.engine:
            self.status = "no OCR language installed in Windows"
            return
        sct, next_target, next_chat = None, 0.0, 0.0
        while not self.stop_event.wait(0.25):
            if not self.enabled() or not self.in_game() or not game_is_foreground():
                self.status = "idle"
                continue
            now = time.time()
            if now < next_target and now < next_chat:
                continue
            win = find_game_window()
            if not win:
                continue
            self.status = "reading"
            try:
                if sct is None:
                    sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
                if now >= next_target:
                    next_target = now + self.TARGET_EVERY
                    self._read_target(reader, sct, win, now)
                if now >= next_chat:
                    next_chat = now + self.CHAT_EVERY
                    names = parse_chat([t for t, *_ in reader.lines_bgra(*self._grab(sct, win, CHAT_BOX))])
                    self.reads += 1
                    if names:
                        self.on_chat(names)
            except Exception:
                log.exception("HUD read failed")
                sct = None

    def _read_target(self, reader, sct, win, now):
        # red channel only: blue labels (travel points, friendlies) vanish before OCR
        got = parse_target([t for t, *_ in reader.lines_bgra(*self._grab(sct, win, TARGET_BOX, red=True))])
        self.reads += 1
        if not got:
            return
        name, dist = got
        last, when = self._last_target
        if name_key(name) == name_key(last) and now - when < self.SAME_TARGET_S:
            return
        ship, faction = parse_panel([t for t, *_ in reader.lines_bgra(*self._grab(sct, win, PANEL_BOX))])
        if not faction:
            # The crosshair label also names nav markers and places ("OLP" 218 km - an orbital laser platform):
            # only a ship target has a FACTION line in the target panel.
            return
        self._last_target = (name, now)
        log.info("target on screen: %s (%s, %s)", name, ship, dist)
        self.on_target(name, dist, ship, faction)
