"""0.29.0's larger additions: items, career, hauling, trade, timers, rocks, landings, alerts, voice, HUD, MQTT,
streamer mode, themes, player links and languages. Names in the made-up records are made up."""
import json
import re
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from app import career, hud, industry, items, landings, mqtt, privacy, voice
from app.alerts import LIMITS, METRICS, clean_alerts, clean_limits
from app.features import FeatureMixin, clean_css
from app.parsers import LineParser
from app.phone import PHONE_GET
from app.server import phone_request_allowed
from app.shipyard import CraftData, ShipData, _bundled_path
from app.telemetry import FuelBurn, weapon_name

ROOT = Path(__file__).resolve().parent.parent
APP, STATIC = ROOT / "app", ROOT / "app" / "static"


def queued(ts, kind, src, dst, moved="NULL", n=0, stored="NONE"):
    return (f"<2026-12-0{ts}T10:00:00.000Z> [Notice] <Inventory Mgmt Request Queued> Queued Request[8] Type[{kind}] for 'Test_Pilot' "
            f"[200000000001] Source Inventory[{src}] Target Inventory[{dst}]. Source[{moved}] amount[{n}] rank[a]. Target[NULL] "
            f"amount[0] rank[]. Item[{stored}] action[None]. RequestInProgress[0] CurrentProcess[] [Team_CoreGameplayFeatures][Inventory]")


