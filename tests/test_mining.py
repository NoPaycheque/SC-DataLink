"""Mining: signature decoding, location matching, and parsing the mining HUD from OCR lines (app/mining.py).

The OCR lines are what Windows OCR really returned for in-game screenshots of a Prospector's HUD (4K), including
its misreads (NASS for MASS, ø/e for a slashed zero, '1' for the '/' in the cargo line)."""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from app import mining as M
from app.parsers import LineParser

DATA = {"game_version": "4.10.3-LIVE.1", "built": "2026-12-12", "locations": {
    "cru-l1": {"name": "CRU L1", "type": "Asteroid", "parent": "Stanton", "system": "Stanton", "groups": [
        {"group": "Ship Mining", "p": 30, "deposits": [
            {"name": "Titanium (Ore)", "sig": 3855, "rarity": "Uncommon", "cluster": [3, 5], "p": 28.5,
             "comp": [{"ore": "Titanium (Ore)", "pct": [24, 74]}, {"ore": "Aslarite (Raw)", "pct": [5, 10]},
                      {"ore": "Agricium (Ore)", "pct": [5, 10]}, {"ore": "Inert Materials", "pct": [0, 50]}]},
            {"name": "Bexalite (Raw)", "sig": 3600, "rarity": "Common", "cluster": [2, 4], "p": 18},
            {"name": "Copper (Ore)", "sig": 4240, "rarity": "Common", "cluster": [4, 6], "p": 17.8}]},
        {"group": "Salvage", "p": 25, "deposits": [
            {"name": "Reclaimer Multi Geo", "sig": 2000, "cluster": [3, 15], "p": 99.5},
            {"name": "Ship Debris (Avenger Nose)", "sig": 2000, "cluster": [2, 2], "p": 11.11},
            {"name": "Debris (C2)", "sig": 2400, "p": 0.5}]}]},
    "yela": {"name": "Yela", "type": "Moon", "parent": "Crusader", "system": "Stanton", "groups": [
        {"group": "Vehicle Mining", "p": 12.5, "deposits": [{"name": "Beradom", "sig": 4000, "cluster": [10, 21], "p": 48}]}]},
    "pyr2-l4": {"name": "PYR2 L4", "type": "Asteroid", "system": "Pyro", "groups": []},
}}

ORES = ["Agricium (Ore)", "Aslarite (Raw)", "Inert Materials", "Titanium (Ore)", "Copper (Ore)"]

# (text, x, y, w, h) as returned by OcrReader.lines_bgra for the middle of the screen
SCAN_LINES = [
    ("RESULTS", 1499, 681, 73, 16), ("TITANIUM (ORE)", 1493, 718, 107, 13), ("NASS:", 1493, 746, 49, 15),
    ("RES:", 1493, 771, 37, 16), ("INST:", 1493, 797, 45, 15), ("comp.", 1493, 865, 50, 15),
    ("4.28%", 1493, 914, 44, 11), ("4.23%", 1493, 933, 44, 12), ("41.49%", 1493, 973, 52, 11),
    ("36.89%", 1493, 993, 52, 11), ("7370", 1612, 744, 34, 12), ("27%", 1612, 770, 30, 11),
    ("12.91", 1613, 795, 35, 11), ("MEDIUM", 1576, 820, 52, 12), ("15.96 scu", 1645, 864, 69, 11),
    ("AGRICIUM (ORE)", 1553, 914, 100, 11), ("ASLARITE (RAW)", 1553, 934, 102, 11),
    ("13.e8% TITANIUM (ORE)", 1494, 953, 156, 11), ("TITANIUM (ORE)", 1553, 973, 97, 11),
    ("INERT MATERIALS", 1553, 993, 110, 11), ("588", 1686, 914, 25, 11), ("794", 1686, 953, 25, 11),
    ("295", 1686, 973, 25, 11), ("e", 1703, 993, 8, 11),
    ("CARGO 0.00 1 32.00 SCU", 1453, 1172, 271, 19), ("TITANIUM (ORE)", 1200, 458, 178, 20),
]
CARGO_LINES = [
    ("CARGO 2.53 1 32.00 SCU", 1456, 1173, 272, 20), ("TITANIUM (ORE)", 1448, 1263, 123, 14),
    ("INERT MATERIALS", 1448, 1287, 139, 14), ("ASLARITE (RAW)", 1448, 1311, 129, 14),
    ("AGRICIUM (ORE)", 1448, 1335, 125, 14), ("2.ø2 SCU", 1654, 1264, 73, 13), ("ø.27 SCU", 1654, 1287, 73, 14),
    ("e. 13 scu", 1654, 1311, 73, 14), ("0.10 SCU", 1654, 1335, 73, 14),
]
# 2026-12-12 live frame: the laser panel's lines sit at the same height as the cargo panel's, to its left
LIVE_CARGO = [
    ("ARBOR NHI MINING LASER", 1170, 1276, 260, 20), ("CARGO 3.83 1 32.00 SCU", 2405, 1276, 270, 20),
    ("FRACTURE PWR 100", 1160, 1366, 150, 12), ("TITANIUM (ORE) 3.03 SCU", 2405, 1366, 280, 14),
    ("RESISTANCE 125", 1160, 1389, 150, 12), ("INERT MATERIALS ø.51 SCU", 2405, 1389, 280, 14),
    ("INSTABILITY", 1160, 1413, 150, 12), ("ASLARtTE (RAW) Ø.IB SCU", 2405, 1413, 280, 14),
    ("OPTIMAL RATE 100", 1160, 1436, 150, 12), ("AGRICIUM CORE) ø.lø scu", 2405, 1436, 280, 14),
    ("WINDOW SIZE 140", 1160, 1459, 150, 12),
]

