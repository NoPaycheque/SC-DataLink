# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The voice studio (docs/ship-voice.md): describe a voice in words, write what it says for each action, and render it to
sound files ahead of time. In flight the app only plays files; no model runs.

- **The model** is VoxCPM2 (2B, Apache-2.0), run by audio.cpp (Apache-2.0) on the graphics card through Vulkan. Both are
  downloaded when the player clicks Download, from pinned addresses, each file checked against its SHA-256.
- **The engine is a separate program** and never gets the app's administrator rights: it's started with the desktop's normal
  token (browsers.start_as_user). It gets a text and writes a sound file. It opens no port.
- **One voice, many moods.** A voice starts as a short recording made from the description. Every line carries on from that
  recording, and the take closest to it is kept, so it stays the same person (voicefit.py).
- **Not while you play**, unless you press a button yourself: the graphics card is the game's.
- **A shared pack never holds memories.** Lines about the player's own history stay in memory.json and out of exports.
"""
from __future__ import annotations

import array
import hashlib
import io
import json
import logging
import math
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import wave
import zipfile
from pathlib import Path

from .ai import AiPack
from .shipmind import PERSONAS, clean_name
from .voicefit import LEAD, choose, cut_leads, pitch, whole

log = logging.getLogger(__name__)
SOURCES = ("https://github.com/0xShug0/audio.cpp/releases/download/", "https://huggingface.co/audio-cpp/audio.cpp-gguf/resolve/")
VID = re.compile(r"[a-f0-9]{8}")
FILE = re.compile(r"[a-f0-9]{16}\.wav")
MAX_TEXT, MAX_HOW, MAX_DESC, MAX_PHRASES = 240, 120, 300, 8
PACK_SUFFIX = ".scvoice"
TRIES = 5                                               # takes per line; the closest to the voice is kept
KEEP_TAKES = 40                                         # takes and sound booth tries on disk
MAX_PACK = 300_000_000
SAVED = ("name", "desc", "phrases", "words", "act")      # voice.json. words: what ref.wav says. act: feeling over staying the same person
# What a voice says first: long and varied enough to carry who's speaking.
HELLO = "Welcome back, Captain. All systems are running, and I kept your seat warm. So, where are we going today?"

# id: (group, when it's said, [(words, how), ...] to start with)
ACTIONS = {
    "pull_up": ("Warnings", "About to hit the ground", [("Pull up! Pull up!", "urgent, shouting a warning")]),
    "terrain": ("Warnings", "Coming down fast near the ground", [("Terrain! Watch the ground!", "sharp, alarmed")]),
    "missile": ("Warnings", "A missile is locked or on its way", [("Missile! Missile!", "urgent, alarmed"), ("Incoming missile!", "urgent, alarmed")]),
    "shields_down": ("Warnings", "Shields are gone", [("Shields are down!", "tense, urgent")]),
    "shields_low": ("Warnings", "Shields under your limit", [("Shields are getting low.", "concerned, quick")]),
    "hull_critical": ("Warnings", "Hull nearly gone", [("Hull critical! Get us out of here!", "scared, urgent")]),
    "hull_half": ("Warnings", "Hull at half", [("We're down to half our hull.", "worried")]),
    "shields_off": ("Warnings", "Shields switched off", [("Your shields are switched off.", "calm, pointing it out")]),
    "sink_rate": ("Warnings", "Dropping too fast with the gear out", [("Too fast. Slow down.", "tense, firm")]),
    "gear_check": ("Warnings", "Low and slow with the gear up", [("Gear! You forgot the landing gear.", "quick, a bit worried")]),
    "gear_down": ("Landing", "Gear comes out", [("Gear down.", "calm, professional")]),
    "gear_up": ("Landing", "Gear goes in", [("Gear's up.", "calm, professional")]),
    "h500": ("Landing", "500 m up", [("Five hundred.", "calm, reading a number")]),
    "h100": ("Landing", "100 m up", [("One hundred.", "calm, reading a number")]),
    "h50": ("Landing", "50 m up", [("Fifty.", "calm, reading a number")]),
    "h20": ("Landing", "20 m up", [("Twenty.", "calm, focused")]),
    "h10": ("Landing", "10 m up", [("Ten.", "calm, focused")]),
    "touchdown": ("Landing", "On the ground", [("And we're down.", "relaxed, relieved")]),
    "grade_S": ("Landing", "Landing grade S", [("Oh, that was beautiful. Perfect landing.", "delighted, proud")]),
    "grade_A": ("Landing", "Landing grade A", [("Lovely landing.", "pleased")]),
    "grade_B": ("Landing", "Landing grade B", [("Not bad at all.", "friendly")]),
    "grade_C": ("Landing", "Landing grade C", [("Bit rough, that one.", "wry")]),
    "grade_D": ("Landing", "Landing grade D", [("Ow. Was that a landing?", "pained, joking")]),
    "qt_ready": ("Quantum", "Ready to jump", [("Quantum drive ready. Say the word.", "calm, ready")]),
    "qt_go": ("Quantum", "The jump starts", [("Here we go.", "excited, quiet")]),
    "qt_arriving": ("Quantum", "Ten seconds out", [("Nearly there.", "calm")]),
    "qt_done": ("Quantum", "The jump is over", [("And we're here.", "relaxed")]),
    "stop_30": ("Quantum", "Planner: 30 seconds to your stop", [("Thirty seconds to your stop.", "calm, clear")]),
    "count_10": ("Quantum", "Planner: 10 seconds", [("Ten.", "focused")]),
    "count_5": ("Quantum", "Planner: 5 seconds", [("Five.", "focused, tense")]),
    "stop_now": ("Quantum", "Planner: end the jump", [("Stop now!", "sharp, urgent")]),
    "power_on": ("Ship", "Power comes on", [("Good morning. All systems online.", "warm, waking up")]),
    "power_off": ("Ship", "Power goes off", [("Shutting down. Goodnight.", "sleepy, soft")]),
}
MOOD = {"warm": "warm and friendly", "dry": "dry, deadpan", "formal": "composed and formal", "cheeky": "playful, cheeky"}


def _clean(s, n: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f<>]", " ", str(s or ""))).strip()[:n]


def clean_text(s) -> str:
    """Words to say. The model reads "(...)" at the start as a direction, so a leading "(...)" is taken off."""
    return re.sub(r"^\s*([(\[（][^)\]）]*[)\]）]?\s*)+", "", _clean(s, MAX_TEXT)).strip()


def clean_how(s) -> str:
    return re.sub(r"[()\[\]（）]", "", _clean(s, MAX_HOW))


def clean_phrases(d) -> dict:
    """{action: [{"text", "how", "n"}]}. An action that isn't in it uses the built-in words; an empty list says nothing."""
    out = {}
    for k, rows in d.items() if isinstance(d, dict) else ():
        if k in ACTIONS and isinstance(rows, list):
            keep = []
            for r in rows[:MAX_PHRASES]:
                if isinstance(r, dict) and re.search(r"\w", clean_text(r.get("text"))):
                    n = r.get("n")
                    keep.append({"text": clean_text(r["text"]), "how": clean_how(r.get("how")), "n": n if isinstance(n, int) and not isinstance(n, bool) and 0 <= n < 10_000 else 0})
            out[k] = keep
    return out


