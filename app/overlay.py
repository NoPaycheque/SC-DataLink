"""Minimal FPS overlay: a small, always-on-top, click-through box on the Star Citizen window.
Plain top-level window (like Discord/Steam popups) - nothing is injected into the game. Works with
borderless/windowed, and with 'fullscreen' when Windows runs it as a flip-model window; for true
exclusive fullscreen the same text can be sent to RTSS (see rtss.py), which draws in-game.

Position: one of the 4 corners, or 'custom' = anywhere on the game window (drag it in Move mode;
stored as a fraction of the game window so it survives resolution / window size changes).
Size: font size in points (settings 'overlay_size').

Shows:   84 FPS          (11.9 ms)
or       144 FPS         base 72 -> 144 (x2.0) AMD AFMF
and      SERVER 18 FPS   from the game's own telemetry, while it sends it (setting 'overlay_server')
"""
from __future__ import annotations

import ctypes
import re
import tkinter as tk

from .alerts import clean_opacity
from .rtss import RtssOsd
from .rtss_setup import is_running as rtss_running
from .screen import find_game_window, game_is_foreground

GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = \
    0x80000, 0x20, 0x80, 0x08000000, 0x8
BG, FG, MUTED, ACCENT, WARN = "#0b0b0b", "#efefef", "#9c9c9c", "#338ced", "#fbb315"
BAD = "#FF4D5E"
BG_REF = 0x0B0B0B         # BG for Windows (blue, green, red)
MARGIN = 14
UPDATE_MS = 500   # FPS text refresh; the window is only touched when the text or position changes
CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right", "custom")
HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def normalize_color(value, default: str = FG) -> str:
    """'#33ff66' / '33FF66' -> '#33FF66'; anything else -> default."""
    m = HEX_RE.match(str(value or "").strip())
    return f"#{m.group(1).upper()}" if m else default


def server_line(view: dict | None) -> tuple[str, str] | None:
    """(text, colour) of the server's frame rate, or None while the game doesn't say. Same levels as the dashboard:
    amber below 20, red below 10."""
    v = view or {}
    fps = (v.get("perf") or {}).get("server_fps")
    if fps is None or (v.get("game") or {}).get("state") != "in_game":
        return None
    return f"SERVER {fps} FPS", BAD if fps < 10 else WARN if fps < 20 else MUTED


def rtss_text(big: str, small: str, color: str, server: tuple[str, str] | None = None) -> str:
    """Just the numbers, coloured with RTSS's <C=RRGGBB>...<C> tag."""
    text = f"<C={normalize_color(color)[1:]}>{big}  {small}<C>"
    return text + (f"\n<C={normalize_color(server[1])[1:]}>{server[0]}<C>" if server else "")