PING_LINES = [("5.0km", 890, 125, 77, 27), ("9 8,000", 826, 332, 61, 20), ("UNkNOWN", 818, 583, 112, 26),
              ("8.9km", 845, 625, 62, 19), ("18.5K", 583, 137, 37, 15)]


class MiningDataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cache = Path(self.tmp.name) / "mining_data.json"
        cache.write_text(json.dumps(DATA), encoding="utf-8")
        self.d = M.MiningData(cache)
        self.d.data, self.d.cache = DATA, cache   # only the test data, whatever app/data holds
        self.d._index()

    def tearDown(self):
        self.tmp.cleanup()

    def test_place_from_quantum_destination(self):
        self.assertEqual(self.d.place_for("LOC_RR_S2_L1"), "cru-l1")
        self.assertEqual(self.d.place_for("rs_ext_pyro2_l4"), "pyr2-l4")
        self.assertEqual(self.d.place_for("OOC_Stanton_2c_Yela"), "yela")
        self.assertIsNone(self.d.place_for("MISSION_QT_Quantum_Beacon_437684352989"))
        self.assertIsNone(self.d.place_for("LOC_RR_S3_L2"))    # not in this data
        self.assertIsNone(self.d.place_for(None))

    def test_decode_at_a_location(self):
        rows = self.d.decode(8000, "cru-l1")
        self.assertEqual(rows[0]["label"], "Salvage debris")
        self.assertEqual(rows[0]["count"], 4)
        self.assertTrue(rows[0]["fits"])
        self.assertEqual(len(rows), 1)                 # 2000 x 4: both debris kinds merged into one row
        self.assertEqual(rows[0]["p"], 100.0)
        ti = self.d.decode(11565, "cru-l1")
        self.assertEqual((ti[0]["label"], ti[0]["count"]), ("Titanium (Ore)", 3))
        self.assertEqual(self.d.decode(7710, "cru-l1")[0]["fits"], False)   # 2 titanium: smaller than it spawns

    def test_decode_without_location(self):
        rows = self.d.decode(8000)
        self.assertIn(("Beradom", 2), [(r["label"], r["count"]) for r in rows])
        self.assertIn(("Salvage debris", 4), [(r["label"], r["count"]) for r in rows])
        self.assertEqual(self.d.decode(1234), [])

    def test_chart(self):
        ch = {r["label"]: r for r in self.d.chart("cru-l1")}
        self.assertEqual(ch["Titanium (Ore)"]["sums"][:3], [3855, 7710, 11565])
        self.assertEqual(ch["Titanium (Ore)"]["cluster"], [3, 5])
        self.assertEqual(self.d.chart("nowhere"), [])

    def test_newer_cache_wins_over_bundled(self):
        self.assertEqual(M.MiningData(self.d.cache).version >= "4.10", True)


