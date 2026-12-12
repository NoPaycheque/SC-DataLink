"""LineParser: turns raw Game.log lines into event dicts.

Handles three shapes of data:
* single-line tagged events (rules.LINE_RULES),
* multi-line HUD notifications (reassembled, then notifications.NOTIF_RULES),
* the multi-line "Level Profile Statistics" block (per-level performance summary),
plus the system-info header lines.
"""
from __future__ import annotations

import re

from .common import TS_PREFIX_RE, parse_ts
from .notifications import parse_notification
from .rules import CARRIAGE_INFO_RE, LINE_RULES, NICK_RE, SYSINFO_RES

TRANSIT_KIND = {"elev": "elevator", "tram": "tram", "train": "train"}
TRANSIT_PLACE = {"a18": "Area18", "orison": "Orison", "levski": "Levski", "grimhex": "GrimHex", "lorville": "Lorville",
                 "nb": "New Babbage"}

NOTIF_START = '<SHUDEvent_OnNotification> Added notification "'
NOTIF_END_RE = re.compile(r'"\s*\[(\d+)\] to queue\..*?MissionId: \[([^\]]*)\]')
NOTIF_END_SIMPLE_RE = re.compile(r'"\s*\[(\d+)\] to queue')
FPS_RE = re.compile(r"CPU \((WholeFrame|MainThread)\)\s*:\s*([\d.]+) FPS \(([\d.]+) ms\)\|\s*([\d.]+)%")
MEM_RE = re.compile(r"Memory \(WorkingSet\)\s*:\s*Min:\s*([\d.]+) MB Max\s*([\d.]+)")
FRAMES_RE = re.compile(r"Frames\s*:\s*(\d+)")
NULL_MISSION = "00000000-0000-0000-0000-000000000000"


class LineParser:
    """Stateful line -> events parser (one per log file; reset() on a new file). feed(line) returns a list of
    event dicts, usually 0 or 1; multi-line notifications/profile blocks are returned when they complete.
    Order of checks: open notification / profile block, notification start, LINE_RULES (first match wins),
    then system-info header lines and the nickname."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._notif: list[str] | None = None
        self._notif_ts: str | None = None
        self._notif_lines = 0
        self._profile: dict | None = None
        self._profile_lines = 0
        self._sysinfo_done: set[str] = set()
        self._nick_done = False
        self._carriage: dict | None = None   # an elevator entry waiting for the next line, which names the car
        self.lines_seen = 0

    # ------------------------------------------------------------------ api
    def flush(self) -> list[dict]:
        """End of a file: hand over an event still waiting for its next line (an elevator entry)."""
        ev, self._carriage = self._carriage, None
        return [ev] if ev else []

    def feed_end(self, line: str | None) -> list[dict]:
        """feed(line), or flush() for None - for loops over a whole file: chain(file, [None])."""
        return self.flush() if line is None else self.feed(line.rstrip("\n"))

    def feed(self, line: str) -> list[dict]:
        self.lines_seen += 1
        out: list[dict] = []
        if self._carriage is not None:
            ev, self._carriage = self._carriage, None
            m = CARRIAGE_INFO_RE.search(line) if "SCTransportCarriage" in line else None
            if m:
                code, kind, car, manager = m.groups()
                place = TRANSIT_PLACE.get(code, code.title())
                if "Hangar" in manager:
                    place += " spaceport hangars"
                ev.update(kind=TRANSIT_KIND.get(kind, "transit car"), place=place, car=car)
                out.append(ev)
                return out
            out.append(ev)

        if self._notif is not None:
            done = self._continue_notification(line, out)
            if done is not None:
                return out
        if self._profile is not None:
            if self._continue_profile(line, out):
                return out

        ts = parse_ts(line)

        if NOTIF_START in line:
            text = line.split(NOTIF_START, 1)[1]
            self._notif, self._notif_ts, self._notif_lines = [text], ts, 0
            self._try_finish_notification(out)
            return out

        if "=== Level Profile Statistics===" in line or "=== Level Profile Statistics ===" in line:
            self._profile, self._profile_lines = {"ts": ts}, 0
            return out

        for needle, rx, fn in LINE_RULES:
            if needle in line:
                m = rx.search(line)
                if m:
                    ev = fn(m)
                    if ev:
                        ev["ts"] = ts
                        if ev["type"] == "carriage":
                            self._carriage = ev      # emitted with the next line, which names the car
                        else:
                            out.append(ev)
                    return out

        if len(self._sysinfo_done) < len(SYSINFO_RES) and self.lines_seen < 3000:
            for key, rx in SYSINFO_RES:
                if key in self._sysinfo_done:
                    continue
                m = rx.search(line)
                if m:
                    self._sysinfo_done.add(key)
                    out.append({"type": "system_info", "cat": "perf", "ts": ts,
                                "key": key, "value": m.group(1).strip()})
                    break
        if "nickname=" in line and not self._nick_done:
            m = NICK_RE.search(line)
            if m:
                self._nick_done = True
                out.append({"type": "nickname", "cat": "session", "ts": ts, "name": m.group(1), "geid": m.group(2)})
        return out

    # -------------------------------------------------------- notifications
    def _continue_notification(self, line: str, out: list) -> bool | None:
        rest = TS_PREFIX_RE.sub("", line, count=1)
        self._notif_lines += 1
        if rest.startswith("[") or rest.startswith("<") or self._notif_lines > 8:
            # A normal tagged line arrived: the notification never closed. Drop it.
            self._notif = None
            return None
        self._notif.append(rest)
        self._try_finish_notification(out)
        return True

    def _try_finish_notification(self, out: list):
        joined = "\n".join(self._notif)
        m = NOTIF_END_SIMPLE_RE.search(joined)
        if not m:
            return
        text = joined[:m.start()].rstrip(" :\n")
        mm = NOTIF_END_RE.search(joined)
        mission_id = mm.group(2) if mm and mm.group(2) and mm.group(2) != NULL_MISSION else None
        ts = self._notif_ts
        self._notif = None
        ev = parse_notification(text)
        base = {"ts": ts, "notification": text}
        if mission_id:
            base["mission_id"] = mission_id
        if ev:
            ev.update(base)
            out.append(ev)
        out.append({"type": "notification", "cat": "notification", **base})

    # ------------------------------------------------------ level profiles
    def _continue_profile(self, line: str, out: list) -> bool:
        self._profile_lines += 1
        rest = TS_PREFIX_RE.sub("", line, count=1)
        p = self._profile
        if (m := FRAMES_RE.search(rest)) and rest.startswith("Frames"):
            p["frames"] = int(m.group(1))
        elif (m := MEM_RE.search(rest)):
            p["mem_min_mb"], p["mem_max_mb"] = float(m.group(1)), float(m.group(2))
        elif (m := FPS_RE.search(rest)):
            key = "whole" if m.group(1) == "WholeFrame" else "main"
            p[f"fps_{key}"] = float(m.group(2))
            p[f"ms_{key}"] = float(m.group(3))
            p[f"under16_{key}"] = float(m.group(4))
            if key == "whole":
                out.append({"type": "level_profile", "cat": "perf", **p})
                self._profile = None
                return True
        if rest.startswith("[") or self._profile_lines > 20:
            self._profile = None
            return False
        return True
