"""Fight clips (app/fights.py) and how Clips saves them (app/clips.py)."""
import tempfile
import threading
import unittest
from pathlib import Path

from app.clips import Clips
from app.fights import FightWatcher


class FakeSettings(dict):
    def get(self, k, default=None):
        return super().get(k, default)

    def update(self, d):
        super().update(d)


BASE = {"fight_clips": True, "clips_on": True, "fight_foot_dmg": 10, "fight_ship_hull": 5, "fight_ship_shields": 30,
        "fight_quiet_foot": 15, "fight_quiet_ship": 20, "fight_gap": 2, "fight_gunfire": True, "clip_seconds": 60,
        "fight_markers": True}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FightTests(unittest.TestCase):
    def setUp(self):
        self.settings = FakeSettings(BASE)
        self.clock = Clock()
        self.saved, self.marks, self.active = [], [], []
        self.w = FightWatcher(self.settings, self.saved.append, self.marks.append, self.active.append, clock=self.clock)

    def run_for(self, seconds, step=0.25, **sample):
        """Feed frames for `seconds` with the same values (health=..., hull=..., ship=..., ...)."""
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.w.feed(dict(sample))
            self.clock.t += step

    def frame(self, **sample):
        self.w.feed(sample)
        self.clock.t += 0.25

    def test_quiet_play_saves_nothing(self):
        self.run_for(60, health=100)
        self.frame(health=97)                     # a small knock: under the 10 % threshold
        self.run_for(60, health=97)
        self.assertEqual(self.saved, [])

    def test_a_burst_of_damage_then_quiet_is_one_clip(self):
        self.run_for(5, health=100)
        self.frame(health=92)
        self.frame(health=85)                     # 15 % in half a second: a fight
        self.assertEqual(self.marks, ["Fight on foot"])
        self.assertEqual(self.active, [True])
        self.run_for(10, health=85)
        self.frame(health=80)                     # hit again: keeps it going
        self.run_for(14, health=80)
        self.assertEqual(self.saved, [])          # not 15 s quiet yet
        self.run_for(2, health=80)
        self.assertEqual(self.saved, ["Fight on foot"])
        self.assertEqual(self.active, [True, False])

    def test_healing_and_revive_keep_the_fight_going(self):
        self.settings["clip_seconds"] = 120
        self.run_for(2, health=100)
        self.frame(health=70)
        self.frame(events=["actor_downed"], health=5)
        for h in range(10, 90, 10):               # revived, then healed with a medgun every 10 s
            self.run_for(10, health=h)
        self.assertEqual(self.saved, [])          # each heal kept it going
        self.run_for(16, health=80)
        self.assertEqual(self.saved, ["Fight on foot (downed)"])

    def test_long_fight_is_saved_in_parts(self):
        self.run_for(2, health=100)
        self.frame(health=80)
        h = 80
        for _ in range(30):                       # keeps taking small hits for 120 s
            h -= 1
            self.run_for(4, health=h)
        self.run_for(20, health=h)
        self.assertGreaterEqual(len(self.saved), 3)
        self.assertEqual(self.saved[0], "Fight on foot")
        self.assertEqual(self.saved[1], "Fight on foot part 2")

    def test_dying_ends_the_fight_without_its_own_clip(self):
        self.run_for(2, health=100)
        self.frame(health=60)
        self.frame(health=0, events=["actor_dead"])
        self.run_for(30, health=0)
        self.assertEqual(self.saved, [])          # the death clip (Clips.telemetry_death) holds it
        self.assertEqual(self.active, [True, False])

    def test_gap_between_fight_clips(self):
        self.run_for(2, health=100)
        self.frame(health=80)
        self.run_for(16, health=80)
        self.assertEqual(len(self.saved), 1)
        self.frame(health=60)                     # another burst within 2 minutes: no new clip
        self.run_for(30, health=60)
        self.assertEqual(len(self.saved), 1)
        self.run_for(90, health=60)
        self.frame(health=40)                     # after the gap: a new one
        self.run_for(16, health=40)
        self.assertEqual(len(self.saved), 2)

    def test_ship_fight_from_shields_and_its_own_quiet_time(self):
        ship = {"ship": True, "health": 100, "hull": 100}
        self.run_for(2, shields=100, **ship)
        self.frame(shields=60, **ship)            # 40 % shields: a ship fight
        self.run_for(16, shields=60, **ship)
        self.assertEqual(self.saved, [])          # ships wait 20 s
        self.run_for(5, shields=60, **ship)
        self.assertEqual(self.saved, ["Ship fight"])

    def test_taking_hits_warning_keeps_a_ship_fight_going(self):
        ship = {"ship": True, "health": 100, "shields": 100}
        self.run_for(2, hull=100, **ship)
        self.frame(hull=90, **ship)
        self.run_for(30, hull=90, warn={"hit"}, **ship)
        self.assertEqual(self.saved, [])

    def test_own_gunfire_starts_a_fight_when_on(self):
        self.run_for(2, health=100)
        self.frame(health=100, gunfire=0.8)
        self.assertEqual(self.marks, ["Fight on foot"])
        self.assertEqual(self.w.info()["gun_foot"], 0.8)
        self.settings["fight_gunfire"] = False
        w2 = FightWatcher(self.settings, self.saved.append, clock=self.clock)
        w2.feed({"health": 100, "gunfire": 0.8})
        self.assertIsNone(w2.info()["active"])
        self.assertEqual(w2.info()["gun_foot"], 0.8)          # still noted, for the "does it work" line

    def test_off_does_nothing(self):
        self.settings["fight_clips"] = False
        self.run_for(2, health=100)
        self.frame(health=10)
        self.run_for(30, health=10)
        self.assertEqual((self.saved, self.marks), ([], []))


class ClipsFightTests(unittest.TestCase):
    def setUp(self):
        self.settings = FakeSettings(dict(BASE, clip_on_kill=True, clip_on_death=True, clip_delay=12))
        self.clips = Clips(self.settings, threading.Event(), lambda: None)

    def test_kill_during_a_fight_goes_in_the_fight_clip(self):
        self.clips.set_fight(True)
        self.clips.auto("kill", "Destroyed a Gladius")
        self.assertIsNone(self.clips._auto)              # no clip of its own
        self.clips.fight_save("Ship fight")
        self.assertEqual(self.clips._auto["reasons"], ["Ship fight", "Destroyed a Gladius"])

    def test_death_is_never_swallowed(self):
        self.clips.set_fight(True)
        self.clips.telemetry_death()
        self.assertEqual(self.clips._auto["reasons"], ["Died"])

    def test_fight_joins_a_waiting_clip(self):
        self.clips.auto("kill", "Destroyed a Gladius")    # before the fight was noticed
        self.clips.fight_save("Ship fight")
        self.assertEqual(self.clips._auto["reasons"], ["Destroyed a Gladius", "Ship fight"])

    def test_markers_file_next_to_the_recording(self):
        with tempfile.TemporaryDirectory() as d:
            video = str(Path(d) / "2026-12-23 20-00-00.mp4")
            self.clips.markers = [{"at": "00:12:31", "label": "Fight on foot"}, {"at": "00:40:02", "label": "Fight in a ship"}]
            self.clips._on_event("RecordStateChanged", {"outputState": "OBS_WEBSOCKET_OUTPUT_STOPPED", "outputPath": video})
            text = Path(video + ".markers.txt").read_text(encoding="utf-8")
            self.assertIn("00:12:31  Fight on foot", text)
            self.assertEqual(self.clips.markers, [])


if __name__ == "__main__":
    unittest.main()
