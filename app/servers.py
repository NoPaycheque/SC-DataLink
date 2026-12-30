"""Server (shard) knowledge: which servers you joined, when, how active they were and
which ones threw errors. Built from the live Game.log plus every LogBackups file
(scanned once, cached in server_history.json).

Shard ids look like  pub_use1b_13165946_350   (PTU: ptu_use1b_13416434_010 - same shape, another prefix)
                         ^^^^^ region+zone   ^^^ server number   (13165946 = game build)
The log has NO player count, so "activity" = other players and ship destructions the
log mentions while you were on that server.
"""
from __future__ import annotations

import json
import os
import re
import threading
from itertools import chain
import time
from datetime import datetime
from pathlib import Path

from . import __version__
from .career import CareerBuilder
from .items import ItemBuilder
from .parsers import LineParser
from .parsers.common import NORMAL_DISCONNECT, FIGHT_EVENTS, about_me, is_npc, local_day, ts_epoch
from .economy import EconomyBuilder
from .players import EncounterBuilder
from .ships import PriceBook, ShipBuilder, merge_prices, merge_ships

SHARD_RE = re.compile(r"^([a-z]+)_([a-z]+)(\d+)([a-z]?)_(\d+)_(\d+)$")   # <env>_<region><zone>_<build>_<server>
# Longest prefix first. Codes follow cloud-region naming; labels are approximate.
REGIONS = [("apse", "Australia"), ("apne", "Asia NE"), ("aps", "Asia South"), ("ape", "Asia"),
           ("usw", "US West"), ("use", "US East"), ("usc", "US Central"),
           ("euw", "EU West"), ("euc", "EU Central"), ("eun", "EU North"), ("sae", "South America")]

CACHE_VERSION = 19  # bump whenever parsing changes so old logs are re-indexed (15: only fights you were in;
#                    14: lines naming other players the game doesn't show you removed - Terms of Service)
BUILD_IN_NAME = re.compile(r"Build\((\d+)\)")   # LogBackups names: 'Game Build(13220821) 11 Dec 26 (18 33 54).log'
LOG_SCOPES = ("all", "50", "20", "10", "5", "patch", "build")


def patch_of(branch: str | None) -> str | None:
    """'sc-alpha-4.10.0' -> '4.10' (the 'Branch:' line near the top of every Game.log)."""
    m = re.search(r"(\d+)\.(\d+)", branch or "")
    return f"{m.group(1)}.{m.group(2)}" if m else None
SESSION_GAP = 4 * 3600   # s - a break this long between server visits starts a new gaming session


def region_of(shard: str | None) -> dict:
    if not shard:
        return {"code": None, "label": "Unknown", "short": shard or "-"}
    m = SHARD_RE.match(shard)
    if not m:
        return {"code": None, "label": "Unknown", "short": shard}
    env, prefix, num, zone, _build, server = m.groups()
    code = f"{prefix}{num}"
    label = next((lbl for p, lbl in REGIONS if prefix.startswith(p)), prefix.upper())
    short = f"{code}{zone} #{server}" if env == "pub" else f"{env.upper()} {code}{zone} #{server}"
    return {"code": code, "label": label, "short": short, "server": server}


def is_shard(s: str | None) -> bool:
    """A game server id (LIVE pub_..., PTU ptu_..., ...), not the empty / placeholder ids some lines carry."""
    return bool(s and SHARD_RE.match(s))


