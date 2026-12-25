"""Flight recorder (app/recorder.py): writing the SDK capture format, reading it back, and the replay."""
import gzip
import tempfile
import unittest
from pathlib import Path

from app.recorder import SHARE_DIR, SUFFIX, FlightRecorder, build_series, iter_messages
from app.sctelemetry import api_pb2
from app.sctelemetry import types_pb2 as T
from tests.test_telemetry import make_frame


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


FIGHT = {"fight_foot_dmg": 10, "fight_ship_hull": 5, "fight_ship_shields": 30, "fight_gunfire": False,
         "fight_quiet_foot": 15, "fight_quiet_ship": 20}


def frames(n, start_seq=0, hull=lambda i: 0.9, events=lambda i: ()):
    for i in range(n):
        f = make_frame(seq=start_seq + i, events=events(i))
        f.header.game_time_unix_ms = 1_800_000_000_000 + i * 50          # 20 Hz, like the game
        f.vehicle.state.health = hull(i)
        f.vehicle.state.annunciators.misl = T.VehicleAnnunciator.ANNUNCIATOR_STATE_NOMINAL
        yield f


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.settings = {"tm_record": True, "tm_record_keep_mb": 1000}
        self.clock = Clock()
        self.rec = FlightRecorder(self.dir, self.settings, clock=self.clock)

    def tearDown(self):
        self.rec.end()
        self.tmp.cleanup()

    def feed(self, fs, in_game=True):
        for f in fs:
            self.rec.feed(f, in_game, len(f.events.events) > 0)
            self.clock.t += 0.05

    def test_writes_the_sdk_capture_format_at_5_hz(self):
        self.feed(frames(100))                                         # 5 s at 20 Hz
        self.rec.end()
        files = list(self.dir.glob("*" + SUFFIX))
        self.assertEqual(len(files), 1)
        raw = gzip.decompress(files[0].read_bytes())                   # unzipped = the SDK's capture format
        msgs = list(iter_messages(files[0]))
        self.assertEqual(len(msgs), 25)                                # 5 a second
        first = api_pb2.TelemetryStreamResponse.FromString(msgs[0])
        self.assertEqual(first.vehicle.state.name, "Drake Cutlass Black")
        self.assertEqual(raw[0], len(msgs[0]) & 0x7F | (0x80 if len(msgs[0]) > 127 else 0))   # length-delimited

    def test_a_copy_to_share_leaves_out_the_handle_balance_and_server(self):
        def tagged():
            for f in frames(20):
                f.vehicle.state.name = "Drake Cutlass Black_1234567890"
                f.actor.state.tracked_contract.revision = 1
                f.actor.state.tracked_contract.details.contract_id = "c-42"
                f.actor.state.tracked_contract.details.title = "Deliver cargo"
                yield f
        self.feed(tagged())
        rid = self.rec.recording
        self.rec.end()
        out = self.rec.export_shareable(rid)
        self.assertEqual(out.parent.name, SHARE_DIR)
        msgs = [api_pb2.TelemetryStreamResponse.FromString(m) for m in iter_messages(out)]
        self.assertEqual(len(msgs), len(list(iter_messages(self.rec.path(rid)))))
        for f in msgs:
            self.assertEqual((f.actor.state.player_name, f.actor.state.uec_balance), ("", 0))
            self.assertEqual(f.actor.state.tracked_contract.details.contract_id, "")
            self.assertEqual(f.actor.state.tracked_contract.details.title, "Deliver cargo")
            self.assertFalse(f.game.debug.HasField("shard_id") or f.game.debug.HasField("shard_name"))
            self.assertEqual(f.vehicle.state.name, "Drake Cutlass Black")
            self.assertEqual(f.actor.state.seat_name, "Seat_Pilot")
        raw = out.read_bytes()
        self.assertNotIn(b"Test_Pilot", gzip.decompress(raw))
        self.assertEqual([x["id"] for x in self.rec.list()], [rid])   # the copy isn't listed as another flight
        self.assertIsNone(self.rec.export_shareable("../nope"))

    def test_events_are_always_kept(self):
        self.feed(frames(4, events=lambda i: (T.GameEvent.GAME_EVENT_TYPE_ACTOR_DOWNED,) if i == 2 else ()))
        self.rec.end()
        msgs = list(iter_messages(next(self.dir.glob("*" + SUFFIX))))
        self.assertEqual(len(msgs), 2)                                 # the first frame, and the one with the event

    def test_not_in_menus_and_off_writes_nothing(self):
        self.feed(frames(50), in_game=False)
        self.rec.end()
        self.assertEqual(list(self.dir.glob("*" + SUFFIX)), [])
        self.settings["tm_record"] = False
        self.feed(frames(50))
        self.assertEqual(list(self.dir.glob("*" + SUFFIX)), [])

    def test_a_recording_being_written_can_be_read(self):
        self.feed(frames(20 * 12))                                     # 12 s: one flush has happened
        rid = self.rec.recording
        self.assertIsNotNone(rid)
        self.assertEqual(self.rec.list()[0]["live"], True)
        s = self.rec.series(rid, FIGHT)
        self.assertTrue(s["live"])
        self.assertGreater(len(s["points"]), 5)

    def test_replay_finds_the_fight(self):
        # hull 90 % for 10 s, then it drops to 60 % over 2 s, then quiet for 40 s
        hull = lambda i: 0.9 if i < 200 else max(0.6, 0.9 - (i - 200) * 0.0075)
        self.feed(frames(20 * 52, hull=hull))
        rid = self.rec.recording
        self.rec.end()
        s = self.rec.series(rid, FIGHT)
        self.assertEqual(len(s["fights"]), 1)
        fight = s["fights"][0]
        self.assertEqual(fight["kind"], "ship")
        self.assertAlmostEqual(fight["start"], 10.0, delta=1.0)
        self.assertAlmostEqual(fight["end"], 12.0, delta=1.5)          # ended when it went quiet, not 20 s later
        self.assertEqual(s["names"], ["Drake Cutlass Black"])
        self.assertEqual(s["points"][0][:3], [0, 90, 50])              # [t, hull, shields, ...]
        self.assertTrue(Path(self.dir / (rid + ".json")).exists())     # cached once finished
        self.assertEqual(self.rec.list()[0]["fights_n"], 1)

    def test_cut_off_file_still_reads(self):
        self.feed(frames(60))
        self.rec.end()
        f = next(self.dir.glob("*" + SUFFIX))
        data = f.read_bytes()
        f.write_bytes(data[: len(data) // 2])                          # a crash in the middle of writing
        self.assertIsInstance(list(iter_messages(f)), list)

    def test_size_limit_deletes_the_oldest(self):
        for n in range(3):
            self.feed(frames(40))
            self.rec.end()
            self.clock.t += 10
        self.assertEqual(len(list(self.dir.glob("*" + SUFFIX))), 3)
        self.settings["tm_record_keep_mb"] = 0                         # clamped to 50 MB: nothing goes yet
        self.feed(frames(5))
        self.assertEqual(len(list(self.dir.glob("*" + SUFFIX))), 4)

    def test_ids_are_checked(self):
        self.assertIsNone(self.rec.path("../../etc"))
        self.assertIsNone(self.rec.series("not-an-id", FIGHT))
        self.assertFalse(self.rec.delete("..\\x"))

    def test_build_series_without_a_game_clock(self):
        fs = list(frames(10))
        for f in fs:
            f.header.game_time_unix_ms = 0
        s = build_series((f.SerializeToString() for f in fs), FIGHT)
        self.assertAlmostEqual(s["duration"], 2.0, delta=0.01)


if __name__ == "__main__":
    unittest.main()
