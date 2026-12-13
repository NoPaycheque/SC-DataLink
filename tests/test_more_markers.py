"""Log markers added in 0.17.9 - every line format copied from the user's real 4.x Game.log backups (names replaced):
players on foot right next to you, party members coming online, CrimeStat, gear bricking, restricted areas, the
hangar queue, money you sent, rewards."""
import tempfile
import unittest
from pathlib import Path

from app.config import JsonFile, Settings
from app.parsers import LineParser
from app.servers import ServerHistory
from app.session_store import SessionStore
from app.state import AppState

Q = ' [{n}] to queue. New queue size: 1, MissionId: [00000000-0000-0000-0000-000000000000], ObjectiveId: [] ' \
    '[Team_CoreGameplayFeatures][Missions][Comms]'


def notif(ts, *lines):
    """A HUD notification as the log writes it: first line tagged, the rest bare, closed by '" [n] to queue'."""
    out = [f'<{ts}> [Notice] <SHUDEvent_OnNotification> Added notification "{lines[0]}']
    out += [f"<{ts}> {l}" for l in lines[1:]]
    out[-1] += ': "' + Q.format(n=7)
    return out


LOGIN = ("<2026-06-04T01:00:00.000Z> [Notice] <AccountLoginCharacterStatus_Character> Character: createdAt 1 - updatedAt 2 "
         "- geid 100000000001 - accountId 1 - name Me_Pilot - state STATE_CURRENT [Team_GameServices][LOGIN_T]")


def parse(lines):
    p, out = LineParser(), []
    for l in lines:
        out.extend(p.feed(l))
    out.extend(p.flush())
    return [e for e in out if e["type"] != "notification"]


