"""The ship that remembers you (app/shipmind.py, static/shipvoice.js), your ghost and flight school (app/school.py), and
dead drops (app/drops.py). Names and places in the made-up records are made up or the game's own."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from app import drops, landings, shipmind
from app.features import VOICE_SOURCES
from app.phone import PHONE_GET, PHONE_POST
from app.school import DRILLS, School, compare, ghost_of, medal, since
from app.shipmind import LINES, VOICES, ShipMind, ago, clean_voice, default_voice, facts, fill, money, remarks

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"
NOW = 1_800_000_000.0
DAY = 86400


def iso(t):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def history(**kw):
    ships = [{"class": "DRAK_Cutlass_Black", "ship": "Drake Cutlass Black", "sessions": 9, "hours": 31.2, "lost": 3, "kills": 4, "last": iso(NOW - 20 * DAY)}]
    deaths = [{"ts": iso(NOW - 12 * DAY), "ship": "Cutlass Black", "place": "Everus Harbor"}, {"ts": iso(NOW - 2 * DAY), "ship": "Gladius", "place": "Grim HEX"}]
    a = {"old_ships": ships, "deaths": deaths, "places": [("Everus Harbor", 14), ("Grim HEX", 2)], "worth": [{"ship": "Drake Cutlass Black", "net": 1_400_000}], "landings": [], **kw}
    return facts("DRAK_Cutlass_Black", "Drake Cutlass Black", NOW, a["old_ships"], a["deaths"], a["places"], a["worth"], a["landings"])


class MemoryTests(unittest.TestCase):
    def test_only_says_what_happened(self):
        kinds = dict(remarks("board", history(), {}))
        self.assertEqual(kinds, {"long": {"days": 20}, "lost": {"n": 3}, "hours": {"hours": 31}, "kills": {"n": 4}, "earn": {"money": "1.4 million"}})
        self.assertEqual(remarks("board", history(old_ships=[]), {}), [("first", {})])
        d = dict(remarks("arrive", history(), {"place": "Everus Harbor"}))
        self.assertEqual(d, {"died_here": {"place": "Everus Harbor", "ago": "12 days ago"}, "regular": {"place": "Everus Harbor", "n": 14}})
        self.assertEqual(remarks("arrive", history(), {"place": "Grim HEX"}), [])           # you died there in another ship: not its memory
        self.assertEqual(remarks("arrive", history(), {"place": "Area18"}), [])
        lands = [{"ship_class": "DRAK_Cutlass_Black", "sink": s} for s in (2.0, 1.5, 3.0, 0.6)]
        self.assertEqual(remarks("landing", history(landings=lands), {"sink": 0.6, "grade": "S"}), [("landing_best", {"sink": 0.6})])
        self.assertEqual(remarks("landing", history(landings=lands[:2]), {"sink": 1.5, "grade": "A"}), [])      # too few to call it a record

    def test_every_line_fills_in(self):
        nums = {"n": 3, "days": 41, "hours": 86, "money": "2 million", "place": "Everus Harbor", "ago": "yesterday", "sink": 0.6, "hull": 18}
        for kind, who in LINES.items():
            self.assertEqual(set(who), set(shipmind.PERSONAS), kind)
            self.assertIn(kind, shipmind.WORTH)
            for lines in who.values():
                self.assertGreaterEqual(len(lines), 2)
                for t in lines:
                    self.assertNotRegex(fill(t, nums, "Captain"), r"[{}]")
        self.assertIn("22nd", fill("{n}th outing", {"n": 22}, ""))
        self.assertIn("13th", fill("{n}th outing", {"n": 13}, ""))
        self.assertEqual((ago(0.2), ago(1.1), ago(12), ago(90), money(-54_300), money(2_000_000)), ("today", "yesterday", "12 days ago", "3 months ago", "54 thousand", "2 million"))

    def mind(self, d, **cfg):
        said, ran = [], []
        c = {"on": True, "how": "chatty", "you": "Captain", "voices": {}, **cfg}
        m = ShipMind(Path(d) / "m.json", lambda cls, name: history(), said.append, lambda: c)
        return m, said

    @staticmethod
    def settle():
        for t in threading.enumerate():
            if t.name == "ship-mind":
                t.join(3)

    def view(self, **sh):
        return {"ship": {"class": "DRAK_Cutlass_Black", "name": "Drake Cutlass Black", "health": 100, "shields": 100, "landed": True, **sh}, "me": {"where": ["Stanton", "Everus Harbor"]}}

    def test_greets_once_then_waits(self):
        with tempfile.TemporaryDirectory() as d:
            m, said = self.mind(d)
            for i in range(40):
                m.feed(NOW + i, self.view())
                self.settle()
            self.assertEqual([s["kind"] for s in said], ["long"])
            self.assertIn("20 days", said[0]["text"])

    def test_quiet_in_a_fight_and_near_the_ground(self):
        with tempfile.TemporaryDirectory() as d:
            m, said = self.mind(d)
            for i in range(60):
                m.feed(NOW + i, self.view(landed=False, shields=100 - i))        # shields falling all the time
            for i in range(60, 120):
                m.feed(NOW + i, self.view(landed=False, shields=40, ralt=60))    # calm, but on approach
            self.settle()
            self.assertEqual(said, [])
            for i in range(120, 130):
                m.feed(NOW + i, self.view(landed=False, shields=40, ralt=900))
            self.settle()
            self.assertEqual(len(said), 1)

    def test_a_close_call_is_told_once(self):
        with tempfile.TemporaryDirectory() as d:
            m, said = self.mind(d)
            for i in range(10):
                m.feed(NOW + i, self.view())
                self.settle()
            for i in range(300, 304):
                m.feed(NOW + i, self.view(landed=False, health=100 - (i - 299) * 20))
            for i in range(304, 900):
                m.feed(NOW + i, self.view(landed=False, health=20))
                self.settle()
            self.assertEqual([s["kind"] for s in said], ["long", "close"])
            self.assertIn("20 percent", said[1]["text"].replace("20%", "20 percent"))

    def test_off_says_nothing_and_a_line_isnt_repeated(self):
        with tempfile.TemporaryDirectory() as d:
            m, said = self.mind(d, on=False)
            for i in range(30):
                m.feed(NOW + i, self.view())
            self.settle()
            self.assertEqual(said, [])
            m, said = self.mind(d)
            first = [m.choose("board", NOW + i, "DRAK_Cutlass_Black", history(), {})["text"] for i in range(10)]
            self.assertEqual(len(set(first)), 10)
            m2, _ = self.mind(d)                                                  # remembered after a restart
            self.assertNotIn((m2.choose("board", NOW + 60, "DRAK_Cutlass_Black", history(), {}) or {}).get("text"), first)


class VoiceTests(unittest.TestCase):
    def test_voices_are_cleaned(self):
        v = clean_voice("DRAK_Cutlass_Black", {"a": "../x", "mix": 900, "pace": float("nan"), "depth": -99, "fx": "<b>", "who": "warm", "name": "  <Old>  Betty\n "})
        d = default_voice("DRAK_Cutlass_Black")
        self.assertEqual((v["a"], v["mix"], v["pace"], v["depth"], v["fx"], v["who"], v["name"]), (d["a"], 100, d["pace"], -6, d["fx"], "warm", "Old Betty"))
        self.assertEqual(clean_voice("X", None), default_voice("X"))
        for cls in ("DRAK_Cutlass_Black", "ORIG_300i", "", "VNCL_Glaive"):
            self.assertEqual(clean_voice(cls, default_voice(cls)), default_voice(cls))
            d = default_voice(cls)                                                # as natural as it gets: nothing added
            self.assertEqual((d["mix"], d["pace"], d["life"], d["depth"], d["fx"]), (0, 100, 100, 0, "clean"))

    def test_the_download_is_pinned(self):
        m = json.loads((ROOT / "app" / "data" / "voice_model.json").read_text(encoding="utf-8"))["models"][0]
        names = {f["name"] for f in m["files"]}
        self.assertEqual({f"{v}.bin" for v in VOICES}, {n for n in names if n.endswith(".bin")})
        for f in m["files"]:
            self.assertTrue(f["url"].startswith(VOICE_SOURCES))
            self.assertRegex(f["url"], r"/resolve/[0-9a-f]{40}/|@\d+\.\d+\.\d+/|/misaki/[0-9a-f]{40}/")
            self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$")

    def test_vendored_runtime_is_the_unmodified_npm_build(self):
        v = STATIC / "vendor" / "ort"
        self.assertEqual({f: hashlib.sha256((v / f).read_bytes()).hexdigest()[:16] for f in ("ort.wasm.min.mjs", "ort-wasm-simd-threaded.mjs")}, ORT_HASHES)
        self.assertTrue((v / "LICENSE.txt").is_file())

    def test_nothing_goes_online_and_nothing_acts(self):
        for f in ("shipvoice.js", "voice-worker.js", "say-words.js", "melody.js", "school.js", "drops.js"):
            js = (STATIC / f).read_text(encoding="utf-8")
            self.assertNotRegex(js, r"https?://", f)
            self.assertNotIn("game_action", js, f)
        for f in ("shipmind.py", "school.py", "drops.py"):
            self.assertNotRegex((ROOT / "app" / f).read_text(encoding="utf-8"), r"\.press\(|TriggerGameAction|urlopen|import socket|nostr|from \.party", f)
        for p in ("/api/ship_voice", "/api/school", "/api/drop"):
            self.assertNotIn(p, PHONE_GET + PHONE_POST)
        cfg = (ROOT / "app" / "config.py").read_text(encoding="utf-8")
        self.assertIn('"ship_talk": False', cfg)

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_words_become_sounds_and_melody_keeps_the_voice(self):
        script = """
