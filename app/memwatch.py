# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Memory watch: says so before Windows runs out of memory and the game crashes (docs/pc-advisor.md).

Players measured Star Citizen 5.0 asking for 55 GB and more, growing the longer you play. When memory runs out the game
stutters, then crashes. Restarting it in a safe place gives the memory back. This only watches Windows' own numbers for the
game's process and the PC; it closes and changes nothing.
"""
from __future__ import annotations

import ctypes
import sys
from collections import deque

WINDOW_S = 900.0
AGAIN_S = 1200.0
SETTLE_S = 300.0               # loading a level isn't a leak
COMMIT_FULL, COMMIT_TIGHT = 0.93, 0.85
RAM_FULL = 0.95
SOON_MIN = 20


class _Status(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32), ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64), ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64), ("ullAvailExtendedVirtual", ctypes.c_uint64)]


def system_memory() -> dict | None:
    """{"ram", "ram_free", "commit", "commit_free"} in MB. commit = memory plus page file: what programs can ask for in all."""
    if sys.platform != "win32":
        return None
    s = _Status()
    s.dwLength = ctypes.sizeof(s)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
        return None
    mb = 1024 * 1024
    return {"ram": s.ullTotalPhys // mb, "ram_free": s.ullAvailPhys // mb, "commit": s.ullTotalPageFile // mb, "commit_free": s.ullAvailPageFile // mb}


class MemoryWatch:
    """feed(t, the game's memory in MB, system_memory()) -> a warning to show, or None."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.s: deque = deque()
        self.first = None
        self.said = {}
        self.info: dict | None = None

    def feed(self, t: float, game_mb: float, m: dict | None) -> str | None:
        if not m or not m["commit"]:
            return None
        if self.first is None or (self.s and t - self.s[-1][0] > 120):
            self.reset()
            self.first = t
        if not self.s or t - self.s[-1][0] >= 10:
            self.s.append((t, game_mb))
        while self.s and t - self.s[0][0] > WINDOW_S:
            self.s.popleft()
        used, ram_used = 1 - m["commit_free"] / m["commit"], 1 - m["ram_free"] / m["ram"]
        rate, left = 0.0, None
        span = self.s[-1][0] - self.s[0][0]
        if span >= 600 and t - self.first > SETTLE_S + 600:
            a = sorted(x[1] for x in list(self.s)[:12])
            b = sorted(x[1] for x in list(self.s)[-12:])
            rate = (b[len(b) // 2] - a[len(a) // 2]) / (span / 60)           # MB a minute
            if rate > 20:
                left = m["commit_free"] / rate
        self.info = {"game": round(game_mb), "commit": round(100 * used), "ram": round(100 * ram_used), "grow": round(rate * 60 / 1024, 1) if rate > 20 else 0,
                     "left": round(left) if left is not None and left < 600 else None}
        gb = f"{game_mb / 1024:.0f} GB"
        if used >= COMMIT_FULL:
            return self._say("full", t, f"Memory is almost full. The game uses {gb}. Land somewhere safe and restart it before it crashes.")
        if left is not None and left < SOON_MIN and used >= COMMIT_TIGHT - 0.1:
            return self._say("soon", t, f"Memory runs out in about {max(1, round(left))} minutes at this rate. The game uses {gb}. Plan a restart.")
        if ram_used >= RAM_FULL and used >= COMMIT_TIGHT:
            return self._say("tight", t, f"Memory is getting tight. The game uses {gb}. A restart gives it back.")
        return None

    def _say(self, k: str, t: float, text: str) -> str | None:
        if t - self.said.get(k, -1e12) < AGAIN_S:
            return None
        self.said[k] = t
        return text
