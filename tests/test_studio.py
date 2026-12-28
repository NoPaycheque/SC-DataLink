"""The voice studio (app/studio.py, static/studio.js): voices, words, the render queue, shared packs, and how the engine is run.
A stand-in engine makes a tone instead of speech."""
from __future__ import annotations

import array
import io
import json
import math
import re
import tempfile
import time
import unittest
import wave
import zipfile
from pathlib import Path
from unittest import mock

from app import browsers, studio, voicefit
from app.ai import AiPack
from app.phone import PHONE_GET, PHONE_POST
from app.shipmind import could_say
from app.studio import ACTIONS, Engine, EngineError, Studio, clean_phrases, clean_text, file_for, pick_card, plausible, read_wav, tidy, write_wav
from tests.test_ship_voice import history

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / "app" / "data" / "studio_model.json").read_text(encoding="utf-8"))


def tone(secs: float, rate: int = 48000, level: int = 9000) -> array.array:
    return array.array("h", (int(level * math.sin(i / 20)) for i in range(int(secs * rate))))


class FakeEngine:
    """Writes a tone about as long as the words would take."""
    mid, pack = "x", mock.Mock(status=lambda: {"models": [], "job": None})

    def __init__(self):
        self.asked, self.fail, self.secs = [], None, None

    def ready(self):
        return True

    def say(self, text, how, out, ref, seed):
        self.asked.append((text, how, ref, seed))
        if self.fail:
            raise self.fail
        write_wav(out, 48000, tone(self.secs.pop(0) if self.secs else 0.4 + 0.06 * len(text)))

    def kill(self):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.playing = False
        self.e = FakeEngine()
        self.s = Studio(Path(self.tmp.name), MANIFEST, playing=lambda: self.playing, engine=self.e)
        self.s.start()

    def tearDown(self):
        self.s.stop()
        self.s._thread.join(3)
        self.tmp.cleanup()

    def settle(self):
        end = time.time() + 10
        while (self.s.now or not self.s.jobs.empty() or self.s.done < self.s.total) and time.time() < end:
            time.sleep(0.01)

    def voice(self, name="Iris"):
        self.s.make_takes("An older woman (British), calm")
        self.settle()
        return self.s.use_take(self.s.takes[-1]["f"], name)["id"]


