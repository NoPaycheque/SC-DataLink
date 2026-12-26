"""The optional AI helper (app/ai.py, app/static/ai.js): pinned downloads, what the browser may load, the brief.
Values and names are made up."""
import hashlib
import io
import re
import tempfile
import unittest
from pathlib import Path

from app.ai import SOURCES, AiPack, build_brief, help_sections, load_manifest, mining_facts, search_help, session_facts
from app.server import phone_request_allowed

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
# The vendored library must stay the unmodified npm build of @mlc-ai/web-llm (the version in ai_models.json):
# npm pack @mlc-ai/web-llm@0.2.89 -> package/lib/index.js. Update both together.
WEBLLM_SHA256 = "2655840c7eb90cd8b310a3e3394a91fae30d20012fd8274e9291d688e88325b5"


def fake_pack(base, files):
    """A one-model manifest whose files are `files` {name: bytes}, served by a fake opener."""
    recs = [{"name": n, "url": SOURCES[0] + "x/" + n, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()}
            for n, b in files.items()]
    man = {"webllm": "test", "models": [{"id": "Tiny-MLC", "label": "Tiny", "lib": "tiny.wasm", "vram_mb": 1,
                                         "context": 4096, "licence": "Apache-2.0", "source": "test", "files": recs}]}
    served = dict(files)
    opener = lambda url: io.BytesIO(served[url.rsplit("/", 1)[1]])
    return AiPack(base, man, opener), served


FILES = {"mlc-chat-config.json": b"{}", "tokenizer.json": b"{\"t\":1}", "tensor-cache.json": b"[]",
         "params_shard_0.bin": b"\x00" * 3000, "tiny.wasm": b"\x00asm"}


class PinnedModelsTests(unittest.TestCase):
    def test_every_file_is_pinned_and_from_the_two_sources(self):
        man = load_manifest()
        self.assertTrue(man["models"])
        for m in man["models"]:
            self.assertEqual(m["licence"], "Apache-2.0")
            names = {f["name"] for f in m["files"]}
            self.assertTrue({"mlc-chat-config.json", "tokenizer.json", "tensor-cache.json", m["lib"]} <= names)
            for f in m["files"]:
                self.assertTrue(f["url"].startswith(SOURCES), f["url"])
                self.assertNotIn("/main/", f["url"])                  # an exact revision, not whatever is newest
                self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$")

    def test_vendored_webllm_is_the_unmodified_npm_build(self):
        data = (STATIC / "vendor" / "web-llm.js").read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), WEBLLM_SHA256)
        self.assertTrue((STATIC / "vendor" / "web-llm-LICENSE.txt").is_file())
        self.assertEqual(load_manifest()["webllm"], "0.2.89")


class AiPackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def wait(self, pack):
        for _ in range(500):
            if pack.job and pack.job["finished"]:
                return pack.job
            import time
            time.sleep(0.01)
        self.fail("download didn't finish")

    def test_download_verifies_and_then_serves_only_known_files(self):
        pack, _ = fake_pack(self.base, FILES)
        self.assertIsNone(pack.file("Tiny-MLC", "tokenizer.json"))           # nothing until it's downloaded
        self.assertTrue(pack.download("Tiny-MLC")["ok"])
        job = self.wait(pack)
        self.assertIsNone(job["error"])
        self.assertEqual(job["done"], job["total"])
        self.assertTrue(pack.installed("Tiny-MLC"))
        self.assertEqual(pack.file("Tiny-MLC", "tokenizer.json").read_bytes(), FILES["tokenizer.json"])
        for bad in ("settings.json", "../settings.json", "tokenizer.json.part"):
            self.assertIsNone(pack.file("Tiny-MLC", bad))
        self.assertIsNone(pack.file("Other-MLC", "tokenizer.json"))
        cfg = pack.engine_config("Tiny-MLC")
        self.assertEqual(cfg["model"], "/ai/Tiny-MLC/")
        self.assertTrue(cfg["integrity"]["model_lib"].startswith("sha256-"))
        self.assertTrue(pack.remove("Tiny-MLC")["ok"])
        self.assertFalse(pack.installed("Tiny-MLC"))

    def test_a_tampered_file_is_not_kept(self):
        pack, served = fake_pack(self.base, FILES)
        served["params_shard_0.bin"] = b"\x01" * 3000                        # same size, wrong bytes
        pack.download("Tiny-MLC")
        job = self.wait(pack)
        self.assertIn("checksum", job["error"])
        self.assertFalse(pack.installed("Tiny-MLC"))
        self.assertFalse(list(self.base.rglob("*.part")))
        self.assertIsNone(pack.engine_config("Tiny-MLC"))

    def test_a_manifest_pointing_elsewhere_is_refused(self):
        pack, _ = fake_pack(self.base, FILES)
        pack.models["Tiny-MLC"]["files"][0]["url"] = "https://example.com/evil.json"
        self.assertFalse(pack.download("Tiny-MLC")["ok"])
        self.assertIsNone(pack.job)


