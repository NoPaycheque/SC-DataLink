# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Mining: what a scan signature means, what spawns where, and what you scanned (docs/mining.md).

The game logs nothing about mining, so this reads the screen (Windows OCR, like wallet.py):
- the **signature** number a radar ping shows over a cluster: base signature x number of rocks;
- the **RESULTS** panel of a rock you scanned: ore, mass, resistance, instability, composition with quality;
- the **CARGO** panel: what's in your hold.

What each signature can be at each location (ore odds, cluster sizes, compositions) comes from the Star Citizen
Wiki's game data, packed into app/data/mining.json by tools/update_mining_data.py once per patch. The app also
refreshes that file from this project's GitHub once a day, so a new patch's data arrives without a new release.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import sys
import threading
import time
import urllib.request
from collections import Counter
from pathlib import Path

from .parsers.common import ts_epoch
from .screen import OcrReader, available, find_game_window, game_is_foreground, mss
from .wallet import crop, now_iso, prep, region_of

log = logging.getLogger(__name__)

DATA_URL = "https://raw.githubusercontent.com/NoPaycheque/DataLink/main/app/data/mining.json"
REFRESH_S = 24 * 3600
MAX_COUNT = 32          # the most rocks / pieces one signature is decoded into

# Where the game's quantum-travel destinations point (Game.log "selected point X as their destination").
LAGRANGE = {"1": "hur", "2": "cru", "3": "arc", "4": "mic"}


def _bundled_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "app" / "data" / "mining.json"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


