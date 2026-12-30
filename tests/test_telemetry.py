"""Star Citizen's game telemetry (telemetry.py, 5.0+). Frames are built with CIG's own schema classes, and the client
is tested end to end against a fake GameTelemetryService that checks the passphrase the way the game does
(UNAUTHENTICATED for a wrong one). Values are made up."""
import socket
import tempfile
import threading
import time
import unittest
from concurrent import futures
from pathlib import Path
from unittest import mock

import grpc

from app import telemetry
from app.config import Settings
from app.sctelemetry import api_pb2, types_pb2 as T
from app.telemetry import TelemetryClient, frame_view


def make_frame(seq=1, balance=12345, player="Test_Pilot", events=(), contract_rev=None, contract=True, ship=True,
               debug=True):
    f = api_pb2.TelemetryStreamResponse()
    f.header.sequence = seq
    f.header.game_time_unix_ms = 1797000000000 + seq * 50
    f.game.state = T.GAME_STATE_IN_GAME
    f.game.game_mode = "SC_Default"
    if debug:
        d = f.game.debug
        d.fps, d.frame_time_ms, d.main_thread_ms, d.render_thread_ms, d.gpu_ms = 62.4, 16.0, 12.3, 9.1, 10.04
        d.vram.used_mb, d.vram.budget_mb = 9000, 16000
        d.network.ping_ms, d.network.packet_loss_percent = 41.6, 0.0
        d.server.fps = 18.2
        d.shard_id, d.shard_name = "pub_use1b_13459838_100", "some_server_name"
    a = f.actor
    a.vitals.health.current, a.vitals.health.max = 75, 100
    a.vitals.oxygen.current, a.vitals.oxygen.max = 0.5, 1
    a.vitals.body_temperature.current, a.vitals.body_temperature.max = 36.94, 42
    a.vitals.heart_rate = 81.6
    a.vitals.thirst.current, a.vitals.thirst.max = 20, 100
    a.vitals.hunger.current, a.vitals.hunger.max = 64, 100
    a.vitals.gravity, a.vitals.pressure = 0.981, 1.0
    a.environment.external_temperature, a.environment.ambient_radiation_rate = -12.4, 0.004
    st = a.state
    st.locomotion = T.ACTOR_LOCOMOTION_STATE_SEATED
    st.crew_role = T.ACTOR_CREW_ROLE_PILOT
    st.seat_name = "Seat_Pilot_123456789"
    st.uec_balance = balance
    st.operator_mode = T.ACTOR_OPERATOR_MODE_FLIGHT
    st.crime_stat = 0
    st.player_name = player
    for lid, name in (("Stanton", "Stanton"), ("Crusader", "Crusader"), ("CRU-L1", "CRU-L1 Ambitious Dream Station")):
        loc = st.location.hierarchy.add()
        loc.id, loc.display_name = lid, name
    st.location.jurisdiction.display_name = "Crusader Industries"
    st.location.armistice_zone = True
    if contract_rev is not None:
        st.tracked_contract.revision = contract_rev
        if contract:
            det = st.tracked_contract.details
            det.title, det.giver_name = "Deliver cargo", "Covalex"
            det.current_objective.text = "Deliver 3/5 boxes to Area18"
            det.objectives_completed, det.objectives_total = 1, 3
    if ship:
        s = f.vehicle.state
        s.name, s.class_name, s.manufacturer = "Drake Cutlass Black", "DRAK_Cutlass_Black", "Drake Interplanetary"
        s.health = 0.873
        s.shields.level = 0.5
        s.shields.faces.extend([0.5, 0.25])
        s.master_mode.mode, s.master_mode.spooled = T.VEHICLE_MASTER_MODE_NAVIGATION, True
        q = s.quantum_travel
        q.state = T.QUANTUM_TRAVEL_STATE_TRAVELING
        q.spool_ratio, q.calibration_ratio = 1.0, 1.0
        q.destination.display_name = "Hurston"
        q.eta_seconds, q.remaining_distance_m = 42.4, 1_500_000
        s.flight.instruments.speed = 211.7
        s.flight.instruments.hydrogen_fuel = 0.8
        s.flight.instruments.quantum_fuel = 0.613
        s.flight.state.gear = T.VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED
        s.annunciators.pwr = T.VehicleAnnunciator.ANNUNCIATOR_STATE_NOMINAL
        s.annunciators.misl = T.VehicleAnnunciator.ANNUNCIATOR_STATE_MAJOR_FLASHING
        s.flight.instruments.boost.reserves = 0.354
        s.flight.instruments.g_meter.current, s.flight.instruments.g_meter.max = 3.14, 9
        p = s.power
        p.powerplants = p.engines = p.weapons = p.coolers = p.life_support = p.gravity_generators = p.sensors = True
        p.shield_emitters = True                        # shield_generators left off
        fs = s.flight.settings
        fs.ifcs_coupled.enabled, fs.ifcs_coupled.active = True, True
        fs.ifcs_g_safe.enabled, fs.ifcs_g_safe.active = True, False
        fs.ifcs_cruise_mode.active = True                # not fitted (enabled False): left out
        s.flight.instruments.altitude, s.flight.instruments.radar_altitude = 1234.4, 310.2
        s.flight.instruments.vertical_speed_indicator, s.flight.instruments.heading = -4.26, 359.7
        s.doors.open_state = T.VehicleDoorState.DOOR_OPEN_STATE_CLOSED
        s.doors.lock_state = T.VehicleDoorState.DOOR_LOCK_STATE_LOCKED
        s.type = T.VEHICLE_TYPE_SPACESHIP
        w = f.weapons
        w.preset_name = "All Weapons"
        w.settings.use_lag_pips, w.settings.precision_lines = True, False
        f.turret.light_amplification = True            # in a manned turret: its canopy's night vision counts
        for ready in (True, True, False):
            w.weapons.add(name="Laser Repeater", is_powered=True, ready_to_fire=ready, contained_in_preset=ready)
        w.countermeasures.add(type=T.Countermeasures.COUNTERMEASURE_TYPE_DECOY, amount=12)
        w.countermeasures.add(type=T.Countermeasures.COUNTERMEASURE_TYPE_DECOY, amount=8)
        w.countermeasures.add(type=T.Countermeasures.COUNTERMEASURE_TYPE_NOISE, amount=6)
    for e in events:
        f.events.events.add().type = e
    return f


