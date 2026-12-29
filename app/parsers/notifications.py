"""HUD notification rules (<SHUDEvent_OnNotification> Added notification "...").

Notifications can span several log lines; the parser package reassembles them and
hands the full text here. Text examples come from real 4.x logs, e.g.
    'Friend Added\\nNew_Friend_Aiko'
    'Wingman_Orrin has sent you:\\n249,000 aUEC'
    'Contract Complete: Precision Strike on Omkar Furlow <EM4>[1000 Rep] [BP]*</EM4>'
"""
from __future__ import annotations

import re

EM_RE = re.compile(r"<EM\d>(.*?)</EM\d>", re.S)
REP_RE = re.compile(r"\[(\d[\d,]*) Rep\]")


def _contract_name(raw: str) -> tuple[str, int | None, bool]:
    rep, bp = None, False
    m = EM_RE.search(raw)
    if m:
        tags = m.group(1)
        r = REP_RE.search(tags)
        rep = int(r.group(1).replace(",", "")) if r else None
        bp = "[BP]" in tags
        raw = EM_RE.sub("", raw)
    return " ".join(raw.split()).strip(" :"), rep, bp


def objective_text(s: str | None) -> str | None:
    """5.0 sends some counters without their number: "Waves Defeated: %ls" (SDK issue #29) reads "Waves Defeated"."""
    if not s or "%" not in s:
        return s
    s = " ".join(re.sub(r"%(?:l?s|l?d|i|u|\.?\d*f)\b", " ", s).split()).strip(" :/-")
    return s[:1].upper() + s[1:]


def _amount(s: str) -> int:
    return int(re.sub(r"[^\d]", "", s) or 0)


def _contract(m):
    name, rep, bp = _contract_name(m.group(2))
    return {"type": "contract", "cat": "mission", "status": m.group(1).lower(),
            "name": name, "rep": rep, "bp": bp}