class MiningData:
    """app/data/mining.json, or the newer copy fetched from GitHub (kept in the app's data folder)."""

    def __init__(self, cache: Path):
        self.cache = cache
        self.data = self._load(_bundled_path()) or {"locations": {}}
        newer = self._load(cache)
        if newer and self._key(newer) > self._key(self.data):
            self.data = newer
        self._index()

    @staticmethod
    def _load(p: Path) -> dict | None:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return d if isinstance(d.get("locations"), dict) else None
        except (OSError, ValueError, AttributeError):
            return None

    @staticmethod
    def _key(d: dict) -> tuple:
        return (tuple(int(n) for n in re.findall(r"\d+", str(d.get("game_version") or ""))), str(d.get("built") or ""))      # 4.10 is newer than 4.9

    def _index(self):
        self.locations: dict = self.data.get("locations", {})
        self._by_norm = {}
        for loc in self.locations.values():
            if not loc.get("system"):   # the wiki's API leaves it empty (4.10): from the parent body
                loc["system"] = _system_of(loc)
        by_name = {(l.get("name") or "").lower(): l for l in self.locations.values()}
        for loc in self.locations.values():
            if not loc.get("system"):   # an outpost: its moon's system (Daymar -> Stanton)
                parent = by_name.get((loc.get("parent") or "").lower())
                loc["system"] = (parent or {}).get("system") or _system_of(parent or {})
        for slug, loc in self.locations.items():
            self._by_norm[_norm(slug)] = slug
            self._by_norm[_norm(loc.get("name"))] = slug
        # every base signature anywhere, and what it can be (for when we don't know where you are)
        bases: dict[int, set] = {}
        for loc in self.locations.values():
            for g in loc.get("groups", []):
                for d in g.get("deposits", []):
                    bases.setdefault(int(d["sig"]), set()).add((g["group"], _where_label(g["group"], d, loc)))
        self.bases = {k: sorted(v) for k, v in sorted(bases.items())}

    @property
    def version(self) -> str:
        return str(self.data.get("game_version") or "?")

    def refresh(self) -> bool:
        """Fetch the latest file from GitHub, at most once a day. True if a newer one was taken."""
        try:
            if self.cache.exists() and time.time() - self.cache.stat().st_mtime < REFRESH_S:
                return False
            req = urllib.request.Request(DATA_URL, headers={"User-Agent": "DataLink"})
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
            d = json.loads(raw.decode("utf-8"))
            if not isinstance(d.get("locations"), dict):
                return False
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            self.cache.write_bytes(raw)
            if self._key(d) > self._key(self.data):
                self.data = d
                self._index()
                log.info("mining data updated to %s", self.version)
                return True
        except Exception as e:  # noqa: BLE001 - offline etc.: the bundled data still works
            log.info("mining data refresh failed: %s", e)
        return False

    # ------------------------------------------------------------ places
    def place_for(self, dest: str | None) -> str | None:
        """A quantum destination from the log -> a location slug, e.g. LOC_RR_S2_L1 -> cru-l1,
        rs_ext_pyro2_l4 -> pyr2-l4, OOC_Stanton_2c_Yela -> yela. None if it's no mining location we know."""
        if not dest:
            return None
        m = re.search(r"RR_S(\d)_L(\d)", dest, re.I)
        if m and m.group(1) in LAGRANGE:
            slug = f"{LAGRANGE[m.group(1)]}-l{m.group(2)}"
            return slug if slug in self.locations else None
        m = re.search(r"pyro(\d)_l(\d)", dest, re.I)
        if m:
            slug = f"pyr{m.group(1)}-l{m.group(2)}"
            return slug if slug in self.locations else None
        m = re.match(r"OOC_[A-Za-z]+_\w+?_([A-Za-z]+)$", dest)
        if m and (slug := self._by_norm.get(_norm(m.group(1)))):
            return slug
        return self._by_norm.get(_norm(dest))

    def place_among(self, names: list[str]) -> str | None:
        """The innermost mining location in the game's list of place names, outermost first: ["Stanton", "Crusader", "CRU-L1
        Ambitious Dream Station"] -> cru-l1."""
        for n in reversed(names or []):
            if slug := self._by_norm.get(_norm(n)):
                return slug
            m = re.match(r"([A-Za-z]{3}\d?)[- ]L(\d)\b", n or "")
            if m and (slug := f"{m.group(1)}-l{m.group(2)}".lower()) in self.locations:
                return slug
        return None

    def place_info(self, slug: str | None) -> dict | None:
        loc = self.locations.get(slug or "")
        if not loc:
            return None
        return {"slug": slug, "name": loc.get("name"), "type": loc.get("type"), "parent": loc.get("parent"),
                "system": loc.get("system"), "groups": loc.get("groups", [])}

    def place_list(self) -> list[dict]:
        rows = [{"slug": s, "name": l.get("name"), "system": l.get("system"), "type": l.get("type")}
                for s, l in self.locations.items()]
        return sorted(rows, key=lambda r: (r["system"] or "", r["type"] != "Asteroid", r["name"] or ""))

    # ------------------------------------------------------------ signatures
    def decode(self, total: int, slug: str | None = None) -> list[dict]:
        """What a signature can be: [{label, group, sig, count, p, fits}], most likely first.

        At a known location every deposit that spawns there is weighed by its odds (group share x share within the
        group), and a rock count outside the deposit's cluster size counts much less. Without a location, every
        base signature that divides the number is listed, fewest rocks first."""
        if not total or total <= 0:
            return []
        loc = self.locations.get(slug or "")
        out: dict[tuple, dict] = {}
        if loc:
            for g in loc.get("groups", []):
                for d in g.get("deposits", []):
                    sig = int(d["sig"])
                    if total % sig or not 1 <= total // sig <= MAX_COUNT:
                        continue
                    n = total // sig
                    lo, hi = d.get("cluster") or (1, MAX_COUNT)
                    fits = lo <= n <= hi
                    w = (g.get("p") or 1) * (d.get("p") or 1) * (1.0 if fits else 0.1)
                    label = _deposit_label(g["group"], d)
                    key = (g["group"], label, sig)
                    if key in out:
                        out[key]["w"] += w
                        out[key]["fits"] |= fits
                    else:
                        out[key] = {"label": label, "group": g["group"], "sig": sig, "count": n, "w": w,
                                    "fits": fits, "rarity": d.get("rarity")}
            tot = sum(c["w"] for c in out.values()) or 1
            rows = sorted(out.values(), key=lambda c: -c["w"])
            for c in rows:
                c["p"] = round(100 * c.pop("w") / tot, 1)
            return rows
        rows = []
        for sig, kinds in self.bases.items():
            if total % sig == 0 and 1 <= total // sig <= MAX_COUNT:
                for group, label in kinds:
                    rows.append({"label": label, "group": group, "sig": sig, "count": total // sig, "p": None,
                                 "fits": True, "rarity": None})
        return sorted(rows, key=lambda c: (c["count"], c["group"]))

    def chart(self, slug: str | None, max_n: int = 8) -> list[dict]:
        """A signature chart for one location: each deposit, its base, and the totals for 1..max_n rocks."""
        loc = self.locations.get(slug or "")
        if not loc:
            return []
        rows, seen = [], set()
        for g in loc.get("groups", []):
            for d in g.get("deposits", []):
                label = _deposit_label(g["group"], d)
                if (label, d["sig"], d.get("ground")) in seen:
                    continue
                seen.add((label, d["sig"], d.get("ground")))
                lo, hi = d.get("cluster") or (1, 1)
                rows.append({"label": label, "group": g["group"], "sig": d["sig"], "rarity": d.get("rarity"),
                             "ground": d.get("ground"), "cluster": [lo, hi], "p": round((g.get("p") or 0) * (d.get("p") or 0) / 100, 2),
                             "sums": [d["sig"] * n for n in range(1, max_n + 1)]})
        return rows


    # ------------------------------------------------------------ ore finder
    def ores(self) -> list[str]:
        """Every ore that spawns anywhere (for the ore finder's picker)."""
        return sorted({o for ores in self.ores_by_group().values() for o in ores})

    def ores_by_group(self) -> dict[str, list[str]]:
        """The ores each kind of mining can find: {"Ship Mining": [...], "Vehicle Mining": [...], "FPS Mining": [...]}."""
        out: dict[str, set] = {}
        for loc in self.locations.values():
            for g in loc.get("groups", []):
                if g["group"] in FINDER_GROUPS:
                    out.setdefault(g["group"], set()).update(
                        c["ore"] for d in g.get("deposits", []) for c in d.get("comp", []) if c.get("ore"))
        known = {_norm(o) for ores in out.values() for o in ores}
        for ore, sp in SPECIAL_ORES.items():
            if _norm(ore) not in known:
                for g in sp["groups"]:
                    out.setdefault(g, set()).add(ore)
        return {k: sorted(out[k]) for k in FINDER_GROUPS if k in out}

    def find_ore(self, ore: str, group: str | None = None, limit: int = 120) -> list[dict]:
        """Where to go for an ore, best first: [{slug, name, system, type, parent, group, main, any, q, rocks}].
        main = % of that kind's rocks there that are mostly this ore (e.g. a Quantainium rock), any = % of rocks
        with at least some of it, q = the best quality it can have there, rocks = the deposits it's in,
        share = % of all signatures there that are this kind (ties go to the place with more of them).
        group: "Ship Mining", "Vehicle Mining" (ROC) or "FPS Mining" - None for all three.
        A belt is one row, however many bases are in it (they filled the list and pushed real places off the end)."""
        want = _norm(ore)
        rows = []
        inside = Counter(loc["belt"] for loc in self.locations.values() if loc.get("belt"))
        for slug, loc in self.locations.items():
            if loc.get("belt") in self.locations:
                continue
            for g in loc.get("groups", []):
                if g["group"] not in FINDER_GROUPS or (group and g["group"] != group):
                    continue
                r = self._ore_in(g, want)
                if r["any"]:
                    rows.append({"slug": slug, "name": loc.get("name"), "system": loc.get("system"), "type": loc.get("type"), "parent": loc.get("parent"),
                                 "share": g.get("p"),     # % of everything that spawns there that's this kind
                                 "bases": inside.get(slug, 0), **r})
        rows.sort(key=lambda r: (-r["main"], -r["any"], -(r["share"] or 0), -r["q"], r["name"] or ""))
        sp = next((v for k, v in SPECIAL_ORES.items() if _norm(k) == want), None)
        if sp and (not rows or sp.get("also")):      # a place without a spawn table (note=True: no numbers, not a place to pick)
            notes = [{"slug": None, "name": sp["where"], "system": sp["system"], "type": None, "parent": None, "group": g, "main": 0,
                      "any": 0, "q": 0, "share": None, "rocks": [], "note": True} for g in sp["groups"] if not group or g == group]
            return rows[:max(0, limit - len(notes))] + notes
        return rows[:limit]


    def find_ores(self, ores: list[str], group: str | None = None, limit: int = 60) -> dict:
        """Where to go for several ores in one session: {"rows": [...], "notes": [...]}, best place first.

        A row is a place: {slug, name, ..., "ores": {ore: {main, any, q, group, ground}}, "here", "by"}.
        here = how many of them have rocks of their own there, whatever you mine them with. by = [{kind, on, n, p}]: per kind of
        mining (and, on Nyx I, per kind of ground) how many of them, and the % of those rocks that are mostly one of them.
        The order: most ores, then those that are only in other rocks, then most of them with one tool, then the better odds."""
        want = {_norm(o): o for o in ores}
        rows, notes = [], []
        for slug, loc in self.locations.items():
            if loc.get("belt") in self.locations:
                continue
            got: dict[str, dict] = {}
            spots: dict[tuple, dict] = {}                # (kind, ground) -> {ore: % of the rocks mostly this ore}
            for g in loc.get("groups", []):
                if g["group"] not in FINDER_GROUPS or (group and g["group"] != group):
                    continue
                for o in want.values():
                    r = self._ore_in(g, _norm(o))
                    if r["any"] and (o not in got or (r["main"], r["any"]) > (got[o]["main"], got[o]["any"])):
                        got[o] = r
                for d in g.get("deposits", []):
                    o = want.get(_norm((d.get("comp") or [{}])[0].get("ore")))
                    if o:
                        s = spots.setdefault((g["group"], d.get("ground")), {})
                        s[o] = s.get(o, 0) + (d.get("p") or 0)
            if not got:
                continue
            by = [{"kind": k, "on": on, "n": len(s), "p": round(min(sum(s.values()), 100), 1)} for (k, on), s in spots.items()]
            by.sort(key=lambda x: (-x["n"], -x["p"]))
            rows.append({"slug": slug, "name": loc.get("name"), "system": loc.get("system"), "type": loc.get("type"), "parent": loc.get("parent"),
                         "ores": got, "here": sum(1 for x in got.values() if x["main"]), "by": by})
        rows.sort(key=lambda r: (-r["here"], -len(r["ores"]), -max((x["n"] for x in r["by"]), default=0),
                                 -sum(x["main"] for x in r["ores"].values()), r["name"] or ""))
        for o in want.values():
            notes += [{"ore": o, "name": r["name"], "system": r["system"], "group": r["group"]} for r in self.find_ore(o, group) if r.get("note")]
        return {"rows": rows[:limit], "notes": notes}

    @staticmethod
    def _ore_in(g: dict, want: str) -> dict:
        """One ore in one kind of mining at one place."""
        main = anyp = 0.0
        q, rocks, ground = 0, [], []
        for d in g.get("deposits", []):
            comp = [c for c in d.get("comp", []) if _norm(c.get("ore")) == want]
            if not comp:
                continue
            p = d.get("p") or 0
            first = _norm((d.get("comp") or [{}])[0].get("ore")) == want
            if d.get("ground"):              # Nyx I: the odds hold on one kind of ground, they don't add up
                anyp = max(anyp, p)
                if first:
                    main = max(main, p)
                    ground.append(d["ground"])
            else:
                anyp += p
                if first:
                    main += p
            q = max([q] + [int((c.get("q") or [0, 0])[-1]) for c in comp])
            rocks.append(d["name"])
        return {"main": round(main, 1), "any": round(min(anyp, 100), 1), "q": q, "group": g["group"],
                "rocks": sorted(set(rocks))[:6], "ground": " or ".join(dict.fromkeys(ground)) or None}