class StudioTests(Base):
    def test_describe_choose_render_play(self):
        vid = self.voice()
        self.assertEqual({(t, h) for t, h, _, _ in self.e.asked}, {(studio.HELLO, "An older woman British, calm")})
        self.assertEqual(len({s for *_, s in self.e.asked}), 3)                         # three different takes
        n = self.s.render(vid)
        self.assertEqual(n, len({(t, h) for d in ACTIONS.values() for t, h in d[2]}))
        self.settle()
        self.assertTrue(all(ref and ref["wav"].name == "ref.wav" and ref["words"] == studio.HELLO and not ref["act"] for _, _, ref, _ in self.e.asked[3:]))      # always the same person
        got = self.s.lines(vid)["actions"]
        self.assertEqual(set(got), set(ACTIONS))
        self.assertEqual(self.s.render(vid), 0)
        f = self.s.file(vid, got["pull_up"][0])
        self.assertTrue(f.is_file())
        for bad in (("..", "voice.json"), (vid, "voice.json"), (vid, "../ref.wav"), ("takes", "../../x.wav"), (vid, "memory.json")):
            self.assertIsNone(self.s.file(*bad), bad)

    def test_your_own_words(self):
        vid = self.voice()
        self.s.render(vid)
        self.settle()
        old = self.s.lines(vid)["actions"]["touchdown"]
        self.s.edit(vid, phrases={"touchdown": [{"text": "(quietly) Home again.", "how": "soft (very)", "n": 0}, {"text": "Down!", "how": "", "n": 3}], "gear_up": [], "nonsense": [{"text": "x"}]})
        v = self.s.voice(vid)
        self.assertEqual(v["phrases"], {"touchdown": [{"text": "Home again.", "how": "soft very", "n": 0}, {"text": "Down!", "how": "", "n": 3}], "gear_up": []})
        self.assertIsNone(self.s.file(vid, old[0]))                                    # the old line is gone from the disk
        self.assertNotIn("gear_up", self.s.lines(vid)["actions"])
        self.assertEqual(self.s.render(vid), 2)
        self.settle()
        self.assertEqual(len(self.s.lines(vid)["actions"]["touchdown"]), 2)
        self.s.edit(vid, phrases={"touchdown": Studio.defaults()["touchdown"]})
        self.assertNotIn("touchdown", self.s.voice(vid)["phrases"])                    # back to the built-in words

    def test_acting_is_a_choice(self):
        vid = self.voice()
        self.s.render(vid)
        self.settle()
        self.s.edit(vid, act=True)
        self.assertEqual(self.s.lines(vid)["actions"], {})                             # made another way now
        self.assertGreater(self.s.render(vid), 30)
        self.settle()
        self.assertTrue(self.e.asked[-1][2]["act"])
        with zipfile.ZipFile(self.s.export(vid)) as z:
            self.assertEqual(json.loads(z.read("voice.json"))["words"], studio.HELLO)

    def test_a_bad_line_is_made_again(self):
        vid = self.voice()
        self.e.asked.clear()
        self.e.secs = [30.0, 0.01, 1.0]                                              # runs on, cut short, fine
        self.s.edit(vid, phrases={"qt_go": [{"text": "Here we go again.", "how": "", "n": 0}]})
        f = file_for("Here we go again.", "")
        self.s.render(vid, f)
        self.settle()
        self.assertEqual(len(self.e.asked), 3)
        self.assertTrue(plausible("Here we go again.", 1.0))
        self.assertTrue(self.s.file(vid, f))

    def test_an_engine_that_doesnt_work_stops_the_queue(self):
        vid = self.voice()
        self.e.fail = EngineError("no card")
        with mock.patch.object(studio.time, "sleep"), self.assertLogs("app.studio", "WARNING"):
            self.s.render(vid)
            self.settle()
        self.assertIn("no card", self.s.status()["error"])
        self.assertEqual(self.s.jobs.qsize(), 0)

    def test_memories_wait_for_the_game_and_stay_out_of_packs(self):
        vid = self.voice()
        self.playing = True
        self.s.remember(vid, [("You died here yesterday.", "dry")], "AEGS_Gladius")
        self.settle()
        self.assertEqual(self.s.lines(vid)["texts"], {})
        self.playing = False
        self.s.remember(vid, [("You died here yesterday.", "dry"), ("Again. Fine.", "dry")], "AEGS_Gladius")
        self.settle()
        self.assertEqual(set(self.s.lines(vid)["texts"]), {"You died here yesterday.", "Again. Fine."})
        with zipfile.ZipFile(self.s.export(vid)) as z:
            self.assertNotIn("died", "".join(z.namelist()) + z.read("voice.json").decode())
            self.assertNotIn(f"lines/{file_for('You died here yesterday.', 'dry')}", z.namelist())
        self.s.remember(vid, [("You died here 2 days ago.", "dry")], "AEGS_Gladius")     # yesterday is over
        self.settle()
        self.assertEqual(set(self.s.lines(vid)["texts"]), {"You died here 2 days ago."})
        self.s.edit(vid, name="New name")                                              # editing keeps them
        self.assertEqual(set(self.s.lines(vid)["texts"]), {"You died here 2 days ago."})

    def test_sharing(self):
        vid = self.voice("Iris / ../x")
        self.s.edit(vid, phrases={"touchdown": [{"text": "Home.", "how": "soft", "n": 0}]})
        self.s.render(vid)
        self.settle()
        p = self.s.export(vid)
        self.assertEqual(p.parent.name, "shared")
        p.rename(self.s.base / "from a friend.scvoice")
        self.assertEqual(len(self.s.load_packs()), 1)
        self.assertEqual(self.s.load_packs(), [])                                      # once
        new = next(v["id"] for v in self.s.voices() if v["id"] != vid)
        self.assertEqual(self.s.lines(new)["actions"].keys(), self.s.lines(vid)["actions"].keys())
        self.assertEqual(self.s.voice(new)["phrases"]["touchdown"][0]["text"], "Home.")

    def files(self):
        return {p.relative_to(self.s.base).as_posix() for p in self.s.base.rglob("*") if p.is_file()}

    def test_deleting_lines_remarks_and_voices(self):
        vid, other = self.voice(), self.voice("Rook")
        self.s.edit(vid, phrases={"touchdown": [{"text": "Home.", "how": "soft", "n": 0}]})
        for v in (vid, other):
            self.s.render(v)
        self.s.remember(vid, [("You died here yesterday.", "dry")], "AEGS_Gladius")
        self.s.remember(vid, [("Still flying.", "dry")], "DRAK_Cutter")
        self.settle()
        kept = {f for f in self.files() if other in f}
        before = self.s.storage()["voices"][vid]
        self.assertEqual(self.s.forget(vid, {"DRAK_Cutter"}), 1)                       # only the ship that uses another voice now
        self.assertEqual(set(self.s.lines(vid)["texts"]), {"Still flying."})
        self.s.delete_lines(vid)
        self.assertEqual(self.s.lines(vid)["actions"], {})
        self.assertEqual(set(self.s.lines(vid)["texts"]), {"Still flying."})
        self.assertEqual(self.s.voice(vid)["phrases"]["touchdown"][0]["text"], "Home.")     # the words stay
        self.assertLess(self.s.storage()["voices"][vid], before)
        self.s.forget(vid)
        self.assertEqual({f for f in self.files() if f"{vid}/lines" in f}, set())
        self.assertGreater(self.s.render(vid), 30)                                     # and it can all be made again
        self.settle()
        self.assertIn("touchdown", self.s.lines(vid)["actions"])
        self.s.delete(vid)
        self.assertEqual([v["id"] for v in self.s.voices()], [other])
        self.assertEqual({f for f in self.files() if f.startswith("voices/")}, kept)

    def test_deleted_while_its_being_made(self):
        for what in (lambda v: self.s.delete(v), lambda v: self.s.delete_lines(v)):
            vid, say, n = self.voice(), self.e.say, []

            def slow(text, how, out, ref, seed):
                say(text, how, out, ref, seed)
                n.append(text)
                if len(n) == 3:
                    what(vid)
            with mock.patch.object(self.e, "say", slow):
                self.s.render(vid)
                self.settle()
            self.assertEqual(len(n), 3)                                                # the rest isn't made for nothing
            self.assertEqual({f for f in self.files() if f"{vid}/lines" in f}, set())   # and nothing comes back
            self.assertIsNone(self.s.status()["error"])

    def test_leftovers_go_by_themselves(self):
        vid = self.voice()
        self.s.render(vid)
        self.settle()
        self.s.export(vid)
        good = {f for f in self.files() if not f.startswith("takes/")}
        for p in ("iris.loaded", "in-00aa11bb/ref.wav", "voices/deadbeef/lines/0123456789abcdef.wav", f"voices/{vid}/lines/0123456789abcdef.wav"):
            (self.s.base / p).parent.mkdir(parents=True, exist_ok=True)
            (self.s.base / p).write_bytes(b"x")
        self.assertGreater(self.s.storage()["clean"], 0)
        self.s.clean()
        self.assertEqual(self.files(), good)
        self.assertEqual((self.s.storage()["clean"], self.s.takes), (0, []))
        self.s.delete_shared()
        self.assertEqual(self.s.storage()["shared"], 0)
        with mock.patch.object(studio, "KEEP_TAKES", 2):
            for i in range(5):
                self.s.try_line(vid, f"Try {i}", "")
                self.settle()
        self.assertLessEqual(len(list(self.s.takes_dir.glob("*.wav"))), 3)              # tries don't pile up

    def test_a_bad_pack_adds_nothing(self):
        def pack(name, files):
            with zipfile.ZipFile(self.s.base / name, "w") as z:
                for k, v in files.items():
                    z.writestr(k, v)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000), w.writeframes(tone(1).tobytes())
        pack("a.scvoice", {"voice.json": "{}", "ref.wav": b"MZ this is a program"})
        pack("b.scvoice", {"voice.json": "{}"})
        pack("c.scvoice", {"voice.json": "[1", "ref.wav": buf.getvalue()})
        (self.s.base / "d.scvoice").write_bytes(b"not a zip")
        with self.assertLogs("app.studio", "WARNING"):
            self.assertEqual(self.s.load_packs(), [])
        self.assertEqual(self.s.voices(), [])
        for p in self.s.base.glob("*.scvoice"):
            p.unlink()
        pack("e.scvoice", {"voice.json": json.dumps({"name": "<b>Evil</b>", "phrases": {"pull_up": "x"}}), "ref.wav": buf.getvalue(), "../../out.wav": b"x", "run.exe": b"MZ", "lines/../../x.wav": b"x"})
        self.assertEqual(self.s.load_packs(), ["bEvilb"])
        names = {p.name for p in self.s.base.rglob("*") if p.is_file()}
        self.assertFalse(names & {"out.wav", "run.exe", "x.wav"})

    def test_bad_requests(self):
        for f in (lambda: self.s.make_takes("no"), lambda: self.s.use_take("x.wav", ""), lambda: self.s.edit("00000000", name="x"), lambda: self.s.render("../.."),
                  lambda: self.s.export("00000000"), lambda: self.s.try_line(self.voice(), "!!", "")):
            with self.assertRaises(ValueError):
                f()


