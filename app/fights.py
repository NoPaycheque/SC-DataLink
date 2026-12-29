# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Fight clips: watch the game's telemetry (5.0+) for a fight and save one OBS clip of it when it's over.

OBS's replay buffer always holds the last `clip_seconds`, and saving writes all of it, so a clip can't change its
length. What a fight clip changes is **when** it's saved: after the fight has been quiet for a while (the player's
slider, separate on foot and in a ship), so a fight that keeps going (more hits, a medgun heal, a revive, your own
gunfire) keeps pushing the save back. A fight longer than the buffer is saved in parts.

- **Starts** a fight: losing at least `fight_foot_dmg` % of your health within WINDOW seconds; in a ship also
  `fight_ship_hull` % hull or `fight_ship_shields` % shields; being downed; your own gunfire if `fight_gunfire`
  is on (experimental: the game sends it for controller rumble, and whether hand-held guns move it is untested).
- **Keeps it going:** any health change (down: hit; up: healed or revived), hull or shield loss, the "taking hits"
  or missile warning, being downed, your gunfire.
- **Ends** it: `fight_quiet_*` seconds of nothing -> one clip. Dying ends it without a clip: the death clip
  (clips.Clips.telemetry_death) already holds the fight. `fight_gap` minutes must pass between fight clips.
- **Marks** a running OBS recording when a fight starts (Clips.mark), so a full session can be cut later.

Saving a clip isn't a game action, and nothing here leaves the PC (CIG's terms: docs/telemetry.md).
"""
from __future__ import annotations

import threading
import time
from collections import deque

WINDOW = 3.0          # s: damage within this long counts as one burst
PREROLL = 10.0        # s: a clip keeps at least this much from before the fight started
GUN_MIN = 0.05        # gunfire (0-1 recoil) above this = shooting
MOVE = 1              # % health / hull / shields change between frames that counts as fight activity


class FightWatcher:
    """feed(sample) once per telemetry frame (TelemetryClient's thread). on_save(reason) saves a clip now,
    on_mark(label) marks a running recording, on_active(bool) says whether a fight is going on."""

    def __init__(self, settings, on_save, on_mark=None, on_active=None, clock=time.time):
        self.settings = settings
        self.on_save = on_save
        self.on_mark = on_mark or (lambda label: None)
        self.on_active = on_active or (lambda active: None)
        self.clock = clock
        self._lock = threading.Lock()
        self.hist: deque = deque()          # (t, health, hull, shields)
        self.prev: tuple | None = None
        self.fight: dict | None = None      # {"start", "last", "kind", "part", "downed"}
        self.last_save = -1e9
        self.gun_seen = {"foot": 0.0, "ship": 0.0}   # highest gunfire seen this run: tells the player if it works
        self.saved = 0

    def _cfg(self, key: str, default: float) -> float:
        try:
            return float(self.settings.get(key))
        except (TypeError, ValueError):
            return default

    def info(self) -> dict:
        f = self.fight
        return {"active": f["kind"] if f else None, "since": f["start"] if f else None, "saved": self.saved,
                "gun_foot": round(self.gun_seen["foot"], 2), "gun_ship": round(self.gun_seen["ship"], 2)}

    def feed(self, s: dict):
        """s: {health, hull, shields, ship (bool), warn (set of lit warnings), gunfire, events (list)}."""
        with self._lock:
            self._feed(s)

    def _end(self):
        if self.fight:
            self.fight = None
            self.on_active(False)

    def _feed(self, s: dict):
        now = self.clock()
        kind = "ship" if s.get("ship") else "foot"
        gun = float(s.get("gunfire") or 0)
        if gun > self.gun_seen[kind]:
            self.gun_seen[kind] = gun
        events = s.get("events") or ()
        if not self.settings.get("fight_clips"):
            self._end()
            self.hist.clear()
            self.prev = None
            return
        if "actor_dead" in events or "actor_respawn" in events:
            self._end()                      # the death clip holds the fight; a respawn starts over
            self.hist.clear()
            self.prev = None
            return
        cur = (s.get("health"), s.get("hull") if s.get("ship") else None, s.get("shields") if s.get("ship") else None)
        if cur[2] is None and self.hist and self.hist[-1][3] is not None:
            self.hist = deque(((*h[:3], None) for h in self.hist))      # shields switched off (NAV): not damage
        self.hist.append((now, *cur))
        while self.hist and now - self.hist[0][0] > WINDOW:
            self.hist.popleft()

        def drop(i):
            vals = [h[i] for h in self.hist if h[i] is not None]
            return (max(vals) - cur[i - 1]) if vals and cur[i - 1] is not None else 0

        downed = "actor_downed" in events
        gunning = bool(self.settings.get("fight_gunfire")) and gun > GUN_MIN
        start = (drop(1) >= self._cfg("fight_foot_dmg", 10) or downed or gunning
                 or (kind == "ship" and (drop(2) >= self._cfg("fight_ship_hull", 5)
                                         or drop(3) >= self._cfg("fight_ship_shields", 30))))
        warn = s.get("warn") or ()
        moved = False
        if self.prev:
            p = self.prev
            moved = ((cur[0] is not None and p[0] is not None and abs(cur[0] - p[0]) >= MOVE)      # hit, healed, revived
                     or (cur[1] is not None and p[1] is not None and p[1] - cur[1] >= MOVE)
                     or (cur[2] is not None and p[2] is not None and p[2] - cur[2] >= MOVE))
        self.prev = cur
        # what keeps a fight going is something happening now (not a burst still inside its 3 s window)
        active = moved or downed or gunning or "hit" in warn or "misl" in warn

        f = self.fight
        if f is None:
            gap = self._cfg("fight_gap", 2) * 60
            if start and now - self.last_save >= gap:
                self.fight = {"start": now, "last": now, "kind": kind, "part": 1, "downed": downed}
                self.on_active(True)
                self.on_mark("Fight in a ship" if kind == "ship" else "Fight on foot")
            return
        if active:
            f["last"] = now
        if kind == "ship":
            f["kind"] = "ship"               # boarded mid-fight: a ship fight from here on
        f["downed"] = f["downed"] or downed
        quiet = self._cfg("fight_quiet_ship" if f["kind"] == "ship" else "fight_quiet_foot", 15)
        buffer_s = max(10.0, self._cfg("clip_seconds", 60))
        if now - f["last"] >= quiet:
            self._save(f)
            self.last_save = now
            self._end()
        elif now - f["start"] >= buffer_s - PREROLL:
            self._save(f)                    # longer than the buffer: this part now, the fight goes on
            f["start"], f["part"] = now, f["part"] + 1

    def _save(self, f: dict):
        reason = ("Ship fight" if f["kind"] == "ship" else "Fight on foot") + (" (downed)" if f["downed"] else "")
        if f["part"] > 1:
            reason += f" part {f['part']}"
        self.saved += 1
        self.on_save(reason)