FINDER_GROUPS = ("Ship Mining", "Vehicle Mining", "FPS Mining")

# Rocks placed by hand in event caves and station asteroids, which no spawn table covers (the 5.0 files' slot presets:
# loot_caves_unoccupied_sand_stanton_orbageddon = Align & Mine, rockcracker = the Breaker Stations). Shown in the ore finder
# as a note instead of numbers. "also": shown below the places that have numbers too; the others only without any.
_HATHOR = ("Hathor Align & Mine caves on Daymar and Aberdeen: realign the orbital mining lasers to open the caves")
SPECIAL_ORES = {
    # rock classes MineableRock_FPS_Carinite(_small/_large) and a ROC-size rock (MineableRock_GroundVehicle_*)
    "Carinite": {"groups": ("FPS Mining", "Vehicle Mining"), "system": "Stanton", "where": _HATHOR},
    "Carinite (Pure)": {"groups": ("FPS Mining",), "system": "Stanton", "where": _HATHOR + " (small rocks only)"},
    # from the in-game Shubin mining contract text
    "Sadaryx": {"groups": ("FPS Mining",), "system": "Nyx", "also": True,
                "where": "Cave sections of the asteroids holding the QV Breaker Stations, Keeger Belt - outlaws may be there"},
    "Savrilium (Ore)": {"groups": ("Ship Mining",), "system": "Nyx", "also": True,
                        "where": "Large geode at the QV Breaker Stations, Keeger Belt: that one is always Savrilium"},
    "Jaclium (Ore)": {"groups": ("FPS Mining",), "system": "Stanton", "where": _HATHOR + " (small rocks)"},
    "Saldynium (Ore)": {"groups": ("FPS Mining",), "system": "Stanton", "where": _HATHOR + " (small rocks)"},
}
STANTON_BODIES = {"stanton", "hurston", "crusader", "arccorp", "microtech"}


def _system_of(loc: dict) -> str | None:
    parent = (loc.get("parent") or loc.get("name") or "").strip()
    low = parent.lower()
    if low in STANTON_BODIES:
        return "Stanton"
    if low.startswith("pyro"):
        return "Pyro"
    if low.startswith("nyx"):
        return "Nyx"
    return None


def _where_label(group: str, d: dict, loc: dict) -> str:
    """For when we don't know where you are: a rock with half the usual signature is only like that in one place (Nyx I)."""
    return _deposit_label(group, d) + (f", {loc.get('name')}" if d.get("half") else "")


def _deposit_label(group: str, d: dict) -> str:
    """Salvage has dozens of named debris pieces with the same signature: one label for them."""
    if group.lower().startswith("salvage"):
        return "Salvage debris" if int(d["sig"]) == 2000 else d["name"]
    return d["name"]


# ---------------------------------------------------------------------------------------------- OCR parsing
Line = tuple  # (text, x, y, width, height) - from OcrReader.lines_bgra

SIG_RE = re.compile(r"(?<![\d.,])(\d{1,3}[,.]\d{3})(?![\d]|[.,]\d)")
DIFFICULTY = ("EASY", "MEDIUM", "HARD", "EXTREME", "IMPOSSIBLE")


def fix_digits(s: str) -> str:
    """The HUD font's zero is slashed: the OCR reads it as ø, e, O or o. Inside numbers only."""
    s = re.sub(r"(?<![A-Za-z])([\døØeEOo])\.\s+(\d)", r"\1.\2", s)       # "e. 13" -> "e.13"
    return re.sub(r"(?<=[\d.,])[øØeEOo]|(?<![A-Za-z])[øØeEOo](?=[\d.,]*\d)", "0", s)


def num(s: str) -> float | None:
    m = re.search(r"\d+(?:[.,]\d+)?", fix_digits(s or ""))
    return float(m.group().replace(",", ".")) if m else None


def rows_of(lines: list[Line], tol: float = 0.6) -> list[tuple[int, str, list[Line]]]:
    """Group OCR lines into screen rows (same height on screen), each row's text left to right."""
    rows: list[list] = []
    for ln in sorted(lines, key=lambda l: l[2] + l[4] / 2):
        cy = ln[2] + ln[4] / 2
        if rows and abs(rows[-1][0] - cy) <= max(4.0, tol * ln[4]):
            rows[-1][1].append(ln)
        else:
            rows.append([cy, [ln]])
    out = []
    for cy, ls in rows:
        ls.sort(key=lambda l: l[1])
        out.append((int(cy), " ".join(l[0] for l in ls), ls))
    return out


def parse_signature(lines: list[Line], w: int, h: int, known=None) -> int | None:
    """The radar signature over a pinged cluster (e.g. '8,000'). Only numbers some deposit can make (known(n)),
    the one nearest the middle of the screen if there are several."""
    best = None
    for text, x, y, lw, lh in lines:
        for m in SIG_RE.finditer(fix_digits(text)):
            v = int(re.sub(r"[,.]", "", m.group(1)))
            if v < 1000 or (known and not known(v)):
                continue
            d = (x + lw / 2 - w / 2) ** 2 + (y + lh / 2 - h * 0.4) ** 2
            if best is None or d < best[0]:
                best = (d, v)
    return best[1] if best else None


def _ore_name(text: str, ores: list[str]) -> str | None:
    t = re.sub(r"[^A-Z() ]", "", text.upper()).strip()
    if not t:
        return None
    if re.search("NERT|MATERI", t):
        return "Inert Materials"
    m = difflib.get_close_matches(t, [o.upper() for o in ores], n=1, cutoff=0.72)
    if m:
        return next(o for o in ores if o.upper() == m[0])
    return None


COMP_RE = re.compile(r"^\W*([\d.,]+)\s*%?\s+(.+?)\s*(\d{1,4})?\s*$")


def results_anchor(lines: list[Line]) -> Line | None:
    """The word RESULTS over a scanned rock's panel, also when it's misread a little or joined to the title beside it.
    Its width is the measure for everything around it: letter heights come out differently in every read."""
    best = None
    for text, x, y, lw, lh in lines:
        for m in re.finditer(r"[A-Z0-9]{5,9}", text.upper()):
            r = difflib.SequenceMatcher(None, m.group(0), "RESULTS").ratio()
            if r >= 0.75 and (best is None or r > best[0]):
                each = lw / max(1, len(text))
                best = (r, ("RESULTS", int(x + each * m.start()), y, max(40, int(each * 7)), lh))
    return best[1] if best else None


