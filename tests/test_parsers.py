"""Golden tests: every rule against real lines copied from 4.x Game.log backups."""
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from pathlib import Path

from app.config import JsonFile, Settings
from app.parsers import LineParser
from app.servers import ServerHistory, region_of
from app.session_store import SessionStore
from app.state import AppState


def parse(*lines):
    p = LineParser()
    out = []
    for l in lines:
        out.extend(p.feed(l))
    out.extend(p.flush())
    return [e for e in out if e["type"] != "notification"]


class ParserTests(unittest.TestCase):
    def test_vehicle_destroyed(self):
        (ev,) = parse("<2026-12-05T02:02:16.475Z> [Notice] <Vehicle Destroyed> Vehicle 'ANVL_Hornet_F7CM_Mk2_968380642558' [968380642558] class 'ANVL_Hornet_F7CM_Mk2' (owner player [204821709558], driver [0]) destroyed: reason [Combat] level [0] -> [2] flags [4066] killer 'Raider_Kestrel' [204538687887] authority [0] [Team_CGP4][Vehicle]")
        self.assertEqual(ev["type"], "vehicle_destroyed")
        self.assertEqual(ev["ship"], "Anvil Hornet F7CM Mk2")
        self.assertEqual((ev["reason"], ev["to_level"], ev["killer"]), ("Combat", 2, "Raider_Kestrel"))
        self.assertEqual(ev["ts"], "2026-12-05T02:02:16.475Z")

    def test_actor_dead_and_collision(self):
        evs = parse(
            "<2026-05-28T02:08:28.316Z> [Notice] <FatalCollision> Fatal Collision occured for vehicle ORIG_m80_342488165307 [Part: body, Pos: x: -771841.919607, y: -321104.397022, z: -357768.774544, Zone: OOC_Stanton_3_ArcCorp, PlayerPilot: 1] after hitting entity: UNKNOWN [Zone: UNKNOWN State: ]. Hit Pos: x: 0.0",
            "<2026-05-28T02:08:28.471Z> [Notice] <[ActorState] Dead> [ACTOR STATE][CSCActorControlStateDead::PrePhysicsUpdate] Actor 'PartialLaugh' [100000000001] ejected from zone 'ORIG_m80_342488165307' [342488165307] to zone 'OOC_Stanton_3_ArcCorp' [309009953142] due to previous zone being in a destroyed vehicle with detached interior. [Team_ActorFeatures][Actor]")
        self.assertEqual([e["type"] for e in evs], ["fatal_collision", "actor_dead"])
        self.assertTrue(evs[0]["player_pilot"])
        self.assertEqual(evs[0]["vehicle_id"], "342488165307")
        self.assertEqual(evs[1]["actor"], "PartialLaugh")
        self.assertEqual(evs[1]["from_zone_id"], "342488165307")

    def test_login_and_shard(self):
        evs = parse(
            "<2026-06-02T02:39:27.076Z> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1778768165112 - updatedAt 1779054906144 - geid 100000000001 - accountId 1234567 - name PartialLaugh - state STATE_CURRENT [Team_GameServices][Login]",
            "<2026-06-02T02:39:42.766Z> [Notice] <Join PU> address[34.181.214.30] port[64365] shard[pub_use1b_11890775_160] locationId[562954248454145] [Team_GameServices][GIM][Matchmaking]")
        self.assertEqual(evs[0], {**evs[0], "type": "login", "name": "PartialLaugh", "geid": "100000000001"})
        self.assertEqual(evs[1]["shard"], "pub_use1b_11890775_160")

    def test_multiline_friend_party_crew(self):
        evs = parse(
            '<2026-06-04T01:25:30.300Z> [Notice] <SHUDEvent_OnNotification> Added notification "Friend Added',
            '<2026-06-04T01:25:30.300Z> Friend_Quill: " [6] to queue. New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]',
            '<2026-06-04T01:25:30.300Z>    "Friend Added',
            '<2026-06-04T01:25:30.300Z> Friend_Quill: " [6]',
            '<2026-06-04T01:27:24.334Z> [Notice] <SHUDEvent_OnNotification> Added notification "New Member Joined',
            '<2026-06-04T01:27:24.334Z> Party_Member_Z has joined the party.: " [15] to queue. New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]',
            '<2026-05-30T19:43:38.864Z> [Notice] <SHUDEvent_OnNotification> Added notification "New Member Joined',
            "<2026-05-30T19:43:38.864Z> Crew_Mate_B has joined the channel 'Grey's Shiv : PartialLaugh'.: \" [29] to queue. New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]")
        self.assertEqual([(e["type"], e["name"]) for e in evs],
                         [("friend_added", "Friend_Quill"), ("party_join", "Party_Member_Z"), ("crew_join", "Crew_Mate_B")])

    def test_uec_sent_three_lines(self):
        (ev,) = parse(
            '<2026-06-06T02:42:12.610Z> [Notice] <SHUDEvent_OnNotification> Added notification "Wingman_Orrin has sent you:',
            '<2026-06-06T02:42:12.610Z> 249,000 aUEC',
            '<2026-06-06T02:42:12.610Z>  : " [79] to queue. New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]')
        self.assertEqual((ev["type"], ev["name"], ev["amount"]), ("uec_received", "Wingman_Orrin", 249000))

    def test_contracts_and_blueprint(self):
        evs = parse(
            '<2026-06-06T14:32:19.956Z> [Notice] <SHUDEvent_OnNotification> Added notification "Contract Accepted:  Stop Rival Attack at Asteroid Mining Base <EM4>[200 Rep] [BP]</EM4>: " [97] to queue. New queue size: 1, MissionId: [2c00ab6d-9bd1-49c2-9acf-9ddec8969efb], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]',
            '<2026-06-04T23:32:10.433Z> [Notice] <SHUDEvent_OnNotification> Added notification "Received Blueprint: Antium Core Maroon: " [28] to queue. New queue size: 3, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]')
        self.assertEqual(evs[0]["type"], "contract")
        self.assertEqual((evs[0]["status"], evs[0]["name"], evs[0]["rep"], evs[0]["bp"]),
                         ("accepted", "Stop Rival Attack at Asteroid Mining Base", 200, True))
        self.assertEqual(evs[0]["mission_id"], "2c00ab6d-9bd1-49c2-9acf-9ddec8969efb")
        self.assertEqual((evs[1]["type"], evs[1]["name"]), ("blueprint", "Antium Core Maroon"))

    def test_shop(self):
        evs = parse(
            "<2026-06-04T01:36:45.853Z> [Notice] <CEntityComponentShopUIProvider::SendShopBuyRequest> Sending SShopBuyRequest - playerId[100000000001] shopId[378544018980] shopName[SCShop_ShipWeapons_UtilStation] kioskId[378544018983] client_price[144280.000000] itemClassGUID[bbfbb4b5-c26e-4bee-9d41-9679e102e860] itemName[BEHR_BallisticRepeater_S3] quantity[4]  [Team_CoreGameplayFeatures][Shops][UI]",
            "<2026-06-04T01:36:46.805Z> [Notice] <CEntityComponentShopUIProvider::RmShopFlowResponse> Received ShopFlowResponse - playerId[100000000001] shopId[378544018980] shopName[SCShop_ShipWeapons_UtilStation] kioskId[378544018983] kioskState[BuyRequestProcessing] result[Success] type[Buying] [Team_CoreGameplayFeatures][Shops][UI]")
        self.assertEqual([e["type"] for e in evs], ["shop_request", "shop_response"])
        self.assertEqual((evs[0]["price"], evs[0]["quantity"], evs[0]["item"]), (144280.0, 4, "BEHR_BallisticRepeater_S3"))

    def test_level_profile(self):
        (ev,) = parse(
            "<2026-12-11T02:06:53.445Z> === Level Profile Statistics===",
            "<2026-12-11T02:06:53.445Z> Frames              : 226199",
            "<2026-12-11T02:06:53.445Z> Memory (WorkingSet) : Min: 16246.27 MB Max 20863.09",
            "<2026-12-11T02:06:53.445Z> CPU (MainThread)    : 86.7 FPS (11.5 ms)|95.5%| 2.7%| 1.1%| 0.5%| 0.1%| 0.0%| 0.0%| 0.0%| 0.1%",
            "<2026-12-11T02:06:53.445Z> CPU (WholeFrame)    : 84.0 FPS (11.9 ms)|94.4%| 3.5%| 1.2%| 0.6%| 0.1%| 0.0%| 0.0%| 0.0%| 0.1%")
        self.assertEqual((ev["frames"], ev["fps_whole"], ev["mem_max_mb"]), (226199, 84.0, 20863.09))

    def test_rock_and_medbed(self):
        evs = parse(
            "<2026-12-11T03:51:19.826Z> Entity : 'MineableRock_FPS_Hadanite_976304651980 - Class(MineableRock_FPS_Hadanite) - Context(Streamable Runtime-spawned) - Socpak()' [Team_Production][Gamecode][VFX]",
            "<2026-12-11T01:58:32.858Z> [Notice] <MED BED HEAL> Actor: PartialLaugh (Non-Authoritative CLIENT: PartialLaugh) | [CEntityComponentMedBed::HandleComponentEvent:1101] | -> Perform surgery event Success, med bed name: Bed_Single_Medical_Galaxy_Tier_002, vehicle name: @vehicle_NameRSI_Galaxy, head: false torso: false leftArm: true rightArm: false leftLeg: false rightLeg: false [Team_ActorFeatures][Actor]")
        self.assertEqual((evs[0]["rock"], evs[0]["entity_id"]), ("Hadanite (hand)", "976304651980"))
        self.assertEqual((evs[1]["healed"], evs[1]["vehicle"]), (["left arm"], "RSI Galaxy"))

    def test_legacy_actor_death(self):
        (ev,) = parse("<2025-10-25T12:00:00.000Z> <Actor Death> CActor::Kill: 'Victim_Cass' [123456] in zone 'Crusader_789' killed by 'Killer_Djin' [789012] using 'Unknown' [Class unknown] with damage type 'VehicleDestruction' from direction x: 1.0, y: 0.0, z: 0.0")
        self.assertEqual((ev["victim"], ev["killer"], ev["damage_type"]), ("Victim_Cass", "Killer_Djin", "VehicleDestruction"))