class MiningOcrTests(unittest.TestCase):
    def test_fix_digits(self):
        self.assertEqual(M.fix_digits("2.ø2 SCU"), "2.02 SCU")
        self.assertEqual(M.fix_digits("13.e8% TITANIUM (ORE)"), "13.08% TITANIUM (ORE)")
        self.assertEqual(M.fix_digits("MEDIUM"), "MEDIUM")

    def test_signature(self):
        known = lambda v: v % 2000 == 0 or v % 3855 == 0   # noqa: E731
        self.assertEqual(M.parse_signature(PING_LINES, 1918, 1510, known), 8000)
        self.assertIsNone(M.parse_signature([("18.5K", 1, 1, 9, 9), ("1,234", 900, 600, 40, 12)], 1918, 1510, known))

    def test_results_panel(self):
        r = M.parse_results(SCAN_LINES, ORES)
        self.assertEqual(r["rock"], "Titanium (Ore)")
        self.assertEqual((r["mass"], r["res"], r["inst"], r["difficulty"], r["scu"]), (7370, 27, 12.91, "Medium", 15.96))
        comp = {(c["ore"], c["pct"]): c["q"] for c in r["comp"]}
        self.assertEqual(comp[("Agricium (Ore)", 4.28)], 588)
        self.assertEqual(comp[("Titanium (Ore)", 13.08)], 794)
        self.assertEqual(comp[("Titanium (Ore)", 41.49)], 295)
        self.assertIn(("Inert Materials", 36.89), comp)
        self.assertIsNone(M.parse_results(PING_LINES, ORES))

    # 5.0: the composition beside the values, and a copy below them (positions from a real cockpit, 4K)
    SIDE = [("ARBOR MH2 MINING LASER", 1498, 1300, 196, 13), ("RESISTANCE 125 -15% -25%", 1463, 1370, 200, 12),
            ("RESULTS", 1777, 1300, 67, 13), ("SAVRILIUM (ORE)", 1773, 1337, 125, 13),
            ("MASS:", 1773, 1363, 45, 13), ("70197", 1952, 1363, 48, 13), ("RES:", 1773, 1388, 36, 13), ("+25%", 1907, 1388, 34, 11),
            ("99%", 1965, 1388, 32, 12), ("INST:", 1773, 1413, 40, 13), ("-35% 457.07", 1909, 1413, 90, 12),
            ("IMPOSSIBLE", 1842, 1437, 86, 13), ("COMP.", 2087, 1298, 47, 13), ("33.07 SCU", 2233, 1298, 77, 13),
            ("14.57%", 2081, 1378, 55, 13), ("SAVRILIUM (ORE 776", 2153, 1378, 151, 14), ("56.42%", 2081, 1398, 55, 13),
            ("SAVRILIUM (ORE 322", 2153, 1398, 151, 14), ("9.51%", 2081, 1417, 47, 13), ("GOLD (ORE)", 2153, 1417, 87, 13),
            ("553", 2277, 1417, 27, 12), ("19.47%", 2081, 1437, 55, 13), ("NERT MATERIALS", 2148, 1437, 123, 13),
            ("14.57%", 1775, 1555, 55, 13), ("SAVRILIUM (ORE 776", 1848, 1555, 148, 14), ("9.51%", 1775, 1593, 47, 13),
            ("GOLD (ORE) 553", 1848, 1593, 148, 13), ("CARGO 0.00 / 96.00 SCU", 2550, 1272, 233, 14)]
    SIDE_ORES = ["Savrilium (Ore)", "Gold (Ore)", "Inert Materials", "Titanium (Ore)"]

    def test_results_with_the_composition_beside_them(self):
        want = [("Savrilium (Ore)", 14.57, 776), ("Savrilium (Ore)", 56.42, 322), ("Gold (Ore)", 9.51, 553), ("Inert Materials", 19.47, None)]
        for lines in (self.SIDE, [l for l in self.SIDE if l[0] != "COMP."]):          # also when the COMP. title isn't read
            r = M.parse_results(lines, self.SIDE_ORES)
            self.assertEqual((r["rock"], r["mass"], r["res"], r["inst"], r["difficulty"]), ("Savrilium (Ore)", 70197, 99, 457.07, "Impossible"))
            self.assertEqual([(c["ore"], c["pct"], c["q"]) for c in r["comp"]], want)
        self.assertEqual(M.parse_results(self.SIDE, self.SIDE_ORES)["scu"], 33.07)
        # nothing scanned: the panel is there, but says NO DATA
        self.assertIsNone(M.parse_results([("RESULTS", 1188, 1110, 67, 13), ("NO DATA", 1191, 1146, 55, 11)], self.SIDE_ORES))
        self.assertEqual(M.parse_cargo(self.SIDE, self.SIDE_ORES)["capacity"], 96)

    def test_results_title_misread(self):
        self.assertEqual(M.results_anchor([("RESISTANCE", 1, 1, 90, 10), ("RESWTS", 5, 6, 60, 10)])[1:3], (5, 6))
        self.assertIsNone(M.results_anchor([("RESISTANCE 125", 1, 1, 90, 10), ("RES:", 5, 6, 60, 10)]))

    def test_values_without_the_lasers_changes(self):
        for text, kind, want in (("RES: +25% 99%", "res", 99), ("RES: -75% 19", "res", 19), ("RES: +25%", "res", None),
                                 ("INST: -35% 457.07", "inst", 457.07), ("INST, 326.16", "inst", 326.16), ("INST: -53%", "inst", None), ("INST: 88.1", "inst", None), ("INST: 7", "inst", None),
                                 ("MASS: 70197 4", "mass", 70197), ("MASS: .7ø197", "mass", 70197), ("MASS:", "mass", None)):
            self.assertEqual(M._value(text, kind), want, text)

    def test_many_reads_of_one_rock(self):
        def read(mass, q, inst=489.24, pct=14.57, rest=((56.42, 322), (9.51, 553), (19.47, None))):
            comp = [{"pct": pct, "ore": "Savrilium (Ore)", "q": q}] + [{"pct": p, "ore": "Gold (Ore)", "q": x} for p, x in rest]
            return {"rock": "Savrilium (Ore)", "mass": mass, "res": None, "inst": inst, "difficulty": None, "scu": None, "comp": comp, "comps": [comp]}
        v = M.RockVotes()
        r = v.add([read(7097, 776), read(70197, 3), None, read(70197, 776)], now=0)
        self.assertEqual((r["mass"], r["comp"][0]["q"]), (70197, 776))
        self.assertEqual(v.add([read(7097, 778, 326.16)], now=1)["mass"], 70197)       # one bad frame changes nothing
        r = v.add([read(None, None, 326.16)], now=2)
        self.assertEqual((r["mass"], r["inst"], r["comp"][0]["q"]), (70197, 326.16, 776))      # instability follows the laser
        new = read(5000, 100, pct=40.0, rest=((60.0, 200),))                           # another rock: from its second frame
        self.assertEqual(v.add([new], now=3)["mass"], 70197)
        r = v.add([new], now=3.2)
        self.assertEqual((r["mass"], len(r["comp"])), (5000, 2))
        part = read(1234, 50, pct=44.96, rest=((42.26, 60),))                          # the next one, with a row missing
        v.add([part], now=3.4)
        self.assertEqual(v.add([part], now=3.5)["mass"], 1234)
        self.assertIsNone(v.add([None], now=4))
        self.assertEqual(v.add([read(900, 1, pct=40.0, rest=((60.0, 200),))], now=9000)["mass"], 900)    # long after: a new look

    def test_cargo_beside_the_laser_panel(self):
        c = M.parse_cargo(LIVE_CARGO, ORES)
        self.assertEqual((c["used"], c["capacity"]), (3.83, 32.0))
        self.assertEqual([(i["ore"], i["scu"]) for i in c["items"]],
                         [("Titanium (Ore)", 3.03), ("Inert Materials", 0.51), ("Aslarite (Raw)", 0.18),
                          ("Agricium (Ore)", 0.10)])

    def test_merge_cargo(self):
        a = {"used": 3, "capacity": 32, "items": [{"ore": "Titanium (Ore)", "q": None, "scu": 3.0}]}
        b = {"used": 3, "capacity": 32, "items": [{"ore": "Titanium (Ore)", "q": 784, "scu": 3.1},
                                                 {"ore": "Agricium (Ore)", "q": None, "scu": 0.1}]}
        self.assertEqual(M.merge_cargo(a, b)["items"], [{"ore": "Titanium (Ore)", "q": 784, "scu": 3.0},
                                                        {"ore": "Agricium (Ore)", "q": None, "scu": 0.1}])

    def test_cargo_panel(self):
        c = M.parse_cargo(CARGO_LINES, ORES)
        self.assertEqual((c["used"], c["capacity"]), (2.53, 32.0))
        self.assertEqual([(i["ore"], i["scu"]) for i in c["items"]],
                         [("Titanium (Ore)", 2.02), ("Inert Materials", 0.27), ("Aslarite (Raw)", 0.13),
                          ("Agricium (Ore)", 0.10)])
        self.assertIsNone(M.parse_cargo(PING_LINES, ORES))