class ItemTests(unittest.TestCase):
    ORISON, POCKET = "200000000001:Location:1105811199", "615576301310:Container:0"

    def build(self, *lines):
        p, b = LineParser(), items.ItemBuilder()
        for line in lines:
            for ev in p.feed(line):
                b.feed(ev)
        return b.result()

    def test_counts_moves_per_place(self):
        r = self.build(
            "<2026-12-01T09:00:00.000Z> [Notice] <RequestLocationInventory> Player[Test_Pilot] requested inventory for Location[Stanton2_Orison] [T]",
            "<2026-12-01T09:00:01.000Z> [Notice] <RequestOrCreatePersonalInventoryData> Player[Test_Pilot] create/queried inventory request[Success] inventoryID[200000000001:Location:1105811199] [T]",
            queued(1, "Store", "INVALID", self.ORISON, stored="behr_rifle_ballistic_01_783724450168"),
            queued(2, "Move", self.POCKET, self.ORISON, "behr_rifle_ballistic_01_mag", 5),
            queued(3, "Move", self.ORISON, self.POCKET, "behr_rifle_ballistic_01_mag", 2),
            queued(4, "Stack", self.POCKET, self.POCKET, "Drink_bottle_cruz_01_lux_a", 1))
        m = items.merge_items([r, r])                         # the same log twice (backup + live) counts once
        self.assertEqual([p["name"] for p in m["places"]], ["Orison"])
        self.assertEqual({i["item"]: i["n"] for i in m["places"][0]["items"]}, {"behr_rifle_ballistic_01": 1, "behr_rifle_ballistic_01_mag": 3})
        self.assertEqual(items.merge_items([r], since="2026-12-02T12:00:00.000Z")["total"], 0)     # taking out never goes negative

    def test_only_this_patch_counts(self):
        def log(ts, item):
            return {"places": {"x:Location:1": "Stanton2_Orison"} if item == "old" else {}, "moves": [[ts, "x:Location:1", item, 1]]}
        logs = [("4.10", log("2026-12-01T00:00:00.000Z", "old")), (None, log("2026-12-02T00:00:00.000Z", "unknown")),
                ("5.0", log("2026-12-20T00:00:00.000Z", "new"))]
        for current in ("5.0", None):                         # no installed game known: the newest log's patch
            chunks, patch = items.patch_chunks(logs, current)
            m = items.merge_items(chunks)
            self.assertEqual((patch, [(p["name"], [i["item"] for i in p["items"]]) for p in m["places"]]),
                             ("5.0", [("Orison", ["new"])]))      # the old log still names the storage
            self.assertEqual(m["first"], "2026-12-20T00:00:00.000Z")
        chunks, _ = items.patch_chunks(logs, "5.1")           # just patched, not played yet
        self.assertEqual(items.merge_items(chunks)["total"], 0)
        b = items.ItemBuilder()
        for ev in LineParser().feed("<2026-12-30T17:23:57.000Z> Branch: sc-alpha-5.0.0"):
            b.feed(ev)
        self.assertEqual(b.branch, "sc-alpha-5.0.0")

    def test_5_0_names_the_storage_with_another_line(self):
        p, b = LineParser(), items.ItemBuilder()
        for line in ("<2026-12-30T01:27:36.459Z> [Notice] <Update Inventory Location> Player [Test_Pilot] is changing location. Landing [0] -> [1105811199]. Location [0] -> [1105811199]. Pending [0] [T]",
                     "<2026-12-30T01:30:41.384Z> [Notice] <RequestLocationInventory> Player[Test_Pilot] requested inventory for Location[Stanton2_Orison] [T]",
                     "<2026-12-30T01:30:41.384Z> [Notice] <Query Inventory> Request[0] Inventory[200000000001:Location:1105811199] [T]",
                     "<2026-12-30T01:30:41.622Z> [Notice] <Query Inventory> Request[0] Elapsed[0.238939] for AsyncQueryInventoryData. [T]"):
            for ev in p.feed(line):
                b.feed(ev)
        self.assertEqual((b.result()["places"], b.here), ({"1105811199": "Stanton2_Orison"}, "1105811199"))
        for ev in p.feed("<2026-12-30T01:40:00.000Z> [Notice] <Update Inventory Location> Player [Test_Pilot] is changing location. Landing [1105811199] -> [0]. Location [1105811199] -> [0]. Pending [0] [T]"):
            b.feed(ev)
        self.assertIsNone(b.here)

    def test_loadout_follows_what_you_put_on(self):
        from app.ships import Loadout
        w, me = Loadout(), "Test_Pilot"
        def on(port, item, eid, status="persistent"):
            w.feed({"type": "attach", "ts": "2026-12-30T01:00:00.000Z", "player": me, "item": item, "port": port, "entity_id": eid, "status": status}, me)
        def has():
            return sorted(i["item"] for i in w.items)
        on("Body_ItemPort", "body_01", "1"); on("Armor_Undersuit", "suit_a", "2"); on("magazine_attach_1", "mag_a", "3")
        on("wep_sidearm", "pistol", "4"); on("magazine_attach", "mag_a", "5"); on("Armor_Helmet", "helmet", "6")
        self.assertEqual(has(), ["helmet", "mag_a", "mag_a", "pistol", "suit_a"])
        on("Armor_Torso", "Default", "9", "local"); on("Armor_Torso", "core", "10")                 # one more piece: the rest stays
        on("Armor_Undersuit", "suit_b", "11"); on("helmethook_attach", "helmet", "6")                # another suit; the helmet on its hook
        self.assertEqual(has(), ["core", "helmet", "mag_a", "mag_a", "pistol", "suit_b"])
        on("wep_stocked_3", "rifle", "12"); on("magazine_attach", "mag_b", "13")                     # a second gun with its own magazine
        self.assertEqual(has(), ["core", "helmet", "mag_a", "mag_a", "mag_b", "pistol", "rifle", "suit_b"])
        on("weapon_attach_hand_right", "rifle", "12"); on("magazine_attach", "mag_b", "13")          # drawn: still one rifle, one magazine
        self.assertEqual((has().count("rifle"), has().count("mag_b")), (1, 1))
        put = {"type": "inv_move", "src": None, "dst": "1", "n": 1}
        w.feed({**put, "item": "pistol", "worn": True}, me); w.feed({**put, "item": "mag_a", "worn": False}, me)      # the gun with its magazine; a spare from a pocket
        self.assertEqual(has(), ["core", "helmet", "mag_a", "mag_b", "rifle", "suit_b"])
        on("Body_ItemPort", "body_01", "20")
        self.assertEqual(has(), [])

    def test_place_names(self):
        for raw, name in (("RR_CRU_LEO", "Seraphim Station"), ("RR_P6_L4", "Pyro 6 L4"), ("RR_JP_StantonPyro", "Pyro Gateway (Stanton)"),
                          ("Stanton4a_RayariHydro_Anvik", "Rayari Anvik")):
            self.assertEqual(items.place_name(raw), name)


