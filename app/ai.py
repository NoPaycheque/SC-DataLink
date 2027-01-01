# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The optional AI helper (the dashboard's Ask tab): a small language model that runs in the browser on this PC's
graphics card (WebLLM, WebGPU), answering from DataLink's own help pages and this session's numbers.

- **Opt-in download.** Nothing is downloaded until the player clicks Download. The model's files come from the exact
  revisions pinned in app/data/ai_models.json (tools/update_ai_models.py), from Hugging Face (mlc-ai) and the WebLLM
  model-library repository, and every file's SHA-256 is checked before it's kept. They live in <data>/ai/.
- **Nothing leaves the PC.** The browser loads the model from this app (127.0.0.1, `/ai/...`), never from the internet.
  Questions and answers stay in the browser tab. No web search, no voice service. Not on a paired phone.
- **Display only.** The model only writes text. It can't send game actions, post to the group or change settings.
- **Grounded.** Each question gets a short brief built here: the help sections that match it (`search_help`) and the
  session's facts (`session_facts`). The facts are only the player's own: never who else was nearby, never the group.
- **Not a log parser.** The log rules (app/parsers) are exact and tested; a small model reading raw lines would be
  slower, sometimes wrong, and could surface lines about other players the app deliberately ignores.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import shutil
import threading
import time
import urllib.request
from pathlib import Path

from .config import data_dir, resource_path

log = logging.getLogger(__name__)

MANIFEST_PATH = resource_path("app", "data", "ai_models.json")
# Model files may only come from here (a manifest pointing anywhere else is refused).
SOURCES = ("https://huggingface.co/mlc-ai/", "https://raw.githubusercontent.com/mlc-ai/binary-mlc-llm-libs/")
# Help pages the helper may quote: the player-facing ones (not the developer notes).
HELP_DOCS = ("README.md", "docs/planets.md", "docs/standing.md", "docs/settings-and-data.md", "docs/telemetry.md", "docs/clips.md",
             "docs/fps-and-overlay.md", "docs/mining.md", "docs/pc-advisor.md", "docs/sharing-and-relay.md",
             "docs/intel.md", "docs/usercfg.md", "docs/quantum.md", "docs/shipyard.md", "docs/terms-of-service.md")
BRIEF_CHARS = 4500          # the notes for one question: a short read keeps answers quick, with room for the answer
CHUNK_CHARS = 700
RESUME_FROM = 200_000_000     # files from this size on carry on after a dropped connection
UA = {"User-Agent": "DataLink"}


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"models": []}


def sri(sha256_hex: str) -> str:
    """"ab12..." -> "sha256-<base64>", the form WebLLM checks files against in the browser."""
    return "sha256-" + base64.b64encode(bytes.fromhex(sha256_hex)).decode()


