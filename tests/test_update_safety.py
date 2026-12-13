"""Updating or closing SC DataLink must never end RivaTuner under a running Star Citizen: RTSS's hooks live inside
the game, and ending it there can crash the game (a player's game crashed when an update restarted the app), and
even closing it gently froze the owner's game. So it's never touched while the game runs; without the game it's
closed gently (WM_CLOSE, like its tray menu's Exit), then by force. A required update waits for the game to close."""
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


class FakeProc:
    def __init__(self, pid, name, ends_on_close=True):
        self.pid, self.info, self.ends_on_close, self.forced = pid, {"name": name}, ends_on_close, False

    def terminate(self):
        self.forced = True

    kill = terminate


class RtssSafetyTests(unittest.TestCase):
    def run_stop(self, procs, game_running, windows=True):
        from app import rtss_setup
        def wait(ps, timeout):
            gone = [p for p in ps if p.ends_on_close and windows or p.forced]
            return gone, [p for p in ps if p not in gone]
        with mock.patch("psutil.process_iter", return_value=procs), mock.patch("psutil.wait_procs", side_effect=wait),                 mock.patch.object(rtss_setup, "_close_windows", return_value=windows) as close:
            n = rtss_setup.RtssManager(SimpleNamespace(get=lambda k: None)).stop(game_running=game_running)
        return n, close

    def test_closed_gently_without_the_game(self):
        procs = [FakeProc(1, "RTSS.exe"), FakeProc(2, "RTSSHooksLoader64.exe")]
        n, close = self.run_stop(procs, game_running=False)
        self.assertEqual(n, 2)
        close.assert_called_once_with({1})                  # WM_CLOSE to RTSS itself, like its tray "Exit"
        self.assertFalse(any(p.forced for p in procs))      # its helpers left with it: nothing forced

    def test_never_touched_under_the_game(self):
        # even the gentle close froze the game (2026-12-13): mid-game RTSS is not touched at all
        procs = [FakeProc(1, "RTSS.exe"), FakeProc(2, "RTSSHooksLoader64.exe")]
        n, close = self.run_stop(procs, game_running=True)
        self.assertEqual(n, 0)
        close.assert_not_called()
        self.assertFalse(any(p.forced for p in procs))
        procs = [FakeProc(1, "RTSS.exe", ends_on_close=False)]
        self.run_stop(procs, game_running=False)             # no game: forcing it is harmless
        self.assertTrue(procs[0].forced)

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
