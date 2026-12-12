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
     lambda m: {"type": "objective", "cat": "mission", "status": "new", "text": " ".join(m.group(1).split()).strip(" :")}),
    (re.compile(r"^Objective Complete:\s*(.+)$", re.S),
     lambda m: {"type": "objective", "cat": "mission", "status": "complete", "text": " ".join(m.group(1).split()).strip(" :")}),
    (re.compile(r"^Received Blueprint:\s*(.+)$", re.S),
     lambda m: {"type": "blueprint", "cat": "blueprint", "name": " ".join(m.group(1).split()).strip(" :")}),
    (re.compile(r"^Standby, Local Emergency Services Are En Route"),
     lambda m: {"type": "downed", "cat": "combat"}),
    # e.g. "Minor Injury Detected - Left arm - Tier 3 Treatment Required"
    (re.compile(r"^(?:(\w+) )?Injury Detected - (.+?) - Tier (\d+)", re.S),
     lambda m: {"type": "injury", "cat": "combat", "severity": (m.group(1) or "").lower() or None,
                "part": m.group(2).strip().lower(), "tier": int(m.group(3))}),
    (re.compile(r"^Friend Added\s*\n\s*(.+?)\s*$", re.S),
     lambda m: {"type": "friend_added", "cat": "esp", "name": m.group(1).strip(" :")}),
    (re.compile(r"^New Member Joined\s*\n\s*(.+?) has joined the party", re.S),
     lambda m: {"type": "party_join", "cat": "esp", "name": m.group(1).strip()}),
    (re.compile(r"^New Member Joined\s*\n\s*(.+?) has joined the channel '(.+?)'\.?", re.S),
     lambda m: {"type": "crew_join", "cat": "esp", "name": m.group(1).strip(), "channel": m.group(2)}),
    (re.compile(r"^Member Left\s*\n\s*(.+?) has left the party", re.S),
     lambda m: {"type": "party_leave", "cat": "esp", "name": m.group(1).strip()}),
    (re.compile(r"^Member Left\s*\n\s*(.+?) has left the channel '(.+?)'\.?", re.S),
     lambda m: {"type": "crew_leave", "cat": "esp", "name": m.group(1).strip(), "channel": m.group(2)}),
    (re.compile(r"^You have (?:been kicked from|left) the party"),
     lambda m: {"type": "party_reset", "cat": "esp"}),
    (re.compile(r"^New Party Leader\s*\n\s*(.+?) is now party leader", re.S),
     lambda m: {"type": "party_leader", "cat": "esp", "name": m.group(1).strip()}),
    (re.compile(r"^You have joined channel '(.+) : ([^']+)'"),
     lambda m: {"type": "channel_join", "cat": "esp", "ship": m.group(1).strip(), "owner": m.group(2).strip()}),
    (re.compile(r"^You have left the channel '(.+) : ([^']+)'"),
     lambda m: {"type": "channel_leave", "cat": "esp", "ship": m.group(1).strip(), "owner": m.group(2).strip()}),
    (re.compile(r"^Quantum Travel Calibration (Started|Complete) By (.+?)\s*:?\s*$", re.S),
     lambda m: {"type": "qt_party", "cat": "esp", "stage": m.group(1).lower(), "name": m.group(2).strip()}),
    (re.compile(r"^(.+?) has started to QT to your current location", re.S),
     lambda m: {"type": "qt_incoming", "cat": "esp", "name": m.group(1).strip()}),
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
    (re.compile(r"^(Entering|Leaving) (Private Property|Restricted Area)"),
     lambda m: {"type": "area", "cat": "location", "inside": m.group(1) == "Entering", "area": m.group(2)}),
]


def parse_notification(text: str) -> dict | None:
    for rx, fn in NOTIF_RULES:
        m = rx.search(text)
        if m:
            return fn(m)
    return None