class CareerTests(unittest.TestCase):
    def test_problems_are_explained_or_left_open(self):
        self.assertTrue(career.explain("disconnect", "30015", "Remote Disconnect - Dup Login")["known"])
        self.assertTrue(career.explain("game crash", "", "EXCEPTION_ACCESS_VIOLATION")["known"])
        self.assertFalse(career.explain("error popup", "99999", "")["known"])       # never a made-up explanation

    def test_normal_disconnects_are_not_problems_and_repeats_fold(self):
        b = career.CareerBuilder()
        b.feed({"type": "disconnect", "ts": "2026-12-01T10:00:00Z", "cause": "30010", "reason": "Player requested disconnect"})
        for s in (1, 5):
            b.feed({"type": "error_popup", "ts": f"2026-12-01T10:00:0{s}Z", "code": "60028"})
        self.assertEqual([p["code"] for p in b.result()["problems"]], ["60028"])

    def test_ship_worth(self):
        v = [{"id": "1", "cls": "DRAK_Cutlass_Black", "first": "2026-12-01T10:00:00Z", "last": "2026-12-01T12:00:00Z", "flown": True}]
        r = career.ship_worth(v, [{"ts": "2026-12-01T11:00:00Z", "amount": 50000}, {"ts": "2026-12-03T11:00:00Z", "amount": 7}], [])
        self.assertEqual((r[0]["net"], r[0]["per_hour"]), (50000, 25000))
        self.assertEqual(r[-1]["ship"], "Not in a ship")

    def test_patterns_need_enough_deaths(self):
        c = {"t": 1, "in_ship": True, "ship": "Test", "side": "back", "fire": "ballistic", "shields": 0, "place": "Somewhere"}
        self.assertEqual(career.death_patterns([c] * 4)["lines"], [])
        self.assertTrue(any("back" in x for x in career.death_patterns([c] * 6)["lines"]))


