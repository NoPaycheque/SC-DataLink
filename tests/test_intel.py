"""Group intel (app/intel.py + AppState): records from real 4.x <Vehicle Destroyed> lines (what a member would say out
loud: "X destroyed my ship", "I destroyed X's ship"), the threat board, and the ore finder (MiningData.find_ore).
The 30-day hostile dossier was removed in 0.19.4 (Terms of Service)."""
import tempfile
import time
import unittest
from pathlib import Path

from app.config import JsonFile, Settings
from app.intel import IntelLedger, clean_record, pretty_dest
from app.mining import MiningData
from app.parsers import LineParser
from app.servers import ServerHistory
from app.session_store import SessionStore
from app.state import AppState

LOGIN = ("<{ts}> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1 - updatedAt 2 - geid 100000000001 "
         "- accountId 1 - name Me_Pilot - state STATE_CURRENT [Team_GameServices][LOGIN_T]")
JOIN = ('<{ts}> [Notice] <Join PU> address[34.181.214.30] port[64365] shard[pub_use1b_13165946_350] '
        'locationId[562954248454145] [Team_GameServices][GIM][Matchmaking]')
QT = ("<{ts}> [Notice] <Player Selected Quantum Target - Local> CSCItemNavigation::OnPlayerSelectedQuantumTarget | NOT AUTH | "
      "ESPR_Talon_978989663832[978989663832]|CSCItemNavigation::OnPlayerSelectedQuantumTarget|Player has selected point "
      "LOC_RR_S2_L1 as their destination, routing locally [Team_CGP4][QuantumTravel]")
DESTROYED = ("<{ts}> [Notice] <Vehicle Destroyed> Vehicle '{cls}_{vid}' [{vid}] class '{cls}' (owner player [{owner}], "
             "driver [0]) destroyed: reason [Combat] level [0] -> [2] flags [4066] killer '{killer}' [{kid}] authority [0] "
             "[Team_CGP4][Vehicle]")
TRAM = "<{ts}> [Notice] <Player entered carriage> [TRANSPORT] Player {name}[{id}] entered this carriage, which is NOT authoritative"
SHARD = "pub_use1b_13165946_350"


def iso(offset=0.0):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + offset)) + ".000Z"


class IntelStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = SessionStore(root)
        self.state = AppState(Settings(root / "settings.json"), self.store, JsonFile(root / "contacts.json"),
                              ServerHistory(root / "server_history.json"))
        self.intel = IntelLedger(root / "intel.json")
        self.state.intel = self.intel
        self.state.intel_remote = lambda peer, p: (lambda r: r if r and self.intel.add(r) else None)(clean_record(p, peer))
        self.state.place_now = lambda: "CRU-L1"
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
        return [i for i in items if i]

    def test_own_losses_and_kills_become_shared_records(self):
        self.feed(LOGIN.format(ts=iso(-600)), JOIN.format(ts=iso(-590)))
        self.state.take_outbox()
        self.feed(DESTROYED.format(ts=iso(-300), cls="MISC_Prospector", vid="971678549809", owner="100000000001",
                                   killer="SomePirate", kid="204354540823"))
        out = [o for o in self.state.take_outbox() if o["k"] == "intel"]
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["e"], out[0]["foe"], out[0]["ship"], out[0]["place"], out[0]["shard"]),
                         ("lost", "SomePirate", "MISC Prospector", "CRU-L1", SHARD))
        self.assertNotIn("by", out[0])                     # the sender is known from the signed message
        # my kill: the owner is only an id until a line the game writes names that id (here: an earlier fight of theirs)
        self.feed(DESTROYED.format(ts=iso(-250), cls="MISC_Prospector", vid="971678549811", owner="100000000001",
                                   killer="Cutlass_Owner", kid="204000000009"))
        self.state.take_outbox()
        self.feed(DESTROYED.format(ts=iso(-200), cls="DRAK_Cutlass_Black", vid="971678549810", owner="204000000009",
                                   killer="Me_Pilot", kid="100000000001"))
        kill = [o for o in self.state.take_outbox() if o["k"] == "intel"]
        self.assertEqual([(k["e"], k["foe"], k["ship"]) for k in kill], [("kill", "Cutlass_Owner", "Drake Cutlass Black")])
        # reading the same log again (app restart) adds nothing and shares nothing
        n = len(self.intel.records)
        self.parser = LineParser()
        self.feed(DESTROYED.format(ts=out[0]["ts"], cls="MISC_Prospector", vid="971678549809", owner="100000000001",
                                   killer="SomePirate", kid="204354540823"), replay=True)
        self.assertEqual(len(self.intel.records), n)
        self.assertTrue(self.intel.is_foe("SomePirate"))

    def test_remote_threat_alerts_and_marks_the_foe_hostile(self):
        self.feed(LOGIN.format(ts=iso(-600)), JOIN.format(ts=iso(-590)))
        rec = {"k": "intel", "id": "Wingman_A-lost-x-Pirate_X", "e": "lost", "ts": iso(-60), "foe": "Pirate_X",
               "what": "destroyed", "ship": "Drake Golem", "place": "CRU-L1", "server": "use1b #350", "shard": SHARD}
        self.state.apply_remote("Wingman_A", rec)
        items = self.state.take_pending_items()
        threat = [i for i in items if i["kind"] == "party_threat"]
        self.assertEqual(len(threat), 1)
        self.assertIn("THREAT: Pirate_X destroyed Wingman_A's Drake Golem at CRU-L1 on use1b #350 (YOUR server)",
                      threat[0]["title"])
        self.assertTrue(threat[0]["alert"])
        people = {e["name"]: e for e in self.state.people_rows()}
        self.assertEqual(people["Pirate_X"]["status"], "hostile")
        # the same record again (re-send, another relay): nothing new
        self.state.apply_remote("Wingman_A", rec)
        self.assertEqual(self.state.take_pending_items(), [])
        snap = self.state.snapshot()["intel"]
        self.assertEqual([t["foe"] for t in snap["threats"]], ["Pirate_X"])
        self.assertNotIn("dossier", snap)
        # an old record (a re-send from hours ago) is kept quietly - no alert
        self.state.apply_remote("Wingman_A", {**rec, "id": "old-1", "ts": iso(-6 * 3600), "foe": "Old_Foe"})
        self.assertFalse(any(i["kind"] == "party_threat" for i in self.state.take_pending_items()))

    def test_friendly_killers_are_not_recorded(self):
        self.state.contacts.data["Buddy"] = {"status": "friendly"}
        self.feed(LOGIN.format(ts=iso(-600)))
        self.feed(DESTROYED.format(ts=iso(-50), cls="MISC_Prospector", vid="9716785", owner="100000000001",
                                   killer="Buddy", kid="204354540823"))
        self.assertFalse(any(r["foe"] == "Buddy" for r in self.intel.records))


