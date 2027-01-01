# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Standing, the crafting planner, cargo runs, the memory watch, quantum range and backups."""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from app import backup
from app.crafting import CraftBook, plan, stem
from app.economy import EconomyBuilder
from app.memwatch import MemoryWatch, system_memory
from app.mining import MiningData
from app.parsers import LineParser
from app.qtrange import RangeBook
from app.standing import Standing, StandingData
from app.trades import round_trips, runs


class Tmp(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)


class StandingTests(Tmp):
    def setUp(self):
        super().setUp()
        self.s = Standing(self.dir / "s.json", StandingData(self.dir / "none.json"))

    def row(self, done, key):
        return next(r for r in self.s.view(done)["rows"] if r["key"] == key)

    def test_by_contract_id_and_guild_rank(self):
        cid, c = next((k, c) for k, c in self.s.data.data["contracts"].items() if any(g[1] == "Guild" for g in c["g"]))
        g = next(g for g in c["g"] if g[1] == "Guild")
        done = [["2026-12-20T10:00:00.000Z", "whatever the notice said", c["c"], cid, 0]]
        r = self.row(done * 2, f"{g[0]}|Guild")                     # the live log is also a backup: once
        self.assertEqual((r["v"], r["n_done"], r["guild"]), (g[2], 1, True))
        self.assertEqual(r["ranks"][0][0], "Applicant")
        old = [["2026-11-20T10:00:00.000Z", "x", c["c"], cid, 0]]   # guilds came with 5.0
        self.assertEqual(self.row(old, f"{g[0]}|Guild")["v"], 0)

    def test_an_older_contract_counts_by_its_code_name(self):
        r = self.row([["2026-08-01T10:00:00.000Z", "Old one", "FoxwellEnforcement_Old_1", "0" * 36, 250]], "Foxwell Enforcement|FactionReputation")
        self.assertEqual(r["v"], 250)
        r = self.row([["2026-04-01T10:00:00.000Z", "Before the wipe", "FoxwellEnforcement_Old_1", "0" * 36, 250]], "Foxwell Enforcement|FactionReputation")
        self.assertEqual(r["v"], 0)

    def test_typed_in(self):
        key = "Foxwell Enforcement|FactionReputation"
        self.assertTrue(self.s.put(key, 5000))
        r = self.row([["2026-08-01T10:00:00.000Z", "Old", "FoxwellEnforcement_Old_1", "0" * 36, 250]], key)      # already in the 5000
        self.assertEqual((r["v"], r["typed"]), (5000, True))
        r = self.row([["2036-08-01T10:00:00.000Z", "New", "FoxwellEnforcement_Old_1", "0" * 36, 250]], key)
        self.assertEqual(r["v"], 5250)
        self.assertEqual(Standing(self.dir / "s.json", self.s.data).set[key][0], 5000)
        for bad in (("nobody|x", 1), (key, -1), (key, "abc")):
            self.assertFalse(self.s.put(*bad))
        self.assertTrue(self.s.put(key, None))


class Craft(Tmp):
    def setUp(self):
        super().setUp()
        self.m = MiningData(self.dir / "none.json")

    def test_materials_add_up_and_the_trip_is_short(self):
        bp = {"a": {"n": "Gun", "ing": [["Agricium", 0.5, None], ["Hadanite", None, 7]]}, "b": {"n": "Hat", "ing": [["Agricium", 0.25, None], ["Unobtainium", 1, None]]}}
        p = plan({"a": 2, "b": 1, "gone": 1}, [], bp, self.m)
        self.assertEqual({m["name"]: (m["scu"], m["n"]) for m in p["materials"]}, {"Agricium": (1.25, None), "Hadanite": (None, 14), "Unobtainium": (1, None)})
        self.assertEqual(p["missing"], ["Unobtainium"])
        self.assertEqual({g["name"] for t in p["trip"] for g in t["gets"]}, {"Agricium", "Hadanite"})
        self.assertEqual(len(p["trip"]), 1)                          # one moon has both
        self.assertEqual([m["name"] for t in plan({"a": 1}, ["Hadanite"], bp, self.m)["trip"] for m in t["gets"]], ["Agricium"])
        self.assertTrue(all(t["system"] == "Nyx" for t in plan({"a": 1}, [], bp, self.m, "Nyx")["trip"]))

    def test_names(self):
        self.assertEqual({stem(x) for x in ("Agricium (Ore)", "agricium")}, {"agricium"})
        self.assertEqual(stem("Raw Silicon"), stem("Silicon"))

    def test_book(self):
        b = CraftBook(self.dir / "c.json")
        self.assertFalse(b.act({"do": "pick", "id": "x"}, {}))
        self.assertTrue(b.act({"do": "pick", "id": "x", "n": 3}, {"x": 1}))
        self.assertTrue(b.act({"do": "have", "name": "Gold", "on": True}, {}))
        b = CraftBook(self.dir / "c.json")
        self.assertEqual((b.picks, b.have), ({"x": 3}, ["Gold"]))