class MarkerTests(unittest.TestCase):
    def test_players_close_by(self):
        evs = parse([
            "<2026-11-24T04:27:57.563Z> [Error] <Too many actions> Attempting to queue too many actions (11) on entity "
            "'Stranger_One'. Can't remove anything [Team_ActorTech][Mannequin]",
            "<2026-12-12T03:55:20.639Z> [Notice] <Actor Position Divergence> [Stranger_Two] [AI 0] diverging 75.745804m "
            "(threshold 4.000000m) for over 10.026309s (threshold 10.000000s): server (x: -0.367673, y: 37.398146, "
            "z: 0.383865) client (x: 0.807277, y: -38.336836, z: -0.124498) server zone [RSI_Polaris_959237649600] "
            "client zone [RSI_Polaris_959237649600] localClient [Me_Pilot] (x: 2.466212, y: -38.202444, z: -0.124498)",
            "<2026-12-12T03:55:20.639Z> [Notice] <Actor Position Divergence> [PU_Human_Enemy_01] [AI 1] diverging 9m"])
        self.assertEqual([(e["type"], e["name"], e["how"]) for e in evs],
                         [("player_close", "Stranger_One", "actions"), ("player_close", "Stranger_Two", "desync")])

    def test_notifications(self):
        lines = (notif("2026-05-28T01:57:54.254Z", "Party", "Party_Mate connected.")
                 + notif("2026-05-28T02:57:54.254Z", "Party", "Party_Mate disconnected.")
                 + notif("2026-06-04T01:25:44.553Z", "Some_Leader", "Party Invite Received: Accept Invitation?")
                 + notif("2026-06-26T15:15:37.775Z", "Crime Committed: Trespassing (First Degree)")
                 + notif("2026-06-26T15:15:37.775Z", "CrimeStat Rating Increased")
                 + notif("2026-06-06T17:21:24.843Z",
                         'Item Bricking Initiated: Your MRX "Torrent" is bricking it will stop functioning in 10s.')
                 + notif("2026-06-06T17:21:34.843Z", 'Item Bricked: Your MRX "Torrent" is now bricked and will no longer function.')
                 + notif("2026-06-18T03:37:51.323Z", "Restricted Area - Vehicles Will Be Impounded")
                 + notif("2026-06-18T03:37:51.323Z", "Restricted Area", "For your safety, you've been relocated.")
                 + notif("2026-05-31T03:40:33.141Z", "Joined hangar queue.", "Your place: 1. Max. estimated wait: 100.000000 s.")
                 + notif("2026-06-06T15:02:56.075Z", "You sent Party_Mate:", "250,000 aUEC", " ")
                 + notif("2026-06-06T15:02:57.075Z", "Objective Withdrawn: Go to Asteroid Mining Base")
                 + notif("2026-06-06T15:02:58.075Z", "You've Earned: 12 Rewards", "Access Them at Your Primary Residence's Inventory")
                 + notif("2026-06-06T15:02:59.075Z", "Party Disbanded", "The party has been disbanded."))
        evs = parse(lines)
        got = [e["type"] for e in evs]
        self.assertEqual(got, ["party_presence", "party_presence", "party_invite", "crime", "crimestat", "bricking",
                               "bricking", "impound_warning", "relocated", "hangar_queue", "uec_sent", "objective",
                               "rewards", "party_reset"])
        self.assertEqual((evs[0]["name"], evs[0]["online"], evs[1]["online"]), ("Party_Mate", True, False))
        self.assertEqual(evs[2]["name"], "Some_Leader")
        self.assertEqual(evs[3]["crime"], "Trespassing (First Degree)")
        self.assertEqual((evs[5]["item"], evs[5]["secs"], evs[6]["done"]), ('MRX "Torrent"', 10, True))
        self.assertEqual((evs[9]["place"], evs[9]["wait_s"]), (1, 100))
        self.assertEqual((evs[10]["name"], evs[10]["amount"]), ("Party_Mate", 250000))
        self.assertEqual(evs[11]["status"], "withdrawn")
        self.assertEqual(evs[12]["what"], "12 Rewards")


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = SessionStore(root)
        self.state = AppState(Settings(root / "settings.json"), self.store, JsonFile(root / "contacts.json"),
                              ServerHistory(root / "server_history.json"))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def run_lines(self, lines):
        p, items = LineParser(), []
        for l in [LOGIN] + lines:
            for ev in p.feed(l):
                items.extend(self.state.apply(ev))
        for ev in p.flush():
            items.extend(self.state.apply(ev))
        return [i for i in items if i and "title" in i]

    def test_close_players_once_per_burst(self):
        line = ("<2026-11-24T04:27:{s}.563Z> [Error] <Too many actions> Attempting to queue too many actions (11) on "
                "entity '{n}'. Can't remove anything [Team_ActorTech][Mannequin]")
        self.run_lines([line.format(s="10", n="Stranger_One"), line.format(s="11", n="Stranger_One"),
                        line.format(s="12", n="Me_Pilot")])
        esp = {e["name"]: e for e in self.state.snapshot()["esp"]}
        self.assertEqual(list(esp), ["Stranger_One"])
        self.assertEqual(esp["Stranger_One"]["count"], 1)

    def test_alerts_and_money(self):
        items = self.run_lines(
            notif("2026-06-26T15:15:37.775Z", "Crime Committed: Trespassing (First Degree)")
            + notif("2026-06-26T15:15:37.775Z", "CrimeStat Rating Increased")
            + notif("2026-06-06T17:21:24.843Z", "Item Bricking Initiated: Your Mil/3/C SureStop is bricking it will stop functioning in 10s.")
            + notif("2026-06-06T17:21:24.843Z", "Item Bricking Initiated: Your RSI Perseus is bricking it will stop functioning in 10s.")
            + notif("2026-06-06T15:02:56.075Z", "You sent Party_Mate:", "250,000 aUEC", " ")
            + notif("2026-05-28T01:57:54.254Z", "Party", "Party_Mate connected."))
        alerts = [i["title"] for i in items if i["alert"]]
        self.assertEqual(alerts, ["CrimeStat increased for Trespassing (First Degree)",
                                  "Mil/3/C SureStop is bricking - stops working in 10s"])   # one alert per burst
        snap = self.state.snapshot()
        self.assertEqual((snap["economy"]["sent"], snap["economy"]["net"]), (250000, -250000))
        self.assertEqual(snap["economy"]["transfers"][0], {"ts": "2026-06-06T15:02:56.075Z", "to": "Party_Mate",
                                                           "amount": -250000})
        esp = {e["name"]: e for e in snap["esp"]}
        self.assertEqual(esp["Party_Mate"]["status"], "friendly")
        self.assertIn("Party_Mate", self.state.party)


if __name__ == "__main__":
    unittest.main()