class IntelLedgerTests(unittest.TestCase):
    def test_saved_pruned_and_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "intel.json"
            led = IntelLedger(p)
            self.assertTrue(led.add({"id": "x", "by": "A", "e": "lost", "ts": iso(-10), "foe": "F", "what": "destroyed"}))
            self.assertFalse(led.add({"id": "old", "by": "A", "e": "lost", "ts": iso(-2 * 86400), "foe": "F"}))   # kept a day
            led.flush()
            self.assertEqual(len(IntelLedger(p).records), 1)
        self.assertIsNone(clean_record({"id": "1", "e": "lost", "ts": iso(), "foe": "two words"}, "A"))
        self.assertIsNone(clean_record({"id": "1", "e": "boom", "ts": iso(), "foe": "F"}, "A"))
        self.assertIsNone(clean_record({"id": "1", "e": "lost", "ts": "not a time", "foe": "F"}, "A"))
        r = clean_record({"id": "1", "e": "kill", "ts": iso(), "foe": "F", "what": "<script>", "ship": "x" * 500}, "A")
        self.assertEqual((r["what"], len(r["ship"]), r["by"]), ("destroyed", 60, "A"))

    def test_place_names(self):
        self.assertEqual(pretty_dest("OOC_Stanton_2c_Yela"), "Yela")
        self.assertEqual(pretty_dest("rs_ext_cru-leo1"), "CRU-L1 station")
        self.assertEqual(pretty_dest("LOC_rs_ext_stan-pyro_jp1"), "Stanton-Pyro jump point")
        self.assertEqual(pretty_dest("GrimHEX_OC"), "GrimHEX")
        self.assertIsNone(pretty_dest("PartyMemberMarker_926248682265"))