class FrameViewTests(unittest.TestCase):
    def test_no_reading_values_are_left_out(self):
        # seen in players' captures: float max for radar altitude with no ground, -273.15 C in vacuum / at spawn
        f = make_frame()
        f.vehicle.state.flight.instruments.radar_altitude = 3.4028234663852886e38
        f.actor.environment.external_temperature = -273.15
        v = frame_view(f, T, {})
        self.assertIsNone(v["ship"]["ralt"])
        self.assertIsNone(v["me"]["ext_temp"])
        self.assertEqual(frame_view(make_frame(), T, {})["ship"]["ralt"], 310)

    def test_an_injury_lowering_the_health_maximum(self):
        memo = {}
        frame_view(make_frame(), T, {}, memo)                       # healthy: max 100
        self.assertNotIn("health_cap", frame_view(make_frame(), T, {}, memo)["me"])
        f = make_frame()
        f.actor.vitals.health.current, f.actor.vitals.health.max = 80, 80
        me = frame_view(f, T, {}, memo)["me"]
        self.assertEqual((me["health"], me["health_cap"]), (100, 80))  # full of what's left; 80 % of a healthy max

    def test_fuel_time_left_at_this_burn(self):
        fb = telemetry.FuelBurn()
        self.assertIsNone(fb.feed(0, "ship", 0.50))
        self.assertIsNone(fb.feed(10, "ship", 0.49))                # not long enough to go by yet
        self.assertEqual(fb.feed(20, "ship", 0.48), 8)              # 1 % per 10 s: 48 % lasts 480 s
        self.assertIsNone(fb.feed(25, "ship", 0.90))                # refuelled: start over
        self.assertIsNone(fb.feed(25, "other", 0.40))               # another ship: start over
        for t in range(26, 100):
            left = fb.feed(t, "other", 0.40)                        # not burning: no estimate
        self.assertIsNone(left)

    def test_speed_change(self):
        sc = telemetry.SpeedChange()
        self.assertIsNone(sc.feed(0, "ship", 100))
        for i in range(1, 21):
            a = sc.feed(i * .05, "ship", 100 + 40 * i * .05)
        self.assertEqual(a, 40)
        for i in range(21, 41):
            a = sc.feed(i * .05, "ship", 140 - 60 * (i - 20) * .05)
        self.assertEqual(a, -60)
        for i in range(41, 61):
            a = sc.feed(i * .05, "ship", 80 + (i % 2) * .01)
        self.assertEqual(a, 0)                                      # steady
        self.assertIsNone(sc.feed(3.05, "other", 300))              # another ship: start over
        self.assertIsNone(sc.feed(9, "other", 0))                   # a gap: start over

    def test_speed_change_in_cooldown_but_not_in_a_jump(self):
        c = telemetry.TelemetryClient(threading.Event(), lambda: (False, "", 0))
        def fly(t0, state, n=20):
            for i in range(n):
                f = make_frame()
                f.vehicle.state.quantum_travel.state = T.QuantumTravelState.Value("QUANTUM_TRAVEL_STATE_" + state)
                f.vehicle.state.flight.state.is_landed = False
                f.vehicle.state.flight.instruments.speed = 100 + 2 * i          # 40 m/s² at 20 frames a second
                with mock.patch.object(telemetry.time, "time", return_value=t0 + i * .05):
                    c._frame(f, T)
            return c.view["ship"].get("acc")
        self.assertIsNone(fly(1000, "TRAVELING"))
        self.assertIsNone(fly(1001, "COOLDOWN"))         # just out of quantum: not your brakes
        self.assertAlmostEqual(fly(1010, "COOLDOWN"), 40, delta=.2)

    def test_full_frame(self):
        v = frame_view(make_frame(contract_rev=1), T, {})
        self.assertEqual(v["game"], {"state": "in_game", "menu": False, "mode": "SC_Default"})
        self.assertEqual(v["perf"]["fps"], 62)
        self.assertEqual((v["perf"]["gpu_ms"], v["perf"]["vram"], v["perf"]["server_fps"]), (10.0, [9000, 16000], 18))
        self.assertEqual(v["perf"]["shard_name"], "some_server_name")
        me = v["me"]
        self.assertEqual((me["health"], me["oxygen"], me["temp"], me["bpm"]), (75, 50, 36.9, 82))
        self.assertEqual((me["on"], me["role"], me["seat"], me["mode"]), ("seated", "pilot", "Seat_Pilot", "flight"))
        self.assertEqual(me["balance"], 12345)
        self.assertEqual(me["where"], ["Stanton", "Crusader", "CRU-L1 Ambitious Dream Station"])
        self.assertEqual((me["law"], me["armistice"]), ("Crusader Industries", True))
        ship = v["ship"]
        self.assertEqual((ship["name"], ship["health"], ship["shields"], ship["faces"]), ("Drake Cutlass Black", 87, 50, [50, 25]))
        self.assertEqual(ship["qt"], {"state": "traveling", "spool": 100, "cal": 100, "dest": "Hurston", "eta": 42, "km": 1500})
        self.assertEqual((ship["speed"], ship["fuel_h"], ship["fuel_q"], ship["gear"]), (212, 80, 61, "retracted"))
        self.assertEqual(ship["warn"], {"misl": "major_flashing"})       # nominal / off aren't warnings
        # for the Ship tab
        self.assertEqual((ship["boost"], ship["boost_low"], ship["g"]), (35, False, 3.1))
        self.assertEqual(ship["power_off"], ["shield_generators"])
        self.assertEqual((ship["guns"], ship["preset"]), ([2, 3], "All Weapons"))
        self.assertEqual(ship["cm"], {"decoy": 20, "noise": 6})            # pods of one kind add up
        self.assertEqual(v["contract"]["objective"], "Deliver 3/5 boxes to Area18")
        self.assertEqual(v["events"], [])
        # on-foot vitals panel
        self.assertEqual((me["thirst"], me["hunger"], me["gravity"], me["pressure"], me["ext_temp"], me["rad"]),
                         (20, 64, 0.98, 1.0, -12, 0.004))
        # MFD pages
        self.assertEqual(ship["power"]["shield_generators"], False)
        self.assertEqual(ship["power"]["engines"], True)
        self.assertEqual(ship["ann"]["misl"], "major_flashing")
        self.assertEqual(ship["ann"]["pwr"], "nominal")
        self.assertEqual(ship["ifcs"], {"coupled": True, "g_safe": False})
        self.assertEqual((ship["alt"], ship["ralt"], ship["vsi"], ship["heading"]), (1234, 310, -4.3, 0))
        self.assertEqual(ship["doors"], {"open": "closed", "lock": "locked"})
        self.assertEqual(ship["type"], "spaceship")
        self.assertEqual(ship["weapons"][2], ["Laser Repeater", True, False, False])
        self.assertFalse(ship["staggered"])
        # 0.26.0: peak G, night vision, weapon HUD settings (lit Controls), the contract's id
        self.assertEqual(ship["g_max"], 9)
        self.assertTrue(ship["light_amp"])
        self.assertEqual((ship["wpn_set"]["lag_pip"], ship["wpn_set"]["prec_lines"]), (True, False))
        self.assertEqual(v["contract"]["id"], "Deliver cargo")          # no contract_id: falls back to the title

    def test_contract_details_are_kept_between_revisions(self):
        # The game sends the details once per revision; frames in between only carry the revision.
        cache = {}
        frame_view(make_frame(contract_rev=4), T, cache)
        v = frame_view(make_frame(contract_rev=4, contract=False), T, cache)
        self.assertEqual(v["contract"]["title"], "Deliver cargo")
        v = frame_view(make_frame(contract_rev=5, contract=False), T, cache)
        self.assertNotIn("contract", v)                                  # new revision, details not here yet
        self.assertTrue(v["contract_pending"])                           # ...which isn't "no contract" (game notices)
        v = frame_view(make_frame(), T, cache)                           # no tracked contract any more
        self.assertNotIn("contract", v)
        self.assertEqual(cache, {})

    def test_no_balance_before_the_server_sent_the_player(self):
        self.assertIsNone(frame_view(make_frame(player=""), T, {})["me"]["balance"])

    def test_events_and_values_newer_than_our_schema(self):
        v = frame_view(make_frame(events=[T.GameEvent.GAME_EVENT_TYPE_ACTOR_DEAD, 99]), T, {})
        self.assertEqual(v["events"], ["actor_dead"])                    # 99 = an event a later patch added
        f = make_frame()
        f.vehicle.state.master_mode.mode = 42
        self.assertIsNone(frame_view(f, T, {})["ship"]["mode"])

    def test_main_menu_frame(self):
        f = api_pb2.TelemetryStreamResponse()
        f.game.state = T.GAME_STATE_FRONT_END
        v = frame_view(f, T, {})
        self.assertEqual(v, {"game": {"state": "front_end", "menu": False, "mode": None}, "events": []})


