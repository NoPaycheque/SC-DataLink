# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Flight recorder: keeps the game's telemetry (Star Citizen 5.0+) on disk, so a fight can be replayed afterwards.

- **What's written:** the frames exactly as the game sent them, in the Star Citizen SDK's capture format (a sequence of
  length-delimited `TelemetryStreamResponse` messages), gzip-compressed: `flights/<start>.sctm.gz`. Unzipped, a file
  replays in the SDK's own mock server (`MockServer::builder().replay_file(...)`).
- **How much:** at most RATE_HZ frames a second, plus every frame that carries a game event, and only while in game
  (not in menus or loading screens). About 3-6 MB an hour. The oldest recordings go once the folder is over the
  player's size limit (`tm_record_keep_mb`).
- **One file per game run:** a new file when the telemetry stream starts, closed when it ends or the app closes.
- **Replay:** `series()` reads a file back into one point a second (hull, shields, health, speed, warnings), the game
  events, and the fights (found by running fights.FightWatcher over the frames again). The dashboard draws it.

Everything stays in the app's data folder on this PC: nothing is shared or uploaded (CIG's terms, docs/telemetry.md).
Reading a recording isn't a game action. A recording holds the player's handle, aUEC balance and server, so **Save a
copy to share** (`export_shareable`) writes `flights/shareable/<id>-shareable.sctm.gz` with those taken out; what the
player does with that file is up to them.
"""
from __future__ import annotations

import gzip
import json
import logging
import re
import threading
import time
import zlib
from datetime import datetime
from pathlib import Path

from .fights import FightWatcher
from .hits import HitReader

log = logging.getLogger(__name__)

RATE_HZ = 5                 # frames written per second at most (events always)
FLUSH_EVERY_S = 10.0        # a recording being written stays readable up to this far back
SUFFIX = ".sctm.gz"
ID_RE = re.compile(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}")
SERIES_VERSION = 3          # 3: shields switched off in NAV are no hits; 2: hits (ballistic / energy fire and its side)
SHARE_DIR = "shareable"
_ENTITY_ID = re.compile(r"_\d{6,}$")     # the game appends entity ids to seat, ship and weapon names


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def iter_messages(path: Path):
    """The raw messages of a capture file (gzip or plain). A file still being written, or cut short, ends at its last
    complete message instead of failing."""
    # zlib by hand rather than gzip.open: gzip.open drops what it already read when the file has no end yet (a
    # recording still being written, or cut off by a crash); a decompressor hands back everything it has.
    gz = str(path).endswith(".gz")
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS) if gz else None
    buf = bytearray()
    pos = 0
    with open(path, "rb") as fh:
        eof = False
        while True:
            if not eof:
                raw = fh.read(1 << 16)
                if not raw:
                    eof = True
                    chunk = b""
                elif dec is None:
                    chunk = raw
                else:
                    try:
                        chunk = dec.decompress(raw)
                    except zlib.error:
                        chunk, eof = b"", True
                buf += chunk
            while True:                                  # every complete message in the buffer
                n, shift, i = 0, 0, pos
                while i < len(buf):
                    b = buf[i]
                    n |= (b & 0x7F) << shift
                    i += 1
                    if not b & 0x80:
                        break
                    shift += 7
                    if shift > 35:
                        return                           # not a capture file
                else:
                    break                                # the length itself isn't complete yet
                if i + n > len(buf):
                    break
                yield bytes(buf[i:i + n])
                pos = i + n
            if pos > (1 << 20):
                del buf[:pos]
                pos = 0
            if eof:
                return


def redact_frame(f) -> None:
    """Takes what points to the player out of one TelemetryStreamResponse, in place: their handle, aUEC balance,
    contract id, the server (shard) and the entity ids on names. Fights, vitals, places and the ship stay."""
    if f.HasField("actor") and f.actor.HasField("state"):
        st = f.actor.state
        st.player_name, st.uec_balance = "", 0
        st.seat_name = _ENTITY_ID.sub("", st.seat_name)
        if st.HasField("tracked_contract") and st.tracked_contract.HasField("details"):
            st.tracked_contract.details.contract_id = ""
    if f.HasField("game") and f.game.HasField("debug"):
        f.game.debug.ClearField("shard_id")
        f.game.debug.ClearField("shard_name")
    if f.HasField("vehicle") and f.vehicle.HasField("state"):
        f.vehicle.state.name = _ENTITY_ID.sub("", f.vehicle.state.name)
    if f.HasField("weapons"):
        for w in f.weapons.weapons:
            w.name = _ENTITY_ID.sub("", w.name)


class FlightRecorder:
    """feed(frame) on every telemetry frame (TelemetryClient's thread); end() when the stream stops."""

    def __init__(self, folder: Path, settings, clock=time.time):
        self.folder = Path(folder)
        self.settings = settings
        self.clock = clock
        self._lock = threading.Lock()
        self._fh = None
        self._id: str | None = None
        self._last_write = 0.0
        self._last_flush = 0.0
        self.frames = 0

    # ------------------------------------------------------------ writing
    def feed(self, frame, in_game: bool, has_events: bool):
        if not self.settings.get("tm_record"):
            self.end()
            return
        now = self.clock()
        if not (in_game or has_events):
            return
        if not has_events and now - self._last_write < 1.0 / RATE_HZ - 0.01:
            return
        data = frame.SerializeToString()
        with self._lock:
            try:
                if self._fh is None:
                    self._open(now)
                self._fh.write(_varint(len(data)) + data)
                self.frames += 1
                self._last_write = now
                if now - self._last_flush >= FLUSH_EVERY_S:
                    self._fh.flush()                     # gzip sync flush: readable while it's still being written
                    self._last_flush = now
            except OSError as e:
                log.warning("flight recorder: can't write (%s)", e)
                self._close()

    def end(self):
        with self._lock:
            self._close()

    def _open(self, now: float):
        self.folder.mkdir(parents=True, exist_ok=True)
        rid = datetime.fromtimestamp(now).strftime("%Y-%m-%d_%H-%M-%S")
        while (self.folder / (rid + SUFFIX)).exists():   # two runs in one second
            now += 1
            rid = datetime.fromtimestamp(now).strftime("%Y-%m-%d_%H-%M-%S")
        self._fh = gzip.open(self.folder / (rid + SUFFIX), "wb", compresslevel=6)
        self._id, self.frames, self._last_flush = rid, 0, now
        log.info("flight recorder: recording %s", rid)
        self._prune(keep=rid)

    def _close(self):
        if self._fh is None:
            return
        try:
            self._fh.close()
        except OSError:
            pass
        rid, self._fh, self._id = self._id, None, None
        if rid and self.frames == 0:
            (self.folder / (rid + SUFFIX)).unlink(missing_ok=True)

    def _prune(self, keep: str):
        """Delete the oldest recordings while the folder is over the size limit."""
        try:
            limit = max(50, int(self.settings.get("tm_record_keep_mb") or 1000)) * 1024 * 1024
        except (TypeError, ValueError):
            limit = 1000 * 1024 * 1024
        files = sorted(self.folder.glob("*" + SUFFIX))
        total = sum(f.stat().st_size for f in files)
        for f in files:
            if total <= limit:
                break
            if f.name.startswith(keep):
                continue
            total -= f.stat().st_size
            for p in (f, f.with_name(f.name[:-len(SUFFIX)] + ".json")):
                p.unlink(missing_ok=True)

    # ------------------------------------------------------------ reading
    @property
    def recording(self) -> str | None:
        return self._id

    def path(self, rid: str) -> Path | None:
        if not ID_RE.fullmatch(rid or ""):
            return None
        p = self.folder / (rid + SUFFIX)
        return p if p.exists() else None

    def list(self) -> list[dict]:
        out = []
        for f in sorted(self.folder.glob("*" + SUFFIX), reverse=True):
            rid = f.name[:-len(SUFFIX)]
            if not ID_RE.fullmatch(rid):
                continue
            item = {"id": rid, "size": f.stat().st_size, "live": rid == self._id,
                    "start": datetime.strptime(rid, "%Y-%m-%d_%H-%M-%S").isoformat()}
            cache = f.with_name(rid + ".json")
            if cache.exists():
                try:
                    s = json.loads(cache.read_text(encoding="utf-8"))
                    places = list(dict.fromkeys(p for _, p in s.get("places") or []))
                    item.update({"duration": s.get("duration"), "fights_n": s.get("fights_n"), "ships": s.get("names"),
                                 "places": places[:6]})
                except (OSError, ValueError):
                    pass
            out.append(item)
        return out

    def delete(self, rid: str) -> bool:
        p = self.path(rid)
        if not p or rid == self._id:
            return False
        p.unlink(missing_ok=True)
        p.with_name(rid + ".json").unlink(missing_ok=True)
        return True

    def export_shareable(self, rid: str) -> Path | None:
        """A copy of a recording without the player's handle, balance, contract ids or server (redact_frame), in
        flights/shareable/. The same capture format, so it still replays here and in CIG's SDK tools."""
        src = self.path(rid)
        if not src:
            return None
        from .telemetry import load_schema  # noqa: PLC0415 - gRPC / protobuf are optional at import time
        _, api, _ = load_schema()
        out_dir = self.folder / SHARE_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"{rid}-shareable{SUFFIX}"
        tmp = out.with_name(out.name + ".part")
        with gzip.open(tmp, "wb", compresslevel=6) as fh:
            for raw in iter_messages(src):
                f = api.TelemetryStreamResponse()
                try:
                    f.ParseFromString(raw)
                except Exception:  # noqa: BLE001 - a damaged message is left out rather than copied as it is
                    continue
                redact_frame(f)
                data = f.SerializeToString()
                fh.write(_varint(len(data)) + data)
        tmp.replace(out)
        return out

    def series(self, rid: str, fight_settings: dict) -> dict | None:
        """The replay of one recording (see build_series). Cached next to it once the recording is finished."""
        p = self.path(rid)
        if not p:
            return None
        cache = p.with_name(rid + ".json")
        live = rid == self._id
        if not live and cache.exists():
            try:
                s = json.loads(cache.read_text(encoding="utf-8"))
                if s.get("v") == SERIES_VERSION and s.get("cfg") == _fight_cfg_key(fight_settings):
                    return s
            except (OSError, ValueError):
                pass
        s = build_series(iter_messages(p), fight_settings)
        s["id"], s["live"] = rid, live
        if not live:
            try:
                cache.write_text(json.dumps(s, separators=(",", ":")), encoding="utf-8")
            except OSError:
                pass
        return s


FIGHT_KEYS = ("fight_foot_dmg", "fight_ship_hull", "fight_ship_shields", "fight_gunfire", "fight_quiet_foot",
              "fight_quiet_ship")


def _fight_cfg_key(settings: dict) -> list:
    return [settings.get(k) for k in FIGHT_KEYS]


def build_series(messages, fight_settings: dict) -> dict:
    """Raw frames -> {start, duration, points: [[t, hull, shields, health, speed, warn]], events: [[t, kind]],
    ships: [[t, name]], places: [[t, place]], fights: [{start, end, kind, reason, fire, side}],
    hits: [[t, kind or None, side or None]]}. `t` is seconds from the first frame, by the game's own clock
    (FrameHeader.game_time_unix_ms). warn: "m" missile, "h" taking hits. fire / side: the kind of fire (hits.py) and the
    shield face hit most during the fight."""
    from .telemetry import fight_sample, frame_view, load_schema, shields_idle
    _, api, types = load_schema()
    clock = {"t": 0.0}
    cfg = {k: fight_settings.get(k) for k in FIGHT_KEYS}
    cfg.update({"fight_clips": True, "fight_gap": 0, "clip_seconds": 10 ** 6})   # one span per fight, no parts
    fights: list[dict] = []

    def active(on: bool):
        if on:
            fights.append({"start": clock["t"], "end": None, "kind": None, "reason": None, "trim": 0})
        elif fights and fights[-1]["end"] is None:
            x = fights[-1]
            x["end"] = max(x["start"], clock["t"] - x.pop("trim", 0))   # a saved fight ended when it went quiet

    def saved(reason: str):
        if fights:
            x = fights[-1]
            x["reason"], x["kind"] = reason, ("ship" if reason.startswith("Ship") else "foot")
            try:
                x["trim"] = float(cfg.get("fight_quiet_ship" if x["kind"] == "ship" else "fight_quiet_foot") or 0)
            except (TypeError, ValueError):
                x["trim"] = 0

    watcher = FightWatcher(cfg, saved, None, active, clock=lambda: clock["t"])
    contract: dict = {}
    memo: dict = {}
    t0 = None
    start_ms = None
    points, events, ships, places, hits = [], [], [], [], []
    reader, last_hit = HitReader(), (None, None)
    last_sec = None
    last_ship = last_place = None
    synth, idle = 0.0, False
    for raw in messages:
        try:
            f = api.TelemetryStreamResponse.FromString(raw)
        except Exception:  # noqa: BLE001 - a damaged message: skip it
            continue
        ms = f.header.game_time_unix_ms
        if ms:
            if t0 is None:
                t0, start_ms = ms, ms
            t = (ms - t0) / 1000.0
        else:                                            # no game clock: assume the recording rate
            synth += 1.0 / RATE_HZ
            t = synth
        clock["t"] = t
        v = frame_view(f, types, contract, memo)
        watcher.feed(fight_sample(v, f))
        for kind in v.get("events") or ():
            events.append([round(t, 1), kind])
        sh, me = v.get("ship"), v.get("me") or {}
        name = sh.get("name") if sh else None
        if name != last_ship:
            ships.append([round(t, 1), name])
            last_ship = name
            reader.reset()
        off = shields_idle(sh)
        if off and not idle:
            reader.reset()
        idle = off
        h = reader.feed(t, sh.get("health"), None if off else sh.get("shields"), () if off else sh.get("faces")) if sh else None
        now_hit = (h["kind"], h["from"]) if h else (None, None)
        if now_hit != last_hit:
            hits.append([round(t, 1), *now_hit])
            last_hit = now_hit
        where = (me.get("where") or [None])[-1]
        if where and where != last_place:
            places.append([round(t, 1), where])
            last_place = where
        sec = int(t)
        if sec != last_sec:
            warn = "".join(c for c, k in (("m", "misl"), ("h", "hit")) if k in ((sh or {}).get("warn") or {}))
            points.append([sec, (sh or {}).get("health"), (sh or {}).get("shields"), me.get("health"),
                           (sh or {}).get("speed"), warn])
            last_sec = sec
    if fights and fights[-1]["end"] is None:
        fights[-1]["end"] = clock["t"]
    for x in fights:
        x.pop("trim", None)
        x["fire"], x["side"] = _fight_fire(hits, x["start"], x["end"])
    duration = round(clock["t"], 1)
    names = sorted({n for _, n in ships if n})
    return {"v": SERIES_VERSION, "cfg": _fight_cfg_key(fight_settings), "start_ms": start_ms, "duration": duration,
            "points": points, "events": events, "ships": ships, "places": places,
            "fights": [dict(x, start=round(x["start"], 1), end=round(x["end"], 1)) for x in fights],
            "fights_n": len(fights), "names": names, "hits": hits}


def _fight_fire(hits: list, start: float, end: float) -> tuple:
    """The kind of fire and the side hit for longest during [start, end] (None, None when no hits were read)."""
    kinds: dict = {}
    sides: dict = {}
    for i, (t, kind, side) in enumerate(hits):
        t2 = hits[i + 1][0] if i + 1 < len(hits) else end
        span = min(t2, end) - max(t, start)
        if span <= 0 or not kind:
            continue
        kinds[kind] = kinds.get(kind, 0) + span
        if side:
            sides[side] = sides.get(side, 0) + span
    return (max(kinds, key=kinds.get) if kinds else None, max(sides, key=sides.get) if sides else None)