class OreFinderTests(unittest.TestCase):
    def test_find_ore(self):
        d = MiningData(Path(tempfile.gettempdir()) / "no-such-mining-cache.json")
        rows = d.find_ore("Titanium (Ore)")
        self.assertTrue(rows)
        self.assertEqual(rows, sorted(rows, key=lambda r: -r["main"]))
        self.assertTrue(all(r["group"] != "Salvage" for r in rows))
        self.assertIn("Titanium (Ore)", d.ores())
        fps = d.find_ore("Hadanite", "FPS Mining")
        self.assertTrue(fps and all(r["group"] == "FPS Mining" for r in fps))
        self.assertEqual(d.find_ore("Hadanite", "Ship Mining"), [])
        self.assertTrue(all(loc.get("system") in ("Stanton", "Pyro", "Nyx") for s, loc in d.locations.items()
                            if loc.get("type") != "Star"))
        by = d.ores_by_group()
        self.assertIn("Hadanite", by["FPS Mining"])
        self.assertNotIn("Titanium (Ore)", by["FPS Mining"])
        self.assertIn("Titanium (Ore)", by["Ship Mining"])
        # caves are one place per system: which outposts have one isn't reliable
        self.assertEqual({r["slug"] for r in fps if r["type"] == "Cave"}, {"caves-stanton", "caves-pyro"})
        # mineables with no spawn table in the game data (event caves) are still listed, with a note
        self.assertIn("Carinite", by["FPS Mining"])
        self.assertIn("Carinite", by["Vehicle Mining"])
        self.assertNotIn("Carinite", by["Ship Mining"])
        notes = d.find_ore("Carinite", "FPS Mining")
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0]["note"] and "Daymar" in notes[0]["name"])
        self.assertEqual(d.find_ore("Carinite", "Ship Mining"), [])
        self.assertIn("Align & Mine", d.find_ore("Jaclium (Ore)")[0]["name"])

    def test_the_odds_are_odds(self):
        """4.10.3's file had Yela's belt in Terminus and a cave's rocks up to eight times: "Aphorite 458%"."""
        d = MiningData(Path(tempfile.gettempdir()) / "no-such-mining-cache.json")
        for slug, loc in d.locations.items():
            for g in loc["groups"]:
                if "Mining" in g["group"] and slug != "nyx-i":            # Nyx I: a share per kind of ground
                    self.assertAlmostEqual(sum(x["p"] for x in g["deposits"]), 100, delta=0.5, msg=slug)
                    self.assertEqual(len({x["cls"] for x in g["deposits"]}), len(g["deposits"]), slug)
        ground: dict = {}
        for g in d.locations["nyx-i"]["groups"]:
            for x in g["deposits"]:
                ground[g["group"], x["ground"]] = ground.get((g["group"], x["ground"]), 0) + x["p"]
        for k, v in ground.items():
            self.assertAlmostEqual(v, 100, delta=0.5, msg=str(k))
        names = {x["name"] for g in d.locations["terminus"]["groups"] if g["group"] == "Ship Mining" for x in g["deposits"]}
        self.assertEqual(names, {"Raw Ice", "Agricium (Ore)", "Copper (Ore)", "Titanium (Ore)", "Riccite (Ore)", "Stileron (Ore)", "Gold (Ore)"})
        self.assertIn("yela-belt", d.locations)
        self.assertEqual(next(r["q"] for r in d.find_ore("Savrilium (Ore)") if r["slug"] == "nyx-i"), 1000)

    def test_several_ores_at_once(self):
        d = MiningData(Path(tempfile.gettempdir()) / "no-such-mining-cache.json")
        r = d.find_ores(["Gold (Ore)", "Riccite (Ore)", "Stileron (Ore)"])
        top = r["rows"][0]
        self.assertEqual((top["slug"], top["here"], top["by"]), ("terminus", 3, [{"kind": "Ship Mining", "on": None, "n": 3, "p": 30.0}]))
        self.assertEqual([x["here"] for x in r["rows"]], sorted((x["here"] for x in r["rows"]), reverse=True))
        # ship rocks and hand-mined gems are both there, so both count; their odds stay apart
        r = d.find_ores(["Dolivine", "Hadanite", "Copper (Ore)"])
        pyro = next(x for x in r["rows"] if x["slug"] == "pyro-i")
        self.assertEqual((pyro["here"], r["rows"][0]["slug"]), (3, "pyro-i"))
        self.assertEqual([(x["kind"], x["n"], x["p"]) for x in pyro["by"]], [("FPS Mining", 2, 41.4), ("Ship Mining", 1, 32.6)])
        # Nyx I: gold is in the mountains, copper in the desert, so the two don't add up
        nyx = next(x for x in d.find_ores(["Gold (Ore)", "Copper (Ore)"])["rows"] if x["slug"] == "nyx-i")
        self.assertEqual((nyx["here"], [(x["on"], x["p"]) for x in nyx["by"]][0]), (2, ("desert, beach", 50.7)))
        # the same numbers as one ore on its own
        for row in d.find_ores(["Gold (Ore)", "Raw Ice"])["rows"]:
            for ore, x in row["ores"].items():
                one = next(y for y in d.find_ore(ore) if y["slug"] == row["slug"])
                self.assertEqual((x["main"], x["any"], x["q"]), (one["main"], one["any"], one["q"]))
        self.assertEqual([n["ore"] for n in d.find_ores(["Jaclium (Ore)", "Hadanite"])["notes"]], ["Jaclium (Ore)"])

    def test_no_place_is_pushed_off_the_list(self):
        """A belt's bases share one table. They filled the 40 rows, and Quantainium showed no moon at all."""
        d = MiningData(Path(tempfile.gettempdir()) / "no-such-mining-cache.json")
        rows = d.find_ore("Quantainium (Raw)")
        self.assertEqual([r["slug"] for r in rows if r["bases"]], ["aaron-halo"])
        self.assertLessEqual({"daymar", "yela", "hurston", "microtech"}, {r["slug"] for r in rows})
        for ore in d.ores():
            self.assertEqual(len(d.find_ore(ore)), len(d.find_ore(ore, limit=9999)), ore)
        self.assertTrue(d.find_ore("Savrilium (Ore)")[-1]["note"])        # the geode, below the places with numbers
        self.assertGreater(d._key({"game_version": "4.10.3-LIVE.1"}), d._key({"game_version": "4.9.0-LIVE.2"}))


if __name__ == "__main__":
    unittest.main()
