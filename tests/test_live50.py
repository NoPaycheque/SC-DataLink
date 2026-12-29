# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""What Star Citizen 5.0 LIVE does differently from what the app expected (found by players, December 2026)."""
import unittest

from app.career import CareerBuilder
from app.economy import EconomyBuilder
from app.fights import FightWatcher
from app.config import DEFAULT_SETTINGS
from app.parsers import LineParser
from app.parsers.notifications import objective_text
from app.telemetry import _height, _quiet, fight_sample, frame_view, load_schema, shields_idle

M = "11111111-2222-3333-4444-555555555555"


def note(sec, text, mid=M):
    return (f'<2026-12-23T20:00:{sec:02d}.000Z> [Notice] <SHUDEvent_OnNotification> Added notification "{text}" [7] to queue. New queue size: 1, '
            f'MissionId: [{mid}], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]')


def end(sec, how="Complete", mid=M):
    return (f"<2026-12-23T20:00:{sec:02d}.000Z> [Notice] <EndMission> Ending mission for player. MissionId[{mid}] Player[Tester] PlayerId[123] "
            f"CompletionType[{how}] Reason[Mission Ended] [Team_MissionFeatures][Missions]")


def run(*lines):
    p = LineParser()
    return [e for x in [*lines, None] for e in p.feed_end(x)]


def ends(evs):
    return [(e["status"], e["name"], e["rep"], e["bp"]) for e in evs if e["type"] == "contract" and e["status"] != "accepted"]


class ContractEnds(unittest.TestCase):
    ACCEPT = note(1, "Contract Accepted:  Small Haul <EM4>[150 Rep]</EM4>: ")

    def test_50_title_alone(self):
        evs = run(self.ACCEPT, end(20), note(21, "Small Haul <EM4>[200 Rep] [BP]</EM4>: "), note(40, "Something else: ", "x"))
        self.assertEqual(ends(evs), [("complete", "Small Haul", 200, True)])

    def test_50_without_any_notice(self):
        self.assertEqual(ends(run(self.ACCEPT, end(20), note(40, "Other: ", "x"))), [("complete", "Small Haul", 150, False)])
        self.assertEqual(ends(run(self.ACCEPT, end(20))), [("complete", "Small Haul", 150, False)])      # the log stops there

    def test_4x_counts_once_either_way_round(self):
        done = note(21, "Contract Complete: Small Haul <EM4>[150 Rep]</EM4>: ")
        self.assertEqual(len(ends(run(self.ACCEPT, end(20), done))), 1)
        self.assertEqual(len(ends(run(self.ACCEPT, note(19, "Contract Complete: Small Haul: "), end(20)))), 1)

    def test_failed_and_abandoned(self):
        self.assertEqual(ends(run(self.ACCEPT, end(20, "Fail")))[0][0], "failed")
        self.assertEqual(ends(run(self.ACCEPT, end(20, "Abandon")))[0][0], "abandoned")
        self.assertEqual(ends(run(end(20))), [])               # never accepted here: not yours to count

    def test_it_reaches_economy_and_career(self):
        eco, car = EconomyBuilder(), CareerBuilder()
        for e in run(self.ACCEPT, end(20)):
            eco.feed(e)
            car.feed(e)
        self.assertEqual([x["rep"] for x in eco.result() if x["k"] == "contract"], [150])
        self.assertEqual((car.c["contracts_done"], car.c["rep"]), (1, 150))

    def test_contract_id(self):
        d = "ce36fccc-5875-41e5-8fae-e6b35186989d"
        ev = run(f"<2026-12-23T20:00:02.000Z> [Notice] <CLocalMissionPhaseMarker::CreateMarker> Creating objective marker: missionId [{M}], "
                 f"generator name [Unaffiliated_Generator], contract [School [A] 06], contractDefinitionId[{d}], objectiveId [x], position [x: 1.0, y: 2.0, z: 3.0]")
        self.assertEqual((ev[0]["type"], ev[0]["code"], ev[0]["def"]), ("contract_def", "School [A] 06", d))
        self.assertNotIn("position", str(ev[0]))