class OneRockOneEntry(unittest.TestCase):
    @staticmethod
    def scan(sec, mass, *comp, **more):
        return {"ts": f"2026-12-30T18:{sec // 60:02d}:{sec % 60:02d}.000Z", "place": None, "rock": "Iron (Ore)", "mass": mass, "scu": None,
                "comp": [{"ore": "Iron (Ore)", "pct": p, "q": q} for p, q in comp], **more}

    def test_misread_masses_are_not_new_rocks(self):
        with tempfile.TemporaryDirectory() as d:
            led = M.MiningLedger(Path(d) / "mining.json")
            self.assertTrue(led.add_scan(self.scan(0, 7097, (21.63, 907), (78.36, None), reads=1)))
            self.assertFalse(led.add_scan(self.scan(5, 70197, (21.83, 907), (78.36, None), reads=4)))       # one share misread too
            self.assertFalse(led.add_scan(self.scan(9, 7, (21.63, 907), (78.36, None), reads=2)))           # fewer reads: not better
            self.assertEqual([(s["mass"], s["ts"][11:19]) for s in led.scans], [(70197, "18:00:00")])
            self.assertTrue(led.add_scan(self.scan(20, 3673, (100.0, 325))))                                # pure rocks: by their mass
            self.assertFalse(led.add_scan(self.scan(22, 3873, (100.0, 325))))
            self.assertTrue(led.add_scan(self.scan(30, 2962, (100.0, 325))))
            self.assertFalse(led.add_scan(self.scan(60, 70197, (21.63, 907), (78.36, None))))               # back at the first one
            self.assertTrue(led.add_scan(self.scan(3000, 70197, (21.63, 907), (78.36, None))))              # much later
            self.assertEqual(len(led.scans), 4)

    def test_old_doubles_are_merged_once_and_kept_aside(self):
        S = self.scan
        rows = [S(0, 7, (21.63, 3), (78.36, None)), S(4, 1569, (21.63, 907), (78.36, None)), S(9, 169, (21.63, 907), (78.36, None)),
                S(12, 1569, (21.83, 907), (78.36, None)), S(40, 516, (33.55, None), (66.44, None))]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "mining.json"
            p.write_text(json.dumps({"scans": rows, "group": []}), encoding="utf-8")
            led = M.MiningLedger(p)
            self.assertEqual([(s["mass"], s["comp"][0]["pct"], s["comp"][0]["q"]) for s in led.scans], [(1569, 21.63, 907), (516, 33.55, None)])
            self.assertEqual(len(json.loads((Path(d) / "mining-before-merge.json").read_text(encoding="utf-8"))["scans"]), 5)
            self.assertEqual(M.MiningLedger.fold(led.scans), led.scans)

    def test_lost_digits(self):
        self.assertEqual(M._mass([766, 766, 3766, 756]), 3766)
        self.assertEqual(M._mass([1569] * 9 + [15690]), 1569)          # read once in ten: not the real one
        self.assertIsNone(M._mass([None]))


