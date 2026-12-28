# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Readings for home cockpits and smart lights: publishes the live telemetry to an MQTT broker (docs/hardware.md).

For Home Assistant, ESPHome panels, Node-RED and the like. CIG's terms keep telemetry on "the player's device and
connected local peripherals", so the broker must be on this PC or a private address of the home network
(private_host refuses anything else). Off by default. It only publishes: nothing it receives is read, so no message can
press anything in the game. A tiny MQTT 3.1.1 client (CONNECT, PUBLISH QoS 0, PINGREQ), so no extra dependency.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import socket
import struct
import threading
import time

log = logging.getLogger(__name__)

EVERY_S = 0.5
KEEPALIVE = 30
PREFIX = "sc_datalink"
# topic -> how to read it from the telemetry view (telemetry.frame_view)
FIELDS = {"ship/name": ("ship", "name"), "ship/hull": ("ship", "health"), "ship/shields": ("ship", "shields"),
          "ship/speed": ("ship", "speed"), "ship/altitude": ("ship", "ralt"), "ship/fuel": ("ship", "fuel_h"),
          "ship/quantum_fuel": ("ship", "fuel_q"), "ship/gear": ("ship", "gear"), "ship/landed": ("ship", "landed"),
          "ship/lights": ("ship", "lights"), "ship/mode": ("ship", "mode"), "me/health": ("me", "health"),
          "me/oxygen": ("me", "oxygen"), "me/armistice": ("me", "armistice"), "me/on": ("me", "on")}


def private_host(host: str) -> str | None:
    """The address to connect to when it's this PC or on a private network, else None. Every address the name has must
    be private, so a public one can't be hidden behind it."""
    try:
        found = {i[4][0] for i in socket.getaddrinfo((host or "").strip(), None, socket.AF_INET)}
    except (OSError, UnicodeError):
        return None
    ok = [a for a in found if (ip := ipaddress.ip_address(a)).is_loopback or (ip.is_private and not ip.is_link_local)]
    return sorted(ok)[0] if ok and len(ok) == len(found) else None


def _s(b: str) -> bytes:
    raw = b.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


def _packet(kind: int, body: bytes) -> bytes:
    n, out = len(body), bytearray([kind])
    while True:
        b, n = n & 0x7F, n >> 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out) + body


def connect_packet(client_id: str, user: str = "", password: str = "") -> bytes:
    flags = 0x02 | 0x04 | (0x80 if user else 0) | (0x40 if password else 0)       # clean session + a last will
    body = _s("MQTT") + bytes([4, flags]) + struct.pack(">H", KEEPALIVE) + _s(client_id) + _s(f"{PREFIX}/online") + _s("false")
    return _packet(0x10, body + (_s(user) if user else b"") + (_s(password) if password else b""))


def publish_packet(topic: str, payload: str, retain: bool = False) -> bytes:
    return _packet(0x31 if retain else 0x30, _s(topic) + payload.encode("utf-8"))


def values(view: dict | None) -> dict[str, str]:
    out = {}
    for topic, (a, b) in FIELDS.items():
        v = ((view or {}).get(a) or {}).get(b)
        out[topic] = "" if v is None else json.dumps(v) if isinstance(v, bool) else str(v)
    warn = ((view or {}).get("ship") or {}).get("warn") or {}
    out["ship/missile"] = "true" if "misl" in warn else "false"
    out["ship/under_fire"] = "true" if "hit" in warn else "false"
    return out


class MqttPublisher(threading.Thread):
    """config() -> {"on", "host", "port", "user", "password"}; view() -> the live telemetry view or None."""

    def __init__(self, stop: threading.Event, config, view):
        super().__init__(name="Mqtt", daemon=True)
        self.stop_event, self.config, self.view = stop, config, view
        self.status = "off"

    def run(self):
        while not self.stop_event.is_set():
            c = self.config()
            if not c["on"]:
                self.status = "off"
                self.stop_event.wait(2)
                continue
            host = private_host(c["host"])
            if not host:
                self.status = "that address isn't on this PC or your home network"
                self.stop_event.wait(5)
                continue
            try:
                self._session(host, c)
            except (OSError, ValueError) as e:
                self.status = f"can't reach the broker ({e.__class__.__name__})"
                self.stop_event.wait(8)

    def _session(self, host: str, c: dict):
        with socket.create_connection((host, int(c["port"] or 1883)), timeout=5) as s:
            s.sendall(connect_packet("sc-datalink", c.get("user") or "", c.get("password") or ""))
            ack = s.recv(4)
            if len(ack) < 4 or ack[0] != 0x20 or ack[3] != 0:
                raise ValueError("refused")
            self.status = "connected"
            s.sendall(publish_packet(f"{PREFIX}/online", "true", True))
            sent, ping = {}, time.time()
            while not self.stop_event.wait(EVERY_S) and self.config() == c:
                new = values(self.view())
                for k, v in new.items():
                    if sent.get(k) != v:
                        s.sendall(publish_packet(f"{PREFIX}/{k}", v))
                sent = new
                if time.time() - ping > KEEPALIVE / 2:
                    s.sendall(b"\xc0\x00")
                    s.recv(2)                         # PINGRESP: proof the broker is still there
                    ping = time.time()
            s.sendall(publish_packet(f"{PREFIX}/online", "false", True) + b"\xe0\x00")