class BriefTests(unittest.TestCase):
    SNAP = {"location": {"jurisdiction": "Stanton", "armistice": True, "ship": "Drake Cutlass Black"},
            "economy": {"net": 125000, "payouts": 90000, "sold": 40000, "received": 0, "spent": 5000,
                        "contracts_done": 3, "contracts": [{"title": "Deliver cargo", "done": False}]},
            "my": {"kills": 2, "deaths": 1},
            "combat": {"deaths": [{"kind": "death", "killer": "SomePilot", "how": "ship destroyed",
                                   "ts": "2026-12-25T21:14:00Z", "nearby": [{"name": "NearbyPerson"}]}]},
            "party": {"members": [{"name": "GroupMember"}]}, "settings": {"telemetry_passphrase_set": True}}
    TELE = {"live": True, "death": {"clues": ["Drake Cutlass Black went down after energy fire on the shields"]},
            "view": {"me": {"health": 80, "oxygen": 100}, "ship": {"name": "Drake Cutlass Black", "health": 60,
                                                                   "shields": 20, "fuel_h": 40, "fuel_h_min": 12}}}

    def test_session_facts_are_only_your_own(self):
        text = "\n".join(session_facts(self.SNAP, self.TELE))
        self.assertIn("net 125,000 aUEC", text)
        self.assertIn("Died by SomePilot (ship destroyed)", text)
        self.assertIn("energy fire on the shields", text)
        self.assertIn("hull 60%", text)
        self.assertIn("about 12 min of fuel", text)
        self.assertNotIn("NearbyPerson", text)              # who was around is never given to the model
        self.assertNotIn("GroupMember", text)               # nor the group
        self.assertNotIn("passphrase", text)

    def test_help_search_finds_the_players_section(self):
        hits = search_help("How do I turn on fight clips?")
        self.assertTrue(any(h["page"] == "docs/clips.md" and "Fight clips" in h["text"] for h in hits))
        self.assertFalse(any("developer" in s["title"].lower() for s in help_sections()))

    def test_mining_questions_use_the_ore_finder(self):
        class Data:
            def ores(self):
                return ["Quantainium (Raw)", "Gold"]

            def find_ore(self, ore, group, limit):
                if ore.startswith("Quant") and group == "Ship Mining":
                    return [{"name": "Place A", "system": "Stanton", "main": 12.5, "q": 900}]
                return []
        lines = mining_facts("where can I mine quantainium?", Data())
        self.assertEqual(len(lines), 1)
        self.assertIn("Place A (Stanton, 12.5% of rocks mostly quantainium", lines[0])
        self.assertEqual(mining_facts("how do I pair my phone", Data()), [])
        brief = build_brief("where can I mine quantainium?", self.SNAP, self.TELE, mining_data=Data())
        self.assertIn("Place A", brief["notes"])
        self.assertLess(len(brief["system"] + brief["notes"]), 6500)


class StaysOnThePcTests(unittest.TestCase):
    def test_ask_tab_script_sends_nothing_anywhere_but_this_app(self):
        js = (STATIC / "ai.js").read_text(encoding="utf-8") + (STATIC / "ai-worker.js").read_text(encoding="utf-8")
        self.assertNotRegex(js, r"https?://")                                  # no outside address
        self.assertNotIn("game_action", js)                                    # can't press anything
        self.assertNotIn("/api/settings", js)                                  # or change settings
        self.assertEqual(set(re.findall(r'"(/api/[\w_]+)"', js)), {"/api/ai", "/api/ai_brief"})

    def test_a_phone_cant_reach_the_model_or_the_brief(self):
        h = {"Host": "192.168.1.5:3970", "Content-Type": "application/json"}
        self.assertFalse(phone_request_allowed("GET", "/ai/Tiny-MLC/resolve/main/tokenizer.json", h, "192.168.1.5:3970"))
        self.assertFalse(phone_request_allowed("POST", "/api/ai_brief", h, "192.168.1.5:3970"))
        self.assertFalse(phone_request_allowed("POST", "/api/ai", h, "192.168.1.5:3970"))


if __name__ == "__main__":
    unittest.main()
