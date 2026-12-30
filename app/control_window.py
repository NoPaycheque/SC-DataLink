"""Small Tk control window. Closing it shuts the whole program down."""
from __future__ import annotations

import json
import threading
import time
import tkinter as tk
import urllib.request

from datetime import datetime
from tkinter import ttk

from . import APP_NAME, __version__, browsers
from .osinfo import IS_WINDOWS
from tkinter import colorchooser, messagebox

from .config import resource_path
from .hud import Hud
from .overlay import FpsOverlay, clean_opacity, normalize_color

MODE_LABELS = {"auto": "Auto: RivaTuner if running, else window",
               "rtss": "RivaTuner only (in-game)",
               "window": "Window on top of the game"}


def open_url(url: str, browser: str = ""):
    """Open the dashboard in the browser picked in Settings (or the default one), as the normal user - never as
    administrator, even though SC DataLink runs as admin. See browsers.py."""
    browsers.open_url(url, browser)

# SC DataLink palette (branding/ and the dashboard's style.css)
BG, PANEL, FG, MUTED = "#0A0F14", "#111C26", "#E8F3FA", "#8FAEC4"
GOOD, WARN, BAD, ACCENT = "#2BD67B", "#FFC23D", "#FF4D5E", "#26C6FF"
ORANGE, ON_ACCENT, BTN, BTN_HOVER, FIELD = "#FF9E1B", "#06121A", "#1D3344", "#29465C", "#152230"


