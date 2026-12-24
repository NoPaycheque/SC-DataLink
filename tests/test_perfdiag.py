""""Is it me or the server?" (app/perfdiag.py)."""
import unittest

from app.perfdiag import PerfDoctor


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


GOOD = {"fps": 70, "frame_ms": 14.3, "main_ms": 9.0, "render_ms": 7.0, "gpu_ms": 8.0, "vram": [6000, 12000],
        "ping": 40, "loss": 0.0, "server_fps": 30, "server_max_ms": 60, "hitches": 0}


class PerfDoctorTests(unittest.TestCase):
    def run_with(self, n=12, **over):
        clock = Clock()
        d = PerfDoctor(clock=clock)
        for i in range(n):
            p = dict(GOOD, **over)
            p["fps"] = p["fps"] + (i % 2) * 0.1          # the game refreshes once a second: values change
            d.feed(p)
            clock.t += 1
        return d.report()

    def test_all_good(self):
        r = self.run_with()
        self.assertIsNone(r["who"])
        self.assertEqual(r["items"], [])

    def test_the_server(self):
        r = self.run_with(server_fps=6)
        self.assertEqual(r["who"], "server")
        self.assertEqual(r["verdict"], "It's the server, not you.")
        self.assertEqual(r["items"][0]["level"], "bad")

    def test_the_server_with_a_borderline_pc(self):
        r = self.run_with(server_fps=6, fps=32, frame_ms=31, gpu_ms=30)
        self.assertEqual(r["who"], "server")
        self.assertEqual(r["verdict"], "It's the server. Your PC is borderline too.")

    def test_server_hitches_when_the_average_is_fine(self):
        r = self.run_with(server_max_ms=500)
        self.assertEqual(r["who"], "server")
        self.assertIn("hitches", r["items"][0]["title"])

    def test_the_connection(self):
        r = self.run_with(loss=3.0)
        self.assertEqual(r["who"], "network")

    def test_gpu_bound_pc(self):
        r = self.run_with(fps=22, frame_ms=45, main_ms=20, render_ms=15, gpu_ms=44)
        self.assertEqual(r["who"], "pc")
        self.assertIn("graphics card", r["items"][0]["title"])

    def test_cpu_main_thread_bound_pc(self):
        r = self.run_with(fps=30, frame_ms=33, main_ms=32, render_ms=12, gpu_ms=14)
        self.assertIn("main thread", r["items"][0]["title"])

    def test_video_memory_running_out(self):
        r = self.run_with(vram=[11900, 12000])
        self.assertEqual(r["who"], "pc")
        self.assertIn("Video memory", r["items"][0]["title"])

    def test_both(self):
        r = self.run_with(server_fps=5, fps=20, frame_ms=50, gpu_ms=49)
        self.assertEqual(r["who"], "both")
        self.assertEqual(r["items"][0]["who"], "server")          # bad ones first, the server before the PC

    def test_needs_some_samples_and_ignores_repeats(self):
        clock = Clock()
        d = PerfDoctor(clock=clock)
        self.assertIsNone(d.report())
        for _ in range(30):                                      # the same values 20 times a second: one sample
            d.feed(dict(GOOD))
        self.assertEqual(d.report()["verdict"], "Collecting...")
        clock.t += 60
        self.assertIsNone(d.report())                            # old samples fall out of the window


if __name__ == "__main__":
    unittest.main()