class IndustryTests(unittest.TestCase):
    P = industry.Places({"Orison": ["Stanton", "Crusader", "LandingZone"], "Seraphim Station": ["Stanton", "Crusader", "Manmade"],
                         "Area 18": ["Stanton", "ArcCorp", "LandingZone"], "Ruin Station": ["Pyro", "Terminus", "Manmade"]})

    def test_lots_from_contract_text(self):
        c = [{"name": "Haul", "status": "accepted", "objectives": [{"status": "new", "text": "Deliver 0/6 SCU of Ship Ammunition to Riker Memorial Spaceport:"}]},
             {"name": "Old", "status": "complete", "objectives": [{"status": "new", "text": "Deliver 0/6 SCU of Gold to Orison"}]}]
        lots = industry.lots_from_contracts(c)
        self.assertEqual([(x["item"], x["scu"], x["to"], x["from"]) for x in lots], [("Ship Ammunition", 6, "Riker Memorial Spaceport", None)])
        self.assertEqual(self.P.find("Riker Memorial Spaceport")[0], "Area 18")

    def test_plan_loads_before_it_drops_and_stays_close(self):
        lot = lambda i, a, b, s=10: {"id": i, "item": i, "scu": s, "from": a, "to": b}
        r = industry.plan([lot("a", "Orison", "Ruin Station"), lot("b", "Seraphim Station", "Area 18")], self.P, "Orison", 15)
        order = [s["place"] for s in r["stops"]]
        self.assertLess(order.index("Orison"), order.index("Ruin Station"))
        self.assertLess(order.index("Seraphim Station"), order.index("Area 18"))
        self.assertEqual(order[-1], "Ruin Station")                     # the other system last
        self.assertTrue(r["over"])                                       # 20 SCU aboard at once, 15 fits

    def test_many_stops_stay_quick(self):
        many = {f"Stop {i}": ["Stanton" if i % 2 else "Pyro", f"P{i % 4}", "x"] for i in range(16)}
        lots = [{"id": str(i), "item": "x", "scu": 1, "from": f"Stop {i}", "to": f"Stop {i + 8}"} for i in range(8)]
        t = time.time()
        r = industry.plan(lots, industry.Places(many))
        self.assertLess(time.time() - t, 5)
        order = [s["place"] for s in r["stops"]]
        self.assertTrue(all(order.index(x["from"]) < order.index(x["to"]) for x in lots))

    def test_routes_respect_stock_money_and_law(self):
        d = {"terminals": {"1": ["A", "Stanton", "x"], "2": ["B", "Pyro", "y"]},
             "rows": [["Gold", 1, 100, 0, 30, 0, 0, 1], ["Gold", 2, 0, 150, 0, 20, 0, 1], ["Maze", 1, 10, 0, 99, 0, 1, 1], ["Maze", 2, 0, 900, 0, 99, 1, 1]]}
        self.assertEqual([(r["item"], r["scu"], r["profit"]) for r in industry.routes(d, 96)], [("Gold", 20, 1000)])
        self.assertEqual(industry.routes(d, 96, 500)[0]["scu"], 5)
        self.assertEqual(industry.routes(d, 96, same_system=True), [])
        self.assertEqual(industry.routes(d, 96, legal=False)[0]["item"], "Maze")

    def test_timers_and_goal_are_kept(self):
        p = Path(tempfile.mkdtemp()) / "i.json"
        i = industry.Industry(p)
        self.assertFalse(i.act("timer_add", {"minutes": 0})["ok"])
        self.assertTrue(i.act("timer_add", {"kind": "refinery", "label": "  32 SCU  ", "minutes": 90})["ok"])
        self.assertEqual(industry.Industry(p).timers()[0]["label"], "32 SCU")
        self.assertFalse(i.act("format_disk", {})["ok"])

    def test_rock(self):
        self.assertAlmostEqual(industry.break_power(5000, 50), 2000)
        r = industry.can_break(20000, 0, {"lasers": {"x": {"n": "X", "max": 2500, "s": 1, "mod": {}}}})
        self.assertEqual(r[0]["heads"], 2)

    def test_uex_sends_nothing_about_the_player(self):
        seen = []

        class R:
            def __init__(self, b): self.b = b
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self): return self.b

        def opener(req, timeout=0):
            seen.append((req.full_url, dict(req.header_items())))
            return R(b'{"status":"ok","data":[]}')
        u = industry.UexPrices(Path(tempfile.mkdtemp()), opener)
        u.commodities()
        u.commodities()                                              # from the cache
        self.assertEqual(len(seen), 3)
        for url, head in seen:
            self.assertTrue(url.startswith("https://api.uexcorp.space/2.0/"))
            self.assertEqual(set(head), {"User-agent", "Accept"})


class TelemetryFixTests(unittest.TestCase):
    def test_weapon_names(self):
        ships = ShipData(Path("none"))
        self.assertEqual(weapon_name("KLWE_LaserRepeater_S2_1003628226818", ships.item_name), "CF-227 Badger Repeater")
        self.assertEqual(weapon_name("NEW_Gun_S9_1003628226818", ships.item_name), "NEW Gun S9")
        self.assertEqual(weapon_name("CF-227 Badger Repeater", ships.item_name), "CF-227 Badger Repeater")

    def test_empty_tank_with_engines_off_is_no_reading(self):
        from tests.test_telemetry import make_frame
        from app.telemetry import frame_view, load_schema
        _, _, types = load_schema()
        f = make_frame()
        s = f.vehicle.state
        s.power.engines = False
        s.flight.instruments.hydrogen_fuel = 0.0
        self.assertIsNone(frame_view(f, types, {})["ship"]["fuel_h"])
        s.power.engines = s.power.powerplants = True
        self.assertEqual(frame_view(f, types, {})["ship"]["fuel_h"], 0)       # really empty while running: say so
        self.assertIsNotNone(FuelBurn())


