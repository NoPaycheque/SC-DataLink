# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
""""Is it me or the server?": a live verdict from the game's own performance numbers (Star Citizen 5.0+ telemetry).

With **Game Telemetry Debug Info** on in the game, every frame carries `GameFrame.debug`, refreshed about once a
second: the client's FPS and frame time, main-thread, render-thread and GPU time, video memory used and its budget,
ping, packet loss and data rates, and the game server's FPS, longest frame and hitches. PerfDoctor keeps the last
WINDOW_S seconds and says which of three things is holding the game back:

- **the server** - its frame rate is low or it hitches. Rubber-banding, late hits and slow doors are the server,
  and no PC setting fixes them. Changing servers can.
- **the connection** - packet loss, a high or jumpy ping.
- **this PC** - low FPS, and which part limits it: the main (game) thread, the render thread, the GPU, or video
  memory running out (stutter).

The levels are rules of thumb, not CIG's, and are listed in RULES so they're easy to check and tune. Display only:
nothing here sends anything anywhere.
"""
from __future__ import annotations

import statistics
import time
from collections import deque

WINDOW_S = 20.0
MIN_SAMPLES = 5

# (warning, bad). Server FPS and client FPS: lower is worse; the rest: higher is worse.
RULES = {
    "server_fps": (20, 10),          # Star Citizen servers run well above 20, struggle below 10
    "server_max_ms": (150, 400),     # the longest server frame in its last report
    "loss": (0.5, 2.0),              # % packets lost
    "ping": (120, 200),              # ms
    "jitter": (25, 60),              # ms, how much the ping moves around
    "fps": (40, 25),                 # client FPS
    "vram": (0.90, 0.98),            # share of the driver's video memory budget in use
}
LIMIT_SHARE = 0.85                   # a part using this share of the frame time is what limits the FPS