def comp_score(comp: list[dict]) -> tuple:
    """How believable a composition is, lowest first: the shares add up to 100 % (the game cuts them off after two decimals, so
    a hair less; one misread digit already shows), then more rows, then more qualities."""
    off = abs(sum(c["pct"] for c in comp) - 99.98)
    return 0 if off < 0.045 else 1 if off <= 1.5 else 2, -len(comp), -sum(1 for c in comp if c.get("q"))


def _shares(r: dict) -> set:
    return {c["pct"] for c in r.get("comp") or [] if c.get("pct") is not None}


def same_rock(a: dict, b: dict) -> bool:
    """Two reads of one rock? By the shares: two decimals each, so two rocks hardly ever have one in common, and a read with
    a wrong digit still has the others. Pure rocks (100 %) are told apart by the digits of their mass."""
    sa, sb = (_shares(r) for r in (a, b))
    if not sa or not sb:
        return True                       # only part of the panel was read
    common = sa & sb
    if common - {100.0}:
        return True
    if common:
        x, y = (f"{r['mass']:g}" if r.get("mass") else "" for r in (a, b))
        return not x or not y or difflib.SequenceMatcher(None, x, y).ratio() >= 0.7
    # nothing in common: another rock, unless one of them is a scrap
    return any(len(s) < 2 and comp_score(r["comp"])[0] == 2 for s, r in ((sa, a), (sb, b)))


def _value(text: str, kind: str) -> float | None:
    """The number after a label's colon. "RES: +25% 99%" and "INST: -35% 457.07": the signed one is the laser's change,
    not the rock's value. A mass is a whole number, whatever specks are read into it."""
    val = fix_digits(re.split(r"[:,;]", text, maxsplit=1)[-1])
    if kind == "mass":
        digits = re.sub(r"\D", "", re.sub(r"\s\d$", "", val))         # a lone last digit is the panel's little arrow
        return float(digits) if digits else None
    found = re.findall(r"(?<![\d.,+\-•*])(\d+(?:[.,]\d+)?)(\s*[%*])?(?![\d.,])", val)
    vals = [float(n.replace(",", ".")) for n, p in found if (kind == "res" or not p and re.search(r"[.,]\d\d$", n))]
    return vals[-1] if vals and (kind == "inst" or vals[-1] <= 100) else None


Q_DIGITS = str.maketrans("SILOØEBG", "51100086")


def _results_column(panel: list[Line], ores: list[str]) -> dict:
    out: dict = {"rock": None, "mass": None, "res": None, "inst": None, "difficulty": None, "scu": None, "comp": []}
    for _cy, text, _ls in rows_of(panel):
        up = fix_digits(text.upper())
        if re.match(r"^\W*[A-Z]ASS\b", up):              # MASS (also read as NASS, HASS)
            out["mass"] = _value(up, "mass")
        elif re.match(r"^\W*R[E3]S\b", up):
            out["res"] = _value(up, "res")
        elif re.match(r"^\W*[I1L]NST", up):
            out["inst"] = _value(up, "inst")
        elif any(d in up for d in DIFFICULTY) and len(up) < 24:
            out["difficulty"] = next(d for d in DIFFICULTY if d in up).title()
        elif re.match(r"^\W*COMP", up):
            m = re.search(r"([\d.,]+)\s*SCU", up)
            out["scu"] = num(m.group(1)) if m else None
        else:
            # a quality like "5S3" or "SS3": letters that look like digits, only in a last word of three
            up = re.sub(r"(?<=\s)(?=[A-ZØ]*\d)[\dSILOØEBG]{3}$", lambda m: m.group(0).translate(Q_DIGITS), up.rstrip())
            if (m := COMP_RE.match(up)) and "%" in up:
                ore = _ore_name(m.group(2), ores)
                pct = num(m.group(1))
                if ore and pct is not None and pct <= 100:
                    q = int(m.group(3)) if m.group(3) and ore != "Inert Materials" else None
                    out["comp"].append({"pct": pct, "ore": ore, "q": q if q is None or q <= 1000 else None})
            elif out["rock"] is None and not out["comp"] and (ore := _ore_name(up, ores)):
                out["rock"] = ore
    return out


def parse_results(lines: list[Line], ores: list[str]) -> dict | None:
    """The RESULTS panel of a scanned rock (anchored on the word RESULTS). None if it isn't on screen. The composition is
    under it, or since 5.0 in a COMP. panel to its right with a copy further down: the columns are read one by one,
    since their rows are at the same height."""
    anchor = results_anchor(lines)
    if not anchor:
        return None
    ax, ay, aw, ah = anchor[1:]
    unit = aw / 5.2                           # about one letter's height
    near = [l for l in lines if ay - unit * 2 < l[2] < ay + unit * 27 and ax - unit * 2 < l[1] < ax + unit * 48]
    split = ax + unit * 18                    # one panel is never wider than this
    comp = next((l for l in near if l[1] > ax + unit * 12 and l[2] < ay + unit * 3 and re.match(r"\W*COMP", l[0], re.I)), None)
    if comp:
        split = comp[1] - unit * 3
    out = _results_column([l for l in near if l[1] < split and l[2] > ay + ah * 0.5], ores)
    side = _results_column([l for l in near if split <= l[1] < split + unit * 27], ores)
    out["scu"] = out["scu"] if out["scu"] is not None else side["scu"]
    # both copies are kept for the vote on the qualities (RockVotes)
    out["comps"] = [c for c in (out["comp"], side["comp"]) if c]
    out["comp"] = min(out["comp"], side["comp"], key=comp_score)
    if out["rock"] is None and out["comp"]:
        main = max((c for c in out["comp"] if c["ore"] != "Inert Materials"), key=lambda c: c["pct"], default=None)
        out["rock"] = main["ore"] if main else None
    return out if (out["mass"] or out["comp"]) else None


def _most(votes) -> float | None:
    """The value read most often; with a tie the longer one, since the thin 1 and the slashed 0 get dropped, never added."""
    n = Counter(v for v in votes if v is not None)
    return max(n, key=lambda v: (n[v], len(f"{v:g}"))) if n else None


def _mass(votes) -> float | None:
    """The mass (or quality) read most often. A digit gets lost in a read, but none is made up: 766 and 7097 also speak for 3766 and 70197,
    if those were read often enough themselves."""
    n = Counter(v for v in votes if v is not None)
    total = sum(n.values())

    def part(a: str, b: str) -> bool:
        rest = iter(b)
        return len(a) < len(b) and all(ch in rest for ch in a)

    def score(v):
        own = f"{v:g}" if v < 1e6 else str(int(v))
        return (n[v] + (sum(k for x, k in n.items() if part(f"{x:g}", own)) if n[v] * 6 >= total else 0), len(own))
    return max(n, key=score) if n else None


