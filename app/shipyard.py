# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The Ships tab's data: every ship's hardpoints and stock loadout, and every ship component's numbers (docs/ships.md).

It comes from the Star Citizen Wiki's public game data (api.star-citizen.wiki), packed into app/data/ships.json by
tools/update_ship_data.py once per patch; shop prices are UEX Corp's, as the wiki relays them. **Nothing is read
from the game.** Like the mining data, the app refreshes the file from this project's GitHub at most once a day, so
a new patch's numbers arrive without a new release.

The player's own builds are kept in the data folder (ship_builds.json). They never leave the PC: a build is shared
only by the player copying its code by hand.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

DATA_URL = "https://raw.githubusercontent.com/NoPaycheque/DataLink/main/app/data/ships.json"
REFRESH_S = 24 * 3600
MAX_BUILDS = 300
MAX_SLOTS = 400
_ID = re.compile(r"^[\w.\-]{1,120}$")


def release_of(text) -> tuple[int, ...]:
    """The game release a version names, as numbers: "4.10.3-LIVE.13165946" -> (4, 10, 3), "sc-alpha-5.0.0" ->
    (5, 0, 0), "5.0.205.33738" (the log's FileVersion) -> (5, 0, 205). () when there's none."""
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", str(text or ""))
    return tuple(int(x) for x in m.groups() if x is not None) if m else ()


def data_behind(data_version, branch="", file_version="") -> str | None:
    """The game release the player runs, when it's a newer major.minor than the data's (5.0 game, 4.10 data): the
    Shipyard then says its numbers are from the older patch. None when they match or either is unknown."""
    data = release_of(data_version)
    game = release_of(branch) or release_of(file_version)
    if len(data) < 2 or len(game) < 2 or game[:2] <= data[:2]:
        return None
    return ".".join(str(x) for x in game[:2])


def _bundled_path(name: str = "ships.json") -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "app" / "data" / name


class ShipData:
    """app/data/ships.json, or the newer copy fetched from GitHub (kept in the app's data folder)."""
    FILE, URL, PARTS = "ships.json", DATA_URL, ("ships", "items")

    def __init__(self, cache: Path, bundled: Path | None = None, opener=None):
        self.cache = cache
        self._open = opener or urllib.request.urlopen
        self._lock = threading.Lock()
        self._refreshing = False
        self._lower_of, self._lower = None, {}
        self.raw, self.data = self._load(bundled or _bundled_path(self.FILE))
        raw, newer = self._load(cache)
        if newer and self._key(newer) > self._key(self.data):
            self.raw, self.data = raw, newer

    @classmethod
    def _load(cls, p: Path) -> tuple[bytes, dict]:
        try:
            raw = p.read_bytes()
            d = json.loads(raw.decode("utf-8"))
            if all(isinstance(d.get(k), dict) for k in cls.PARTS):
                return raw, d
        except (OSError, ValueError, AttributeError):
            pass
        empty = {k: {} for k in cls.PARTS}
        return json.dumps(empty).encode(), empty

    @staticmethod
    def _key(d: dict) -> tuple:
        return (release_of(d.get("game_version")), str(d.get("game_version") or ""), str(d.get("built") or ""))

    @property
    def version(self) -> str:
        return str(self.data.get("game_version") or "?")

    def info(self) -> dict:
        d = self.data
        return {"game_version": self.version, "built": d.get("built"), "ships": len(d.get("ships", {})),
                "items": len(d.get("items", {}))}

    def item_name(self, cls: str) -> str | None:
        """A part's display name from its class, whatever the case ("klwe_laserrepeater_s2" -> "CF-227 Badger Repeater")."""
        items = self.data.get("items", {})
        if cls in items:
            return items[cls].get("n")
        if self._lower_of is not items:
            self._lower_of, self._lower = items, {k.lower(): v.get("n") for k, v in items.items()}
        return self._lower.get(cls.lower())

    def has_ship(self, cls: str) -> bool:
        return cls in self.data.get("ships", {})

    def refresh(self) -> bool:
        """Fetch the latest file from GitHub, at most once a day. True if a newer one was taken."""
        try:
            if self.cache.exists() and time.time() - self.cache.stat().st_mtime < REFRESH_S:
                return False
            req = urllib.request.Request(self.URL, headers={"User-Agent": "DataLink"})
            with self._open(req, timeout=30) as r:
                raw = r.read()
            d = json.loads(raw.decode("utf-8"))
            if not all(isinstance(d.get(k), dict) for k in self.PARTS):
                return False
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            self.cache.write_bytes(raw)
            with self._lock:
                if self._key(d) > self._key(self.data):
                    self.raw, self.data = raw, d
                    log.info("%s updated to %s", self.FILE, self.version)
                    return True
        except Exception as e:  # noqa: BLE001 - offline etc.: the bundled data still works
            log.info("ship data refresh failed: %s", e)
        return False

    def refresh_later(self):
        """Refresh in the background (the Ships tab asks when it opens); one at a time."""
        with self._lock:
            if self._refreshing:
                return
            self._refreshing = True

        def run():
            try:
                self.refresh()
            finally:
                self._refreshing = False
        threading.Thread(target=run, name="ship-data", daemon=True).start()