class Readings(unittest.TestCase):
    def test_unfilled_counters(self):
        self.assertEqual(objective_text("Waves Defeated: %ls"), "Waves Defeated")
        self.assertEqual(objective_text("%ls enemies remaining"), "Enemies remaining")
        self.assertEqual(objective_text("Deliver 0/6 SCU, 50% done"), "Deliver 0/6 SCU, 50% done")

    def test_lights_that_are_no_warning(self):
        w = {"thr": "major_on", "wpn": "minor_on", "misl": "major_flashing"}
        _quiet({"qt": {"state": "traveling"}}, w)
        self.assertEqual(w, {"misl": "major_flashing"})
        w = {"thr": "major_on", "wpn": "major_on", "shld": "major_on"}
        _quiet({"qt": {"state": "idle"}}, w)
        self.assertEqual(set(w), {"thr", "wpn", "shld"})
        _quiet({"shields_nav": True}, w)
        self.assertNotIn("shld", w)

    def test_height_when_the_game_sends_none(self):
        memo, where = {}, ["Stanton", "Daymar"]
        s = {"alt": 900, "ralt": 400}
        _height(s, where, memo)
        self.assertNotIn("hgt", s)
        s = {"alt": 3000, "ralt": None}
        _height(s, where, memo)
        self.assertEqual(s["hgt"], 2500)
        s = {"alt": 3000, "ralt": None}
        _height(s, ["Stanton", "Yela"], memo)
        self.assertEqual(s["hgt"], 3000)
        s = {"alt": 3000, "ralt": None}
        _height(s, ["Stanton", "Crusader"], {})
        self.assertNotIn("hgt", s)

    def test_nav_is_not_an_attack(self):
        clock, saved = [1000.0], []
        w = FightWatcher(dict(DEFAULT_SETTINGS, fight_clips=True), saved.append, clock=lambda: clock[0])
        for i in range(1200):
            t = i / 20
            clock[0] = 1000 + t
            nav = 5 <= t < 40
            sh = {"health": 100, "shields": 100 if t < 5 else max(0, 100 - 50 * (t - 5)) if nav else min(100, 10 * (t - 40))}
            if nav:
                sh["shields_nav"] = True
            w.feed({"health": 100, "ship": True, "hull": 100, "shields": None if shields_idle(sh) else sh["shields"], "warn": set(), "events": [], "gunfire": 0})
        self.assertEqual(saved, [])
        self.assertIsNone(w.fight)

    def test_real_frames(self):
        try:
            _, api, T = load_schema()
        except ImportError:
            self.skipTest("no gRPC here")
        f, memo = api.TelemetryStreamResponse(), {}
        s = f.vehicle.state
        s.class_name = "AEGS_Gladius"
        s.shields.level = 0.4
        s.master_mode.mode = T.VehicleMasterMode.Value("VEHICLE_MASTER_MODE_NAVIGATION")
        s.flight.instruments.heading = 268.1
        s.flight.instruments.altitude = 3.4028234663852886e38
        f.game.debug.shard_id, f.game.debug.shard_name = "pub_x", "precise_aerogel"
        v = frame_view(f, T, {}, memo)
        self.assertIsNone(v["ship"]["heading"])                # no planet: the compass is stuck
        self.assertTrue(v["ship"]["shields_nav"])
        self.assertIsNone(fight_sample(v, f)["shields"])
        f.game.debug.ClearField("shard_name")
        self.assertEqual(frame_view(f, T, {}, memo)["perf"]["shard_name"], "precise_aerogel")
        f.game.debug.shard_id = "pub_y"
        self.assertNotIn("shard_name", frame_view(f, T, {}, memo)["perf"])


if __name__ == "__main__":
    unittest.main()