class AiPack:
    """The downloaded model files: status, a download thread with progress, removal, and which files may be served."""

    def __init__(self, base: Path | None = None, manifest: dict | None = None, opener=None, sources: tuple = SOURCES):
        self.sources = sources
        self.base = Path(base) if base else data_dir() / "ai"
        self.manifest = manifest if manifest is not None else load_manifest()
        self.models = {m["id"]: m for m in self.manifest.get("models", [])}
        self._open = opener or (lambda url: urllib.request.urlopen(urllib.request.Request(url, headers=UA),
                                                                     timeout=60))
        self._lock = threading.Lock()
        self.job: dict | None = None

    def dir(self, mid: str) -> Path:
        return self.base / mid

    def installed(self, mid: str) -> bool:
        m = self.models.get(mid)
        if not m:
            return False
        for f in m["files"]:
            p = self.dir(mid) / f["name"]
            if not p.is_file() or p.stat().st_size != f["size"]:
                return False
        return True

    def status(self) -> dict:
        out = []
        for m in self.models.values():
            out.append({"id": m["id"], "label": m["label"], "vram_mb": m["vram_mb"], "licence": m["licence"],
                        "source": m["source"], "mb": round(sum(f["size"] for f in m["files"]) / 1e6),
                        "lib": f"/ai/{m['id']}/resolve/main/{m['lib']}", "installed": self.installed(m["id"])})
        job = dict(self.job) if self.job else None
        if job:
            job.pop("cancel", None)
        return {"models": out, "job": job, "webllm": self.manifest.get("webllm")}

    def engine_config(self, mid: str) -> dict | None:
        """The model record WebLLM gets (paths on this app; the dashboard adds its own origin)."""
        m = self.models.get(mid)
        if not m or not self.installed(mid):
            return None
        sha = {f["name"]: f["sha256"] for f in m["files"]}
        return {"model": f"/ai/{mid}/", "model_id": mid, "model_lib": f"/ai/{mid}/resolve/main/{m['lib']}",
                "vram_required_MB": m["vram_mb"], "overrides": {"context_window_size": m["context"]},
                "integrity": {"config": sri(sha["mlc-chat-config.json"]), "model_lib": sri(sha[m["lib"]]),
                              "tokenizer": {"tokenizer.json": sri(sha["tokenizer.json"])}}}

    def file(self, mid: str, name: str) -> Path | None:
        """A file the browser may load: only names in the manifest, of an installed model."""
        m = self.models.get(mid)
        if not m or name not in {f["name"] for f in m["files"]} or not self.installed(mid):
            return None
        return self.dir(mid) / name

    # ------------------------------------------------------------ download / remove
    def download(self, mid: str) -> dict:
        m = self.models.get(mid)
        if not m:
            return {"ok": False, "error": "unknown model"}
        if any(not f["url"].startswith(self.sources) for f in m["files"]):
            return {"ok": False, "error": "the model list points somewhere unexpected"}
        with self._lock:
            if self.job and not self.job.get("finished"):
                return {"ok": False, "error": "a download is already running"}
            self.job = {"model": mid, "done": 0, "total": sum(f["size"] for f in m["files"]), "error": None,
                        "finished": False, "cancel": False}
        threading.Thread(target=self._run, args=(m,), name="ai-download", daemon=True).start()
        return {"ok": True}

    def cancel(self) -> dict:
        if self.job and not self.job.get("finished"):
            self.job["cancel"] = True
        return {"ok": True}

    def remove(self, mid: str) -> dict:
        if mid not in self.models:
            return {"ok": False, "error": "unknown model"}
        if self.job and self.job["model"] == mid and not self.job.get("finished"):
            return {"ok": False, "error": "cancel the download first"}
        shutil.rmtree(self.dir(mid), ignore_errors=True)
        return {"ok": True}

    def _run(self, m: dict):
        job = self.job
        try:
            d = self.dir(m["id"])
            d.mkdir(parents=True, exist_ok=True)
            for f in m["files"]:
                dest = d / f["name"]
                if dest.is_file() and dest.stat().st_size == f["size"] and _sha256(dest) == f["sha256"]:
                    job["done"] += f["size"]                    # already here from an earlier try
                    continue
                self._fetch(f, dest, job)
            job["finished"] = True
            log.info("AI pack %s installed", m["id"])
        except Exception as e:  # noqa: BLE001 - shown on the Ask tab
            job["error"] = "cancelled" if job.get("cancel") else f"{e.__class__.__name__}: {e}"
            job["finished"] = True
            log.warning("AI pack download stopped: %s", job["error"])

    def _fetch(self, f: dict, dest: Path, job: dict):
        tmp = dest.with_name(dest.name + ".part")
        h = hashlib.sha256()
        start, got = job["done"], 0
        try:
            with open(tmp, "wb") as out:
                for attempt in range(6):
                    try:
                        with self._open(f["url"]) if not got else self._resume(f["url"], got) as r:
                            while chunk := r.read(1 << 20):
                                if job.get("cancel"):
                                    raise RuntimeError("cancelled")
                                h.update(chunk)
                                out.write(chunk)
                                got += len(chunk)
                                job["done"] = start + got
                        if got >= f["size"] or f["size"] < RESUME_FROM:
                            break
                    except OSError:
                        if attempt == 5 or not got or f["size"] < RESUME_FROM:
                            raise
                    time.sleep(2 * attempt)                      # cut short: go on from where it stopped
            if h.hexdigest() != f["sha256"]:
                raise ValueError(f"{f['name']} didn't match its checksum")
            tmp.replace(dest)
        except BaseException:
            job["done"] = start
            tmp.unlink(missing_ok=True)
            raise

    @staticmethod
    def _resume(url: str, at: int):
        r = urllib.request.urlopen(urllib.request.Request(url, headers={**UA, "Range": f"bytes={at}-"}), timeout=60)
        if r.status != 206:
            r.close()
            raise ValueError("the server can't go on where the download stopped")
        return r


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- help pages
_STOP = set("the a an and or of to in on for is are was it its this that with be can do does how what why when "
            "where which who you your my me i we our from at by as not no if so up out get got use".split())