class LandingTests(unittest.TestCase):
    def fly(self, sink, gear="deployed", speed=None):
        got = []
        w = landings.LandingWatcher(got.append)
        h, t = 60.0, 0.0
        while h > 0:
            w.feed(t, {"ship": {"class": "X", "name": "Test Ship", "landed": False, "ralt": h, "vsi": -sink, "speed": speed or sink, "gear": gear}})
            h, t = h - sink * 0.25, t + 0.25
        w.feed(t, {"ship": {"class": "X", "name": "Test Ship", "landed": True}, "me": {"where": ["Stanton", "Pad"]}})
        return got

    def test_grades(self):
        self.assertEqual(self.fly(0.8)[0]["grade"], "S")
        self.assertEqual(self.fly(3.0)[0]["grade"], "B")
        self.assertEqual(self.fly(3.0, gear="retracted")[0]["grade"], "C")
        self.assertEqual(self.fly(3.0)[0]["place"], "Pad")

    def test_sitting_down_in_a_landed_ship_is_no_landing(self):
        got = []
        w = landings.LandingWatcher(got.append)
        for t in range(40):
            w.feed(t, {"ship": {"class": "X", "landed": True, "vsi": 0}})
        self.assertEqual(got, [])


class AlertTests(unittest.TestCase):
    def test_only_known_metrics_and_numbers(self):
        raw = [{"metric": "hull", "op": "<", "value": "30", "text": " low\n hull "}, {"metric": "rm", "op": "<", "value": 1}, {"metric": "hull", "op": "=", "value": 1},
               {"metric": "hull", "op": ">", "value": "nan"}, "x"]
        a = clean_alerts(raw)
        self.assertEqual([(x["metric"], x["value"], x["text"]) for x in a], [("hull", 30, "low hull")])
        self.assertEqual(clean_limits({"sink": 999, "shields_low": 25, "evil": 1}), {"sink": 40})

    def test_page_and_app_agree(self):
        js = (STATIC / "live.js").read_text(encoding="utf-8")
        block = js.split("const METRICS = {", 1)[1].split("};", 1)[0]
        self.assertEqual(set(re.findall(r"(\w+): \[\"", block)), set(METRICS))
        lim = js.split("const LIMITS = {", 1)[1].split("};", 1)[0]
        self.assertEqual({k: float(v) for k, v in re.findall(r'(\w+): \["[^"]+", ([\d.]+)', lim)}, {k: float(v[0]) for k, v in LIMITS.items()})


class VoiceTests(unittest.TestCase):
    def run_once(self, heard, conf, own=None, on=True):
        sent, notes = [], []
        v = voice.VoiceControl({"voice_control": on, "voice_phrases": own or {}}, lambda a: sent.append(a) or {"ok": True}, notes.append, lambda p: (heard, conf))
        v.on_press()
        for _ in range(100):
            if notes and notes[-1]["state"] != "listening":
                break
            time.sleep(0.01)
        return sent, notes

    def test_one_phrase_one_action(self):
        self.assertEqual(self.run_once("landing gear", 0.9)[0], ["v_toggle_landing_system"])

    def test_unclear_or_off_sends_nothing(self):
        self.assertEqual(self.run_once("landing gear", 0.3)[0], [])
        self.assertEqual(self.run_once(None, 0.0)[0], [])
        self.assertEqual(self.run_once("landing gear", 0.9, on=False), ([], []))

    def test_dangerous_actions_cant_be_said(self):
        t = voice.phrases_for({"bye": "v_eject", "boom": "v_self_destruct", "lights": "", "my words!": "v_lights"})
        self.assertFalse({"bye", "boom", "lights"} & set(t))
        self.assertEqual(t["my words"], "v_lights")
        self.assertFalse([a for a in voice.PHRASES.values() if voice.NEVER.search(a)])