const W = await import(process.argv[1]), M = await import(process.argv[2]);
const g = { hello: "həlˈO", engine: "ˈɛnʤən", hobby: "hˈɑbi", destroy: "dəstɹˈY", apple: "ˈæpᵊl", H: "ˈAʧ", U: "jˈu", R: "ˈɑɹ", L: "ˈɛl", twenty: "twˈɛnti", one: "wˈʌn", first: "fˈɜɹst", fire: "fˈIəɹ", bird: "bˈɜɹd", three: "θɹˈi" };
const s = (t) => W.toSounds(t, [g, {}]);
const x = new Float32Array(48000); let ph = 0; for (let i = 0; i < x.length; i++) { ph += (150 * 2 ** (Math.sin(i / 6000) * 3 / 12)) / 24000; const p = ph % 1; x[i] = 0.4 * Math.exp(-p * 9) * Math.sin(p * 40); }
const stat = (z) => { const p = [...M.pitchTrack(z)].filter((v) => v), m = M.middle(p); return [m, Math.sqrt(p.reduce((a, v) => a + (12 * Math.log2(v / m)) ** 2, 0) / p.length)]; };
console.log(JSON.stringify({ name: s("Hurston"), ends: [s("engines"), s("hobbies"), s("destroyed"), s("Firebird")], code: s("HUR-L3"), num: W.numberWords("1284500"), ord: s("21st"), the: [s("the apple"), s("the bird")], odd: s("Zzyx<b>"), none: s("!!"),
  was: stat(x), flat: stat(M.melody(x, 0)), wide: stat(M.melody(x, 1.8)), len: M.melody(x, 1.5).length, quiet: [...M.melody(new Float32Array(5000), 2)].every((v) => v === 0) }));
