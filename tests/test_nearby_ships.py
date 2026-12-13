"""Nearby ships (ATC lines -> Sightings + group sharing) and the executive hangar timer. The line format is from the
owner's 4.x Game.log (2026-12-13)."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import exechangar
from app.config import JsonFile, Settings
from app.parsers import LineParser
from app.party import ShareQueue
from app.servers import ServerHistory
from app.session_store import SessionStore
from app.state import AppState, is_combat_ship

ATC = ("<2026-12-13T{t}.084Z> [Notice] <ATC_Reset_VehiclesBeingStoredCleared> ATC '{cls}_ShipATCDataManager_{sid}' "
       "[{sid}] clearing 0 entries from vehicles-being-stored list on Reset [Team_MissionFeatures][ATC]")
STATION_ATC = ("<2026-12-13T19:33:18.181Z> [Notice] <ATC_Reset_VehiclesBeingStoredCleared> ATC "
               "'RSI_Skylark_ATCDataManager_975' [975] clearing 0 entries from vehicles-being-stored list on Reset")
LOGIN = ("<2026-12-13T19:00:00.000Z> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1 - updatedAt 2 "
         "- geid 100000000001 - accountId 1 - name Me_Pilot - state STATE_CURRENT [Team_GameServices][LOGIN_T]")
JOIN = ('<2026-12-13T19:00:10.000Z> [Notice] <Join PU> address[34.181.214.30] port[64365] shard[pub_use1b_13165946_350] '
        'locationId[562954248454145] [Team_GameServices][GIM][Matchmaking]')


class ShipTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = SessionStore(root)
        self.state = AppState(Settings(root / "settings.json"), self.store, JsonFile(root / "contacts.json"),
                              ServerHistory(root / "server_history.json"))
        self.parser = LineParser()
        self.feed(LOGIN, JOIN)
        self.state.take_outbox()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def feed(self, *lines):
        items = []
        for l in lines:
            for ev in self.parser.feed(l):
                items.extend(self.state.apply(ev))
        for ev in self.parser.flush():
            items.extend(self.state.apply(ev))
        return [i for i in items if i]

    def test_combat_classes(self):
        self.assertTrue(is_combat_ship("AEGS_Sabre_Raven"))
        self.assertTrue(is_combat_ship("DRAK_Cutlass"))
        self.assertFalse(is_combat_ship("MISC_Hull_A"))
        self.assertFalse(is_combat_ship("ARGO_MOLE"))

    def test_parked_at_a_station_quiet_field_ships_alert_and_share(self):
        self.state.location["armistice"] = True            # at a station: parked ships
        items = self.feed(ATC.format(t="19:33:26", cls="AEGS_Eclipse", sid="900000000001"), STATION_ATC)
        self.assertEqual(items, [])
        self.assertEqual(self.state.take_outbox(), [])
        # leaving the station: its parked ships keep loading in for a moment - still quiet
        self.feed('<2026-12-13T20:23:01.000Z> [Notice] <SHUDEvent_OnNotification> Added notification "Leaving Armistice '
                  'Zone - Caution Advised: " [7] to queue. New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], '
                  'ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]')
        self.assertEqual(self.feed(ATC.format(t="20:24:10", cls="DRAK_Corsair", sid="900000000009")), [])
        self.assertEqual(self.state.take_outbox(), [])
        self.state.location["armistice"] = False           # out in the field
        items = self.feed(ATC.format(t="20:17:01", cls="ANVL_Lightning", sid="900000000002"),
                          ATC.format(t="20:17:02", cls="ARGO_RAFT", sid="900000000003"),
                          ATC.format(t="20:17:03", cls="ANVL_Lightning", sid="900000000002"))   # same ship again
        self.assertEqual([(i["title"].split(" at ")[0], i["alert"]) for i in items],
                         [("Nearby ship: Anvil Lightning", True), ("Nearby ship: Argo RAFT", False)])
        out = self.state.take_outbox()
        self.assertEqual([(o["k"], o["id"], o["ship"]) for o in out],
                         [("ship", "900000000002", "Anvil Lightning"), ("ship", "900000000003", "Argo RAFT")])
        rows = {r["id"]: r for r in self.state.snapshot()["ships_near"]}
        self.assertTrue(rows["900000000001"]["parked"])
        self.assertFalse(rows["900000000002"]["parked"])
        self.assertEqual(rows["900000000002"]["by"], ["you"])

    def test_same_ship_from_several_members_is_one_entry(self):
        now = datetime.now(timezone.utc).isoformat()
        rec = {"k": "ship", "id": "900000000010", "ship": "Esperia Prowler", "cls": "ESPR_Prowler", "ts": now,
               "place": "Yela", "shard": "pub_use1b_13165946_350", "server": "use1b #350"}
        self.state.apply_remote("Wingman_A", rec)
        self.state.apply_remote("Wingman_B", rec)          # crew of the same ship / both at the same place
        items = self.state.take_pending_items()
        self.assertEqual([i["title"] for i in items], ["Esperia Prowler near Wingman_A at Yela"])
        self.assertTrue(items[0]["alert"])                  # a combat ship on my server
        rows = self.state.snapshot()["ships_near"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["by"], ["Wingman_A", "Wingman_B"])
        # my own game sees it too: no second entry, nothing sent (the group already has it)
        self.state.location["armistice"] = False
        self.feed(ATC.format(t="20:30:00", cls="ESPR_Prowler", sid="900000000010"))
        self.assertEqual(len(self.state.snapshot()["ships_near"]), 1)
        self.assertEqual(self.state.take_outbox(), [])

    def test_bad_remote_records_are_ignored(self):
        self.state.apply_remote("Wingman_A", {"k": "ship", "id": "x<script>", "ship": "Gladius", "ts": "2026-12-13T20:00:00Z"})
        self.state.apply_remote("Wingman_A", {"k": "ship", "id": "123", "ship": "", "ts": "2026-12-13T20:00:00Z"})
        self.assertEqual(self.state.snapshot()["ships_near"], [])


class ShareQueueShipTests(unittest.TestCase):
    def test_crewmate_reported_first_so_ours_is_dropped(self):
        q = ShareQueue(jitter=0)
        ship = {"k": "ship", "id": "900000000020", "ship": "Aegis Idris-P"}
        self.assertTrue(q.add(dict(ship), now=100.0))
        q.note_remote(dict(ship), now=101.0)                 # a crewmate's report arrived before our send
        self.assertEqual(q.pending, [])
        self.assertFalse(q.add(dict(ship), now=102.0))       # and it isn't queued again
        q2 = ShareQueue(jitter=0)
        q2.note_remote(dict(ship), now=100.0)
        self.assertFalse(q2.add(dict(ship), now=100.5))


class ExecHangarTests(unittest.TestCase):
    def test_cycle(self):
        anchor = datetime.fromisoformat(exechangar.ANCHOR.replace("Z", "+00:00"))
        is_open, left = exechangar.status(anchor + timedelta(minutes=10))
        self.assertTrue(is_open)
        self.assertAlmostEqual(left, exechangar.OPEN_MS / 1000 - 600, delta=1)
        is_open, left = exechangar.status(anchor + timedelta(minutes=70))
        self.assertFalse(is_open)
        self.assertAlmostEqual(left, (exechangar.CYCLE_MS - 70 * 60000) / 1000, delta=1)
        mine = "2026-12-13T20:00:00+00:00"                    # synced by the player
        self.assertTrue(exechangar.status(datetime(2026, 12, 13, 20, 5, tzinfo=timezone.utc), mine)[0])
        self.assertTrue(exechangar.config(mine)["synced_by_you"])


if __name__ == "__main__":
    unittest.main()