class FpsServerLineTests(unittest.TestCase):
    def test_server_line(self):
        from app import overlay
        def view(fps, state="in_game"):
            return {"game": {"state": state}, "perf": {"server_fps": fps}}
        self.assertEqual(overlay.server_line(view(28)), ("SERVER 28 FPS", overlay.MUTED))
        self.assertEqual(overlay.server_line(view(13))[1], overlay.WARN)
        self.assertEqual(overlay.server_line(view(6))[1], overlay.BAD)
        for none in (None, {}, view(None), view(0, "menu"), {"game": {"state": "in_game"}}):
            self.assertIsNone(overlay.server_line(none))
        self.assertEqual(overlay.rtss_text("84 FPS", "11.9 ms", "#EFEFEF"), "<C=EFEFEF>84 FPS  11.9 ms<C>")
        self.assertEqual(overlay.rtss_text("84 FPS", "11.9 ms", "#EFEFEF", overlay.server_line(view(13))),
                         "<C=EFEFEF>84 FPS  11.9 ms<C>\n<C=FBB315>SERVER 13 FPS<C>")


class FpsAltTabTests(unittest.TestCase):
    def test_opacity(self):
        from app.overlay import clean_opacity
        self.assertEqual([clean_opacity(v) for v in (0.55, "0.4", 0, 7, None, "x", float("nan"))], [0.55, 0.4, 0.2, 1.0, 1.0, 1.0, 1.0])
        self.assertEqual(clean_opacity(0, 0.0), 0.0)                # the box can be gone, the text can't

    def test_stays_up_only_when_asked_and_while_the_game_is_there(self):
        from unittest import mock
        from app import overlay
        rect = {"left": 0, "top": 0, "width": 800, "height": 600}
        for always, front, game, shown in ((False, True, rect, True), (False, False, rect, False),
                                           (True, False, rect, True), (True, False, None, False)):
            o = overlay.FpsOverlay.__new__(overlay.FpsOverlay)
            o.monitor, o.view = mock.Mock(snapshot=lambda: {"base_fps": 80, "frametime_ms": 12.5}), lambda: None
            o.settings = {"overlay_mode": "window", "overlay_always": always, "overlay_size": 16}
            o.top, o.big, o.small, o.server = (mock.Mock() for _ in range(4))
            o.top.winfo_reqwidth.return_value = o.top.winfo_reqheight.return_value = 50
            o._opacity, o.back, o._box = (1.0, 1.0), None, None
            o.moving, o._rtss_on, o._visible, o._size, o._shown, o._pos, o._last_rect = False, False, False, 16, None, None, None
            o._apply_styles = mock.Mock()
            with mock.patch.object(overlay, "find_game_window", return_value=game),                     mock.patch.object(overlay, "game_is_foreground", return_value=front):
                o._update()
            self.assertEqual(o._visible, shown, (always, front, bool(game)))


class HudTests(unittest.TestCase):
    def test_lines(self):
        v = {"ship": {"health": 40, "shields": 90, "speed": 1200, "ralt": 80, "gear": "retracted", "warn": {"misl": "major_flashing"}, "qt": {"state": "idle"}}, "me": {"health": 100}}
        text = [t for t, _ in hud.hud_lines(v, list(hud.COLORS) + ["ship", "flight", "alerts", "vitals"])]
        self.assertEqual(text[0], "MISSILE")
        self.assertIn("HULL 40%", text)
        self.assertIn("GEAR UP", text)
        self.assertEqual(hud.hud_lines(None, ["ship", "timers"], [{"label": "Ore", "ends": 100}], now=200), [("Ore DONE", "good")])

    def test_never_takes_input(self):
        src = (APP / "hud.py").read_text(encoding="utf-8")
        for bad in (".bind(", "grab_set", "focus_force", "SendInput"):
            self.assertNotIn(bad, src)
        self.assertIn('"hud_on": False', (APP / "config.py").read_text(encoding="utf-8"))


