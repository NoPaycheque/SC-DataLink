# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Beat your ghost, and flight school (docs/flight-school.md). Your ghost is your own best landing in that ship: the page
shows how you compare on the way down (static/school.js). The drills give medals for what you do anyway: there's nothing
to start. Your own telemetry only, kept on this PC, never compared with anyone else."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

ORDER = "SABCD"
GHOST_FROM = 60.0           # m: an approach recorded from lower than this is no use as a ghost
# id: title, what to do, unit, the marks for bronze / silver / gold, and whether lower is better
DRILLS = {
    "feather": ("Feather touch", "Touch down gently, gear out.", "m/s", (2.0, 1.0, 0.5), True),
    "express": ("Express delivery", "From 100 m to the ground, still graded A or better.", "s", (40, 25, 15), True),
    "streak": ("Hat trick", "Three landings in a row at this grade: B, A, then S.", "", (1, 2, 3), False),
    "hover": ("Rock steady", "Hold still between 5 and 80 m up, within 2 m, for this long.", "s", (15, 30, 60), False),
    "ghost": ("Ghostbuster", "Beat your own best landing in a ship this many times.", "times", (1, 5, 20), False),
    "stop": ("On a dime", "End a planned quantum jump this close to the mark.", "Gm", (1.0, 0.4, 0.1), True),
}
MEDALS = ("bronze", "silver", "gold")


def medal(drill: str, value: float) -> int:
    """0 none, 1 bronze, 2 silver, 3 gold."""
    _, _, _, marks, lower = DRILLS[drill]
    return sum(1 for m in marks if (value <= m if lower else value >= m))


def since(trace: list, height: float) -> float | None:
    """Seconds from the last time the approach was above `height` to touchdown."""
    above = [p[0] for p in trace if p[1] is not None and p[1] >= height]
    return round(-above[-1], 1) if above else None


def ghost_of(rows: list[dict], ship: str, place: str | None = None) -> dict | None:
    """The landing to beat: your best in this ship, at this place if there is one."""
    ok = [r for r in rows if r.get("ship") == ship and r.get("trace") and (r["trace"][0][1] or 0) >= GHOST_FROM and r.get("gear", True)]
    if not ok:
        return None
    here = [r for r in ok if place and r.get("place") == place]
    return min(here or ok, key=lambda r: (ORDER.index(r["grade"]), r["sink"], -r["trace"][0][0]))


def compare(rec: dict, ghost: dict) -> dict:
    """How a landing did against the ghost."""
    better = (ORDER.index(rec["grade"]), rec["sink"]) < (ORDER.index(ghost["grade"]), ghost["sink"])
    h = min(rec["trace"][0][1] or 0, ghost["trace"][0][1] or 0, 100.0) if rec.get("trace") else 0
    a, b = since(rec.get("trace") or [], h), since(ghost["trace"], h)
    return {"beat": better, "sink": round(rec["sink"] - ghost["sink"], 1), "secs": round(a - b, 1) if a and b else None, "grade": ghost["grade"]}


class School:
    def __init__(self, path: Path, on_medal):
        self.path, self.on_medal = path, on_medal
        self._lock = threading.Lock()
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            self.best = {k: v for k, v in d.get("best", {}).items() if k in DRILLS and isinstance(v, dict) and isinstance(v.get("value"), (int, float))}
            self.beats = int(d.get("beats") or 0)
        except (OSError, ValueError, AttributeError, TypeError):
            self.best, self.beats = {}, 0
        self._hover = None

    def record(self, drill: str, value: float, ship: str | None, t: float) -> bool:
        """Keeps it if it's your best, and says so when it earns a new medal. True if it was a best."""
        lower = DRILLS[drill][4]
        with self._lock:
            old = self.best.get(drill)
            if old and (value >= old["value"] if lower else value <= old["value"]):
                return False
            m, was = medal(drill, value), medal(drill, old["value"]) if old else 0
            self.best[drill] = {"value": round(value, 2), "ship": ship, "t": int(t * 1000)}
            tmp = self.path.with_suffix(".tmp")
            try:
                tmp.write_text(json.dumps({"best": self.best, "beats": self.beats}), encoding="utf-8")
                os.replace(tmp, self.path)
            except OSError:
                pass
        if m > was:
            self.on_medal({"drill": drill, "title": DRILLS[drill][0], "medal": MEDALS[m - 1], "value": round(value, 2), "unit": DRILLS[drill][2], "ship": ship})
        return True

    def landing(self, rec: dict, before: list[dict], t: float):
        """After every landing. before: the landings up to this one, oldest first."""
        if rec["gear"]:
            self.record("feather", rec["sink"], rec["ship"], t)
        down = since(rec.get("trace") or [], 100.0)
        if down and rec["grade"] in "SA":
            self.record("express", down, rec["ship"], t)
        last = [r["grade"] for r in before[-2:]] + [rec["grade"]]
        if len(last) == 3:
            worst = max(ORDER.index(g) for g in last)
            if worst <= 2:
                self.record("streak", 3 - worst, rec["ship"], t)
        if (rec.get("vs") or {}).get("beat"):
            self.beats += 1
            self.record("ghost", self.beats, rec["ship"], t)

    def feed(self, now: float, view: dict):
        """Hovering, from the live telemetry."""
        sh = view.get("ship")
        h = sh.get("ralt") if sh else None
        still = h is not None and 5 <= h <= 80 and not sh.get("landed") and (sh.get("speed") or 0) < 2
        if not still:
            if self._hover:
                self._hover_end(now)
            return
        if self._hover is None or self._hover["ship"] != sh.get("name"):
            self._hover = {"t": now, "lo": h, "hi": h, "ship": sh.get("name"), "last": now, "told": 0}
        r = self._hover
        lo, hi = min(r["lo"], h), max(r["hi"], h)
        if hi - lo > 2:
            self._hover_end(now)
            return
        r.update(lo=lo, hi=hi, last=now)
        held = now - r["t"]
        if medal("hover", held) > r["told"]:                 # say it while you're still holding
            r["told"] = medal("hover", held)
            self.record("hover", held, r["ship"], now)

    def _hover_end(self, now: float):
        r, self._hover = self._hover, None
        if r["last"] - r["t"] >= 5:
            self.record("hover", r["last"] - r["t"], r["ship"], now)

    def info(self) -> list[dict]:
        out = []
        for k, (title, what, unit, marks, lower) in DRILLS.items():
            b = self.best.get(k)
            m = medal(k, b["value"]) if b else 0
            out.append({"id": k, "title": title, "what": what, "unit": unit, "marks": list(marks), "lower": lower, "medal": MEDALS[m - 1] if m else None,
                        "best": b, "next": marks[m] if m < 3 else None})
        return out
