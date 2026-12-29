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
        self.assertEqual(self.state.people_rows(), [])
        self.assertEqual([o for o in self.state.take_outbox() if o.get("k") in ("sight", "ship")], [])
        self.assertNotIn("ships_near", self.state.snapshot())
        self.assertNotIn("chat", self.state.snapshot())

    def test_visible_sightings_are_kept_but_not_shared(self):
        # a party member joining is on your HUD: a sighting, but not sent to the group
        self.feed(LOGIN, JOIN,
                  '<2026-06-04T01:27:24.334Z> [Notice] <SHUDEvent_OnNotification> Added notification "New Member Joined',
                  '<2026-06-04T01:27:24.334Z> Party_Mate has joined the party.: " [15] to queue. New queue size: 1, '
                  'MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]')
        self.assertEqual([e["name"] for e in self.state.people_rows()], ["Party_Mate"])
        self.assertEqual([o for o in self.state.take_outbox() if o.get("k") == "sight"], [])

    def test_detection_from_older_members_is_ignored(self):
        self.feed(LOGIN, JOIN)
        now = datetime.now(timezone.utc).isoformat()
        self.state.apply_remote("Wingman_A", {"k": "sight", "name": "Someone_Else", "ts": now, "shard": "x"})
        self.state.apply_remote("Wingman_A", {"k": "ship", "id": "900000000010", "ship": "Esperia Prowler", "ts": now})
        self.state.apply_remote("Wingman_A", {"k": "incident", "kind": "death", "how": "Died", "ts": now,
                                              "server": "use1b #350", "nearby": ["Someone_Else"]})
        self.assertEqual(self.state.people_rows(), [])
        items = self.state.take_pending_items()
        self.assertEqual([i["title"] for i in items], ["Wingman_A: Died on use1b #350"])   # what happened, nothing more

    def test_other_peoples_fights_leave_no_trace(self):
        vd = ("<2026-06-04T01:{m}:00.000Z> [Notice] <Vehicle Destroyed> Vehicle '{cls}_{vid}' [{vid}] class '{cls}' "
              "(owner player [{owner}], driver [0]) destroyed: reason [Combat] level [0] -> [2] flags [4066] "
              "killer '{killer}' [{kid}] authority [0] [Team_CGP4][Vehicle]")
        dead = ("<2026-06-04T01:{m}:05.000Z> [Notice] <[ActorState] Dead> [ACTOR STATE][CSCActorControlStateDead::"
                "PrePhysicsUpdate] Actor '{who}' [{wid}] ejected from zone '{cls}_{vid}' [{vid}] to zone "
                "'OOC_Stanton_3_ArcCorp' [309009953142] due to previous zone being in a destroyed vehicle with detached "
                "interior.")
        items = self.feed(LOGIN, JOIN,
                          vd.format(m="05", cls="AEGS_Gladius", vid="900000000001", owner="204000000001",
                                    killer="Some_Pirate", kid="204000000002"),
                          dead.format(m="05", who="Other_Pilot", wid="204000000001", cls="AEGS_Gladius", vid="900000000001"))
        snap = self.state.snapshot()
        self.assertEqual((snap["combat"]["kills"], snap["combat"]["scoreboard"], self.state.people_rows()), ([], [], []))
        self.assertFalse([i for i in items if "Gladius" in i.get("title", "") or "Other_Pilot" in i.get("title", "")])
        # ...but when YOU were aboard a friend's ship, your own death still says what destroyed it
        self.feed(vd.format(m="10", cls="DRAK_Cutlass_Black", vid="900000000002", owner="204000000003",
                            killer="Some_Pirate", kid="204000000002"),
                  dead.format(m="10", who="Me_Pilot", wid="100000000001", cls="DRAK_Cutlass_Black", vid="900000000002"))
        deaths = self.state.snapshot()["combat"]["deaths"]
        self.assertIn("Some_Pirate", deaths[0]["how"])
        self.assertEqual(self.state.snapshot()["combat"]["kills"], [])   # the friend's ship itself isn't listed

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

    def test_a_bad_saved_anchor_falls_back(self):
        """A hand-edited exec_anchor must not raise into the dashboard / control-window render loop."""
        is_open, left = exechangar.status(datetime.now(timezone.utc), user_anchor="not a date")
        self.assertIn(is_open, (True, False))
        self.assertGreaterEqual(left, 0)
        self.assertEqual(exechangar.config("not a date")["anchor"], exechangar.ANCHOR)
        self.assertFalse(exechangar.config("not a date")["synced_by_you"])
        self.assertEqual(exechangar.config(None)["anchor"], exechangar.ANCHOR)
        self.assertFalse(exechangar.config(None)["synced_by_you"])