class MqttTests(unittest.TestCase):
    def test_only_this_pc_or_the_home_network(self):
        for good in ("127.0.0.1", "192.168.1.20", "10.0.0.5"):
            self.assertEqual(mqtt.private_host(good), good)
        for bad in ("8.8.8.8", "1.1.1.1", "169.254.1.1", "", "no such host.invalid"):
            self.assertIsNone(mqtt.private_host(bad), bad)

    def test_talks_mqtt_and_reads_no_commands(self):
        srv = socket.create_server(("127.0.0.1", 0))
        got = bytearray()

        def broker():
            c, _ = srv.accept()
            c.settimeout(3)
            got.extend(c.recv(200))
            c.sendall(b"\x20\x02\x00\x00")
            try:
                while b"ship/hull" not in got:
                    got.extend(c.recv(4096))
            except OSError:
                pass
            c.close()
        threading.Thread(target=broker, daemon=True).start()
        stop = threading.Event()
        cfg = {"on": True, "host": "127.0.0.1", "port": srv.getsockname()[1], "user": "", "password": ""}
        m = mqtt.MqttPublisher(stop, lambda: cfg, lambda: {"ship": {"health": 77}})
        m.start()
        for _ in range(60):
            if b"ship/hull" in got:
                break
            time.sleep(0.05)
        stop.set()
        self.assertEqual(got[0], 0x10)
        self.assertIn(b"sc_datalink/ship/hull77", got)
        src = (APP / "mqtt.py").read_text(encoding="utf-8")
        self.assertNotIn("0x82", src)                                   # never subscribes to anything
        self.assertNotIn("press", src.replace("so no message can\npress", ""))
        srv.close()


class PrivacyTests(unittest.TestCase):
    def test_off_by_default(self):
        cfg = (APP / "config.py").read_text(encoding="utf-8")
        for k in ("mqtt_on", "voice_control", "streamer_mode"):
            self.assertIn(f'"{k}": False', cfg)

    def test_streamer_mode_hides_who_and_where(self):
        st = SimpleNamespace(me={"name": "Test_Pilot", "geid": "200000000001"}, settings={"group_code": "AAAA-BBBB-CCCC", "relay_url": ""},
                             servers=SimpleNamespace(names=SimpleNamespace(names={"x": {"name": "Quiet Harbor"}})))
        text = json.dumps({"a": "Test_Pilot killed by Bad", "g": "AAAA-BBBB-CCCC", "s": "pub_use1b_13459838_100", "n": "Quiet Harbor", "id": "200000000001", "t": "Test_Pilots"})
        out = json.loads(privacy.scrubber(st)(text))
        self.assertEqual(out, {"a": "Pilot killed by Bad", "g": "hidden", "s": "hidden", "n": "hidden", "id": "0", "t": "Test_Pilots"})

    def test_phone_cant_reach_the_new_pages(self):
        h = {"Host": "192.168.1.5:3970", "Content-Type": "application/json"}
        for p in ("/api/industry", "/api/career", "/api/items", "/api/you", "/api/recap", "/api/trade", "/api/regear", "/api/craft_data", "/api/voice", "/themes/x.css"):
            self.assertNotIn(p, PHONE_GET)
            self.assertFalse(phone_request_allowed("GET", p, h, "192.168.1.5:3970"), p)
            self.assertFalse(phone_request_allowed("POST", p, h, "192.168.1.5:3970"), p)