"""
        with tempfile.TemporaryDirectory() as d:
            mods = []
            for f in ("say-words", "melody"):
                p = Path(d) / f"{f}.mjs"
                p.write_bytes((STATIC / f"{f}.js").read_bytes())
                mods.append(p.as_uri())
            r = subprocess.run(["node", "--input-type=module", "-e", script, *mods], capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace")[-800:])
        o = json.loads(r.stdout.decode("utf-8"))
        self.assertEqual(o["name"], "hˈɜɹstən")
        self.assertEqual(o["ends"], ["ˈɛnʤənz", "hˈɑbiz", "dəstɹˈYd", "fˈIəɹbˌɜɹd"])
        self.assertEqual(o["code"], "ˈAʧ jˈu ˈɑɹ ˈɛl θɹˈi")
        self.assertEqual(o["num"], "one million two hundred eighty four thousand five hundred")
        self.assertEqual(o["ord"], "twˈɛnti fˈɜɹst")
        self.assertEqual(o["the"], ["ði ˈæpᵊl", "ðə bˈɜɹd"])
        self.assertTrue(o["odd"])
        self.assertLess(o["flat"][1], o["was"][1] * 0.6)
        self.assertGreater(o["wide"][1], o["was"][1] * 1.3)
        self.assertLess(abs(o["flat"][0] - o["was"][0]), 8)
        self.assertEqual(o["len"], 48000)
        self.assertTrue(o["quiet"])


# The files as published on npm (onnxruntime-web 1.30.0), first 16 hex digits.
ORT_HASHES = {"ort.wasm.min.mjs": "219e6a1fc8a99382", "ort-wasm-simd-threaded.mjs": "e13f7f94fc51b4ca"}


def landing(grade="A", sink=1.5, secs=30, place="Pad", ship="Test Ship", gear=True, top=120):
    return {"ship": ship, "place": place, "grade": grade, "sink": sink, "gear": gear, "trace": [[round(-secs + secs * i / 30, 1), top * (1 - i / 30), -sink] for i in range(31)]}


class SchoolTests(unittest.TestCase):
    def test_the_ghost_is_your_best(self):
        rows = [landing("B", 3), landing("S", 0.8), landing("A", 1.2, place="Home"), landing("S", 0.1, ship="Other"), landing("S", 0.2, gear=False), {"ship": "Test Ship", "grade": "S", "sink": 0.1, "trace": []}]
        self.assertEqual(ghost_of(rows, "Test Ship")["sink"], 0.8)
        self.assertEqual(ghost_of(rows, "Test Ship", "Home")["sink"], 1.2)        # at this place, if you've been
        self.assertIsNone(ghost_of(rows, "Nobody"))
        c = compare(landing("S", 0.5, secs=24), rows[1])
        self.assertTrue(c["beat"])
        self.assertAlmostEqual(c["secs"], -6 * 100 / 120, delta=1.2)
        self.assertFalse(compare(landing("B", 3), rows[1])["beat"])
        self.assertIsNotNone(since(landing()["trace"], 100))

    def test_a_long_approach_keeps_its_last_150_m(self):
        got = []
        w = landings.LandingWatcher(got.append)
        for i in range(400):
            h = 400 - i
            w.feed(i * 0.25, {"ship": {"class": "X", "name": "Test Ship", "landed": False, "ralt": h, "vsi": -4, "speed": 4, "gear": "deployed"}})
        w.feed(100.0, {"ship": {"class": "X", "name": "Test Ship", "landed": True}, "me": {"where": ["Pad"]}})
        tr = got[0]["trace"]
        self.assertLessEqual(tr[0][1], 155)
        self.assertGreater(tr[0][1], 140)
        self.assertLessEqual(len(tr), 141)
        self.assertEqual(got[0]["ship_class"], "X")

    def test_medals(self):
        self.assertEqual([medal("feather", v) for v in (3, 2, 1, 0.5)], [0, 1, 2, 3])
        self.assertEqual([medal("hover", v) for v in (5, 15, 30, 60)], [0, 1, 2, 3])
        with tempfile.TemporaryDirectory() as d:
            got = []
            s = School(Path(d) / "s.json", got.append)
            rows = [landing("A", 1.8), landing("A", 1.6)]
            s.landing({**landing("A", 0.9, secs=20), "vs": {"beat": True}}, rows, NOW)
            self.assertEqual({(m["drill"], m["medal"]) for m in got}, {("feather", "silver"), ("express", "silver"), ("streak", "silver"), ("ghost", "bronze")})
            got.clear()
            s.landing(landing("C", 5), rows, NOW)                                  # nothing better: nothing said
            self.assertEqual(got, [])
            s2 = School(Path(d) / "s.json", got.append)
            self.assertEqual((s2.best["feather"]["value"], s2.beats), (0.9, 1))
            self.assertEqual([x["id"] for x in s2.info()], list(DRILLS))

    def test_hovering(self):
        with tempfile.TemporaryDirectory() as d:
            got = []
            s = School(Path(d) / "s.json", got.append)
            for i in range(140):
                s.feed(i * 0.25, {"ship": {"name": "Test Ship", "landed": False, "ralt": 20 + (i % 4) * 0.3, "speed": 0.4}})
            self.assertEqual([m["medal"] for m in got], ["bronze", "silver"])      # told while you're still holding
            s.feed(36, {"ship": {"name": "Test Ship", "landed": False, "ralt": 30, "speed": 6}})
            self.assertGreater(s.best["hover"]["value"], 34)
            s.feed(40, {"ship": {"name": "Test Ship", "landed": True, "ralt": 6, "speed": 0}})      # parked isn't hovering
            self.assertIsNone(s._hover)


class DropTests(unittest.TestCase):
    SPOT = {"system": "Stanton", "x": -6, "y": 9, "z": 0}

    def test_a_trail(self):
        code = drops.make([{**self.SPOT, "title": "One", "clue": "Look up", "note": "Go on"}, {**self.SPOT, "x": 4, "title": "Two", "note": "Done", "word": "Quiet One"}])
        a = drops.read(f"here you go: {code}\n")
        self.assertEqual((a["title"], a["clue"], a["x"], a["step"], a["steps"]), ("One", "Look up", -6, 1, 2))
        self.assertNotIn("note", a)                                               # not before you're there
        self.assertNotIn("next", a)
        a = drops.read(code, there=True)
        self.assertEqual(a["note"], "Go on")
        b = drops.read(a["next"])
        self.assertEqual((b["locked"], "x" in b), (True, False))
        with self.assertRaisesRegex(ValueError, "not the word"):
            drops.read(a["next"], "loud one")
        b = drops.read(a["next"], "quiet ONE!", True)
        self.assertEqual((b["title"], b["x"], b["note"], "next" in b), ("Two", 4, "Done", False))

    def test_bad_codes_are_refused(self):
        import base64
        import zlib
        good = drops.make([self.SPOT])
        bomb = "SCDROP1:" + base64.urlsafe_b64encode(zlib.compress(b'{"c":"' + b"a" * 5_000_000 + b'"}', 9)).decode()
        for bad in ("", "hello", "SCDROP1:", good[:-6], "SCDROP1:!!!!", bomb, drops._pack({"d": {"s": "Stanton", "p": [1, 2], "t": "x"}}), drops._pack({"d": {"s": "../x", "p": [1, 2, 3]}}), drops._pack([1])):
            with self.assertRaises(ValueError, msg=bad[:40]):
                drops.read(bad)
        for steps in ([], None, [{}], [{**self.SPOT, "x": float("inf")}], [self.SPOT] * 11):
            with self.assertRaises(ValueError):
                drops.make(steps)

    def test_the_spot_is_the_players_own(self):
        js = (STATIC / "drops.js").read_text(encoding="utf-8")
        self.assertNotIn("telemetry", js)                                         # a code can't carry where you are
        self.assertRegex(js, r"const dropSpot = \(\) => qp\.spot \?")
        src = (ROOT / "app" / "features.py").read_text(encoding="utf-8").split("def drop_act", 1)[1].split("\n    def ", 1)[0]
        self.assertNotRegex(src, r"telemetry|_live_view|quantum_here|party")


if __name__ == "__main__":
    unittest.main()
