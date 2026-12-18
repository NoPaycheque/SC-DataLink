# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The Pyro executive hangar (PYAM-EXHANG-0-1) door cycle, for the dashboard's top bar.

The game doesn't log it. The cycle is the same on every server: open ~65 min, then closed ~120 min while its five
lights turn green again (185 min in all). The community keeps an anchor - a moment the doors opened - and adjusts it
when the cycle drifts. These defaults are the PYAM Timer's (pyam-vue3-app.pages.dev, remote config of 2026-12-11).
When it drifts, click the timer the moment you see the doors open: that moment becomes your anchor
(setting exec_anchor)."""
from __future__ import annotations

from datetime import datetime, timezone

OPEN_MS = 3_900_098          # doors open
CLOSE_MS = 7_200_181         # doors shut, lights turning green
CYCLE_MS = 11_100_279        # one full cycle (open + closed, as measured - not exactly their sum)
ANCHOR = "2026-11-12T19:01:40.977Z"     # a moment the doors opened (UTC)


def _anchor(value: str | None) -> datetime | None:
    """A stored ISO moment, or None when it isn't one (a hand-edited setting must not break the countdown)."""
    try:
        return datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def config(user_anchor: str | None = None) -> dict:
    """What the dashboard needs to run the countdown itself (it ticks every second without the app)."""
    anchor = user_anchor if _anchor(user_anchor) else ANCHOR
    return {"anchor": anchor, "open_ms": OPEN_MS, "close_ms": CLOSE_MS, "cycle_ms": CYCLE_MS,
            "synced_by_you": bool(user_anchor) and anchor != ANCHOR}


def status(now: datetime | None = None, user_anchor: str | None = None) -> tuple[bool, float]:
    """(open?, seconds until it changes) - the same sum the dashboard does."""
    now = now or datetime.now(timezone.utc)
    anchor = _anchor(user_anchor) or _anchor(ANCHOR)
    t = ((now - anchor).total_seconds() * 1000) % CYCLE_MS
    if t < OPEN_MS:
        return True, (OPEN_MS - t) / 1000
    return False, (CYCLE_MS - t) / 1000