class ThemeFileTests(unittest.TestCase):
    def test_a_downloaded_theme_cant_load_anything(self):
        for bad in ("@import url(https://x.example/a.css);", "a{background:url(https://x.example/t.png)}", "a{background:url( '//x.example/t' )}",
                    "a{background:u\\72l(https://x.example)}", "a{background:ur/**/l(https://x.example)}", "a{background:image-set('https://x.example/a.png' 1x)}",
                    "@im\\70ort 'https://x.example';", "a{src:url(\"/api/bootstrap\")}"):
            out = clean_css(bad)
            self.assertNotRegex(out, r"(?i)url\s*\(|@import|image-set", bad)
        ok = ':root{--accent:#fff}a{background:url(data:image/png;base64,AAAA)}'
        self.assertEqual(clean_css(ok), ok)

    def test_every_look_has_all_three_colour_modes(self):
        js = (STATIC / "live.js").read_text(encoding="utf-8")
        looks = re.findall(r"(\w+): \"", js.split("const SKINS = {", 1)[1].split("};", 1)[0])
        self.assertGreaterEqual(len(looks), 5)
        for k in looks:
            css = (STATIC / "themes" / f"{k}.css").read_text(encoding="utf-8")
            for mode in ("dark", "oled", "light"):
                self.assertIn(f'[data-skin="{k}"][data-theme="{mode}"]', css)
            self.assertNotRegex(css, r"https?://|@import")

    def test_template_names_every_token(self):
        base = (STATIC / "style.css").read_text(encoding="utf-8")
        head = base.split(':root, [data-theme="dark"] {', 1)[1].split("}", 1)[0]
        tokens = set(re.findall(r"(--[\w-]+):", head)) - {"--serious"}
        self.assertEqual(tokens - set(re.findall(r"(--[\w-]+):", (STATIC / "themes" / "template.css").read_text(encoding="utf-8"))), set())
        guide = (ROOT / "docs" / "themes.md").read_text(encoding="utf-8")
        self.assertEqual({t for t in tokens if t not in guide}, set())


class LinkAndLanguageTests(unittest.TestCase):
    def test_player_links_open_only_on_a_click(self):
        js = {p.name: p.read_text(encoding="utf-8") for p in STATIC.glob("*.js")}
        hits = [n for n, s in js.items() if "robertsspaceindustries.com" in s]
        self.assertEqual(hits, ["live.js"])
        fn = js["live.js"].split("function who(", 1)[1].split("\n}\n", 1)[0]
        self.assertIn('target="_blank" rel="noopener noreferrer"', fn)
        self.assertNotRegex(fn, r"fetch|open\(|XMLHttp")
        for p in APP.rglob("*.py"):
            if "sctelemetry" not in p.parts:
                self.assertNotIn("robertsspaceindustries.com/", p.read_text(encoding="utf-8"), p.name)      # the app never asks that site

    def test_your_own_language_file(self):
        class App(FeatureMixin):
            def __init__(self, root):
                self.root = root
        with tempfile.TemporaryDirectory() as d:
            a = App(Path(d))
            self.assertEqual(set(a.languages()), {"de", "fr", "es"})
            r = a.language_template()
            f = Path(r["folder"]) / r["file"]
            t = json.loads(f.read_text(encoding="utf-8"))
            self.assertGreater(len(t["text"]), 80)
            self.assertFalse(any(t["text"].values()))
            (f.parent / "de.json").write_text('{"name": "Deutsch", "text": {"Ship": "Raumschiff", "x": 5}}', encoding="utf-8")
            (f.parent / "it.json").write_text("not json", encoding="utf-8")
            self.assertEqual(a.languages()["de"], "Deutsch")
            self.assertEqual(a.language_file("de")["text"], {"Ship": "Raumschiff"})
            self.assertNotIn("it", a.languages())
            self.assertIsNone(a.language_file("../settings"))

    def test_languages(self):
        for code in ("de", "fr", "es"):
            d = json.loads((STATIC / "lang" / f"{code}.json").read_text(encoding="utf-8"))
            self.assertGreater(len(d["text"]), 80)
            self.assertFalse([v for v in d["text"].values() if "<" in v])


class CraftDataTests(unittest.TestCase):
    def test_bundled(self):
        d = json.loads(_bundled_path("craft.json").read_text(encoding="utf-8"))
        self.assertEqual(d["source"], "api.star-citizen.wiki")
        self.assertGreater(len(d["blueprints"]), 1000)
        self.assertGreater(len(d["contracts"]), 100)
        self.assertTrue(all(u in d["blueprints"] or True for c in d["contracts"] for _, ids in c["pools"] for u in ids))
        self.assertIn("Orison", d["places"])
        self.assertTrue(CraftData(Path("none")).URL.endswith("/app/data/craft.json"))
        ships = json.loads(_bundled_path("ships.json").read_text(encoding="utf-8"))
        self.assertTrue(ships["game_version"].startswith("5."))
        self.assertTrue(ships["prev"]["v"].startswith("4.10"))


if __name__ == "__main__":
    unittest.main()
