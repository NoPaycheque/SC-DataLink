"""Terms of Service guard (0.19.4). The app must not read log lines that name other players or ships the game doesn't
show you, must not share who / what is around you with the group, and must not ask RSI's website about other players.
Every removed line format is checked here (copied from real 4.x logs, names replaced), so a change that brings one
back fails. Plus the features that stay: rocks the log names near you, the executive hangar timer."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import exechangar
from app.config import JsonFile, Settings
from app.parsers import LineParser
from app.servers import ServerHistory
from app.session_store import SessionStore
from app.state import AppState

HIDDEN_LINES = [
    # elevator riders anywhere in the station
    "<2026-06-04T01:00:00.000Z> [Notice] <Player entered carriage> [TRANSPORT] Player Someone_Else[204000000001] "
    "entered this carriage, which is NOT authoritative",
    # entity clean-up (passers-by, bodies)
    "<2026-06-04T01:00:01.000Z> [Notice] <CEntity::OnOwnerRemoved - unblock removal> Entity id = 204000000002 "
    "name = Someone_Else to unblock removal of parent id = 204000000003 name = Other_Person [Team_X]",
    # animation / desync warnings (players on foot next to you)
    "<2026-11-24T04:27:57.563Z> [Error] <Too many actions> Attempting to queue too many actions (11) on entity "
    "'Someone_Else'. Can't remove anything [Team_ActorTech][Mannequin]",
    "<2026-12-12T03:55:20.639Z> [Notice] <Actor Position Divergence> [Someone_Else] [AI 0] diverging 75.7m",
    # zone crossings
    "<2026-11-18T01:41:34.871Z> CPhysicalProxy::OnPhysicsPostStep is trying to set position in the grid (null) "
    "that's different from the grid of the current Zone (rs_entry_cru-leo1) the Entity is in: Someone_Else\t(manual)",
    # multi-tool / salvage beam users
    "<2026-12-12T03:26:07.352Z> [Notice] <SetSalvageRepairAmmoCount_NoTarget> Weapon [grin_multitool_01_976527562131]"
    "[976527562131] with user [Someone_Else][204733472200] received command to add [-51] ammo",
    # crewmate quantum error
    "<2026-06-06T15:38:19.590Z> [Error] <Trying to QT when not in Idle> Error: ... User: Someone_Else, Client: Me_Pilot, "
    "Current State: 10",
    # ships loading in around you
    "<2026-12-13T20:17:01.084Z> [Notice] <ATC_Reset_VehiclesBeingStoredCleared> ATC 'AEGS_Sabre_Raven_ShipATCDataManager_"
    "900000000002' [900000000002] clearing 0 entries from vehicles-being-stored list on Reset [Team_MissionFeatures][ATC]",
]
LOGIN = ("<2026-06-04T00:59:00.000Z> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1 - updatedAt 2 "
         "- geid 100000000001 - accountId 1 - name Me_Pilot - state STATE_CURRENT [Team_GameServices][LOGIN_T]")
JOIN = ('<2026-06-04T00:59:10.000Z> [Notice] <Join PU> address[34.181.214.30] port[64365] shard[pub_use1b_13165946_350] '
        'locationId[562954248454145] [Team_GameServices][GIM][Matchmaking]')


def parse(lines):
    p, out = LineParser(), []
    for l in lines:
        out.extend(p.feed(l))
    out.extend(p.flush())
    return [e for e in out if e["type"] != "notification"]


class StateCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = SessionStore(root)
        self.state = AppState(Settings(root / "settings.json"), self.store, JsonFile(root / "contacts.json"),
                              ServerHistory(root / "server_history.json"))
        self.parser = LineParser()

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


class HiddenLinesTests(StateCase):
    def test_hidden_lines_produce_nothing(self):
        for line in HIDDEN_LINES:
            self.assertEqual(parse([line]), [], line[:80])

    def test_nobody_from_hidden_lines_and_nothing_shared(self):
        self.feed(LOGIN, JOIN, *HIDDEN_LINES)
        self.assertEqual(self.state.snapshot()["esp"], [])
        self.assertEqual([o for o in self.state.take_outbox() if o.get("k") in ("sight", "ship")], [])
        self.assertNotIn("ships_near", self.state.snapshot())
        self.assertNotIn("chat", self.state.snapshot())

    def test_visible_sightings_are_kept_but_not_shared(self):
        # a party member joining is on your HUD: a sighting, but not sent to the group
        self.feed(LOGIN, JOIN,
                  '<2026-06-04T01:27:24.334Z> [Notice] <SHUDEvent_OnNotification> Added notification "New Member Joined',
                  '<2026-06-04T01:27:24.334Z> Party_Mate has joined the party.: " [15] to queue. New queue size: 1, '
                  'MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]')
        self.assertEqual([e["name"] for e in self.state.snapshot()["esp"]], ["Party_Mate"])
        self.assertEqual([o for o in self.state.take_outbox() if o.get("k") == "sight"], [])

    def test_detection_from_older_members_is_ignored(self):
        self.feed(LOGIN, JOIN)
        now = datetime.now(timezone.utc).isoformat()
        self.state.apply_remote("Wingman_A", {"k": "sight", "name": "Someone_Else", "ts": now, "shard": "x"})
        self.state.apply_remote("Wingman_A", {"k": "ship", "id": "900000000010", "ship": "Esperia Prowler", "ts": now})
        self.state.apply_remote("Wingman_A", {"k": "incident", "kind": "death", "how": "Died", "ts": now,
                                              "server": "use1b #350", "nearby": ["Someone_Else"]})
        self.assertEqual(self.state.snapshot()["esp"], [])
        items = self.state.take_pending_items()
        self.assertEqual([i["title"] for i in items], ["Wingman_A: Died on use1b #350"])   # what happened, nothing more

    def test_no_org_lookup(self):
        import app.players as players
        self.assertFalse(hasattr(players, "OrgLookup"))
        self.assertFalse(hasattr(players, "parse_citizen_page"))


class RocksSeenTests(StateCase):
    def test_rocks_seen_named_by_the_log(self):
        self.state.place_now = lambda: "Daymar"
        line = ("<2026-06-04T23:20:{s}.984Z> Entity : 'MineableRock_{c}_3528446727{s} - Class(MineableRock_{c}) - "
                "Context(Streamable Runtime-spawned) - Socpak()' [Team_Production][Gamecode][VFX]")
        self.feed(LOGIN, line.format(s="44", c="GroundVehicle_Carinite_small"),
                  line.format(s="45", c="GroundVehicle_Carinite_large"), line.format(s="46", c="FPS_Saldynium"),
                  line.format(s="46", c="FPS_Saldynium"))                   # the same rock twice: counted once
        rows = {(r["rock"], r["kind"]): r for r in self.state.snapshot()["rocks_seen"]}
        self.assertEqual(set(rows), {("Carinite", "ROC"), ("Saldynium", "hand")})
        self.assertEqual(rows[("Carinite", "ROC")]["n"], 2)
        self.assertEqual(rows[("Saldynium", "hand")]["places"], [["Daymar", 1]])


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