def _avg(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


class PerfDoctor:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.samples: deque = deque()          # (t, perf dict)
        self._last = None

    def feed(self, perf: dict | None):
        """Each telemetry frame's `perf` (telemetry.frame_view). The game refreshes it about once a second, so only a
        changed value is kept."""
        if not perf:
            return
        now = self.clock()
        key = tuple(sorted((k, str(v)) for k, v in perf.items()))
        if key == self._last:
            return
        self._last = key
        self.samples.append((now, perf))
        while self.samples and now - self.samples[0][0] > WINDOW_S:
            self.samples.popleft()

    def report(self) -> dict | None:
        """{verdict, who: "server" | "network" | "pc" | "both" | None, items: [{who, level, title, detail}], avg}.
        None while there are no debug numbers in the window."""
        now = self.clock()
        S = [p for t, p in self.samples if now - t <= WINDOW_S]
        if len(S) < MIN_SAMPLES:
            return None if not S else {"verdict": "Collecting...", "who": None, "items": [], "avg": {}, "n": len(S)}
        g = lambda k: [p.get(k) for p in S]
        pings = [v for v in g("ping") if v is not None]
        vram = [p["vram"][0] / p["vram"][1] for p in S if p.get("vram") and p["vram"][1]]
        a = {"fps": _avg(g("fps")), "frame_ms": _avg(g("frame_ms")), "main_ms": _avg(g("main_ms")),
             "render_ms": _avg(g("render_ms")), "gpu_ms": _avg(g("gpu_ms")), "server_fps": _avg(g("server_fps")),
             "server_max_ms": max([v for v in g("server_max_ms") if v is not None], default=None),
             "hitches": sum(v for v in g("hitches") if v), "loss": _avg(g("loss")), "ping": _avg(pings),
             "jitter": statistics.pstdev(pings) if len(pings) >= 3 else None, "vram": max(vram) if vram else None}
        items = []

        def lvl(k, v, low_is_bad=False):
            if v is None:
                return 0
            w, b = RULES[k]
            return 2 if (v <= b if low_is_bad else v >= b) else 1 if (v <= w if low_is_bad else v >= w) else 0

        def add(who, level, title, detail):
            if level:
                items.append({"who": who, "level": "bad" if level == 2 else "warn", "title": title, "detail": detail})

        # --- the server
        sf = a["server_fps"]
        add("server", lvl("server_fps", sf, True), f"Server at {sf:.0f} FPS" if sf is not None else "",
            "The server is overloaded: rubber-banding, late hits, slow doors and elevators. Not your PC. "
            "Another server (a new session) can be better.")
        if not lvl("server_fps", sf, True):
            add("server", lvl("server_max_ms", a["server_max_ms"]),
                f"Server hitches (frames up to {a['server_max_ms']:.0f} ms)" if a["server_max_ms"] else "",
                "The server keeps up on average but pauses now and then: short freezes and desync.")
        # --- the connection
        add("network", lvl("loss", a["loss"]), f"{a['loss']:.1f}% packet loss" if a["loss"] is not None else "",
            "Data between you and the server is lost: teleporting players and missed hits. Check Wi-Fi (use a "
            "cable), other downloads, or your router.")
        add("network", lvl("ping", a["ping"]), f"Ping {a['ping']:.0f} ms" if a["ping"] is not None else "",
            "A far-away server, or a busy connection. Pick the closest region in the launcher.")
        if not lvl("ping", a["ping"]):
            add("network", lvl("jitter", a["jitter"]), f"Jumpy ping (±{a['jitter']:.0f} ms)" if a["jitter"] else "",
                "The ping moves a lot: something else on your network is using it, or Wi-Fi interference.")
        # --- this PC
        fps, fm = a["fps"], a["frame_ms"]
        pc = lvl("fps", fps, True)
        if a["vram"] is not None and lvl("vram", a["vram"]):
            add("pc", lvl("vram", a["vram"]), f"Video memory {a['vram'] * 100:.0f}% full",
                "When the graphics card runs out of memory the game stutters. Lower texture quality or resolution, "
                "or close other programs that use the GPU (browsers, video).")
        if pc and fm:
            parts = [("main", a["main_ms"], "the game's main thread (CPU)",
                      "Busy places (cities, stations, many players) load the main thread. A faster CPU helps; "
                      "graphics settings barely do."),
                     ("render", a["render_ms"], "the render thread (CPU)",
                      "Lower draw distance and object detail, or turn off ray tracing."),
                     ("gpu", a["gpu_ms"], "the graphics card",
                      "Lower the resolution or use upscaling (DLSS / FSR), and lower shadows and volumetric clouds.")]
            busy = [(n, ms, what, tip) for n, ms, what, tip in parts if ms and ms >= LIMIT_SHARE * fm]
            busy.sort(key=lambda x: -x[1])
            if busy:
                n, ms, what, tip = busy[0]
                add("pc", pc, f"{fps:.0f} FPS, held back by {what}", f"{ms:.1f} ms of each {fm:.1f} ms frame. {tip}")
            else:
                add("pc", pc, f"{fps:.0f} FPS", "No single part is the limit: waiting between them, often "
                    "streaming or loading. Make sure the game is on an SSD.")
        names = {"server": "the server", "network": "your connection", "pc": "your PC"}
        order = ["server", "network", "pc"]
        allw = {i["who"] for i in items}
        whos = {i["who"] for i in items if i["level"] == "bad"} or allw
        side = [w for w in order if w in allw - whos]            # only warnings there: borderline
        if not items:
            verdict, who = "All good: your PC, the connection and the server are keeping up.", None
        elif len(whos) == 1:
            (w,) = whos
            who = w
            verdict = {"server": "It's the server", "network": "It's your connection", "pc": "It's your PC"}[w]
            verdict += ", not you." if w == "server" and not side else "."
            if side:
                lead = " and ".join(names[x] for x in side)
                verdict += f" {lead[0].upper()}{lead[1:]} {'is' if len(side) == 1 else 'are'} borderline too."
        else:
            verdict, who = "It's " + " and ".join(names[w] for w in order if w in whos) + ".", "both"
        items.sort(key=lambda i: (i["level"] != "bad", ["server", "network", "pc"].index(i["who"])))
        return {"verdict": verdict, "who": who, "items": items, "n": len(S),
                "avg": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in a.items()}}