class GameTelemetryTerms(unittest.TestCase):
    """CIG's Star Citizen Developer Terms for the telemetry service (app/sctelemetry/LICENSE): telemetry stays on the
    player's PC (never pooled with other players), and no game action unless the player deliberately presses one."""
    APP = Path(__file__).resolve().parent.parent / "app"

    def test_group_code_never_touches_telemetry(self):
        # What the group gets is built in these files; none of them may see the telemetry.
        # AppState only holds the dashboard's display hook (telemetry_info -> its snapshot, which stays local).
        for name in ("party.py", "nostr.py", "state.py", "intel.py", "mining.py", "servers.py", "players.py"):
            lines = (self.APP / name).read_text(encoding="utf-8").lower().splitlines()
            bad = [l.strip() for l in lines if "telemetry" in l and "telemetry_info" not in l]
            self.assertEqual(bad, [], name)

    def test_planet_maps_stay_here_and_are_opt_in(self):
        self.assertIn('"planet_track": False', (self.APP / "config.py").read_text(encoding="utf-8"))
        core = (self.APP / "core.py").read_text(encoding="utf-8")
        self.assertIn("self.mining_ledger, self.mining_place, self._mark_dirty", core)      # shared records: your pick or the log
        shared = core.split("def mining_place(")[1].split("def ")[0]
        self.assertNotIn("_live_view", shared)
        for name in ("party.py", "state.py", "intel.py", "mining.py"):
            self.assertNotIn("planets", (self.APP / name).read_text(encoding="utf-8"), name)
        page = (self.APP / "static" / "planets.js").read_text(encoding="utf-8")
        self.assertNotIn("clipboard.read", page)

    def test_game_actions_only_from_a_click(self):
        # "Send only documented commands that the player deliberately initiates... A display may update
        # automatically in response to telemetry. That update must never trigger a gameplay action."
        # 1. Only game_actions.py talks to TriggerGameAction (CIG's generated schema defines it).
        for p in self.APP.rglob("*.py"):
            if "sctelemetry" in p.parts or p.name == "game_actions.py":
                continue
            self.assertFalse("TriggerGameAction" in p.read_text(encoding="utf-8"), f"{p.name} uses TriggerGameAction")
        # 2. GameActions.press() is reached only from Companion.game_action, which only the dashboard's POST calls, and
        #    from push-to-talk (voice.py): one press of the talk key, one phrase, one action.
        callers = sorted(p.name for p in self.APP.rglob("*.py") if ".press(" in p.read_text(encoding="utf-8"))
        self.assertEqual(callers, ["core.py", "voice.py"])
        voice = (self.APP / "voice.py").read_text(encoding="utf-8")
        self.assertEqual(voice.count("self.press("), 1)
        once = voice.split("def _once(")[1]
        self.assertNotRegex(once.split("self.notify(self.last)")[0], r"(?m)^\s*(for|while)\b")       # never a list or a loop
        features = (self.APP / "features.py").read_text(encoding="utf-8")
        self.assertEqual(features.count("self.actions.press"), 1)
        self.assertEqual(features.count("self.voice.on_press"), 1)
        self.assertIn("Hotkey(want, self.voice.on_press)", features)                                 # the key, nothing else
        self.assertIn('"voice_control": False', (self.APP / "config.py").read_text(encoding="utf-8"))
        core = (self.APP / "core.py").read_text(encoding="utf-8")
        self.assertEqual(core.count("self.actions.press("), 1)
        self.assertEqual(core.count("def game_action(self, name: str)"), 1)
        self.assertEqual(core.count(".game_action("), 0)                      # core never calls it itself
        server = (self.APP / "server.py").read_text(encoding="utf-8")
        self.assertEqual(server.count("app.game_action("), 1)
        self.assertIn('if path == "/api/game_action":', server)
        self.assertIn("def do_POST", server.split("app.game_action(")[0])      # inside the POST handler
        # 3. One click = one action: no hold, no repeat, no list of actions to send.
        ga = (self.APP / "game_actions.py").read_text(encoding="utf-8")
        self.assertNotIn("hold_ms=", ga)
        self.assertEqual(ga.count('self._call("TriggerGameAction"'), 1)
        press = ga.split("def press(")[1]
        self.assertNotRegex(press, r"(?m)^\s*(for|while)\b|\bfor \w+ in\b|Timer\(|sleep\(|Thread\(")
        # 4. The dashboard sends an action from exactly one place: a click handler, one per click.
        js = (self.APP / "static" / "app.js").read_text(encoding="utf-8")
        self.assertEqual(js.count('"/api/game_action"'), 1)
        before = js.split('"/api/game_action"')[0]
        self.assertIn('addEventListener("click"', before[before.rfind("addEventListener("):])
        self.assertNotIn("setInterval", js.split('"/api/game_action"')[0][-1500:])

    def test_dashboard_api_refuses_other_sites(self):
        # Any web page can send requests to 127.0.0.1; with game actions behind the API, only the dashboard may.
        from app.server import request_allowed
        ok = {"Host": "127.0.0.1:3970", "Content-Type": "application/json", "Origin": "http://127.0.0.1:3970"}
        self.assertTrue(request_allowed("POST", ok))
        self.assertTrue(request_allowed("POST", {**ok, "Host": "localhost:3970", "Origin": "http://localhost:3970"}))
        self.assertTrue(request_allowed("GET", {"Host": "127.0.0.1:3970"}))
        self.assertFalse(request_allowed("POST", {**ok, "Origin": "https://example.com"}))        # another site
        self.assertFalse(request_allowed("POST", {**ok, "Content-Type": "text/plain"}))          # no-preflight trick
        self.assertFalse(request_allowed("POST", {**ok, "Host": "rebind.example.com:3970"}))     # DNS rebinding
        self.assertFalse(request_allowed("GET", {"Host": "rebind.example.com:3970"}))
        self.assertFalse(request_allowed("GET", {}))

    def test_only_localhost(self):
        for name in ("telemetry.py", "game_actions.py"):
            src = (self.APP / name).read_text(encoding="utf-8")
            self.assertIn('f"127.0.0.1:', src)
            self.assertNotIn("0.0.0.0", src)

    def test_phone_only_on_a_private_address(self):
        # CIG: telemetry stays on the player's devices. The game's docs allow other devices on a trusted network
        # (Local Services Access = External); SC DataLink's phone access is the player's own paired phone, on a
        # private address only, and gets the Ship tab only (tests/test_phone.py checks the routes).
        from unittest import mock
        from app import phone
        self.assertNotIn("\"0.0.0.0\"", (self.APP / "phone.py").read_text(encoding="utf-8"))   # never every address
        self.assertIn('ThreadingHTTPServer(("127.0.0.1", p)', (self.APP / "server.py").read_text(encoding="utf-8"))
        for ip, want in (("8.8.8.8", None), ("203.0.113.7", None), ("192.168.1.20", "192.168.1.20")):
            sock = mock.MagicMock()
            sock.__enter__.return_value.getsockname.return_value = (ip, 5000)
            with mock.patch.object(phone.socket, "socket", return_value=sock):
                self.assertEqual(phone.lan_address(), want, ip)
        from app.config import DEFAULT_SETTINGS
        self.assertFalse(DEFAULT_SETTINGS["phone_access"])          # off by default
        for k in phone.PHONE_SETTINGS:
            self.assertNotIn("group", k)
        self.assertFalse(any(p.startswith(("/api/group", "/api/settings", "/api/update")) for p in phone.PHONE_POST))


