"""Phone / tablet access (app/phone.py, server.make_phone_handler): pairing, and what a phone may reach."""
import http.client
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import urlparse

from app import phone as phone_mod
from app.config import Settings
from app.phone import MAX_DEVICES, PAIR_MAX_TRIES, PhoneAccess, private_address
from app.server import Broadcaster, PhoneServer, phone_request_allowed


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeApp:
    """Just what the phone's handler uses."""

    def __init__(self, settings):
        self.settings = settings
        self.broadcaster = Broadcaster()
        self.stop_event = threading.Event()
        self.pressed = []

    def phone_bootstrap(self):
        pub = self.settings.public()
        return {"app": {"name": "SC DataLink", "version": "0", "build": ""}, "phone": True,
                "state": {"telemetry": {"status": "live", "live": True, "view": {"ship": {"health": 90}}},
                          "settings": {k: pub.get(k) for k in phone_mod.PHONE_SETTINGS}}}

    def game_action(self, name):
        self.pressed.append(name)
        return {"ok": True}

    def game_actions(self):
        return {"ok": True, "actions": []}


class PhoneTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name) / "settings.json")
        self.settings.update({"phone_access": True})
        self.app = FakeApp(self.settings)
        port = free_port()
        # Tests run on 127.0.0.1; the real address comes from lan_address() and must be private.
        self.phone = PhoneAccess(self.settings, lambda ip: PhoneServer(self.app, self.phone, ip, port), ip="127.0.0.1")
        self.phone.apply()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.app.stop_event.set()
        self.app.broadcaster.close_all()
        self.phone.stop()
        self.tmp.cleanup()

    def code(self) -> str:
        r = self.phone.new_code()
        self.assertTrue(r["ok"], r)
        return r["url"].split("c=", 1)[1]


class PairingTests(PhoneTestBase):
    def test_private_addresses_only(self):
        for ip in ("192.168.1.20", "10.0.0.5", "172.16.4.1"):
            self.assertTrue(private_address(ip), ip)
        for ip in ("8.8.8.8", "127.0.0.1", "169.254.10.1", "0.0.0.0", "not an ip", ""):
            self.assertFalse(private_address(ip), ip)

    def test_code_works_once(self):
        code = self.code()
        self.assertIsNone(self.phone.pair("wrong"))
        token = self.phone.pair(code, "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)")
        self.assertTrue(token)
        self.assertIsNone(self.phone.pair(code))                  # used
        dev = self.phone.device(token)
        self.assertEqual(dev["name"], "iPhone")
        stored = json.dumps(self.settings.get("phone_devices"))
        self.assertNotIn(token, stored)                            # only a hash is kept
        self.assertNotIn("phone_devices", self.settings.public())  # and no page ever gets it
        self.phone.remove(dev["id"])
        self.assertIsNone(self.phone.device(token))

    def test_code_expires(self):
        code = self.code()
        self.phone._code_until = time.time() - 1
        self.assertIsNone(self.phone.pair(code))

    def test_too_many_wrong_codes(self):
        code = self.code()
        for _ in range(PAIR_MAX_TRIES):
            self.phone.pair("guess")
        self.assertIsNone(self.phone.pair(code))

    def test_off_means_no_phone(self):
        token = self.phone.pair(self.code())
        self.settings.update({"phone_access": False})
        self.phone.apply()
        self.assertIsNone(self.phone.device(token))
        self.assertFalse(self.phone.new_code()["ok"])

    def test_device_limit(self):
        tokens = [self.phone.pair(self.code()) for _ in range(MAX_DEVICES + 2)]
        self.assertEqual(len(self.settings.get("phone_devices")), MAX_DEVICES)
        self.assertIsNone(self.phone.device(tokens[0]))            # the oldest goes
        self.assertIsNotNone(self.phone.device(tokens[-1]))

    def test_remove_all(self):
        t1, t2 = self.phone.pair(self.code()), self.phone.pair(self.code())
        self.phone.remove(None)
        self.assertIsNone(self.phone.device(t1))
        self.assertIsNone(self.phone.device(t2))


