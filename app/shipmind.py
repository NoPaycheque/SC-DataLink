# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The ship that remembers you (docs/ship-voice.md): each ship makes a remark now and then about what you two have been
through. Off by default.

**No AI writes these.** Every line is one of the sentences below, filled in with a number or a place from your own logs,
landings and wallet, so a ship can't remember something that didn't happen. It talks about you and itself only, never
about another player. It says nothing in a fight, close to the ground, or more often than you allow. It only speaks: the
text goes to the page on this PC, which says it out loud (static/shipvoice.js)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from .parsers.common import ts_epoch

# ------------------------------------------------------------------ voices
# Kokoro's English voices in the download (data/voice_model.json), with what they sound like.
VOICES = {"af_heart": "Warm, American (best)", "af_bella": "Bright, American (best)", "af_nicole": "Hushed, American", "af_nova": "Clear, American",
          "af_sky": "Light, American", "am_michael": "Steady, American", "am_onyx": "Deep, American", "am_fenrir": "Gravelly, American",
          "am_puck": "Lively, American", "bf_emma": "Poised, British (best)", "bf_isabella": "Soft, British", "bm_george": "Grand, British",
          "bm_lewis": "Low, British", "bm_fable": "Storyteller, British"}
EFFECTS = ("clean", "speaker", "radio", "computer")
PERSONAS = ("warm", "dry", "formal", "cheeky")
# How a ship sounds before you change it: by who built it. One voice, untouched: blends, the melody and the effects each cost
# some naturalness, so they're for the player to add. Only voices the model's makers grade C or better.
MAKERS = {"DRAK": ("am_fenrir", "cheeky"), "ORIG": ("bf_emma", "formal"), "AEGS": ("bm_george", "formal"), "ANVL": ("am_michael", "dry"),
          "RSI": ("af_heart", "warm"), "CRUS": ("af_bella", "warm"), "MISC": ("af_heart", "warm"), "ARGO": ("am_puck", "cheeky"),
          "CNOU": ("af_bella", "cheeky"), "MRAI": ("bf_emma", "dry"), "XIAN": ("af_nicole", "formal"), "XNAA": ("af_nicole", "formal"),
          "GAMA": ("bm_fable", "formal"), "BANU": ("bm_fable", "cheeky")}


def default_voice(cls: str) -> dict:
    a, who = MAKERS.get((cls or "").split("_")[0].upper(), ("af_heart", "dry"))
    return {"a": a, "b": "bf_emma" if a != "bf_emma" else "af_heart", "mix": 0, "pace": 100, "life": 100, "depth": 0, "fx": "clean", "who": who, "name": ""}


def clean_voice(cls: str, v) -> dict:
    """One ship's voice from the page: known names, numbers in range, anything else from the default."""
    d = default_voice(cls)
    if not isinstance(v, dict):
        return d

    def num(k, lo, hi):
        x = v.get(k)
        return max(lo, min(hi, round(x))) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) < 1e6 else d[k]
    return {"a": v.get("a") if v.get("a") in VOICES else d["a"], "b": v.get("b") if v.get("b") in VOICES else d["b"],
            "mix": num("mix", 0, 100), "pace": num("pace", 60, 150), "life": num("life", 0, 200), "depth": num("depth", -6, 6),
            "fx": v.get("fx") if v.get("fx") in EFFECTS else d["fx"], "who": v.get("who") if v.get("who") in PERSONAS else d["who"],
            "name": clean_name(v.get("name")), **({"pack": v["pack"]} if isinstance(v.get("pack"), str) and re.fullmatch(r"[a-f0-9]{8}|quick", v["pack"]) else {})}


def clean_name(s, n: int = 30) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w '.-]", "", str(s or ""))).strip()[:n]


