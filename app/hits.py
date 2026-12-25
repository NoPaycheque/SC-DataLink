# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""What's hitting you, and from where, read from your own ship's hull and shields (telemetry, Star Citizen 5.0+).
Also the clues for the death card. Display only: nothing here sends anything to the game or anywhere else.

- **Ballistic or energy fire.** Ballistic rounds go through shields, so the hull loses health while the shields are
  still up. Energy fire is soaked up by the shields first, so they drain while the hull holds. With the shields down,
  everything lands on the hull. (The idea is from the SC_FFB_FX force-feedback project; this is our own code.)
  A collision can also hurt the hull through the shields, so the dashboard says "ballistic fire (or a collision)".
- **Which side.** A ship with shield faces (front / back, or front / back / left / right) loses most on the face that
  was hit. A bubble shield can't tell.
- **Death card.** `death_clues()` turns the last seconds before a death into plain lines: ship destroyed after
  ballistic fire from the left, out of oxygen, too cold, crashed... The log's own cause (who killed you, with what) is
  added on the dashboard when the log has it: an on-foot death is only written when you respawn.
"""
from __future__ import annotations

WINDOW_S = 6.0          # look back this far for losses
HOLD_S = 4.0            # keep showing a reading this long after the last loss, so it doesn't flicker
SHIELDS_UP = 10         # % shields counted as up
HULL_LOSS = 1           # % hull lost in the window that counts as a hit
SHIELD_LOSS = 3         # % shields (or one face) lost in the window that counts as a hit
FACE_NAMES = {2: ("front", "back"), 4: ("front", "back", "left", "right")}
TRAIL_S = 30.0          # the death card looks at this many seconds before the death
TRAIL_EVERY_S = 0.5


def _drop(series: list) -> float:
    """How far the latest value sits below the highest one in the window (regeneration after a hit doesn't hide it)."""
    vals = [v for v in series if v is not None]
    return max(vals) - vals[-1] if len(vals) > 1 else 0.0


class HitReader:
    """feed(t, hull, shields, faces) on every frame in a ship -> {"kind", "from", "hull", "shld"} or None.
    kind: "ballistic" (hull hit with shields up), "energy" (shields draining, hull holding), "hull" (shields down)."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._s: list = []
        self._last = None
        self._until = 0.0

    def feed(self, t: float, hull, shields, faces=()) -> dict | None:
        self._s.append((t, hull, shields, tuple(faces or ())))
        while self._s and t - self._s[0][0] > WINDOW_S:
            self._s.pop(0)
        dh = _drop([x[1] for x in self._s])
        ds = _drop([x[2] for x in self._s])
        kind = None
        if dh >= HULL_LOSS:
            kind = "ballistic" if shields is not None and shields >= SHIELDS_UP else "hull"
        elif ds >= SHIELD_LOSS:
            kind = "energy"
        side = None
        n = len(faces or ())
        if kind and n in FACE_NAMES:
            drops = [_drop([x[3][i] if len(x[3]) == n else None for x in self._s]) for i in range(n)]
            best = max(range(n), key=lambda i: drops[i])
            if drops[best] >= SHIELD_LOSS:
                side = FACE_NAMES[n][best]
        if kind:
            self._last = {"kind": kind, "from": side, "hull": round(dh), "shld": round(ds)}
            self._until = t + HOLD_S
        elif t > self._until:
            self._last = None
        return self._last


class Trail:
    """The last TRAIL_S seconds, two points a second, for the death card."""

    def __init__(self):
        self.points: list = []

    def feed(self, t: float, view: dict, hits: dict | None):
        if self.points and t - self.points[-1]["t"] < TRAIL_EVERY_S:
            return
        me, sh = view.get("me") or {}, view.get("ship")
        p = {"t": round(t, 1), "hp": me.get("health"), "o2": me.get("oxygen"), "temp": me.get("temp"),
             "rad": me.get("rad"), "breathable": me.get("breathable"),
             "where": (me.get("where") or [None])[-1]}
        if sh:
            p.update({"ship": sh.get("name"), "hull": sh.get("health"), "shld": sh.get("shields"),
                      "spd": sh.get("speed"), "ralt": sh.get("ralt"), "landed": sh.get("landed"),
                      "hit": (hits or {}).get("kind"), "from": (hits or {}).get("from")})
        self.points.append(p)
        while self.points and t - self.points[0]["t"] > TRAIL_S:
            self.points.pop(0)


FIRE = {"ballistic": "ballistic fire (or a collision) getting through the shields", "energy": "energy fire on the shields",
        "hull": "hits on the hull with the shields down"}


def death_clues(points: list, downed: bool = False) -> list[str]:
    """Plain-language clues from the trail before a death, most telling first. Only what the player's own values show."""
    if not points:
        return []
    out = []
    last = points[-1]
    in_ship = [p for p in points if p.get("ship")]
    if in_ship and (last.get("ship") or last["t"] - in_ship[-1]["t"] < 3):      # aboard, or bailed out just before
        s = in_ship[-1]
        hits = [p for p in in_ship if p.get("hit")]
        hull0 = max((p["hull"] for p in in_ship if p.get("hull") is not None), default=None)
        fast_low = [p for p in in_ship[-6:] if (p.get("spd") or 0) > 60 and p.get("ralt") is not None and p["ralt"] < 30]
        if hits:
            h = hits[-1]
            sides = [p["from"] for p in hits if p.get("from")]          # the side hit most (a face can bottom out first)
            top = max(set(sides), key=sides.count) if sides else None
            side = f" from the {top}" if top else ""
            lost = f" (hull {hull0}% to {s.get('hull')}%)" if hull0 is not None and s.get("hull") is not None else ""
            out.append(f"{s['ship']} went down after {FIRE[h['hit']]}{side}{lost}")
        elif fast_low:
            out.append(f"{s['ship']} hit the ground at about {round(max(p['spd'] for p in fast_low))} m/s")
        elif s.get("hull") is not None and hull0 is not None and hull0 - s["hull"] >= 20:
            out.append(f"{s['ship']} lost hull fast ({hull0}% to {s['hull']}%)")
        else:
            out.append(f"Died aboard {s['ship']}")
    o2 = [p["o2"] for p in points if p.get("o2") is not None]
    if o2 and o2[-1] <= 5 and max(o2) > o2[-1]:
        out.append("Blood oxygen ran out" + (" (the air there isn't breathable)" if last.get("breathable") is False else ""))
    t = last.get("temp")
    if t is not None and t <= 34:
        out.append(f"Body temperature fell to {t} °C (hypothermia)")
    elif t is not None and t >= 40:
        out.append(f"Body temperature rose to {t} °C (overheating)")
    if (last.get("rad") or 0) >= 1.5:
        out.append("Radiation was critical")
    if downed:
        out.append("You'd been downed before this")
    hp = [(p["t"], p["hp"]) for p in points if p.get("hp") is not None]
    if hp and (not last.get("ship") or not out):
        top = max(hp, key=lambda x: x[1])
        if top[1] - hp[-1][1] >= 20:
            out.append(f"Health fell from {top[1]}% to {hp[-1][1]}% in {max(1, round(hp[-1][0] - top[0]))} s")
    if not out:
        out.append("Nothing in your own readings explains it; the log may say more")
    return out