class RockVotes:
    """Puts all reads of one rock together: the same frame read in different ways, and the frames after it, for as long as you
    look at it. Each value is what most reads say. Another rock has to show in two frames in a row before it counts."""
    KEEP, READS = 600.0, 400

    def __init__(self):
        self.reads: list[dict] = []
        self.other: list[dict] = []       # what may be the next rock, from the last frame
        self.count = 0                    # frames of this rock so far
        self.t = 0.0

    def add(self, reads: list[dict | None], now: float | None = None) -> dict | None:
        now = time.time() if now is None else now
        reads = [r for r in reads if r]
        if not reads:
            return None
        frame = {"mass": _mass(r["mass"] for r in reads), "comp": min((r["comp"] for r in reads), key=comp_score)}
        if not self.reads or now - self.t > self.KEEP:
            self.reads, self.other, self.count = [], [], 0
        elif not same_rock(frame, self._sum(self.reads)):
            if not self.other or not same_rock(frame, self._sum(self.other)):
                self.other = reads
                return self.now(reads=[])
            self.reads, self.other, self.count = self.other, [], 1
        else:
            self.other = []
        self.t = now
        self.count += 1
        self.reads = (self.reads + reads)[-self.READS:]
        return self.now(reads)

    def sure(self) -> bool:
        """Enough to note the rock: its shares add up, or it was seen often enough that they won't get better."""
        comp = self._sum(self.reads)["comp"]
        return bool(comp) and any(c["ore"] != "Inert Materials" for c in comp) and (comp_score(comp)[0] < 2 or self.count >= 8 and len(comp) > 1)

    @staticmethod
    def _sum(reads: list[dict]) -> dict:
        comps = [c for r in reads for c in r["comps"]]
        top = min((comp_score(c)[:2] for c in comps), default=None)
        n = Counter(tuple((c["ore"], c["pct"]) for c in comp) for comp in comps if comp_score(comp)[:2] == top)
        rows = [c for comp in comps for c in comp if c["q"]]
        return {"mass": _mass(r["mass"] for r in reads),
                "comp": [{"pct": p, "ore": o, "q": _mass(x["q"] for x in rows if (x["ore"], x["pct"]) == (o, p))}
                         for o, p in (n.most_common(1)[0][0] if n else ())]}

    def now(self, reads: list[dict]) -> dict:
        out = {**self._sum(self.reads), "scu": _most(r["scu"] for r in self.reads)}
        # the laser and its modules change these two while you aim: what the newest reads say
        for k in ("res", "inst"):
            v = _most(r[k] for r in reads)
            out[k] = v if v is not None else next((r[k] for r in reversed(self.reads) if r[k] is not None), None)
        for k in ("rock", "difficulty"):
            n = Counter(r[k] for r in self.reads if r[k])
            out[k] = n.most_common(1)[0][0] if n else None
        return {k: out[k] for k in ("rock", "mass", "res", "inst", "difficulty", "scu", "comp")}


CARGO_ROWS = 40    # the most cargo rows read under the CARGO line
CARGO_RE = re.compile(r"CARGO\s+([\d.,øeO]+)\s*[/1lI|\\]\s*([\d.,øeO]+)\s*SCU", re.I)


def cargo_anchor(lines: list[Line]):
    """The "CARGO 2.53 / 32.00 SCU" line: (match, x, y, width, height), or None. Only from the word CARGO
    rightwards: the mining laser's name sits at the same height on the left and must not be joined to it."""
    for _cy, _text, ls in rows_of(lines):
        start = next((l for l in ls if "CARGO" in l[0].upper()), None)
        if not start:
            continue
        part = [l for l in ls if start[1] <= l[1] <= start[1] + max(start[4], 8) * 25]
        if (m := CARGO_RE.search(fix_digits(" ".join(l[0][l[0].upper().find("CARGO"):] if l is start else l[0]
                                                      for l in part)))):
            x0, y0 = start[1], min(l[2] for l in part)
            return m, x0, y0, max(l[1] + l[3] for l in part) - x0, max(l[4] for l in part)
    return None


def parse_cargo(lines: list[Line], ores: list[str]) -> dict | None:
    """The CARGO panel of a mining ship: 'CARGO 2.53 / 32.00 SCU' and the ore rows under it."""
    anchor = cargo_anchor(lines)
    if not anchor:
        return None
    m = anchor[0]
    ax, ay, aw, ah = anchor[1:]
    unit = max(ah, 8)
    out = {"used": num(m.group(1)), "capacity": num(m.group(2)), "items": []}
    # The list can be long (a trip collects whatever it finds): follow it down until it ends - a gap of more
    # than ~3 rows - up to CARGO_ROWS rows.
    below = [l for l in lines if ay + ah < l[2] < ay + unit * 2.2 * CARGO_ROWS and ax - unit * 2 < l[1] < ax + aw + unit * 2]
    rows, last_y = [], ay
    for cy, text, ls in rows_of(below):
        if cy - last_y > unit * (7 if not rows else 4):     # the fill bar sits between the CARGO line and row 1
            break
        rows.append((cy, text, ls))
        last_y = cy
    for _cy, text, _ls in rows:
        up = re.sub(r"([0-9ØOEIL|B][.,])\s+(?=[0-9ØOEIL|B])", r"\1", text.upper())     # "E. 13" -> "E.13"
        sm = SCU_RE.search(up)
        if not sm:
            continue
        name_part = fix_digits(up[:sm.start()])
        qm = re.search(r"\s(\d{1,4})\s*$", name_part)
        ore = _ore_name(name_part[:qm.start()] if qm else name_part, ores)
        if ore:
            # the quality sits in a small red box that reads badly: only a believable 3-4 digit number counts
            q = int(qm.group(1)) if qm and ore != "Inert Materials" else None
            out["items"].append({"ore": ore, "q": q if q is not None and 100 <= q <= 1000 else None,
                                 "scu": float(sm.group(1).translate(SCU_DIGITS).replace(",", "."))})
    return out


# The amount before "SCU": the HUD's slashed zero and thin 1 / 8 read as Ø, O, E, I, L, |, B.
SCU_RE = re.compile(r"(?:(?<=\s)|^)([0-9ØOEIL|B]+[.,][0-9ØOEIL|B]+)\s*SCU")
SCU_DIGITS = str.maketrans("ØOEIL|B", "0001118")


def merge_cargo(a: dict, b: dict | None) -> dict:
    """Two reads of the cargo panel (as captured, and enlarged): every ore either read found, the amount from the
    first read that has it (each read misses a different row now and then)."""
    if not b:
        return a
    seen = {i["ore"]: i for i in a["items"]}
    for i in b["items"]:
        if i["ore"] not in seen:
            seen[i["ore"]] = i
        elif seen[i["ore"]].get("q") is None and i.get("q") is not None:
            seen[i["ore"]] = {**seen[i["ore"]], "q": i["q"]}
    return {**a, "items": list(seen.values())}