class StateTests(unittest.TestCase):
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

    def feed(self, *lines, replay=False):
        items = []
        for l in lines:
            for ev in self.parser.feed(l):
                items.extend(self.state.apply(ev, replay))
        for ev in self.parser.flush():
            items.extend(self.state.apply(ev, replay))
        return items

    def test_release_notes_come_from_the_changelog_section(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("release", Path(__file__).resolve().parent.parent / "tools" / "release.py")
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        text = ("# Changelog\n\n## [1.2.3] - 2026-12-12\n### Fixed\n- thing\n- **Why:** reason\n\n"
                "## [1.2.2] - 2026-12-11\n### Added\n- older\n")
        self.assertEqual(release.changelog_section("1.2.3", text), "### Fixed\n- thing\n- **Why:** reason")
        self.assertEqual(release.changelog_section("1.2.2", text), "### Added\n- older")
        self.assertIsNone(release.changelog_section("1.2.4", text))      # publish refuses without an entry
        self.assertIsNone(release.changelog_section("1.2", text))        # no prefix matches

    def test_releases_still_reach_apps_from_before_the_rename(self):
        # SC DataLink up to 0.30.0 only takes an asset called SCDataLink.exe and a manifest for "SCDataLink"
        import inspect
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
        import release
        self.assertEqual(inspect.signature(release.sign_file).parameters["app"].default, "SCDataLink")
        src = inspect.getsource(release.publish)
        self.assertIn('OUT / "SCDataLink.exe"', src)
        self.assertIn("str(exe), str(old_name), str(manifest)", src)

    def test_release_refuses_to_jump_past_an_unpublished_version(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("release", Path(__file__).resolve().parent.parent / "tools" / "release.py")
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        text = "## [0.3.0] - x\n- c\n## [0.2.1] - x\n- b\n## [0.2.0] - x\n- a\n## [0.1.0] - x\n- old\n"
        self.assertEqual(release.unpublished_between(["v0.2.0"], "0.3.0", text), ["0.2.1"])
        self.assertEqual(release.unpublished_between(["v0.2.1", "v0.2.0"], "0.3.0", text), [])
        self.assertEqual(release.unpublished_between(["v0.1.0", "v0.2.1"], "0.3.0", text), [])  # old gaps ignored
        self.assertEqual(release.unpublished_between([], "0.1.0", text), [])

    def test_perf_samples_do_not_trigger_full_state_pushes(self):
        # Samples (every 2 s) travel as their own small event; resending all 1800 of them inside every
        # state push made the dashboard slower and slower over the first hour.
        self.state.set_game(True, {"pid": 1, "cpu": 10.0, "ram_mb": 100})
        self.state.dirty = False
        for i in range(1900):
            self.state.add_sample({"t": i, "cpu": 10.0, "ram_mb": 100})
        self.state.set_game(True, {"pid": 1, "cpu": 55.0, "ram_mb": 900})
        self.assertFalse(self.state.dirty)
        self.assertNotIn("samples", self.state.snapshot()["perf"])
        self.assertEqual(len(self.state.sample_list()), 1800)
        self.state.set_game(False, {})
        self.assertTrue(self.state.dirty)

    def test_clear_samples_keeps_cpu_ram_when_only_fps_is_switched_off(self):
        self.state.add_sample({"t": 1, "cpu": 5.0, "ram_mb": 100, "fps": 90.0, "shown_fps": 90.0})
        self.state.clear_samples(fps_only=True)
        self.assertEqual(self.state.sample_list(), [{"t": 1, "cpu": 5.0, "ram_mb": 100}])
        self.state.clear_samples()
        self.assertEqual(self.state.sample_list(), [])

    def test_my_ship_destroyed_marks_killer_hostile(self):
        self.feed("<2026-06-02T02:39:27.076Z> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1 - updatedAt 2 - geid 204821709558 - accountId 1 - name Me_Pilot - state STATE_CURRENT [Team_GameServices][Login]")
        items = self.feed("<2026-12-05T02:02:16.475Z> [Notice] <Vehicle Destroyed> Vehicle 'ANVL_Hornet_F7CM_Mk2_968380642558' [968380642558] class 'ANVL_Hornet_F7CM_Mk2' (owner player [204821709558], driver [0]) destroyed: reason [Combat] level [0] -> [2] flags [4066] killer 'Raider_Kestrel' [204538687887] authority [0] [Team_CGP4][Vehicle]")
        snap = self.state.snapshot()
        self.assertEqual(self.state.people_rows()[0]["name"], "Raider_Kestrel")
        self.assertEqual(self.state.people_rows()[0]["status"], "hostile")
        self.assertEqual(self.state.contacts.data["Raider_Kestrel"]["status"], "hostile")
        self.assertTrue(any(i.get("alert") for i in items))
        self.assertEqual(snap["my"]["ships_lost"], 1)
        self.assertEqual(snap["combat"]["scoreboard"][0]["kills"], 1)

    def test_party_member_is_friendly_and_blueprint_links_contract(self):
        self.feed(
            '<2026-06-04T01:27:24.334Z> [Notice] <SHUDEvent_OnNotification> Added notification "New Member Joined',
            '<2026-06-04T01:27:24.334Z> Party_Member_Z has joined the party.: " [15] to queue. New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [x]',
            '<2026-05-27T06:20:00.000Z> [Notice] <SHUDEvent_OnNotification> Added notification "Contract Accepted:  Yellow Level Contract: Limiting Potential Threat <EM4>[100 Rep] [BP]*</EM4>: " [90] to queue. New queue size: 1, MissionId: [abc], ObjectiveId: [] [x]',
            '<2026-05-27T06:24:35.700Z> [Notice] <SHUDEvent_OnNotification> Added notification "Contract Complete: Yellow Level Contract: Limiting Potential Threat <EM4>[100 Rep] [BP]*</EM4>: " [94] to queue. New queue size: 1, MissionId: [abc], ObjectiveId: [] [x]',
            '<2026-05-27T06:24:35.712Z> [Notice] <SHUDEvent_OnNotification> Added notification "Received Blueprint: Antium Helmet Jet: " [95] to queue. New queue size: 2, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [x]')
        snap = self.state.snapshot()
        self.assertEqual(self.state.people_rows()[0]["status"], "friendly")
        c = snap["economy"]["contracts"][0]
        self.assertEqual((c["status"], c["rep"], c["blueprints"]), ("complete", 100, ["Antium Helmet Jet"]))
        self.assertEqual(snap["blueprints"]["session"][0]["contract"], "Yellow Level Contract: Limiting Potential Threat")


JOIN = '<{ts}> [Notice] <Join PU> address[34.181.214.30] port[64365] shard[{shard}] locationId[562954248454145] [Team_GameServices][GIM][Matchmaking]'


class ServerTests(StateTests):
    def test_region_names(self):
        self.assertEqual(region_of("pub_use1b_13165946_350")["short"], "use1b #350")
        self.assertEqual(region_of("pub_use1b_13165946_350")["label"], "US East")
        self.assertEqual(region_of("pub_apse2a_13165946_090")["label"], "Australia")
        self.assertEqual(region_of("pub_ape1a_13165946_020")["label"], "Asia")
        self.assertEqual(region_of("pub_euw1b_13165946_100")["label"], "EU West")

    def test_leaving_the_server(self):
        # Real order from 2026-12-12: joined, back to the main menu, then quit the game. Before 0.16.0 the app
        # kept showing that server as the current one.
        menu = "<2026-12-12T17:05:52.848Z> Requesting game mode Frontend_Main/SC_Frontend"
        quit_ = "<2026-12-12T17:06:15.358Z> [Notice] <SystemQuit> CSystem::Quit invoked with - cause=30016, reason=Quit via console command, exitCode=0, thread id=7756, main thread id=7756 [Team_Unknown][System]"
        (ev,) = parse(quit_)
        self.assertEqual((ev["type"], ev["reason"]), ("game_quit", "Quit via console command"))
        self.state.set_game(True, {})
        self.feed(JOIN.format(ts="2026-12-12T16:43:40.869Z", shard="pub_use1b_13165946_440"))
        self.assertEqual(self.state.snapshot()["servers"]["current"]["shard"], "pub_use1b_13165946_440")
        self.feed(menu)
        snap = self.state.snapshot()
        self.assertIsNone(snap["servers"]["current"])
        self.assertIsNone(snap["shard"])
        visit = self.state.servers.live.visits[-1]
        self.assertEqual((visit["start"], visit["end"]), ("2026-12-12T16:43:40.869Z", "2026-12-12T17:05:52.848Z"))
        self.feed(quit_)
        self.assertEqual(len(self.state.servers.live.visits), 1)      # not closed twice

    def test_no_game_no_current_server(self):
        # A crash writes no menu / quit line: once the game process is gone, no server is shown as current.
        self.state.set_game(True, {})
        self.feed(JOIN.format(ts="2026-12-12T16:43:40.869Z", shard="pub_use1b_13165946_440"))
        self.state.set_game(False, {})
        self.assertIsNone(self.state.snapshot()["servers"]["current"])
        self.state.set_game(True, {})
        self.assertIsNotNone(self.state.snapshot()["servers"]["current"])

    def test_ptu_server(self):
        # Real PTU (5.0) join, 2026-12-12. DisconnectLight is the local main-menu connection closing - not an error.
        r = region_of("ptu_use1b_13416434_010")
        self.assertEqual((r["label"], r["short"]), ("US East", "PTU use1b #010"))
        self.state.set_game(True, {})
        items = self.feed(
            "<2026-12-12T17:32:20.764Z> [Notice] <Join PU> address[203.0.113.10] port[64297] shard[ptu_use1b_13416434_010] locationId[562954248454145] [Team_GameServices][GIM][Matchmaking]",
            '<2026-12-12T17:32:20.779Z> [Notice] <Channel Disconnected> cause=30076 reason="DisconnectLight" frame=13364 isRemote=0 viewState=eCVS_InGame map="megamap" gamerules="SC_Frontend" hostType="Replicant" remoteAddr=<local>:12300 localAddr=<local>:16 connection={1, 0} session=00000000000000000000000000000000',
            '<2026-12-12T17:32:20.788Z> [Notice] <Channel Process Disconnection> cause=30076 reason="DisconnectLight" frame=13364 isRemote=0 map="megamap" gamerules="SC_Frontend" hostType="Replicant" remoteAddr=<local>:12300 localAddr=<local>:16 connection={1, 0} session=00000000000000000000000000000000',
            "<2026-12-12T17:32:21.227Z> [Notice] <Update Shard Id> New Shard Id: ptu_use1b_13416434_010. Old Shard Id [Team_OnlineTech][Telemetry][Services]")
        self.assertFalse(any("Disconnect" in i["title"] for i in items))
        cur = self.state.snapshot()["servers"]["current"]
        self.assertEqual((cur["shard"], cur["region_label"], cur["errors"]), ("ptu_use1b_13416434_010", "US East", []))
        self.assertEqual(len(self.state.servers.live.visits), 0)       # the shard update didn't start a 2nd visit
        names = self.state.servers.names
        names.set("pub_use1b_13165946_010", "some_live_name")
        self.assertIsNone(names.suggest("ptu_use1b_13416434_010"))     # a LIVE name isn't offered for a PTU server
        names.set("ptu_use1b_13400000_010", "older_ptu_name")
        self.assertEqual(names.suggest("ptu_use1b_13416434_010")["name"], "older_ptu_name")

    def test_ptu_login_replaces_the_live_character(self):
        # 2026-12-12: LIVE session, then the game restarted on the PTU (5.0). The 5.0 login line says
        # STATE_UNSPECIFIED (not read), so the connection line has to switch the character over.
        self.feed('<2026-12-12T16:43:20.000Z> [Notice] <Expect Incoming Connection> session=x node_id=y nickname="PartialLaugh" playerGEID=100000000001 [Team_Network][Network][Gateway]',
                  "<2026-12-12T16:50:00.000Z> [Notice] <Notification \"Entered Hurston Dynamics Jurisdiction\" [3]>")
        self.parser.reset()                 # what core does on a new Game.log (log_reset)
        self.state.new_game_log()
        self.assertIsNone(self.state.snapshot()["location"]["jurisdiction"])
        self.assertEqual(parse("<2026-12-12T17:28:32.134Z> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1700000000000 - updatedAt 1700000000001 - geid 100000000002 - accountId 1 - name PartialLaugh - state STATE_UNSPECIFIED [Team_GameServices][Login]"), [])
        self.feed('<2026-12-12T17:28:35.289Z> [Notice] <Expect Incoming Connection> session=00000000000000000000000000000000 node_id=00000000-0000-0000-0000-000000000000 nickname="PartialLaugh" playerGEID=100000000002 [Team_Network][Network][Gateway]')
        self.assertEqual(self.state.snapshot()["me"], {"name": "PartialLaugh", "geid": "100000000002"})

    @unittest.skipUnless(os.name == "nt", "Windows only")  # (the test uses Windows paths)
    def test_follows_the_install_being_played(self):
        # Start the PTU while the app follows LIVE: it switches to the PTU's Game.log by itself, once per launch.
        from types import SimpleNamespace
        from unittest import mock
        from app.core import Companion
        base = r"C:\Program Files\Roberts Space Industries\StarCitizen"
        installs = [{"version": v, "path": base + "\\" + v} for v in ("LIVE", "PTU")]
        switched, seen = [], []
        app = SimpleNamespace(state=SimpleNamespace(set_game=lambda r, i: seen.append(i)), settings={},
                              log_override=None, history=None, install=installs[0], _followed_pid=None,
                              installs=[], switch_version=switched.append)

        class RunNow:
            def __init__(self, target, args, **_):
                self.run = lambda: target(*args)

            def start(self):
                self.run()

        with mock.patch("app.core.find_installs", return_value=installs), mock.patch("app.core.threading.Thread", RunNow):
            ptu = {"pid": 42, "cpu": 1.0, "ram_mb": 900, "exe": base + r"\PTU\Bin64\StarCitizen.exe"}
            Companion._game_status(app, True, ptu)
            Companion._game_status(app, True, ptu)                    # same launch: not again
            Companion._game_status(app, True, dict(ptu, pid=43, exe=base + r"\LIVE\Bin64\StarCitizen.exe"))
        self.assertEqual(switched, ["PTU"])        # LIVE is what's followed in this fake, so no switch for pid 43
        self.assertNotIn("exe", seen[0])            # the path isn't put in the dashboard state

    def test_revisit_same_day_and_errors(self):
        items = self.feed(JOIN.format(ts="2026-12-11T18:00:00.000Z", shard="pub_use1b_13165946_350"),
                          '<2026-12-11T18:30:00.000Z> [Notice] <Channel Disconnected> cause=30016 reason="Remote Disconnect - Player requested disconnect" frame=1 isRemote=1 map="megamap"',
                          JOIN.format(ts="2026-12-11T18:40:00.000Z", shard="pub_use1b_13165946_120"),
                          '<2026-12-11T18:50:00.000Z> [Notice] <Error Popup Opened> errorCode=60028 [Team_UI][Disconnection]',
                          '<2026-12-11T18:50:01.000Z> [Notice] <Channel Process Disconnection> cause=64010 reason="Remote Disconnect - ResolvePlayerLocation timed out after 720.01 seconds" frame=1 isRemote=1 map="megamap"',
                          JOIN.format(ts="2026-12-11T19:00:00.000Z", shard="pub_use1b_13165946_350"))
        titles = [i["title"] for i in items]
        self.assertIn("first time this session", titles[0])
        self.assertTrue(any("Error popup 60028" in t for t in titles))
        self.assertTrue(any("Disconnect 64010" in t for t in titles))
        self.assertIn("ALREADY BEEN HERE this session (1x)", titles[-2])
        self.assertIn("Unknown server name", titles[-1])
        snap = self.state.snapshot()["servers"]
        self.assertEqual(snap["current"]["visited_today"], 1)
        self.assertEqual({r["shard"]: r["visits"] for r in snap["today"]},
                         {"pub_use1b_13165946_350": 2, "pub_use1b_13165946_120": 1})
        self.assertEqual(next(r for r in snap["today"] if r["shard"].endswith("_120"))["errors"], 2)
        self.assertNotIn("history", snap)   # trimmed: only today / this session is sent

    def test_session_past_midnight_remembers_earlier_servers(self):
        from datetime import datetime, timedelta
        # local 23:00 on one day, then 01:30 the next day (no 4-hour break) -> same gaming session
        d0 = datetime.now().astimezone().replace(hour=23, minute=0, second=0, microsecond=0) - timedelta(days=2)
        z = lambda dt: dt.astimezone(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self.feed(JOIN.format(ts=z(d0), shard="pub_use1b_13165946_350"),
                  JOIN.format(ts=z(d0 + timedelta(hours=1)), shard="pub_use1b_13165946_120"))
        items = self.feed(JOIN.format(ts=z(d0 + timedelta(hours=2, minutes=30)), shard="pub_use1b_13165946_350"))
        self.assertIn("ALREADY BEEN HERE", items[0]["title"])
        # a different day after a long break: a new session
        items = self.feed(JOIN.format(ts=z(d0 + timedelta(hours=44)), shard="pub_use1b_13165946_120"))
        self.assertIn("first time this session", items[0]["title"])

    def test_history_range_loads_only_those_days_from_the_old_logs(self):
        import time as _t
        from collections import deque
        from app.core import Companion
        kill = ("<{ts}> [Notice] <Vehicle Destroyed> Vehicle 'RSI_Aurora_MR_968380642559' [968380642559] class "
                "'RSI_Aurora_MR' (owner player [100000000001], driver [0]) destroyed: reason [Combat] level [0] -> [2] "
                "flags [4066] killer '{k}' [204538687888] authority [0] [Team_CGP4][Vehicle]")   # MY ship: a fight I was in
        me = LOGIN_T.format(ts="2026-12-01T17:59:00.000Z")
        root = Path(self.tmp.name)
        backups = root / "LogBackups"
        backups.mkdir()
        (backups / "a.log").write_text("\n".join([me, JOIN.format(ts="2026-12-01T18:00:00.000Z", shard="pub_use1b_13165946_350"),
                                                  kill.format(ts="2026-12-01T18:05:00.000Z", k="Raider_Kestrel")]))
        (backups / "b.log").write_text("\n".join([me, JOIN.format(ts="2026-12-05T18:00:00.000Z", shard="pub_use1b_13165946_120"),
                                                  kill.format(ts="2026-12-05T18:05:00.000Z", k="Pirate_Two")]))
        live = root / "Game.log"
        live.write_text(kill.format(ts="2026-12-10T18:05:00.000Z", k="Late_Name"))
        c = Companion.__new__(Companion)                 # the history logic only: no server, no threads besides the loader
        c.install, c.parser, c.state, c.servers = {"log": str(live), "backups": str(backups)}, LineParser(), self.state, self.state.servers
        c.raw, c.stop_event, c._lock, c.tailer, c.history = deque(), threading.Event(), threading.RLock(), None, None
        c.history_lines = c.events_read = 0
        c.broadcaster = type("B", (), {"send": lambda *a: None, "count": 0})()
        c.bootstrap = lambda: {}
        self.assertTrue(c.load_history("2026-12-05", "2026-12-05")["ok"])
        end = _t.time() + 10
        while c.history.get("loading") and _t.time() < end:
            _t.sleep(0.05)
        snap = self.state.snapshot()
        self.assertEqual([k["killer"] for k in snap["combat"]["kills"]], ["Pirate_Two"])
        self.assertEqual([p["name"] for p in self.state.people_rows()], ["Pirate_Two"])   # destroyed MY ship
        self.assertEqual([s["shard"] for s in snap["servers"]["today"]], ["pub_use1b_13165946_120"])
        # a.log and b.log may cover the day (a.log runs until its last change); Game.log starts later: not read
        self.assertEqual(c.history["status"], "2 logs loaded")
        self.assertFalse(any((self.store.dir).glob("*.jsonl")))   # old events aren't written into this run's logs
        self.assertFalse(c.load_history("not a date", "")["ok"])


class ServerNameTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = SessionStore(root)
        self.servers = ServerHistory(root / "server_history.json")
        self.state = AppState(Settings(root / "settings.json"), self.store, JsonFile(root / "contacts.json"), self.servers)
        self.parser = LineParser()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def join(self, shard, ts="2026-12-11T18:00:00.000Z"):
        items = []
        for ev in self.parser.feed(JOIN.format(ts=ts, shard=shard)):
            items.extend(self.state.apply(ev))
        return items

    def test_unknown_name_alerts_then_name_is_used(self):
        items = self.join("pub_use1b_13165946_350")
        alert = next(i for i in items if i["kind"] == "server_unnamed")
        self.assertTrue(alert["alert"])
        self.assertEqual(self.state.snapshot()["servers"]["current"]["name"], None)

        self.servers.names.set("pub_use1b_13165946_350", "  beautiful_pigeon ")
        snap = self.state.snapshot()["servers"]
        self.assertEqual(snap["current"]["name"], "beautiful_pigeon")
        self.assertEqual(snap["today"][0]["name"], "beautiful_pigeon")
        self.assertEqual(snap["named"][0]["name"], "beautiful_pigeon")

        items = self.join("pub_use1b_13165946_350", ts="2026-12-11T19:00:00.000Z")
        self.assertIn("'beautiful_pigeon'", items[0]["title"])
        self.assertFalse(any(i["kind"] == "server_unnamed" for i in items))

        # Saved names survive a restart
        again = ServerHistory(Path(self.tmp.name) / "server_history.json")
        self.assertEqual(again.names.get("pub_use1b_13165946_350"), "beautiful_pigeon")
        # Removing a name
        self.servers.names.set("pub_use1b_13165946_350", "")
        self.assertIsNone(self.servers.names.get("pub_use1b_13165946_350"))

    def test_suggestion_after_patch(self):
        self.servers.names.set("pub_use1b_13165946_350", "beautiful_pigeon")
        sug = self.servers.names.suggest("pub_use1b_13300000_350")  # same server number, newer build
        self.assertEqual(sug["name"], "beautiful_pigeon")
        self.assertIsNone(self.servers.names.suggest("pub_use1b_13300000_351"))
        items = self.join("pub_use1b_13300000_350")
        self.assertTrue(any("maybe 'beautiful_pigeon'" in i["title"] for i in items))

    # --- read from the "Connecting to <name>." dialog -------------------------------------------
    def reader(self):
        from app.screen import ServerNameReader
        r = ServerNameReader(threading.Event(), lambda: True, self.state.server_name_read)
        r._ok = True   # not started: the tests drive it by hand
        self.state.namer = r
        return r

    def live_join(self, shard):
        items = []
        for ev in self.parser.feed(JOIN.format(ts="2026-12-12T00:29:30.909Z", shard=shard)):
            items.extend(self.state.apply(ev, replay=False))
        return items

    def test_parse_connecting_text(self):
        from app.screen import parse_server_name
        self.assertEqual(parse_server_name("GAME SERVER QUEUE\nConnecting to helpful_restriction.\nYour current "
                                           "position in the queue is 5."), "helpful_restriction")
        self.assertEqual(parse_server_name("Connecting to helpful—restriction."), "helpful_restriction")  # low-res OCR
        self.assertEqual(parse_server_name("Connecting to Beautiful_Pigeon"), "beautiful_pigeon")
        # three-word names, with OCR's mixed separators
        self.assertEqual(parse_server_name("Connecting to big_red_balloon."), "big_red_balloon")
        self.assertEqual(parse_server_name("Connecting to big—red _ balloon"), "big_red_balloon")
        self.assertEqual(parse_server_name("Connecting to helpful_restriction. Your current position"), "helpful_restriction")
        self.assertIsNone(parse_server_name("Connecting to helpf striction."))  # unreadable -> ask the user
        self.assertIsNone(parse_server_name("PERSISTENT UNIVERSE"))

    def test_menu_marker_is_parsed(self):
        evs = parse("<2026-12-11T23:30:37.013Z> Requesting game mode Frontend_Main/SC_Frontend")
        self.assertEqual(evs[0]["type"], "game_mode")
        self.assertTrue(evs[0]["frontend"])

    def test_name_read_before_join_is_saved(self):
        r = self.reader()
        self.state.apply(parse("<2026-12-11T23:30:37.013Z> Requesting game mode Frontend_Main/SC_Frontend")[0])
        self.assertTrue(r.at_menu)
        r._got("helpful_restriction")
        items = self.live_join("pub_use1b_13165946_390")
        self.assertFalse(any(i["kind"] == "server_unnamed" for i in items))   # no "type it in" alert
        self.assertEqual(self.servers.names.get("pub_use1b_13165946_390"), "helpful_restriction")
        self.assertEqual(self.servers.names.source("pub_use1b_13165946_390"), "screen")
        named = [i for i in self.state.take_pending_items() if i["kind"] == "server_named"]
        self.assertIn("'helpful_restriction'", named[0]["title"])
        self.assertFalse(r.at_menu)

    def test_name_read_just_after_join_is_saved(self):
        r = self.reader()
        r.menu(True)
        self.live_join("pub_use1b_13165946_390")
        self.assertIsNotNone(r.pending)
        r._got("helpful_restriction")
        self.assertEqual(self.servers.names.get("pub_use1b_13165946_390"), "helpful_restriction")
        self.assertIsNone(r.pending)

    def test_nothing_read_asks_the_user(self):
        r = self.reader()
        r.menu(True)
        self.live_join("pub_use1b_13165946_390")
        r.pending = (r.pending[0], r.pending[1] - r.GRACE - 1)  # grace period over
        r._expire_pending()
        items = self.state.take_pending_items()
        self.assertTrue(any(i["kind"] == "server_unnamed" and i["alert"] for i in items))
        self.assertIsNone(self.servers.names.get("pub_use1b_13165946_390"))

    def test_typed_name_wins_and_old_reads_do_not_carry_over(self):
        r = self.reader()
        self.servers.names.set("pub_use1b_13165946_390", "my name")
        r.menu(True)
        r._got("helpful_restriction")
        self.live_join("pub_use1b_13165946_390")
        self.assertEqual(self.servers.names.get("pub_use1b_13165946_390"), "my name")
        # A name read during an earlier menu visit is forgotten when you come back to the menu
        r._got("stale_name")
        r.menu(False)
        r.menu(True)
        self.assertIsNone(r.last)


CORPSE = ("<{ts}> [Notice] <Adding non kept item [CSCActorCorpseUtils::PopulateItemPortForItemRecoveryEntitlement]> "
          "Item '{cls}_976123034752 - Class({cls}) - Context(Streamable Runtime-spawned) - Socpak()', Recorded data is: "
          "Port Name 'x', Class GUID: 'y' [Team_CoreGameplayFeatures][Unknown]")
MY_BODY = ("<{ts}> [Notice] <AttachmentReceived> Player[Me_Pilot] Attachment[body_01_noMagicPocket_976123034752, "
           "body_01_noMagicPocket, 976123034752] Status[persistent] Port[Body_ItemPort] Elapsed[74.758438] "
           "[Team_CoreGameplayFeatures][Inventory]")
OTHER_CORPSE = ("<{ts}> [Notice] <Adding non kept item [CSCActorCorpseUtils::PopulateItemPortForItemRecoveryEntitlement]> "
                "Item '{cls}_941753284467 - Class({cls}) - Context(Streamable Runtime-spawned) - Socpak()', Recorded data "
                "is: Port Name 'x', Class GUID: 'y' [Team_CoreGameplayFeatures][Unknown]")
TRAM = "<{ts}> [Notice] <Player entered carriage> [TRANSPORT] Player {name}[{id}] entered this carriage, which is NOT authoritative"
NOTIF = '<{ts}> [Notice] <SHUDEvent_OnNotification> Added notification "{text}: " [41] to queue. New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [x]'


class IncidentTests(StateTests):
    def test_on_foot_death_injury_and_nearby_players(self):
        self.feed(JOIN.format(ts="2026-12-11T03:24:28.000Z", shard="pub_apse2a_13165946_090"),
                  # players the game showed you (here: money offers on your HUD) - not hidden log lines (0.19.4)
                  NOTIF.format(ts="2026-12-11T03:20:00.000Z", text="Stranger_A wants to send you 100 aUEC"),
                  NOTIF.format(ts="2026-12-11T03:26:00.000Z", text="Stranger_B wants to send you 100 aUEC"))
        self.state.set_contact("Stranger_B", "hostile")
        self.state.me = {"name": "Me_Pilot", "geid": "100000000001"}
        self.feed(MY_BODY.format(ts="2026-12-11T03:00:00.000Z"))
        items = self.feed(NOTIF.format(ts="2026-12-11T03:27:00.000Z", text="Minor Injury Detected - Left arm - Tier 3 Treatment Required"),
                          CORPSE.format(ts="2026-12-11T03:28:09.241Z", cls="body_01_noMagicPocket"),
                          CORPSE.format(ts="2026-12-11T03:28:09.241Z", cls="behr_rifle_ballistic_03"),
                          CORPSE.format(ts="2026-12-11T03:28:09.300Z", cls="rsi_odyssey_undersuit_01"),
                          CORPSE.format(ts="2026-12-11T03:28:09.300Z", cls="rsi_odyssey_undersuit_01"))
        snap = self.state.snapshot()
        deaths = snap["combat"]["deaths"]  # newest first
        self.assertEqual([d["kind"] for d in deaths], ["death", "injury"])
        self.assertEqual(deaths[1]["how"], "Minor injury - left arm (tier 3 treatment)")
        self.assertEqual(deaths[0]["gear"], ["body_01_noMagicPocket", "behr_rifle_ballistic_03", "rsi_odyssey_undersuit_01"])
        self.assertEqual([p["name"] for p in deaths[0]["nearby"]], ["Stranger_B", "Stranger_A"])  # hostile first
        self.assertEqual((snap["my"]["deaths"], snap["my"]["foot_deaths"], snap["my"]["injuries"]), (1, 1, 1))
        self.assertTrue(any("nearby: Stranger_B (hostile)" in (i.get("detail") or "") for i in items))

    def test_ship_death_then_gear_list_is_one_death(self):
        self.feed("<2026-05-28T02:08:28.471Z> [Notice] <[ActorState] Dead> [ACTOR STATE][CSCActorControlStateDead::PrePhysicsUpdate] Actor 'Me_Pilot' [204821709558] ejected from zone 'ORIG_m80_342488165307' [342488165307] to zone 'OOC_Stanton_3_ArcCorp' [309009953142] due to previous zone being in a destroyed vehicle with detached interior.")
        self.state.me = {"name": "Me_Pilot", "geid": "204821709558"}
        self.feed(MY_BODY.format(ts="2026-05-28T02:00:00.000Z"))
        self.feed("<2026-05-28T02:09:28.471Z> [Notice] <[ActorState] Dead> [ACTOR STATE][CSCActorControlStateDead::PrePhysicsUpdate] Actor 'Me_Pilot' [204821709558] ejected from zone 'ORIG_m80_342488165307' [342488165307] to zone 'OOC_Stanton_3_ArcCorp' [309009953142] due to previous zone being in a destroyed vehicle with detached interior.",
                  CORPSE.format(ts="2026-05-28T02:09:59.000Z", cls="body_01_noMagicPocket"))
        deaths = [d for d in self.state.snapshot()["combat"]["deaths"] if d["kind"] == "death"]
        self.assertEqual(len(deaths), 1)
        self.assertEqual(deaths[0]["gear"], ["body_01_noMagicPocket"])

    def test_corpse_burst_before_ship_death_is_one_death(self):
        """Seen on the user's 2026-11-28 log: your corpse burst came ~30 s BEFORE the [ActorState] Dead line."""
        self.state.me = {"name": "Me_Pilot", "geid": "204821709558"}
        self.feed(MY_BODY.format(ts="2026-11-28T19:00:00.000Z"),
                  CORPSE.format(ts="2026-11-28T20:03:22.479Z", cls="body_01_noMagicPocket"),
                  CORPSE.format(ts="2026-11-28T20:03:22.479Z", cls="behr_rifle_ballistic_03"),
                  "<2026-11-28T20:03:53.182Z> [Notice] <[ActorState] Dead> [ACTOR STATE][CSCActorControlStateDead::PrePhysicsUpdate] Actor 'Me_Pilot' [204821709558] ejected from zone 'AEGS_Idris_P_939765827343' [939765827343] to zone 'SolarSystem' [1] due to x.")
        snap = self.state.snapshot()
        deaths = [d for d in snap["combat"]["deaths"] if d["kind"] == "death"]
        self.assertEqual(len(deaths), 1)
        self.assertEqual(deaths[0]["ship"], "Aegis Idris P")
        self.assertEqual(deaths[0]["gear"], ["body_01_noMagicPocket", "behr_rifle_ballistic_03"])
        self.assertEqual((snap["my"]["deaths"], snap["my"].get("foot_deaths", 0)), (1, 0))

    def test_emergency_notification_at_ship_death_is_not_a_down(self):
        """User's 2026-11-28 log: [ActorState] Dead at 20:22:45.785, 'Emergency Services' at .790 -> one death."""
        self.state.me = {"name": "Me_Pilot", "geid": "204821709558"}
        self.feed("<2026-11-28T20:22:45.785Z> [Notice] <[ActorState] Dead> [ACTOR STATE][CSCActorControlStateDead::PrePhysicsUpdate] "
                  "Actor 'Me_Pilot' [204821709558] ejected from zone 'GLSN_Basher_960183172080' [960183172080] to zone 'pyro3' [1] due to x.",
                  NOTIF.format(ts="2026-11-28T20:22:45.790Z", text="Standby, Local Emergency Services Are En Route"))
        snap = self.state.snapshot()
        self.assertEqual([d["kind"] for d in snap["combat"]["deaths"]], ["death"])
        self.assertEqual((snap["my"].get("deaths", 0), snap["my"].get("downs", 0)), (1, 0))
        # On its own (on foot), the same notification still means you were downed
        self.feed(NOTIF.format(ts="2026-11-28T21:00:00.000Z", text="Standby, Local Emergency Services Are En Route"))
        self.assertEqual(self.state.snapshot()["my"].get("downs", 0), 1)

    def test_other_players_corpse_is_not_your_death(self):
        """2026-12-12: Target_Brask's body near the user was counted as the user's death."""
        self.state.me = {"name": "Me_Pilot", "geid": "204821709558"}
        self.feed(MY_BODY.format(ts="2026-12-12T02:00:00.000Z"),
                  OTHER_CORPSE.format(ts="2026-12-12T02:52:19.136Z", cls="body_01_noMagicPocket"),
                  OTHER_CORPSE.format(ts="2026-12-12T02:52:19.136Z", cls="vgl_flightsuit_05_01_01"))
        snap = self.state.snapshot()
        self.assertEqual(snap["combat"]["deaths"], [])
        self.assertEqual(snap["my"].get("deaths", 0), 0)

    def test_screen_text_name_matching(self):
        from app.screen import ScreenWatcher
        w = ScreenWatcher(Path(self.tmp.name), threading.Event(), lambda: False, lambda: 1,
                          lambda: {"Rival_One", "Wingman_Orrin"}, lambda *a: None)
        found = w.match_names("RESPAWN\nYou were killed by Some-Pirate\nrival_one is nearby\n Wingman_Orrinx")
        self.assertEqual(found, [{"name": "Some-Pirate", "why": "named on screen"},
                                 {"name": "Rival_One", "why": "known player on screen"}])


class FpsTests(unittest.TestCase):
    def setUp(self):
        from app import fps
        self.fps = fps

    def feed(self, stats, app, fps, seconds=1.2, frame_type="Application", displayed=None, start=0.0):
        step = 1000.0 / fps
        n = int(seconds * fps)
        for i in range(n):
            stats.add(app, start + i * step, frame_type, displayed if displayed is not None else step)

    def test_plain_fps(self):
        s = self.fps.FrameStats()
        self.feed(s, "StarCitizen.exe", 60)
        r = s.compute()
        self.assertAlmostEqual(r["base_fps"], 60, delta=1)
        self.assertFalse(r["frame_gen"])
        self.assertAlmostEqual(r["frametime_ms"], 16.67, delta=0.3)

    def test_labelled_afmf(self):
        s = self.fps.FrameStats()
        # 70 app frames/s + 70 AFMF frames/s interleaved, each on screen ~7.1 ms
        for i in range(84):
            t = i * (1000 / 70)
            s.add("StarCitizen.exe", t, "Application", 1000 / 140)
            s.add("StarCitizen.exe", t + 1000 / 140, "AMD_AFMF", 1000 / 140)
        r = s.compute()
        self.assertAlmostEqual(r["base_fps"], 70, delta=1.5)
        self.assertAlmostEqual(r["shown_fps"], 140, delta=2)
        self.assertEqual((r["frame_gen"], r["fg_source"], r["multiplier"]), (True, "AMD AFMF", 2.0))

    def test_unlabelled_driver_frame_gen(self):
        s = self.fps.FrameStats()
        # NVIDIA Smooth Motion style: only app frames are reported, but each is on screen half as long
        self.feed(s, "StarCitizen.exe", 60, displayed=1000 / 120)
        r = s.compute()
        self.assertEqual((r["frame_gen"], r["fg_source"]), (True, "driver frame gen"))
        self.assertAlmostEqual(r["shown_fps"], 120, delta=2)

    def test_lossless_scaling(self):
        s = self.fps.FrameStats()
        self.feed(s, "StarCitizen.exe", 50, displayed=0)  # game's own window not displayed directly
        self.feed(s, "LosslessScaling.exe", 150)
        r = s.compute()
        self.assertEqual((r["frame_gen"], r["fg_source"]), (True, "Lossless Scaling"))
        self.assertAlmostEqual(r["base_fps"], 50, delta=1)
        self.assertAlmostEqual(r["shown_fps"], 150, delta=3)

    def test_csv_reader_from_presentmon_output(self):
        """Feeds documented PresentMon 2.x CSV (banner + header + rows) through the reader thread code."""
        fps = self.fps
        header = ("Application,ProcessID,SwapChainAddress,PresentRuntime,SyncInterval,PresentFlags,AllowsTearing,"
                  "PresentMode,FrameType,CPUStartTime,MsBetweenSimulationStart,MsCPUBusy,MsCPUWait,MsGPULatency,"
                  "MsGPUTime,MsGPUBusy,MsGPUWait,DisplayLatency,DisplayedTime,MsAnimationError,AnimationTime")
        lines = ["Started recording.", header]
        for i in range(80):
            lines.append(f"StarCitizen.exe,1234,0x1,DXGI,0,0,1,Composed: Flip,Application,{i * 12.5:.4f},"
                         f"12.5,10,2.5,1,9,9,0,20,12.5,0,{i * 12.5:.4f}")
        data = ("\r\n".join(lines) + "\r\n").encode()

        class FakeProc:
            def __init__(self):
                import io as _io
                self.stdout = _io.BytesIO(data)

            def poll(self):
                return None

        mon = fps.FrameMonitor(threading.Event())
        p = FakeProc()
        mon.proc, mon._want = p, True
        mon._read(p)
        r = mon.stats.compute()
        self.assertAlmostEqual(r["base_fps"], 80, delta=1)
        self.assertFalse(r["frame_gen"])

    def test_csv_reader_real_presentmon_261_layout(self):
        """Exact header PresentMon 2.6.1 wrote while Star Citizen was running (TimeInMs, MsBetweenDisplayChange -
        not the CPUStartTime / DisplayedTime its docs describe). This mismatch once made the overlay show nothing."""
        fps = self.fps
        header = ("Application,ProcessID,SwapChainAddress,PresentRuntime,SyncInterval,PresentFlags,AllowsTearing,"
                  "PresentMode,FrameType,TimeInMs,MsBetweenSimulationStart,MsBetweenPresents,MsBetweenDisplayChange,"
                  "MsInPresentAPI,MsRenderPresentLatency,MsUntilDisplayed,CPUStartTimeInMs,MsBetweenAppStart,MsCPUBusy,"
                  "MsCPUWait,MsGPULatency,MsGPUTime,MsGPUBusy,MsGPUWait,MsAnimationError,AnimationTime,MsFlipDelay")
        lines = [header] + [
            f"StarCitizen.exe,13412,0x5AB29B16920,DXGI,0,512,1,Hardware: Independent Flip,Application,{i * 10.0:.4f},NA,"
            f"10.0,10.0,0.3,10.0,10.0,{i * 10.0:.4f},10.0,9.7,0.3,9.6,10.0,9.9,0.1,NA,{i * 10.0:.4f},NA"
            for i in range(120)]
        data = ("\r\n".join(lines) + "\r\n").encode()

        class FakeProc:
            def __init__(self):
                import io as _io
                self.stdout = _io.BytesIO(data)

            def poll(self):
                return None

        mon = fps.FrameMonitor(threading.Event())
        p = FakeProc()
        mon.proc, mon._want = p, True
        mon._read(p)
        r = mon.stats.compute()
        self.assertAlmostEqual(r["base_fps"], 100, delta=1)
        self.assertAlmostEqual(r["shown_fps"], 100, delta=1)
        self.assertFalse(r["frame_gen"])


@unittest.skipUnless(os.name == "nt", "Windows only")
class RtssTests(unittest.TestCase):
    """Creates a fake RTSS shared memory block (same layout as RTSSSharedMemory.h) and checks our writes."""

    def test_claim_update_release(self):
        import ctypes, struct
        from app import rtss
        k32 = ctypes.windll.kernel32
        k32.CreateFileMappingW.restype = ctypes.c_void_p
        k32.CreateFileMappingW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                                           ctypes.c_uint32, ctypes.c_wchar_p]
        k32.MapViewOfFile.restype = ctypes.c_void_p
        k32.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
        name = f"VerseLedgerTestRTSS_{id(self)}"
        entry, arr_off, n = 4608, 64, 4
        size = arr_off + entry * n
        h = k32.CreateFileMappingW(ctypes.c_void_p(-1), None, 0x04, 0, size, name)
        base = k32.MapViewOfFile(h, 0xF001F, 0, 0, 0)
        ctypes.memmove(base, struct.pack("<9I", rtss.SIGNATURE, 0x00020007, 0, 0, 0, entry, arr_off, n, 5), 36)
        ctypes.memmove(base + arr_off + entry + 256, b"HWiNFO\0", 7)  # slot 1 taken by another tool
        old = rtss.MAPPING
        rtss.MAPPING = name
        try:
            osd = rtss.RtssOsd()
            self.assertTrue(osd.update("DataLink: 84 FPS  11.9 ms"))
            slot2 = base + arr_off + 2 * entry
            self.assertEqual(ctypes.string_at(slot2 + 256).split(b"\0")[0], rtss.OWNER)
            self.assertEqual(ctypes.string_at(slot2 + 512).split(b"\0")[0], b"DataLink: 84 FPS  11.9 ms")
            self.assertEqual(ctypes.string_at(base + arr_off + entry + 256).split(b"\0")[0], b"HWiNFO")  # untouched
            self.assertEqual(struct.unpack("<I", ctypes.string_at(base + 32, 4))[0], 6)  # frame counter bumped
            osd.update("DataLink: 90 FPS")
            self.assertEqual(ctypes.string_at(slot2 + 512).split(b"\0")[0], b"DataLink: 90 FPS")  # same slot reused
            osd.release()
            self.assertEqual(ctypes.string_at(slot2 + 256, 1), b"\0")
            self.assertEqual(osd.status, "off")
        finally:
            rtss.MAPPING = old
            k32.UnmapViewOfFile(ctypes.c_void_p(base))
            k32.CloseHandle(ctypes.c_void_p(h))

    def test_not_running(self):
        from app import rtss
        old = rtss.MAPPING
        rtss.MAPPING = "VerseLedgerDefinitelyNotThere"
        try:
            osd = rtss.RtssOsd()
            self.assertFalse(osd.update("x"))
            self.assertEqual(osd.status, "RTSS not running")
        finally:
            rtss.MAPPING = old


@unittest.skipUnless(os.name == "nt", "Windows only")
class OverlayPlacementTests(unittest.TestCase):
    def test_corners_custom_and_size(self):
        import tkinter as tk
        from app import overlay as ov
        root = tk.Tk()
        root.withdraw()
        tmp = tempfile.TemporaryDirectory()
        try:
            settings = Settings(Path(tmp.name) / "s.json")

            class FakeMon:
                def snapshot(self):
                    return {"status": "measuring", "base_fps": 84.0, "shown_fps": 84.0, "frame_gen": False,
                            "frametime_ms": 11.9}

                def start(self): pass

                def stop(self): pass

            game = {"left": 1920, "top": 0, "width": 2560, "height": 1440}  # game on the 2nd monitor
            orig = (ov.find_game_window, ov.game_is_foreground)
            ov.find_game_window, ov.game_is_foreground = (lambda: game), (lambda: True)
            real_running = ov.rtss_running
            ov.rtss_running = lambda: False  # window placement first - independent of a real RivaTuner on this PC
            o = ov.FpsOverlay(root, FakeMon(), settings)
            o.enabled = True
            o._build()

            def pos():
                o._update()
                root.update_idletasks()
                geo = o.top.geometry()  # WxH+X+Y
                _, x, y = geo.replace("x", "+", 1).split("+", 1)[0], *map(int, geo.split("+")[1:])
                return x, y, o.top.winfo_reqwidth(), o.top.winfo_reqheight()

            x, y, w, h = pos()
            self.assertEqual((x, y), (1920 + ov.MARGIN, ov.MARGIN))
            settings.update({"overlay_corner": "bottom-right"})
            x, y, w, h = pos()
            self.assertEqual((x, y), (1920 + 2560 - w - ov.MARGIN, 1440 - h - ov.MARGIN))
            settings.update({"overlay_corner": "custom", "overlay_x": 0.5, "overlay_y": 0.25})
            x, y, w, h = pos()
            self.assertEqual((x, y), (1920 + 1280, 360))
            small_w = w
            settings.update({"overlay_size": 32})
            x, y, w, h = pos()
            self.assertGreater(w, small_w)  # bigger font -> bigger box
            self.assertIn("84 FPS", o.big.cget("text"))
            # RivaTuner mode: the FPS goes to RTSS and our window is hidden (nothing on top of the game)
            sent = []
            o.rtss.update = lambda text: sent.append(text) or True
            orig_running = ov.rtss_running
            ov.rtss_running = lambda: True
            settings.update({"overlay_mode": "auto"})
            o._update()
            self.assertEqual((o.via, o._visible), ("rtss", False))
            self.assertEqual(sent[-1], "<C=EFEFEF>84 FPS  11.9 ms<C>")      # just the numbers, coloured
            settings.update({"overlay_color": "#33ff66"})
            o._update()
            self.assertEqual(sent[-1], "<C=33FF66>84 FPS  11.9 ms<C>")
            self.assertEqual(ov.normalize_color("nonsense"), ov.FG)
            ov.rtss_running = lambda: False            # auto without RTSS -> back to the window
            o._update()
            self.assertEqual((o.via, o._visible), ("window", True))
            settings.update({"overlay_mode": "rtss"})  # forced RTSS: never the window
            o._update()
            self.assertEqual((o.via, o._visible), ("rtss", False))
            ov.rtss_running = real_running
            ov.find_game_window, ov.game_is_foreground = orig
        finally:
            root.destroy()
            tmp.cleanup()


class PartyStateTests(StateTests):
    def test_party_tracking_and_no_sighting_sharing(self):
        self.feed("<2026-12-11T01:19:57.380Z> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1 - updatedAt 2 - geid 111 - accountId 1 - name Me_Pilot - state STATE_CURRENT [x]",
                  JOIN.format(ts="2026-12-11T03:00:00.000Z", shard="pub_use1b_13165946_350"),
                  '<2026-12-11T03:01:00.000Z> [Notice] <SHUDEvent_OnNotification> Added notification "New Member Joined',
                  '<2026-12-11T03:01:00.000Z> Wingman_A has joined the party.: " [15] to queue. New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [x]')
        self.assertEqual(self.state.party, {"Wingman_A"})
        self.state.take_outbox()
        # sightings are NOT shared any more (0.19.4: Terms of Service), and members' sightings are ignored -
        # the group only gets what someone would say out loud (intel / incident records, see test_intel.py)
        self.feed(NOTIF.format(ts="2026-12-11T03:02:00.000Z", text="Stranger_C wants to send you 100 aUEC"))
        self.assertEqual([o for o in self.state.take_outbox() if o.get("k") == "sight"], [])
        self.state.apply_remote("Wingman_A", {"k": "sight", "name": "Pirate_X", "status": "hostile",
                                              "shard": "pub_use1b_13165946_350", "server": "use1b #350",
                                              "ts": "2026-12-11T03:03:00.000Z", "detail": "destroyed their ship"})
        self.assertEqual(self.state.take_pending_items(), [])
        self.assertNotIn("Pirate_X", {e["name"] for e in self.state.people_rows()})
        # leaving the party clears it
        self.feed('<2026-12-11T03:10:00.000Z> [Notice] <SHUDEvent_OnNotification> Added notification "You have been kicked from the party.: " [52] to queue. New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [x]')
        self.assertEqual(self.state.party, set())

    def test_group_room_hides_the_code(self):
        from app.party import group_room
        code = "VL-AAAA-BBBB-CCCC-DDDD"
        self.assertEqual(group_room(code), group_room(f"  {code}\n"))
        self.assertNotIn("AAAA", group_room(code))
        self.assertNotEqual(group_room(code), group_room("VL-OTHER"))


class RtssSetupTests(unittest.TestCase):
    def test_winget_version_parsing(self):
        from app import rtss_setup as rs
        m = rs.RtssManager(Settings(Path(tempfile.mkdtemp()) / "s.json"))
        orig = rs._winget
        try:
            rs._winget = lambda *a, **k: (0, "Name                        Id          Version Available Source\n"
                                             "---------------------------------------------------------------\n"
                                             "Rivatuner Statistics Server Guru3D.RTSS 7.3.6   7.3.7     winget\n")
            m.refresh_version()
            self.assertEqual((m.installed_version, m.available_version), ("7.3.6", "7.3.7"))
            rs._winget = lambda *a, **k: (0, "Rivatuner Statistics Server Guru3D.RTSS 7.3.7 winget\n")
            m.refresh_version()
            self.assertEqual((m.installed_version, m.available_version), ("7.3.7", None))
        finally:
            rs._winget = orig


class SettingsFileTests(unittest.TestCase):
    def test_bom_file_is_read_and_bad_file_is_kept(self):
        import json as _json
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "settings.json"
            p.write_bytes(b"\xef\xbb\xbf" + _json.dumps({"fps_overlay": True, "update_code": "VL-X"}).encode())
            s = Settings(p)
            self.assertEqual((s.get("fps_overlay"), s.get("update_code")), (True, "VL-X"))  # BOM tolerated
            mtime = p.stat().st_mtime_ns
            s.update({"fps_overlay": True})  # unchanged value -> file not rewritten
            self.assertEqual(p.stat().st_mtime_ns, mtime)
            p.write_text("{ not json", encoding="utf-8")
            s2 = Settings(p)
            self.assertEqual(s2.get("update_code"), "")                     # defaults in memory...
            self.assertTrue((Path(d) / "settings.unreadable.json").exists())  # ...but the bad file is kept


class ShareQueueTests(unittest.TestCase):
    def test_minimal_traffic(self):
        from app.party import FLUSH_EVERY, RESEND_AFTER, ShareQueue
        q = ShareQueue(jitter=0)
        s = lambda st="unknown", shard="A": {"k": "sight", "name": "Pirate_X", "status": st, "shard": shard}
        t = 1000.0
        self.assertTrue(q.add(s(), t))
        self.assertFalse(q.add(s(), t + 1))                 # same player, same status/server: dropped
        self.assertEqual(len(q.due(t + 1)), 1)              # first flush goes out
        self.assertFalse(q.add(s(), t + 60))                # still nothing new for the group
        self.assertEqual(q.due(t + 61), [])                 # nothing to send -> no message at all
        self.assertTrue(q.add(s("hostile"), t + 62))        # status changed: shared again
        self.assertEqual(len(q.due(t + 62)), 1)             # (last message was a minute ago -> goes now)
        self.assertTrue(q.add(s("hostile", "B"), t + 63))   # changed server 1 s later...
        self.assertEqual(q.due(t + 63), [])                 # ...waits: max one message per 5 s
        self.assertEqual(len(q.due(t + 62 + FLUSH_EVERY + 0.1)), 1)
        self.assertFalse(q.add(s("hostile", "B"), t + 200))
        self.assertTrue(q.add(s("hostile", "B"), t + 63 + RESEND_AFTER + 1))  # periodic refresh after 15 min
        q.add({"k": "incident", "kind": "death"}, t + 2000)
        q.add({"k": "incident", "kind": "downed"}, t + 2001)
        self.assertEqual(len(q.due(t + 2010)), 3)           # bundled into one batch

    def test_someone_else_shared_it_first(self):
        from app.party import ShareQueue
        q = ShareQueue(jitter=0)
        t = 5000.0
        q.add({"k": "sight", "name": "Stranger", "status": "unknown", "shard": "A"}, t)       # queued...
        q.note_remote({"k": "sight", "name": "Stranger", "status": "unknown", "shard": "A"}, t + 1)  # ...a friend sent it
        self.assertEqual(q.due(t + 10), [])                 # so we send nothing
        self.assertFalse(q.add({"k": "sight", "name": "Stranger", "status": "unknown", "shard": "A"}, t + 20))
        self.assertTrue(q.add({"k": "sight", "name": "Stranger", "status": "hostile", "shard": "A"}, t + 30))  # new info


class UpdaterTests(unittest.TestCase):
    """A local stand-in for GitHub's releases API (and its asset downloads) serves a signed release."""

    def setUp(self):
        import base64, hashlib, http.server, json as _json
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from app import update
        self.update = update
        self.tmp = tempfile.TemporaryDirectory()
        key = Ed25519PrivateKey.generate()
        self.pub = base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,
                                                                 serialization.PublicFormat.Raw)).decode()
        self.new_exe = b"NEW VERSION EXE BYTES " * 100
        self.manifest = {"app": "SCDataLink", "version": "99.0.0", "sha256": hashlib.sha256(self.new_exe).hexdigest(),
                         "size": len(self.new_exe), "notes": "test", "date": "2026-12-11"}
        self.doc = {"manifest": self.manifest, "sig": base64.b64encode(key.sign(update.canonical(self.manifest))).decode()}
        self.key = key
        self.serve_exe = self.new_exe
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
                if self.path == f"/repos/{update.PUBLIC_REPO}/releases/latest":
                    if outer.no_release:
                        self.send_response(404); self.end_headers(); return
                    body = _json.dumps({"assets": [
                        {"name": "manifest.json", "browser_download_url": outer.url + "/dl/manifest.json"},
                        {"name": outer.exe_name, "browser_download_url": outer.url + "/dl/exe"}]}).encode()
                elif self.path == "/dl/manifest.json":
                    body = _json.dumps(outer.doc).encode()
                elif self.path == "/dl/exe":
                    body = outer.serve_exe
                else:
                    self.send_response(404); self.end_headers(); return
                self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body)

        self.no_release, self.exe_name = False, "DataLink.exe"
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self._api = update.GITHUB_API
        update.GITHUB_API = self.url

    def tearDown(self):
        self.update.GITHUB_API = self._api
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def mk(self):
        return self.update.Updater(Path(self.tmp.name), threading.Event(), public_key=self.pub)

    def test_check_finds_signed_update(self):
        info = self.mk().check()
        self.assertEqual(info["available"]["version"], "99.0.0")
        self.assertEqual(info["status"], "v99.0.0 available")

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_required_update_installs_itself(self):
        import base64, sys as _sys
        m = {**self.manifest, "min_version": "99.0.0"}
        self.doc = {"manifest": m, "sig": base64.b64encode(self.key.sign(self.update.canonical(m))).decode()}
        called = threading.Event()
        old_frozen = getattr(_sys, "frozen", None)
        _sys.frozen = True
        try:
            u = self.update.Updater(Path(self.tmp.name), threading.Event(), public_key=self.pub,
                                    auto_install=called.set)
            info = u.check()
            self.assertTrue(info["required"])
            self.assertTrue(called.wait(2), "required update was not installed automatically")
        finally:
            if old_frozen is None:
                del _sys.frozen
            else:
                _sys.frozen = old_frozen
        # A normal (not required) release only offers itself
        self.doc["manifest"] = self.manifest
        self.doc["sig"] = base64.b64encode(self.key.sign(self.update.canonical(self.manifest))).decode()
        self.assertFalse(self.mk().check()["required"])

    def test_no_release_yet(self):
        self.no_release = True
        self.assertEqual(self.mk().check()["status"], "no public release yet")

    def test_release_under_the_earlier_name_is_accepted(self):
        import base64
        m = {**self.manifest, "app": "VerseLedger"}
        self.doc = {"manifest": m, "sig": base64.b64encode(self.key.sign(self.update.canonical(m))).decode()}
        self.exe_name = "VerseLedger.exe"
        self.assertEqual(self.mk().check()["status"], "v99.0.0 available")
        m = {**self.manifest, "app": "SomethingElse"}
        self.doc = {"manifest": m, "sig": base64.b64encode(self.key.sign(self.update.canonical(m))).decode()}
        self.assertIn("malformed", self.mk().check()["status"])

    def test_tampered_manifest_refused(self):
        self.doc["manifest"] = {**self.manifest, "sha256": "0" * 64}  # signature no longer matches
        info = self.mk().check()
        self.assertIsNone(info["available"])
        self.assertIn("signature INVALID", info["status"])

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_install_swaps_exe_and_rejects_bad_download(self):
        import sys as _sys
        exe = Path(self.tmp.name) / "DataLink.exe"
        exe.write_bytes(b"OLD EXE")
        old_exec, old_frozen = _sys.executable, getattr(_sys, "frozen", None)
        _sys.executable, _sys.frozen = str(exe), True
        try:
            # a download that doesn't match the signed sha256 is refused and the old exe stays
            self.serve_exe = b"EVIL" * 10
            u = self.mk()
            u.check()
            r = u.install(lambda p: None)
            self.assertFalse(r["ok"])
            self.assertEqual(exe.read_bytes(), b"OLD EXE")
            # the real one is installed, the old exe kept as .old.exe, restart callback called
            self.serve_exe = self.new_exe
            restarted = []
            u = self.mk()
            u.check()
            self.assertTrue(u.install(restarted.append)["ok"])
            self.assertEqual(exe.read_bytes(), self.new_exe)
            self.assertEqual(exe.with_suffix(".old.exe").read_bytes(), b"OLD EXE")
            self.assertEqual(restarted, [exe])
        finally:
            _sys.executable = old_exec
            if old_frozen is None:
                del _sys.frozen
            else:
                _sys.frozen = old_frozen

    def test_version_compare(self):
        pv = self.update.parse_version
        self.assertTrue(pv("0.10.0") > pv("0.9.1"))
        self.assertTrue(pv("1.0.0") > pv("0.99.9"))


