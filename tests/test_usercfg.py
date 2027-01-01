"""USER.cfg editing (app/usercfg.py): only our block changes, values are checked, and Game.log tells what the game
refused. The IGNORING line is the real 4.10 format."""
import os
import tempfile
import time
import unittest
from pathlib import Path

from app import usercfg as U

PLAYER_FILE = """[Command Line Arguments]
-high
-noBenchmark

# Removes motion blur
#r_motionblur = 0
r_DisplayInfo = 2

g_language = english
"""

IGNORED = ("<{ts}> [CVARS]: [CHANGED] CXConsole::LoadConfigVar(): variable [r_FilmGrain] is marked [Not Whitelisted] "
           "with a value of [1]; config file attempting to change to [0] - IGNORING\n")


class UserCfgTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "LIVE"
        self.dir.mkdir()
        (self.dir / "USER.cfg").write_text(PLAYER_FILE, encoding="utf-8")
        self.cfg = U.UserCfg(Path(self.tmp.name) / "backups")
        self.install = {"version": "LIVE", "path": str(self.dir), "log": str(self.dir / "Game.log")}

    def tearDown(self):
        self.tmp.cleanup()

    def text(self):
        return (self.dir / "USER.cfg").read_text(encoding="utf-8")

    def test_save_keeps_the_players_lines(self):
        r = self.cfg.save(self.install, {"sys_MaxFPS": 120, "sys_MaxIdleFPS": "30", "r_MotionBlur": 0})
        self.assertTrue(r["ok"] and r["changed"])
        t = self.text()
        self.assertTrue(t.startswith("[Command Line Arguments]\n-high\n-noBenchmark\n"))   # untouched
        self.assertIn("g_language = english\n\n" + U.BEGIN + "\nsys_MaxFPS = 120\nsys_MaxIdleFPS = 30\nr_MotionBlur = 0\n"
                      + U.END + "\n", t)
        self.assertEqual(len(list((Path(self.tmp.name) / "backups").glob("*.bak"))), 1)
        # change one, drop one: the block is rewritten in place, nothing else moves
        self.cfg.save(self.install, {"sys_MaxFPS": 144, "sys_MaxIdleFPS": None})
        head, ours, custom, tail = U.split(self.text())
        self.assertEqual(ours, {"sys_MaxFPS": "144", "r_MotionBlur": "0"})
        self.assertEqual("\n".join(head).strip(), PLAYER_FILE.strip())
        self.assertEqual(self.text().count(U.BEGIN), 1)
        # remove everything: the block goes away
        self.cfg.save(self.install, {"sys_MaxFPS": None, "r_MotionBlur": None})
        self.assertNotIn(U.BEGIN, self.text())
        self.assertEqual(self.text().strip(), PLAYER_FILE.strip())

    def test_bad_values_refused(self):
        self.assertFalse(self.cfg.save(self.install, {"sys_MaxFPS": 5000})["ok"])
        self.assertFalse(self.cfg.save(self.install, {"r_MotionBlur": 7})["ok"])
        self.assertFalse(self.cfg.save(self.install, {"r_VSync": "yes"})["ok"])
        self.assertTrue(self.cfg.save(self.install, {"not_ours": 1})["ok"])          # unknown names are ignored
        self.assertEqual(self.text(), PLAYER_FILE)
        self.assertEqual(U.check("r_Sharpening", "0.25"), "0.25")

    def test_info_and_status_from_the_log(self):
        self.cfg.save(self.install, {"sys_MaxFPS": 120, "r_FilmGrain": 0, "r_DisplayInfo": 1})
        i = self.cfg.info(self.install, False)
        rows = {r["name"]: r for r in i["rows"]}
        self.assertEqual(rows["sys_MaxFPS"]["status"], "next launch")           # no game run since the write
        self.assertEqual(rows["r_DisplayInfo"]["own"], "2")                     # the player's own line sets it too
        self.assertEqual(i["legacy_lines"], ["-high", "-noBenchmark"])
        self.assertIsNone(rows["r_VSync"]["status"])
        # a game launch after the write: refused ones from the log, the rest applied
        later = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + 60))
        (self.dir / "Game.log").write_text(f"<{later}.000Z> Log started\n" + IGNORED.format(ts=later + ".1Z"),
                                           encoding="utf-8")
        rows = {r["name"]: r for r in self.cfg.info(self.install, True)["rows"]}
        self.assertEqual(rows["sys_MaxFPS"]["status"], "accepted")
        self.assertEqual(rows["r_FilmGrain"]["status"], "ignored by the game")
        # a log from a launch BEFORE the write doesn't count
        earlier = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 3600))
        (self.dir / "Game.log").write_text(f"<{earlier}.000Z> Log started\n", encoding="utf-8")
        rows = {r["name"]: r for r in self.cfg.info(self.install, False)["rows"]}
        self.assertEqual(rows["sys_MaxFPS"]["status"], "next launch")

    def test_shader_group_and_own_lines(self):
        r = self.cfg.save(self.install, {"q_Shader*": 1}, "r_Foo = 3\n; a comment\nsome.thing 0.5\n")
        self.assertTrue(r["ok"], r)
        t = self.text()
        self.assertIn("q_ShaderGeneral = 1\nq_ShaderFX = 1\n", t)
        self.assertIn(U.CUSTOM + "\nr_Foo = 3\nsome.thing = 0.5\n" + U.END, t)
        i = self.cfg.info(self.install, False)
        self.assertEqual({r["name"]: r["value"] for r in i["rows"]}["q_Shader*"], "1")
        self.assertEqual([c["line"] for c in i["custom"]], ["r_Foo = 3", "some.thing = 0.5"])
        # the own lines stay when only a control changes; refused when they clash or aren't settings
        self.cfg.save(self.install, {"r_VSync": 0})
        self.assertIn("some.thing = 0.5", self.text())
        self.assertFalse(self.cfg.save(self.install, {}, "sys_MaxFPS = 60")["ok"])
        self.assertFalse(self.cfg.save(self.install, {}, "this is just a sentence")["ok"])
        self.cfg.save(self.install, {}, "")                                       # clearing them
        self.assertNotIn(U.CUSTOM, self.text())

    def test_older_marker_wording_still_found(self):
        old = (PLAYER_FILE + "\n; ---- DataLink start (edit in its dashboard: Settings > Performance) ----\n"
               "sys_MaxFPS = 90\n" + U.END + "\n")
        (self.dir / "USER.cfg").write_text(old, encoding="utf-8")
        self.cfg.save(self.install, {"sys_MaxFPS": 100})
        self.assertEqual(self.text().count("DataLink start"), 1)
        self.assertIn("sys_MaxFPS = 100", self.text())

    def test_a_block_from_before_the_rename_is_taken_over(self):
        old = (PLAYER_FILE + "\n; ---- SC DataLink start (edit in its dashboard: Settings > Game settings) ----\n"
               "sys_MaxFPS = 90\n; ---- SC DataLink end ----\n")
        (self.dir / "USER.cfg").write_text(old, encoding="utf-8")
        self.assertEqual(U.split(old)[1], {"sys_MaxFPS": "90"})
        self.cfg.save(self.install, {"sys_MaxFPS": 100})
        self.assertNotIn("SC DataLink", self.text())
        self.assertEqual((self.text().count("DataLink start"), self.text().count("sys_MaxFPS")), (1, 1))

    def test_finds_the_file_whatever_its_case(self):
        os.rename(self.dir / "USER.cfg", self.dir / "user.cfg")
        self.assertEqual(U.cfg_path(self.dir).name, "user.cfg")
        self.assertEqual(U.cfg_path(Path(self.tmp.name)).name, "USER.cfg")       # none yet: the game's spelling

    def test_no_install(self):
        self.assertFalse(self.cfg.info(None, False)["ok"])
        self.assertFalse(self.cfg.save(None, {"sys_MaxFPS": 60})["ok"])


if __name__ == "__main__":
    unittest.main()