class ReaderRunsWithItsTab(unittest.TestCase):
    def test_reads_only_while_wanted(self):
        stop, wanted, grabs, said = threading.Event(), [False], [], []
        r = M.MiningReader(stop, lambda: True, mock.Mock(bases=[], locations={}), mock.Mock(), lambda: None,
                           lambda: said.append(r.status), wanted=lambda: wanted[0])
        r._ok, r.EVERY = True, 0.01
        r._grab = lambda *a: grabs.append(1) or (b"", 1, 1)
        with mock.patch.object(M, "OcrReader", return_value=mock.Mock(engine=True, lines_bgra=lambda *a: [])),                 mock.patch.object(M, "game_is_foreground", return_value=True),                 mock.patch.object(M, "find_game_window", return_value={"left": 0, "top": 0, "width": 1, "height": 1}),                 mock.patch.object(M, "mss"):
            r.start()
            try:
                time.sleep(0.15)
                self.assertEqual((len(grabs), said[-1]), (0, "paused, the Mining tab is closed"))
                wanted[0] = True
                time.sleep(0.3)
                self.assertGreater(len(grabs), 2)
                self.assertEqual(said[-1], "watching")
                wanted[0] = False
                time.sleep(0.1)
                n = len(grabs)
                time.sleep(0.1)
                self.assertEqual(len(grabs), n)
            finally:
                stop.set()
                r.join(2)