VD = ("<{ts}> [Notice] <Vehicle Destroyed> Vehicle '{cls}_{vid}' [{vid}] class '{cls}' (owner player [{owner}], driver [0]) "
      "destroyed: reason [Combat] level [0] -> [2] flags [4066] killer '{killer}' [{kid}] authority [0] [Team_CGP4][Vehicle]")
LOGIN = "<2026-12-01T01:00:00.000Z> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1 - updatedAt 2 - geid 111 - accountId 1 - name Me_Pilot - state STATE_CURRENT [x]"


class FlyerTests(unittest.TestCase):
    def test_encounters_and_id_resolution(self):
        from app.players import EncounterBuilder, flyer_rows, merge_players
        eb, p = EncounterBuilder(), LineParser()
        lines = [
            LOGIN,
            VD.format(ts="2026-12-01T01:10:00.000Z", cls="ANVL_Arrow", vid="900000001", owner="111", killer="Rival_One", kid="222"),
            # you destroy a ship owned by id 222 -> resolved to Rival_One (learned above)
            VD.format(ts="2026-12-01T01:20:00.000Z", cls="AEGS_Gladius", vid="900000002", owner="222", killer="Me_Pilot", kid="111"),
            # you destroy an NPC ship (owner 0) -> not a player fight
            VD.format(ts="2026-12-01T01:25:00.000Z", cls="ORIG_300i_PU_AI_CRIM", vid="900000003", owner="0", killer="Me_Pilot", kid="111"),
            # you destroy a ship whose owner is only named later - when they destroy YOUR ship (a fight you were in)
            VD.format(ts="2026-12-01T01:30:00.000Z", cls="RSI_Aurora_Mk2", vid="900000004", owner="333", killer="Me_Pilot", kid="111"),
            # someone else's fight: ignored since 0.19.4, so it names nobody and counts for nothing
            VD.format(ts="2026-12-01T01:35:00.000Z", cls="ORIG_300i_PU_AI_CRIM", vid="900000006", owner="0", killer="Other_Name", kid="444"),
            VD.format(ts="2026-12-01T01:40:00.000Z", cls="MISC_Prospector", vid="900000007", owner="111", killer="Late_Name", kid="333"),
            VD.format(ts="2026-12-02T01:10:00.000Z", cls="ANVL_Arrow", vid="900000005", owner="111", killer="Rival_One", kid="222"),
        ]
        for l in lines:
            for ev in p.feed(l):
                eb.feed(ev, "use1b #350")
        res = eb.result()
        self.assertEqual((res["Rival_One"]["killed_me"], res["Rival_One"]["i_killed"]), (2, 1))
        self.assertEqual(res["Rival_One"]["my_ships_lost"], {"Anvil Arrow": 2})
        self.assertEqual((res["Late_Name"]["i_killed"], res["Late_Name"]["killed_me"]), (1, 1))
        self.assertNotIn("Other_Name", res)
        rows, totals = flyer_rows(merge_players([res]), {})
        self.assertEqual(rows[0]["name"], "Rival_One")
        self.assertEqual(rows[0]["kd"], 0.5)
        self.assertEqual(totals, {"killed_me": 3, "i_killed": 2, "fought": 2})