class SoundTests(unittest.TestCase):
    def test_same_loudness_no_silence_at_the_ends(self):
        out = []
        for level in (700, 25000):
            a = array.array("h", [0] * 48000) + tone(1, level=level) + array.array("h", [0] * 48000)
            t = tidy(48000, a)
            self.assertLess(len(t) / 48000, 1.2)
            mid = t[len(t) // 4: len(t) // 2]
            out.append(math.sqrt(sum(x * x for x in mid) / len(mid)))
        self.assertLess(max(out) / min(out), 1.25)
        with self.assertRaises(ValueError):
            tidy(48000, array.array("h", [0] * 48000))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.wav"
            write_wav(p, 48000, tone(61))
            with self.assertRaises(ValueError):
                read_wav(p)

    def test_words_are_cleaned(self):
        self.assertEqual([clean_text(t) for t in ("(shout) Go!", "[a](b) c", "Fine (really).", " a\n b <x>")], ["Go!", "c", "Fine (really).", "a b x"])
        self.assertEqual(clean_phrases({"pull_up": [{"text": "..."}, 5, {"text": "Up", "n": True}]}), {"pull_up": [{"text": "Up", "how": "", "n": 0}]})
        self.assertEqual(clean_phrases("x"), {})
        for g, when, rows in ACTIONS.values():
            for t, h in rows:
                self.assertEqual((clean_text(t), studio.clean_how(h)), (t, h))


class EngineTests(unittest.TestCase):
    LIST = 'available_devices=3\nVulkan:0 "AMD Radeon(TM) Graphics" [IGPU]\nVulkan:1 "AMD Radeon RX 7900 XTX" [GPU]\nCPU:0 "Some CPU" [CPU]\n'

    def test_the_real_graphics_card_by_name(self):
        self.assertEqual(pick_card(self.LIST), "AMD Radeon RX 7900 XTX")
        self.assertEqual(pick_card(self.LIST.replace("[GPU]", "[IGPU]")), "")
        self.assertEqual(pick_card('Vulkan:0 "GeForce" [GPU]\nVulkan:1 "GeForce" [GPU]\n'), "")      # two the same: a name can't choose

    def engine(self, d):
        e = Engine(Path(d), MANIFEST)
        z = e._file(".zip")
        z.parent.mkdir(parents=True)
        with zipfile.ZipFile(z, "w") as f:
            for n in ("audiocpp_cli.exe", "ggml.dll", "LICENSE", "model_specs/voxcpm2.json", "model_specs/other.json", "audiocpp_server.exe", "../evil.dll"):
                f.writestr(n, n)
        return e

    def test_only_what_it_needs_is_unpacked(self):
        with tempfile.TemporaryDirectory() as d:
            e = self.engine(d)
            e.unpack()
            got = {p.relative_to(e.exe.parent).as_posix() for p in e.exe.parent.rglob("*") if p.is_file()}
            self.assertEqual(got, {"audiocpp_cli.exe", "ggml.dll", "LICENSE", "model_specs/voxcpm2.json", ".from"})
            self.assertFalse((Path(d) / "evil.dll").exists())

    def test_never_as_administrator(self):
        with tempfile.TemporaryDirectory() as d:
            e = self.engine(d)
            e.card = "Some Card"
            with mock.patch.object(browsers, "is_admin", lambda: True), mock.patch.object(browsers, "start_as_user", return_value=None) as start, \
                    mock.patch.object(studio.subprocess, "Popen") as popen:
                with self.assertRaisesRegex(EngineError, "normal user"):
                    e.say('Say "this" & that', "calm", Path(d) / "x.wav", None, 7)
                popen.assert_not_called()
            line = start.call_args[0][0]
            self.assertIn('--device-name "Some Card"', line)
            self.assertIn('"(calm)Say \\"this\\" & that"', line)                       # quoted, and no shell reads it
            base = Path(d) / "voices" / "00aa11bb"
            with mock.patch.object(browsers, "is_admin", lambda: True), mock.patch.object(browsers, "start_as_user", return_value=None) as start, self.assertRaises(EngineError):
                e.say(studio.HELLO, "h" * studio.MAX_DESC, base / "lines" / ("f" * 16 + ".wav"), None, 12345678)
            self.assertLess(len(start.call_args[0][0]) - len(str(e.exe)), 1024 - 260)   # Windows refuses more than 1024, however long the folder's name

    def test_stays_the_same_person(self):
        """Lead-in plus words, five takes: the one at the voice's own pitch is kept, without its lead-in."""
        rate = 16000

        def hum(hz, secs):
            return array.array("h", (int(5000 * sum(math.sin(2 * math.pi * hz * k * i / rate) / k for k in (1, 2, 3))) for i in range(int(secs * rate))))
        gap = array.array("h", [0] * (rate // 4))

        def take(hz, words=1.0, lead=0.8):
            return rate, hum(hz, lead) + gap + hum(hz, words)
        with tempfile.TemporaryDirectory() as d:
            e, ref, out = self.engine(d), Path(d) / "ref.wav", Path(d) / "out.wav"
            write_wav(ref, rate, hum(200, 2))
            asked = []

            def takes(wanted, voice):
                asked.append(wanted)
                return rounds.pop(0)
            e.unpack = lambda: None
            e._takes = takes
            voice = {"wav": ref, "words": studio.HELLO, "act": False}
            rounds = [[take(430), take(205, 1.1), take(410), (rate, hum(200, 2)), take(200, 0.3)]]      # someone else, right, someone else, no pause, words missing
            e.say("Pull up! Pull up!", "calm", out, voice, 1)
            r, a = read_wav(out)
            self.assertAlmostEqual(voicefit.pitch(r, a), 205, delta=4)
            self.assertAlmostEqual(len(a) / r, 1.15, delta=0.12)
            self.assertTrue(all(w["text"] == f"{voicefit.LEAD} Pull up! Pull up!" for w in asked[0]))      # the mood isn't read out
            rounds = [[take(430)] * 5, [take(210)] * 5]                                   # none fits: once more with other takes
            e.say("Pull up! Pull up!", "urgent", out, voice, 1)
            self.assertAlmostEqual(voicefit.pitch(*read_wav(out)), 210, delta=4)
            self.assertFalse({w["seed"] for w in asked[1]} & {w["seed"] for w in asked[2]})
            voice["act"], rounds = True, [[take(200)] * 5]
            e.say("Pull up!", "urgent", out, voice, 1)
            self.assertTrue(asked[-1][0]["text"].startswith("(urgent)"))

    def test_calm_wins_and_picks_the_slow_take(self):
        self.assertEqual([voicefit.mood(h) for h in ("concerned, amused, calm", "calm, quick", "urgent, alarmed", "friendly", "")], ["calm", "calm", "excited", "plain", "plain"])
        t = [(1000, array.array("h", [0] * n)) for n in (900, 1000, 1300)]
        with mock.patch.object(voicefit, "pitch", return_value=200):
            self.assertEqual((voicefit.choose(t, 200, "calm")[0], voicefit.choose(t, 200, "urgent")[0]), (2, 0))

    def test_downloads_are_pinned(self):
        for f in MANIFEST["models"][0]["files"]:
            self.assertTrue(f["url"].startswith(studio.SOURCES))
            self.assertRegex(f["url"], r"/download/v\d+\.\d+\.\d+/|/resolve/[0-9a-f]{40}/")
            self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$")

    def test_a_big_download_goes_on_where_it_stopped(self):
        import hashlib
        data = bytes(range(256)) * 40
        f = {"name": "m", "url": "https://x/m", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

        class Cut(io.BytesIO):
            status = 206

            def read(self, n=-1):
                b = super().read(min(n, 3000))
                if not b and self.cut:
                    raise OSError("connection lost")
                return b
        first, second = Cut(data[:6000]), Cut(data[6000:])
        first.cut, second.cut = True, False
        with tempfile.TemporaryDirectory() as d, mock.patch("app.ai.RESUME_FROM", 10), mock.patch("app.ai.time.sleep"), \
                mock.patch.object(AiPack, "_resume", side_effect=lambda url, at: second if at == 6000 else self.fail(at)):
            p = AiPack(Path(d), {"models": []}, opener=lambda url: first)
            job = {"done": 0}
            p._fetch(f, Path(d) / "m", job)
            self.assertEqual((Path(d) / "m").read_bytes(), data)
            self.assertEqual(job["done"], len(data))


class RulesTests(unittest.TestCase):
    def test_what_a_ship_could_say_is_what_it_does_say(self):
        from app.shipmind import LINES, fill, remarks
        ready = set(could_say(history(), "dry", "Captain"))
        for kind, ctx in (("board", {}), ("arrive", {"place": "Everus Harbor"}), ("close", {"hull": 18.4})):
            for line, nums in remarks(kind, history(), ctx):
                self.assertTrue({fill(t, nums, "Captain") for t in LINES[line]["dry"]} & ready, line)
        self.assertFalse([t for t in ready if "{" in t])

    def test_play_means_what_the_boxes_say(self):
        js = (ROOT / "app" / "static" / "studio.js").read_text(encoding="utf-8")
        row = js.split('<div class="st-row"', 1)[1].split("</div>`", 1)[0]
        self.assertIn('data-st="line"', row)                                           # looked up when pressed, not a file name from the last drawing
        self.assertNotIn("data-f=", row)

    def test_playing_sends_nothing(self):
        js = (ROOT / "app" / "static" / "studio.js").read_text(encoding="utf-8")
        self.assertNotIn("game_action", js)
        self.assertNotRegex(js, r"https?://")
        self.assertEqual(set(re.findall(r'"(/api/[\w_]+)', js)), {"/api/studio", "/api/studio_lines"})
        acts = set(re.findall(r': "(\w+)"', js.split("const ACT_OF = {", 1)[1].split("};", 1)[0]))
        self.assertLessEqual(acts, set(ACTIONS))
        self.assertLessEqual(set(re.findall(r'stAct\(\w*\.?\w* ?\??\s*"(\w+)"', js)), set(ACTIONS))
        self.assertNotIn("/api/studio", PHONE_GET + PHONE_POST)
        src = (ROOT / "app" / "studio.py").read_text(encoding="utf-8")
        self.assertNotRegex(src, r"\.press\(|TriggerGameAction|urlopen|import socket|nostr")


if __name__ == "__main__":
    unittest.main()
