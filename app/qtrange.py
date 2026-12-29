# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""How far your quantum tank takes you, measured on your own jumps (docs/quantum.md). Until a ship has made one, the drive
it's sold with counts."""
from __future__ import annotations

import json
import os
import statistics
import threading
from pathlib import Path

MIN_GM, MIN_DROP = 3.0, 1.0            # a jump shorter than this, or using under 1 % of the tank, says too little
KEEP = 7


class RangeBook:
    """qt_range.json: {ship class: [Gm a full tank gives, newest last]}"""

    def __init__(self, path: Path):
        self.path, self.lock = path, threading.Lock()
        self._jump = None
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            self.d = {str(k): [float(x) for x in v][-KEEP:] for k, v in d.items() if isinstance(v, list)}
        except (OSError, ValueError, TypeError, AttributeError):
            self.d = {}

    def full(self, cls: str | None) -> float | None:
        v = self.d.get(cls or "")
        return round(statistics.median(v), 1) if v else None

    def feed(self, view: dict):
        sh = view.get("ship") or {}
        q = sh.get("qt") or {}
        cls, fuel, km = sh.get("class"), sh.get("fuel_qx"), q.get("km")
        j = self._jump
        if q.get("state") == "traveling" and cls and fuel is not None and km:
            if j is None or j["cls"] != cls or km > j["km"] + 1000 or fuel > j["fuel"] + 0.5:
                self._jump = {"cls": cls, "km0": km, "f0": fuel, "km": km, "fuel": fuel}
            else:
                j["km"], j["fuel"] = km, fuel
            return
        if j is None:
            return
        self._jump = None
        gm, drop = (j["km0"] - j["km"]) / 1e6, j["f0"] - j["fuel"]
        if gm >= MIN_GM and drop >= MIN_DROP:
            with self.lock:
                self.d.setdefault(j["cls"], []).append(round(gm / drop * 100, 2))
                self.d[j["cls"]] = self.d[j["cls"]][-KEEP:]
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self.d), encoding="utf-8")
                os.replace(tmp, self.path)