class MiningLedgerTests(unittest.TestCase):
    def test_scans_and_tally(self):
        with tempfile.TemporaryDirectory() as t:
            led = M.MiningLedger(Path(t) / "mining.json")
            rock = {"rock": "Titanium (Ore)", "mass": 7370, "place": "cru-l1",
                    "comp": [{"ore": "Titanium (Ore)", "pct": 41.49, "q": 295}]}
            self.assertTrue(led.add_scan(dict(rock, ts="a")))
            self.assertFalse(led.add_scan(dict(rock, ts="b")))       # the same rock still on screen
            self.assertTrue(led.add_scan(dict(rock, mass=5000, ts="c", comp=[{"ore": "Titanium (Ore)", "q": 505}])))
            self.assertEqual(led.tally("cru-l1"), [{"ore": "Titanium (Ore)", "rocks": 2, "avg_q": 400}])
            self.assertEqual(M.MiningLedger(Path(t) / "mining.json").recent(1)[0]["mass"], 5000)


class QuantumDestinationTests(unittest.TestCase):
    def test_destination_parsed(self):
        line = ("<2026-12-12T22:10:44.472Z> [Notice] <Player Selected Quantum Target - Local> [ItemNavigation][CL][1] | "
                "NOT AUTH | MISC_Prospector_978000000002[978000000002]|CSCItemNavigation::OnPlayerSelectedQuantumTarget|"
                "Player has selected point LOC_RR_S2_L1 as their destination, routing locally [Team_CGP4][QuantumTravel]")
        p = LineParser()
        evs = [e for e in p.feed(line) + p.flush() if e["type"] == "qt"]
        self.assertEqual(evs[0]["dest"], "LOC_RR_S2_L1")
        self.assertEqual(evs[0]["stage"], "select")