class ServerNames:
    """Friendly server names (the game shows them in the connect dialog but never logs them): read off
    the screen by ServerNameReader, or typed in. Keyed by full shard id. Saved in server_names.json."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        try:
            self.names: dict[str, dict] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.names = {}

    def get(self, shard: str | None) -> str | None:
        e = self.names.get(shard or "")
        return e["name"] if e else None

    def suggest(self, shard: str | None) -> dict | None:
        """Same region+zone+server number from another game build (e.g. after a patch)."""
        m = SHARD_RE.match(shard or "")
        if not m or self.get(shard):
            return None
        env, prefix, num, zone, build, server = m.groups()
        for sid, e in self.names.items():
            o = SHARD_RE.match(sid)    # same environment (LIVE / PTU), region, zone and server number
            if o and o.group(1, 2, 3, 4, 6) == (env, prefix, num, zone, server) and o.group(5) != build:
                return {"name": e["name"], "from": sid}
        return None

    def source(self, shard: str | None) -> str | None:
        e = self.names.get(shard or "")
        return (e.get("source") or "user") if e else None

    def set(self, shard: str, name: str | None, source: str = "user"):
        """source: 'user' (typed in) or 'screen' (read from the connect dialog). A typed name is never
        replaced by a screen read."""
        name = " ".join((name or "").split())[:60]
        with self.lock:
            if name:
                self.names[shard] = {"name": name, "saved": time.strftime("%Y-%m-%dT%H:%M:%S"), "source": source}
            else:
                self.names.pop(shard, None)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.names, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)


class VisitBuilder:
    """Turns a stream of parsed events into server visits."""

    STRANGER_EVENTS = {"vehicle_destroyed", "actor_dead", "actor_death"}   # (only fights you were in)
    FRIEND_EVENTS = {"party_join", "party_leave", "party_leader", "friend_added", "crew_join", "crew_leave",
                     "qt_party", "qt_incoming", "uec_received", "uec_request", "uec_sent", "party_presence",
                     "party_invite"}

    def __init__(self, source: str):
        self.source = source
        self.visits: list[dict] = []
        self.orphan_errors: list[dict] = []
        self.cur: dict | None = None
        self.me: str | None = None
        self.my_geid: str | None = None
        self._strangers: set[str] = set()
        self._friends: set[str] = set()
        self.last_ts: str | None = None

    def _start(self, ev, shard, address=None):
        # The previous visit ends at its own last event - not at this join, or the time in menus / an overnight
        # break would count as time on that server (and two sessions would look like one).
        self._close()
        r = region_of(shard)
        self.cur = {"shard": shard, "region": r["code"], "region_label": r["label"], "short": r["short"],
                    "address": address, "start": ev.get("ts"), "end": ev.get("ts"), "errors": [],
                    "strangers": 0, "friends": 0, "kills": 0, "fps": None, "source": self.source}

    def _close(self, ts=None):
        if not self.cur:
            return
        if ts and ts_epoch(ts) > ts_epoch(self.cur["end"]):
            self.cur["end"] = ts
        self.cur["strangers"] = len(self._strangers)
        self.cur["friends"] = len(self._friends)
        self.visits.append(self.cur)
        self.cur = None
        self._strangers, self._friends = set(), set()

    def _error(self, ev, kind, code, reason):
        ts = ev.get("ts") or self.last_ts
        target = self.cur
        if not target and self.visits and ts_epoch(ts) - ts_epoch(self.visits[-1]["end"]) < 900:
            target = self.visits[-1]  # error popped up right after the server dropped you
        err = {"ts": ts, "kind": kind, "code": code, "reason": reason,
               "shard": target["shard"] if target else None,
               "region": target["region"] if target else None,
               "region_label": target["region_label"] if target else None}
        bucket = target["errors"] if target else self.orphan_errors
        # Same code reported by several lines within a few seconds = one error.
        for e in bucket[-4:]:
            if e["code"] == code and abs(ts_epoch(e["ts"]) - ts_epoch(err["ts"])) < 15:
                return None
        bucket.append(err)
        return err

    def feed(self, ev: dict) -> dict | None:
        """Returns a server-error dict when this event was a (new) server error."""
        t = ev["type"]
        if ev.get("ts"):
            self.last_ts = ev["ts"]
        if t in ("login", "nickname") and ev.get("name"):
            self.me = self.me or ev["name"]
            self.my_geid = self.my_geid or ev.get("geid")
        if t in FIGHT_EVENTS and not about_me(ev, self.me, self.my_geid):
            return None     # someone else's fight (0.19.4, Terms of Service)
        if t == "join_pu":
            self._start(ev, ev["shard"], ev.get("address"))
            return None
        if t == "shard_update" and is_shard(ev["shard"]) and (not self.cur or self.cur["shard"] != ev["shard"]):
            self._start(ev, ev["shard"])
            return None
        if (t == "game_mode" and ev.get("frontend")) or t == "game_quit":
            # Back at the main menu, or the game closing: you've left the server. (Before 0.16.0 only a remote
            # "Player requested" disconnect ended a visit, so the app kept showing the server after you'd left.)
            self._close(ev.get("ts"))
            return None
        if self.cur and ev.get("ts") and ts_epoch(ev["ts"]) > ts_epoch(self.cur["end"]):
            self.cur["end"] = ev["ts"]
        if t == "error_popup":
            return self._error(ev, "error popup", ev["code"], "disconnection error shown in game")
        if t == "disconnect":
            if NORMAL_DISCONNECT.search(ev["reason"]):
                if ev.get("remote") and "Player requested" in ev["reason"]:
                    self._close(ev.get("ts"))
                return None
            return self._error(ev, "disconnect", ev["cause"], ev["reason"])
        if t == "client_crash":
            return self._error(ev, "game crash", "crash", ev.get("detail") or "game crashed")
        if t == "level_profile":
            target = self.cur or (self.visits[-1] if self.visits else None)
            if target and ev.get("fps_whole"):
                target["fps"] = ev["fps_whole"]
            return None
        if not self.cur:
            return None
        if t == "vehicle_destroyed":
            self.cur["kills"] += 1
        name = ev.get("name") or ev.get("killer") or ev.get("actor")
        if name and not is_npc(name) and name != self.me:
            if t in self.FRIEND_EVENTS:
                self._friends.add(name)
            elif t in self.STRANGER_EVENTS:
                self._strangers.add(name)
            self.cur["strangers"] = len(self._strangers)
            self.cur["friends"] = len(self._friends)
        return None

    def finish(self):
        self._close()

    def current(self) -> dict | None:
        return dict(self.cur, strangers=len(self._strangers), friends=len(self._friends)) if self.cur else None


class ServerHistory:
    """All-history knowledge built from LogBackups (scan_backups, once per start, cached per file in
    server_history.json) plus the live log (feed_live). Each file is run through VisitBuilder, players'
    EncounterBuilder, ships' ShipBuilder and PriceBook; results are merged on demand for the dashboard.
    The cache is thrown away when CACHE_VERSION or the app version changes, so parser fixes reach old logs."""

    def __init__(self, path: Path, names: ServerNames | None = None):
        self.path = path
        self.names = names or ServerNames(path.with_name("server_names.json"))
        self.lock = threading.RLock()
        self.files: dict[str, dict] = {}
        self.scope = "all"                        # settings "log_scope": which old logs the stats use (used_files)
        self.current_build: dict = {}             # the followed install's {"build", "branch"} (for patch / build)
        self.scan_status = "not started"
        self.live = VisitBuilder("live")
        self.live_players = EncounterBuilder()
        self.live_ships = ShipBuilder()
        self.live_prices = PriceBook()
        self.live_economy = EconomyBuilder()
        self.live_items, self.live_career = ItemBuilder(), CareerBuilder()
        self.live_first_ts: str | None = None   # first timestamp in the live log (the "last session" start)
        self.game_running = True   # set by AppState.set_game: no game process = not on any server (covers crashes)
        self.view_range: tuple[float, float] | None = None   # (from, to) epochs while a history range is shown
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            # Re-read every old log once per app version, so any parsing fix in an update also applies to
            # history (takes ~30 s in the background, once).
            if data.get("version") == CACHE_VERSION and data.get("app") == __version__:
                self.files = data.get("files", {})
        except (OSError, ValueError):
            pass

    # ------------------------------------------------------------ backups
    def scan_backups(self, folder: str | None, stop: threading.Event, on_done=None):
        if not folder or not os.path.isdir(folder):
            self.scan_status = "no LogBackups folder"
            return
        paths = sorted(Path(folder).glob("*.log"), key=lambda p: p.stat().st_mtime)
        todo = [p for p in paths if self.files.get(p.name, {}).get("size") != p.stat().st_size]
        for i, p in enumerate(todo):
            if stop.is_set():
                return
            self.scan_status = f"scanning old logs {i + 1}/{len(todo)}"
            vb = VisitBuilder(p.name)
            eb = EncounterBuilder()
            sb, pb, mb = ShipBuilder(), PriceBook(), EconomyBuilder()
            ib, cb = ItemBuilder(), CareerBuilder()
            parser = LineParser()
            branch = None
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    for line in chain(f, [None]):      # None = end of file: flush a waiting event
                        for ev in parser.feed_end(line):
                            if ev["type"] == "system_info" and ev["key"] == "branch":
                                branch = ev["value"]
                            vb.feed(ev)
                            eb.feed(ev, vb.cur["short"] if vb.cur else None)
                            sb.feed(ev)
                            pb.feed(ev)
                            mb.feed(ev)
                            ib.feed(ev)
                            cb.feed(ev)
            except OSError:
                continue
            vb.finish()
            with self.lock:
                bm = BUILD_IN_NAME.search(p.name)
                self.files[p.name] = {"size": p.stat().st_size, "mtime": p.stat().st_mtime,
                                      "build": bm.group(1) if bm else None, "branch": branch,
                                      "visits": vb.visits, "orphan_errors": vb.orphan_errors,
                                      "players": eb.result(), "ships": sb.result(), "prices": pb.result(),
                                      "economy": mb.result(), "items": ib.result(), "career": cb.result()}
            if i % 10 == 9:
                self.save()
        self.save()
        self.scan_status = f"{len(paths)} old logs indexed"
        if on_done:
            on_done()

    def save(self):
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": CACHE_VERSION, "app": __version__, "files": self.files}),
                           encoding="utf-8")
            os.replace(tmp, self.path)

    def reset_live(self):
        with self.lock:
            self.live = VisitBuilder("live")
            self.live_players = EncounterBuilder()
            self.live_ships = ShipBuilder()
            self.live_prices = PriceBook()
            self.live_economy = EconomyBuilder()
            self.live_items, self.live_career = ItemBuilder(), CareerBuilder()
            self.live_first_ts = None

    def feed_live(self, ev) -> dict | None:
        with self.lock:
            if self.live_first_ts is None and ev.get("ts"):
                self.live_first_ts = ev["ts"]
            err = self.live.feed(ev)
            self.live_players.feed(ev, self.live.cur["short"] if self.live.cur else None)
            self.live_ships.feed(ev)
            self.live_prices.feed(ev)
            self.live_economy.feed(ev)
            self.live_items.feed(ev)
            self.live_career.feed(ev)
            return err

    # ------------------------------------------------------------ which old logs count
    def used_files(self) -> list[dict]:
        """The indexed old logs the stats use, per settings "log_scope": all of them, the newest N, or only those
        of the patch (4.10) or the exact build you're playing now. The live Game.log always counts. Nothing is
        deleted: changing the setting back brings the others back instantly."""
        with self.lock:
            files = list(self.files.values())
            sc = self.scope
            if sc.isdigit():
                return sorted(files, key=lambda f: f.get("mtime") or 0, reverse=True)[:int(sc)]
            if sc == "build" and self.current_build.get("build"):
                return [f for f in files if f.get("build") == str(self.current_build["build"])]
            if sc == "patch" and patch_of(self.current_build.get("branch")):
                want = patch_of(self.current_build.get("branch"))
                return [f for f in files if patch_of(f.get("branch")) == want]
            return files

    def files_key(self) -> tuple:
        """Changes whenever the set of used old logs may have changed (cache key for merged views)."""
        return (self.scope, str(self.current_build), len(self.files), self.scan_status)

    def scope_info(self) -> dict:
        used = self.used_files()
        return {"scope": self.scope, "used": len(used), "total": len(self.files),
                "build": self.current_build.get("build"), "patch": patch_of(self.current_build.get("branch"))}

    def economy_chunks(self, live_only: bool = False) -> list[list[dict]]:
        """Money events per log: every indexed LogBackups file plus the live log (economy.summarize merges them)."""
        with self.lock:
            live = [self.live_economy.result()]
            return live if live_only else [f.get("economy", []) for f in self.used_files()] + live

    def ship_rows(self) -> list[dict]:
        with self.lock:
            return merge_ships([f.get("ships", []) for f in self.used_files()] + [self.live_ships.result()])

    def prices(self) -> dict[str, float]:
        with self.lock:
            return merge_prices([f.get("prices", {}) for f in self.files.values()] + [self.live_prices.result()])

    def player_chunks(self) -> list[dict]:
        """Per-file player stats from old logs + the live log (for merge_players)."""
        with self.lock:
            return [f.get("players", {}) for f in self.used_files()] + [self.live_players.result()]

    # ------------------------------------------------------------ queries
    def _all_visits(self) -> list[dict]:
        out = []
        for f in self.used_files():
            out.extend(f["visits"])
        out.extend(self.live.visits)
        cur = self.live.current()
        if cur:
            out.append(cur)
        # The same visit can come from a backup file and the live log (e.g. replaying a backup with --log).
        seen, unique = set(), []
        for v in reversed(out):  # keep the live copy
            key = (v["shard"], v["start"])
            if key not in seen:
                seen.add(key)
                unique.append(v)
        return unique[::-1]

    def _all_errors(self) -> list[dict]:
        errs = []
        for f in self.used_files():
            errs.extend(f.get("orphan_errors", []))
        errs.extend(self.live.orphan_errors)
        for v in self._all_visits():
            errs.extend(v["errors"])
        seen, unique = set(), []
        for e in errs:
            key = (e["ts"], e["code"], e["shard"])
            if key not in seen:
                seen.add(key)
                unique.append(e)
        return unique

    def window_start(self, ref_ts: str | None = None, visits: list[dict] | None = None) -> float:
        """Start of "today / this session" (epoch) as seen from ref_ts (default now): the earlier of local
        midnight and the start of the current gaming session (visits with no break of SESSION_GAP or more -
        so a session running past midnight still remembers the servers from before midnight)."""
        ref = ts_epoch(ref_ts) if ref_ts else time.time()
        day_start = datetime.fromtimestamp(ref).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        sess = ref
        for v in sorted(visits if visits is not None else self._all_visits(), key=lambda v: v["start"] or "",
                        reverse=True):
            start = ts_epoch(v["start"])
            if start >= ref:
                continue
            end = ts_epoch(v.get("end") or v["start"])
            if sess - end >= SESSION_GAP:
                break
            sess = min(sess, start)
        return min(day_start, sess)

    def earlier_today(self, shard: str, before_ts: str | None) -> list[dict]:
        """Your earlier visits to this server today / this session (before before_ts)."""
        with self.lock:
            visits = self._all_visits()
            lo = self.window_start(before_ts, visits)
            b = ts_epoch(before_ts) if before_ts else float("inf")
            return [v for v in visits if v["shard"] == shard and lo <= ts_epoch(v["start"]) < b]

    def current_info(self) -> dict | None:
        with self.lock:
            cur = self.live.current() if self.game_running else None
            if not cur:
                return None
            prev = self.earlier_today(cur["shard"], cur["start"])
            return {**cur, "visited_today": len(prev),
                    "last_visit": max((v["start"] for v in prev), default=None),
                    "name": self.names.get(cur["shard"]), "suggest": self.names.suggest(cur["shard"])}

    def summary(self) -> dict:
        """Servers tab: the server you're on, and the servers of today / this session (window_start) - seen from
        your last session in the current Game.log when you're not on a server - or, while a history range is
        loaded (view_range), the servers in that range. Older history stays indexed (Frequent Flyers and Ships
        use it) but isn't sent to the dashboard."""
        with self.lock:
            visits = self._all_visits()
            cur = self.current_info()
            hi = float("inf")
            if self.view_range:
                lo, hi = self.view_range
            else:
                ref = cur["start"] if cur else max((v.get("end") or v["start"] for v in self.live.visits), default=None)
                lo = self.window_start(ref, visits)

            def minutes(v):
                return max(0.0, (ts_epoch(v.get("end") or v["start"]) - ts_epoch(v["start"])) / 60)

            # Today's / this session's servers
            by_shard: dict[str, dict] = {}
            for v in visits:
                if not lo <= ts_epoch(v["start"]) < hi:
                    continue
                s = by_shard.setdefault(v["shard"], {"shard": v["shard"], "short": v["short"],
                                                     "region_label": v["region_label"], "visits": 0, "first": v["start"],
                                                     "last": v["start"], "minutes": 0.0, "errors": 0, "strangers": 0,
                                                     "kills": 0, "fps": []})
                s["visits"] += 1
                s["first"] = min(s["first"], v["start"])
                s["last"] = max(s["last"], v["start"])
                s["minutes"] += minutes(v)
                s["errors"] += len(v["errors"])
                s["strangers"] = max(s["strangers"], v["strangers"])
                s["kills"] += v["kills"]
                if v.get("fps"):
                    s["fps"].append(v["fps"])
            today_rows = sorted(by_shard.values(), key=lambda s: s["last"], reverse=True)
            for s in today_rows:
                s["fps"] = round(sum(s["fps"]) / len(s["fps"]), 1) if s["fps"] else None
                s["minutes"] = round(s["minutes"])
                s["current"] = bool(cur and cur["shard"] == s["shard"])
                s["name"] = self.names.get(s["shard"])

            named = [{"shard": sid, "name": e["name"], "saved": e.get("saved"), **{k: region_of(sid)[k] for k in ("short", "label")}}
                     for sid, e in sorted(self.names.names.items(), key=lambda kv: kv[1]["name"].lower())]
            return {"current": cur, "today": today_rows, "since": datetime.fromtimestamp(lo).astimezone().isoformat(),
                    "scan_status": self.scan_status, "named": named}