class CraftData(ShipData):
    """app/data/craft.json: blueprints, the contracts that award them, mining gear and places (tools/update_craft_data.py).
    Refreshed the same way as the ship data."""
    FILE, URL, PARTS = "craft.json", DATA_URL.replace("ships.json", "craft.json"), ("blueprints", "mining", "places")

    def item_name(self, cls: str) -> str | None:
        """A crafted item's display name from its class (armour, guns, components)."""
        bps = self.data.get("blueprints", {})
        if self._lower_of is not bps:
            self._lower_of, self._lower = bps, {(b.get("c") or "").lower(): b["n"] for b in bps.values()}
        return self._lower.get((cls or "").lower())


POWER_GROUPS = {"guns", "flight", "shield", "qd", "cooler", "radar", "life", "tractor", "towing", "salvage", "mining", "qed"}
POWER_PRESETS = ("even", "fight", "run", "travel", "quiet")


def _clean_build(b: dict, data: ShipData) -> dict | None:
    """A build from the dashboard: only a known ship, short strings, item names that look like class names."""
    if not isinstance(b, dict):
        return None
    ship = str(b.get("ship") or "")
    if not data.has_ship(ship):
        return None
    name = re.sub(r"\s+", " ", str(b.get("name") or "")).strip()[:60] or "Build"
    slots = {}
    for k, v in list((b.get("slots") or {}).items())[:MAX_SLOTS]:
        k, v = str(k), str(v or "")
        if _ID.match(k) and (v == "" or _ID.match(v)):
            slots[k] = v
    p = b.get("power")                         # the power screen: a preset's name, or {system: segments}
    if isinstance(p, dict):
        p = {k: v for k, v in p.items() if k in POWER_GROUPS and isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 200}
    elif p not in POWER_PRESETS:
        p = "even"
    keep = b.get("keep")                       # slots whose part the suggestions leave alone; None: a build from before them
    keep = sorted({k for k in keep[:MAX_SLOTS] if isinstance(k, str) and _ID.match(k)}) if isinstance(keep, list) else None
    bid = str(b.get("id") or "")
    if not re.match(r"^[a-z0-9]{6,20}$", bid):
        bid = os.urandom(5).hex()
    return {"id": bid, "name": name, "ship": ship, "slots": slots, "power": p, **({} if keep is None else {"keep": keep}),
            "notes": str(b.get("notes") or "")[:500], "saved": time.strftime("%Y-%m-%d %H:%M")}


class ShipBuilds:
    """The player's saved builds (ship_builds.json in the data folder). Local only."""

    def __init__(self, path: Path, data: ShipData):
        self.path = path
        self.data = data
        self._lock = threading.Lock()
        try:
            v = json.loads(path.read_text(encoding="utf-8"))
            self.builds = [b for b in v if isinstance(b, dict) and b.get("id")] if isinstance(v, list) else []
        except (OSError, ValueError):
            self.builds = []

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.builds, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def list(self) -> list[dict]:
        with self._lock:
            return list(self.builds)

    def save(self, b: dict) -> dict:
        rec = _clean_build(b, self.data)
        if not rec:
            return {"ok": False, "error": "That build isn't for a ship in the data."}
        with self._lock:
            rest = [x for x in self.builds if x.get("id") != rec["id"]]
            if len(rest) >= MAX_BUILDS:
                return {"ok": False, "error": f"There are already {MAX_BUILDS} builds: delete some first."}
            self.builds = [rec] + rest
            self._save()
        return {"ok": True, "build": rec}

    def delete(self, bid: str) -> dict:
        with self._lock:
            n = len(self.builds)
            self.builds = [x for x in self.builds if x.get("id") != bid]
            if len(self.builds) != n:
                self._save()
        return {"ok": True}