class FpsOverlay:
    """The FPS counter's display side. Ticks on the Tk main loop; draws through RivaTuner when it runs
    (overlay_mode auto/rtss) or as a click-through window over the game. set_enabled() also starts/stops
    the FrameMonitor (PresentMon), so PresentMon only runs while the counter is on."""

    def __init__(self, root: tk.Tk, monitor, settings, view=None):
        self.root = root
        self.monitor = monitor          # FrameMonitor
        self.settings = settings
        self.view = view or (lambda: None)   # the live telemetry view, for the server's FPS
        self.top: tk.Toplevel | None = None
        self.enabled = False
        self.moving = False
        self._visible = False
        self._size = None
        self._drag = None
        self._last_rect = None
        self.rtss = RtssOsd()
        self._rtss_on = False
        self.via = "window"    # where the FPS is drawn right now: "rtss" (in-game) or "window"
        self._shown = None     # (big, small, color, FPS colour, server line) currently drawn - only redraw on change
        self._opacity = (1.0, 1.0)             # (text, box): what the windows have now
        self.back: tk.Toplevel | None = None   # the box behind the text (_apply_back)
        self._box = None       # (x, y, width, height) the box behind was placed for
        self._pos = None       # (x, y) currently placed - only move on change

    # ------------------------------------------------------------------ control
    def set_enabled(self, on: bool):
        self.enabled = on
        if on:
            self.monitor.start()
            self._build()
            self.root.after(250, self._tick)
        else:
            self.set_moving(False)
            self.monitor.stop()
            self._destroy()
            self._rtss_off()

    def set_moving(self, on: bool):
        """Move mode: the box can be dragged (not click-through) and stays visible even when the game
        isn't the active window. Leaving move mode saves the position as 'custom'."""
        if self.top is None:
            self.moving = False
            return
        self.moving = on
        self._pos = self._shown = None  # re-place / redraw after a move
        self._apply_styles(click_through=not on)
        self.frame.configure(highlightthickness=2 if on else 0)
        if on:
            self.small.configure(text="drag me, then press Done", fg=WARN)
            self.top.deiconify()
            self._visible = True

    def _build(self):
        if self.top is not None:
            return
        t = tk.Toplevel(self.root)
        t.withdraw()
        t.title("SC DataLink FPS overlay")  # distinct from the control window's title
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.configure(bg=BG)
        self.frame = tk.Frame(t, bg=BG, padx=10, pady=5, highlightbackground=WARN, highlightcolor=WARN,
                              highlightthickness=0)
        self.frame.pack()
        self.big = tk.Label(self.frame, text="-- FPS", bg=BG, fg=FG, anchor="w")
        self.big.pack(anchor="w")
        self.small = tk.Label(self.frame, text="", bg=BG, fg=MUTED, anchor="w")
        self.small.pack(anchor="w")
        self.server = tk.Label(self.frame, text="", bg=BG, fg=MUTED, anchor="w")     # packed only while there's a number
        for w in (t, self.frame, self.big, self.small, self.server):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
            w.bind("<ButtonRelease-1>", self._drag_end)
        self.top = t
        self._apply_size()
        t.update_idletasks()
        self._apply_styles(click_through=True)

    def _apply_size(self):
        size = int(self.settings.get("overlay_size") or 16)
        if size != self._size:
            self._size = size
            self.big.configure(font=("Consolas", size, "bold"))
            for w in (self.small, self.server):
                w.configure(font=("Consolas", max(7, round(size * 0.56))))

    def _apply_styles(self, click_through: bool):
        try:
            hwnd = int(self.top.wm_frame(), 16)
            u32 = ctypes.windll.user32
            style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE) | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
            style = (style | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE) if click_through else \
                (style & ~WS_EX_TRANSPARENT & ~WS_EX_NOACTIVATE)
            u32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            # Layered (needed for click-through) but fully OPAQUE by default: a see-through window must be
            # re-blended with the game behind it whenever it changes.
            # Both solid: one plain window, the cheapest. Else the box is a window of its own behind the text, and the text's
            # window leaves out its background colour. Not in Move mode: a left-out colour can't be dragged.
            self._opacity = self._want_opacity()
            split = self._opacity != (1.0, 1.0) and click_through
            u32.SetLayeredWindowAttributes(hwnd, BG_REF, round(self._opacity[0] * 255) if split else 255, 0x3 if split else 0x2)
            self._apply_back(split)
        except (ValueError, AttributeError, OSError):
            pass

    def _want_opacity(self) -> tuple[float, float]:
        return clean_opacity(self.settings.get("overlay_opacity")), clean_opacity(self.settings.get("overlay_bg_opacity"), 0.0)

    def _apply_back(self, on: bool):
        """The box behind the text, only while it needs an opacity of its own."""
        if not on or self._opacity[1] <= 0:
            if self.back is not None:
                self.back.destroy()
                self.back = None
            return
        if self.back is None:
            self.back = tk.Toplevel(self.root)
            self.back.withdraw()
            self.back.title("SC DataLink FPS overlay box")
            self.back.overrideredirect(True)
            self.back.configure(bg=BG)
            self.back.update_idletasks()
        hwnd, u32 = int(self.back.wm_frame(), 16), ctypes.windll.user32
        u32.SetWindowLongW(hwnd, GWL_EXSTYLE, u32.GetWindowLongW(hwnd, GWL_EXSTYLE) | WS_EX_LAYERED | WS_EX_TOOLWINDOW
                           | WS_EX_TOPMOST | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE)
        u32.SetLayeredWindowAttributes(hwnd, 0, round(self._opacity[1] * 255), 0x2)
        self._place_back()

    def _place_back(self):
        """Exactly under the text's window, and shown only when that is."""
        if self.back is None:
            return
        if not self._visible or self._pos is None:
            self.back.withdraw()
            return
        x, y = self._pos
        self.back.geometry(f"{self.top.winfo_reqwidth()}x{self.top.winfo_reqheight()}+{x}+{y}")
        if self.back.state() == "withdrawn":
            self.back.deiconify()
        self.back.update_idletasks()
        ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(int(self.back.wm_frame(), 16)), ctypes.c_void_p(int(self.top.wm_frame(), 16)),
                                          0, 0, 0, 0, 0x1 | 0x2 | 0x10)      # right behind it; no move, size or focus

    def _hide(self):
        self.top.withdraw()
        self._visible = False
        self._pos = None
        self._place_back()

    def _destroy(self):
        if self.back is not None:
            self.back.destroy()
            self.back = None
        if self.top is not None:
            self.top.destroy()
        self.top = None
        self._visible = False
        self._size = None

    # ---------------------------------------------------------------- dragging
    def _drag_start(self, e):
        if self.moving:
            self._drag = (e.x_root - self.top.winfo_x(), e.y_root - self.top.winfo_y())

    def _drag_move(self, e):
        if self.moving and self._drag:
            self.top.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")

    def _drag_end(self, _e):
        if not (self.moving and self._drag):
            return
        self._drag = None
        rect = self._last_rect or self._screen_rect()
        fx = (self.top.winfo_x() - rect["left"]) / max(1, rect["width"])
        fy = (self.top.winfo_y() - rect["top"]) / max(1, rect["height"])
        self.settings.update({"overlay_corner": "custom", "overlay_x": round(min(max(fx, 0), 0.98), 4),
                              "overlay_y": round(min(max(fy, 0), 0.98), 4)})

    def _screen_rect(self):
        return {"left": 0, "top": 0, "width": self.root.winfo_screenwidth(), "height": self.root.winfo_screenheight()}

    # ------------------------------------------------------------------- update
    def _tick(self):
        if not self.enabled or self.top is None:
            return
        try:
            self._update()
        finally:
            self.root.after(UPDATE_MS, self._tick)

    def _text(self, s: dict) -> tuple[str, str, str]:
        if s.get("base_fps"):
            if s.get("frame_gen"):
                return (f"{s['shown_fps']:.0f} FPS",
                        f"base {s['base_fps']:.0f} -> {s['shown_fps']:.0f} (x{s['multiplier']}) {s['fg_source'] or ''}".rstrip(),
                        ACCENT)
            return f"{s['base_fps']:.0f} FPS", f"{s['frametime_ms']:.1f} ms", MUTED
        return "-- FPS", s.get("status", "")[:46], MUTED

    def _color(self) -> str:
        return normalize_color(self.settings.get("overlay_color"))

    def _rtss_off(self):
        if self._rtss_on:
            self.rtss.release()
            self._rtss_on = False

    def _update(self):
        s = self.monitor.snapshot()
        big, small, color = self._text(s)
        server = server_line(self.view()) if self.settings.get("overlay_server") else None
        # Where to draw: RTSS draws inside the game's frames (no added latency); a window on top of the game
        # makes Windows composite it (+6-7 ms, less even pacing - measured). 'auto' prefers RTSS when it runs.
        mode = self.settings.get("overlay_mode") or "auto"
        use_rtss = mode == "rtss" or (mode == "auto" and rtss_running())
        self.via = "rtss" if use_rtss else "window"
        if use_rtss:
            if s.get("base_fps"):
                self._rtss_on = self.rtss.update(rtss_text(big, small, self._color(), server))
            if not self.moving and self._visible:   # our window stays hidden: nothing on top of the game
                self._hide()
            if not self.moving:
                return
        else:
            self._rtss_off()

        rect = find_game_window()
        self._last_rect = rect or self._last_rect
        if not self.moving and (not rect or not (self.settings.get("overlay_always") or game_is_foreground())):
            if self._visible:
                self._hide()
            return
        size_changed = self._size != int(self.settings.get("overlay_size") or 16)
        self._apply_size()
        if self._want_opacity() != self._opacity:
            self._apply_styles(click_through=not self.moving)
        if self.moving:
            return  # user is placing it; don't fight the drag
        # Touch the window only when something changed: every redraw/move makes Windows re-arrange the
        # top-most windows over the game.
        want = (big, small, color, self._color() if s.get("base_fps") else MUTED, server)
        if want != self._shown or size_changed:
            self.big.configure(text=big, fg=want[3])
            self.small.configure(text=small, fg=color)
            if server:
                self.server.configure(text=server[0], fg=server[1])
                self.server.pack(anchor="w")
            else:
                self.server.pack_forget()
            self._shown = want
            self.top.update_idletasks()
        w, h = self.top.winfo_reqwidth(), self.top.winfo_reqheight()
        corner = self.settings.get("overlay_corner") or "top-left"
        if corner == "custom":
            x = rect["left"] + int(float(self.settings.get("overlay_x") or 0.02) * rect["width"])
            y = rect["top"] + int(float(self.settings.get("overlay_y") or 0.02) * rect["height"])
            x = min(max(x, rect["left"]), rect["left"] + rect["width"] - w)   # keep it on the game window
            y = min(max(y, rect["top"]), rect["top"] + rect["height"] - h)
        else:
            x = rect["left"] + MARGIN if "left" in corner else rect["left"] + rect["width"] - w - MARGIN
            y = rect["top"] + MARGIN if "top" in corner else rect["top"] + rect["height"] - h - MARGIN
        moved = self._pos is None or (x, y, w, h) != self._box
        if (x, y) != self._pos:
            self.top.geometry(f"+{x}+{y}")
            self._pos = (x, y)
        if not self._visible:
            self.top.deiconify()
            self.top.attributes("-topmost", True)
            self._visible = True
            self._apply_styles(click_through=True)
        elif moved:
            self._place_back()
        self._box = (x, y, w, h)

    def preview_position(self):
        """Used by Move: put the box where it currently belongs (or the game/screen centre)."""
        rect = find_game_window() or self._last_rect or self._screen_rect()
        self._last_rect = rect
        self.top.update_idletasks()
        x = rect["left"] + int(float(self.settings.get("overlay_x") or 0.02) * rect["width"]) \
            if self.settings.get("overlay_corner") == "custom" else rect["left"] + rect["width"] // 2
        y = rect["top"] + int(float(self.settings.get("overlay_y") or 0.02) * rect["height"]) \
            if self.settings.get("overlay_corner") == "custom" else rect["top"] + rect["height"] // 2
        self.top.geometry(f"+{x}+{y}")