class IndependenceNoticeTests(unittest.TestCase):
    """CIG's Developer Terms: community releases must say they're independent of RSI / CIG. The owner wants it on
    the README, every docs page and every GitHub release."""
    ROOT = Path(__file__).resolve().parent.parent

    def test_readme_and_every_doc_say_unofficial(self):
        readme = (self.ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Unofficial third-party app", readme)
        self.assertIn("One click = one action", readme)
        for doc in (self.ROOT / "docs").glob("*.md"):
            with self.subTest(doc=doc.name):
                self.assertIn("Unofficial third-party app", doc.read_text(encoding="utf-8-sig"))

    def test_cigs_licence_and_notice_ship_with_their_files(self):
        sdk = self.ROOT / "app" / "sctelemetry"
        self.assertTrue((sdk / "LICENSE").read_text(encoding="utf-8").startswith("Star Citizen Developer Terms and Licence"))
        self.assertIn("This product includes software developed by Cloud Imperium Games.", (sdk / "NOTICE").read_text(encoding="utf-8"))
        self.assertIn("('app/sctelemetry', 'app/sctelemetry')", (self.ROOT / "SCDataLink.spec").read_text(encoding="utf-8"))
        from app.server import LICENSE_FILES
        for name, parts in LICENSE_FILES.items():
            self.assertTrue(self.ROOT.joinpath(*parts).is_file(), name)
        self.assertIn("Star-Citizen-Developer-Terms-and-Licence.txt", (self.ROOT / "tools" / "release.py").read_text(encoding="utf-8"))

    def test_trademark_line_and_opt_in(self):
        line = ("This project is unofficial and independent. It is neither endorsed nor supported by Roberts Space "
                "Industries or Cloud Imperium Games.")
        readme = " ".join((self.ROOT / "README.md").read_text(encoding="utf-8").split())
        self.assertIn(line, readme.replace("**", ""))
        from app.config import DEFAULT_SETTINGS
        self.assertFalse(DEFAULT_SETTINGS["tm_record"])          # CIG: process only what the player chose
        self.assertTrue((self.ROOT / "SECURITY.md").is_file())

    def test_release_notes_carry_the_notice(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("release", self.ROOT / "tools" / "release.py")
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        self.assertIn("It is neither endorsed nor supported by Roberts Space Industries or Cloud Imperium Games.",
                      release.RELEASE_FOOTER)
        self.assertIn("not made by or affiliated", release.RELEASE_FOOTER)


if __name__ == "__main__":
    unittest.main()
