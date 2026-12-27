"""The Shipyard tab (app/shipyard.py, app/static/shipyard.js): the bundled data, its daily refresh, saved builds,
and that it stays a display on community data. Names in the made-up records are made up."""
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from app.server import phone_request_allowed
from app.shipyard import DATA_URL, ShipBuilds, ShipData, _bundled_path, data_behind, release_of

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"


def tiny(version="4.0.0-LIVE.1", built="2026-01-01"):
    return {"game_version": version, "built": built,
            "ships": {"TEST_Ship": {"n": "Test Ship", "m": "Maker", "slots": [
                {"id": "loadout.1.loadout.0", "g": "Pilot", "l": "Nose", "k": "gun", "s": [3, 3], "i": "GUN_A"}]}},
            "items": {"GUN_A": {"k": "gun", "n": "Gun A", "s": 3, "dps": 500, "alpha": 40}}}


class Opener:
    def __init__(self, body: bytes):
        self.body, self.urls = body, []

    def __call__(self, req, timeout=None):
        self.urls.append(req.full_url)
        return io.BytesIO(self.body)


class BundledDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = json.loads(_bundled_path().read_text(encoding="utf-8"))

    def test_has_ships_and_parts_from_the_wiki(self):
        self.assertEqual(self.d["source"], "api.star-citizen.wiki")
        self.assertGreater(len(self.d["ships"]), 150)
        kinds = {it["k"] for it in self.d["items"].values()}
        self.assertTrue({"gun", "missile", "rack", "shield", "power", "cooler", "qd"} <= kinds)

    def test_every_slot_is_sane_and_its_stock_part_is_known(self):
        items = self.d["items"]
        unknown = set()
        for cls, s in self.d["ships"].items():
            ids = [sl["id"] for sl in s.get("slots", [])]
            self.assertEqual(len(ids), len(set(ids)), cls)
            for sl in s.get("slots", []):
                self.assertIn(sl["k"], ("gun", "rack", "shield", "power", "cooler", "qd", "radar"))
                self.assertLessEqual(sl["s"][0], sl["s"][1])
                if sl.get("i") and sl["i"] not in items:
                    unknown.add(sl["i"])
        self.assertLess(len(unknown), 15)       # a few bespoke parts are missing from the wiki's item lists (9 in 4.10.3)

    def test_a_well_known_ship_adds_up(self):
        cut = self.d["ships"]["DRAK_Cutlass_Black"]
        self.assertEqual(cut["n"], "Cutlass Black")
        guns = [sl for sl in cut["slots"] if sl["k"] == "gun" and sl["g"] == "Pilot"]
        self.assertEqual(len(guns), 4)
        dps = sum(self.d["items"][sl["i"]]["dps"] for sl in guns)
        self.assertAlmostEqual(dps, cut["dps"]["pilot"], delta=cut["dps"]["pilot"] * 0.02)   # the wiki's own total


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bundled = self.tmp / "bundled.json"
        self.bundled.write_text(json.dumps(tiny()), encoding="utf-8")

    def test_takes_a_newer_file_from_this_projects_github_only(self):
        op = Opener(json.dumps(tiny("4.1.0-LIVE.2")).encode())
        d = ShipData(self.tmp / "cache.json", self.bundled, opener=op)
        self.assertTrue(d.refresh())
        self.assertEqual(op.urls, [DATA_URL])
        self.assertTrue(DATA_URL.startswith("https://raw.githubusercontent.com/NoPaycheque/SC-DataLink/"))
        self.assertEqual(d.version, "4.1.0-LIVE.2")
        self.assertEqual(ShipData(self.tmp / "cache.json", self.bundled).version, "4.1.0-LIVE.2")   # kept
        self.assertFalse(d.refresh())                                  # not again the same day
        self.assertEqual(len(op.urls), 1)

    def test_ignores_an_older_or_broken_file(self):
        d = ShipData(self.tmp / "cache.json", self.bundled, opener=Opener(json.dumps(tiny("3.0.0")).encode()))
        self.assertFalse(d.refresh())
        self.assertEqual(d.version, "4.0.0-LIVE.1")
        d = ShipData(self.tmp / "c2.json", self.bundled, opener=Opener(b'{"ships": []}'))
        self.assertFalse(d.refresh())
        self.assertEqual(d.version, "4.0.0-LIVE.1")


