"""Star Citizen settings advice (gameperf.py): level summaries and render settings from Game.log, in the format
real 4.x logs use (numbers made up)."""
import tempfile
import unittest
from pathlib import Path

from app import gameperf

HEAD = """<2026-12-14T01:52:23.347Z> 31831MB physical memory installed, 18974MB available, 40 percent of memory in use
<2026-12-14T01:52:33.550Z> Change resolution: 3840x2160 (Borderless at 240.000Hz)
<2026-12-14T01:52:33.637Z> FSR initialized successfully
<2026-12-14T01:52:33.651Z> Reallocating render resources with scale factor {scale:.2f} (2560x1440)
"""
LEVEL = """<2026-12-14T02:09:52.658Z> === Level Profile Statistics===
<2026-12-14T02:09:52.658Z> Frames              : {frames}
<2026-12-14T02:09:52.658Z> Entities            : Min: 585 Max: 68009 Avg: 35985
<2026-12-14T02:09:52.658Z> Memory (Committed)  : Min: 22154.98 MB Max 35992.10
<2026-12-14T02:09:52.658Z> Memory (WorkingSet) : Min: 13220.45 MB Max {ws:.2f}
<2026-12-14T02:09:52.658Z> Buckets             :     Avg         |<16ms|<20ms|<25ms|<30ms|<35ms|<40ms|<45ms|<50ms|slower
<2026-12-14T02:09:52.658Z> CPU (MainThread)    : {mfps:.1f} FPS ({mms:.1f} ms)|91.5%| 5.6%| 1.8%| 0.5%| 0.2%| 0.1%| 0.1%| 0.0%| 0.2%
<2026-12-14T02:09:52.658Z> CPU (WholeFrame)    : {wfps:.1f} FPS ({wms:.1f} ms)|90.0%| 6.7%| 2.0%| 0.5%| 0.3%| 0.2%| 0.1%| 0.1%| {hitch}%
"""
GPU = "<2026-12-14T02:09:52.658Z> GPU                 : {gfps:.1f} FPS ( {gms:.1f} ms)|98.4%| 1.1%| 0.5%| 0.0%| 0.0%| 0.0%| 0.0%| 0.0%| 0.0%\n"
AFTER = "<2026-12-14T02:09:52.658Z> [Notice] <BeginAsyncReset> CEntitySystem::BeginAsyncReset called!\n"


def level(fps, main_ms=None, gpu_fps=None, frames=50000, ws=17000.0, hitch="0.2"):
    wms = 1000 / fps
    mms = main_ms if main_ms is not None else wms * 0.95
    text = LEVEL.format(frames=frames, ws=ws, mfps=1000 / mms, mms=mms, wfps=fps, wms=wms, hitch=hitch)
    if gpu_fps:
        text += GPU.format(gfps=gpu_fps, gms=1000 / gpu_fps)
    return text + AFTER


class GamePerfTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def logs(self, *levels, scale=0.67):
        p = Path(self.tmp.name) / "Game.log"
        p.write_text(HEAD.format(scale=scale) + "".join(levels), encoding="utf-8")
        return [gameperf.parse_log(p)]

    def ids(self, result):
        return {i["id"]: i for i in result["items"]}

    def test_parse(self):
        lg = self.logs(level(45, gpu_fps=82), level(90))[0]
        self.assertEqual(lg["start"], {"ram_mb": 31831, "avail_mb": 18974})
        a, b = lg["levels"]
        self.assertEqual((a["out_w"], a["mode"], a["hz"], a["scale"], a["upscaler"]), (3840, "Borderless", 240.0, 0.67, "FSR"))
        self.assertAlmostEqual(a["gpu_fps"], 82, delta=0.1)
        self.assertIsNone(b.get("gpu_ms"))                    # no GPU row (the game's overlay was off): still kept
        self.assertEqual(len(a["whole_buckets"]), 9)

    def test_5_0_log_without_the_upscaler_line(self):
        # Star Citizen 5.0 (PTU 2026-12-12) no longer writes "FSR initialized successfully"; the render scale line
        # is still there. The advice must still work, with the upscaler unnamed.
        p = Path(self.tmp.name) / "Game.log"
        head = "".join(l + "\n" for l in HEAD.format(scale=0.67).splitlines() if "initialized successfully" not in l)
        p.write_text(head + level(45, gpu_fps=82) + level(90), encoding="utf-8")
        lg = gameperf.parse_log(p)
        a = lg["levels"][0]
        self.assertEqual((a["scale"], a["upscaler"]), (0.67, None))
        r = gameperf.analyze([lg])
        self.assertTrue(r["items"])
        self.assertIn("upscaling at", str(r))

    def test_cpu_limited_with_gpu_headroom_suggests_less_upscaling(self):
        r = gameperf.analyze(self.logs(level(45, gpu_fps=150), level(60, gpu_fps=160), scale=0.5), {})
        items = self.ids(r)
        self.assertIn("CPU-limited", items["game_bound"]["title"])
        self.assertIn("game_upscale_up", items)
        self.assertIn("game_cpu_settings", items)

    def test_cpu_limited_without_headroom_keeps_upscaling(self):
        r = gameperf.analyze(self.logs(level(45, gpu_fps=82), level(90, gpu_fps=95)), {})
        self.assertNotIn("game_upscale_up", self.ids(r))

    def test_cpu_limit_inferred_without_gpu_times(self):
        r = gameperf.analyze(self.logs(level(40, main_ms=24.0), level(55, main_ms=17.5)), {})
        items = self.ids(r)
        self.assertIn("CPU-limited", items["game_bound"]["title"])
        self.assertIn("game_gpu_timing", items)               # asks for a session with the overlay on

    def test_gpu_limited_at_native_suggests_upscaling(self):
        lv = level(40, main_ms=12.0, gpu_fps=41)
        r = gameperf.analyze(self.logs(lv, lv, scale=1.0), {"r_ssdo": "1"})
        items = self.ids(r)
        self.assertIn("GPU-limited", items["game_bound"]["title"])
        self.assertEqual(items["game_upscale_on"]["impact"], "big")
        self.assertIn("Ambient occlusion", items["game_gpu_settings"]["advice"])

    def test_cap_reached(self):
        r = gameperf.analyze(self.logs(level(45), level(89)), {"sys_MaxFPS": "90"})
        self.assertIn("game_cap", self.ids(r))

    def test_hitches_and_memory(self):
        r = gameperf.analyze(self.logs(level(60, hitch="2.0", ws=26000.0)), {}, ram_gb=32)
        items = self.ids(r)
        self.assertEqual(items["game_hitch"]["status"], "warn")
        self.assertEqual(items["game_mem"]["status"], "warn")

    def test_menu_and_short_levels_are_skipped(self):
        r = gameperf.analyze(self.logs(level(80, gpu_fps=3444), level(50, frames=500)), {})
        self.assertEqual([i["id"] for i in r["items"]], ["game_none"])

    def test_cpu_fps_comes_from_the_main_thread_time(self):
        """cpu_fps used to be a copy of fps (whole-frame): the main thread at 20 ms inside a 25 ms frame
        runs at 50 FPS, not 40."""
        r = gameperf.analyze(self.logs(level(40, main_ms=20.0), level(40, main_ms=20.0)), {})
        for side in ("slow", "fast"):
            self.assertAlmostEqual(r[side]["fps"], 40, delta=0.5)
            self.assertAlmostEqual(r[side]["cpu_fps"], 50, delta=0.5)

    def test_recent_logs_orders_backups_newest_first_and_drops_old_ones(self):
        import os
        import time as _time
        root = Path(self.tmp.name)
        live = root / "Game.log"
        live.write_text("x", encoding="utf-8")
        bdir = root / "backups"
        bdir.mkdir()
        old = bdir / "Game Build 1.log"
        old.write_text("x", encoding="utf-8")
        os.utime(old, (_time.time() - 30 * 86400,) * 2)          # a month old: past the 21-day window
        new = bdir / "Game Build 2.log"
        new.write_text("x", encoding="utf-8")
        install = {"path": str(root), "log": str(live), "backups": str(bdir)}
        got = gameperf.recent_logs(install)
        self.assertEqual(got[0], live)
        self.assertEqual(got[1:], [new])                          # newest first, the old one dropped

    def test_basis_counts_sessions(self):
        def mk(frames, wms):
            return {"frames": frames, "whole_ms": wms, "main_ms": wms,
                    "out_w": 3840, "out_h": 2160, "scale": 1.0}
        logs = [{"levels": [mk(50000, 25.0)]}, {"levels": [mk(50000, 30.0)]}]
        r = gameperf.analyze(logs, {})
        self.assertIn("last 2 sessions", r["basis"])


if __name__ == "__main__":
    unittest.main()