class ControlWindow:
    """The Tk window (main thread). Shows health, owns the FPS overlay and the RivaTuner prompt, offers updates,
    and remembers its position. refresh() runs every second: it renders Companion.health() and applies requests
    other threads can't do themselves (Tk isn't thread-safe): overlay_request, quit_requested.
    Closing it (quit) calls on_quit, which stops the whole app."""

    def __init__(self, app, on_quit):
        self.app = app
        self.on_quit = on_quit
        self.server_ok = None
        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} {__version__}")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        try:   # window + taskbar icon (the exe itself carries the same icon)
            self.root.iconbitmap(default=str(resource_path("app", "static", "favicon.ico")))
        except tk.TclError:
            pass

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("A.TButton", background=ACCENT, foreground=ON_ACCENT, borderwidth=0,
                        font=("Segoe UI Semibold", 11), padding=(14, 8))
        style.map("A.TButton", background=[("active", "#7CE2FF")])
        style.configure("B.TButton", background=BTN, foreground=FG, borderwidth=0,
                        font=("Segoe UI", 10), padding=(10, 6))
        style.map("B.TButton", background=[("active", BTN_HOVER)], foreground=[("disabled", MUTED)])

        wrap = tk.Frame(self.root, bg=BG, padx=16, pady=14)
        wrap.pack(fill="both", expand=True)
        head = tk.Frame(wrap, bg=BG)
        head.pack(anchor="w")
        try:
            self._logo = tk.PhotoImage(file=str(resource_path("app", "static", "icon-32.png")))
            tk.Label(head, image=self._logo, bg=BG).pack(side="left", padx=(0, 8))
        except tk.TclError:
            pass
        tk.Label(head, text="SC", bg=BG, fg=ACCENT, font=("Segoe UI Black", 15)).pack(side="left")
        tk.Label(head, text="DATALINK", bg=BG, fg=FG, font=("Segoe UI Black", 15)).pack(side="left", padx=(4, 0))
        tk.Frame(wrap, bg=ORANGE, height=2, width=60).pack(anchor="w", pady=(2, 0))   # the banner's accent line
        tk.Label(wrap, text="Closing this window stops everything.", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w", pady=(0, 10))

        # --- current server, big and first: used when server-hopping for resources
        srv = tk.Frame(wrap, bg=PANEL, padx=12, pady=10)
        srv.pack(fill="x", pady=(0, 10))
        tk.Label(srv, text="CURRENT SERVER", bg=PANEL, fg=MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        self.srv_name = tk.Label(srv, text="not connected", bg=PANEL, fg=FG, font=("Segoe UI Semibold", 18))
        self.srv_name.pack(anchor="w")
        self.srv_region = tk.Label(srv, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 10))
        self.srv_region.pack(anchor="w")
        # Players on this server the game showed you this visit (party, friends, crew, fights you were in).
        # The log has no population count, so this is a floor, not the server's real player count.
        self.srv_players = tk.Label(srv, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 10))
        self.srv_players.pack(anchor="w")
        self.srv_meta = tk.Label(srv, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9), justify="left")
        self.srv_meta.pack(anchor="w")
        # shown only while the current server has no saved name
        self.name_row = tk.Frame(srv, bg=PANEL, pady=6)
        tk.Label(self.name_row, text="Server name from the main menu:", bg=PANEL, fg=WARN,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w")
        row = tk.Frame(self.name_row, bg=PANEL)
        row.pack(fill="x", pady=(2, 0))
        self.name_entry = tk.Entry(row, bg=FIELD, fg=FG, insertbackground=FG, relief="flat",
                                   font=("Segoe UI", 10), width=26)
        self.name_entry.pack(side="left", ipady=4, fill="x", expand=True)
        self.name_entry.bind("<Return>", lambda e: self._save_name())
        ttk.Button(row, text="Save", style="B.TButton", command=self._save_name).pack(side="left", padx=(6, 0))
        self._name_shard = None
        self._cur_shard = None

        panel = tk.Frame(wrap, bg=PANEL, padx=12, pady=10)
        panel.pack(fill="x")
        self.rows = {}
        self._shown = {}
        for key, label in [("server", "Dashboard server"), ("game", "Star Citizen"),
                           ("player", "Player"), ("stats", "Game.log read"), ("clients", "Browser tabs")]:
            r = tk.Frame(panel, bg=PANEL)
            r.pack(fill="x", pady=2)
            dot = tk.Label(r, text="●", bg=PANEL, fg=MUTED, font=("Segoe UI", 10))
            dot.pack(side="left")
            tk.Label(r, text=label, bg=PANEL, fg=MUTED, width=15, anchor="w",
                     font=("Segoe UI", 9)).pack(side="left", padx=(4, 0))
            val = tk.Label(r, text="-", bg=PANEL, fg=FG, anchor="w", font=("Segoe UI", 9), wraplength=300,
                           justify="left")
            if key == "server":   # open the dashboard right from its address
                ttk.Button(r, text="Open", style="B.TButton", width=6,
                           command=self.open_dashboard).pack(side="right")
            val.pack(side="left", fill="x")
            self.rows[key] = (dot, val)

        # --- group (shared sightings): create / join / copy the code
        grp = tk.Frame(wrap, bg=PANEL, padx=12, pady=8)
        grp.pack(fill="x", pady=(10, 0))
        tk.Label(grp, text="Group", bg=PANEL, fg=FG, font=("Segoe UI Semibold", 10)).pack(side="left")
        self.grp_status = tk.Label(grp, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9))
        self.grp_status.pack(side="left", padx=(8, 0))
        self.grp_btns = tk.Frame(grp, bg=PANEL)
        self.grp_btns.pack(side="right")
        self._grp_mode = None

        # --- FPS overlay toggle (PresentMon + RivaTuner / a window on top)
        self.overlay = None
        if IS_WINDOWS:
            # --- FPS overlay toggle
            ov = tk.Frame(wrap, bg=PANEL, padx=12, pady=8)
            ov.pack(fill="x", pady=(10, 0))
            top_row = tk.Frame(ov, bg=PANEL)
            top_row.pack(fill="x")
            # Click the title to show/hide the options (keeps the window small); remembered between launches.
            self.ov_title = tk.Label(top_row, text="", bg=PANEL, fg=FG, font=("Segoe UI Semibold", 10), cursor="hand2")
            self.ov_title.pack(side="left")
            self.ov_title.bind("<Button-1>", lambda e: self.toggle_overlay_details())
            self.ov_btn = ttk.Button(top_row, text="Turn ON", style="B.TButton", command=self.toggle_overlay)
            self.ov_btn.pack(side="right")
            self.ov_status = tk.Label(ov, text="off", bg=PANEL, fg=MUTED, font=("Segoe UI", 9), anchor="w",
                                      justify="left", wraplength=330)
            self.ov_status.pack(anchor="w", pady=(4, 0))

            self.ov_details = tk.Frame(ov, bg=PANEL)   # everything below is collapsible
            opts = tk.Frame(self.ov_details, bg=PANEL)
            opts.pack(fill="x", pady=(6, 0))
            tk.Label(opts, text="Position", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w")
            self.ov_pos = tk.StringVar(value=self.app.settings.get("overlay_corner") or "top-left")
            pos = ttk.Combobox(opts, textvariable=self.ov_pos, state="readonly", width=13,
                               values=["top-left", "top-right", "bottom-left", "bottom-right", "custom"])
            pos.grid(row=0, column=1, sticky="w", padx=(6, 6))
            pos.bind("<<ComboboxSelected>>", lambda e: self.app.settings.update({"overlay_corner": self.ov_pos.get()}))
            self.move_btn = ttk.Button(opts, text="Move…", style="B.TButton", command=self.toggle_move)
            self.move_btn.grid(row=0, column=2, sticky="e")
            tk.Label(opts, text="Size", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).grid(row=1, column=0, sticky="w", pady=(6, 0))
            self.ov_size = tk.Scale(opts, from_=9, to=40, orient="horizontal", showvalue=True, length=180,
                                    bg=PANEL, fg=FG, troughcolor=BTN, highlightthickness=0, bd=0)
            self.ov_size.set(int(self.app.settings.get("overlay_size") or 16))
            # attach the save callback only after the initial value is set (setting it must not write the file)
            self.ov_size.configure(command=lambda v: self.app.settings.update({"overlay_size": int(float(v))}))
            self.ov_size.grid(row=1, column=1, columnspan=2, sticky="w", padx=(6, 0))
            tk.Label(opts, text="Draw with", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).grid(row=2, column=0, sticky="w", pady=(6, 0))
            self.ov_mode = tk.StringVar(value=MODE_LABELS.get(self.app.settings.get("overlay_mode") or "auto"))
            mode = ttk.Combobox(opts, textvariable=self.ov_mode, state="readonly", width=30, values=list(MODE_LABELS.values()))
            mode.grid(row=2, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=(6, 0))
            mode.bind("<<ComboboxSelected>>", lambda e: self.app.settings.update(
                {"overlay_mode": {v: k for k, v in MODE_LABELS.items()}[self.ov_mode.get()]}))
            tk.Label(opts, text="Colour", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).grid(row=3, column=0, sticky="w", pady=(6, 0))
            self.color_swatch = tk.Label(opts, text="  84 FPS  ", bg=BG, font=("Consolas", 9, "bold"),
                                         fg=normalize_color(self.app.settings.get("overlay_color")))
            self.color_swatch.grid(row=3, column=1, sticky="w", padx=(6, 0), pady=(6, 0))
            ttk.Button(opts, text="Pick…", style="B.TButton", command=self.pick_color).grid(row=3, column=2, sticky="e",
                                                                                         pady=(6, 0))

            self.ov_opacity = {}         # setting -> (its slider, the lowest it goes)
            for row, (label, key, lo) in enumerate((("Text opacity", "overlay_opacity", 0.2), ("Box opacity", "overlay_bg_opacity", 0.0)), 6):
                tk.Label(opts, text=label, bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).grid(row=row, column=0, sticky="w", pady=(6, 0))
                sl = tk.Scale(opts, from_=int(lo * 100), to=100, resolution=5, orient="horizontal", showvalue=True, length=180,
                              bg=PANEL, fg=FG, troughcolor=BTN, highlightthickness=0, bd=0)
                sl.set(round(clean_opacity(self.app.settings.get(key), lo) * 100))
                sl.configure(command=lambda v, k=key: self.app.settings.update({k: int(float(v)) / 100}))
                sl.grid(row=row, column=1, columnspan=2, sticky="w", padx=(6, 0))
                self.ov_opacity[key] = (sl, lo)
            self.ov_server = tk.BooleanVar(value=bool(self.app.settings.get("overlay_server")))
            tk.Checkbutton(opts, text="Show the server's FPS", variable=self.ov_server, bg=PANEL, fg=FG, selectcolor=BTN,
                           activebackground=PANEL, activeforeground=FG, highlightthickness=0, bd=0, font=("Segoe UI", 9),
                           command=lambda: self.app.settings.update({"overlay_server": self.ov_server.get()})
                           ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(6, 0))
            self.ov_always = tk.BooleanVar(value=bool(self.app.settings.get("overlay_always")))
            tk.Checkbutton(opts, text="Keep showing when I alt-tab", variable=self.ov_always, bg=PANEL, fg=FG, selectcolor=BTN,
                           activebackground=PANEL, activeforeground=FG, highlightthickness=0, bd=0, font=("Segoe UI", 9),
                           command=lambda: self.app.settings.update({"overlay_always": self.ov_always.get()})
                           ).grid(row=5, column=0, columnspan=3, sticky="w")

            # RivaTuner: draws inside the game's frames, so nothing sits on top of the game (no added latency)
            rt = tk.Frame(self.ov_details, bg=PANEL)
            rt.pack(fill="x", pady=(6, 0))
            self.rtss_status = tk.Label(rt, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w",
                                        justify="left", wraplength=250)
            self.rtss_status.pack(side="left")
            self.rtss_btn = ttk.Button(rt, text="Install RivaTuner", style="B.TButton", command=self.rtss_action)
            self._show_overlay_details(bool(self.app.settings.get("overlay_panel_open")))

            self.overlay = FpsOverlay(self.root, self.app.fps, self.app.settings, self.app._live_view)
            self.hud = Hud(self.root, self.app.settings, self.app._live_view, self.app.industry.timers)
            if self.app.settings.get("fps_overlay"):
                self.root.after(800, lambda: self._apply_overlay(True))
            self.root.after(2500, self._first_launch_rtss_prompt)

        # --- updates
        up = tk.Frame(wrap, bg=PANEL, padx=12, pady=8)
        up.pack(fill="x", pady=(10, 0))
        tk.Label(up, text="Updates", bg=PANEL, fg=FG, font=("Segoe UI Semibold", 10)).pack(side="left")
        self.up_status = tk.Label(up, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9))
        self.up_status.pack(side="left", padx=(8, 0))
        self.up_btn = ttk.Button(up, text="Update now", style="A.TButton", command=self.install_update)

        btns = tk.Frame(wrap, bg=BG, pady=12)
        btns.pack(fill="x")
        # Save a clip without finding the dashboard tab (OBS replay buffer, clips.py). Greyed out with the reason
        # while clips are off or OBS isn't recording.
        self.clip_btn = ttk.Button(btns, text="Save clip", style="A.TButton", command=self.save_clip)
        self.clip_btn.pack(fill="x", pady=(0, 6))
        self._clip_shown = None
        self._clip_msg_until = 0.0
        row2 = tk.Frame(btns, bg=BG, pady=6)
        row2.pack(fill="x")
        ttk.Button(row2, text="Session logs", style="B.TButton",
                   command=lambda: self.app.open_folder("session")).pack(side="left", expand=True, fill="x")
        ttk.Button(row2, text="Quit", style="B.TButton", command=self.quit).pack(side="left", expand=True,
                                                                                fill="x", padx=(6, 0))
        self.root.after(300, self.refresh)
        self.root.after(500, self._health_loop)

    def _set(self, key, text, color=MUTED):
        if self._shown.get(key) == (text, color):
            return   # unchanged: don't make Tk redraw the label every second
        self._shown[key] = (text, color)
        dot, val = self.rows[key]
        dot.configure(fg=color)
        val.configure(text=text)

    def save_clip(self):
        r = self.app.clip_save()
        self._clip_msg_until = time.time() + 2.5
        self._show_clip("Saving clip..." if r.get("ok") else "Couldn't save - " + (r.get("error") or "?")[:40], False)

    def _show_clip(self, text: str, enabled: bool):
        if self._clip_shown == (text, enabled):
            return
        self._clip_shown = (text, enabled)
        # bright only when it can save; dark (and readable) while it's greyed out with the reason
        self.clip_btn.configure(text=text, style="A.TButton" if enabled else "B.TButton")
        self.clip_btn.state(["!disabled"] if enabled else ["disabled"])

    def _refresh_clip(self):
        if time.time() < self._clip_msg_until:
            return
        c = self.app.clips
        if not self.app.settings.get("clips_on"):
            self._show_clip("Save clip  -  clips are off (turn on in the Clips tab)", False)
        elif not c.buffer_on:
            self._show_clip("Save clip  -  " + ("start OBS (Clips tab)" if not c.connected else "OBS replay buffer starting"),
                            False)
        else:
            hk = (self.app.settings.get("clip_hotkey") or "").upper()
            self._show_clip(f"●  Save clip" + (f"   ({hk})" if hk else ""), True)

    def open_dashboard(self):
        n = self.app.broadcaster.tabs
        if n and not messagebox.askyesno(
                "SC DataLink", f"The dashboard is already open in {n} browser tab{'s' if n > 1 else ''}.\n\n"
                                "Open another tab anyway?", parent=self.root):
            return
        open_url(self.app.server.url, self.app.settings.get("browser") or "")

    # ------------------------------------------------------------------ group
    def _render_group(self, p: dict):
        code = self.app.settings.get("group_code") or ""
        stopped = str(p.get("connection") or "").startswith("stopped")
        mode = "stopped" if code and stopped else "in" if code else "out"
        if mode != self._grp_mode:          # rebuild the buttons only when the situation changes
            self._grp_mode = mode
            for w in self.grp_btns.winfo_children():
                w.destroy()
            buttons = ([("Retry", self.retry_group), ("Join…", self.join_group)] if mode == "stopped"
                       else [("Copy invite", self.copy_group_code), ("Manage…", self.open_group_tab)] if code
                       else [("Create group", self.create_group), ("Join…", self.join_group)])
            for i, (text, cmd) in enumerate(buttons):
                ttk.Button(self.grp_btns, text=text, style="B.TButton", command=cmd).pack(side="left",
                                                                                          padx=(6 if i else 0, 0))
        if not code:
            text, color = "not in a group - nothing is shared", MUTED
        elif p.get("state") == "on":
            ok = p.get("connection") == "connected"
            text = f"{p.get('connection')} · {p.get('online', 0)} online" if ok else p.get("connection", "")
            color = GOOD if ok else BAD if stopped else WARN
        else:
            text, color = p.get("state", ""), WARN
        if self.grp_status.cget("text") != text:
            self.grp_status.configure(text=text, fg=color)

    def create_group(self):
        r = self.app.group_action("create")
        if r.get("ok"):
            self._copy(r["invite"])
            messagebox.showinfo("SC DataLink", f"Your group code:\n\n{r['code']}\n\nAn invite with it is copied - paste it "
                                "to your friends (Discord etc.). They click 'Join…' and enter the code; the relay address "
                                "stays empty.", parent=self.root)

    def join_group(self):
        """Small dialog: Group code + Relay address (empty unless the group runs its own relay server)."""
        d = tk.Toplevel(self.root, bg=BG, padx=16, pady=14)
        d.title("Join a group")
        d.resizable(False, False)
        d.transient(self.root)
        fields = {}
        for i, (key, label, hint) in enumerate([("code", "Group code", "DL-XXXX-XXXX-XXXX-XXXX-XXXX"),
                                                ("relay", "Relay address", "leave empty - only for a self-hosted relay")]):
            tk.Label(d, text=label, bg=BG, fg=FG, font=("Segoe UI", 9)).grid(row=i * 2, column=0, sticky="w")
            e = tk.Entry(d, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 10), width=36)
            e.grid(row=i * 2, column=1, sticky="we", padx=(8, 0), pady=(0, 2), ipady=4)
            tk.Label(d, text=hint, bg=BG, fg=MUTED, font=("Segoe UI", 8)).grid(row=i * 2 + 1, column=1, sticky="w",
                                                                              padx=(8, 0), pady=(0, 6))
            fields[key] = e
        err = tk.Label(d, text="", bg=BG, fg=BAD, font=("Segoe UI", 9), wraplength=360, justify="left")
        err.grid(row=4, column=0, columnspan=2, sticky="w")

        def join(_=None):
            r = self.app.group_action("join", fields["code"].get(), fields["relay"].get())
            if r.get("ok"):
                d.destroy()
            else:
                err.configure(text=r.get("error", "Couldn't join."))

        btns = tk.Frame(d, bg=BG)
        btns.grid(row=5, column=0, columnspan=2, sticky="e", pady=(8, 0))
        ttk.Button(btns, text="Cancel", style="B.TButton", command=d.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Join", style="A.TButton", command=join).pack(side="right")
        d.bind("<Return>", join)
        d.bind("<Escape>", lambda e: d.destroy())
        fields["code"].focus_set()
        d.grab_set()

    def retry_group(self):
        self.app.group_action("retry")
        self.grp_status.configure(text="reconnecting…", fg=WARN)

    def copy_group_code(self):
        self._copy(self.app.group_invite())
        self.grp_status.configure(text="invite copied - send it to your friends", fg=GOOD)

    def _copy(self, text: str):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    def open_group_tab(self):
        open_url(self.app.server.url + "#group", self.app.settings.get("browser") or "")


    def install_update(self):
        self.up_btn.state(["disabled"])
        threading.Thread(target=self.app.update_install, name="UpdateInstall", daemon=True).start()

    def _render_update(self, u: dict):
        av = u.get("available")
        if av and u.get("can_install") and not u.get("busy"):
            self.up_status.configure(text=f"v{av['version']} available", fg=GOOD)
            if not self.up_btn.winfo_ismapped():
                self.up_btn.pack(side="right")
                self.up_btn.state(["!disabled"])
        else:
            self.up_status.configure(text=u.get("status", ""), fg=WARN if u.get("busy") else MUTED)
            if self.up_btn.winfo_ismapped() and not u.get("busy"):
                self.up_btn.pack_forget()
        if self.app.quit_requested and not getattr(self, "_quitting", False):  # new version started - close this one
            self._quitting = True
            self.root.after(200, self.quit)

    def toggle_overlay(self):
        self._apply_overlay(not self.overlay.enabled)

    def _apply_overlay(self, on: bool):
        self.overlay.set_enabled(on)
        self.app.settings.update({"fps_overlay": on})
        self.app.state.dirty = True   # the dashboard's FPS-counter switch follows
        self.ov_btn.configure(text="Turn OFF" if on else "Turn ON")
        if not on:
            self.move_btn.configure(text="Move…")

    def toggle_move(self):
        if not self.overlay.enabled:
            self._apply_overlay(True)
        if self.overlay.moving:
            self.overlay.set_moving(False)      # position already saved on drop
            self.ov_pos.set(self.app.settings.get("overlay_corner"))
            self.move_btn.configure(text="Move…")
        else:
            self.overlay.preview_position()
            self.overlay.set_moving(True)
            self.move_btn.configure(text="Done")

    def _show_overlay_details(self, open_: bool):
        if open_:
            self.ov_details.pack(fill="x")
        else:
            self.ov_details.pack_forget()
        self.ov_title.configure(text=("▾ " if open_ else "▸ ") + "FPS overlay")

    def toggle_overlay_details(self):
        open_ = not self.ov_details.winfo_ismapped()
        self._show_overlay_details(open_)
        self.app.settings.update({"overlay_panel_open": open_})

    def pick_color(self):
        cur = normalize_color(self.app.settings.get("overlay_color"))
        rgb, hexcol = colorchooser.askcolor(color=cur, title="FPS counter colour", parent=self.root)
        if hexcol:
            hexcol = normalize_color(hexcol)
            self.app.settings.update({"overlay_color": hexcol})
            self.color_swatch.configure(fg=hexcol)

    # ------------------------------------------------------------ RivaTuner
    def _first_launch_rtss_prompt(self):
        """Ask once (per PC) whether to install RivaTuner - it installs third-party software, so not silently."""
        rm = self.app.rtss
        if self.app.settings.get("rtss_prompted") or rm.installed():
            return
        self.app.settings.update({"rtss_prompted": True})
        if messagebox.askyesno(
                "SC DataLink - in-game FPS",
                "Show the FPS counter inside the game with RivaTuner Statistics Server?\n\n"
                "A window drawn on top of Star Citizen makes Windows add about 6-7 ms of delay and less even "
                "frame pacing. RivaTuner draws inside the game's own frames instead, so it doesn't.\n\n"
                "RivaTuner is free (by Unwinder / Guru3D). It is installed from Microsoft's Windows Package "
                "Manager (winget) and by installing it you accept its license.\n\nInstall it now?",
                parent=self.root):
            rm.install()

    def rtss_action(self):
        rm = self.app.rtss
        if not rm.installed():
            rm.install()
        elif rm.available_version:
            rm.update()
        else:
            rm.ensure_running()

    def _render_rtss(self):
        rm = self.app.rtss
        i = rm.info()
        if i["busy"]:
            text, color, btn = i["status"], WARN, None
        elif not i["installed"]:
            text, color, btn = (i["status"] or "RivaTuner not installed - FPS is drawn as a window on top of the game "
                                "(can add ~6 ms delay)"), WARN, "Install RivaTuner"
        elif i["update"]:
            text, color, btn = f"RivaTuner {i['version']} - update {i['update']} available", WARN, "Update RivaTuner"
        elif not i["running"]:
            text, color, btn = "RivaTuner installed but not running", WARN, "Start RivaTuner"
        else:
            via = getattr(self.overlay, "via", "window") if self.overlay.enabled else None
            text = "RivaTuner running" + (" - FPS drawn in-game (no added delay)" if via == "rtss" else "")
            color, btn = GOOD, None
        self.rtss_status.configure(text=text, fg=color)
        if btn:
            self.rtss_btn.configure(text=btn)
            self.rtss_btn.state(["disabled"] if i["busy"] else ["!disabled"])
            if not self.rtss_btn.winfo_ismapped():
                self.rtss_btn.pack(side="right")
        elif self.rtss_btn.winfo_ismapped():
            self.rtss_btn.pack_forget()

    def _render_overlay_status(self, f: dict):
        self._render_rtss()
        col = normalize_color(self.app.settings.get("overlay_color"))
        if self.color_swatch.cget("fg").upper() != col:      # changed from the dashboard
            self.color_swatch.configure(fg=col)
        if self.ov_pos.get() != (self.app.settings.get("overlay_corner") or "top-left"):
            self.ov_pos.set(self.app.settings.get("overlay_corner") or "top-left")  # changed from the dashboard
        for key, (sl, lo) in self.ov_opacity.items():
            op = round(clean_opacity(self.app.settings.get(key), lo) * 100)
            if sl.get() != op:
                sl.set(op)
        for var, key in ((self.ov_server, "overlay_server"), (self.ov_always, "overlay_always")):
            if var.get() != bool(self.app.settings.get(key)):
                var.set(bool(self.app.settings.get(key)))
        # one compact line - the details are in the collapsible part
        ri = self.app.rtss.info()
        attention = None
        if not ri["busy"] and not ri["installed"]:
            attention = "RivaTuner not installed"
        elif ri["update"] and not ri["busy"]:
            attention = f"RivaTuner {ri['update']} available"
        elif ri["busy"]:
            attention = ri["status"]
        hint = f"  ·  {attention} (click ▸)" if attention and not self.ov_details.winfo_ismapped() else ""
        if not self.overlay.enabled:
            self.ov_status.configure(text="off" + hint, fg=MUTED if not attention else WARN)
        elif f.get("base_fps"):
            where = "RivaTuner" if getattr(self.overlay, "via", "window") == "rtss" else "window"
            if f.get("frame_gen"):
                txt = (f"{f['shown_fps']:.0f} FPS (base {f['base_fps']:.0f}, {f.get('fg_source') or 'frame gen'} "
                       f"x{f['multiplier']})  ·  {where}")
            else:
                txt = f"{f['base_fps']:.0f} FPS  ·  {f['frametime_ms']:.1f} ms  ·  {where}"
            self.ov_status.configure(text=txt + hint, fg=GOOD if not attention else WARN)
        else:
            st = f.get("status", "")
            bad = "admin" in st or "denied" in st or "missing" in st or "stopped" in st
            self.ov_status.configure(text=st + hint, fg=BAD if bad else WARN)

    def _health_loop(self):
        """Real health check: ask the server over HTTP from a worker thread."""
        def probe():
            try:
                with urllib.request.urlopen(self.app.server.url + "api/health", timeout=2) as r:
                    self.server_ok = json.loads(r.read()).get("ok", False)
            except Exception:
                self.server_ok = False
        threading.Thread(target=probe, daemon=True).start()
        self.root.after(3000, self._health_loop)

    def refresh(self):
        req, self.app.overlay_request = self.app.overlay_request, None
        if req is not None and self.overlay is not None and req != self.overlay.enabled:
            try:
                self._apply_overlay(req)   # switched from the dashboard's Performance tab
            except Exception:
                pass
        try:
            self._refresh_clip()
        except Exception:
            pass
        try:
            h = self.app.health()
            if self.server_ok is None:
                self._set("server", f"starting... {h['url']}", WARN)
            elif self.server_ok:
                self._set("server", f"OK  {h['url']}", GOOD)
            else:
                self._set("server", f"NOT RESPONDING  {h['url']}", BAD)
            g = h["game"] or {}
            if h["game_running"]:
                extra = f"  CPU {g.get('cpu', '?')}%  RAM {g.get('ram_mb', 0) / 1024:.1f} GB" if g else ""
                self._set("game", "running" + extra, GOOD)
            else:
                self._set("game", "not running", MUTED)
            self._set("player", h["player"] or "-", ACCENT if h["player"] else MUTED)
            self._render_server(h.get("server"))
            if self.overlay is not None:
                self._render_overlay_status(h.get("fps") or {})
            self._render_update(h.get("update") or {})
            p = h.get("party") or {}
            self._render_group(p)
            # all lines of the current Game.log (replayed on start, then followed live) / the ones that meant something
            self._set("stats", f"{h['lines']:,} lines  ·  {h['events']:,} useful", ACCENT)
            self._set("clients", str(h["clients"]), GOOD if h["clients"] else MUTED)
        except Exception as e:  # keep the window alive no matter what
            self._set("server", f"error: {e}", BAD)
        self.root.after(1000, self.refresh)

    @staticmethod
    def _clock(ts):
        try:
            return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
        except (AttributeError, ValueError):
            return "?"

    def _save_name(self):
        name = self.name_entry.get().strip()
        if name and self._cur_shard:
            self.app.set_server_name(self._cur_shard, name)
            self.name_entry.delete(0, "end")

    def _render_server(self, s):
        self._cur_shard = s["shard"] if s else None
        if not s:
            self.srv_name.configure(text="not connected", fg=MUTED)
            self.srv_region.configure(text="join a server in-game and it shows up here")
            self.srv_players.configure(text="")
            self.srv_meta.configure(text="")
            self.name_row.pack_forget()
            return
        if s.get("name"):
            self.srv_name.configure(text=s["name"], fg=FG)
            self.srv_region.configure(text=f"{s['short']}  ·  {s['region']}  ·  {s['shard']}")
            self.name_row.pack_forget()
        else:
            self.srv_name.configure(text=f"{s['short']}  (name unknown)", fg=WARN)
            self.srv_region.configure(text=f"{s['region']}  ·  {s['shard']}")
            if not self.name_row.winfo_ismapped():
                self.name_row.pack(anchor="w", fill="x")
            if self._name_shard != s["shard"]:  # new unnamed server: clear the box (and prefill a suggestion)
                self._name_shard = s["shard"]
                self.name_entry.delete(0, "end")
                if s.get("suggest"):
                    self.name_entry.insert(0, s["suggest"]["name"])
        n = (s.get("strangers") or 0) + (s.get("friends") or 0)
        self.srv_players.configure(text=f"{n} player{'s' if n != 1 else ''} seen on this server"
                                        + (f"  ({s['friends']} friendly)" if s.get("friends") else ""))
        errs = f"  ·  {s['errors']} server error(s)" if s["errors"] else ""
        errs += f"  ·  {s['crashes']} game crash(es)" if s.get("crashes") else ""
        self.srv_meta.configure(text=f"joined {self._clock(s['since'])}{errs}"
                                     f"\n{s['scan']}")

    def quit(self):
        try:
            self._save_position()
            self.root.destroy()
        finally:
            self.on_quit()

    # --------------------------------------------------- remember where the window was
    def _save_position(self):
        """Remember the window's spot so it reopens there (after an update, too - the new version only starts
        once this one has closed)."""
        try:
            if self.root.state() == "normal":
                self.app.settings.update({"window_pos": [self.root.winfo_x(), self.root.winfo_y()]})
        except Exception:
            pass

    def _restore_position(self):
        pos = self.app.settings.get("window_pos")
        if not (isinstance(pos, list) and len(pos) == 2 and all(isinstance(v, int) for v in pos)):
            return
        x, y = pos
        try:  # only if that spot is still on a connected monitor (e.g. not after unplugging one)
            import ctypes
            from ctypes import wintypes
            pt = wintypes.POINT(x + 40, y + 20)
            if not ctypes.windll.user32.MonitorFromPoint(pt, 0):   # MONITOR_DEFAULTTONULL
                return
        except Exception:
            pass
        self.root.geometry(f"+{x}+{y}")

    def run(self):
        self._restore_position()
        self.root.mainloop()