# ---------------------------------------------------------------------------------------------- the ledger
class MiningLedger:
    """mining.json in the app's data folder:
    - `scans`: the rocks YOU scanned (where, what), newest last;
    - `group`: the group mining log - your own and your group's records, each {id, player, e: "scan" | "haul", ...}:
      "scan" = someone found a rock (rock, mass, SCU, composition), "haul" = how much they mined (SCU per ore) from
      one rock. Shared through the group's encrypted messages (see docs/mining.md), de-duplicated by id."""
    MAX = 2000
    MAX_GROUP = 5000

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.scans: list[dict] = self.fold(raw.get("scans", []))
            if len(self.scans) < len(raw.get("scans", [])):          # keep what was there, once
                old = path.with_name("mining-before-merge.json")
                if not old.exists():
                    old.write_text(json.dumps(raw), encoding="utf-8")
            self.group: list[dict] = raw.get("group", [])
        except (OSError, ValueError, AttributeError):
            self.scans, self.group = [], []
        self._ids = {r.get("id") for r in self.group}
        self.on_scan = lambda scan: None          # a rock you scanned: noted on your planet map (features.py)

    SAME_S = 1800.0        # s - the same rock within this long is the same scan

    def add_scan(self, scan: dict) -> bool:
        """A rock you scanned. One you scanned before (looked at again, or read better by now) updates its entry instead: False."""
        with self.lock:
            t = ts_epoch(scan.get("ts") or "")
            for i in range(len(self.scans) - 1, max(-1, len(self.scans) - 25), -1):
                old = self.scans[i]
                if not 0 <= t - ts_epoch(old.get("ts") or "") <= self.SAME_S:
                    break
                if old.get("place") == scan.get("place") and (
                        same_rock(old, scan) if _shares(old) and _shares(scan)
                        else (old.get("rock"), old.get("mass")) == (scan.get("rock"), scan.get("mass"))):
                    if scan.get("reads", 1) >= old.get("reads", 1):
                        new = {**scan, "ts": old["ts"], **({"sig": old["sig"]} if old.get("sig") else {})}
                        if {**new, "reads": 0, "res": 0, "inst": 0} != {**old, "reads": 0, "res": 0, "inst": 0}:
                            self.scans[i] = new
                            self._save()
                    return False
            self.scans.append(scan)
            del self.scans[:-self.MAX]
            self._save()
            self.on_scan(scan)
            return True

    @classmethod
    def fold(cls, scans: list[dict]) -> list[dict]:
        """Before 0.30.0 one rock could be noted many times, once for each way its mass was misread. Those become one."""
        out: list[list[dict]] = []
        for s in scans:
            t = ts_epoch(s.get("ts") or "")
            hit = next((g for g in reversed(out[-8:]) if _shares(s) and _shares(g[0]) and g[0].get("place") == s.get("place")
                        and 0 <= t - ts_epoch(g[-1].get("ts") or "") <= 180 and same_rock(g[0], s)), None)
            if hit:
                hit.append(s)
            else:
                out.append([s])
        done = []
        for g in out:
            if len(g) == 1:
                done.append(g[0])
                continue
            r = RockVotes._sum([{"mass": s.get("mass"), "comps": [s["comp"]]} for s in g])
            best = min(g, key=lambda s: comp_score(s["comp"]))
            done.append({**best, "ts": g[0]["ts"], **r, "scu": _most(s.get("scu") for s in g)})
        return done

    def add_group(self, rec: dict) -> bool:
        """A group mining record (yours or a member's). False if it's already there (re-sends, other relays)."""
        with self.lock:
            if not rec.get("id") or rec["id"] in self._ids:
                return False
            self.group.append(rec)
            self.group.sort(key=lambda r: r.get("ts") or "")
            if len(self.group) > self.MAX_GROUP:
                del self.group[:-self.MAX_GROUP]
                self._ids = {r.get("id") for r in self.group}
            self._ids.add(rec["id"])
            self._save()
            return True

    def own_group(self, player: str, since_ts: str) -> list[dict]:
        """Your own group records since a time (what gets re-sent so the group's tallies agree)."""
        with self.lock:
            return [r for r in self.group if r.get("player") == player and (r.get("ts") or "") >= since_ts]

    def _save(self):
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"scans": self.scans, "group": self.group}, separators=(",", ":")),
                           encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            log.exception("saving mining.json failed")

    def recent(self, n: int = 30) -> list[dict]:
        with self.lock:
            return self.scans[-n:][::-1]

    def tally(self, place: str | None) -> list[dict]:
        """What the rocks you scanned at a place were: [{ore, rocks, avg_q}] most first."""
        with self.lock:
            rows = [s for s in self.scans if place and s.get("place") == place and s.get("rock")]
        c = Counter(s["rock"] for s in rows)
        out = []
        for ore, n in c.most_common():
            qs = [x["q"] for s in rows if s["rock"] == ore for x in s.get("comp", []) if x["ore"] == ore and x.get("q")]
            out.append({"ore": ore, "rocks": n, "avg_q": round(sum(qs) / len(qs)) if qs else None})
        return out

    def group_tally(self, since_ts: str, min_q: int = 700) -> dict:
        """The group's running tally since a time: per player the SCU mined (per ore) and the high-quality rocks
        (an ore of quality min_q or better, the Mining tab's cutoff) with the SCU they actually got from them, the group's totals, and the newest
        high-quality rocks for the log."""
        recs = self._since(since_ts)
        players: dict[str, dict] = {}
        ores: Counter = Counter()
        for r in recs:
            if r.get("e") != "haul":
                continue                    # "scan" records from early 0.17.5 test builds: not counted
            p = players.setdefault(r.get("player") or "?", {"player": r.get("player") or "?", "rocks": 0, "scu": 0.0,
                                                            "hq_scu": 0.0, "ores": Counter(), "found": Counter()})
            for ore, scu in (r.get("ores") or {}).items():
                p["ores"][ore] += scu
                ores[ore] += scu
            p["scu"] += float(r.get("scu") or 0)
            if is_hq(r, min_q):
                p["rocks"] += 1
                p["hq_scu"] += float(r.get("hq_scu") or 0)
                p["found"][r.get("hq_ore") or "?"] += 1
        rows = []
        for p in sorted(players.values(), key=lambda p: (-p["scu"], -p["rocks"])):
            rows.append({"player": p["player"], "rocks": p["rocks"], "scu": round(p["scu"], 2),
                         "hq_scu": round(p["hq_scu"], 2), "ores": {k: round(v, 2) for k, v in p["ores"].most_common()},
                         "found": dict(p["found"].most_common())})
        hq = [r for r in recs if r.get("e") == "haul" and is_hq(r, min_q)]
        return {"since": since_ts, "players": rows, "ores": {k: round(v, 2) for k, v in ores.most_common()},
                "scu": round(sum(ores.values()), 2), "rocks": len(hq),
                "hq_scu": round(sum(float(r.get("hq_scu") or 0) for r in hq), 2),
                "log": hq[-40:][::-1], "count": len(hq), "min_q": min_q}

    def _since(self, since_ts: str) -> list[dict]:
        with self.lock:
            return [r for r in self.group if (r.get("ts") or "") >= since_ts]

    def group_csv(self, since_ts: str, min_q: int = 700) -> str:
        """The group's high-quality rocks since a time as CSV, for your records: who, where, the rock, its best
        ore and quality, and the SCU they actually got (of that ore, and in all)."""
        out = ["time,player,location,rock,best ore,quality,scu of best ore,scu from rock,mined"]
        for r in self._since(since_ts):
            if r.get("e") != "haul" or not is_hq(r, min_q):
                continue
            cells = [r.get("ts") or "", r.get("player") or "", r.get("place_name") or r.get("place") or "",
                     r.get("rock") or "", r.get("hq_ore") or "", r.get("q") or "", r.get("hq_scu") or 0,
                     r.get("scu") or "", "; ".join(f"{k} {v}" for k, v in (r.get("ores") or {}).items())]
            out.append(",".join('"' + str(c).replace('"', "'") + '"' for c in cells))
        return "\n".join(out) + "\n"


def is_hq(rec: dict, min_q: int) -> bool:
    """A mined rock with an ore of at least this quality (the cutoff is each player's own setting)."""
    return rec.get("q") is not None and rec.get("hq_ore") is not None and rec["q"] >= min_q


