# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""A small text HUD over the game: hull, height, jump, vitals, timers (docs/fps-and-overlay.md). Off by default.

A plain see-through window on top of Star Citizen that never takes a click or a key, like the FPS counter's window.
Nothing is put inside the game. It shows the player's own telemetry on the player's own screen, and only shows it.
Borderless or windowed mode is needed. A window over the game makes Windows blend it in, which costs a little latency.
"""
from __future__ import annotations

import ctypes
import time
import tkinter as tk

from .screen import find_game_window, game_is_foreground

KEY = "#010203"            # the see-through colour
COLORS = {"": "#E8F3FA", "good": "#2BD67B", "warn": "#FFC23D", "bad": "#FF4D5E", "dim": "#9DB4C5"}
TICK_MS = 400
MARGIN = 18
WARN_NAME = {"misl": "MISSILE", "hit": "TAKING HITS", "shld": "SHIELDS", "pwr": "POWER", "thr": "THRUSTERS", "wpn": "WEAPONS",
             "cool": "COOLING", "qdrv": "QUANTUM DRIVE", "radr": "RADAR WARNING", "prox": "PROXIMITY"}


def _lv(v) -> str:
    return "" if v is None else "good" if v >= 60 else "warn" if v >= 30 else "bad"


def _clock(s: float) -> str:
    s = max(0, int(s))
    return f"{s // 3600}h {s // 60 % 60:02d}m" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def hud_lines(view: dict | None, items: list[str], timers: list[dict] = (), now: float | None = None) -> list[tuple[str, str]]:
    """What to show right now -> [(text, colour name)]. Only lines that say something: no empty rows over the game."""
    now = time.time() if now is None else now
    v = view or {}
    sh, me, out = v.get("ship"), v.get("me") or {}, []
    if "alerts" in items and sh:
        for k in ("misl", "hit"):
            if k in (sh.get("warn") or {}):
                out.append((WARN_NAME[k], "bad"))
        hit = sh.get("hits")
        if hit:
            out.append((f"{hit['kind'].upper()} FIRE" + (f" FROM {hit['from'].upper()}" if hit.get("from") else ""), "bad"))
    if "ship" in items and sh:
        if sh.get("health") is not None:
            out.append((f"HULL {sh['health']}%", _lv(sh["health"])))
        if sh.get("shields_nav"):
            out.append(("SHIELDS OFF (NAV)", "dim"))
        elif sh.get("shields") is not None:
            out.append((f"SHIELDS {sh['shields']}%", _lv(sh["shields"])))
    if "flight" in items and sh:
        parts = [f"{sh['speed']:,} m/s"] if sh.get("speed") is not None else []
        if sh.get("ralt") is not None:
            parts.append(f"{sh['ralt']:,} m up")
        if parts:
            out.append(("  ".join(parts), ""))
        if sh.get("fuel_h") is not None and sh["fuel_h"] <= 30:
            out.append((f"FUEL {sh['fuel_h']}%", _lv(sh["fuel_h"])))
        if sh.get("ralt") is not None and sh["ralt"] < 150 and not sh.get("landed") and sh.get("gear") == "retracted":
            out.append(("GEAR UP", "warn"))
    g = v.get("guide")
    if g and "flight" in items:
        if g["step"] == "jump":
            out.append((f"JUMP TO {g['jump'].upper()}" if g.get("jump") else f"GO TO {g['body_name'].upper()}", ""))
        else:
            t = g.get("turn")
            side = "" if t is None or abs(t) < 4 else f"  {'RIGHT' if t > 0 else 'LEFT'} {abs(t)}"
            out.append((f"{g['name'].upper()}  {g['km']} km  {g['brg']:03d}{side}" if g["step"] == "fly" else f"{g['name'].upper()}: LOOK AROUND", "good" if g["step"] == "there" else ""))
    q = (sh or {}).get("qt") or {}
    if "quantum" in items and q.get("state") == "traveling":
        out.append(("JUMP " + " ".join(x for x in (q.get("dest") or "", _clock(q["eta"]) if q.get("eta") is not None else "") if x), ""))
    if "vitals" in items and me and (not sh or (me.get("health") or 100) < 60):
        for k, label in (("health", "HEALTH"), ("oxygen", "OXYGEN"), ("thirst", "WATER"), ("hunger", "FOOD")):
            if me.get(k) is not None and (k in ("health",) or me[k] < 50):
                out.append((f"{label} {me[k]}%", _lv(me[k])))
    c = v.get("contract")
    if "contract" in items and c:
        out.append(((c.get("objective") or c.get("title") or "")[:60], "dim"))
        if c.get("ends"):
            left = c["ends"] / 1000 - now
            out.append((f"CONTRACT {_clock(left)}", "bad" if left < 300 else "dim"))
    if "timers" in items:
        for t in sorted(timers, key=lambda t: t["ends"])[:3]:
            left = t["ends"] - now
            if left < 1800:
                out.append((f"{t['label'][:30]} {'DONE' if left <= 0 else _clock(left)}", "good" if left <= 0 else "dim"))
    return [(a, b) for a, b in out if a]


class Hud:
    """Ticks on the Tk main loop. The window exists only while the HUD is on."""

    def __init__(self, root: tk.Tk, settings, view, timers):
        self.root, self.settings, self.view, self.timers = root, settings, view, timers
        self.top: tk.Toplevel | None = None
        self.labels: list[tk.Label] = []
        self._shown = self._pos = None
        self._visible = False
        root.after(1500, self._tick)

    def _tick(self):
        try:
            self._update()
        except tk.TclError:
            self.top = None
        finally:
            self.root.after(TICK_MS, self._tick)

    def _hide(self):
        if self._visible and self.top is not None:
            self.top.withdraw()
        self._visible, self._pos = False, None

    def _update(self):
        if not self.settings.get("hud_on"):
            if self.top is not None:
                self.top.destroy()
                self.top, self.labels, self._shown, self._visible = None, [], None, False
            return
        rect = find_game_window()
        lines = hud_lines(self.view(), self.settings.get("hud_items") or [], self.timers()) if rect else []
        if not lines or not game_is_foreground():
            self._hide()
            return
        if self.top is None:
            self._build()
        size = int(self.settings.get("hud_size") or 13)
        corner = self.settings.get("hud_corner") or "top-right"
        if (lines, size, corner) != self._shown:          # touch the window only when something changed
            while len(self.labels) < len(lines):
                self.labels.append(tk.Label(self.top, bg=KEY, font=("Consolas", size, "bold")))
            for i, lab in enumerate(self.labels):
                if i < len(lines):
                    lab.configure(text=lines[i][0], fg=COLORS[lines[i][1]], font=("Consolas", size, "bold"))
                    lab.pack(anchor="e" if "right" in corner else "w")
                else:
                    lab.pack_forget()
            self._shown = (lines, size, corner)
            self.top.update_idletasks()
        w, h = self.top.winfo_reqwidth(), self.top.winfo_reqheight()
        x = rect["left"] + (MARGIN if "left" in corner else rect["width"] - w - MARGIN)
        y = rect["top"] + (MARGIN * 3 if "top" in corner else rect["height"] - h - MARGIN * 3)
        if (x, y) != self._pos:
            self.top.geometry(f"+{x}+{y}")
            self._pos = (x, y)
        if not self._visible:
            self.top.deiconify()
            self.top.attributes("-topmost", True)
            self._click_through()
            self._visible = True

    def _build(self):
        t = tk.Toplevel(self.root)
        t.withdraw()
        t.title("SC DataLink HUD")
        t.overrideredirect(True)
        t.configure(bg=KEY)
        t.attributes("-topmost", True, "-transparentcolor", KEY)
        self.top = t
        t.update_idletasks()
        self._click_through()

    def _click_through(self):
        try:
            hwnd, u32 = int(self.top.wm_frame(), 16), ctypes.windll.user32
            # layered + transparent (clicks go to the game) + no taskbar button + never the active window
            u32.SetWindowLongW(hwnd, -20, u32.GetWindowLongW(hwnd, -20) | 0x80000 | 0x20 | 0x80 | 0x08000000 | 0x8)
        except (ValueError, AttributeError, OSError):
            pass