NOTIF_RULES: list[tuple[re.Pattern, callable]] = [
    (re.compile(r"^Contract (Accepted|Complete|Completed|Failed|Abandoned|Withdrawn|Expired|Shared):\s*(.+)$", re.S),
     _contract),
    (re.compile(r"^New Objective:\s*(.+)$", re.S),
     lambda m: {"type": "objective", "cat": "mission", "status": "new", "text": objective_text(" ".join(m.group(1).split()).strip(" :"))}),
    (re.compile(r"^Objective Complete:\s*(.+)$", re.S),
     lambda m: {"type": "objective", "cat": "mission", "status": "complete", "text": objective_text(" ".join(m.group(1).split()).strip(" :"))}),
    (re.compile(r"^Received Blueprint:\s*(.+)$", re.S),
     lambda m: {"type": "blueprint", "cat": "blueprint", "name": " ".join(m.group(1).split()).strip(" :")}),
    (re.compile(r"^Standby, Local Emergency Services Are En Route"),
     lambda m: {"type": "downed", "cat": "combat"}),
    # e.g. "Minor Injury Detected - Left arm - Tier 3 Treatment Required"
    (re.compile(r"^(?:(\w+) )?Injury Detected - (.+?) - Tier (\d+)", re.S),
     lambda m: {"type": "injury", "cat": "combat", "severity": (m.group(1) or "").lower() or None,
                "part": m.group(2).strip().lower(), "tier": int(m.group(3))}),
    (re.compile(r"^Friend Added\s*\n\s*(.+?)\s*$", re.S),
     lambda m: {"type": "friend_added", "cat": "party", "name": m.group(1).strip(" :")}),
    (re.compile(r"^New Member Joined\s*\n\s*(.+?) has joined the party", re.S),
     lambda m: {"type": "party_join", "cat": "party", "name": m.group(1).strip()}),
    (re.compile(r"^New Member Joined\s*\n\s*(.+?) has joined the channel '(.+?)'\.?", re.S),
     lambda m: {"type": "crew_join", "cat": "party", "name": m.group(1).strip(), "channel": m.group(2)}),
    (re.compile(r"^Member Left\s*\n\s*(.+?) has left the party", re.S),
     lambda m: {"type": "party_leave", "cat": "party", "name": m.group(1).strip()}),
    (re.compile(r"^Member Left\s*\n\s*(.+?) has left the channel '(.+?)'\.?", re.S),
     lambda m: {"type": "crew_leave", "cat": "party", "name": m.group(1).strip(), "channel": m.group(2)}),
    (re.compile(r"^You have (?:been kicked from|left) the party"),
     lambda m: {"type": "party_reset", "cat": "party"}),
    (re.compile(r"^New Party Leader\s*\n\s*(.+?) is now party leader", re.S),
     lambda m: {"type": "party_leader", "cat": "party", "name": m.group(1).strip()}),
    (re.compile(r"^You have joined channel '(.+) : ([^']+)'"),
     lambda m: {"type": "channel_join", "cat": "party", "ship": m.group(1).strip(), "owner": m.group(2).strip()}),
    (re.compile(r"^You have left the channel '(.+) : ([^']+)'"),
     lambda m: {"type": "channel_leave", "cat": "party", "ship": m.group(1).strip(), "owner": m.group(2).strip()}),
    (re.compile(r"^Quantum Travel Calibration (Started|Complete) By (.+?)\s*:?\s*$", re.S),
     lambda m: {"type": "qt_party", "cat": "party", "stage": m.group(1).lower(), "name": m.group(2).strip()}),
    (re.compile(r"^(.+?) has started to QT to your current location", re.S),
     lambda m: {"type": "qt_incoming", "cat": "party", "name": m.group(1).strip()}),
    (re.compile(r"^(\S+) wants to send you ([\d,]+) a?UEC", re.S),
     lambda m: {"type": "uec_request", "cat": "economy", "name": m.group(1), "amount": _amount(m.group(2))}),
    (re.compile(r"^(\S+) has sent you:\s*\n\s*([\d,]+) a?UEC", re.S),
     lambda m: {"type": "uec_received", "cat": "economy", "name": m.group(1), "amount": _amount(m.group(2))}),
    (re.compile(r"^Transaction Complete"),
     lambda m: {"type": "transaction_complete", "cat": "economy"}),
    (re.compile(r"^Entered (.+?) Jurisdiction"),
     lambda m: {"type": "jurisdiction", "cat": "location", "name": m.group(1).strip()}),
    (re.compile(r"^(Entering|Leaving) Armistice Zone"),
     lambda m: {"type": "armistice", "cat": "location", "inside": m.group(1) == "Entering"}),
    (re.compile(r"^(Entered|Exited) Monitored Space"),
     lambda m: {"type": "monitored", "cat": "location", "inside": m.group(1) == "Entered"}),
    # 'Party\n\nSomeone connected.' / 'Party\n\nSomeone disconnected.' - a party member logged in or out
    (re.compile(r"^Party\s*\n\s*(\S+) (connected|disconnected)\.?\s*$", re.S),
     lambda m: {"type": "party_presence", "cat": "party", "name": m.group(1), "online": m.group(2) == "connected"}),
    (re.compile(r"^Party Disbanded"),
     lambda m: {"type": "party_reset", "cat": "party"}),
    (re.compile(r"^(\S+)\s*\n\s*Party Invite Received", re.S),
     lambda m: {"type": "party_invite", "cat": "party", "name": m.group(1)}),
    (re.compile(r"^Crime Committed:\s*(.+)$", re.S),
     lambda m: {"type": "crime", "cat": "combat", "crime": " ".join(m.group(1).split()).strip(" :")}),
    (re.compile(r"^CrimeStat Rating (\w+)"),
     lambda m: {"type": "crimestat", "cat": "combat", "change": m.group(1).lower()}),
    # 'Item Bricking Initiated: Your MRX "Torrent" is bricking it will stop functioning in 10s.' - gear (or a whole
    # ship) taken out of the area it belongs to stops working
    (re.compile(r"^Item Bricking Initiated: Your (.+?) is bricking.*?(\d+)\s*s\b", re.S),
     lambda m: {"type": "bricking", "cat": "gear", "item": m.group(1).strip(), "secs": int(m.group(2)), "done": False}),
    (re.compile(r"^Item Bricked: Your (.+?) is now bricked", re.S),
     lambda m: {"type": "bricking", "cat": "gear", "item": m.group(1).strip(), "secs": 0, "done": True}),
    (re.compile(r"^Restricted Area - Vehicles Will Be Impounded"),
     lambda m: {"type": "impound_warning", "cat": "location"}),
    (re.compile(r"^Restricted Area\s*\n\s*For your safety, you've been relocated", re.S),
     lambda m: {"type": "relocated", "cat": "location"}),
    (re.compile(r"^Joined hangar queue\.\s*\n\s*Your place: (\d+)\.\s*Max\. estimated wait: ([\d.]+) s", re.S),
     lambda m: {"type": "hangar_queue", "cat": "ship", "place": int(m.group(1)), "wait_s": round(float(m.group(2)))}),
    (re.compile(r"^You sent (\S+):\s*\n\s*([\d,]+) a?UEC", re.S),
     lambda m: {"type": "uec_sent", "cat": "economy", "name": m.group(1), "amount": _amount(m.group(2))}),
    (re.compile(r"^Objective Withdrawn:\s*(.+)$", re.S),
     lambda m: {"type": "objective", "cat": "mission", "status": "withdrawn", "text": objective_text(" ".join(m.group(1).split()).strip(" :"))}),
    (re.compile(r"^You've Earned: (.+?)\s*\n", re.S),
     lambda m: {"type": "rewards", "cat": "mission", "what": m.group(1).strip()}),
    (re.compile(r"^(Entering|Leaving) (Private Property|Restricted Area)"),
     lambda m: {"type": "area", "cat": "location", "inside": m.group(1) == "Entering", "area": m.group(2)}),
]


def parse_notification(text: str) -> dict | None:
    for rx, fn in NOTIF_RULES:
        m = rx.search(text)
        if m:
            return fn(m)
    return None
