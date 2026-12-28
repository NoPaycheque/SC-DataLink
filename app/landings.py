# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Landing grades: how gently you put the ship down (docs/career.md). Fed by the telemetry, kept on this PC only.

A landing is: flying (at least MIN_AIR_S, and above MIN_HEIGHT at some point), then landed. The grade is the sink rate
in the last moments before touchdown, in m/s, dropped one step for landing with the gear up or sliding sideways fast.
"""
from __future__ import annotations

from collections import deque

GRADES = ((1.0, "S"), (2.0, "A"), (4.0, "B"), (7.0, "C"))      # sink rate at or under -> grade, else D
MIN_AIR_S, MIN_HEIGHT, TRACE_S = 8.0, 12.0, 90.0
SLIDE_MS = 12.0
APPROACH_M, POINTS = 150.0, 70          # the kept trace starts here (your ghost, school.py), thinned to this many points


def grade(sink: float, slide: float, gear_ok: bool) -> str:
    order = "SABCD"
    i = next((n for n, (lim, _) in enumerate(GRADES) if sink <= lim), 4)
    if slide > SLIDE_MS or not gear_ok:
        i += 1
    return order[min(i, 4)]


class LandingWatcher:
    def __init__(self, on_landing):
        self.on_landing = on_landing
        self.reset()

    def reset(self):
        self.ship, self.trace = None, deque()
        self.air_since, self.top = None, 0.0

    def feed(self, t: float, view: dict):
        sh = view.get("ship")
        if not sh or sh.get("landed") is None:
            self.reset()
            return
        if sh.get("class") != self.ship:
            self.reset()
            self.ship = sh.get("class")
        if not sh["landed"]:
            if self.air_since is None:
                self.air_since, self.top = t, 0.0
                self.trace.clear()
            h = sh.get("ralt")
            self.top = max(self.top, h if h is not None else 1e9)
            self.trace.append((t, h, sh.get("vsi"), sh.get("speed"), sh.get("gear")))
            while self.trace and t - self.trace[0][0] > TRACE_S:
                self.trace.popleft()
            return
        if self.air_since is None:
            return
        flew, self.air_since = t - self.air_since, None
        last = [p for p in self.trace if t - p[0] <= 1.5 and p[2] is not None]
        if flew < MIN_AIR_S or self.top < MIN_HEIGHT or not last:
            return
        sink = round(max(0.0, max(-p[2] for p in last)), 1)
        end = last[-1]
        slide = round(max(0.0, (end[3] or 0) ** 2 - (end[2] or 0) ** 2) ** 0.5, 1)
        gear_ok = end[4] in (None, "deployed", "deploying")
        me = view.get("me") or {}
        pts = list(self.trace)
        high = [i for i, p in enumerate(pts) if p[1] is None or p[1] > APPROACH_M]
        pts = pts[high[-1] if high and pts[high[-1]][1] is not None else high[-1] + 1 if high else 0:]
        step = max(1, len(pts) // POINTS)
        self.on_landing({"t": int(t * 1000), "ship": sh.get("name"), "ship_class": self.ship, "place": (me.get("where") or [None])[-1], "sink": sink,
                         "slide": slide, "gear": gear_ok, "grade": grade(sink, slide, gear_ok),
                         "trace": [[round(p[0] - t, 1), p[1], p[2]] for p in pts[::step]]})
