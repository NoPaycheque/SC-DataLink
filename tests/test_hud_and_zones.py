"""HUD reading (hudreader.py) and the 0.18.3 log sources. The OCR lines are what Windows OCR returned for a real 4K
screenshot (names replaced, misreads kept): the crosshair label, the target panel and Global chat."""
import tempfile
import unittest
from pathlib import Path

from app.config import JsonFile, Settings
from app.hudreader import bright_only, name_key, parse_chat, parse_panel, parse_target
from app.parsers import LineParser
from app.servers import ServerHistory
from app.session_store import SessionStore
from app.state import AppState

TARGET_OCR = ["m/s", "SOMEPILOT99", "8.8km", "100'", ".13"]
PANEL_OCR = ["204.0", "o.", "AEGIS IDRIS-P", "FACTION, UNKNOWN;", "VELOCITY OWS (8.84KM)"]
CHAT_OCR = ["[GLOBAL] crashname: If TSG", "[GLOBAL] Talker_Two:", "its all about size of rock. Sl will break 15 - 20",
            "Sl up to 30", "(GLOBAL] Third-One: ah 0k i understand ty", "IGLOBAI-I Talker_Two: —",
            "S2 can take you up higher .. without the need for", "[GLOBAL] Pilotl 122: how do i unclog my ships loo"]


class ParseTests(unittest.TestCase):
    def test_target_and_panel(self):
        self.assertEqual(parse_target(TARGET_OCR), ("SOMEPILOT99", "8.8 km"))
        self.assertIsNone(parse_target(["m/s", "8.8km"]))                 # no name above the distance
        self.assertIsNone(parse_target(["NO POWER", "8.8km"]))             # two words: not a handle
        self.assertEqual(parse_panel(PANEL_OCR), ("Aegis Idris-P", "Unknown"))

    def test_chat(self):
        self.assertEqual(parse_chat(CHAT_OCR), ["crashname", "Talker_Two", "Third-One", "Talker_Two", "Pilotl122"])

    def test_same_player_across_misreads(self):
        from app.hudreader import same_player
        self.assertTrue(same_player("Wingrider", "Wingrkder"))
        self.assertTrue(same_player("Starhopper", "Starhoppcr"))
        self.assertFalse(same_player("Pilot_One", "Pilot_Two"))
        self.assertFalse(same_player("Max", "Mox"))          # too short to guess

    def test_name_key_folds_ocr_confusions(self):
        self.assertEqual(name_key("Pilotl 122"), name_key("Pilot1122"))
        self.assertEqual(name_key("SOMEPILOTgg"), name_key("SomePilot99"))
        self.assertNotEqual(name_key("Alpha"), name_key("Bravo"))

    def test_bright_only(self):
        px = bytes([250, 250, 250, 255, 40, 200, 60, 255])     # a white pixel, a dim green one
        self.assertEqual(bright_only(px, 2, 1), bytes([255, 255, 255, 255, 0, 0, 0, 255]))
        blue = bytes([255, 200, 60, 255])                       # BGRA: a blue HUD label (travel point / friendly)
        self.assertEqual(bright_only(blue, 1, 1), bytes([255, 255, 255, 255]))
        self.assertEqual(bright_only(blue, 1, 1, red=True), bytes([0, 0, 0, 255]))     # gone in red-only mode
        red_px = bytes([40, 40, 240, 255])                     # a red (hostile) label stays
        self.assertEqual(bright_only(red_px, 1, 1, red=True), bytes([255, 255, 255, 255]))


LOGIN = ("<2026-06-04T01:00:00.000Z> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1 - updatedAt 2 "
         "- geid 100000000001 - accountId 1 - name Me_Pilot - state STATE_CURRENT [Team_GameServices][LOGIN_T]")
