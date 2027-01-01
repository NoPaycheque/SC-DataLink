"""The Shipyard tab (app/shipyard.py, app/static/shipyard.js): the bundled data, its daily refresh, saved builds,
and that it stays a display on community data. Names in the made-up records are made up."""
import io
import json
import re
import shutil
import subprocess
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
        self.assertTrue(DATA_URL.startswith("https://raw.githubusercontent.com/NoPaycheque/DataLink/"))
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


class SuggestionTests(unittest.TestCase):
    """app/static/suggest.js on a small made-up catalogue: what it offers, what it leaves alone."""
    SCRIPT = """
const { suggest, source } = await import(process.argv[1]);
const gun = (n, dps, x = {}) => ({ k: "gun", n, s: 3, dps, dmg: { energy: 10 }, rng: 2000, spd: 1000, pw: 0.5, wt: "Laser Repeater", ...x });
const items = {
  STOCK: gun("Stock Gun", 100), GOOD: gun("Good Gun", 200), CRAFT: gun("Crafted Gun", 260), FAST: gun("Fast Gun", 210, { spd: 1500 }),
  EVENT: gun("Event Gun", 900), BOSS: gun("Good Gun (Boss)", 900), EMP: gun("Ion Gun", 900, { dmg: { distortion: 10 } }), CLOSE: gun("Close Gun", 300, { rng: 700 }),
  SH1: { k: "shield", n: "Shield 1", s: 1, hp: 1000, regen: 100, pw: 2, pr: [1, 2] }, SH2: { k: "shield", n: "Shield 2", s: 1, hp: 2000, regen: 200, pw: 2, pr: [1, 2] },
  PP: { k: "power", n: "Plant", s: 1, gen: 20 } };
const prev = Object.fromEntries(["STOCK", "GOOD", "FAST", "BOSS", "EMP", "CLOSE", "SH1", "SH2"].map((c) => [c, { aUEC: 100 }]));
const slot = (id, k, i, x = {}) => ({ id, k, g: k === "gun" ? "Pilot" : "Components", l: id, s: k === "gun" ? [3, 3] : [1, 1], i, ...x });
const ship = { n: "T", pwr: { guns: 10, shields: 2, own: {} }, slots: [slot("g1", "gun", "STOCK"), slot("g2", "gun", "STOCK"), slot("nose", "gun", "STOCK", { lock: 1 }),
  slot("s1", "shield", "SH1"), slot("s2", "shield", "SH1"), slot("s3", "shield", "SH1"), slot("p", "power", "PP")] };
const stock = Object.fromEntries(ship.slots.map((s) => [s.id, s.i]));
const run = (fit, kept, shopOnly = false, goal = "fight") => { const r = suggest({ ship, items, fit: { ...stock, ...fit }, stock, kept: new Set(kept), goal, shopOnly,
  options: (sl) => Object.keys(items).filter((c) => items[c].k === sl.k), source: (c) => source(c, items[c], prev, new Set(["craft"])) });
  return { steps: r.steps.map((s) => [s.slots.map((x) => x.id).join(), s.to]), fit: r.fit }; };
const any = run({}, []);
const mi = { ...items, RK: { k: "rack", n: "Rack", s: 2, mc: 2, ms: 2 }, CS: { k: "missile", n: "Size", s: 2, dmg: 4000, sig: "CrossSection" }, IR: { k: "missile", n: "Heat", s: 2, dmg: 3000, sig: "Infrared" },
  COOLER: { k: "cooler", n: "C", s: 1, cool: 40, ir: 8000, em: 1000, pw: 2, pr: [1, 2] }, CALM: { k: "cooler", n: "Calm", s: 1, cool: 40, ir: 3000, em: 300, pw: 2, pr: [1, 2] } };
const s2 = { n: "M", pwr: { guns: 10, shields: 2, own: {} }, slots: [slot("r", "rack", "RK", { s: [2, 2], mi: "CS" }), slot("c", "cooler", "COOLER"), slot("s1", "shield", "SH1"), slot("p", "power", "PP")] };
const st2 = { r: "RK", "r.missile": "CS", c: "COOLER", s1: "SH1", p: "PP" };
const two = (goal, lock) => suggest({ ship: s2, items: mi, fit: st2, stock: st2, kept: new Set(), goal, lock, shopOnly: false, source: () => ({ price: 1 }),
  options: (sl, rack) => Object.keys(mi).filter((c) => (rack ? mi[c].k === "missile" : mi[c].k === sl.k)) }).steps.map((s) => [s.to, s.missile]);
// a cooler that's too small for the player's own split, though it's fine at the built-in fight split
const big = { ...mi, SMALL: { k: "cooler", n: "Small", s: 1, cool: 12, ir: 100, em: 10, pw: 2, pr: [1, 2] }, BIG: { k: "cooler", n: "Big", s: 1, cool: 30, ir: 9000, em: 3000, pw: 2, pr: [1, 2] } };
for (const c of ["COOLER", "CALM"]) delete big[c];
const s3 = { ...s2, pwr: { guns: 10, shields: 2, own: { life: 1, flight: 6 } } }, st3 = { ...st2, c: "SMALL" };
const hot = (split, keep = []) => suggest({ ship: s3, items: big, fit: st3, stock: st3, kept: new Set(keep), goal: "fight", split, shopOnly: false, source: () => ({ price: 1 }),
  options: (sl, rack) => Object.keys(big).filter((c) => (rack ? big[c].k === "missile" : big[c].k === sl.k)) });
const own = { shield: 2, cooler: 2, flight: 6, life: 1 }, h1 = hot(own), h2 = hot(own, ["c"]);
console.log(JSON.stringify({ hotNow: h1.before.heat, hotFix: h1.steps.map((s) => s.to), hotAfter: h1.after.heat, hotKept: h2.steps.map((s) => s.to), heat: two("fight", "Infrared"), anyLock: two("fight", ""), quiet: two("quiet", ""), any: any.steps, shop: run({}, [], true).steps, keep: run({ g1: "FAST" }, ["g1"], true).steps,
  keepAll: run({}, ["g1", "g2", "s1", "s2", "s3"]).steps, done: run(any.fit, []).steps, damageFirst: run({}, [], false, "damage").steps[0], event: source("EVENT", items.EVENT, prev, new Set()) }));
"""

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_what_it_suggests(self):
        with tempfile.TemporaryDirectory() as t:
            for f in ("suggest.js", "power.js"):
                (Path(t) / f).write_bytes((STATIC / f).read_bytes())
            (Path(t) / "package.json").write_text('{"type":"module"}', encoding="utf-8")
            r = subprocess.run(["node", "--input-type=module", "-e", self.SCRIPT, (Path(t) / "suggest.js").as_uri()],
                               capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        v = json.loads(r.stdout)
        # the best gun that can be had: not the event one, the boss version, the ion gun or the short-range one; never the
        # fixed slot; and only two of three shields, as the third is a spare that never runs
        self.assertEqual(sorted(v["any"]), [["g1,g2", "CRAFT"], ["s1,s2", "SH2"]])
        self.assertEqual(sorted(v["shop"])[0], ["g1,g2", "GOOD"])      # the crafted one is out; this one matches the fixed nose gun's speed
        self.assertIn(["g2", "FAST"], v["keep"])                       # matches the speed of the gun that's kept
        self.assertEqual(v["keepAll"], [])
        self.assertEqual(v["done"], [])                                # taking it all settles: no going round in circles
        self.assertEqual(v["damageFirst"], ["g1,g2", "CRAFT"])
        self.assertIsNone(v["event"])
        need, made = v["hotNow"][:2]
        self.assertGreater(need, made)                                 # too hot at the split that's set...
        self.assertIn("BIG", v["hotFix"])                              # ...so a bigger cooler comes up, hot and loud as it is
        self.assertLessEqual(v["hotAfter"][0], v["hotAfter"][1])
        self.assertNotIn("BIG", v["hotKept"])                          # but not when the player keeps the one they have
        self.assertIn(["RK", "IR"], v["heat"])                         # the lock asked for, though it does less damage
        self.assertNotIn(["RK", "IR"], v["anyLock"])
        self.assertEqual(v["quiet"][0][0], "CALM")                     # the same cooling for less heat and EM

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_signature_adds_up_to_the_wikis_own_totals(self):
        script = """
import fs from "node:fs"; const { powerModel, signature } = await import(process.argv[1]);
const D = JSON.parse(fs.readFileSync(process.argv[2], "utf8")), out = { n: 0, em: 0, ir: 0 };
for (const s of Object.values(D.ships)) {
  if (!s.sig || s.ground || !s.slots.some((x) => x.k === "power" && D.items[x.i]) || s.slots.some((x) => x.i && !D.items[x.i])) continue;
  const m = powerModel(s, s.slots.map((x) => [x.k, D.items[x.i]])), p = {}; let used = 0;      // everything at full power but the quantum drive, as the wiki counts it
  for (const g of m.groups) if (g.k !== "qd") { p[g.k] = g.max; used += g.k === "guns" ? m.pool : g.max; }
  const r = signature(s, m, p, used), near = (a, b) => Math.abs(a - (b || 0)) <= 0.02 * (b || 1) + 5;
  out.n++; out.em += near(r.em, s.sig[1]); out.ir += near(r.ir, s.sig[0]);
}
console.log(JSON.stringify(out));"""
        with tempfile.TemporaryDirectory() as t:
            mod = Path(t) / "power.mjs"
            mod.write_bytes((STATIC / "power.js").read_bytes())
            r = subprocess.run(["node", "--input-type=module", "-e", script, mod.as_uri(), str(_bundled_path())], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        v = json.loads(r.stdout)
        self.assertGreater(v["n"], 200)
        self.assertGreater(v["em"] / v["n"], 0.95)
        self.assertGreater(v["ir"] / v["n"], 0.95)

    def test_data_has_locks_signatures_and_resistances(self):
        items = json.loads(_bundled_path().read_text(encoding="utf-8"))["items"].values()
        self.assertEqual({i["sig"] for i in items if i["k"] == "missile"}, {"Infrared", "Electromagnetic", "CrossSection"})
        for k in ("shield", "power", "cooler", "qd", "radar"):
            part = [i for i in items if i["k"] == k]
            self.assertTrue(all(i.get("em") and i.get("emp") and len(i.get("take") or []) == 3 for i in part), k)
        self.assertTrue(all(i.get("ir") for i in items if i["k"] == "cooler"))
        self.assertTrue(all(len(i.get("sres") or []) == 3 for i in items if i["k"] == "shield"))
        self.assertTrue(all(i.get("aim") for i in items if i["k"] == "radar" and i["s"] in (1, 2)))

    def test_kept_parts_are_saved_with_the_build(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "b.json").write_text(json.dumps(tiny()), encoding="utf-8")
        b = ShipBuilds(tmp / "s.json", ShipData(tmp / "none.json", tmp / "b.json"))
        self.assertEqual(b.save({"ship": "TEST_Ship", "keep": ["loadout.1", "bad key!", 5]})["build"]["keep"], ["loadout.1"])
        self.assertNotIn("keep", b.save({"ship": "TEST_Ship"})["build"])              # an older page or build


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
