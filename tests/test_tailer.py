"""The log tailer must survive a raising callback: one bad batch of lines used to kill the tailer thread
silently - the app kept running but stopped following Game.log for good (no traceback but stderr)."""
import tempfile
import threading
import time
import unittest
from pathlib import Path

from app.tailer import LogTailer


class TailerTests(unittest.TestCase):
    def run_tailer(self, on_lines, on_event=None, interval=0.05):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "Game.log"
        path.write_text("first line\n", encoding="utf-8")
        stop = threading.Event()
        self.addCleanup(stop.set)
        t = LogTailer(str(path), on_lines, on_event or (lambda kind, info: None), stop, interval=interval)
        t.start()
        self.addCleanup(t.join, 5)
        return path, stop, t

    def wait_for(self, pred, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            if pred():
                return True
            time.sleep(0.02)
        return False

    def test_raising_line_callback_does_not_kill_the_tailer(self):
        seen, first = [], threading.Event()

        def on_lines(lines, replay):
            seen.append(list(lines))
            first.set()
            if len(seen) == 1:
                raise RuntimeError("one bad batch")   # e.g. a store write failing inside the handler

        path, stop, t = self.run_tailer(on_lines)
        self.assertTrue(first.wait(5), "the first batch never arrived")
        self.assertTrue(t.is_alive(), "the tailer thread died on a callback exception")
        with open(path, "a", encoding="utf-8") as f:
            f.write("second line\n")
        self.assertTrue(self.wait_for(lambda: any("second line" in b for b in seen)),
                        f"later lines never arrived: {seen}")
        stop.set()

    def test_raising_event_callback_does_not_kill_the_tailer(self):
        events = []

        def on_event(kind, info):
            events.append(kind)
            raise RuntimeError("bad event handler")   # "found" and "replay_done" both raise here

        path, stop, t = self.run_tailer(lambda lines, replay: None, on_event=on_event)
        self.assertTrue(self.wait_for(lambda: "replay_done" in events),
                        f"replay_done never came after raising callbacks: {events}")
        self.assertTrue(t.is_alive())
        stop.set()


if __name__ == "__main__":
    unittest.main()