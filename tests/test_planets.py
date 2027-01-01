# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The planet maps: positions, light, and the track between two named places."""
import json
import math
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from app.planets import PlanetBook, PlanetData, Tracker, arc_km, bearing, cell_mid, cell_of, daylight, grid, move, show_location, turn_deg

T = datetime(2026, 12, 22, 18, tzinfo=timezone.utc).timestamp()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.data = PlanetData(d / "none.json")
        self.book = PlanetBook(d / "maps.json")
        self.tr = Tracker(self.data, self.book)

    def body(self, name):
        return next(b for b in self.data.data["bodies"].values() if b["n"] == name)

    def place(self, body, name):
        return next(p for p in self.data.data["places"][body] if p[1] == name)


class Ball(Base):
    def test_there_and_back(self):
        a = (34.9, 156.4)
        b = move(a, 70, 300, 1000)
        self.assertAlmostEqual(arc_km(a, b, 1000), 300, places=3)
        self.assertAlmostEqual(bearing(a, b), 70, places=3)

    def test_cells_cover_the_same_ground(self):
        g = grid(1000)
        self.assertAlmostEqual(sum(g[1]) * 400 / (4 * math.pi * 1e6), 1, delta=0.03)
        for p in ((0, 0), (89.9, 179.9), (-89.9, -180), (45, 12)):
            self.assertLess(arc_km(p, cell_mid(cell_of(p, g), g), 1000), 20)


class Light(Base):
    def test_matches_versetime(self):
        # local hour of three cities at one moment, worked out by VerseTime's formulas and data
        for body, place, hour in (("Hurston", "Lorville", 16.129), ("microTech", "New Babbage", 19.781), ("ArcCorp", "Area18", 6.197), ("Pyro I", "Rustville", 0.51)):
            b = self.body(body)
            p = next(p for v in self.data.data["places"].values() for p in v if p[1] == place)
            s = daylight(b, (p[3], p[4]), T)
            h, m = s["clock"].split(":")
            self.assertAlmostEqual(int(h) + int(m) / 60, hour, delta=0.06, msg=place)

    def test_the_countdown_ends_at_the_horizon(self):
        b = self.body("Hurston")
        for p in ((10, 20), (-40, 130), (55, -90)):
            s = daylight(b, p, T)
            self.assertEqual(daylight(b, p, T + s["left"] - 20)["up"], s["up"])
            self.assertNotEqual(daylight(b, p, T + s["left"] + 20)["up"], s["up"])

    def test_unmeasured_bodies_say_nothing(self):
        self.assertIsNone(daylight(self.body("Fuego"), (0, 0), T))


class ShowLocation(Base):
    def test_a_place_reads_back_as_itself(self):
        for name, body in (("Daymar", "Stanton2b"), ("Nyx I", "Nyx1"), ("Bloom", "Pyro3")):
            b, p = self.body(name), self.data.data["places"][body][0]
            la, lo, a = math.radians(p[3]), math.radians(p[4]), math.radians(turn_deg(b, T))
            x, y = -math.sin(lo) * math.cos(la), math.cos(lo) * math.cos(la)
            g = [b["r"] * 1000 * v for v in (x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a), math.sin(la))]
            line = "Coordinates: " + " ".join(f"{k}:{c + o:.6f}" for k, c, o in zip("xyz", g, b["pos"]))
            r = show_location(line, self.data.data["bodies"], T)
            self.assertEqual(r["body"], body)
            self.assertLess(arc_km(r["at"], (p[3], p[4]), b["r"]), 0.1)

    def test_nonsense(self):
        self.assertIsNone(show_location("hello", self.data.data["bodies"], T))
        self.assertFalse(self.tr.paste("x:1 y:2 z:3", T)["ok"])