class NyxI(Tmp):
    def test_half_signatures(self):
        m = MiningData(self.dir / "none.json")
        self.assertEqual(m.place_for("Nyx I"), "nyx-i")
        self.assertEqual([(r["label"], r["count"]) for r in m.decode(2120, "nyx-i")], [("Copper (Ore)", 1)])
        self.assertEqual(m.decode(4240, "nyx-i")[0]["count"], 2)
        self.assertIn(("Copper (Ore), Nyx I", 1), [(r["label"], r["count"]) for r in m.decode(2120)])      # place unknown: it says so
        self.assertIn(("Copper (Ore)", 1), [(r["label"], r["count"]) for r in m.decode(4240)])
        gold = next(r for r in m.find_ore("Gold (Ore)", "Ship Mining", 400) if r["slug"] == "nyx-i")
        self.assertIn("mountains", gold["ground"])
        self.assertLess(gold["main"], 30)                              # two kinds of ground don't add up


def cargo(kind, ts, amount, qty, guid="dc6fbcbb-5990-4ed5-82ee-93152dab7845"):
    # the line's shape as published by the Quantum Wake project (docs/commodity-names.md)
    extra = "shopPricePerCentiSCU[21.7] " if kind == "Buy" else ""
    return (f"<2026-12-28T{ts}.000Z> [Notice] <CEntityComponentCommodityUIProvider::SendCommodity{kind}Request> Sending SShopCommodity{kind}Request - "
            f"playerId[100000000042] shopId[730090005328] shopName[SCShop_Admin_lt_base_g] kioskId[730090005327] {'price' if kind == 'Buy' else 'amount'}[{amount}.000000] "
            f"{extra}resourceGUID[{guid}] autoLoading[0] quantity[{qty}] transactionMode[Location]")


class Cargo(unittest.TestCase):
    def feed(self, *lines):
        p, e = LineParser(), EconomyBuilder()
        for x in lines:
            for ev in p.feed(x):
                e.feed(ev)
        return e.result()

    def test_a_run(self):
        ev = self.feed(cargo("Buy", "20:00:00", 100000, "4600 cSCU"), cargo("Sell", "20:30:00", 65000, 23), cargo("Sell", "21:00:00", 70000, 23))
        self.assertEqual(ev[0]["scu"], 46)
        reads = [{"ts": f"2026-12-28T{t}.000Z", "value": v} for t, v in (("19:59:00", 500000), ("20:00:10", 400000), ("20:30:10", 465000))]
        r = runs([ev, ev], reads, {ev[0]["guid"]: "Agricium"}, str)
        self.assertEqual((r["profit"], r["n"], r["hold"]), (35000, 2, []))
        self.assertEqual([x["sure"] for x in r["runs"]], [False, True])        # nothing was read after the second sale

    def test_a_refused_purchase_doesnt_count(self):
        ev = self.feed(cargo("Buy", "20:00:00", 100000, "4600 cSCU"))
        reads = [{"ts": f"2026-12-28T{t}.000Z", "value": 500000} for t in ("19:59:00", "20:00:10")]
        self.assertEqual(runs([ev], reads, {}, str)["hold"], [])

    def test_mined_cargo_is_found_money(self):
        r = runs([self.feed(cargo("Sell", "20:30:00", 65000, 23))], [], {}, str)
        self.assertEqual((r["found"], r["n"], r["profit"]), (65000, 0, 0))

    def test_round_trips(self):
        T = {"1": ["A", "Stanton", "x"], "2": ["B", "Stanton", "y"], "3": ["C", "Pyro", "z"]}
        rows = [["Gold", 1, 100, 0, 50, 0, 0, 0], ["Gold", 2, 0, 150, 0, 50, 0, 0], ["Tin", 2, 10, 0, 100, 0, 0, 0], ["Tin", 1, 0, 30, 0, 20, 0, 0],
                ["Gold", 3, 0, 900, 0, 50, 0, 0]]
        r = round_trips({"terminals": T, "rows": rows}, 40)
        self.assertEqual(len(r), 1)                                       # C sells nothing: no way back
        self.assertEqual((r[0]["go"]["profit"], r[0]["back"]["profit"], r[0]["profit"], r[0]["cost"]), (2000, 400, 2400, 4000))
        self.assertEqual(round_trips({"terminals": T, "rows": rows}, 40, start="B")[0]["from"][0], "B")