_sections: list | None = None


def _plain(md: str) -> str:
    md = re.sub(r"^>.*$", "", md, flags=re.M)                       # the unofficial notice (and other quotes)
    md = re.sub(r"```.*?```", "", md, flags=re.S)
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)
    md = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", md)
    md = re.sub(r"[*`_]{1,3}", "", md)
    md = re.sub(r"^\|[-| :]+\|$", "", md, flags=re.M)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


def _words(s: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+", s.lower()):
        if len(w) > 2 and w not in _STOP:
            out.append(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)   # clips -> clip
    return out


def _chunks(body: str) -> list[str]:
    """Paragraph-sized pieces (a table row or list item counts as a paragraph), merged up to CHUNK_CHARS."""
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=\||- |\d+\. )", body) if p.strip()]
    out, cur = [], ""
    for p in paras:
        if cur and len(cur) + len(p) > CHUNK_CHARS:
            out.append(cur)
            cur = ""
        if len(p) <= CHUNK_CHARS:
            cur = (cur + "\n" + p).strip()
            continue
        # A long bullet with sub-points: split at lines, and start every piece with the bullet's first line, which
        # usually says what it is and where ("Fight clips (Clips tab > Fight clips, off by default...)").
        lines = p.split("\n")
        head = lines[0][:200]
        piece = head
        for line in lines[1:]:
            if len(piece) + len(line) > CHUNK_CHARS and piece != head:
                out.append(piece)
                piece = head + " (continued)"
            piece += "\n" + line[:CHUNK_CHARS]
        cur = piece
    if cur:
        out.append(cur)
    return out


def help_sections(root: Path | None = None) -> list[dict]:
    """The help pages split at their headings, in paragraph-sized pieces: [{page, title, text}]. Sections for
    developers are left out (the helper answers players)."""
    global _sections
    if _sections is not None and root is None:
        return _sections
    base = Path(root) if root else resource_path()
    out = []
    for rel in HELP_DOCS:
        try:
            text = (base / rel).read_text(encoding="utf-8")
        except OSError:
            continue
        title, buf = rel, []

        def flush():
            if re.search(r"developer|build from source|protocol", title, re.I):
                return
            for c in _chunks(_plain("\n".join(buf))):
                out.append({"page": rel, "title": title, "text": c})
        for line in text.splitlines():
            m = re.match(r"#{1,4}\s+(.*)", line)
            if m:
                flush()
                title, buf = _plain(m.group(1)), []
            else:
                buf.append(line)
        flush()
    if root is None:
        _sections = out
    return out