# ------------------------------------------------------------------ what it says
# {kind: {persona: [lines]}}. {you} is what the ship calls you. Numbers and places come from facts().
LINES = {
    "first": {
        "warm": ["Welcome aboard, {you}. This is our first time out. Let's look after each other.", "Hello, {you}. We haven't flown together before. I'm looking forward to it."],
        "dry": ["First flight together, {you}. My expectations are low. Surprise me.", "We haven't met. I'm the one with the engines."],
        "formal": ["Good day, {you}. I have no record of you at these controls. Shall we begin one?", "Welcome, {you}. This will be our first flight."],
        "cheeky": ["New pilot smell. Lovely. Try not to scratch anything, {you}.", "Never flown me before, have you? Buttons do things. Good luck."]},
    "long": {
        "warm": ["{days} days, {you}. I was starting to think you'd sold me.", "It's good to have you back. It's been {days} days."],
        "dry": ["{days} days in storage. I counted.", "You're back. {days} days. I kept busy. No, I didn't."],
        "formal": ["Welcome back, {you}. It has been {days} days since our last flight.", "{days} days, {you}. Everything is as you left it."],
        "cheeky": ["{days} days! Found someone newer, did you?", "Oh, now you remember me. {days} days, {you}."]},
    "again": {
        "warm": ["Back already? I like that.", "There you are, {you}. Ready when you are."],
        "dry": ["Again. Fine.", "You again. The seat's still warm."],
        "formal": ["Welcome back, {you}. We continue.", "At your service again, {you}."],
        "cheeky": ["Couldn't stay away, could you?", "Round two! Or three. I lost count."]},
    "lost": {
        "warm": ["You've lost {n} of me so far. I don't hold it against you.", "I'm told there were {n} before me. Let's make this one last, {you}."],
        "dry": ["You've gone through {n} of me. I try not to get attached.", "Insurance knows us by name. That's {n} of me gone."],
        "formal": ["For the record, {you}, {n} of my predecessors did not return.", "We have claimed {n} hulls together. I would prefer not to be the next."],
        "cheeky": ["{n} of me, {you}. {n}. I've read the files.", "Fun fact: you've blown up {n} of me. Not that I'm keeping score. I am."]},
    "hours": {
        "warm": ["{hours} hours together now. I wouldn't trade them.", "We've had {hours} hours out here, you and me."],
        "dry": ["{hours} hours in that seat. It has your shape now.", "{hours} hours together. People have married on less."],
        "formal": ["We have logged {hours} hours together, {you}.", "{hours} hours of flight, {you}. A respectable record."],
        "cheeky": ["{hours} hours! That's basically a relationship.", "{hours} hours together and you still haven't cleaned the cockpit."]},
    "kills": {
        "warm": ["{n} ships have lost to us so far. Stay sharp, {you}.", "We've won {n} fights together. I'd rather not need another."],
        "dry": ["{n} kills in me so far. I just hold the guns.", "{n} of them, one of us. So far."],
        "formal": ["Our record stands at {n} victories, {you}.", "{n} vessels destroyed from this seat. Weapons are at your disposal."],
        "cheeky": ["{n} kills. We're a bad influence on each other.", "{n} to us. Who's next?"]},
    "earn": {
        "warm": ["You've made {money} with me. Not bad for the two of us.", "We're {money} up, {you}. I'm proud of that."],
        "dry": ["I've made you {money}. You're welcome.", "{money} earned. My cut is still missing."],
        "formal": ["I am pleased to report a profit of {money} to date, {you}.", "Our account together stands {money} in credit."],
        "cheeky": ["I've earned you {money}. New paint would be nice. Just saying.", "{money} richer thanks to me. Say thank you."]},
    "owe": {
        "warm": ["I've cost you {money} so far. I'll make it up to you.", "We're {money} down together. Today's a good day to turn that around."],
        "dry": ["You're {money} down on me. Sunk cost, they call it.", "I've cost you {money}. Worth every credit. Probably."],
        "formal": ["I must report a loss of {money} to date, {you}.", "Our account stands {money} in deficit, {you}. A cargo run may be advisable."],
        "cheeky": ["You've lost {money} on me. I'm a hobby, not an investment.", "{money} down. Good thing I'm pretty."]},
    "died_here": {
        "warm": ["{place}. Last time we were here, you didn't make it back. Be careful, {you}.", "I remember {place}. I lost you here {ago}. Shields up early today?"],
        "dry": ["{place}. You died here {ago}. I'm sure it's fine now.", "Ah, {place}. Where we parted ways {ago}."],
        "formal": ["A note of caution, {you}. You were killed at {place} {ago}.", "{place}, {you}. I have a record of your death here, {ago}."],
        "cheeky": ["{place}! Where you died {ago}. Lovely memories.", "Back to {place}, scene of your greatest hit. Taken, not given."]},
    "regular": {
        "warm": ["{place} again. We've come here on {n} different outings. It almost feels like home.", "Back at {place}. That's {n} outings now."],
        "dry": ["{place}. Again. That's {n} outings.", "{n} outings to {place}. They should name a pad after us."],
        "formal": ["{place}, {you}. Our {n}th outing here on record.", "We have arrived at {place}. A familiar stop: {n} outings."],
        "cheeky": ["{place}, outing number {n}. Do they do loyalty cards?", "{n} outings to {place}. You need new hobbies."]},
    "landing_best": {
        "warm": ["That was the softest you've ever set me down. Thank you, {you}.", "Our best landing yet. I barely felt it."],
        "dry": ["Best landing we've had. I almost didn't notice we'd arrived.", "Noted: you can land. New record."],
        "formal": ["Excellent, {you}. That is our finest landing on record.", "A new best, {you}. {sink} metres per second at touchdown."],
        "cheeky": ["Ooh. Who taught you that? New record!", "That was smooth. Do it again and I'll blush."]},
    "landing_bad": {
        "warm": ["We're down. My legs felt that one, {you}.", "That was a hard one. We'll do better next time."],
        "dry": ["We have arrived. All of us, at once.", "{sink} metres per second. That's one way to find the ground."],
        "formal": ["Touchdown at {sink} metres per second, {you}. I recommend an inspection.", "A firm landing, {you}. Very firm."],
        "cheeky": ["Ow. My everything.", "Did we land, or were we shot down?"]},
    "close": {
        "warm": ["We came down to {hull} percent back there. I'm glad you're still with me.", "That was too close, {you}. {hull} percent. Let's get me patched up."],
        "dry": ["{hull} percent hull. I've had better days.", "Still flying on {hull} percent. Mostly out of spite."],
        "formal": ["Hull integrity fell to {hull} percent, {you}. Repairs are advised.", "We survived with {hull} percent remaining. Well flown."],
        "cheeky": ["{hull} percent! That's not a health bar, that's a rumour.", "Can we not do that again? {hull} percent, {you}."]},
}
# Which remark wins when several fit: the most personal first.
WORTH = {"first": 9, "died_here": 9, "long": 8, "landing_best": 8, "close": 8, "landing_bad": 6, "lost": 5, "kills": 4, "hours": 4, "earn": 4, "owe": 4, "regular": 3, "again": 2}
GAP_S = {"rare": 1500, "normal": 600, "chatty": 180}      # at least this long between two remarks
REPEAT_DAYS = {"again": 0.1, "landing_bad": 0.1, "landing_best": 0.1, "close": 0.1}      # the same remark not again for...
BOARD_S, CALM_S, LOW_M = 6.0, 25.0, 150.0