# ------------------------------------------------------------------ a fake game
class FakeGame:
    """GameTelemetryService on a free localhost port: checks "authorization: Bearer <passphrase>" like the game."""

    def __init__(self, passphrase="Secret-123", frames=(), actions=(), actions_on=True):
        self.passphrase = passphrase
        self.frames = list(frames)
        self.calls = 0
        self.seen_auth = []
        self.actions = list(actions)          # (name, category) the game lists
        self.actions_on = actions_on          # the game's "Game Telemetry Actions" switch
        self.triggered = []                   # (name, hold_ms or None) for every TriggerGameAction received
        self.server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
        handler = grpc.method_handlers_generic_handler("sc.game.telemetry.v1.GameTelemetryService", {
            "TelemetryStream": grpc.unary_stream_rpc_method_handler(
                self._stream, request_deserializer=api_pb2.TelemetryStreamRequest.FromString,
                response_serializer=api_pb2.TelemetryStreamResponse.SerializeToString),
            "ListTriggerableActions": grpc.unary_unary_rpc_method_handler(
                self._list, request_deserializer=api_pb2.ListTriggerableActionsRequest.FromString,
                response_serializer=api_pb2.ListTriggerableActionsResponse.SerializeToString),
            "TriggerGameAction": grpc.unary_unary_rpc_method_handler(
                self._trigger, request_deserializer=api_pb2.TriggerGameActionRequest.FromString,
                response_serializer=api_pb2.TriggerGameActionResponse.SerializeToString)})
        self.server.add_generic_rpc_handlers((handler,))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.server.add_insecure_port(f"127.0.0.1:{self.port}")
        self.server.start()

    def _stream(self, request, context):
        self.calls += 1
        auth = dict(context.invocation_metadata()).get("authorization")
        self.seen_auth.append(auth)
        if auth != f"Bearer {self.passphrase}":
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "wrong passphrase")
        for f in self.frames:
            yield f
            time.sleep(0.05)
        while context.is_active():          # the game keeps the stream open
            time.sleep(0.05)

    def _auth(self, context):
        if dict(context.invocation_metadata()).get("authorization") != f"Bearer {self.passphrase}":
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "wrong passphrase")

    def _list(self, request, context):
        self._auth(context)
        r = api_pb2.ListTriggerableActionsResponse()
        for name, cat in self.actions:
            r.actions.add(action_name=name, category=cat)
        return r

    def _trigger(self, request, context):
        self._auth(context)
        if not self.actions_on:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "trigger actions are disabled")
        self.triggered.append((request.action_name, request.hold_ms if request.HasField("hold_ms") else None))
        ok = request.action_name in {n for n, _ in self.actions}
        return api_pb2.TriggerGameActionResponse(
            status=api_pb2.TRIGGER_GAME_ACTION_STATUS_OK if ok else api_pb2.TRIGGER_GAME_ACTION_STATUS_UNKNOWN_ACTION)

    def stop(self):
        self.server.stop(0)