# Real lines from the user's logs (ids kept, other players' names replaced).
LOGIN_T = ("<{ts}> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1 - updatedAt 2 - geid 100000000001 "
         "- accountId 1 - name Me_Pilot - state STATE_CURRENT [Team_GameServices][LOGIN_T]")
SPAWN = ("<{ts}> [Notice] <CEntityComponentShipListProvider::SetVehicleSpawningInformations> SetVehicleSpawningInformations "
         "- VehicleEntityId: [978989663832], LandingArea: Me_Pilot's")
QT_SEL = ("<{ts}> [Notice] <Player Selected Quantum Target - Local> [ItemNavigation][CL][13412] | NOT AUTH | "
          "ESPR_Talon_978989663832[978989663832]|CSCItemNavigation::OnPlayerSelectedQuantumTarget|Player has selected point "
          "NavPoint_Dynamic_967271335399 as their destination, routing locally [Team_CGP4][QuantumTravel]")
RELEASE = ("<{ts}> [Notice] <Vehicle Control Flow> CVehicleMovementBase::ClearDriver: Local client node [100000000001] "
           "releasing control token for 'ESPR_Talon_978989663832' [978989663832] [Team_CGP4][Vehicle]")
DESTROYED = ("<{ts}> [Notice] <Vehicle Destroyed> Vehicle '{cls}_{vid}' [{vid}] class '{cls}' (owner player [{owner}], "
             "driver [0]) destroyed: reason [Combat] level [0] -> [2] flags [4066] killer '{killer}' [{kid}] authority [0] "
             "[Team_CGP4][Vehicle]")
