"""The Clips tab's browser: listing OBS's recording folder, refusing anything outside it, and streaming a clip with
HTTP range requests (the video player seeks with them)."""
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from app.clips import list_videos, video_path
from app.server import make_handler


class ClipListTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for n in ("2026-12-12 13-05-41 Killed by Someone.mp4", "Replay 2026-12-12 14-00-00.mkv", "notes.txt"):
            (self.dir / n).write_bytes(b"0123456789" * 10)

    def tearDown(self):
        self.tmp.cleanup()

    def test_list_and_titles(self):
        v = {x["name"]: x for x in list_videos(self.dir)}
        self.assertEqual(set(v), {"2026-12-12 13-05-41 Killed by Someone.mp4", "Replay 2026-12-12 14-00-00.mkv"})
        self.assertEqual(v["2026-12-12 13-05-41 Killed by Someone.mp4"]["title"], "Killed by Someone")
        self.assertTrue(v["2026-12-12 13-05-41 Killed by Someone.mp4"]["playable"])
        self.assertFalse(v["Replay 2026-12-12 14-00-00.mkv"]["playable"])     # browsers can't play mkv
        self.assertEqual(list_videos(None), [])

    def test_nothing_outside_the_folder(self):
        self.assertIsNotNone(video_path(self.dir, "Replay 2026-12-12 14-00-00.mkv"))
        for bad in ("..\\secret.mp4", "../secret.mp4", "C:\\Windows\\x.mp4", "notes.txt", ".hidden.mp4", ""):
            self.assertIsNone(video_path(self.dir, bad), bad)

    def test_streamed_with_ranges(self):
        app = SimpleNamespace(clip_file=lambda name: video_path(self.dir, name))
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{httpd.server_address[1]}/clipfile/"
            name = urllib.request.quote("2026-12-12 13-05-41 Killed by Someone.mp4")
            with urllib.request.urlopen(base + name) as r:
                self.assertEqual((r.status, len(r.read()), r.headers["Accept-Ranges"]), (200, 100, "bytes"))
            req = urllib.request.Request(base + name, headers={"Range": "bytes=10-19"})
            with urllib.request.urlopen(req) as r:
                self.assertEqual((r.status, r.read(), r.headers["Content-Range"]), (206, b"0123456789", "bytes 10-19/100"))
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + urllib.request.quote("../x.mp4"))
            self.assertEqual(e.exception.code, 404)
        finally:
            httpd.shutdown()



class Mp4FormatTests(unittest.TestCase):
    """With clip_mp4 on, OBS is told to record fragmented MP4 (playable in the Clips tab); never touched otherwise."""

    def run_ensure(self, mp4: bool) -> list:
        import threading as th
        from app.clips import Clips
        calls = []

        class Conn:
            def request(self, rtype, data=None, timeout=5.0):
                calls.append((rtype, (data or {}).get("parameterName"), (data or {}).get("parameterValue")))
                if rtype == "GetProfileParameter":
                    return {"parameterValue": "Simple"}
                if rtype == "GetReplayBufferStatus":
                    return {"outputActive": True}
                return {}
        settings = {"clip_seconds": 60, "clip_quality": "Small", "clip_mp4": mp4, "clips_on": True}
        c = Clips(SimpleNamespace(get=settings.get, update=settings.update), th.Event(), lambda: None)
        c._ensure_buffer(Conn())
        return calls

    def test_mp4_only_when_asked(self):
        self.assertIn(("SetProfileParameter", "RecFormat2", "fragmented_mp4"), self.run_ensure(True))
        self.assertFalse([c for c in self.run_ensure(False) if c[1] == "RecFormat2"])


if __name__ == "__main__":
    unittest.main()