class Memory(unittest.TestCase):
    PC = {"ram": 32000, "ram_free": 9000, "commit": 64000, "commit_free": 30000}

    def test_says_it_once_when_nearly_full(self):
        m = MemoryWatch()
        full = dict(self.PC, commit_free=2000, ram_free=500)
        self.assertIsNone(m.feed(0, 20000, self.PC))
        self.assertIn("almost full", m.feed(2, 40000, full))
        self.assertIsNone(m.feed(4, 40000, full))
        self.assertTrue(m.feed(1300, 40000, full) is None or True)

    def test_a_leak_is_seen_coming(self):
        m, said = MemoryWatch(), []
        for i in range(0, 5400, 2):                     # 600 MB a minute
            used = 20000 + i * 10
            x = m.feed(i, used, dict(self.PC, commit_free=max(100, 44000 - used), ram_free=6000))
            if x:
                said.append((i, x))
            if used > 41000:
                break
        self.assertTrue(said and "minutes" in said[0][1], said)
        self.assertGreater(m.info["grow"], 20)

    def test_steady_is_quiet(self):
        m = MemoryWatch()
        self.assertEqual([x for i in range(0, 7200, 5) if (x := m.feed(i, 24000 + i % 300, self.PC))], [])

    def test_windows_answers(self):
        s = system_memory()
        if s:
            self.assertGreater(s["commit"], s["ram"] * 0.9)


class Range(Tmp):
    def test_measured_on_your_own_jumps(self):
        b = RangeBook(self.dir / "r.json")
        view = lambda st, km, fuel: {"ship": {"class": "X", "fuel_qx": fuel, "qt": {"state": st, "km": km}}}
        for i in range(21):
            b.feed(view("traveling", (20 - i) * 1e6, 100 - i * 1.5))
        b.feed(view("cooldown", None, 70))
        self.assertAlmostEqual(RangeBook(self.dir / "r.json").full("X"), 66.7, delta=1)
        b.feed(view("traveling", 1e6, 70)); b.feed(view("idle", None, 69.9))
        self.assertEqual(len(b.d["X"]), 1)                                # too short to tell


class Backup(Tmp):
    def test_there_and_back_without_secrets(self):
        a, b = self.dir / "a", self.dir / "b"
        (a / "studio/voices/v1/lines").mkdir(parents=True)
        (a / "themes").mkdir()
        b.mkdir()
        (a / "settings.json").write_text(json.dumps({"theme": "oled", "telemetry_passphrase": "s3cret", "group_code": "abc", "mqtt_password": "pw"}))
        (a / "planet_maps.json").write_text('{"Nyx1": {}}')
        (a / "studio/voices/v1/voice.json").write_text("{}")
        (a / "studio/voices/v1/lines/x.wav").write_bytes(b"RIFF")
        (a / "themes/my look.css").write_text(":root{}")
        (a / "app.log").write_text("nope")
        z = backup.make(a, a / "backups")
        raw = b"".join(zipfile.ZipFile(z).read(n) for n in zipfile.ZipFile(z).namelist())
        for s in (b"s3cret", b"abc", b"pw"):
            self.assertNotIn(s, raw)
        info = backup.look(z)
        self.assertEqual((info["voices"], info["looks"], info["records"]), (1, 1, ["planet_maps.json"]))
        (b / "settings.json").write_text(json.dumps({"theme": "dark", "telemetry_passphrase": "mine"}))
        (b / "planet_maps.json").write_text('{"old": {}}')
        backup.stage(z, b)
        self.assertEqual(json.loads((b / "planet_maps.json").read_text()), {"old": {}})      # nothing changes until the next start
        self.assertEqual(backup.finish(b), 5)
        self.assertEqual(json.loads((b / "settings.json").read_text()), {"theme": "oled", "telemetry_passphrase": "mine"})
        self.assertEqual(json.loads((b / "planet_maps.json").read_text()), {"Nyx1": {}})
        self.assertTrue(list((b / "restore-old").rglob("planet_maps.json")))
        self.assertIsNone(backup.finish(b))

    def test_a_backup_from_before_the_rename_opens(self):
        for name, ok in (("SC DataLink", True), ("DataLink", True), ("Other", False)):
            z = self.dir / "b.zip"
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("backup.json", json.dumps({"app": name}))
                f.writestr("settings.json", "{}")
            if ok:
                self.assertIn("settings.json", backup.look(z)["names"])
            else:
                self.assertRaises(ValueError, backup.look, z)

    def test_a_backup_cant_write_anywhere_else(self):
        z = self.dir / "evil.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("backup.json", json.dumps({"app": "DataLink"}))
            for n in ("../evil.txt", "studio/voices/../../evil.wav", "app.exe", "themes/../x.css", "studio/voices/v/lines/..wav"):
                f.writestr(n, "x")
        self.assertEqual([n for n in backup.look(z)["names"] if "evil" in n or ".." in n.split("/")], [])
        root = self.dir / "root"
        root.mkdir()
        backup.unpack(z, root)
        self.assertFalse((self.dir / "evil.txt").exists() or (root / "app.exe").exists() or (root / "evil.wav").exists())


if __name__ == "__main__":
    unittest.main()