def flat(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def same_place(a, b) -> bool:
    a, b = flat(a), flat(b)
    return bool(a and b) and (a == b or (min(len(a), len(b)) > 4 and (a in b or b in a)))


def ago(days: float) -> str:
    n = round(days)
    return "today" if days < 0.6 else "yesterday" if n <= 1 else f"{n} days ago" if n < 60 else f"{round(n / 30)} months ago"


def money(n: float) -> str:
    n = abs(n)
    return f"{n / 1e6:.1f} million".replace(".0 ", " ") if n >= 1e6 else f"{round(n / 1000)} thousand"


def facts(cls: str, name: str, now: float, old_ships: list[dict], deaths: list[dict], places: list, worth: list[dict], landings: list[dict]) -> dict:
    """What there is to remember about you and this ship. old_ships: merge_ships of the logs before this session."""
    row = next((r for r in old_ships if r["class"] == cls), None)
    mine = [x for x in deaths if x.get("ship") and (flat(x["ship"]) in flat(name) or flat(name) in flat(x["ship"]))]
    w = next((r for r in worth if r["ship"] == name), None)
    lands = [x for x in landings if x.get("ship_class") == cls or same_place(x.get("ship"), name)]
    return {"flown": bool(row and row["sessions"]), "days": (now - ts_epoch(row["last"])) / 86400 if row and row.get("last") else None,
            "hours": round(row["hours"]) if row else 0, "lost": row["lost"] if row else 0, "kills": row["kills"] if row else 0,
            "net": w["net"] if w else 0, "deaths": [{"place": d.get("place"), "days": (now - ts_epoch(d["ts"])) / 86400} for d in mine if d.get("place") and d.get("ts")],
            "visits": {p: n for p, n in places}, "best_sink": min((x["sink"] for x in lands[:-1]), default=None), "landings": len(lands)}


def remarks(kind: str, f: dict, ctx: dict) -> list[tuple[str, dict]]:
    """The remarks that are true right now: [(kind of line, numbers)]. kind: board, arrive, landing, close."""
    out = []
    if kind == "board":
        if not f["flown"]:
            return [("first", {})]
        if f["days"] is not None and f["days"] >= 14:
            out.append(("long", {"days": round(f["days"])}))
        elif f["days"] is not None and f["days"] < 0.9:
            out.append(("again", {}))
        if f["lost"] >= 2:
            out.append(("lost", {"n": f["lost"]}))
        if f["hours"] >= 10:
            out.append(("hours", {"hours": f["hours"]}))
        if f["kills"] >= 3:
            out.append(("kills", {"n": f["kills"]}))
        if abs(f["net"]) >= 50_000:
            out.append(("earn" if f["net"] > 0 else "owe", {"money": money(f["net"])}))
    elif kind == "arrive":
        place = ctx.get("place")
        # named as in your logs, so a line made ahead of time matches
        d = min((d for d in f["deaths"] if same_place(d["place"], place) and d["days"] > 0.02), key=lambda d: d["days"], default=None)
        if d is not None:
            out.append(("died_here", {"place": d["place"], "ago": ago(d["days"])}))
        known = next(((p, n) for p, n in f["visits"].items() if same_place(p, place)), None)
        if known and known[1] >= 10:
            out.append(("regular", {"place": known[0], "n": known[1]}))
    elif kind == "landing":
        s = ctx["sink"]
        if f["best_sink"] is not None and f["landings"] > 3 and s < f["best_sink"] and ctx["grade"] in "SA":
            out.append(("landing_best", {"sink": s}))
        elif ctx["grade"] == "D":
            out.append(("landing_bad", {"sink": s}))
    elif kind == "close":
        out.append(("close", {"hull": max(5, 5 * round(ctx["hull"] / 5))}))
    return out


class ShipMind:
    """Watches for a good moment and picks the remark. get_facts(cls, name) may be slow: it runs in a thread."""

    def __init__(self, path: Path, get_facts, say, config):
        self.path, self.get_facts, self.say, self.config = path, get_facts, say, config
        self._lock = threading.Lock()
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            self.said = {str(k): float(v) for k, v in d.get("said", {}).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            self.said = {}
        self.last_said = 0.0
        self.busy = False
        self._ship(None)

    def _ship(self, cls):
        self.cls, self.since, self.greeted, self.low, self.hurt_at, self.prev, self.jumping, self.told_low = cls, None, False, 100.0, -1e9, None, False, False

    # -------------------------------------------------------------- from the telemetry (every frame) or the log
    def feed(self, now: float, view: dict | None):
        if not self.config()["on"]:
            return
        sh = (view or {}).get("ship")
        cls = sh.get("class") if sh else None
        if not cls:
            if self.cls and self.since is not None:
                self._ship(None)
            return
        if cls != self.cls:
            self._ship(cls)
            self.since = now
        hull, shield = sh.get("health"), sh.get("shields")
        # compared with a moment ago, not with the last frame: at several frames a second a steady loss looks like nothing
        if self.prev and ((hull is not None and self.prev[1] is not None and hull < self.prev[1] - 0.5) or (shield is not None and self.prev[2] is not None and shield < self.prev[2] - 1.5)):
            self.hurt_at, self.prev = now, (now, hull, shield)
        elif not self.prev or now - self.prev[0] >= 3:
            self.prev = (now, hull, shield)
        if (sh.get("warn") or {}).get("misl"):
            self.hurt_at = now
        if hull is not None:
            self.low = min(self.low, hull)
        calm = now - self.hurt_at > CALM_S
        near_ground = not sh.get("landed") and sh.get("ralt") is not None and sh["ralt"] < LOW_M
        qt = (sh.get("qt") or {}).get("state")
        if not calm:
            return
        name = sh.get("name") or ""
        if not self.greeted and now - self.since >= BOARD_S and not near_ground:
            self.greeted = True
            self.low = hull if hull is not None else 100.0         # damage from before you got in isn't a close call
            self.event("board", now, cls, name, {})
        elif self.low <= 35 and self.greeted and not self.told_low and not near_ground and hull:
            self.told_low = True                                  # once, until it's been repaired
            self.event("close", now, cls, name, {"hull": self.low})
        elif self.told_low and hull is not None and hull > 60:
            self.told_low, self.low = False, hull
        if qt == "traveling":
            self.jumping = True
        elif self.jumping:
            self.jumping = False
            place = next((p for p in reversed(((view or {}).get("me") or {}).get("where") or []) if p), None)
            if place:
                self.event("arrive", now, cls, name, {"place": place})

    def landed(self, now: float, rec: dict, cls: str, name: str):
        if self.config()["on"]:
            self.event("landing", now, cls, name, {"sink": rec["sink"], "grade": rec["grade"]})

    # -------------------------------------------------------------- choosing
    def event(self, kind: str, now: float, cls: str, name: str, ctx: dict):
        gap = GAP_S.get(self.config()["how"], GAP_S["normal"])
        if now - self.last_said < (gap if kind != "board" else min(gap, 120)) or self.busy:
            return
        self.busy = True
        threading.Thread(target=self._run, args=(kind, now, cls, name, ctx), name="ship-mind", daemon=True).start()

    def _run(self, kind, now, cls, name, ctx):
        try:
            r = self.choose(kind, now, cls, self.get_facts(cls, name), ctx)
            if r:
                self.last_said = now
                self.say(r)
        finally:
            self.busy = False

    def choose(self, kind: str, now: float, cls: str, f: dict, ctx: dict) -> dict | None:
        c = self.config()
        who = clean_voice(cls, c["voices"].get(cls))["who"]
        made = c["made"](cls) if c.get("made") else None            # a studio voice says only what has been rendered
        fits = []
        for line, nums in remarks(kind, f, ctx):
            for i, text in enumerate(LINES[line][who]):
                key = f"{cls}|{line}|{nums.get('place', '')}|{i}"
                if now - self.said.get(key, 0) > REPEAT_DAYS.get(line, 6) * 86400 and (made is None or fill(text, nums, c["you"]) in made):
                    fits.append((-WORTH[line], self.said.get(key, 0), key, line, text, nums))
        if not fits:
            return None
        _, _, key, line, text, nums = min(fits)
        with self._lock:
            self.said[key] = now
            for k in sorted(self.said, key=self.said.get)[:-400]:
                del self.said[k]
            try:
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"said": self.said}), encoding="utf-8")
                os.replace(tmp, self.path)
            except OSError:
                pass
        return {"text": fill(text, nums, c["you"]), "ship": cls, "kind": line, "id": hashlib.sha1(f"{key}{now}".encode()).hexdigest()[:12]}