def file_for(text: str, how: str, n: int = 0, act: bool = False) -> str:
    """A line's file name. "2": how lines are made since they stay in character; a change there makes every line anew."""
    return hashlib.sha256(f"2{'act' if act else ''}|{text}|{how}|{n}".encode()).hexdigest()[:16] + ".wav"


# ------------------------------------------------------------------ sound files
def read_wav(p) -> tuple[int, array.array]:
    with wave.open(p if hasattr(p, "read") else str(p), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2 or not 8000 <= w.getframerate() <= 96_000 or w.getnframes() > w.getframerate() * 60:
            raise ValueError("not a short mono 16-bit recording")
        return w.getframerate(), array.array("h", w.readframes(w.getnframes()))


def write_wav(p: Path, rate: int, a: array.array) -> None:
    tmp = p.with_suffix(".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(a.tobytes())
    os.replace(tmp, p)


def tidy(rate: int, a: array.array) -> array.array:
    """Silence cut from both ends and the same loudness for every line, so none jumps out."""
    step, peak = rate // 100, max(map(abs, a), default=0)
    if peak < 200:
        raise ValueError("it came out silent")
    loud = [i for i in range(0, len(a), step) if max(map(abs, a[i:i + step])) > peak * 0.02]
    a = a[max(0, loud[0] - 2 * step):loud[-1] + 9 * step]
    voiced = [x for x in a if abs(x) > peak * 0.05]
    gain = min(4200 / math.sqrt(sum(x * x for x in voiced) / len(voiced)), 8.0)
    out = array.array("h", (int(31000 * math.tanh(x * gain / 31000)) for x in a))
    fade = min(len(out) // 4, rate // 200)
    for i in range(fade):
        out[i] = out[i] * i // fade
        out[-1 - i] = out[-1 - i] * i // fade
    return out


def plausible(text: str, secs: float) -> bool:
    """A failed line runs on, or stops at once."""
    return 0.12 + 0.02 * len(text) <= secs <= 3.0 + 0.16 * len(text)


class EngineError(RuntimeError):
    pass


NO_LUCK = "the graphics card couldn't make it. It needs Vulkan and about 5 GB of free memory: close other programs that use it, then try again"


def pick_card(listing: str) -> str:
    """From the engine's --list-devices: the first real graphics card, by name."""
    cards = re.findall(r'^Vulkan:\d+ "([^"]+)" \[GPU\]', listing, re.M)
    return cards[0].strip() if cards and sum(cards[0] in c for c in re.findall(r'^Vulkan:\d+ "([^"]+)"', listing, re.M)) == 1 else ""


# ------------------------------------------------------------------ the engine
class Engine:
    """The downloaded program and model, and one line at a time through them."""

    def __init__(self, base: Path, manifest: dict, opener=None):
        self.base = base
        self.pack = AiPack(base / "download", manifest, opener=opener, sources=SOURCES)
        self.mid = next(iter(self.pack.models), "")
        self.proc = None
        self.card: str | None = None                # the graphics card's name; "" when there is none worth using

    @property
    def exe(self) -> Path:
        return self.base / "engine" / "audiocpp_cli.exe"

    def _file(self, end: str) -> Path | None:
        name = next((f["name"] for f in self.pack.models[self.mid]["files"] if f["name"].endswith(end)), None) if self.mid else None
        return self.pack.dir(self.mid) / name if name else None

    def ready(self) -> bool:
        return bool(self.mid) and self.pack.installed(self.mid)

    def unpack(self) -> None:
        """The program out of its archive (already checked against its SHA-256), once. Only plain files next to each other."""
        done, src = self.base / "engine" / ".from", self._file(".zip")
        want = f"{src.name}|{src.stat().st_size}"
        if self.exe.is_file() and done.is_file() and done.read_text(encoding="utf-8") == want:
            return
        shutil.rmtree(self.base / "engine", ignore_errors=True)
        (self.base / "engine").mkdir(parents=True)
        with zipfile.ZipFile(src) as z:
            for i in z.infolist():
                n = i.filename
                if re.fullmatch(r"[\w.-]+\.dll|audiocpp_cli\.exe|LICENSE", n) or n == "model_specs/voxcpm2.json":
                    dst = self.base / "engine" / n
                    dst.parent.mkdir(exist_ok=True)
                    with z.open(i) as r, open(dst, "wb") as w:
                        shutil.copyfileobj(r, w)
        done.write_text(want, encoding="utf-8")

    def find_card(self) -> str:
        """The name of the PC's real graphics card. By name, because the order changes: a processor's own small graphics
        chip can come first one minute and second the next, and it's many times slower."""
        if self.card is None:
            out = self.base / "engine" / "devices.txt"
            out.unlink(missing_ok=True)
            self._run(["cmd.exe", "/d", "/c", f'"{self.exe}" --list-devices > "{out}" 2>&1'], raw=True)
            self.card = pick_card(out.read_text(encoding="utf-8", errors="replace") if out.is_file() else "")
            log.info("voice studio: rendering on %s", self.card or "the default device")
        return self.card

    def remove(self) -> dict:
        r = self.pack.remove(self.mid)
        if r.get("ok"):
            shutil.rmtree(self.base / "engine", ignore_errors=True)
        return r

    def say(self, text: str, how: str, out: Path, ref: dict | None, seed: int) -> None:
        """One line to `out`. ref: the voice, {"wav", "words", "act"}; without one, `how` describes a new voice."""
        self.unpack()
        if ref:
            return self._in_character(text, how, out, ref, seed)
        card = self.find_card()
        raw, note = out.with_name(out.stem + ".raw.wav"), self.base / "engine" / "last.log"
        raw.unlink(missing_ok=True)
        note.unlink(missing_ok=True)
        near = lambda p: os.path.relpath(p, self.exe.parent)      # noqa: E731 - it runs in that folder. Windows takes 1024 characters at most here
        args = [str(self.exe), "--family", "voxcpm2", "--task", "tts", "--backend", "vulkan", "--model", near(self._file(".gguf")),
                "--request-option", f"seed={seed}", "--text", f"({how or 'natural'}){text}", "--out", near(raw), "--log-file", near(note)]
        if card:
            args += ["--device-name", card]
        try:
            code = self._run(args)
            if not raw.is_file():
                tail = " | ".join(note.read_text(encoding="utf-8", errors="replace").splitlines()[-4:])[-600:] if note.is_file() else ""
                log.warning("voice engine: code %s, %s", code, tail)
                raise EngineError(NO_LUCK)
            rate, a = read_wav(raw)
            write_wav(out, rate, tidy(rate, a))
        finally:
            raw.unlink(missing_ok=True)

    def _in_character(self, text: str, how: str, out: Path, ref: dict, seed: int) -> None:
        """Several takes in one go, and the one that sounds most like the voice. See voicefit.py for why."""
        own, kept = pitch(*read_wav(ref["wav"])), []
        for go in range(3):
            for rate, a in cut_leads(self._takes([{"text": (f"({how or 'natural'})" if ref["act"] else "") + f"{LEAD} {text}", "seed": seed + 1000 * go + i} for i in range(TRIES)], ref)):
                try:
                    a = tidy(rate, a)
                except ValueError:                       # nothing after the lead-in
                    continue
                if plausible(text, len(a) / rate):
                    kept.append((rate, a))
            kept = whole(kept)
            if kept:
                i, fits = choose(kept, own, how)
                if fits or go == 2:
                    write_wav(out, *kept[i])
                    return
        raise ValueError("it didn't come out right. Try other words, or press it again")

    def _takes(self, wanted: list[dict], ref: dict) -> list:
        """[(rate, sound)] for [{"text", "seed"}], with the model loaded once."""
        work = self.base / "engine" / "work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        extra = {} if ref["act"] else {"reference_text": ref["words"], "options": {"ultimate_clone": "true"}}
        (work / "ask.json").write_text(json.dumps({"requests": [{"id": f"t{i}", "voice_ref": str(ref["wav"]), **r, **extra} for i, r in enumerate(wanted)]}), encoding="utf-8")
        args = [str(self.exe), "--family", "voxcpm2", "--task", "tts", "--backend", "vulkan", "--model", os.path.relpath(self._file(".gguf"), self.exe.parent),
                "--request-sequence", "work/ask.json", "--out-dir", "work", "--log-file", "last.log"]      # it runs in the engine folder
        if card := self.find_card():
            args += ["--device-name", card]
        try:
            code, out = self._run(args), []
            for p in sorted(work.glob("*.wav")):
                try:
                    out.append(read_wav(p))
                except (ValueError, wave.Error, EOFError):
                    continue
            if code or not out:                          # code: it was stopped, or it broke
                log.warning("voice engine: code %s, no takes", code)
                raise EngineError(NO_LUCK)
            return out
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _run(self, args: list[str], raw: bool = False) -> int:
        from .browsers import is_admin, start_as_user
        cwd = str(self.exe.parent)
        line = f'{args[0]} {args[1]} {args[2]} "{args[3]}"' if raw else subprocess.list2cmdline(args)      # cmd has its own quoting
        if is_admin():
            self.proc = start_as_user(line, cwd)
            if self.proc is None:                        # never fall back to running it as administrator
                raise EngineError("Windows didn't let the voice engine start as a normal user")
        else:
            self.proc = subprocess.Popen(line, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        try:
            return self.proc.wait(timeout=180)
        except subprocess.TimeoutExpired:
            self.kill()
            raise EngineError("it took too long") from None
        finally:
            self.proc = None

    def kill(self) -> None:
        p = self.proc
        if p:
            try:
                p.kill()
            except OSError:
                pass


def size_of(p: Path) -> int:
    n = 0
    for f in (p.rglob("*") if p.is_dir() else [p]):
        try:
            n += f.stat().st_size if f.is_file() else 0
        except OSError:                                  # deleted a moment ago
            pass
    return n


# ------------------------------------------------------------------ voices and what they say
class Studio:
    def __init__(self, base: Path, manifest: dict, playing=lambda: False, engine: Engine | None = None):
        self.base = base
        self.engine = engine or Engine(base, manifest)
        self.playing = playing
        self.voices_dir, self.takes_dir = base / "voices", base / "takes"
        self._lock = threading.RLock()
        self.jobs: queue.PriorityQueue = queue.PriorityQueue()
        self._n = 0
        self._cancel = 0
        self.now: dict | None = None
        self.done = self.total = 0
        self.error: str | None = None
        self.version = 0                                # goes up when something new can be played
        self.takes: list[dict] = []
        self._thread: threading.Thread | None = None
        self.closing = False
        self._dropped: dict[tuple, int] = {}            # (voice, kind) -> jobs up to this number aren't wanted any more

    # -------------------------------------------------------------- on disk
    def _dir(self, vid: str) -> Path:
        if not VID.fullmatch(vid or ""):
            raise ValueError("That voice isn't here any more.")
        return self.voices_dir / vid

    def voice(self, vid: str) -> dict | None:
        try:
            d = json.loads((self._dir(vid) / "voice.json").read_text(encoding="utf-8"))
            if not (self._dir(vid) / "ref.wav").is_file():
                return None
            return {"id": vid, "name": clean_name(d.get("name")) or "Voice", "desc": _clean(d.get("desc"), MAX_DESC), "phrases": clean_phrases(d.get("phrases")),
                    "words": clean_text(d.get("words")) or HELLO, "act": d.get("act") is True}
        except (OSError, ValueError, AttributeError):
            return None

    def voices(self) -> list[dict]:
        ids = [p.name for p in self.voices_dir.iterdir() if VID.fullmatch(p.name)] if self.voices_dir.is_dir() else []
        return sorted((v for v in map(self.voice, ids) if v), key=lambda v: v["name"].lower())

    def _save(self, v: dict) -> None:
        p = self._dir(v["id"]) / "voice.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: v[k] for k in SAVED}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)

    @staticmethod
    def said(v: dict) -> dict:
        """{action: [{"text", "how", "n"}]}: the voice's own words, or the built-in ones."""
        return {a: v["phrases"][a] if a in v["phrases"] else [{"text": t, "how": h, "n": 0} for t, h in d[2]] for a, d in ACTIONS.items()}

    def _memory(self, vid: str) -> dict:
        try:
            d = json.loads((self._dir(vid) / "memory.json").read_text(encoding="utf-8"))
            return {t: r for t, r in d.items() if isinstance(r, dict) and FILE.fullmatch(str(r.get("f")))}
        except (OSError, ValueError, AttributeError):
            return {}

    def lines(self, vid: str) -> dict:
        """What can be played right now: {"actions": {action: [file]}, "texts": {text: file}}."""
        v = self.voice(vid)
        if not v:
            return {"actions": {}, "texts": {}}
        have = {p.name for p in (self._dir(vid) / "lines").glob("*.wav")}
        acts = {a: [f for r in rows if (f := file_for(r["text"], r["how"], r["n"], v["act"])) in have] for a, rows in self.said(v).items()}
        return {"actions": {a: f for a, f in acts.items() if f}, "texts": {t: r["f"] for t, r in self._memory(vid).items() if r["f"] in have}}

    def file(self, vid: str, name: str) -> Path | None:
        """A sound file the page may play."""
        if vid == "takes":
            p = self.takes_dir / name if FILE.fullmatch(name) else None
        else:
            p = (self._dir(vid) / name if name == "ref.wav" else self._dir(vid) / "lines" / name if FILE.fullmatch(name) else None) if VID.fullmatch(vid) else None
        return p if p and p.is_file() else None

    # -------------------------------------------------------------- the queue
    def start(self) -> None:
        self.clean()                                    # what an earlier run left: nothing on the page points to it now
        self._thread = threading.Thread(target=self._loop, name="voice-studio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.closing = True
        self.engine.kill()

    def cancel(self) -> None:
        with self._lock:
            self._cancel = self._n
            while not self.jobs.empty():
                try:
                    self.jobs.get_nowait()
                except queue.Empty:
                    break
            self.done = self.total = 0
        self.engine.kill()

    def _add(self, prio: int, job: dict) -> None:
        with self._lock:
            if self.now is None and self.jobs.empty():
                self.done = self.total = 0
                self.error = None
            self._n += 1
            self.total += 1
            job["no"] = self._n
            self.jobs.put((prio, self._n, job))

    def _loop(self) -> None:
        while not self.closing:
            try:
                prio, n, job = self.jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            if job["quiet"] and self.playing():              # nobody asked for it right now: the card is the game's
                with self._lock:
                    self.total = max(0, self.total - 1)
                continue
            self.now = {"text": job["text"], "voice": job.get("vid")}
            try:
                if self._stale(job):
                    continue
                if not job["out"].is_file():
                    self._make(job)
                if self._stale(job):                         # deleted while it was being made
                    self._undo(job)
                elif job.get("after"):
                    job["after"]()
                self.version += 1
            except Exception as e:  # noqa: BLE001 - one bad line mustn't stop the rest; the page shows it
                if self._stale(job):
                    self._undo(job)
                elif n > self._cancel and not self.closing:
                    self.error = f"“{job['text'][:60]}”: {e}"
                    log.warning("voice line failed: %s", e)
                    if isinstance(e, (EngineError, OSError)):
                        self.cancel()                         # the engine itself doesn't work: no use trying the rest
            finally:
                with self._lock:
                    self.now = None
                    self.done = min(self.total, self.done + 1)

    def _stale(self, job: dict) -> bool:
        """Its voice is gone, its lines were deleted, or its words were changed since."""
        vid, kind = job.get("vid"), job.get("kind")
        if not vid:
            return False
        v = self.voice(vid)
        return not v or job["no"] <= self._dropped.get((vid, kind), 0) or (kind == "line" and job["out"].name not in self._wanted(v))

    def _undo(self, job: dict) -> None:
        with self._lock:
            if not self.voice(job["vid"]):
                shutil.rmtree(self._dir(job["vid"]), ignore_errors=True)
            elif job["out"].name not in self._wanted(self.voice(job["vid"])) or job["no"] <= self._dropped.get((job["vid"], job["kind"]), 0):
                job["out"].unlink(missing_ok=True)

    def _cancelled(self, job: dict) -> bool:
        return job.get("no", 0) <= self._cancel

    def _make(self, job: dict) -> None:
        job["out"].parent.mkdir(parents=True, exist_ok=True)
        for extra in range(3):                               # a take that's far too long or short is made again
            try:
                self.engine.say(job["text"], job["how"], job["out"], job["ref"], job["seed"] + extra * 101)
            except EngineError:
                if extra or self.closing or self._cancelled(job):
                    raise
                time.sleep(2)                                # the card can be busy for a moment: once more
                continue
            except ValueError:                               # silence: another try sounds different
                if extra == 2:
                    raise
                continue
            rate, a = read_wav(job["out"])
            if plausible(job["text"], len(a) / rate):
                return
            if extra < 2:
                job["out"].unlink(missing_ok=True)

    # -------------------------------------------------------------- what the page asks for
    def make_takes(self, desc: str, text: str = "", count: int = 3) -> None:
        desc = re.sub(r"[()\[\]（）]", "", _clean(desc, MAX_DESC))
        if len(desc) < 8:
            raise ValueError("Describe the voice first: who's speaking, and how do they sound?")
        text = clean_text(text) or HELLO
        self._trim_takes()
        for _ in range(count):
            seed = int.from_bytes(os.urandom(3), "big")
            f = file_for(text, desc, seed)
            take = {"f": f, "desc": desc, "words": text, "t": time.time()}
            self._add(0, {"text": text, "how": desc, "out": self.takes_dir / f, "ref": None, "seed": seed, "quiet": False, "after": lambda t=take: self.takes.append(t)})

    def _trim_takes(self) -> None:
        """The newest takes and tries stay, and the nine takes the page shows."""
        shown = {t["f"] for t in self.takes[-9:]}
        old = sorted((p for p in self.takes_dir.glob("*.wav") if p.name not in shown), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in old[KEEP_TAKES:]:
            p.unlink(missing_ok=True)

    def drop_take(self, f: str) -> None:
        self.takes = [t for t in self.takes if t["f"] != f]
        p = self.file("takes", f)
        if p:
            p.unlink(missing_ok=True)

    def use_take(self, f: str, name: str) -> dict:
        take = next((t for t in self.takes if t["f"] == f), None)
        if not take or not (self.takes_dir / f).is_file():
            raise ValueError("That take is gone. Make new ones.")
        vid = os.urandom(4).hex()
        d = self._dir(vid)
        (d / "lines").mkdir(parents=True)
        shutil.copyfile(self.takes_dir / f, d / "ref.wav")
        v = {"id": vid, "name": clean_name(name) or "My voice", "desc": take["desc"], "phrases": {}, "words": take["words"], "act": False}
        self._save(v)
        self.version += 1
        return v

    def edit(self, vid: str, name=None, phrases=None, act=None) -> dict:
        with self._lock:
            v = self.voice(vid)
            if not v:
                raise ValueError("That voice isn't here any more.")
            if name is not None:
                v["name"] = clean_name(name) or v["name"]
            if act is not None:
                v["act"] = act is True
            if phrases is not None:
                v["phrases"] = {**v["phrases"], **clean_phrases(phrases)}
                for a in [a for a, rows in v["phrases"].items() if rows == [{"text": t, "how": h, "n": 0} for t, h in ACTIONS[a][2]]]:
                    del v["phrases"][a]                      # back to the built-in words
            self._save(v)
            self._sweep(v)
            self.version += 1
            return v

    def _wanted(self, v: dict) -> set[str]:
        """The files its words need."""
        return {file_for(r["text"], r["how"], r["n"], v["act"]) for rows in self.said(v).values() for r in rows}

    def _sweep(self, v: dict) -> None:
        """Lines nothing uses any more."""
        want = self._wanted(v) | {r["f"] for r in self._memory(v["id"]).values()}
        for p in (self._dir(v["id"]) / "lines").glob("*.wav"):
            if p.name not in want:
                p.unlink(missing_ok=True)

    def missing(self, v: dict) -> list[dict]:
        have = {p.name for p in (self._dir(v["id"]) / "lines").glob("*.wav")}
        seen, out = set(), []
        for rows in self.said(v).values():
            for r in rows:
                f = file_for(r["text"], r["how"], r["n"], v["act"])
                if f not in have and f not in seen:
                    seen.add(f)
                    out.append({**r, "f": f})
        return out

    def _line(self, vid: str, text: str, how: str, n: int, prio: int, quiet: bool, after=None) -> None:
        d, v = self._dir(vid), self.voice(vid)
        self._add(prio, {"vid": vid, "kind": "memory" if quiet else "line", "text": text, "how": how, "out": d / "lines" / file_for(text, how, n, v["act"]), "ref": self._ref(v), "seed": 1234 + n * 7, "quiet": quiet, "after": after})

    def _ref(self, v: dict) -> dict:
        return {"wav": self._dir(v["id"]) / "ref.wav", "words": v["words"], "act": v["act"]}

    def render(self, vid: str, only: str | None = None) -> int:
        with self._lock:                                 # a voice deleted halfway would leave lines queued for nothing
            v = self.voice(vid)
            if not v:
                raise ValueError("That voice isn't here any more.")
            rows = [r for r in self.missing(v) if only is None or r["f"] == only]
            for r in rows:
                self._line(vid, r["text"], r["how"], r["n"], 0 if only else 1, False)
            return len(rows)

    def try_line(self, vid: str, text: str, how: str) -> str:
        """The sound booth: any words in this voice. Kept with the takes, not in the voice."""
        text, how = clean_text(text), clean_how(how)
        if not re.search(r"\w", text):
            raise ValueError("Type something to say first.")
        v = self.voice(vid)
        if not v:
            raise ValueError("That voice isn't here any more.")
        self._trim_takes()
        seed = int.from_bytes(os.urandom(3), "big")
        f = file_for(text + vid, how, seed)
        self._add(0, {"vid": vid, "kind": "try", "text": text, "how": how, "out": self.takes_dir / f, "ref": self._ref(v), "seed": seed, "quiet": False})
        return f

    def remember(self, vid: str, wanted: list[tuple[str, str]], ship: str) -> int:
        """Renders what a ship might say from your history, when you're not playing. wanted: [(text, how)]."""
        with self._lock:
            v = self.voice(vid)
            if not v:
                return 0
            mem = self._memory(vid)
            keep = {t: file_for(t, h, 0, v["act"]) for t, h in wanted}
            for t in [t for t, r in mem.items() if r.get("ship") == ship and keep.get(t) != r["f"]]:
                (self._dir(vid) / "lines" / mem.pop(t)["f"]).unlink(missing_ok=True)      # out of date: "41 days" is 42 tomorrow
            self._save_memory(vid, mem)
            new = [(t, h) for t, h in wanted if t not in mem]
            for t, h in new:
                f = keep[t]

                def after(t=t, f=f):
                    with self._lock:
                        m = self._memory(vid)
                        m[t] = {"f": f, "ship": ship}
                        self._save_memory(vid, m)
                self._line(vid, t, h, 0, 5, True, after)
            return len(new)

    def _save_memory(self, vid: str, mem: dict) -> None:
        p = self._dir(vid) / "memory.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(mem, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)

    # -------------------------------------------------------------- storage
    def delete(self, vid: str) -> None:
        """The whole voice. Its recording goes first: without it the rest is a leftover, even if a file is still in use."""
        with self._lock:
            d = self._dir(vid)
            (d / "ref.wav").unlink(missing_ok=True)
            shutil.rmtree(d, ignore_errors=True)
            self.version += 1

    def delete_lines(self, vid: str) -> None:
        """Its finished lines. The voice and its words stay, so they can be rendered again."""
        with self._lock:
            v = self.voice(vid)
            if not v:
                raise ValueError("That voice isn't here any more.")
            self._dropped[(vid, "line")] = self._n
            keep = {r["f"] for r in self._memory(vid).values()}
            for f in self._wanted(v) - keep:
                (self._dir(vid) / "lines" / f).unlink(missing_ok=True)
            self.version += 1

    def forget(self, vid: str, ships: set[str] | None = None) -> int:
        """Drops the remarks from your history, all of them or only those of ships that aren't in `ships`."""
        with self._lock:
            v = self.voice(vid)
            if not v:
                return 0
            mem = self._memory(vid)
            keep = {t: r for t, r in mem.items() if ships is not None and r.get("ship") in ships}
            if ships is None:
                self._dropped[(vid, "memory")] = self._n
            if len(keep) < len(mem):
                self._save_memory(vid, keep)
                self._sweep(v)
                self.version += 1
            return len(mem) - len(keep)

    def _leftovers(self) -> list[Path]:
        """Packs that were already added, half-added ones, and folders of voices that are gone."""
        busy = {(self.now or {}).get("voice")}
        gone = [p for p in self.voices_dir.iterdir() if VID.fullmatch(p.name) and p.name not in busy and not (p / "ref.wav").is_file()] if self.voices_dir.is_dir() else []
        return [*self.base.glob("*.loaded"), *(p for p in self.base.glob("in-*") if re.fullmatch(r"in-[a-f0-9]{8}", p.name)), *gone]

    def clean(self) -> None:
        """Everything that can go without losing a voice, a line or a word."""
        with self._lock:
            for p in self._leftovers():
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            if self.now is None and self.jobs.empty():
                self.takes = []
                for p in self.takes_dir.glob("*.wav"):
                    p.unlink(missing_ok=True)
            for v in self.voices():
                if (self.now or {}).get("voice") != v["id"]:
                    self._sweep(v)
            self.version += 1

    def delete_shared(self) -> None:
        for p in (self.base / "shared").glob(f"*{PACK_SUFFIX}"):
            p.unlink(missing_ok=True)

    def storage(self) -> dict:
        """Bytes on disk, by what they're for."""
        return {"voices": {v["id"]: size_of(self._dir(v["id"])) for v in self.voices()}, "clean": size_of(self.takes_dir) + sum(map(size_of, self._leftovers())),
                "shared": size_of(self.base / "shared"), "studio": size_of(self.base / "download") + size_of(self.base / "engine")}

    # -------------------------------------------------------------- sharing
    def export(self, vid: str) -> Path:
        """A voice as one file: its recording, words and finished lines. Never the lines from your own history."""
        v = self.voice(vid)
        if not v:
            raise ValueError("That voice isn't here any more.")
        d, dst = self._dir(vid), self.base / "shared" / f"{re.sub(r'[^A-Za-z0-9 _-]', '', v['name']).strip() or 'voice'}{PACK_SUFFIX}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("voice.json", json.dumps({k: v[k] for k in SAVED}, ensure_ascii=False))
            z.write(d / "ref.wav", "ref.wav")
            for f in sorted(self._wanted(v)):
                if (d / "lines" / f).is_file():
                    z.write(d / "lines" / f, f"lines/{f}")
        return dst

    def load_packs(self) -> list[str]:
        """Every .scvoice file someone put in the studio folder becomes a voice. Only recordings and plain text are taken."""
        got = []
        for p in sorted(self.base.glob(f"*{PACK_SUFFIX}")):
            tmp = self.base / ("in-" + os.urandom(4).hex())
            try:
                if p.stat().st_size > MAX_PACK:
                    raise ValueError("it's too big")
                (tmp / "lines").mkdir(parents=True)
                with zipfile.ZipFile(p) as z:
                    names = [i for i in z.infolist() if i.filename in ("voice.json", "ref.wav") or re.fullmatch(r"lines/[a-f0-9]{16}\.wav", i.filename)]
                    if len(names) > 600 or sum(i.file_size for i in names) > MAX_PACK:
                        raise ValueError("it's too big")
                    meta = json.loads(z.read("voice.json")[:200_000].decode("utf-8"))
                    for i in names:
                        if i.filename.endswith(".wav"):
                            rate, a = read_wav(io.BytesIO(z.read(i)))       # read and written again: nothing but sound gets in
                            write_wav(tmp / i.filename, rate, a)
                if not (tmp / "ref.wav").is_file():
                    raise ValueError("it has no voice in it")
                vid = os.urandom(4).hex()
                self.voices_dir.mkdir(parents=True, exist_ok=True)
                os.replace(tmp, self._dir(vid))
                v = {"id": vid, "name": clean_name(meta.get("name")) or p.stem[:30], "desc": _clean(meta.get("desc"), MAX_DESC), "phrases": clean_phrases(meta.get("phrases")),
                     "words": clean_text(meta.get("words")) or HELLO, "act": meta.get("act") is True}
                self._save(v)
                self._sweep(v)
                p.unlink()                                                    # it's a voice now; the file would only be a second copy
                got.append(v["name"])
            except Exception as e:  # noqa: BLE001 - a file from someone else can be anything
                shutil.rmtree(tmp, ignore_errors=True)
                self.error = f"{p.name} couldn't be loaded: {e}"
                log.warning("voice pack %s: %s", p.name, e)
        if got:
            self.version += 1
        return got

    # -------------------------------------------------------------- for the page
    @staticmethod
    def defaults() -> dict:
        return {a: [{"text": t, "how": h, "n": 0} for t, h in d[2]] for a, d in ACTIONS.items()}

    def status(self) -> dict:
        with self._lock:
            return {"pack": self.engine.pack.status(), "ready": self.engine.ready(), "busy": self.now, "done": self.done, "total": self.total, "error": self.error,
                    "version": self.version, "takes": self.takes[-9:], "playing": bool(self.playing())}

    def info(self) -> dict:
        out = []
        for v in self.voices():
            said, have = self.said(v), {p.name for p in (self._dir(v["id"]) / "lines").glob("*.wav")}
            out.append({**{k: v[k] for k in ("id", "name", "desc", "act")}, "own": sorted(v["phrases"]), "memories": len(self._memory(v["id"])), "missing": len(self.missing(v)),
                        "said": {a: [{**r, "f": (f := file_for(r["text"], r["how"], r["n"], v["act"])), "ok": f in have} for r in rows] for a, rows in said.items()}})
        return {**self.status(), "voices": out, "storage": self.storage(), "actions": {a: {"group": g, "when": w} for a, (g, w, _) in ACTIONS.items()}}


assert set(MOOD) == set(PERSONAS)
