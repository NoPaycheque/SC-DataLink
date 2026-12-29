"""The Quantum tab (app/quantum.py): the geometry of stopping in empty space, on the bundled starmap; and the Shipyard's
power screen (app/static/power.js), checked against the wiki's own totals when Node is installed."""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app import snare
from app.features import FeatureMixin
from app.phone import PHONE_GET
from app.quantum import (CLOSE, QuantumBook, Starmap, StarmapData, after_stop, around, describe, dist, gates, lane_angle,
                         nearest_reachable, off_line, quiet, reach, system_path)
from app.shipyard import ShipBuilds, ShipData, _bundled_path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"
DATA = json.loads(_bundled_path("starmap.json").read_text(encoding="utf-8"))


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.sm = Starmap(DATA)
        self.hurston = self.sm.find("Stanton", "Hurston")

    def test_distances_match_what_the_game_shows(self):
        # whole Gm, as players report them to UEX (5.0)
        for a, b, gm in (("Hurston", "Crusader", 32), ("Hurston", "ArcCorp", 23), ("Hurston", "microTech", 38),
                         ("Hurston", "MIC-L4", 51), ("Hurston", "Pyro Gateway", 30), ("Hurston", "Terra Gateway", 39)):
            d = dist(self.sm.find("Stanton", a).pos, self.sm.find("Stanton", b).pos)
            self.assertLess(abs(d - gm), 1.0, (a, b, d))

    def test_names_are_forgiving(self):
        self.assertEqual(self.sm.find("Stanton", "hur l3").name, "HUR-L3 Thundering Express Station")
        self.assertIsNone(self.sm.find("Stanton", "nowhere"))
        self.assertEqual(self.sm.where(["Stanton System", "Hurston", "Everus Harbor", "Hangar 5"])[1].name, "Everus Harbor")
        self.assertIsNone(self.sm.where([]))

    def test_a_jump_stopped_early(self):
        t = self.sm.find("Stanton", "Crusader")
        j = self.sm.jump("Stanton", self.hurston.pos, t, 12.0)
        self.assertAlmostEqual(dist(j["end"], t.pos) - t.arrive, 12.0, places=6)       # the counter really reads 12 there
        self.assertAlmostEqual(j["gone"] + 12.0, j["shown"], places=6)
        self.assertIn("error", self.sm.jump("Stanton", self.hurston.pos, t, 44.0))     # the jump is only 32 Gm long

    def test_the_star_is_in_the_way(self):
        j = self.sm.jump("Stanton", self.hurston.pos, self.sm.find("Stanton", "HUR-L3"), None)
        self.assertEqual(j["blocked"], "The star")
        self.assertIsNone(self.sm.jump("Stanton", self.hurston.pos, self.sm.find("Stanton", "Crusader"), None)["blocked"])

    def check(self, system, start, spot, zones=()):
        r = reach(self.sm, system, start, spot, zones)
        self.assertTrue(r["ways"], (system, spot))
        for w in r["ways"]:
            at = start
            for j in w["jumps"]:
                self.assertEqual(j["start"], at)
                self.assertIsNone(j["blocked"])
                at = j["end"]
            self.assertAlmostEqual(dist(at, r["aim"]), w["miss"])
        self.assertEqual(len({len(w["jumps"]) for w in r["ways"]}), 1)       # only the shortest kind is offered
        return r

    def test_reach_lands_on_the_spot(self):
        for spot in ((-6, 9, 0), (0, 20, 0), (30, -10, 0), (5, -3, 0)):
            r = self.check("Stanton", self.hurston.pos, spot)
            self.assertEqual(r["moved"], 0)
            self.assertLessEqual(r["ways"][0]["miss"], CLOSE)
            self.assertLessEqual(len(r["ways"][0]["jumps"]), 2)

    def test_the_fewest_jumps(self):
        a, b = self.hurston.pos, self.sm.find("Stanton", "Crusader").pos
        half = tuple((x + y) / 2 for x, y in zip(a, b))
        self.assertEqual(len(self.check("Stanton", a, half)["ways"][0]["jumps"]), 1)       # on a line: one is enough
        wall = [{"name": "Wall", "pos": half, "r": 4.0}]
        self.assertEqual(len(self.check("Stanton", a, tuple(0.8 * y + 0.2 * x for x, y in zip(a, b)), wall)["ways"][0]["jumps"]), 2)

    def test_more_jumps_when_two_cant(self):
        # shut in: only a gap toward MIC-L5 is open, so it takes a detour of several stops to get behind the ring
        start = self.hurston.pos
        ring = [{"name": f"Z{i}", "pos": (12.85 + 9 * math.cos(math.radians(a)), 9 * math.sin(math.radians(a)), 0.0), "r": 3.0} for i, a in enumerate(range(20, 341, 20))]
        r = self.check("Stanton", start, (-6, 9, 0), ring)
        self.assertGreater(len(r["ways"][0]["jumps"]), 2)
        self.assertLessEqual(r["ways"][0]["miss"], CLOSE)
        for j in r["ways"][0]["jumps"]:
            self.assertFalse(self.sm.hits(j["start"], j["end"], ring))

    def test_outside_the_places_no_jump_gets_there(self):
        r = self.check("Stanton", self.hurston.pos, (0, 200, 0))
        self.assertGreater(r["moved"], 100)
        self.assertLessEqual(r["ways"][0]["miss"], CLOSE)
        inside = nearest_reachable(self.sm, "Stanton", self.hurston.pos, (3, 4, 0))
        self.assertLess(dist(inside, (3, 4, 0)), 0.01)

    def test_after_a_sloppy_stop_the_next_one_moves(self):
        spot = (-6, 9, 0)
        jumps = next(w["jumps"] for w in reach(self.sm, "Stanton", self.hurston.pos, spot)["ways"] if len(w["jumps"]) == 2)
        t = [self.sm.find("Stanton", j["to"]) for j in jumps]
        late = jumps[0]["left"] - 0.5
        kept = self.sm.route("Stanton", self.hurston.pos, [(t[0], late), (t[1], jumps[1]["left"])])[-1]["end"]
        fixed = after_stop(self.sm, "Stanton", self.hurston.pos, t[0], late, [(t[1], jumps[1]["left"])], spot)[-1]["end"]
        self.assertLessEqual(dist(fixed, spot), dist(kept, spot) + 0.06)
        self.assertLess(dist(fixed, spot), 0.8)

    def test_around_stays_out_and_comes_in_off_the_line(self):
        zone = {"name": "Halfway", "pos": (-3.0, -1.3, 0.0), "r": 1.5}
        start, goal = self.hurston.pos, self.sm.find("Stanton", "Crusader")
        r = around(self.sm, "Stanton", start, goal, [zone])
        self.assertEqual(r["direct"]["hits"], ["Halfway"])
        self.assertTrue(r["ways"])
        for w in r["ways"]:
            self.assertEqual(w["jumps"][-1]["to"], "Crusader")
            for j in w["jumps"]:
                self.assertGreaterEqual(off_line(j["start"], j["end"], zone["pos"]), 1.5)
            self.assertGreaterEqual(lane_angle(self.sm, "Stanton", w["jumps"][-1]["start"], goal.pos), 2.0)
        inside = around(self.sm, "Stanton", start, goal, [{"name": "Goal", "pos": goal.pos, "r": 1.0}])
        self.assertEqual(inside["inside"], ["Goal"])                  # can't be flown around: said, not hidden
        self.assertTrue(inside["ways"])

    def test_quiet_spots_are_quiet(self):
        for w in quiet(self.sm, "Pyro", self.sm.find("Pyro", "Stanton Gateway").pos):
            self.assertGreater(w["lane_gm"], 2)
            self.assertGreater(w["near_gm"], 4)

    def test_between_systems(self):
        self.assertEqual(gates(self.sm)[("Stanton", "Pyro")].name, "Pyro Gateway")
        self.assertEqual(system_path(self.sm, "Pyro", "Stanton"), ["Pyro", "Stanton"])
        self.assertIsNone(system_path(self.sm, "Stanton", "Terra"))