def search_help(q: str, k: int = 3, sections: list | None = None) -> list[dict]:
    """The k help pieces that best match the question (BM25: rare words count more, long pieces don't win by
    length; a word in the section's title counts double)."""
    import math
    from collections import Counter
    secs = help_sections() if sections is None else sections
    terms = set(_words(q))
    if not terms or not secs:
        return []
    docs = [Counter(_words(s["title"]) * 2 + _words(s["text"])) for s in secs]
    lens = [sum(d.values()) for d in docs]
    avg = sum(lens) / len(lens) or 1
    n = len(secs)
    df = {t: sum(1 for d in docs if t in d) for t in terms}
    scored = []
    for i, d in enumerate(docs):
        score = 0.0
        for t in terms:
            if t in d:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * d[t] * 2.2 / (d[t] + 1.2 * (0.25 + 0.75 * lens[i] / avg))
        if score > 0:
            scored.append((score, i))
    scored.sort(reverse=True)
    return [secs[i] for _, i in scored[:k]]


# ---------------------------------------------------------------- the session's facts
def _money(n) -> str:
    return f"{round(n):,} aUEC" if isinstance(n, (int, float)) else "?"


def session_facts(snap: dict, tele: dict | None = None) -> list[str]:
    """Plain lines about the player's own session, for the brief. Only the player's own numbers: no one else who was
    around (the deaths' "nearby" list is never read), nothing from the group, no handle, no passphrase."""
    out = []
    loc = snap.get("location") or {}
    if loc.get("jurisdiction") or loc.get("ship"):
        bits = [f"jurisdiction {loc['jurisdiction']}" if loc.get("jurisdiction") else "",
                "in an armistice zone" if loc.get("armistice") else "",
                f"ship {loc['ship']}" if loc.get("ship") else ""]
        out.append("Where (from the log): " + ", ".join(b for b in bits if b))
    eco = snap.get("economy") or {}
    if eco:
        out.append(f"Money this session: net {_money(eco.get('net'))} (contract payouts {_money(eco.get('payouts'))}, "
                   f"sold {_money(eco.get('sold'))}, received {_money(eco.get('received'))}, spent "
                   f"{_money(eco.get('spent'))}); contracts done: {eco.get('contracts_done') or 0}")
        active = [c.get("title") for c in (eco.get("contracts") or []) if c.get("title") and not c.get("done")][:3]
        if active:
            out.append("Contracts still open: " + "; ".join(active))
    my = snap.get("my") or {}
    if my:
        out.append(f"Combat this session: {my.get('kills', 0)} ships destroyed, {my.get('disables', 0)} disabled, "
                   f"{my.get('deaths', 0)} deaths, {my.get('downs', 0)} times downed, "
                   f"{my.get('ships_lost', 0)} of your ships lost")
    deaths = [d for d in ((snap.get("combat") or {}).get("deaths") or []) if d.get("kind") in ("death", "downed")][:3]
    for d in deaths:
        what = "Died" if d["kind"] == "death" else "Downed"
        bits = [f"by {d['killer']}" if d.get("killer") else "", f"({d['how']})" if d.get("how") else "",
                f"in {d['ship']}" if d.get("ship") else "", f"at {d['ts'][11:16]} UTC" if d.get("ts") else ""]
        out.append(f"{what} " + " ".join(b for b in bits if b))
    tele = tele or {}
    card = tele.get("death") or {}
    if card.get("clues"):
        out.append("Last death, from your own readings: " + "; ".join(card["clues"]))
    v = tele.get("view") or {}
    me, sh = v.get("me") or {}, v.get("ship") or {}
    if me:
        out.append("You now (game telemetry): " + ", ".join(
            f"{k} {me[k]}{u}" for k, u in (("health", "%"), ("oxygen", "%"), ("temp", " °C"), ("hunger", "%"),
                                           ("thirst", "%")) if me.get(k) is not None))
    if sh.get("name"):
        bits = [f"{k} {sh[k]}%" for k in ("health", "shields", "fuel_h", "fuel_q") if sh.get(k) is not None]
        if sh.get("fuel_h_min"):
            bits.append(f"about {sh['fuel_h_min']} min of fuel at this burn")
        out.append(f"Your ship now: {sh['name']} (" + ", ".join(bits).replace("health", "hull")
                   .replace("fuel_h", "hydrogen fuel").replace("fuel_q", "quantum fuel") + ")")
    elif tele and not tele.get("live"):
        out.append("Game telemetry: " + str(tele.get("status") or "not live"))
    return out