class Track(Base):
    def fly(self, t, where, head=90, speed=500, secs=60, alt=2000, **ship):
        for i in range(int(secs * 5)):
            self.tr.feed(t + i / 5, {"me": {"where": where}, "ship": {"heading": head, "speed": speed, "vsi": 0, "alt": alt, "ralt": None, "qt": {"state": "idle"}, **ship}})
        return t + secs

    def test_between_two_places(self):
        P = [p for p in self.data.data["places"]["Stanton2b"] if not p[5]]
        r = self.body("Daymar")["r"]
        a, b = next((x, y) for x in P for y in P if 60 < arc_km(x[3:5], y[3:5], r) < 140)
        km, brg = arc_km(a[3:5], b[3:5], r), bearing(a[3:5], b[3:5])
        sky = ["Stanton System", "Stanton", "Crusader", "Daymar"]
        t = self.fly(T, [*sky, a[1]], speed=0, secs=5)
        # flown with a compass 4 degrees off and a bit short: the error is known on arrival and spread back
        t = self.fly(t, sky, head=brg + 4, speed=500, secs=km * 0.95 / 0.5)
        self.assertEqual(self.tr.here()["body"], "Stanton2b")
        self.assertLess(arc_km(self.tr.here()["at"], b[3:5], r), 25)
        self.fly(t, [*sky, b[1]], speed=0, secs=2)
        cells = self.book.d["Stanton2b"]["cells"]
        self.assertGreater(len(cells), km / 40)
        g = self.tr.grid("Stanton2b")
        for c in cells:                                    # every square lies near the straight line between them
            m = cell_mid(c, g)
            self.assertLess(arc_km(a[3:5], m, r) + arc_km(m, b[3:5], r), km + 45)
        self.assertEqual(set(self.book.d["Stanton2b"]["seen"]), {a[0], b[0]})
        self.assertLess(self.tr.here()["off"], 8)

    def test_a_lost_track_only_counts_near_the_known_end(self):
        a = self.place("Stanton2b", next(p[1] for p in self.data.data["places"]["Stanton2b"] if not p[5]))
        sky = ["Stanton", "Daymar"]
        t = self.fly(T, [*sky, a[1]], speed=0, secs=5)
        t = self.fly(t, sky, speed=1000, secs=600)
        self.fly(t, ["Stanton"], secs=1)
        r, g = self.body("Daymar")["r"], self.tr.grid("Stanton2b")
        far = max(arc_km(a[3:5], cell_mid(c, g), r) for c in self.book.d["Stanton2b"]["cells"])
        self.assertTrue(100 < far < 175, far)

    def test_high_up_and_quantum_dont_count(self):
        a = next(p for p in self.data.data["places"]["Stanton2b"] if not p[5])
        t = self.fly(T, ["Daymar", a[1]], speed=0, secs=5)
        n = len(self.book.d["Stanton2b"]["cells"])
        t = self.fly(t, ["Daymar"], alt=60000, secs=60)
        t = self.fly(t, ["Stanton"], secs=1)
        self.assertLessEqual(len(self.book.d["Stanton2b"]["cells"]), n + 1)

    def test_the_map_grows_while_you_fly_and_survives_closing(self):
        a = next(p for p in self.data.data["places"]["Stanton2b"] if not p[5])
        t = self.fly(T, ["Daymar", a[1]], speed=0, secs=5)
        self.fly(t, ["Daymar"], secs=200)                       # 100 km, still flying
        self.assertGreater(len(self.tr.detail("Stanton2b", {}, t)["cells"]), 3)
        live = self.tr.cells("Stanton2b")
        self.tr.close()
        self.assertEqual({c: v[1] for c, v in PlanetBook(self.book.path).d["Stanton2b"]["cells"].items()}, {c: v[1] for c, v in live.items()})
        self.tr.close()                                         # nothing twice
        self.assertAlmostEqual(sum(v[0] for v in self.tr.cells("Stanton2b").values()), sum(v[0] for v in live.values()), delta=1)

    def test_im_here_where_the_game_names_only_the_planet(self):
        sky = ["Nyx System", "Nyx", "Nyx I"]
        t = self.fly(T, sky, secs=120)                          # 60 km with no idea where
        self.assertEqual(self.tr.cells("Nyx1"), {})
        self.assertAlmostEqual(self.tr.here()["waiting"], 60, delta=3)
        p = next(p for p in self.data.data["places"]["Nyx1"] if not p[5])
        self.assertTrue(self.tr.im_here("Nyx1", p[3:5]))
        n = len(self.tr.cells("Nyx1"))
        self.assertGreater(n, 2)                                # the way here is on the map now
        self.fly(t, sky, secs=120)
        self.assertGreater(len(self.tr.cells("Nyx1")), n + 1)
        self.assertFalse(self.tr.im_here("nowhere", (0, 0)))

    def test_off_means_off(self):
        self.tr.on = lambda: False
        self.fly(T, ["Daymar", self.data.data["places"]["Stanton2b"][0][1]], secs=5)
        self.assertEqual(self.book.d, {})

    def test_hidden_places_show_once_youve_been(self):
        hid = next(p for p in self.data.data["places"]["Stanton2b"] if p[5])
        self.assertNotIn(hid[1], json.dumps(self.tr.detail("Stanton2b", {}, T)))
        v = self.tr.visits([(hid[0], 3, T)])
        d = self.tr.detail("Stanton2b", v, T)
        self.assertEqual(next(p["x"] for p in d["places"] if p["id"] == hid[0]), 3)
        self.assertTrue(d["gaps"] and d["gaps"][0]["far"] > 200)

    def test_take_me_there(self):
        k, r = "Stanton2b", self.body("Daymar")["r"]
        hid = next(p for p in self.data.data["places"][k] if p[1] == "Onyx Facility S2B1")
        self.tr.on = lambda: False                                      # works without the map being filled in
        self.assertTrue(self.tr.go(k, hid[3:5], hid[1], hid[0]))
        g = self.tr.guide()
        self.assertEqual((g["step"], g["direct"]), ("jump", False))
        j = self.place(k, g["jump"])
        self.assertAlmostEqual(arc_km(j[3:5], hid[3:5], r), g["jump_km"], delta=1)
        sky = ["Stanton System", "Stanton", "Crusader", "Daymar"]
        for dest in (g["jump"], None):                                  # the game doesn't always name where a jump went
            self.tr.reset()
            self.tr.feed(T, {"me": {"where": ["Stanton"]}, "ship": {"qt": {"state": "traveling", "dest": dest}}})
            t = self.fly(T + 1, sky, speed=0, secs=2)
            g = self.tr.guide(heading=0)
            self.assertEqual(g["step"], "fly", dest)
            self.assertAlmostEqual(g["km"], g["jump_km"], delta=1)
        self.assertAlmostEqual(g["turn"], (g["brg"] + 180) % 360 - 180, delta=1)
        self.fly(t, sky, head=g["brg"], speed=1000, secs=g["km"])
        self.assertEqual(self.tr.guide()["step"], "there")
        self.assertEqual(self.book.d, {})                               # nothing kept
        self.tr.goal = None
        self.assertIsNone(self.tr.guide())

    def test_hud_line(self):
        from app.hud import hud_lines
        g = {"step": "fly", "name": "Onyx", "km": 34, "brg": 7, "turn": -20, "body_name": "Daymar", "jump": "X"}
        self.assertIn("ONYX  34 km  007  LEFT 20", [x for x, _ in hud_lines({"guide": g}, ["flight"])])

    def test_notes(self):
        self.assertFalse(self.tr.note("nowhere", T))
        self.assertTrue(self.tr.note("good copper", T, at=(1, 2), body="Nyx1"))
        self.assertEqual(self.tr.detail("Nyx1", {}, T)["notes"][0]["text"], "good copper")
        self.tr.forget("note", "Nyx1", 0)
        self.assertEqual(self.tr.detail("Nyx1", {}, T)["notes"], [])


if __name__ == "__main__":
    unittest.main()