class ApiTests(unittest.TestCase):
    def app(self, d):
        class App(FeatureMixin):
            pass
        a = App()
        a.starmap_data, a.ship_data = StarmapData(Path(d) / "none.json"), ShipData(Path(d) / "none2.json")
        a._starmap, a.quantum_book = None, QuantumBook(Path(d) / "quantum.json")
        return a

    def test_a_trip_to_another_system(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.app(d).quantum_act({"do": "around", "system": "Stanton", "start": {"place": "Hurston"}, "ship": "AEGS_Avenger_Stalker",
                                         "goal": {"system": "Pyro", "place": "Ruin Station"}})
            self.assertTrue(r["ok"])
            self.assertEqual([(p["system"], p["to"]) for p in r["parts"]], [("Stanton", "Pyro Gateway"), ("Pyro", "Ruin Station")])
            self.assertTrue(all(p["ways"] and p["direct"]["secs"] for p in r["parts"]))

    def test_drive_range_as_the_wiki_works_it_out(self):
        with tempfile.TemporaryDirectory() as d:
            s = next(x for x in self.app(d)._drives() if x["c"] == "AEGS_Avenger_Stalker")
            self.assertAlmostEqual(s["range"], 61.2, places=1)

    def test_bad_input_is_answered_not_raised(self):
        with tempfile.TemporaryDirectory() as d:
            a = self.app(d)
            base = {"system": "Stanton", "start": {"place": "Hurston"}}
            for b in ({}, {"system": "x"}, {**base}, {**base, "do": "reach"}, {**base, "do": "reach", "spot": {"x": "a"}}, {**base, "do": "reach", "spot": {"x": float("nan")}},
                      {**base, "do": "around", "goal": 5}, {**base, "do": "route", "legs": [{"to": "nope"}]}, {**base, "do": "route", "legs": [{"to": "Crusader", "left": "x"}]},
                      {**base, "do": "after"}, {**base, "start": [], "do": "quiet"}):
                self.assertFalse(a.quantum_act(b)["ok"], b)

    def test_the_book_keeps_only_sane_rows(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "quantum.json"
            b = QuantumBook(p)
            self.assertIn("Ruin Station", [z["name"] for z in b.active(Starmap(DATA), "Pyro")])
            b.keep(zones=[{"name": "A", "system": "Stanton", "x": 1, "y": 2, "r": 900}, {"name": "", "system": "Stanton"}, "x", {"name": "B", "system": "../x", "x": 1, "y": 1}],
                   spots=[{"name": "S", "system": "Pyro", "x": 1, "y": 2, "z": 0}, {"name": "T", "system": "Pyro", "x": "no", "y": 2, "z": 0}])
            b = QuantumBook(p)
            self.assertEqual([(z["name"], z["r"]) for z in b.zones], [("A", 50)])
            self.assertEqual([s["name"] for s in b.spots], ["S"])
            b.keep(zones=[])
            self.assertEqual(QuantumBook(p).zones, [])                # an emptied list stays empty


class SnareTests(unittest.TestCase):
    def setUp(self):
        self.sm = Starmap(DATA)

    def at(self, system, *names):
        return [self.sm.find(system, n) for n in names]

    def test_ships_leaving_beside_you_pass_within_reach(self):
        a, goal = self.at("Stanton", "Hurston", "Crusader")
        for left in (None, 0.4, 2.0):
            r = snare.on_line(self.sm, "Stanton", a, goal, left)
            beside = (a.pos[0], a.pos[1], a.pos[2] + r["catch_km"] * snare.KM)       # across the line, which lies in the plane
            self.assertAlmostEqual(off_line(beside, goal.pos, r["jump"]["end"]) / snare.REACH, 1.0, places=2)
        self.assertTrue(snare.on_line(self.sm, "Stanton", a, goal)["all"])
        self.assertFalse(snare.on_line(self.sm, "Stanton", a, goal, 2.0)["all"])

    def test_one_spot_covers_what_it_says(self):
        origins = self.at("Pyro", "Checkmate", "Patch City", "Monox", "Nyx Gateway")
        goal = self.sm.find("Pyro", "Stanton Gateway")
        s = snare.plan(self.sm, "Pyro", origins, goal)["shared"]
        self.assertEqual(s["from"], ["Checkmate", "Patch City", "Monox"])             # the Nyx Gateway comes in from another side
        toward = self.sm.find("Pyro", s["toward"])
        d = dist(toward.pos, goal.pos)
        spot = tuple(g + (o - g) * s["out"] / d for g, o in zip(goal.pos, toward.pos))
        self.assertGreaterEqual(s["out"], snare.NEAREST)
        for o in origins:
            self.assertEqual(off_line(o.pos, goal.pos, spot) <= snare.REACH, o.name in s["from"], o.name)

    def test_says_why_not(self):
        p = snare.plan(self.sm, "Stanton", self.at("Stanton", "Hurston", "Aberdeen"), self.sm.find("Stanton", "HUR-L3"))
        self.assertEqual((p["lines"], len(p["skipped"])), ([], 2))                    # the star is in the way
        self.assertEqual(snare.plan(self.sm, "Pyro", self.at("Pyro", "Checkmate"), self.sm.find("Pyro", "Ruin Station"))["circles"], "Terminus")
        self.assertIsNone(snare.plan(self.sm, "Stanton", self.at("Stanton", "Hurston"), self.sm.find("Stanton", "CRU-L1"))["circles"])

    def test_cargo_routes_go_through_the_gateways(self):
        where = lambda t: (t[1], self.sm.find(t[1], t[0]))     # noqa: E731
        runs = [{"item": "Gold", "from": ["Hurston", "Stanton"], "to": ["Checkmate", "Pyro"], "profit": 5}, {"item": "Tin", "from": ["Hurston", "Stanton"], "to": ["Pyro Gateway", "Stanton"], "profit": 9}]
        self.assertEqual(snare.cargo_lanes(self.sm, runs, where, "Stanton"), [{"from": "Hurston", "to": "Pyro Gateway", "runs": 2, "best": 9, "goods": ["Gold", "Tin"]}])
        self.assertEqual([(x["from"], x["to"]) for x in snare.cargo_lanes(self.sm, runs, where, "Pyro")], [("Stanton Gateway", "Checkmate")])

    def test_the_page_gets_answers_not_errors(self):
        with tempfile.TemporaryDirectory() as d:
            a = ApiTests.app(self, d)
            a.uex, a.planet_data = SimpleNamespace(commodities=lambda: None, error="offline"), None
            ok = a.quantum_act({"do": "snare", "system": "Stanton", "from": ["Hurston", "HUR-L1"], "goal": "Pyro Gateway", "ship": "RSI_Mantis"})
            self.assertTrue(ok["ok"] and ok["ways"][0]["snare"]["shared"])
            json.dumps(ok, allow_nan=False)
            for b in ({}, {"from": "x", "goal": "Hurston"}, {"from": [None, {}], "goal": "Hurston"}, {"from": ["Hurston"], "goal": "Hurston"}, {"from": ["Hurston"], "goal": "Crusader", "left": -1}):
                self.assertFalse(a.quantum_act({"do": "snare", "system": "Stanton", **b})["ok"], b)
            self.assertEqual(a.quantum_act({"do": "lanes", "system": "Stanton"}), {"ok": False, "error": "offline"})

    def test_it_never_sees_the_log_or_the_telemetry(self):
        src = (ROOT / "app" / "snare.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^(?:from|import) .*", src, re.M), ["from __future__ import annotations", "from .quantum import Place, Starmap, dist, sub, system_path"])
        fn = (ROOT / "app" / "features.py").read_text(encoding="utf-8").split("def _snare(")[1].split("# -----")[0]
        self.assertNotRegex(fn, r"_live_view|self\.(telemetry|servers|state|store|planets)\b|quantum_here")


class DisplayOnlyTests(unittest.TestCase):
    def test_the_guide_cant_act(self):
        js = (STATIC / "quantum.js").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'"(/api/[\w_]+)"', js)), {"/api/quantum", "/api/school"})
        self.assertNotIn("game_action", js)
        self.assertNotRegex(js, r"https?://")
        py = (ROOT / "app" / "quantum.py").read_text(encoding="utf-8")
        self.assertNotRegex(py, r"\.press\(|TriggerGameAction|urlopen|import socket|party|nostr")
        self.assertNotIn("/api/quantum", PHONE_GET)

    def test_only_places_the_starmap_shows(self):
        self.assertTrue(DATA["game_version"].startswith("5."))
        names = [p[0] for rows in DATA["systems"].values() for p in rows]
        self.assertFalse([n for n in names if "Mission" in n or "UNINITIALIZED" in n or n.startswith("jumppoint")])
        self.assertEqual({p[1] for rows in DATA["systems"].values() for p in rows}, {"star", "planet", "moon", "station", "gateway", "asteroid"})

    def test_page_scripts_dont_share_names(self):
        # classic scripts share one scope: a second top-level "let G" stops the whole later file from loading
        seen = {}
        for f in ("app.js", "live.js", "picker.js", "work.js", "quantum.js", "shipvoice.js", "studio.js", "school.js"):
            src = (STATIC / f).read_text(encoding="utf-8")
            for m in re.finditer(r"^(?:let|const|(?:async )?function) +([^\n]*)", src, re.M):
                line = m[1]
                names = [re.match(r"[\w$]+", line)[0]] if re.match(r"[\w$]+", line) else []
                if m[0].startswith("let"):
                    names += re.findall(r", ([\w$]+)(?= =|,|;)", re.sub(r"\{.*?\}|\(.*?\)|\[.*?\]", "", line))
                for n in names:
                    self.assertIn(seen.setdefault(n, f), (f,), f"{n} is in {seen[n]} and {f}")


class PowerScreenTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_totals_match_the_wiki(self):
        script = """
import fs from "fs"; const P = await import(process.argv[1]);
const D = JSON.parse(fs.readFileSync(process.argv[2], "utf8")); let gen = [], over = [], n = 0;
for (const s of Object.values(D.ships)) {
  const m = P.powerModel(s, (s.slots || []).map((x) => [x.k, D.items[x.i]])); n++;
  if (s.pgen && m.gen !== s.pgen) gen.push(s.n);
  for (const p in P.PRESETS) { const a = P.preset(m, p); if (P.total(a) > m.gen) over.push(s.n);
    for (const g of m.groups) { const b = P.give(m, a, g.k, g.max); if (P.total(b) > m.gen || P.snap(g, b[g.k]) !== b[g.k]) over.push(s.n + " " + g.k); } }
}
const h = Object.values(D.ships).find((s) => s.n === "Hammerhead"), hm = P.powerModel(h, h.slots.map((x) => [x.k, D.items[x.i]]));
console.log(JSON.stringify({ n, gen, over, hammerhead: hm.gen, guns: hm.groups.find((g) => g.k === "guns").max }));
"""
        with tempfile.TemporaryDirectory() as d:
            mod = Path(d) / "power.mjs"
            mod.write_bytes((STATIC / "power.js").read_bytes())
            r = subprocess.run(["node", "--input-type=module", "-e", script, mod.as_uri(), str(_bundled_path("ships.json"))], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        out = json.loads(r.stdout)
        self.assertGreater(out["n"], 250)
        self.assertLessEqual(len(out["gen"]), 2, out["gen"])          # the wiki lists only one of the Hull C's two plants
        self.assertEqual(out["over"], [])
        self.assertEqual((out["hammerhead"], out["guns"]), (30, 10))  # two 24s make 30, and 24 guns share 10

    def test_a_saved_build_keeps_its_power(self):
        with tempfile.TemporaryDirectory() as d:
            data = ShipData(Path(d) / "none.json")
            b = ShipBuilds(Path(d) / "b.json", data)
            ship = next(iter(data.data["ships"]))
            self.assertEqual(b.save({"ship": ship, "power": {"guns": 4, "bad": 3, "radar": -1, "shield": True}})["build"]["power"], {"guns": 4})
            self.assertEqual(b.save({"ship": ship, "power": "fight"})["build"]["power"], "fight")
            self.assertEqual(b.save({"ship": ship, "power": "<b>"})["build"]["power"], "even")


if __name__ == "__main__":
    unittest.main()