def mining_facts(q: str, mining_data, limit: int = 5) -> list[str]:
    """"where do I mine quantainium?" -> the app's own ore finder (app/mining.py), so the model quotes real spawn
    data instead of guessing. Matches the ore names the data knows ("Quantainium (Raw)" -> "quantainium")."""
    if mining_data is None:
        return []
    ql = " " + re.sub(r"[^a-z0-9]+", " ", q.lower()) + " "
    out = []
    try:
        ores = mining_data.ores()
    except Exception:  # noqa: BLE001 - no mining data: just no facts
        return []
    for ore in ores:
        key = re.sub(r"\(.*?\)", "", ore).strip().lower()
        if len(key) < 3 or f" {key} " not in ql:
            continue
        for g in ("Ship Mining", "Vehicle Mining", "FPS Mining"):
            rows = mining_data.find_ore(ore, g, limit)
            if not rows:
                continue
            out += [f"{ore} ({g}): {r['name']}" for r in rows if r.get("note")]
            rows = [r for r in rows if not r.get("note")]
            if not rows:
                continue
            places = "; ".join(f"{r['name']} ({r['system']}, {r['main']}% of rocks mostly {key}, best quality "
                               f"{r['q']})" for r in rows[:limit])
            out.append(f"Best places for {ore} by {g.lower()}: {places}")
        if len(out) >= 3:
            break
    return out


SYSTEM = ("You are the helper inside DataLink, an unofficial companion app for the game Star Citizen. Answer in "
          "1 to 3 short sentences using only the notes you are given. If the notes don't answer the question, say "
          "\"I don't know\" and name the tab in DataLink to look at. Never make up tabs, buttons, keys, places or "
          "numbers.")


BRIEF_CHARS_SHORT = 1800    # on a slow graphics chip (e.g. the one built into the CPU): reading the notes is most of
                            # the wait, so give it about a third as much
SESSION_Q = re.compile(r"\b(session|tonight|today|me|my|i|died|die|death|killed|downed|money|earn\w*|aUEC|contract\w*|"
                       r"ship|hull|shield\w*|fuel|health|oxygen|doing|going)\b", re.I)


def build_brief(q: str, snap: dict, tele: dict | None = None, sections: list | None = None,
                mining_data=None, short: bool = False) -> dict:
    """{"system", "notes", "sources": [{"page","title"}]} for one question. The browser sends the notes in the same
    turn as the question (a small model follows notes there better than in the system prompt).
    short: shorter notes for a slow graphics chip (two help pieces; the session only when the question is about it)."""
    facts = session_facts(snap, tele) if not short or SESSION_Q.search(q) else []
    ore = mining_facts(q, mining_data, 3 if short else 5)
    hits = search_help(q, 2 if short else 3, sections)
    budget, cap = (BRIEF_CHARS_SHORT, 900) if short else (BRIEF_CHARS, 2000)
    parts, used, size = [], [], 0
    if ore:
        parts.append(("DataLink's mining data (from the game's spawn tables):\n- " + "\n- ".join(ore))[:cap])
        used.append({"page": "mining data", "title": "Mining tab, ore finder"})
    if facts:
        parts.append(("The player's session so far:\n- " + "\n- ".join(facts))[:cap])
    size = sum(len(x) for x in parts)
    for s in hits:
        block = f"From the help page {s['page']}, \"{s['title']}\":\n{s['text']}"
        if size + len(block) > budget:
            break
        parts.append(block)
        size += len(block)
        used.append({"page": s["page"], "title": s["title"]})
    return {"system": SYSTEM, "notes": "\n\n".join(parts) or "(no notes match this question)", "sources": used,
            "t": time.time()}