def could_say(f: dict, who: str, you: str) -> list[str]:
    """Everything a ship might say with your history as it stands, to be made ahead of time (studio.py). Lines with a number
    nobody can know yet (how hard you'll land) are left out."""
    out = []

    def add(kind, nums):
        for t in LINES[kind][who]:
            if "{sink}" not in t:
                out.append(fill(t, nums, you))
    for kind, nums in remarks("board", f, {}):
        add(kind, nums)
    for p in list(dict.fromkeys([d["place"] for d in sorted(f["deaths"], key=lambda d: d["days"])][:10] + [p for p, n in sorted(f["visits"].items(), key=lambda x: -x[1]) if n >= 10][:10])):
        for kind, nums in remarks("arrive", f, {"place": p}):
            add(kind, nums)
    add("landing_best", {})
    add("landing_bad", {})
    for hull in range(5, 40, 5):
        add("close", {"hull": hull})
    return list(dict.fromkeys(out))


def fill(text: str, nums: dict, you: str) -> str:
    n = nums.get("n")
    if n is not None and "{n}th" in text:
        tail = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        text = text.replace("{n}th", f"{n}{tail}")
    return text.format(**{"you": you or "Captain", **nums})


def sample(cls: str, voice: dict, you: str) -> str:
    """Something to say while you're trying out a voice."""
    name = f"I'm the {voice['name']}. " if voice.get("name") else ""
    return name + {"warm": "Welcome back, {you}. Shields are up, and I kept your seat warm.", "dry": "Systems are fine. I'm fine. Everything's fine, {you}.",
                   "formal": "Good evening, {you}. All systems stand ready at your command.", "cheeky": "Hey {you}! Bet you can't land me without a scratch."}[voice["who"]].format(you=you or "Captain")


def utc_now() -> float:
    return datetime.now(timezone.utc).timestamp()