def clean_record(p: dict, player: str) -> dict | None:
    """A group member's mining record, checked and trimmed (it came over the network)."""
    def s(v, n=60):
        return str(v)[:n] if isinstance(v, (str, int, float)) and v != "" else None

    def f(v):
        try:
            x = float(v)
            return x if 0 <= x < 1e7 else None
        except (TypeError, ValueError):
            return None
    e = p.get("e")
    if e not in ("scan", "haul") or not s(p.get("id"), 80) or not s(p.get("ts"), 30):
        return None
    rec = {"id": s(p["id"], 80), "player": player[:60], "e": e, "ts": s(p["ts"], 30), "place": s(p.get("place")),
           "place_name": s(p.get("place_name")), "rock": s(p.get("rock")), "scu": f(p.get("scu"))}
    if e == "scan":
        rec["mass"] = f(p.get("mass"))
        rec["sig"] = f(p.get("sig"))
        rec["comp"] = [[s(c[0]), f(c[1]), f(c[2]) if len(c) > 2 else None]
                       for c in (p.get("comp") or [])[:8] if isinstance(c, (list, tuple)) and c and s(c[0])]
    else:
        rec["scan"] = s(p.get("scan"), 80)
        rec["mass"] = f(p.get("mass"))
        q = f(p.get("q"))
        if q is not None and q <= 1000 and s(p.get("hq_ore")):
            rec.update(q=int(q), hq_ore=s(p.get("hq_ore")), hq=q >= HQ_QUALITY, hq_scu=f(p.get("hq_scu")) or 0.0)
        ores = p.get("ores") if isinstance(p.get("ores"), dict) else {}
        rec["ores"] = {s(k): f(v) for k, v in list(ores.items())[:10] if s(k) and f(v) is not None}
    return rec


HQ_QUALITY = 700      # a rock with an ore of this quality or better is "high quality" (the group's rock log)


class HaulTracker:
    """Works out how much you mined from each rock: increases of the CARGO panel's total after a rock scan.
    A haul is closed (and shared) when you scan the next rock or the cargo hasn't grown for QUIET seconds.
    A smaller total means you unloaded or jettisoned: that only resets the baseline."""
    QUIET = 30.0

    def __init__(self):
        self.prev: dict | None = None       # the last cargo reading {used, items}
        self.known: dict[str, float] = {}   # ore -> the last known SCU of it in the hold
        self.open: dict | None = None       # {scan, rock, place, place_name, scu, ores, last}

    def rock(self, scan_rec: dict | None) -> dict | None:
        """A new rock was scanned: close the haul of the one before. Returns the closed haul, if any."""
        done = self.close()
        self.open = {"scan": scan_rec.get("id"), "rock": scan_rec.get("rock"), "place": scan_rec.get("place"),
                     "place_name": scan_rec.get("place_name"), "mass": scan_rec.get("mass"),
                     "comp": scan_rec.get("comp") or [], "scu": 0.0, "ores": Counter(),
                     "last": time.time()} if scan_rec else None
        return done

    def better(self, res: dict):
        """More reads of the rock in hand: its mass and qualities as they are now known."""
        if self.open and self.open.get("comp") and same_rock(res, {"mass": self.open.get("mass"),
                                                                  "comp": [{"pct": c[1]} for c in self.open["comp"]]}):
            self.open["mass"], self.open["comp"] = res["mass"], [[c["ore"], c["pct"], c["q"]] for c in res["comp"]]

    def cargo(self, cargo: dict, now: float | None = None):
        now = time.time() if now is None else now
        prev, self.prev = self.prev, cargo
        # The last known amount of each ore. A row one read missed keeps its amount, so it isn't counted as
        # freshly mined when the next read gets it again. Unloading (the total shrinks) starts over.
        if not prev or cargo.get("used") is None or prev.get("used") is None or cargo["used"] < prev["used"] - 0.005:
            self.known = {i["ore"]: i["scu"] or 0 for i in cargo.get("items", [])}
            return
        grew = cargo["used"] - prev["used"]
        if grew > (cargo.get("capacity") or 1e6):
            self.prev = prev                # a misread: keep the reading before it
            return
        before = dict(self.known)
        for i in cargo.get("items", []):
            self.known[i["ore"]] = max(self.known.get(i["ore"], 0), i["scu"] or 0)
        if grew <= 0.005:
            return                          # nothing new
        if self.open is None:
            self.open = {"scan": None, "rock": None, "place": None, "place_name": None, "scu": 0.0,
                         "ores": Counter(), "last": now}
        self.open["scu"] += grew
        for i in cargo.get("items", []):
            d = (i["scu"] or 0) - before.get(i["ore"], 0)
            if 0 < d <= grew + 0.05:
                self.open["ores"][i["ore"]] += d
        self.open["last"] = now

    def due(self, now: float | None = None) -> dict | None:
        """The open haul, closed, once the cargo stopped growing."""
        now = time.time() if now is None else now
        if self.open and self.open["scu"] > 0 and now - self.open["last"] > self.QUIET:
            return self.close()
        return None

    def close(self) -> dict | None:
        h, self.open = self.open, None
        if not h or h["scu"] <= 0.005:
            return None
        ores = {k: round(v, 2) for k, v in h["ores"].items() if v > 0.005}
        rec = {"e": "haul", "scan": h["scan"], "rock": h["rock"], "place": h["place"], "place_name": h["place_name"],
               "mass": h.get("mass"), "scu": round(h["scu"], 2), "ores": ores}
        # The rock's best quality (from its scan): 700+ makes it a high-quality rock for the group's log.
        best = max((c for c in h.get("comp") or [] if c[0] != "Inert Materials" and c[2] is not None),
                   key=lambda c: c[2], default=None)
        if best:
            rec.update(q=int(best[2]), hq_ore=best[0], hq=best[2] >= HQ_QUALITY, hq_scu=ores.get(best[0], 0.0))
        return rec


# ---------------------------------------------------------------------------------------------- the reader
REGION = (0.15, 0.10, 0.85, 0.92)   # the middle of the screen: signatures, the RESULTS and CARGO panels