class GameNewerTests(unittest.TestCase):
    def test_says_when_the_game_is_a_newer_patch(self):
        self.assertEqual(release_of("4.10.3-LIVE.13165946"), (4, 10, 3))
        self.assertEqual(data_behind("4.10.3-LIVE.13165946", "sc-alpha-5.0.0"), "5.0")
        self.assertEqual(data_behind("4.10.3-LIVE.1", "", "5.0.205.33738"), "5.0")      # FileVersion when no Branch
        self.assertEqual(data_behind("4.9.0", "sc-alpha-4.10.0"), "4.10")              # numbers, not text
        self.assertIsNone(data_behind("5.0.1-LIVE.2", "sc-alpha-5.0.0"))               # same patch
        self.assertIsNone(data_behind("5.0.0", "sc-alpha-4.10.0"))                     # PTU data on LIVE: not behind
        self.assertIsNone(data_behind("?", ""))

    def test_a_newer_release_wins_over_text_order(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "b.json").write_text(json.dumps(tiny("4.9.0")), encoding="utf-8")
        (tmp / "c.json").write_text(json.dumps(tiny("4.10.0")), encoding="utf-8")
        self.assertEqual(ShipData(tmp / "c.json", tmp / "b.json").version, "4.10.0")


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "b.json").write_text(json.dumps(tiny()), encoding="utf-8")
        self.data = ShipData(self.tmp / "none.json", self.tmp / "b.json")
        self.builds = ShipBuilds(self.tmp / "ship_builds.json", self.data)

    def test_save_cleans_and_keeps_on_disk(self):
        r = self.builds.save({"name": "  Brawler\n build ", "ship": "TEST_Ship",
                              "slots": {"loadout.1.loadout.0": "GUN_A", "bad key!": "x", "ok": "<script>"}})
        self.assertTrue(r["ok"])
        b = r["build"]
        self.assertEqual(b["name"], "Brawler build")
        self.assertEqual(b["slots"], {"loadout.1.loadout.0": "GUN_A"})
        again = ShipBuilds(self.tmp / "ship_builds.json", self.data).list()
        self.assertEqual([x["id"] for x in again], [b["id"]])
        r2 = self.builds.save({**b, "name": "Renamed"})                # same id: replaced, not added
        self.assertEqual(len(self.builds.list()), 1)
        self.assertEqual(r2["build"]["name"], "Renamed")
        self.builds.delete(b["id"])
        self.assertEqual(self.builds.list(), [])

    def test_unknown_ship_is_refused(self):
        self.assertFalse(self.builds.save({"name": "x", "ship": "NOPE", "slots": {}})["ok"])
        self.assertFalse(self.builds.save("not a dict")["ok"])


class StaysADisplayTests(unittest.TestCase):
    def test_tab_script_talks_only_to_this_app_and_never_to_the_game(self):
        js = (STATIC / "shipyard.js").read_text(encoding="utf-8")
        self.assertNotRegex(js, r"https?://")
        self.assertNotIn("game_action", js)
        self.assertEqual(set(re.findall(r'"(/api/[\w_]+)"', js)), {"/api/ships_data", "/api/ships_info", "/api/ship_builds"})

    def test_no_game_files_are_read(self):
        for f in (ROOT / "app" / "shipyard.py", ROOT / "tools" / "update_ship_data.py"):
            src = f.read_text(encoding="utf-8").lower()
            for bad in ("data.p4k", "starcitizen\\live", "roberts space industries\\", "unp4k", "erkul"):
                self.assertNotIn(bad, src, f.name)

    def test_routes_are_in_the_right_handlers(self):
        src = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        get_part, post_part = src.split("def do_POST", 1)
        post_part = post_part.split("def phone_request_allowed", 1)[0]
        self.assertIn('"/api/ships_data"', get_part)
        self.assertIn('"/api/ships_info"', get_part)
        self.assertIn('"/api/ship_builds"', post_part)
        self.assertNotIn('"/api/ship_builds"', get_part)

    def test_a_phone_cant_reach_the_shipyard(self):
        h = {"Host": "192.168.1.5:3970", "Content-Type": "application/json"}
        self.assertFalse(phone_request_allowed("GET", "/api/ships_data", h, "192.168.1.5:3970"))
        self.assertFalse(phone_request_allowed("GET", "/api/ships_info", h, "192.168.1.5:3970"))
        self.assertFalse(phone_request_allowed("POST", "/api/ship_builds", h, "192.168.1.5:3970"))


if __name__ == "__main__":
    unittest.main()