ATTACH = ("<{ts}> [Notice] <AttachmentReceived> Player[Me_Pilot] Attachment[{item}_200000000219, {item}, 200000000219] "
          "Status[persistent] Port[{port}] Elapsed[25.726448] [Team_CoreGameplayFeatures][Inventory]")
BUY = ("<{ts}> [Notice] <CEntityComponentShopUIProvider::SendShopBuyRequest> Sending SShopBuyRequest - playerId[100000000001] "
       "shopId[7] shopName[SCShop_LiveFire] kioskId[1] client_price[{price}] itemClassGUID[abc] itemName[{item}] quantity[{q}] "
       "[Team_CoreGameplayFeatures][Shops]")
BUY_OK = ("<{ts}> [Notice] <CEntityComponentShopUIProvider::RmShopFlowResponse> Response - shopId[7] kioskId[1] "
          "result[Success] type[Buying] [Team_CoreGameplayFeatures][Shops]")


class ShipTests(unittest.TestCase):
    def build(self, *lines):
        from app.ships import ShipBuilder
        from app.players import EncounterBuilder
        p, sb, eb = LineParser(), ShipBuilder(), EncounterBuilder()
        for l in lines:
            for ev in p.feed(l):
                sb.feed(ev)
                eb.feed(ev)
        for ev in p.flush():
            sb.feed(ev)
            eb.feed(ev)
        return sb, eb

    def test_my_ship_time_qt_kills_and_losses(self):
        from app.ships import merge_ships
        sb, _ = self.build(
            LOGIN_T.format(ts="2026-12-11T21:49:40.000Z"),
            SPAWN.format(ts="2026-12-11T21:51:10.345Z"),
            QT_SEL.format(ts="2026-12-11T21:59:00.291Z"),
            DESTROYED.format(ts="2026-12-11T22:05:00.000Z", cls="DRAK_Cutlass_Black", vid="971000000001",
                             owner="204000000001", killer="Me_Pilot", kid="100000000001"),
            RELEASE.format(ts="2026-12-11T22:11:52.371Z"),
            DESTROYED.format(ts="2026-12-11T23:00:00.000Z", cls="ESPR_Talon", vid="978989663832",
                             owner="100000000001", killer="Rival_One", kid="204000000002"))
        rows = merge_ships([sb.result()])
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["ship"], "Esperia Talon")
        self.assertEqual((r["retrievals"], r["qt"], r["kills"], r["lost"], r["sessions"]), (1, 1, 1, 1, 1))
        self.assertEqual(r["victims"], {"Drake Cutlass Black": 1})
        self.assertAlmostEqual(r["hours"], 0.3, places=1)  # 21:51 retrieved -> 22:11 left the seat (+ the loss)
        self.assertIsNone(sb.current())  # last ship was destroyed: nothing to show

    def test_self_destructed_ship_is_not_a_player(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        store = SessionStore(root)
        state = AppState(Settings(root / "settings.json"), store, JsonFile(root / "contacts.json"),
                         ServerHistory(root / "server_history.json"))
        line = ("<2026-12-12T01:52:42.668Z> [Notice] <Vehicle Destroyed> Vehicle 'KRIG_S65_Stingray_979663252984' "
                "[979663252984] class 'KRIG_S65_Stingray' (owner player [204821400829], driver [0]) destroyed: reason "
                "[SelfDestruct] level [0] -> [2] flags [4066] killer 'KRIG_S65_Stingray_979663252984' [979663252984] "
                "authority [0] [Team_CGP4][Vehicle]")
        for ev in LineParser().feed(line):
            state.apply(ev)
        self.assertEqual(state.people_rows(), [])
        store.close()
        tmp.cleanup()

    def test_others_kills_and_cleanup_lines_name_nobody(self):
        """Real sequence from 2026-12-12: a party member's kill, then body clean-up lines that name its owner and a
        passer-by. Until 0.19.3 those named the owner (hostile) and the passer-by; since 0.19.4 (Terms of Service)
        clean-up lines are not read and someone else's fight makes no sightings - only the party member is listed."""
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        store = SessionStore(root)
        state = AppState(Settings(root / "settings.json"), store, JsonFile(root / "contacts.json"),
                         ServerHistory(root / "server_history.json"))
        lines = [
            NOTIF.format(ts="2026-12-12T02:00:00.000Z", text="New Member Joined\n   Wingman_Orrin has joined the party."),
            "<2026-12-12T02:51:47.648Z> [Notice] <Vehicle Destroyed> Vehicle 'ANVL_Hornet_F7A_Mk2_Exec_Military_980505442289' "
            "[980505442289] class 'ANVL_Hornet_F7A_Mk2_Exec_Military' (owner player [203240362114], driver [0]) destroyed: "
            "reason [SelfDestruct] level [0] -> [2] flags [2022] killer 'Wingman_Orrin' [204821709028] authority [0] [Team_CGP4][Vehicle]",
            "<2026-12-12T02:52:17.743Z> [Notice] <CEntity::OnOwnerRemoved - entity attachment> Force detaching ENTITY ATTACHMENT "
            "id = 979733368393 name = Target_Brask to unblock removal of parent id = 203240362114 name = Target_Brask "
            "[Team_EntitySystemTech][Entity][EntitySystem][Network]",
            # furniture / elevators / NPCs in the same kind of line are not players
            "<2026-12-12T02:52:18.000Z> [Notice] <CEntity::OnOwnerRemoved - entity attachment> Force detaching ENTITY ATTACHMENT "
            "id = 979733368394 name = PU_Human-Populace-Civilian-Male-Levski_002 to unblock removal of parent id = 955879061661 "
            "name = Bed_Single_Spawnpoint_Front-000 [Team_EntitySystemTech][Entity][EntitySystem][Network]",
            "<2026-12-12T02:52:30.738Z> [Notice] <CEntity::OnOwnerRemoved - unblock removal> Moving zone hosted child id = "
            "524844437443 name = Passerby_N85 to unblock removal of parent id = 979732808786 name = "
            "StreamingSOC_rstop_elev_util_cab_rund_one_way_001 into zone host id = 955862032402 name = rs_int_p2l4 [Team_x]",
        ]
        items = []
        p = LineParser()
        for l in lines:
            for ev in p.feed(l):
                items.extend(i for i in state.apply(ev) if i)
        people = {e["name"]: e for e in state.people_rows()}
        self.assertEqual(list(people), ["Wingman_Orrin"])
        self.assertFalse([i for i in items if i.get("kind") == "esp_alert"])
        store.close()
        tmp.cleanup()

    def test_kill_credited_to_ship_you_flew_last_not_an_old_qt_ship(self):
        """2026-12-12: QT in a friend's Polaris at 02:31 (never 'left'), then flew own Pitbull (left seat 03:24),
        kill at 03:34 -> belongs to the Pitbull, and the feed says 'You killed'."""
        sb, _ = self.build(
            LOGIN_T.format(ts="2026-12-12T00:34:00.000Z"),
            "<2026-12-12T02:31:23.141Z> [Notice] <Player Selected Quantum Target - Local> [ItemNavigation][CL][1] | NOT AUTH | "
            "RSI_Polaris_978000000001[978000000001]|CSCItemNavigation::OnPlayerSelectedQuantumTarget|x [Team_CGP4][QuantumTravel]",
            "<2026-12-12T03:24:21.533Z> [Notice] <Vehicle Control Flow> CVehicleMovementBase::ClearDriver: Local client node "
            "[100000000001] releasing control token for 'DRAK_Pitbull_979679847828' [979679847828] [Team_CGP4][Vehicle]",
            DESTROYED.format(ts="2026-12-12T03:34:46.156Z", cls="RSI_Skylark", vid="976932739940", owner="204772563158",
                             killer="Me_Pilot", kid="100000000001").replace("reason [Combat]", "reason [SelfDestruct]"))
        from app.ships import merge_ships
        rows = {r["ship"]: r for r in merge_ships([sb.result()])}
        self.assertEqual(rows["Drake Pitbull"]["kills"], 1)
        self.assertEqual(rows["RSI Polaris"]["kills"], 0)

    def test_boarding_own_ship_makes_it_current(self):
        sb, _ = self.build(
            LOGIN_T.format(ts="2026-12-12T00:34:00.000Z"),
            "<2026-12-12T01:22:08.852Z> [Notice] <Vehicle Control Flow> CVehicleMovementBase::ClearDriver: Local client node "
            "[100000000001] releasing control token for 'DRAK_Pitbull_979679273027' [979679273027] [Team_CGP4][Vehicle]",
            QT_SEL.format(ts="2026-12-12T02:00:00.000Z"),   # flew the Talon after that
            NOTIF.format(ts="2026-12-12T02:43:31.909Z", text="You have joined channel 'Drake Pitbull : Me_Pilot'."))
        self.assertEqual((sb.current()["ship"], sb.current()["confirmed"]), ("Drake Pitbull", True))

    def test_last_piloted_ship_when_no_newer_evidence(self):
        sb, _ = self.build(LOGIN_T.format(ts="2026-12-11T21:49:40.000Z"),
                           QT_SEL.format(ts="2026-12-11T21:59:00.291Z"))
        self.assertEqual((sb.current()["ship"], sb.current()["confirmed"]), ("Esperia Talon", True))
        sb2, _ = self.build(LOGIN_T.format(ts="2026-12-11T21:49:40.000Z"),
                            RELEASE.format(ts="2026-12-11T22:11:52.371Z"))
        self.assertEqual((sb2.current()["ship"], sb2.current()["confirmed"]), ("Esperia Talon", False))

    def test_ships_you_fought_resolved_to_names(self):
        _, eb = self.build(
            LOGIN_T.format(ts="2026-12-11T21:49:40.000Z"),
            DESTROYED.format(ts="2026-12-11T22:05:00.000Z", cls="ANVL_Hornet_F7CM_Mk2", vid="971678549809",
                             owner="204782726688", killer="Me_Pilot", kid="100000000001"),
            # the same ship disabled then destroyed counts once
            DESTROYED.format(ts="2026-12-11T22:05:01.000Z", cls="ANVL_Hornet_F7CM_Mk2", vid="971678549809",
                             owner="204782726688", killer="Me_Pilot", kid="100000000001"),
            # someone else's fight: ignored (0.19.4)
            DESTROYED.format(ts="2026-12-11T22:06:00.000Z", cls="RSI_Perseus", vid="972019275438",
                             owner="204782726699", killer="Someone", kid="204354540822"),
            # the Hornet's owner destroys YOUR ship later: that names the owner id
            DESTROYED.format(ts="2026-12-11T22:30:00.000Z", cls="MISC_Prospector", vid="972019275439",
                             owner="100000000001", killer="Hornet_Guy", kid="204782726688"))
        res = eb.result()
        self.assertEqual(res["Hornet_Guy"]["flies"], {"Anvil Hornet F7CM Mk2": 1})
        self.assertNotIn("Someone", res)

    def test_loadout_and_prices(self):
        from app.ships import Loadout, PriceBook, merge_prices
        p, lo, pb = LineParser(), Loadout(), PriceBook()
        lines = [ATTACH.format(ts="2026-12-11T21:49:47.848Z", item="body_01_noMagicPocket", port="Body_ItemPort"),
                 ATTACH.format(ts="2026-12-11T21:49:47.849Z", item="behr_rifle_ballistic_03", port="wep_stocked_2"),
                 ATTACH.format(ts="2026-12-11T21:49:47.850Z", item="rsi_odyssey_undersuit_01_01_01", port="Armor_Undersuit"),
                 ATTACH.format(ts="2026-12-11T21:49:47.851Z", item="Head_Teeth", port="Teeth_ItemPort"),  # body part: ignored
                 ATTACH.format(ts="2026-12-11T21:49:47.852Z", item="behr_rifle_ballistic_03_mag", port="magazine_attach_1"),
                 ATTACH.format(ts="2026-12-11T21:49:47.853Z", item="behr_rifle_ballistic_03_mag", port="magazine_attach_2"),
                 BUY.format(ts="2026-12-11T21:55:00.000Z", price="4575.000000", item="behr_rifle_ballistic_03", q=1),
                 BUY_OK.format(ts="2026-12-11T21:55:00.500Z"),
                 BUY.format(ts="2026-12-11T21:56:00.000Z", price="8790.000000", item="behr_rifle_ballistic_03_mag", q=10),
                 BUY_OK.format(ts="2026-12-11T21:56:00.500Z")]
        for n, l in enumerate(lines):
            for ev in p.feed(l.replace("200000000219", str(200000000219 + n))):      # every item has its own id
                lo.feed(ev, "Me_Pilot")
                pb.feed(ev)
        prices = merge_prices([pb.result()])
        self.assertEqual(prices, {"behr_rifle_ballistic_03": 4575.0, "behr_rifle_ballistic_03_mag": 879.0})
        v = lo.view(prices)
        self.assertEqual([g["group"] for g in v["groups"]], ["Weapons", "Armor", "Attachments & ammo"])
        self.assertEqual(v["count"], 4)
        self.assertEqual((v["value"], v["priced"]), (4575 + 2 * 879, 3))
        self.assertEqual(v["groups"][0]["items"][0]["name"], "Behring rifle ballistic 03")
        # A new spawn (it starts with your body) replaces the loadout
        for n, (item, port) in enumerate([("body_01_noMagicPocket", "Body_ItemPort"), ("klwe_pistol_energy_01", "wep_sidearm")]):
            for ev in p.feed(ATTACH.format(ts="2026-12-11T23:00:00.000Z", item=item, port=port).replace("200000000219", str(200000000300 + n))):
                lo.feed(ev, "Me_Pilot")
        self.assertEqual(lo.view(prices)["count"], 1)

    def test_snapshot_has_ships(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        store = SessionStore(root)
        state = AppState(Settings(root / "settings.json"), store, JsonFile(root / "contacts.json"),
                         ServerHistory(root / "server_history.json"))
        p = LineParser()
        for l in (LOGIN_T.format(ts="2026-12-11T21:49:40.000Z"), SPAWN.format(ts="2026-12-11T21:51:10.345Z"),
                  QT_SEL.format(ts="2026-12-11T21:59:00.291Z")):
            for ev in p.feed(l):
                state.apply(ev)
        snap = state.snapshot()
        self.assertEqual(snap["ships"]["current"]["ship"], "Esperia Talon")
        self.assertEqual(set(snap["ships"]), {"current"})     # the Ships tab is gone: only the status bar's ship
        store.close()
        tmp.cleanup()


class ClipTests(unittest.TestCase):
    """Clips through OBS's replay buffer (app/clips.py) - everything except the live OBS connection."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings_path = Path(self.tmp.name) / "settings.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_obs_auth_matches_the_protocol_docs(self):
        from app.clips import auth_string
        self.assertEqual(auth_string("supersecretpassword", "lM1GncleQOaCu9lT1yeUZhFYnqhsLLP1G5lAGo3ixaI=",
                                     "+IxH4CnCiqpX1rM9scsNynZzbOe4KhDeYcTNS3PDaeY="),
                         "1Ct943GAT+6YQUUX47Ia/ncufilbe6+oD6lY+5kaCu4=")

    def test_hotkeys_and_names(self):
        from datetime import datetime
        from app.clips import clip_name, parse_hotkey
        self.assertEqual(parse_hotkey("alt+f10"), (0x1, 0x79))
        self.assertEqual(parse_hotkey("Ctrl+Shift+S"), (0x6, ord("S")))
        self.assertEqual(parse_hotkey("f9"), (0, 0x78))
        self.assertIsNone(parse_hotkey("alt+"))
        self.assertIsNone(parse_hotkey("hyper+f10"))
        from app.clips import combo_down
        held = {0x12, 0x79}                                          # Alt + F10 held
        self.assertTrue(combo_down(0x1, 0x79, held.__contains__))
        self.assertFalse(combo_down(0x1 | 0x2, 0x79, held.__contains__))   # Ctrl not held
        self.assertFalse(combo_down(0x1, 0x78, held.__contains__))         # F9 isn't F10
        self.assertTrue(combo_down(0x8, 0x41, {0x5C, 0x41}.__contains__))  # right Win key counts too
        self.assertEqual(clip_name('Killed by Some<Pirate>?', datetime(2026, 12, 12, 13, 5, 41), ".mp4"),
                         "2026-12-12 13-05-41 Killed by SomePirate.mp4")

    def make(self, **settings):
        from app.clips import Clips
        vals = {"clips_on": True, "clip_on_death": True, "clip_on_kill": True, "clip_delay": 12, **settings}
        # the real Settings on a temp file: clips.py also writes clip_dir through it (update()), which a
        # get()-only fake would miss - the save path would then raise inside its own except and pass silently
        s = Settings(self.settings_path)
        s.update(vals)
        return Clips(s, threading.Event(), lambda: None)

    def test_auto_save_waits_and_one_fight_is_one_clip(self):
        from unittest import mock
        c = self.make()
        with mock.patch("app.clips.time.time", return_value=1000.0):
            c.auto("kill", "Destroyed Drake Cutlass Black")
        self.assertEqual(c._auto["due"], 1012.0)                 # 12 s after the kill
        with mock.patch("app.clips.time.time", return_value=1008.0):
            c.auto("ship_lost", "Anvil Hornet destroyed by SomePirate")
        self.assertEqual(c._auto["due"], 1020.0)                 # pushed back: same fight
        self.assertEqual(c._auto["reasons"], ["Destroyed Drake Cutlass Black", "Anvil Hornet destroyed by SomePirate"])
        with mock.patch("app.clips.time.time", return_value=1035.0):
            c.auto("death", "Killed by SomePirate")
        self.assertEqual(c._auto["due"], 1040.0)                 # never more than 40 s after the first event
        off = self.make(clip_on_kill=False)
        off.auto("kill", "Destroyed X")
        self.assertIsNone(off._auto)
        self.assertIsNone(self.make(clips_on=False).auto("death", "Died"))

    def test_on_foot_death_saves_at_once(self):
        """The game writes an on-foot death only at respawn: waiting would push the death out of the buffer."""
        from unittest import mock
        c = self.make()
        with mock.patch("app.clips.time.time", return_value=1000.0):
            c.auto("downed", "Downed")
        with mock.patch("app.clips.time.time", return_value=1004.0):
            c.auto("foot_death", "Died")
        self.assertEqual(c._auto["due"], 1004.0)
        self.assertEqual(c._auto["reasons"], ["Downed", "Died"])

    def test_obs_settings_survive_a_hand_edited_config(self):
        """A non-numeric server_port in OBS's config.json must not raise into the Clips tab / connect path."""
        from unittest import mock
        from app.clips import _read_obs_settings
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.json"
            p.write_text('{"server_enabled": true, "server_port": "not a number", "auth_required": false}',
                         encoding="utf-8")
            with mock.patch("app.clips.obs_config_path", return_value=p):
                s = _read_obs_settings()
        self.assertEqual((s["enabled"], s["port"]), (True, 4455))

    def test_saved_clip_is_renamed(self):
        c = self.make()
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "Replay 2026-12-12 13-05-41.mp4"
            f.write_bytes(b"video")
            c._pending_names.append("Killed by SomePirate")
            c._on_event("ReplayBufferSaved", {"savedReplayPath": str(f)})
            names = os.listdir(d)
            self.assertEqual(len(names), 1)
            self.assertTrue(names[0].endswith(" Killed by SomePirate.mp4"), names)
            self.assertEqual(c.recent[0]["reason"], "Killed by SomePirate")
            # the clips folder is remembered through the settings (Settings.update), for the browser while OBS is closed
            self.assertEqual(Path(c.settings.get("clip_dir")), Path(d))
            g = Path(d) / "Replay 2.mp4"                          # saved from OBS's own hotkey: left alone
            g.write_bytes(b"video")
            c._on_event("ReplayBufferSaved", {"savedReplayPath": str(g)})
            self.assertTrue(g.exists())


class ClipEventTests(StateTests):
    def test_deaths_losses_and_kills_ask_for_clips(self):
        asked = []
        self.state.clips = SimpleNamespace(auto=lambda kind, reason: asked.append((kind, reason)))
        self.feed(LOGIN_T.format(ts="2026-12-12T16:00:00.000Z"),
                  DESTROYED.format(ts="2026-12-12T16:10:00.000Z", cls="CRUS_Intrepid", vid="971678549809",
                                   owner="100000000001", killer="SomePirate", kid="204354540823"),
                  DESTROYED.format(ts="2026-12-12T16:11:00.000Z", cls="DRAK_Cutlass_Black", vid="971678549810",
                                   owner="204000000009", killer="Me_Pilot", kid="100000000001"))
        self.assertIn(("ship_lost", "Crusader Intrepid destroyed by SomePirate"), asked)
        self.assertIn(("kill", "Destroyed Drake Cutlass Black"), asked)
        asked.clear()
        self.feed(DESTROYED.format(ts="2026-12-12T16:12:00.000Z", cls="DRAK_Golem", vid="971678549811",
                                   owner="100000000001", killer="SomePirate", kid="204354540823"), replay=True)
        self.assertEqual(asked, [])                               # replaying old lines never saves clips


class WinePathTests(unittest.TestCase):
    def test_wine_prefix_as_custom_path(self):
        # Wine players paste their Wine prefix (LUG Helper / Lutris: ~/Games/star-citizen) or its drive_c.
        from app.game_paths import find_installs
        with tempfile.TemporaryDirectory() as d:
            live = Path(d, "star-citizen", "drive_c", "Program Files", "Roberts Space Industries", "StarCitizen", "LIVE")
            live.mkdir(parents=True)
            (live / "Game.log").write_text("x", encoding="utf-8")
            for given in (Path(d, "star-citizen"), Path(d, "star-citizen", "drive_c")):
                found = [i for i in find_installs([str(given)]) if os.path.normcase(i["path"]) == os.path.normcase(str(live))]
                # "LIVE", or "LIVE-CUSTOM1" when a LIVE install was already found on this PC - never ignored
                self.assertEqual(len(found), 1, given)
                self.assertTrue(found[0]["version"] in ("LIVE", "LIVE-CUSTOM1"), found[0]["version"])

    def test_lower_case_logbackups_folder(self):
        # The game writes "logbackups" (lower case, seen on 4.10 and 5.0 installs). Wine keeps that case, so both
        # spellings must be found.
        from app.game_paths import _install_entry
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "logbackups").mkdir()
            self.assertEqual(os.path.normcase(_install_entry("LIVE", Path(d))["backups"] or ""),
                             os.path.normcase(str(Path(d) / "logbackups")))

    def test_data_folder(self):
        from app import osinfo
        self.assertEqual(osinfo.data_root(), Path(os.environ.get("LOCALAPPDATA") or str(Path.home())))


class DataDirTests(unittest.TestCase):
    def test_moves_the_earlier_folder_and_never_starts_empty(self):
        import os
        from app import config
        with tempfile.TemporaryDirectory() as tmp:
            var = "LOCALAPPDATA"
            old_env, old_cached = os.environ.get(var), config._DATA_DIR
            try:
                os.environ[var] = tmp
                (Path(tmp) / "VerseLedger").mkdir()
                (Path(tmp) / "VerseLedger" / "settings.json").write_text('{"group_code": "DL-X"}')
                # a file still open inside (the old version still exiting): this run keeps the old folder
                held = open(Path(tmp) / "VerseLedger" / "app.log", "w")
                config._DATA_DIR = None
                d = config.data_dir()
                if os.name == "nt":                       # Windows refuses to move a folder with an open file
                    self.assertEqual(d.name, "VerseLedger")
                    self.assertTrue((d / "settings.json").exists())
                held.close()
                # next start: moved over, settings intact
                config._DATA_DIR = None
                d = config.data_dir()
                self.assertEqual(d.name, "SCDataLink")
                self.assertTrue((d / "settings.json").exists())
                self.assertFalse((Path(tmp) / "VerseLedger").exists())
                self.assertIs(config.data_dir(), d)        # decided once per run
            finally:
                config._DATA_DIR = old_cached
                if old_env is None:
                    os.environ.pop(var, None)
                else:
                    os.environ[var] = old_env


class GroupTests(unittest.TestCase):
    """Group codes, envelope v2 (what public relays can see), replays, presence - no network involved."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def net(self, me, code="VL-ABCD-EFGH-JKLM-NPQR-STUV", folder=None):
        from app.party import GroupNet
        d = self.root / (folder or me)
        d.mkdir(exist_ok=True)
        got, events = [], []
        n = GroupNet(code, me, d, threading.Event(), lambda s, i: got.append((s, i)),
                     lambda k, h, info: events.append((k, h)), "9.9.9", relay_url="http://127.0.0.1:1")
        n.got, n.events = got, events
        return n

    def test_codes(self):
        from app.party import new_code, normalize_code, valid_code
        c = new_code()
        self.assertTrue(valid_code(c))
        self.assertEqual(len(c), 3 + 5 * 4 + 4)
        self.assertNotEqual(c, new_code())
        self.assertEqual(normalize_code(" vl abcd-efgh jklm npqr stuv "), "VL-ABCD-EFGH-JKLM-NPQR-STUV")
        self.assertTrue(c.startswith("DL-"))                                     # DataLink codes
        self.assertEqual(normalize_code(" dl abcd-efgh jklm npqr stuv "), "DL-ABCD-EFGH-JKLM-NPQR-STUV")
        self.assertEqual(normalize_code("ABCDEFGHJKLMNPQRSTUV"), "DL-ABCD-EFGH-JKLM-NPQR-STUV")  # no prefix -> DL
        self.assertTrue(valid_code(normalize_code("VL-2345-6789-ABCD-EFGH")))   # 4-block codes of earlier versions
        self.assertNotEqual(normalize_code("VL-2345-6789-ABCD-EFGH"), normalize_code("DL-2345-6789-ABCD-EFGH"))
        self.assertFalse(valid_code(normalize_code("mygroup")))                 # weak codes are refused

    def test_invites(self):
        from app.party import make_invite, parse_invite
        code = "VL-ABCD-EFGH-JKLM-NPQR-STUV"
        self.assertEqual(parse_invite(code), (code, ""))                                   # public Nostr group
        self.assertEqual(parse_invite(" vl-abcd-efgh-jklm-npqr-stuv@wss://relay.example.com/ "),
                         (code, "wss://relay.example.com"))                                 # own relay
        self.assertEqual(parse_invite(code + "@203.0.113.7:8787"), (code, "ws://203.0.113.7:8787"))
        self.assertEqual(parse_invite(make_invite(code, "ws://10.0.0.2:8787")), (code, "ws://10.0.0.2:8787"))
        self.assertEqual(parse_invite(make_invite(code, "")), (code, ""))
        # two fields: code + relay address (empty = public relays); a separately typed address wins
        self.assertEqual(parse_invite("DL-2345-6789-ABCD-EFGH-JKLM", ""), ("DL-2345-6789-ABCD-EFGH-JKLM", ""))
        self.assertEqual(parse_invite("dl-2345-6789-abcd-efgh-jklm", " relay.example.com:8787 "),
                         ("DL-2345-6789-ABCD-EFGH-JKLM", "ws://relay.example.com:8787"))
        self.assertEqual(parse_invite(code + "@ws://old.example:1", "wss://new.example"), (code, "wss://new.example"))
        # a whole Discord message pasted into the code field
        msg = "yo join us tonight -> Join my DataLink group - code: DL-2345-6789-ABCD-EFGH-JKLM  relay address: wss://r.example.com"
        self.assertEqual(parse_invite(msg), ("DL-2345-6789-ABCD-EFGH-JKLM", "wss://r.example.com"))

    def test_join_with_two_fields_and_leave_clears_the_relay(self):
        from app.core import Companion
        from app.config import Settings
        c = Companion.__new__(Companion)                  # just the group logic: no server, no threads
        c.settings = Settings(self.root / "s.json")
        c.state = type("S", (), {"dirty": False})()
        r = c.group_action("join", "DL-2345-6789-ABCD-EFGH-JKLM", "203.0.113.7:8787")
        self.assertEqual((r["ok"], c.settings.get("group_code"), c.settings.get("relay_url")),
                         (True, "DL-2345-6789-ABCD-EFGH-JKLM", "ws://203.0.113.7:8787"))
        self.assertFalse(c.group_action("join", "DL-2345-6789-ABCD-EFGH-JKLM", "ws://YOUR-PUBLIC-ADDRESS:8787")["ok"])
        self.assertFalse(c.group_action("join", "not a code")["ok"])
        c.group_action("leave")
        self.assertEqual((c.settings.get("group_code"), c.settings.get("relay_url")), ("", ""))
        c.group_action("create")
        self.assertTrue(c.settings.get("group_code").startswith("DL-"))
        self.assertEqual(c.settings.get("relay_url"), "")

    def test_keys_depend_only_on_the_code(self):
        from app.party import GroupKeys
        a, b = GroupKeys("vl-abcd-efgh-jklm-npqr-stuv"), GroupKeys("VL-ABCD-EFGH-JKLM-NPQR-STUV")
        self.assertEqual((a.tag, a.key), (b.tag, b.key))
        self.assertNotEqual(a.tag, GroupKeys("VL-ABCD-EFGH-JKLM-NPQR-STUW").tag)
        self.assertNotIn("ABCD", a.tag.upper())

    def test_envelope_hides_who_is_talking_and_round_trips(self):
        a, b = self.net("Alice_Pilot"), self.net("Bob_Gunner")
        text = a._envelope({"k": "batch", "items": [{"k": "sight", "name": "Pirate_X", "status": "hostile"}]})
        for secret in ("Alice_Pilot", "alice_pilot", a.identity.pub, "Pirate_X"):
            self.assertNotIn(secret, text)                    # relays see only ciphertext
        b._on_text(text)
        self.assertEqual(b.got, [("Alice_Pilot", {"k": "sight", "name": "Pirate_X", "status": "hostile"})])
        b._on_text(text)                                     # the same message again (replay) is ignored
        self.assertEqual(len(b.got), 1)
        c = self.net("Carol", code="VL-ZZZZ-YYYY-XXXX-WWWW-VVVV")
        c._on_text(text)                                     # another group can't read it
        self.assertEqual(c.got, [])

    def test_old_and_forged_messages_are_dropped(self):
        import time as _t
        a, b = self.net("Alice_Pilot"), self.net("Bob_Gunner")
        b._on_text(a._envelope({"k": "sight", "name": "Old"}, now=int(_t.time()) - 3600))
        self.assertEqual(b.got, [])
        # someone in the group posting as Alice with a different key: refused once Alice's key is pinned
        b._on_text(a._envelope({"k": "sight", "name": "Real"}))
        impostor = self.net("Alice_Pilot", folder="impostor")
        b._on_text(impostor._envelope({"k": "sight", "name": "Fake"}))
        self.assertEqual([i["name"] for _, i in b.got], ["Real"])
        self.assertIn(("key_changed", "Alice_Pilot"), b.events)

    def test_garbage_envelopes_are_dropped_quietly(self):
        """Crafted or corrupted v2 envelopes must not raise into the relay thread (that would tear the
        connection down), and must not stop later real messages either."""
        a, b = self.net("Alice_Pilot"), self.net("Bob_Gunner")
        for junk in ('{"v": 2, "n": "!!!not base64!!!", "c": "x"}',
                     '{"v": 2, "n": 123, "c": "x"}',                 # non-string fields
                     '{"v": 2}',                                     # missing fields
                     '{"v": 2, "n": "YWJj", "c": "YWJj"}',           # right shape, wrong key: won't decrypt
                     "not json at all",
                     '{"v": 1, "n": "YWJj", "c": "YWJj"}'):          # an old app's envelope
            b._on_text(junk)
        self.assertEqual(b.got, [])
        b._on_text(a._envelope({"k": "sight", "name": "Pirate_X", "status": "hostile"}))
        self.assertEqual(len(b.got), 1)                              # the connection still works

    def test_hello_marks_member_online(self):
        a, b = self.net("Alice_Pilot"), self.net("Bob_Gunner")
        b._last_hello = __import__("time").time()             # don't schedule the real reply timer in a test
        b._on_text(a._envelope({"k": "hello", "app": "9.9.9"}))
        st = b.status()
        self.assertEqual([(m["handle"], m["online"], m["app"]) for m in st["members"]], [("Alice_Pilot", True, "9.9.9")])
        self.assertIn(("member_online", "Alice_Pilot"), b.events)

    def test_nostr_transport_dedupes_and_filters(self):
        import time as _t
        from app import nostr
        got = []
        t = nostr.NostrTransport(["wss://example.invalid"], "a" * 32, got.append, threading.Event())
        sk = bytes(range(1, 33))
        ev = nostr.make_event(sk, nostr.pubkey(sk).hex(), "hello", "a" * 32)
        self.assertTrue(nostr.schnorr_verify(bytes.fromhex(ev["id"]), bytes.fromhex(ev["pubkey"]), bytes.fromhex(ev["sig"])))
        t.incoming(ev)
        t.incoming(ev)                                       # same event from a second relay
        t.incoming(nostr.make_event(sk, nostr.pubkey(sk).hex(), "other tag", "b" * 32))
        t.incoming(nostr.make_event(sk, nostr.pubkey(sk).hex(), "stale", "a" * 32, created_at=int(_t.time()) - 3600))
        self.assertEqual(got, ["hello"])

    def test_bip340_official_vector(self):
        from app import nostr
        sk = (3).to_bytes(32, "big")
        self.assertEqual(nostr.pubkey(sk).hex().upper(), "F9308A019258C31049344F85F89D5229B531C845836F99B08601F113BCE036F9")
        self.assertEqual(nostr.schnorr_sign(bytes(32), sk, bytes(32)).hex().upper(),
                         "E907831F80848D1069A5371B402410364BDF1C5F8307B0084C55F1CE2DCA821525F66A4A85EA8B71E482A74F382D2CE5EBEEE8FDB2172F477DF4900D310536C0")


class EconomyTests(unittest.TestCase):
    KIOSK = ("<2026-05-30T06:27:36.099Z> [Notice] <CEntityComponentShoppingProvider::SendStandardItemBuyRequest> Sending "
             "SShopBuyRequest - playerId[204698785456] shopId[349002979939] shopName[SCShop_Cargo_Office] kioskId[0] "
             "client_price[450.000000] itemClassGUID[03b3db91-0063-4da2-99f7-16b20ede4209] itemName[grin_multitool_01_tractorbeam] "
             "quantity[1] currencyType[UEC] [Team_CoreGameplayFeatures][Shops][UI]")
    # real kiosk / dealership confirmation: no shop id, no type
    OK = ("<2026-05-30T06:27:36.500Z> [Notice] <CEntityComponentShoppingProvider::RmShopFlowResponse> Shop Flow Response - "
          "playerId[100000000001] result[Success] [Team_CoreGameplayFeatures][Shops][UI]")
    TERMINAL_OK = ("<2026-12-12T00:51:43.600Z> [Notice] <CEntityComponentShopUIProvider::RmShopFlowResponse> Response - "
                   "shopId[972398560679] kioskId[972398560684] result[Success] type[Buying] [Team_CoreGameplayFeatures][Shops]")

    def test_kiosk_purchases_are_parsed_and_confirmed(self):
        (req,) = parse(self.KIOSK)
        self.assertEqual((req["type"], req["kind"], req["item"], req["price"], req["quantity"], req["shop"]),
                         ("shop_request", "buy", "grin_multitool_01_tractorbeam", 450.0, 1, "Cargo Office"))
        (resp,) = parse(self.OK)
        self.assertEqual((resp["type"], resp["result"], resp["shop_id"]), ("shop_response", "Success", None))
        (resp2,) = parse(self.TERMINAL_OK)
        self.assertEqual((resp2["shop_id"], resp2["result"], resp2["kind"]), ("972398560679", "Success", "Buying"))
        # the session view counts it too (it used to wait forever for a shop id)
        root = Path(tempfile.mkdtemp())
        store = SessionStore(root)
        st = AppState(Settings(root / "s.json"), store, JsonFile(root / "c.json"), ServerHistory(root / "h.json"))
        p = LineParser()
        for l in (self.KIOSK, self.OK):
            for ev in p.feed(l):
                st.apply(ev)
        self.assertEqual(st.snapshot()["economy"]["spent"], 450.0)
        store.close()

    def test_categories_from_real_item_names(self):
        from app.economy import category
        expect = {"DRAK_Clipper": "Ships", "RSI_Ursa_Medivac": "Ships", "volt_lmg_energy_01_mag": "Ammo & grenades",
                  "behr_gren_frag_01": "Ammo & grenades", "BEHR_LaserCannon_S4": "Ship weapons & missiles",
                  "MISL_S01_EM_BEHR_Pioneer": "Ship weapons & missiles", "POWR_ACOM_S01_LumaCore_SCItem": "Ship components",
                  "RADR_GRNP_S01_V80111": "Ship components", "nvtc_optics_rdot_x1_s1": "Personal weapons & attachments",
                  "behr_rifle_ballistic_03": "Personal weapons & attachments", "rrs_specialist_heavy_core_01_01_12": "Armor & clothing",
                  "crlf_consumable_healing_01": "Medical", "grin_tractor_01": "Tools (mining, salvage, tractor)",
                  "Drink_bottle_cruz_01_lux_a": "Food & drink", "Carryable_TBO_InventoryContainer_4SCU": "Cargo & base building"}
        self.assertEqual({k: category(k) for k in expect}, expect)

    def test_builder_and_range_summary(self):
        from app.economy import EconomyBuilder, summarize
        from app.parsers.common import ts_epoch
        b = EconomyBuilder()
        mag = ("<{ts}> [Notice] <CEntityComponentShopUIProvider::SendShopBuyRequest> Sending SShopBuyRequest - playerId[1] "
               "shopId[7] shopName[SCShop_LiveFire] kioskId[1] client_price[{p}] itemClassGUID[x] itemName[{i}] quantity[{q}] [x]")
        ok = "<{ts}> [Notice] <CEntityComponentShopUIProvider::RmShopFlowResponse> Response - shopId[7] kioskId[1] result[{r}] type[Buying] [x]"
        lines = [mag.format(ts="2026-12-01T18:00:00.000Z", p=4700, i="volt_lmg_energy_01_mag", q=5), ok.format(ts="2026-12-01T18:00:01.000Z", r="Success"),
                 mag.format(ts="2026-12-02T18:00:00.000Z", p=4700, i="volt_lmg_energy_01_mag", q=5), ok.format(ts="2026-12-02T18:00:01.000Z", r="Success"),
                 mag.format(ts="2026-12-02T19:00:00.000Z", p=99999, i="DRAK_Clipper", q=1), ok.format(ts="2026-12-02T19:00:01.000Z", r="Failed"),
                 self.KIOSK, self.OK]
        p = LineParser()
        for l in lines:
            for ev in p.feed(l):
                b.feed(ev)
        events = b.result()
        self.assertEqual(len(events), 3)                       # the failed Clipper purchase isn't counted
        everything = summarize([events, events], 0, float("inf"))   # the same log twice (live + backup): no doubles
        self.assertEqual((everything["spent"], everything["purchases_count"]), (9850, 3))
        mags = next(i for i in everything["repeat_items"] if i["item"] == "volt_lmg_energy_01_mag")
        self.assertEqual((mags["times"], mags["qty"], mags["spent"]), (2, 10, 9400))
        self.assertEqual(everything["categories"][0]["category"], "Ammo & grenades")
        one_day = summarize([events], ts_epoch("2026-12-02T00:00:00.000Z"), ts_epoch("2026-12-03T00:00:00.000Z"))
        self.assertEqual(one_day["spent"], 4700)

    def test_dedupe_copies_but_keeps_distinct_purchases(self):
        """The dedupe key used to `or`-chain price/amount (a 0 price fell through to nothing) and ignored the
        quantity: two genuine purchases of one item in the same second merged into one, undercounting the spend."""
        from app.economy import summarize
        ts = "2026-05-30T06:27:36.099Z"
        buy = {"k": "buy", "ts": ts, "item": "volt_lmg_energy_01_mag", "qty": 1, "price": 4700.0, "shop": "Live Fire"}
        copy = dict(buy)                                   # the same line read again (live + a backup): collapses
        other = {**buy, "qty": 5, "price": 23500.0}        # a genuinely different purchase, same second: kept
        r = summarize([[buy, copy, other]], 0, float("inf"))
        self.assertEqual((r["purchases_count"], r["spent_shops"]), (2, 28200))
        it = next(i for i in r["top_items"] if i["item"] == "volt_lmg_energy_01_mag")
        self.assertEqual((it["qty"], it["spent"]), (6, 28200))


class BrowserTests(unittest.TestCase):
    def test_exe_from_registry_command(self):
        from app.browsers import _exe_from_command, installed
        # real "shell\open\command" values (Windows' StartMenuInternet list)
        self.assertEqual(_exe_from_command(r'"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"'),
                         r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe")
        self.assertEqual(_exe_from_command(r'"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --single-argument %1'),
                         r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
        self.assertEqual(_exe_from_command(r"C:\Firefox\firefox.exe -osint -url %1"), r"C:\Firefox\firefox.exe")
        self.assertIsNone(_exe_from_command(""))
        for b in installed():                      # whatever this PC has: names and existing exe paths
            self.assertTrue(b["name"] and os.path.isfile(b["path"]))
            if os.name == "nt":
                self.assertTrue(b["path"].lower().endswith(".exe"))


class LogScopeTests(unittest.TestCase):
    """Settings -> "Use old logs": all / newest N / this patch / this build. Nothing is deleted."""

    def test_scopes(self):
        import os
        from app.servers import ServerHistory, patch_of
        self.assertEqual((patch_of("sc-alpha-4.10.0"), patch_of("sc-alpha-5.0.0"), patch_of(None)), ("4.10", "5.0", None))
        with tempfile.TemporaryDirectory() as d:
            backups = Path(d) / "LogBackups"
            backups.mkdir()
            logs = [("Game Build(13000000) 01 Nov 26 (10 00 00).log", "sc-alpha-4.9.0", 1),
                    ("Game Build(13220821) 10 Dec 26 (10 00 00).log", "sc-alpha-4.10.0", 2),
                    ("Game Build(13220821) 11 Dec 26 (10 00 00).log", "sc-alpha-4.10.0", 3),
                    ("Game Build(13210000) 05 Dec 26 (10 00 00).log", "sc-alpha-4.10.0", 4)]
            for name, branch, n in logs:
                f = backups / name
                lines = [f"<2026-12-0{n}T10:00:00.000Z> Branch: {branch}",
                         JOIN.format(ts=f"2026-12-0{n}T10:01:00.000Z", shard=f"pub_use1b_13220821_{n:03d}")]
                f.write_text("\n".join(lines) + "\n", encoding="utf-8")
                os.utime(f, (1_700_000_000 + n * 1000, 1_700_000_000 + n * 1000))   # file n=4 is the newest
            sh = ServerHistory(Path(d) / "server_history.json")
            sh.scan_backups(str(backups), threading.Event())
            sh.current_build = {"build": "13220821", "branch": "sc-alpha-4.10.0"}
            used = lambda: sorted(f["visits"][0]["shard"][-3:] for f in sh.used_files())
            self.assertEqual(used(), ["001", "002", "003", "004"])
            sh.scope = "patch"                                  # 4.10 only
            self.assertEqual(used(), ["002", "003", "004"])
            sh.scope = "build"                                  # build 13220821 only
            self.assertEqual(used(), ["002", "003"])
            sh.scope = "5"
            self.assertEqual(len(used()), 4)
            key = sh.files_key()
            sh.scope = "2"                                      # newest by file time, not by name or date in it
            self.assertEqual(used(), ["003", "004"])
            self.assertNotEqual(sh.files_key(), key)            # merged views are rebuilt on a change
            sh.scope = "all"
            self.assertEqual(sh.scope_info(), {"scope": "all", "used": 4, "total": 4, "build": "13220821", "patch": "4.10"})


class ShipCostTests(unittest.TestCase):
    """Economy tab "Your ships": losses from the log + claim costs from the balance, per ship."""

    def test_losses_and_claims_per_ship(self):
        from app.economy import EconomyBuilder, summarize
        mb, p = EconomyBuilder(), LineParser()
        lines = [LOGIN_T.format(ts="2026-12-12T16:00:00.000Z"),
                 DESTROYED.format(ts="2026-12-12T16:10:00.000Z", cls="CRUS_Intrepid", vid="971678549809",
                                  owner="100000000001", killer="PU_Pilots_Criminal_971678549999", kid="0"),
                 DESTROYED.format(ts="2026-12-12T16:20:00.000Z", cls="DRAK_Golem", vid="971678549810",
                                  owner="100000000001", killer="SomePirate", kid="204354540823"),
                 DESTROYED.format(ts="2026-12-12T16:21:00.000Z", cls="DRAK_Golem", vid="971678549811",
                                  owner="204000000009", killer="SomePirate", kid="204354540823")]   # not yours
        for l in lines:
            for ev in p.feed(l):
                mb.feed(ev)
        wallet = {"readings": [{"ts": "2026-12-12T16:30:00.000Z", "value": 1234567},
                               {"ts": "2026-12-12T16:50:00.000Z", "value": 1229720}],
                  "sightings": [{"ts": "2026-12-12T16:40:00.000Z", "kind": "claim_screen",
                                 "vehicle": "Crusader Intrepid", "fee": 4800}]}
        out = summarize([mb.result()], 0, float("inf"), wallet=wallet)
        rows = {r["ship"]: r for r in out["ships"]}
        self.assertEqual(set(rows), {"Crusader Intrepid", "Drake Golem"})
        i = rows["Crusader Intrepid"]
        self.assertEqual((i["lost"], i["claims"], i["claim_cost"], i["by"]), (1, 1, 4847, ["NPCs"]))
        g = rows["Drake Golem"]
        self.assertEqual((g["lost"], g["claims"], g["claim_cost"], g["by"]), (1, 0, 0, ["SomePirate"]))
        self.assertEqual(out["ships"][0]["ship"], "Crusader Intrepid")        # most expensive first


class WalletTests(unittest.TestCase):
    """Balance / claim fee / landing prices read off the screen (app/wallet.py) and the costs worked out from them.
    The OCR texts are what Windows OCR really returned for 4K screenshots of each screen."""

    def test_asop_open_line(self):
        (ev,) = parse("<2026-12-12T16:48:22.935Z> [Notice] <OnRequestFetchVehicles> Fetching player vehicle list [Team_GameServices][ASOP][Entitlement][Insurance]")
        self.assertEqual((ev["type"], ev["ts"]), ("asop_open", "2026-12-12T16:48:22.935Z"))
        self.assertEqual(parse("<2026-12-12T16:48:23.001Z> [Notice] <OnRequestFetchVehicles> Querying location inventory for player [100000000001] at location [1105811199] [Team_GameServices][ASOP][Entitlement][Insurance]"), [])

    def test_parse_balance(self):
        from app.wallet import parse_balance
        self.assertEqual(parse_balance("Ä 1,234,567\nSOMEPLAYER"), 1234567)
        self.assertEqual(parse_balance("Ä 1.229.720"), 1229720)
        self.assertEqual(parse_balance("Ä 400"), 400)
        self.assertIsNone(parse_balance("SOMEPLAYER\nv.2.4.95"))
        self.assertIsNone(parse_balance("— 1 A1 IGU"))

    def test_parse_fee_and_price(self):
        from app.wallet import parse_fee, parse_price
        self.assertEqual(parse_fee("REPLACEMENT FEE: n\n4.8K"), 4800)
        self.assertEqual(parse_fee(". Ä 4.BH"), 4800)
        self.assertEqual(parse_fee("4-BH"), 4800)
        self.assertEqual(parse_fee("REPLACEMENT FEE: ¤ 12,500"), 12500)
        self.assertIsNone(parse_fee("REPLACEMENT FEE:\nAVAILABLE"))
        self.assertEqual((parse_price("AUTO O"), parse_price("AUTO 400"), parse_price("MANUAL")), (0, 400, None))

    def test_find_bar(self):
        from app.wallet import find_bar
        nav = [(t, 900 + 190 * i, 160, 120, 20) for i, t in enumerate(
            ["HOME", "HEALTH", "COMMS", "CONTRACTS", "MAPS", "JOURNAL", "ASSETS", "REP", "WALLET", "LANDING", "VEHICLES"])]
        bar = find_bar([("Ä 1,234,567", 600, 110, 200, 36), ("SOMEPLAYER", 610, 150, 180, 20)] + nav)
        self.assertEqual(bar["balance_text"], "Ä 1,234,567")
        self.assertEqual(bar["handle"][0], "SOMEPLAYER")
        self.assertIsNone(find_bar([("PIT MENU L", 100, 100, 200, 20)]))
        bar = find_bar([("SOMEPLAYER", 610, 150, 180, 20)] + nav)    # balance missed: re-read above the handle
        self.assertIsNone(bar["balance_text"])
        self.assertEqual(bar["handle"][1:3], (610, 150))

    def costs(self, readings, sightings, buys=()):
        from app.economy import wallet_costs
        return wallet_costs(readings, sightings, list(buys), [], [])

    def test_claim_session(self):
        # The real session: balance 1,234,567 on the mobiGlas, Intrepid claimed (terminal showed 4.8K), then the
        # Landing page opened and showed 1,229,720. Nothing bought in between -> the claim cost exactly 4,847.
        r = self.costs(
            [{"ts": "2026-12-12T16:47:30.000Z", "value": 1234567, "opened": "2026-12-12T16:46:50.000Z", "first": True},
             {"ts": "2026-12-12T16:52:25.000Z", "value": 1229720, "opened": "2026-12-12T16:52:22.000Z", "first": True}],
            [{"ts": "2026-12-12T16:48:54.000Z", "last": "2026-12-12T16:49:10.000Z", "kind": "claim_screen",
              "vehicle": "Crusader Intrepid", "fee": 4800, "free_option": True},
             {"ts": "2026-12-12T16:49:48.000Z", "last": "2026-12-12T16:49:50.000Z", "kind": "claim_done",
              "vehicle": "Crusader Intrepid"},
             {"ts": "2026-12-12T16:52:23.000Z", "last": "2026-12-12T16:52:30.000Z", "kind": "landing",
              "location": "Orison", "prices": {"restock": 400}}])
        self.assertEqual(r["totals"], {"claim": 4847})
        self.assertIn("Crusader Intrepid", r["items"][0]["note"])
        self.assertEqual(r["balance"]["value"], 1229720)

    def test_landing_while_open_other_and_income(self):
        buy = {"ts": "2026-12-12T18:00:00.000Z", "price": 10000, "item": "x", "qty": 1}
        r = self.costs(
            [{"ts": "2026-12-12T17:00:00.000Z", "value": 1000000, "opened": "2026-12-12T16:59:58.000Z", "first": True},
             {"ts": "2026-12-12T17:00:10.000Z", "value": 999600, "opened": "2026-12-12T16:59:58.000Z", "first": False},
             {"ts": "2026-12-12T18:30:00.000Z", "value": 989600},     # only the logged 10,000 purchase
             {"ts": "2026-12-12T19:00:00.000Z", "value": 984600},     # 5,000 gone, nothing on screen: a fine?
             {"ts": "2026-12-12T20:00:00.000Z", "value": 1034600}],   # 50,000 more: mission rewards
            [{"ts": "2026-12-12T17:00:03.000Z", "last": "2026-12-12T17:00:09.000Z", "kind": "landing",
              "location": "Orison", "prices": {"restock": 400}}],
            buys=[buy])
        self.assertEqual(r["totals"], {"landing": 400, "other": 5000, "income": 50000})

    def test_claim_fee_bounds_the_claim(self):
        r = self.costs([{"ts": "2026-12-12T10:00:00.000Z", "value": 100000},
                        {"ts": "2026-12-12T11:00:00.000Z", "value": 80000}],
                       [{"ts": "2026-12-12T10:30:00.000Z", "kind": "claim_screen", "vehicle": "Drake Cutlass Black",
                         "fee": 4800}])
        self.assertEqual(r["totals"], {"claim": 4800, "other": 15200})

    def test_summary_and_ledger(self):
        from app.economy import summarize
        from app.wallet import WalletLedger
        with tempfile.TemporaryDirectory() as d:
            led = WalletLedger(Path(d) / "wallet.json")
            self.assertTrue(led.add_balance(1234567, "2026-12-12T16:47:30.000Z", "2026-12-12T16:46:50.000Z", True))
            self.assertFalse(led.add_balance(1234567, "2026-12-12T16:47:45.000Z"))   # same value, soon after
            self.assertTrue(led.add_sighting({"kind": "claim_screen", "vehicle": "Crusader Intrepid", "fee": None},
                                             "2026-12-12T16:48:54.000Z"))
            self.assertTrue(led.add_sighting({"kind": "claim_screen", "vehicle": "Crusader Intrepid", "fee": 4800},
                                             "2026-12-12T16:48:56.000Z"))           # same screen, fee read now
            self.assertFalse(led.add_sighting({"kind": "claim_screen", "vehicle": "Crusader Intrepid", "fee": 4800},
                                              "2026-12-12T16:48:58.000Z"))
            self.assertEqual(len(led.sightings), 1)
            led.add_balance(1229720, "2026-12-12T16:52:25.000Z", "2026-12-12T16:52:22.000Z", True)
            again = WalletLedger(Path(d) / "wallet.json")                           # saved to disk
            self.assertEqual([r["value"] for r in again.readings], [1234567, 1229720])
            out = summarize([[]], 0, float("inf"), wallet=again.between(0, float("inf")))
        self.assertEqual((out["spent"], out["spent_unlogged"], out["net"]), (4847, 4847, -4847))
        cat = out["categories"][0]
        self.assertEqual((cat["category"], cat["spent"], cat["from_balance"]), ("Insurance claims", 4847, True))
        self.assertEqual(out["wallet"]["balance"]["value"], 1229720)


if __name__ == "__main__":
    unittest.main()
