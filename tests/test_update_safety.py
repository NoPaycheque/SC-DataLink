"""Updating or closing SC DataLink must never end RivaTuner under a running Star Citizen: RTSS's hooks live inside
the game, and ending it there can crash the game (a player's game crashed when an update restarted the app), and
even closing it gently froze the owner's game. So it's never touched while the game runs; without the game it's
closed gently (WM_CLOSE, like its tray menu's Exit), then by force. A required update waits for the game to close,
and "couldn't tell" counts as running. Two installs at once (the dashboard button and a required update) must
not download twice or swap the exe under each other."""
import hashlib
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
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

    def test_required_update_waits_when_psutil_fails(self):
        """A psutil failure used to read as 'not running' and could install a required update mid-game.
        Unknown must mean wait: waiting is recoverable, installing over a running game isn't."""
        c = fake(running=False)
        with mock.patch("psutil.process_iter", side_effect=OSError("access denied")):
            Companion._required_update(c)
            self.assertIsNone(Companion._game_live(c))     # unknown, not False
        self.assertEqual(c.installed, [])
        self.assertTrue(c._update_waiting)


class FakeResponse:
    """Stands in for urllib's response object: hands out `data`, optionally blocked on `gate`."""

    def __init__(self, data: bytes, gate: threading.Event | None = None):
        self._data, self._i, self._gate = data, 0, gate

    def read(self, n: int) -> bytes:
        if self._gate is not None:
            self._gate.wait(10)
        chunk = self._data[self._i:self._i + n]
        self._i += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class InstallSafetyTests(unittest.TestCase):
    """Two things can start an install: the dashboard button and a required update waiting for the game to
    close. They must not download twice or swap the exe under each other, and a failure must stay retryable."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.exe = self.d / "SCDataLink.exe"
        self.exe.write_bytes(b"old exe")
        self.payload = b"new exe!!"
        self.manifest = {"version": "9.9.9", "sha256": hashlib.sha256(self.payload).hexdigest(),
                         "size": len(self.payload)}

    def make_updater(self, gate: threading.Event | None = None):
        from app.update import Updater
        self.calls = []

        def fake_get(url, timeout=20, accept=None):
            self.calls.append(url)
            return FakeResponse(self.payload, gate)

        u = Updater(self.d, threading.Event())
        u.available = self.manifest
        u._exe_url = "http://example.invalid/SCDataLink.exe"
        for p in (mock.patch.object(sys, "executable", str(self.exe)),
                  mock.patch.object(Updater, "frozen", new_callable=mock.PropertyMock, return_value=True),
                  mock.patch.object(Updater, "_get", staticmethod(fake_get))):
            p.start()
            self.addCleanup(p.stop)
        return u

    def test_second_install_while_one_runs_is_refused(self):
        gate = threading.Event()
        u = self.make_updater(gate)
        done = []
        t = threading.Thread(target=lambda: done.append(u.install(lambda p: None)), daemon=True)
        t.start()
        try:
            end = time.time() + 5
            while not u.busy and time.time() < end:
                time.sleep(0.01)                     # wait until the first install has started
            second = u.install(lambda p: None)
            self.assertFalse(second["ok"])
            self.assertIn("already", second["error"])
        finally:
            gate.set()                               # always release the first install, even on failure
            t.join(10)
        self.assertEqual(len(self.calls), 1)         # exactly one download happened, in total
        self.assertEqual(done, [{"ok": True}])
        self.assertEqual(self.exe.read_bytes(), self.payload)   # and the swap did happen

    def test_failed_restart_clears_busy_so_it_can_retry(self):
        u = self.make_updater()
        r = u.install(lambda p: (_ for _ in ()).throw(RuntimeError("restart failed")))
        self.assertFalse(r["ok"])
        self.assertFalse(u.busy)                 # a failed install stays retryable
        u._exe_url = None                        # next attempt fails cleanly, and busy clears again
        r2 = u.install(lambda p: None)
        self.assertFalse(r2["ok"])
        self.assertFalse(u.busy)


if __name__ == "__main__":
    unittest.main()
