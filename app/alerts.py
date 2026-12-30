# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Your own alerts and callout limits: what may be saved (docs/alerts.md). The page does the watching (live.js): an alert
only shows, says or plays something. It can't send anything to the game."""
from __future__ import annotations

import re
import secrets

# metric -> (where it is in the telemetry view, unit)
METRICS = {"hull": ("ship.health", "%"), "shields": ("ship.shields", "%"), "speed": ("ship.speed", "m/s"),
           "ralt": ("ship.ralt", "m"), "fuel_h": ("ship.fuel_h", "%"), "fuel_q": ("ship.fuel_q", "%"), "g": ("ship.g", "G"),
           "boost": ("ship.boost", "%"), "decoys": ("ship.cm.decoy", ""), "noise": ("ship.cm.noise", ""),
           "health": ("me.health", "%"), "oxygen": ("me.oxygen", "%"), "thirst": ("me.thirst", "%"),
           "hunger": ("me.hunger", "%"), "temp": ("me.temp", "°C"), "bpm": ("me.bpm", "bpm"), "crime": ("me.crime", ""),
           "balance": ("me.balance", "aUEC"), "server_fps": ("perf.server_fps", "fps"), "ping": ("perf.ping", "ms")}
SOUNDS = ("voice", "chime", "alarm", "none")
# built-in callout limits: (default, lowest, highest)
LIMITS = {"shields_low": (25, 5, 90), "shields_down": (5, 0, 50), "hull_half": (50, 5, 95), "hull_critical": (25, 1, 90),
          "sink": (8, 2, 40), "gear_height": (100, 20, 500), "brake_warn": (5, 1, 20), "brake_now": (1.5, 0.5, 8),
          "land_view": (150, 30, 1000)}
HUD_ITEMS = ("ship", "flight", "quantum", "vitals", "contract", "alerts", "timers")
CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right", "custom")
MAX_ALERTS = 40


def clean_alerts(raw) -> list[dict]:
    out = []
    for a in raw if isinstance(raw, list) else []:
        if not isinstance(a, dict) or a.get("metric") not in METRICS or a.get("op") not in ("<", ">"):
            continue
        try:
            value = float(a.get("value"))
        except (TypeError, ValueError):
            continue
        if not abs(value) < 1e13:
            continue
        aid = str(a.get("id") or "")
        out.append({"id": aid if re.fullmatch(r"[a-z0-9]{4,20}", aid) else secrets.token_hex(4), "metric": a["metric"],
                    "op": a["op"], "value": int(value) if value == int(value) else value,
                    "text": " ".join(str(a.get("text") or "").split())[:80],
                    "sound": a.get("sound") if a.get("sound") in SOUNDS else "voice", "on": bool(a.get("on", True))})
    return out[:MAX_ALERTS]


def clean_limits(raw) -> dict:
    out = {}
    for k, (default, lo, hi) in LIMITS.items():
        try:
            v = float((raw or {}).get(k))
        except (TypeError, ValueError, AttributeError):
            continue
        v = max(lo, min(hi, v))
        if v != default:
            out[k] = int(v) if v == int(v) else v
    return out


def clean_opacity(value, lo: float = 0.2) -> float:
    """lo (0.2: text you can still read) to 1.0 (solid); anything else is solid."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 1.0
    return round(min(1.0, max(lo, v)), 2) if v == v else 1.0
