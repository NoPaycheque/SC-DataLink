"""PC advisor (Settings -> PC advisor): evaluate() turns scanned facts into advice. The facts here are made up."""
import unittest

from app import advisor


def facts(**over):
    f = {
        "today": "2026-12-14", "game_running": False, "laptop": False, "on_battery": None,
        "cpu": {"name": "Some 8-Core Processor", "cores": 8, "threads": 16},
        "ram": {"total_gb": 31.1, "modules": [{"gb": 16, "speed": 6000, "configured": 6000, "part": "XYZ5-6000", "type": 34},
                                               {"gb": 16, "speed": 6000, "configured": 6000, "part": "XYZ5-6000", "type": 34}]},
        "pagefile": {"auto": True, "mb": 8192, "count": 1},
        "gpus": [{"name": "AMD Radeon Test", "driver": "1", "driver_date": "2026-11-01", "vram_gb": 16}],
        "game_drive": {"letter": "D", "free_gb": 200, "media": "SSD", "bus": "NVMe", "model": "Fast SSD"},
        "system_drive": {"letter": "C", "free_gb": 100},
        "power": {"guid": advisor.PLAN_HIGH, "name": "High performance", "overlay": ""},
        "game_mode": None, "hags": 2, "bg_recording": False, "hvci": False,
        "displays": [{"name": "Monitor", "w": 2560, "h": 1440, "hz": 165, "max_hz": 165}],
        "shaders": [{"name": "starcitizen_(sc-alpha-5.0.0)_a_0", "version": "5.0.0", "mb": 1400, "mtime": 2}],
        "obs": {"encoder": "jim_nvenc", "advanced": False, "out_w": 1920, "out_h": 1080},
        "procs": [{"name": "browser.exe", "mb": 900}], "avail_gb": 20,
    }
    f.update(over)
    return f


def by_id(items):
    return {i["id"]: i for i in items}


