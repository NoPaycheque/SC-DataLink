"""0.30.0 additions next to the telemetry: stream overlays (obs.html / obs.js), the read-only GET /api/live, and the
spoken callouts / landing view in app.js. All of them only show or say things; none may send anything to the game."""
import re
import unittest
from pathlib import Path

from app.server import Broadcaster, phone_request_allowed

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"


class OverlayTests(unittest.TestCase):
    def test_overlay_only_listens(self):
        js = (STATIC / "obs.js").read_text(encoding="utf-8")
        self.assertIn('new EventSource("/events?overlay=1")', js)
        for bad in ("fetch(", "XMLHttpRequest", "post(", "game_action", "http://", "https://", "WebSocket"):
            self.assertNotIn(bad, js, bad)

    def test_an_overlay_is_not_a_dashboard_tab(self):
        b = Broadcaster()
        tab, ovl = b.add(), b.add(overlay=True)
        self.assertEqual((b.count, b.tabs), (2, 1))
        b.remove(tab)
        self.assertEqual((b.count, b.tabs), (1, 0))     # the app still opens the dashboard at start
        b.remove(ovl)
        self.assertEqual((b.count, b.tabs), (0, 0))

    def test_which_tab_is_open(self):
        b = Broadcaster()
        b.shows("a", "mining")                          # not listening: doesn't count
        self.assertFalse(b.showing("mining"))
        q, other = b.add(page="a"), b.add(page="b")
        b.shows("a", "mining")
        b.shows("b", "ship")
        self.assertTrue(b.showing("mining"))
        q2 = b.add(page="a")                            # reconnected before the old connection was noticed as gone
        b.remove(q)
        self.assertTrue(b.showing("mining"))
        b.shows("a", "combat")
        self.assertFalse(b.showing("mining"))
        b.shows("a", "mining")
        b.remove(q2)                                    # page closed
        self.assertFalse(b.showing("mining"))
        b.remove(other)
        self.assertEqual((b._pages, b._shows), ({}, {}))

    def test_start_and_control_window_count_tabs_not_overlays(self):
        self.assertIn("app.broadcaster.tabs", (ROOT / "app" / "main.py").read_text(encoding="utf-8"))
        self.assertIn("self.app.broadcaster.tabs", (ROOT / "app" / "control_window.py").read_text(encoding="utf-8"))


class LiveApiTests(unittest.TestCase):
    def test_read_only_and_pc_only(self):
        src = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        get_part, post_part = src.split("def do_POST", 1)
        self.assertIn('"/api/live"', get_part)
        self.assertNotIn('"/api/live"', post_part.split("def phone_request_allowed", 1)[0])
        self.assertNotIn("Access-Control-Allow-Origin", src)            # other websites can't read it
        h = {"Host": "192.168.1.5:3970"}
        self.assertFalse(phone_request_allowed("GET", "/api/live", h, "192.168.1.5:3970"))

    def test_live_api_sends_no_actions(self):
        core = (ROOT / "app" / "core.py").read_text(encoding="utf-8")
        body = core.split("def live_api", 1)[1].split("\n    def ", 1)[0]
        self.assertNotIn("game_action", body)
        self.assertNotIn("press", body)
        self.assertIn('"v": 1', body)


class CalloutTests(unittest.TestCase):
    def test_callouts_and_landing_view_only_speak_and_draw(self):
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        for fn in ("calloutsSpoken", "approach", "landPanel"):
            m = re.search(r"function %s\(.*?\n}\n" % fn, js, re.S)
            self.assertIsNotNone(m, fn)
            self.assertNotIn("post(", m.group(0), fn)
            self.assertNotIn("game_action", m.group(0), fn)
        self.assertIn('"tm_voice_land"', (ROOT / "app" / "config.py").read_text(encoding="utf-8"))
        phone = (ROOT / "app" / "phone.py").read_text(encoding="utf-8")
        for k in ("tm_voice_land", "tm_voice_combat", "tm_voice_qt", "tm_land_view"):
            self.assertIn(f'"{k}"', phone)                                 # the paired phone speaks too


class ThemeTests(unittest.TestCase):
    def test_three_themes_and_follow_windows(self):
        css = (STATIC / "style.css").read_text(encoding="utf-8")
        for t in ("dark", "oled", "light"):
            self.assertIn(f'[data-theme="{t}"]', css)
        oled = css.split('[data-theme="oled"] {', 1)[1].split("}", 1)[0]
        self.assertIn("--page: #000000", oled)                    # true black
        self.assertIn("--surface: #000000", oled)
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn("prefers-color-scheme: dark", js)
        for k in ("auto", "dark", "oled", "light"):
            self.assertRegex(js, r"const THEMES = \{[^}]*\b%s:" % k)
        page = (STATIC / "index.html").read_text(encoding="utf-8")
        panes, links = re.findall(r'data-pane="(\w+)"', page), re.findall(r'data-set="(\w+)"', page)
        self.assertEqual(panes, links)                                              # every settings section can be opened
        ids = re.findall(r'\bid="([^"]+)"', page)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn('id="set-theme"', (STATIC / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