JOIN = ('<2026-06-04T01:00:10.000Z> [Notice] <Join PU> address[34.181.214.30] port[64365] shard[pub_use1b_13165946_350] '
        'locationId[562954248454145] [Team_GameServices][GIM][Matchmaking]')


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

    def feed(self, *lines):
        for l in lines:
            for ev in self.parser.feed(l):
                self.state.apply(ev)
        for ev in self.parser.flush():
            self.state.apply(ev)

    def test_new_log_sources(self):
        self.feed(LOGIN, JOIN,
                  "<2026-11-18T01:41:34.871Z> CPhysicalProxy::OnPhysicsPostStep is trying to set position in the grid "
                  "(null) that's different from the grid of the current Zone (rs_entry_cru-leo1) the Entity is in: "
                  "Passer_By\t(manual grid transitions disabled)",
                  "<2026-11-18T01:41:35.871Z> CPhysicalProxy::OnPhysicsPostStep is trying to set position in the grid "
                  "(OOC_Stanton_2_Crusader) that's different from the grid of the current Zone (Spaceport_transit) the "
                  "Entity is in: StreamingSOC_orison_shuttle\t(manual grid transitions disabled)",
                  "<2026-12-12T03:26:07.352Z> [Notice] <SetSalvageRepairAmmoCount_NoTarget> Weapon "
                  "[grin_salvage_repair_01_976527562131][976527562131] with user [Beam_User][204733472200] received "
                  "command to add [-51] ammo",
                  "<2026-06-06T15:38:19.590Z> [Error] <Trying to QT when not in Idle> Error: Quantum Drive State on this "
                  "machine is not idle but the client that requested the QT is. Location: CSCItemQuantumDrive::PrepForQT, "
                  "User: Crew_Mate, Client: Me_Pilot, Current State: 10")
        esp = {e["name"]: e for e in self.state.snapshot()["esp"]}
        self.assertEqual(sorted(esp), ["Beam_User", "Crew_Mate", "Passer_By"])
        self.assertIn("CRU-L1", esp["Passer_By"]["events"][-1]["detail"])
        self.assertIn("salvage", esp["Beam_User"]["events"][-1]["detail"])

    def test_target_and_chat(self):
        self.feed(LOGIN, JOIN)
        self.state.contacts.data["SomePilot99"] = {"status": "hostile"}
        self.state.screen_target("SOMEPILOTgg", "8.8 km", "Aegis Idris-P", "Unknown")   # read as the screen shows it
        items = self.state.take_pending_items()
        esp = {e["name"]: e for e in self.state.snapshot()["esp"]}
        self.assertIn("SomePilot99", esp)                                   # matched to the known spelling
        self.assertIn("you targeted them in Aegis Idris-P, 8.8 km away", esp["SomePilot99"]["events"][-1]["detail"])
        self.state.screen_chat(["crashname", "Pilotl122", "SomePilot99"])
        self.state.screen_chat(["Pilot1122", "crashname"])                 # same people read again
        items = self.state.take_pending_items()
        self.assertEqual([i["title"] for i in items if i.get("alert")],
                         ["HOSTILE on your server: SomePilot99 (talked in Global chat)"])
        self.state.screen_chat(["SomePilot99"])
        self.assertEqual(self.state.take_pending_items(), [])               # one alert per server
        self.state.screen_chat(["crashnane"])                               # a misread of someone already heard
        self.state.screen_chat(["crashname"])
        self.assertEqual(sorted(c["name"] for c in self.state.chat_players[self.state.shard].values()),
                         ["Pilotl122", "SomePilot99", "crashname"])
        p = self.state.players_here()
        self.assertEqual((p["chat"], p["seen"], p["total"]), (3, 1, 3))     # the target also talked: counted once
        view = self.state.snapshot()["chat"]
        self.assertEqual({r["name"] for r in view["players"]}, {"crashname", "Pilotl122", "SomePilot99"})
        row = next(r for r in view["players"] if r["name"] == "SomePilot99")
        self.assertEqual((row["status"], row["nearby"]), ("hostile", True))
        self.assertEqual(view["here"]["total"], 3)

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


if __name__ == "__main__":
    unittest.main()