def wait_for(pred, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.events, self.balances = [], []
        self.cfg = [True, "Secret-123", 0]

    def tearDown(self):
        self.stop.set()
        if hasattr(self, "client"):
            self.client.close()
            self.client.join(5)
        if hasattr(self, "game"):
            self.game.stop()

    def start(self, game):
        self.game = game
        self.cfg[2] = game.port
        self.client = TelemetryClient(self.stop, lambda: tuple(self.cfg), on_event=self.events.append,
                                      on_balance=self.balances.append)
        self.client.start()

    def test_streams_frames_events_and_a_stable_balance(self):
        # 500 for 6 frames (0.3 s), a 1-frame blip to 450 (not held: not recorded), then 400
        frames = [make_frame(seq=i, balance=500 if i < 7 else 450 if i == 7 else 400) for i in range(1, 14)]
        frames.insert(9, make_frame(seq=99, balance=400, events=[T.GameEvent.GAME_EVENT_TYPE_ACTOR_DEAD]))
        with mock.patch.object(telemetry, "BALANCE_STABLE_S", 0.1):
            self.start(FakeGame(frames=frames))
            self.assertTrue(wait_for(lambda: self.client.live and 400 in self.balances), self.client.status)
        self.assertEqual(self.game.seen_auth[0], "Bearer Secret-123")
        self.assertEqual(self.client.status, "live")
        self.assertEqual(self.events, ["actor_dead"])
        self.assertEqual(self.balances, [500, 400])
        self.assertTrue(self.client.balance_live())
        info = self.client.info()
        self.assertEqual(info["view"]["ship"]["name"], "Drake Cutlass Black")
        self.assertNotIn("Secret-123", repr(info))                       # the passphrase never leaves the client

    def test_wrong_passphrase_is_not_retried_until_it_changes(self):
        self.cfg[1] = "Old-one"
        self.start(FakeGame(frames=[make_frame()]))
        self.assertTrue(wait_for(lambda: "refused" in self.client.status), self.client.status)
        time.sleep(2.5)                                                  # longer than the retry wait
        self.assertEqual(self.game.calls, 1)
        self.cfg[1] = "Secret-123"
        self.client.reconfigure()
        self.assertTrue(wait_for(lambda: self.client.live), self.client.status)
        self.assertEqual(self.game.calls, 2)

    def test_no_passphrase_or_off_means_no_connection(self):
        self.cfg[0] = False
        self.start(FakeGame())
        self.assertTrue(wait_for(lambda: self.client.status == "off"))
        self.cfg[0], self.cfg[1] = True, ""
        self.client.reconfigure()
        self.assertTrue(wait_for(lambda: "passphrase" in self.client.status))
        self.assertEqual(self.game.calls, 0)

    def test_game_not_running(self):
        with socket.socket() as s:                      # a port nothing listens on
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.client = TelemetryClient(self.stop, lambda: (True, "x", port))
        self.client.start()
        self.assertTrue(wait_for(lambda: self.client.status.startswith("waiting for Star Citizen")), self.client.status)
        self.assertFalse(self.client.live)
        self.assertIsNone(self.client.info()["view"])

    def test_game_closing_ends_live(self):
        self.start(FakeGame(frames=[make_frame()]))
        self.assertTrue(wait_for(lambda: self.client.live), self.client.status)
        self.game.stop()
        self.assertTrue(wait_for(lambda: not self.client.live and self.client.status != "live"), self.client.status)


class SettingsSecretTests(unittest.TestCase):
    def test_passphrase_is_not_in_what_the_dashboard_gets(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(Path(d) / "settings.json")
            self.assertEqual(s.public()["telemetry_passphrase_set"], False)
            s.update({"telemetry_passphrase": "Secret-123"})
            pub = s.public()
            self.assertEqual((pub["telemetry_passphrase"], pub["telemetry_passphrase_set"]), ("", True))
            self.assertEqual(s.get("telemetry_passphrase"), "Secret-123")


class ClipTests(unittest.TestCase):
    def test_telemetry_death_replaces_the_late_foot_death_clip(self):
        from app.clips import Clips
        with tempfile.TemporaryDirectory() as d:
            s = Settings(Path(d) / "settings.json")
            s.update({"clips_on": True, "clip_on_death": True, "clip_delay": 12})
            c = Clips(s, threading.Event(), lambda: None)
            c.telemetry_death()
            self.assertEqual(c._auto["reasons"], ["Died"])
            self.assertGreater(c._auto["due"] - c._auto["first"], 10)    # saved with the aftermath delay
            due = c._auto["due"]
            c.auto("foot_death", "Died on foot")                         # the log's line at respawn
            self.assertEqual((c._auto["reasons"], c._auto["due"]), (["Died"], due))


class GameActionTests(unittest.TestCase):
    """Ship tab buttons (game_actions.py): one click = one action, only what the game lists, only when turned on."""
    ACTS = [("v_lights", "lights"), ("v_power_toggle_shields", "power")]

    def setUp(self):
        from app import game_actions
        self.mod = game_actions
        self.game = FakeGame(passphrase="Secret-123", actions=self.ACTS)
        self.enabled = True
        self.ga = game_actions.GameActions(lambda: (self.enabled, "Secret-123", self.game.port))

    def tearDown(self):
        self.game.stop()

    def test_listing_sends_no_action(self):
        r = self.ga.list()
        self.assertTrue(r["ok"])
        self.assertEqual([a["name"] for a in r["actions"]], ["v_lights", "v_power_toggle_shields"])
        self.assertEqual(self.game.triggered, [])

    def test_one_press_is_one_tap(self):
        self.assertEqual(self.ga.press("v_lights"), {"ok": True})
        self.assertEqual(self.game.triggered, [("v_lights", None)])         # a tap, never held

    def test_actions_the_game_does_not_list_are_never_sent(self):
        r = self.ga.press("v_self_destruct")
        self.assertFalse(r["ok"])
        self.assertEqual(self.game.triggered, [])

    def test_off_in_the_app_sends_nothing(self):
        self.enabled = False
        self.assertFalse(self.ga.press("v_lights")["ok"])
        self.assertFalse(self.ga.list()["ok"])
        self.assertEqual(self.game.triggered, [])

    def test_clicks_faster_than_a_person_are_dropped(self):
        self.assertTrue(self.ga.press("v_lights")["ok"])
        self.assertEqual(self.ga.press("v_power_toggle_shields"), {"ok": False, "error": "too fast"})
        time.sleep(self.mod.MIN_GAP_S + 0.05)
        self.assertTrue(self.ga.press("v_power_toggle_shields")["ok"])
        self.assertEqual(len(self.game.triggered), 2)

    def test_game_switch_off_explains_what_to_do(self):
        self.game.actions_on = False
        r = self.ga.press("v_lights")
        self.assertFalse(r["ok"])
        self.assertIn("Game Telemetry Actions", r["error"])

    def test_game_not_running(self):
        self.game.stop()
        r = self.ga.press("v_lights")
        self.assertFalse(r["ok"])
        self.assertIn("isn't running", r["error"])

    def test_layout_setting_keeps_only_known_layouts_and_names(self):
        from app.core import Companion
        with tempfile.TemporaryDirectory() as d:
            fake = mock.Mock(settings=Settings(Path(d) / "settings.json"))
            r = Companion.update_settings(fake, {"ship_layouts": {"scm": ["v_lights", "<script>", 5], "evil": ["v_lights"]},
                                                 "ship_controls": 1})
            self.assertTrue(r["ok"])
            self.assertEqual(fake.settings.get("ship_layouts"), {"scm": ["v_lights"]})
            self.assertIs(fake.settings.get("ship_controls"), True)


if __name__ == "__main__":
    unittest.main()