class MiningReader(threading.Thread):
    """Reads the middle of the screen while the dashboard's Mining tab is open and the game is in front, as often as it
    can without hurting the game: a pause of EVERY s between reads. Not at all with the tab closed. Each read is one OCR pass of that area (~0.1 s); a RESULTS panel found is read
    again from an enlarged copy, which reads the small composition rows better."""
    EVERY, IDLE_AFTER = 0.4, 60.0
    SIG_KEEP = 600.0       # s a signature stays "the last ping" on the dashboard

    def __init__(self, stop: threading.Event, enabled, data: MiningData, ledger: MiningLedger, place, on_change,
                 player=lambda: None, share=lambda rec: None, wanted=lambda: True):
        super().__init__(name="MiningReader", daemon=True)
        self.stop_event = stop
        self.enabled = enabled
        self.data = data
        self.ledger = ledger
        self.place = place           # () -> location slug or None
        self.on_change = on_change
        self.player = player         # () -> your handle (None before login)
        self.share = share           # (record) -> hand a group mining record to the group (AppState outbox)
        self.wanted = wanted         # () -> is the Mining tab open?
        self.haul = HaulTracker()
        self.signature: dict | None = None     # {value, ts, place}
        self.results: dict | None = None       # the RESULTS panel last read
        self.cargo: dict | None = None
        self.reads = 0
        ok, why = available()
        self._ok = ok
        self.status = why if not ok else "idle"
        self._cand: dict = {}
        self._votes = RockVotes()

    def _ores(self) -> list[str]:
        names = set()
        for loc in self.data.locations.values():
            for g in loc.get("groups", []):
                for d in g.get("deposits", []):
                    for c in d.get("comp", []):
                        names.add(c["ore"])
        return sorted(names) or ["Titanium (Ore)"]

    def _confirmed(self, kind: str, value) -> bool:
        """The same reading twice in a row (a misread rarely repeats exactly)."""
        prev = self._cand.get(kind)
        self._cand[kind] = value
        return prev == value

    def run(self):
        if not self._ok:
            return
        threading.Thread(target=self._refresh, name="MiningData", daemon=True).start()
        try:
            ocr = OcrReader()
        except Exception as e:  # pragma: no cover
            self.status = f"OCR unavailable: {e}"
            return
        if not ocr.engine:
            self.status = "no OCR language installed in Windows"
            return
        ores = self._ores()
        known = lambda v: any(v % b == 0 and v // b <= MAX_COUNT for b in self.data.bases)  # noqa: E731
        sct, last_seen = None, 0.0
        while not self.stop_event.wait(self.EVERY):
            if (done := self.haul.due()):            # also while the game is in the background
                self._emit(done)
                self.on_change()
            # Reading a 4K screen costs ~0.13 s of a CPU core and a screen grab: only while you want it.
            pause = ("off" if not self.enabled() else "paused, the Mining tab is closed" if not self.wanted()
                     else "waiting for the game to be in front" if not game_is_foreground() else "")
            if pause:
                self._cand.clear()                   # "twice in a row" means twice without a break
                self._say(pause)
                continue
            win = find_game_window()
            if not win:
                continue
            try:
                if sct is None:
                    sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
                raw, w, h = self._grab(sct, win, REGION)
                lines = ocr.lines_bgra(raw, w, h)
                self.reads += 1
                changed, seen = False, False
                sig = parse_signature(lines, w, h, known)
                if sig:
                    seen = True
                    if self._confirmed("sig", sig) and (not self.signature or self.signature["value"] != sig
                                                        or time.time() - self.signature["t"] > 30):
                        self.signature = {"value": sig, "ts": now_iso(), "t": time.time(), "place": self.place()}
                        changed = True
                res = self._votes.add([parse_results(lines, ores), *self._reread_results(ocr, raw, w, h, lines, ores)])
                if res:
                    seen = True
                    key = (res["rock"], res["mass"], len(res["comp"]))
                    if self._confirmed("res", key) and res != self.results:
                        self.results = res
                        if res["rock"] and res["mass"] and self._votes.sure():
                            scan = {"ts": now_iso(), "place": self.place(), **res}
                            if self.signature and time.time() - self.signature["t"] < 300:
                                scan["sig"] = self.signature["value"]
                            scan["reads"] = self._votes.count
                            if not self.ledger.add_scan(scan):
                                self.haul.better(res)
                            else:
                                log.info("rock scanned: %s %s", res["rock"], res["mass"])
                                # Not shared yet: the group hears about a rock once it's mined, and only a
                                # high-quality one makes the rock log (HaulTracker.close).
                                rock = {"id": f"rock-{scan['ts']}", "place": scan["place"], "rock": res["rock"],
                                        "mass": res["mass"], "comp": [[c["ore"], c["pct"], c["q"]] for c in res["comp"]],
                                        "place_name": (self.data.place_info(scan["place"]) or {}).get("name")}
                                done = self.haul.rock(rock)
                                if done:
                                    self._emit(done)
                        changed = True
                cargo = parse_cargo(lines, ores)
                if cargo and cargo["items"]:
                    cargo = merge_cargo(cargo, self._reread_cargo(ocr, raw, w, h, lines, ores))
                if cargo:
                    seen = True
                    if self._confirmed("cargo", json.dumps(cargo)) and                             cargo != {k: v for k, v in (self.cargo or {}).items() if k != "ts"}:
                        self.cargo = {**cargo, "ts": now_iso()}
                        self.haul.cargo(cargo)
                        changed = True
                if (done := self.haul.due()):
                    self._emit(done)
                    changed = True
                if seen:
                    last_seen = time.time()
                idle = time.time() - last_seen > self.IDLE_AFTER
                self._say("watching" if idle else "reading your mining HUD")
                if changed:
                    self.on_change()
            except Exception:
                log.exception("mining read failed")
                sct = None

    def _say(self, status: str):
        """The status line on the Mining tab: pushed when it changes."""
        if status != self.status:
            self.status = status
            self.on_change()

    def _emit(self, rec: dict) -> dict:
        """One group mining record of yours: kept in the group log and handed to the group."""
        me = self.player() or "you"
        ts = now_iso()
        rec = {**rec, "id": f"{me}-{rec['e']}-{ts}", "ts": ts,
               "place_name": (self.data.place_info(rec.get("place")) or {}).get("name")}
        self.ledger.add_group({**rec, "player": me})
        try:
            self.share({"k": "mine", **rec})
        except Exception:  # noqa: BLE001 - sharing must never stop the reader
            log.exception("sharing a mining record failed")
        return rec

    @staticmethod
    def _enlarged(ocr, raw, w, h, x0, y0, cw, ch, scale: int = 2, bright: bool = False) -> list[Line]:
        """OCR one area again from an enlarged, high-contrast copy; the boxes come back in the frame's pixels.
        bright: the strongest of red, green and blue instead of grey, so red text on a blue sky keeps its thin strokes."""
        x0, y0 = max(0, int(x0)), max(0, int(y0))
        img, cw, ch = crop(raw, w, h, x0, y0, int(cw), int(ch))
        if bright:
            top = bytes(map(max, img[0::4], img[1::4], img[2::4]))
            img = bytearray(img)
            img[0::4] = img[1::4] = img[2::4] = top
            img = bytes(img)
        big, bw, bh = prep(img, cw, ch, light_text=True, scale=scale)
        pad = 40
        return [(t, (x - pad) // scale + x0, (y - pad) // scale + y0, lw // scale, lh // scale)
                for t, x, y, lw, lh in ocr.lines_bgra(big, bw, bh)]

    def _reread_results(self, ocr, raw, w, h, lines, ores) -> list[dict | None]:
        """The RESULTS panel read again in three ways; each gets something the others miss (RockVotes adds them up)."""
        a = results_anchor(lines)
        if not a:
            return []
        ax, ay, k = a[1], a[2], a[3]
        if any("NO DATA" in l[0].upper() and abs(l[1] - ax) < k and 0 < l[2] - ay < k * 2 for l in lines):
            return []
        out = []
        for x, y, cw, ch, scale in ((ax - k * .3, ay + k * .42, k * 4.1, k * 2.15, 2), (ax - k * .3, ay + k * .42, k * 4.1, k * 2.15, 3),
                                    (ax - k * .3, ay - k * .4, k * 9, k * 5.5, 2)):
            part = self._enlarged(ocr, raw, w, h, x, y, cw, ch, scale, bright=True)
            out.append(parse_results([a, *(l for l in part if not results_anchor([l]))], ores))
        return out


    def _reread_cargo(self, ocr, raw, w, h, lines, ores) -> dict | None:
        anchor = cargo_anchor(lines)
        if not anchor:
            return None
        _m, ax, ay, aw, ah = anchor
        unit = max(ah, 8)
        return parse_cargo(self._enlarged(ocr, raw, w, h, ax - unit * 2, ay - unit, aw + unit * 4,
                                          min(h - ay + unit, unit * 2.2 * CARGO_ROWS)), ores)

    def _refresh(self):
        if self.data.refresh():
            self.on_change()

    @staticmethod
    def _grab(sct, win: dict, frac: tuple) -> tuple[bytes, int, int]:
        x, y, cw, ch = region_of(frac, win["width"], win["height"])
        img = sct.grab({"left": win["left"] + x, "top": win["top"] + y, "width": cw, "height": ch})
        return bytes(img.bgra), img.width, img.height