class HaulTests(unittest.TestCase):
    def cargo(self, used, **ores):
        return {"used": used, "capacity": 32.0, "items": [{"ore": k.replace("_", " "), "q": None, "scu": v} for k, v in ores.items()]}

    def test_haul_from_cargo_growth(self):
        h = M.HaulTracker()
        self.assertIsNone(h.rock({"id": "r1", "rock": "Titanium (Ore)", "place": "cru-l1", "place_name": "CRU L1",
                                  "comp": [["Titanium Ore", 13.08, 784], ["Titanium Ore", 41.49, 295],
                                           ["Inert Materials", 36.89, None]]}))
        h.cargo(self.cargo(0.0), now=100)
        h.cargo(self.cargo(1.0, Titanium_Ore=0.8, Inert_Materials=0.2), now=110)
        h.cargo(self.cargo(2.53, Titanium_Ore=2.02, Inert_Materials=0.27), now=120)
        self.assertIsNone(h.due(now=140))                    # still within the quiet time
        done = h.due(now=151)
        self.assertEqual((done["e"], done["scan"], done["rock"], done["scu"]), ("haul", "r1", "Titanium (Ore)", 2.53))
        self.assertEqual(done["ores"], {"Titanium Ore": 2.02, "Inert Materials": 0.27})
        self.assertEqual((done["q"], done["hq_ore"], done["hq"], done["hq_scu"]), (784, "Titanium Ore", True, 2.02))
        self.assertIsNone(h.due(now=500))

    def test_unload_only_resets_and_next_rock_closes(self):
        h = M.HaulTracker()
        h.rock({"id": "r1", "rock": "Iron (Ore)"})
        h.cargo(self.cargo(10.0), now=1)
        h.cargo(self.cargo(0.0), now=2)                      # sold / unloaded: not mined
        h.cargo(self.cargo(1.5, Iron_Ore=1.5), now=3)
        done = h.rock({"id": "r2", "rock": "Copper (Ore)"})  # scanning the next rock closes this one
        self.assertEqual((done["scan"], done["scu"]), ("r1", 1.5))
        self.assertIsNone(h.close())                         # r2: nothing mined yet

    def test_row_missed_by_one_read_isnt_mined_again(self):
        h = M.HaulTracker()
        h.rock({"id": "r1", "rock": "Titanium (Ore)"})
        h.cargo(self.cargo(3.0, Titanium=2.5, Agricium=0.5), now=1)
        h.cargo(self.cargo(3.2, Titanium=2.7), now=2)              # Agricium's row missed this time
        h.cargo(self.cargo(3.4, Titanium=2.9, Agricium=0.5), now=3)
        done = h.close()
        self.assertEqual(done["scu"], 0.4)
        self.assertEqual(done["ores"], {"Titanium": 0.4})

    def test_misread_jump_ignored(self):
        h = M.HaulTracker()
        h.cargo(self.cargo(1.0), now=1)
        h.cargo(self.cargo(900.0), now=2)                    # more than the hold can carry
        self.assertIsNone(h.due(now=100))


class GroupRecordTests(unittest.TestCase):
    def test_clean_record(self):
        r = M.clean_record({"k": "mine", "e": "scan", "id": "Bob-scan-1", "ts": "2026-12-12T22:00:00.000Z",
                            "place": "cru-l1", "rock": "Titanium (Ore)", "mass": 7370, "scu": 15.96,
                            "comp": [["Titanium (Ore)", 41.49, 295], "junk", ["Inert Materials", 36.89, None]],
                            "evil": "x" * 9999}, "Bob")
        self.assertEqual(r["player"], "Bob")
        self.assertEqual(r["comp"], [["Titanium (Ore)", 41.49, 295.0], ["Inert Materials", 36.89, None]])
        self.assertNotIn("evil", r)
        self.assertIsNone(M.clean_record({"e": "hack", "id": "x", "ts": "t"}, "Bob"))
        self.assertIsNone(M.clean_record({"e": "scan", "ts": "t"}, "Bob"))       # no id
        h = M.clean_record({"e": "haul", "id": "Bob-haul-1", "ts": "2026-12-12T22:05:00.000Z", "scu": "2.5",
                            "ores": {"Titanium (Ore)": 2.0, "Bad": -5, "Inert Materials": "0.5"}}, "Bob")
        self.assertEqual(h["ores"], {"Titanium (Ore)": 2.0, "Inert Materials": 0.5})
        self.assertEqual(h["scu"], 2.5)

    def test_group_tally_and_csv(self):
        with tempfile.TemporaryDirectory() as t:
            led = M.MiningLedger(Path(t) / "mining.json")
            recs = [
                {"id": "A-scan-1", "player": "Alice", "e": "scan", "ts": "2026-12-12T22:00:00.000Z", "rock": "Titanium (Ore)"},
                {"id": "A-haul-1", "player": "Alice", "e": "haul", "ts": "2026-12-12T22:05:00.000Z", "rock": "Titanium (Ore)",
                 "scu": 12.5, "ores": {"Titanium (Ore)": 9.0, "Inert Materials": 3.5},
                 "q": 784, "hq_ore": "Titanium (Ore)", "hq": True, "hq_scu": 9.0, "place_name": "CRU L1"},
                {"id": "B-haul-1", "player": "Bob", "e": "haul", "ts": "2026-12-12T22:06:00.000Z", "rock": "Iron (Ore)",
                 "scu": 4.0, "ores": {"Iron (Ore)": 4.0}, "q": 420, "hq_ore": "Iron (Ore)", "hq": False, "hq_scu": 4.0},
                {"id": "B-haul-0", "player": "Bob", "e": "haul", "ts": "2026-12-11T10:00:00.000Z", "scu": 99, "ores": {"Iron (Ore)": 99}},
            ]
            for r in recs:
                self.assertTrue(led.add_group(r))
            self.assertFalse(led.add_group(dict(recs[1])))      # a re-send
            g = led.group_tally("2026-12-12T00:00:00")
            self.assertEqual([(p["player"], p["rocks"], p["hq_scu"], p["scu"]) for p in g["players"]],
                             [("Alice", 1, 9.0, 12.5), ("Bob", 0, 0.0, 4.0)])
            self.assertEqual(g["ores"], {"Titanium (Ore)": 9.0, "Inert Materials": 3.5, "Iron (Ore)": 4.0})
            self.assertEqual((g["scu"], g["rocks"], g["hq_scu"], g["count"]), (16.5, 1, 9.0, 1))
            self.assertEqual([r["id"] for r in g["log"]], ["A-haul-1"])       # only the quality 700+ rock
            g4 = led.group_tally("2026-12-12T00:00:00", 400)                  # a lower cutoff counts Bob's rock too
            self.assertEqual((g4["rocks"], g4["hq_scu"], g4["min_q"]), (2, 13.0, 400))
            self.assertEqual(led.group_tally("2026-12-12T00:00:00", 800)["rocks"], 0)
            self.assertEqual(len(led.group_csv("2026-12-12T00:00:00", 400).strip().splitlines()), 3)
            csv = led.group_csv("2026-12-12T00:00:00").strip().splitlines()
            self.assertEqual(len(csv), 2)
            self.assertIn('"Alice","CRU L1","Titanium (Ore)","Titanium (Ore)","784","9.0","12.5"', csv[1])
            self.assertEqual(len(led.own_group("Bob", "2026-12-12")), 1)
            self.assertEqual(len(M.MiningLedger(Path(t) / "mining.json").group), 4)


