# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Your Discord status: "Playing Star Citizen - Drake Cutlass Black, near Crusader" (docs/discord.md). Off by default.

**Only from Game.log.** A Discord status leaves the PC, and CIG's Developer Terms keep the telemetry on it, so nothing
from the telemetry is used here: just the ship and jurisdiction your own log names, and how long you've been on the
server. No handle, server name, balance or group. Discord needs an application id; the owner of a build registers one for
free (discord.com/developers) and it goes in the settings. Talks only to the Discord app on this PC, over its pipe.
"""
from __future__ import annotations

import json
import logging
import os
import re
import struct
import threading
import uuid

log = logging.getLogger(__name__)
ID_RE = re.compile(r"\d{15,25}")
EVERY_S = 15.0         # Discord takes at most one update every 15 s


def frame(op: int, data: dict) -> bytes:
    raw = json.dumps(data).encode("utf-8")
    return struct.pack("<II", op, len(raw)) + raw


def activity(info: dict, show_ship: bool, show_place: bool) -> dict | None:
    """info: {"playing", "ship", "place", "since" (epoch)} from the log. None = nothing to show."""
    if not info.get("playing"):
        return None
    a: dict = {"details": f"Flying a {info['ship']}" if show_ship and info.get("ship") else "In the verse"}
    if show_place and info.get("place"):
        a["state"] = f"{info['place']} space"
    if info.get("since"):
        a["timestamps"] = {"start": int(info["since"])}
    return a


class DiscordStatus(threading.Thread):
    def __init__(self, stop: threading.Event, config, info):
        super().__init__(name="Discord", daemon=True)
        self.stop_event, self.config, self.info = stop, config, info
        self.status = "off"

    def run(self):
        while not self.stop_event.is_set():
            c = self.config()
            if not c["on"]:
                self.status = "off"
            elif not ID_RE.fullmatch(c["app_id"] or ""):
                self.status = "needs a Discord application id"
            else:
                try:
                    self._session(c)
                except OSError:
                    self.status = "Discord isn't running"
            self.stop_event.wait(5)

    def _session(self, c: dict):
        with open(r"\\.\pipe\discord-ipc-0", "r+b", buffering=0) as p:
            def ask(op, data):
                p.write(frame(op, data))
                head = p.read(8)
                if len(head) < 8:
                    raise OSError("closed")
                return struct.unpack("<II", head)[0], json.loads(p.read(struct.unpack("<II", head)[1]) or b"{}")
            op, r = ask(0, {"v": 1, "client_id": c["app_id"]})
            if op == 2:
                self.status = "Discord refused the application id"
                return
            self.status, last = "showing", object()
            while self.config() == c:
                act = activity(self.info(), c["ship"], c["place"])
                if act != last:
                    ask(1, {"cmd": "SET_ACTIVITY", "nonce": str(uuid.uuid4()), "args": {"pid": os.getpid(), "activity": act}})
                    last = act
                if self.stop_event.wait(EVERY_S):
                    break
            ask(1, {"cmd": "SET_ACTIVITY", "nonce": str(uuid.uuid4()), "args": {"pid": os.getpid(), "activity": None}})
