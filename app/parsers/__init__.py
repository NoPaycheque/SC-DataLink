"""LineParser: turns raw Game.log lines into event dicts.

Handles three shapes of data:
* single-line tagged events (rules.LINE_RULES),
* multi-line HUD notifications (reassembled, then notifications.NOTIF_RULES),
* the multi-line "Level Profile Statistics" block (per-level performance summary),
plus the system-info header lines.
"""
from __future__ import annotations

import re

from .common import TS_PREFIX_RE, parse_ts, ts_epoch
from .notifications import _contract_name as contract_name, parse_notification
from .rules import LINE_RULES, NICK_RE, SYSINFO_RES

NOTIF_START = '<SHUDEvent_OnNotification> Added notification "'
NOTIF_END_RE = re.compile(r'"\s*\[(\d+)\] to queue\..*?MissionId: \[([^\]]*)\]')
NOTIF_END_SIMPLE_RE = re.compile(r'"\s*\[(\d+)\] to queue')
FPS_RE = re.compile(r"CPU \((WholeFrame|MainThread)\)\s*:\s*([\d.]+) FPS \(([\d.]+) ms\)\|\s*([\d.]+)%")
MEM_RE = re.compile(r"Memory \(WorkingSet\)\s*:\s*Min:\s*([\d.]+) MB Max\s*([\d.]+)")
FRAMES_RE = re.compile(r"Frames\s*:\s*(\d+)")
END_WAIT_S = 5.0          # s an ended contract waits for its notice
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
        self.lines_seen = 0
        self._missions: dict[str, dict] = {}      # mission id -> the contract as you accepted it
        self._ended: dict[str, dict] = {}         # ended, and no "Contract Complete:" seen yet (5.0 doesn't write one)

    # ------------------------------------------------------------------ api
    def flush(self) -> list[dict]:
        """End of a file: contracts whose end is still waiting for its notice."""
        return self._ends_due(None)

    def feed_end(self, line: str | None) -> list[dict]:
        """feed(line), or flush() for None - for loops over a whole file: chain(file, [None])."""
        return self.flush() if line is None else self.feed(line.rstrip("\n"))

    def feed(self, line: str) -> list[dict]:
        out = self._feed(line)
        if self._missions or self._ended:
            return self._contract_ends(out, line)
        for ev in out:
            if ev["type"] == "contract":
                return self._contract_ends(out, line)
        return out

    # ------------------------------------------------ contracts that end (5.0)
    # Up to 4.10 the game wrote "Contract Complete: <title>". 5.0 writes <EndMission> and then the title alone. So an
    # ended contract waits END_WAIT_S for a notice of either kind, and then counts with what was known at the start.
    def _contract_ends(self, out: list, line: str) -> list[dict]:
        res = []
        for ev in out:
            mid = ev.get("mission_id")
            if ev["type"] == "contract":
                if ev["status"] in ("accepted", "shared"):
                    if mid:
                        if len(self._missions) > 400:
                            self._missions.pop(next(iter(self._missions)))
                        self._missions[mid] = ev
                else:
                    self._missions.pop(mid, None)
                    self._ended.pop(mid, None)
            elif ev["type"] == "end_mission" and mid in self._missions:
                how = {"complete": "complete", "fail": "failed", "abandon": "abandoned"}.get(ev["completion"].lower())
                if how:
                    c = self._missions.pop(mid)
                    self._ended[mid] = {"type": "contract", "cat": "mission", "status": how, "name": c["name"], "rep": c.get("rep"),
                                        "bp": c.get("bp", False), "ts": ev["ts"], "mission_id": mid}
            elif ev["type"] == "notification" and mid in self._ended:
                name, rep, bp = contract_name(ev["notification"])
                e = self._ended[mid]
                if name == e["name"]:
                    e.update(rep=rep or e["rep"], bp=bp or e["bp"])
                    res.append(self._ended.pop(mid))
            res.append(ev)
        if self._ended:
            ts = parse_ts(line)
            if ts:
                res = self._ends_due(ts) + res
        return res

    def _ends_due(self, now: str | None) -> list[dict]:
        t = ts_epoch(now) if now else float("inf")
        due = [m for m, e in self._ended.items() if t - ts_epoch(e["ts"]) > END_WAIT_S]
        return [self._ended.pop(m) for m in due]

    def _feed(self, line: str) -> list[dict]:
        self.lines_seen += 1
        out: list[dict] = []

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