class PhoneHttpTests(PhoneTestBase):
    def req(self, method, path, body=None, cookie="", headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.phone.server.port, timeout=5)
        h = {"Host": self.phone.host}
        if cookie:
            h["Cookie"] = cookie
        if body is not None:
            h.update({"Content-Type": "application/json", "Origin": f"http://{self.phone.host}"})
        h.update(headers or {})
        c.request(method, path, body=None if body is None else json.dumps(body), headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def paired(self) -> str:
        r, _ = self.req("GET", "/pair?c=" + self.code())
        self.assertEqual(r.status, 303)
        self.assertEqual(r.getheader("Location"), "/#ship")
        set_cookie = r.getheader("Set-Cookie")
        self.assertIn("HttpOnly", set_cookie)
        return set_cookie.split(";", 1)[0]

    def test_not_paired(self):
        self.assertEqual(self.req("GET", "/")[0].status, 401)
        self.assertEqual(self.req("GET", "/pair?c=nope")[0].status, 403)
        self.assertEqual(self.req("POST", "/api/game_action", {"action": "v_lights"})[0].status, 403)
        self.assertEqual(self.app.pressed, [])

    def test_paired_phone_gets_the_ship_tab_only(self):
        ck = self.paired()
        self.assertEqual(self.req("GET", "/", cookie=ck)[0].status, 200)
        self.assertEqual(self.req("GET", "/static/app.js", cookie=ck)[0].status, 200)
        r, data = self.req("GET", "/api/bootstrap", cookie=ck)
        boot = json.loads(data)
        self.assertTrue(boot["phone"])
        self.assertEqual(set(boot["state"]), {"telemetry", "settings"})
        self.assertEqual(set(boot["state"]["settings"]), set(phone_mod.PHONE_SETTINGS))
        for path in ("/api/clips_list", "/api/installs", "/api/economy", "/captures/x.png", "/clipfile/a.mp4",
                     "/api/health", "/api/mining_csv"):
            self.assertEqual(self.req("GET", path, cookie=ck)[0].status, 403, path)
        for path in ("/api/settings", "/api/phone", "/api/update_install", "/api/group", "/api/open_folder"):
            self.assertEqual(self.req("POST", path, {}, cookie=ck)[0].status, 403, path)
        r, data = self.req("POST", "/api/game_action", {"action": "v_lights"}, cookie=ck)
        self.assertEqual(r.status, 200)
        self.assertEqual(self.app.pressed, ["v_lights"])            # one click, one action

    def test_other_sites_and_names_refused(self):
        ck = self.paired()
        self.assertEqual(self.req("GET", "/", cookie=ck, headers={"Host": "rebind.example:3970"})[0].status, 403)
        r, _ = self.req("POST", "/api/game_action", {"action": "v_lights"}, cookie=ck,
                        headers={"Origin": "https://example.com"})
        self.assertEqual(r.status, 403)
        r, _ = self.req("POST", "/api/game_action", {"action": "v_lights"}, cookie=ck,
                        headers={"Content-Type": "text/plain"})
        self.assertEqual(r.status, 403)
        self.assertEqual(self.app.pressed, [])

    def test_removed_phone_stops_working(self):
        ck = self.paired()
        self.phone.remove(None)
        self.assertEqual(self.req("GET", "/", cookie=ck)[0].status, 401)

    def test_stream_carries_telemetry_only(self):
        ck = self.paired()
        s = socket.create_connection(("127.0.0.1", self.phone.server.port), timeout=5)
        s.sendall(f"GET /events HTTP/1.1\r\nHost: {self.phone.host}\r\nCookie: {ck}\r\n\r\n".encode())
        f = s.makefile("rb")
        got = b""
        while b"event: bootstrap" not in got:
            got += f.readline()
        self.app.broadcaster.send("event", {"title": "group intel"})   # not for a phone
        self.app.broadcaster.send("raw", ["a log line"])
        self.app.broadcaster.send("state", {"whole": "snapshot"})     # settings unchanged: nothing
        self.settings.update({"ship_controls": True})
        self.app.broadcaster.send("state", {"whole": "snapshot"})     # settings changed: a small "phone" event
        self.app.broadcaster.send("tm", {"live": True})
        rest = b""
        while b"event: tm" not in rest:
            rest += f.readline()
        s.close()
        self.assertNotIn(b"group intel", rest)
        self.assertNotIn(b"a log line", rest)
        self.assertNotIn(b"snapshot", rest)
        self.assertEqual(rest.count(b"event: phone"), 1)
        self.assertIn(b'"ship_controls": true', rest)


class PhoneRulesTests(unittest.TestCase):
    def test_request_rules(self):
        host = "192.168.1.20:3970"
        ok = {"Host": host, "Content-Type": "application/json", "Origin": "http://" + host}
        self.assertTrue(phone_request_allowed("POST", "/api/game_action", ok, host))
        self.assertFalse(phone_request_allowed("POST", "/api/settings", ok, host))
        self.assertFalse(phone_request_allowed("POST", "/api/game_action", {**ok, "Origin": "http://evil"}, host))
        self.assertTrue(phone_request_allowed("GET", "/static/style.css", {"Host": host}, host))
        self.assertFalse(phone_request_allowed("GET", "/api/clips_list", {"Host": host}, host))
        self.assertFalse(phone_request_allowed("GET", "/api/flights", {"Host": host}, host))          # recordings: PC only
        self.assertFalse(phone_request_allowed("GET", "/api/flight", {"Host": host}, host))
        self.assertFalse(phone_request_allowed("GET", "/", {"Host": host}, ""))         # access off


if __name__ == "__main__":
    unittest.main()
