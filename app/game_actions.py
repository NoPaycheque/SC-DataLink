# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The player's own button presses on the Ship tab -> the game's TriggerGameAction (Star Citizen 5.0+).

CIG's Developer Terms (app/sctelemetry/LICENSE): "Send only documented commands that the player deliberately
initiates... A display may update automatically in response to telemetry. That update must never trigger a gameplay
action." and "Do not automate gameplay, use bots or prohibited macros". So, and tests/test_tos_compliance.py checks it:
- **One click, one action.** `press()` is only called from the dashboard's POST /api/game_action (a click). There is
  no list of actions to send, no repeat, no timer, and nothing in the telemetry path calls it.
- **Only what the game lists** (`ListTriggerableActions`); anything else is refused before it's sent.
- **Off unless the player turns it on twice:** "Game Telemetry Actions" in the game, and "Ship controls" in SC DataLink.
- Clicks closer together than MIN_GAP_S are dropped (the game itself refuses the same action within 200 ms).
"""
from __future__ import annotations

import logging
import re
import threading
import time

from .telemetry import load_schema

log = logging.getLogger(__name__)

SERVICE = "/sc.game.telemetry.v1.GameTelemetryService/"
MIN_GAP_S = 0.15          # a person can't click faster than this on purpose
LIST_MAX_AGE_S = 300.0    # re-ask the game for its list after this (and after every failure)
NAME_RE = re.compile(r"[A-Za-z0-9_.\-]{1,96}")
# The Ship tab's button layouts. The page shows "always" plus the one that fits what the ship is doing (it only
# changes which buttons are on screen; it never presses one).
SHIP_LAYOUTS = ("always", "scm", "nav", "landing", "quantum", "mining", "salvage", "scanning")


class GameActions:
    """config() -> (enabled_in_app, passphrase, port)."""

    def __init__(self, config):
        self.config = config
        self._lock = threading.Lock()
        self._actions: dict[str, dict] | None = None
        self._listed_at = 0.0
        self._last_press = 0.0

    def _call(self, method: str, request, response_type, passphrase: str, port: int):
        grpc, api, _ = load_schema()
        channel = grpc.insecure_channel(f"127.0.0.1:{int(port)}", options=[("grpc.enable_http_proxy", 0)])
        try:
            fn = channel.unary_unary(SERVICE + method, request_serializer=type(request).SerializeToString,
                                     response_deserializer=response_type.FromString)
            return fn(request, metadata=(("authorization", f"Bearer {passphrase}"),), timeout=3.0)
        finally:
            channel.close()

    @staticmethod
    def _rpc_error(e) -> str:
        code = e.code().name if hasattr(e, "code") and e.code() else ""
        detail = (e.details() or "") if hasattr(e, "details") else ""
        if code == "UNAUTHENTICATED":
            return "the game refused the passphrase - copy it again from the game's options"
        if code == "UNAVAILABLE":
            return "Star Citizen isn't running with Game Telemetry on"
        if code in ("PERMISSION_DENIED", "FAILED_PRECONDITION"):
            return "turn on Game Telemetry Actions in the game's options (Comms, FOIP, VR & Head Tracking)"
        return f"the game said {code or 'no'}{': ' + detail if detail else ''}"

    # ------------------------------------------------------------ listing (sends nothing to the game's controls)
    def list(self, refresh: bool = True) -> dict:
        enabled, passphrase, port = self.config()
        if not enabled:
            return {"ok": False, "error": "Ship controls are turned off in Settings"}
        if not passphrase:
            return {"ok": False, "error": "needs the telemetry passphrase from the game"}
        try:
            _, api, _ = load_schema()
            r = self._call("ListTriggerableActions", api.ListTriggerableActionsRequest(),
                           api.ListTriggerableActionsResponse, passphrase, port)
        except ImportError as e:
            return {"ok": False, "error": f"unavailable ({e})"}
        except Exception as e:  # noqa: BLE001 - grpc.RpcError, or the game going away mid-call
            with self._lock:
                self._actions = None
            return {"ok": False, "error": self._rpc_error(e)}
        acts = {a.action_name: {"name": a.action_name, "category": a.category, "holdable": a.holdable}
                for a in r.actions if NAME_RE.fullmatch(a.action_name)}
        with self._lock:
            self._actions, self._listed_at = acts, time.time()
        return {"ok": True, "actions": sorted(acts.values(), key=lambda a: (a["category"], a["name"]))}

    # ------------------------------------------------------------ one press
    def press(self, name: str) -> dict:
        """One deliberate click = one tap of one action (never held, never repeated)."""
        if not NAME_RE.fullmatch(name or ""):
            return {"ok": False, "error": "unknown action"}
        enabled, passphrase, port = self.config()
        if not enabled or not passphrase:
            return {"ok": False, "error": "Ship controls are turned off in Settings"}
        with self._lock:
            known = self._actions
            stale = known is None or time.time() - self._listed_at > LIST_MAX_AGE_S
        if stale:
            res = self.list()
            if not res["ok"]:
                return res
            with self._lock:
                known = self._actions
        if name not in (known or {}):
            return {"ok": False, "error": "the game doesn't offer this action right now"}
        with self._lock:                        # only presses that are really sent count
            now = time.time()
            if now - self._last_press < MIN_GAP_S:
                return {"ok": False, "error": "too fast"}
            self._last_press = now
        try:
            _, api, _ = load_schema()
            r = self._call("TriggerGameAction", api.TriggerGameActionRequest(action_name=name),
                           api.TriggerGameActionResponse, passphrase, port)
        except Exception as e:  # noqa: BLE001
            with self._lock:
                self._actions = None
            return {"ok": False, "error": self._rpc_error(e)}
        status = api.TriggerGameActionStatus.Name(r.status).replace("TRIGGER_GAME_ACTION_STATUS_", "").lower() \
            if r.status in api.TriggerGameActionStatus.values() else "unknown"
        if status == "ok":
            return {"ok": True}
        why = {"unknown_action": "the game doesn't know this action", "map_inactive": "not available in this seat",
               "rate_limited": "pressed too quickly", "filtered": "the game is blocking it right now (menu, cutscene...)",
               "failed": "the game couldn't do it"}.get(status, status)
        if status in ("unknown_action", "map_inactive"):
            with self._lock:
                self._actions = None            # the seat or ship changed: ask for the list again next time
        return {"ok": False, "error": why + (f" ({r.message})" if r.message else "")}