class AdvisorTests(unittest.TestCase):
    def test_a_good_pc_has_nothing_to_fix(self):
        items = advisor.evaluate(facts())
        self.assertEqual([i["title"] for i in items if i["status"] in ("bad", "warn")], [])
        self.assertEqual(by_id(items)["ram"]["title"], "32 GB of RAM")       # installed, not the 31.x Windows reports

    def test_xmp_off_from_part_number(self):
        mods = [{"gb": 16, "speed": 4800, "configured": 4800, "part": "XYZ5-6000", "type": 34}] * 2
        i = by_id(advisor.evaluate(facts(ram={"total_gb": 31, "modules": mods})))["xmp"]
        self.assertEqual(i["status"], "bad")
        self.assertIn("EXPO", i["advice"])
        self.assertIn("6000", i["found"])

    def test_default_speed_without_part_number(self):
        mods = [{"gb": 16, "speed": 2133, "configured": 2133, "part": "", "type": 26}] * 2
        i = by_id(advisor.evaluate(facts(ram={"total_gb": 32, "modules": mods})))["xmp"]
        self.assertEqual(i["status"], "warn")
        self.assertIn("XMP", i["advice"])

    def test_single_stick_and_16gb(self):
        mods = [{"gb": 16, "speed": 3200, "configured": 3200, "part": "", "type": 26}]
        items = by_id(advisor.evaluate(facts(ram={"total_gb": 15.9, "modules": mods},
                                             pagefile={"auto": False, "mb": 4096, "count": 1})))
        self.assertEqual(items["channels"]["status"], "warn")
        self.assertEqual(items["ram"]["status"], "warn")
        self.assertEqual(items["pagefile"]["status"], "warn")

    def test_pagefile_off(self):
        i = by_id(advisor.evaluate(facts(pagefile={"auto": False, "mb": 0, "count": 0})))["pagefile"]
        self.assertEqual((i["status"], i["action"]), ("bad", "pagefile"))

    def test_hard_disk_and_low_space(self):
        items = by_id(advisor.evaluate(facts(game_drive={"letter": "E", "free_gb": 9, "media": "HDD", "bus": "SATA"})))
        self.assertEqual(items["drive"]["status"], "bad")
        self.assertEqual(items["space"]["status"], "bad")

    def test_old_driver_links_to_vendor(self):
        gpus = [{"name": "NVIDIA GeForce RTX Test", "driver": "1", "driver_date": "2025-06-01", "vram_gb": 6}]
        items = by_id(advisor.evaluate(facts(gpus=gpus)))
        self.assertEqual(items["driver"]["status"], "bad")
        self.assertEqual(items["driver"]["link"], advisor.DRIVER_PAGES["nvidia"])
        self.assertEqual(items["vram"]["status"], "warn")

    def test_basic_display_adapter_is_ignored_next_to_a_real_gpu(self):
        gpus = [{"name": "Microsoft Basic Display Adapter", "driver_date": "2006-06-21"}] + facts()["gpus"]
        items = advisor.evaluate(facts(gpus=gpus))
        self.assertEqual([i["status"] for i in items if i["id"] == "driver"], ["good"])

    def test_windows_settings(self):
        items = by_id(advisor.evaluate(facts(power={"guid": advisor.PLAN_SAVER, "name": "Power saver", "overlay": ""},
                                             game_mode=False, hags=1, bg_recording=True, hvci=True)))
        self.assertEqual(items["power"]["status"], "bad")
        self.assertEqual(items["gamemode"]["status"], "warn")
        self.assertEqual(items["hags"]["status"], "info")
        self.assertEqual(items["gamedvr"]["action"], "captures")
        self.assertEqual(items["hvci"]["status"], "info")          # a security trade-off: suggested, not flagged

    def test_balanced_with_best_performance_mode_is_fine(self):
        p = {"guid": advisor.PLAN_BALANCED, "name": "Balanced", "overlay": advisor.OVERLAY_BEST_PERF}
        self.assertEqual(by_id(advisor.evaluate(facts(power=p)))["power"]["status"], "good")

    def test_monitor_below_its_refresh_rate(self):
        d = [{"name": "Monitor", "w": 2560, "h": 1440, "hz": 60, "max_hz": 144}]
        i = by_id(advisor.evaluate(facts(displays=d)))["refresh"]
        self.assertEqual((i["status"], i["action"]), ("warn", "display"))

    def test_old_shader_cache(self):
        sh = [{"name": "starcitizen_(sc-alpha-4.9.0)_a_0", "version": "4.9.0", "mb": 2048, "mtime": 1},
              {"name": "starcitizen_(sc-alpha-5.0.0)_b_0", "version": "5.0.0", "mb": 1400, "mtime": 2}]
        i = by_id(advisor.evaluate(facts(shaders=sh)))["shaders"]
        self.assertIn("4.9.0", i["found"])
        self.assertIn("2.0 GB", i["title"])

    def test_obs_on_the_cpu(self):
        items = by_id(advisor.evaluate(facts(obs={"encoder": "obs_x264", "advanced": True, "out_w": 3840, "out_h": 2160})))
        self.assertEqual(items["obs"]["status"], "bad")
        self.assertEqual(items["obsres"]["status"], "info")

    def test_laptop(self):
        gpus = facts()["gpus"] + [{"name": "Intel Graphics", "driver_date": "2026-10-01", "vram_gb": 1}]
        items = by_id(advisor.evaluate(facts(laptop=True, on_battery=True, gpus=gpus, gpu_pref=None)))
        self.assertEqual(items["battery"]["status"], "warn")
        self.assertEqual(items["gpupref"]["action"], "graphics")

    def test_rated_speed(self):
        self.assertEqual(advisor._rated_speed("F5-6000J3038F16G"), 6000)
        self.assertEqual(advisor._rated_speed("CMK32GX5M2B5600C36"), 5600)
        self.assertIsNone(advisor._rated_speed("M378A1K43CB2-CTD"))

    def test_open_only_known_targets(self):
        self.assertFalse(advisor.open_target("cmd.exe /c anything")["ok"])

    def test_big_programs_without_known_ram_stay_info(self):
        """RAM unknown (total = 0) used to read as "less than 30 GB" and escalate the item to warn/medium."""
        f = facts(ram={"total_gb": 0, "modules": []}, procs=[{"name": "browser.exe", "mb": 3000}], avail_gb=20)
        i = by_id(advisor.evaluate(f))["procs"]
        self.assertEqual(i["status"], "info")
        self.assertEqual(i["impact"], "small")


if __name__ == "__main__":
    unittest.main()