class GroupShareStateTests(unittest.TestCase):
    def test_remote_record_reaches_ledger_and_feed(self):
        import time as _t
        from app.config import JsonFile, Settings
        from app.servers import ServerHistory
        from app.session_store import SessionStore
        from app.state import AppState
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            store = SessionStore(root)
            st = AppState(Settings(root / "settings.json"), store, JsonFile(root / "contacts.json"),
                          ServerHistory(root / "server_history.json"))
            led = M.MiningLedger(root / "mining.json")
            st.mining_remote = lambda peer, p: (lambda r: r if r and led.add_group(r) else None)(M.clean_record(p, peer))
            now = _t.strftime("%Y-%m-%dT%H:%M:%S", _t.gmtime()) + ".000Z"
            msg = {"k": "mine", "e": "haul", "id": "Bob-haul-x", "ts": now, "rock": "Titanium (Ore)", "scu": 3.2,
                   "place_name": "CRU L1", "ores": {"Titanium (Ore)": 2.9, "Inert Materials": 0.3},
                   "q": 784, "hq_ore": "Titanium (Ore)", "hq_scu": 2.9}
            low = dict(msg, id="Bob-haul-low", q=300)
            st.apply_remote("Bob", msg)
            st.apply_remote("Bob", msg)                         # the same message from a second relay
            self.assertEqual(len(led.group), 1)
            feed = [f["title"] for f in st.feed if f.get("kind") == "party_mining"]
            self.assertEqual(feed, ["Bob mined a quality 784 Titanium (Ore) rock at CRU L1: 2.9 SCU of it (3.2 SCU in all)"])
            st.apply_remote("Bob", low)                         # counted in the tally, but not announced
            self.assertEqual(len(led.group), 2)
            self.assertFalse(led.group[-1]["hq"])
            self.assertEqual(len([f for f in st.feed if f.get("kind") == "party_mining"]), 1)
            st.share_mining({"k": "mine", "e": "scan", "id": "me-1"})
            self.assertEqual(st.take_outbox()[-1]["id"], "me-1")
            st.party_event("member_online", "Bob", {})
            self.assertTrue(st.mining_resend)
            store.close()


if __name__ == "__main__":
    unittest.main()
