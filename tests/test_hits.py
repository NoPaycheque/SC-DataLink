"""Ballistic / energy fire, the side hit, and the death card's clues (app/hits.py). Values are made up."""
import unittest

from app.hits import HitReader, Trail, death_clues
from app.recorder import _fight_fire


class HitReaderTests(unittest.TestCase):
    def run_frames(self, frames):
        r, out = HitReader(), None
        for i, (hull, shld, faces) in enumerate(frames):
            out = r.feed(i * 0.25, hull, shld, faces)
        return out

    def test_hull_hit_with_shields_up_is_ballistic(self):
        h = self.run_frames([(90, 80, (80, 80, 80, 80)), (88, 80, (80, 80, 80, 80)), (85, 79, (80, 80, 79, 80))])
        self.assertEqual(h["kind"], "ballistic")
        self.assertEqual(h["hull"], 5)

    def test_shields_draining_with_the_hull_holding_is_energy_and_has_a_side(self):
        h = self.run_frames([(90, 80, (80, 80, 80, 80)), (90, 74, (80, 80, 62, 80)), (90, 70, (80, 80, 50, 80))])
        self.assertEqual((h["kind"], h["from"]), ("energy", "left"))

    def test_shields_down_means_hull_hits(self):
        h = self.run_frames([(60, 0, (0, 0)), (55, 0, (0, 0))])
        self.assertEqual((h["kind"], h["from"]), ("hull", None))        # no face lost anything: no side

    def test_front_back_ship_and_bubble(self):
        self.assertEqual(self.run_frames([(90, 80, (80, 80)), (90, 70, (80, 60))])["from"], "back")
        self.assertIsNone(self.run_frames([(90, 80, (80,)), (90, 70, (70,))])["from"])   # a bubble can't tell

    def test_quiet_after_the_hold_and_regeneration_does_not_hide_a_hit(self):
        r = HitReader()
        r.feed(0, 90, 80, ())
        self.assertEqual(r.feed(0.5, 90, 70, ())["kind"], "energy")
        self.assertEqual(r.feed(1.0, 90, 75, ())["kind"], "energy")       # regenerating: still 5 below the top
        self.assertIsNotNone(r.feed(4.0, 90, 80, ()))                     # held for a moment
        for t in range(8, 20):
            out = r.feed(t, 90, 80, ())
        self.assertIsNone(out)

    def test_no_change_no_reading(self):
        self.assertIsNone(self.run_frames([(90, 80, ())] * 10))


class FightFireTests(unittest.TestCase):
    def test_the_longest_kind_and_side_in_the_fight(self):
        hits = [[0, None, None], [10, "energy", "front"], [14, "ballistic", "left"], [30, None, None], [50, "hull", None]]
        self.assertEqual(_fight_fire(hits, 5, 35), ("ballistic", "left"))
        self.assertEqual(_fight_fire(hits, 0, 9), (None, None))


class DeathClueTests(unittest.TestCase):
    def trail(self, rows):
        tr = Trail()
        for t, view, hits in rows:
            tr.feed(t, view, hits)
        return tr.points

    def ship(self, hull, shld, spd=100, ralt=None):
        return {"me": {"health": 100, "oxygen": 100}, "ship": {"name": "Drake Cutlass Black", "health": hull,
                                                                 "shields": shld, "speed": spd, "ralt": ralt}}

    def test_ship_destroyed_after_ballistic_fire_from_a_side(self):
        pts = self.trail([(0, self.ship(90, 80), None), (1, self.ship(40, 75), {"kind": "ballistic", "from": "left"}),
                          (2, self.ship(0, 70), {"kind": "ballistic", "from": None})])   # the face bottomed out
        c = death_clues(pts)
        self.assertIn("ballistic fire", c[0])
        self.assertIn("from the left", c[0])
        self.assertIn("hull 90% to 0%", c[0])

    def test_crash(self):
        pts = self.trail([(0, self.ship(100, 100, spd=180, ralt=200), None),
                          (1, self.ship(100, 100, spd=170, ralt=12), None)])
        self.assertIn("hit the ground at about 170 m/s", death_clues(pts)[0])

    def test_on_foot_out_of_oxygen_after_being_downed(self):
        foot = lambda hp, o2: {"me": {"health": hp, "oxygen": o2, "breathable": False}}
        pts = self.trail([(0, foot(90, 60), None), (5, foot(60, 20), None), (10, foot(20, 0), None)])
        c = death_clues(pts, downed=True)
        self.assertEqual(c[0], "Blood oxygen ran out (the air there isn't breathable)")
        self.assertIn("You'd been downed before this", c)
        self.assertIn("Health fell from 90% to 20% in 10 s", c)

    def test_nothing_to_go_by(self):
        self.assertEqual(death_clues([]), [])
        self.assertIn("the log may say more", death_clues(self.trail([(0, {"me": {"health": 100}}, None)]))[0])

    def test_trail_keeps_30_s_at_2_a_second(self):
        tr = Trail()
        for i in range(200):
            tr.feed(i * 0.25, {"me": {"health": 100}}, None)
        self.assertLessEqual(len(tr.points), 62)
        self.assertGreaterEqual(tr.points[-1]["t"] - tr.points[0]["t"], 29)


if __name__ == "__main__":
    unittest.main()
