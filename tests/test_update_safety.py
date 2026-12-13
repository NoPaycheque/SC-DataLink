"""Updating or closing SC DataLink must never end RivaTuner under a running Star Citizen: RTSS's hooks live inside
the game, and ending it there can crash the game (a player's game crashed when an update restarted the app).
A required update waits for the game to close."""
import unittest
from types import SimpleNamespace
from unittest import mock

from app.core import Companion


def fake(running=False, restarting=False):
    c = SimpleNamespace(state=SimpleNamespace(game_running=running), _restarting=restarting, _update_waiting=False,
                        updater=SimpleNamespace(available={"version": "9.9.9"}, status=""), installed=[])
    c._game_live = lambda: Companion._game_live(c)
    c._mark_dirty = lambda: None
    c.update_install = lambda: c.installed.append(True)
    return c


class RtssSafetyTests(unittest.TestCase):
    def test_rtss_left_alone_while_playing_or_restarting(self):
        with mock.patch("psutil.process_iter", return_value=[]):
            self.assertFalse(Companion._may_end_rtss(fake(running=True)))
            self.assertFalse(Companion._may_end_rtss(fake(restarting=True)))
            self.assertTrue(Companion._may_end_rtss(fake()))
        # the monitor hasn't noticed the game yet, but it's there
        game = SimpleNamespace(info={"name": "StarCitizen.exe"})
        with mock.patch("psutil.process_iter", return_value=[game]):
            self.assertFalse(Companion._may_end_rtss(fake()))

    def test_required_update_waits_for_the_game(self):
        c = fake(running=True)
        Companion._required_update(c)
        self.assertEqual(c.installed, [])
        self.assertTrue(c._update_waiting)
        self.assertIn("installs when you close Star Citizen", c.updater.status)
        c.state.game_running = False
        with mock.patch("psutil.process_iter", return_value=[]):
            Companion._required_update(c)
        self.assertEqual(c.installed, [True])
        self.assertFalse(c._update_waiting)


if __name__ == "__main__":
    unittest.main()
