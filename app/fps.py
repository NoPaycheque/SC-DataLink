"""Live FPS for Star Citizen via Intel PresentMon (ETW based: no injection, anti-cheat safe).

PresentMon (MIT, signed by Intel) is bundled as vendor/PresentMon.exe and runs only while the
overlay is on. It is put in a Windows Job Object so it dies with SC DataLink - never left behind.

Numbers (rolling 1 s window):
  base FPS  = frames Star Citizen itself rendered per second (FrameType Application / unlabelled)
  shown FPS = 1000 / average DisplayedTime  (how long each frame stayed on screen). With any frame
              generation - labelled (AMD AFMF, Intel XeFG) or not (NVIDIA Smooth Motion) - extra frames
              are inserted, each frame is shown for less time, so shown > base.
  Lossless Scaling: it presents the game in its own window, so shown FPS = Lossless Scaling's
              displayed rate while the game's own rate stays the base.
Needs admin (or the 'Performance Log Users' group) for the ETW trace session.
"""
from __future__ import annotations

import csv
import ctypes
try:
    import ctypes.wintypes as wt
except (ImportError, ValueError):  # not Windows
    wt = None
import io
import logging
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from .config import resource_path

log = logging.getLogger("scdatalink.fps")

GAME = "StarCitizen.exe"
LOSSLESS = "LosslessScaling.exe"
SESSION = "SCDataLink"
OLD_SESSIONS = ("VerseLedger",)   # session names of earlier versions - cleaned up too, in case one was left running
GENERATED_LABELS = {"amd_afmf": "AMD AFMF", "intel_xefg": "Intel XeSS-FG", "afmf": "AMD AFMF", "xefg": "Intel XeSS-FG"}
NOT_GENERATED = {"", "na", "application", "notset", "unspecified", "repeated"}
TIME_COLUMNS = ("TimeInMs", "CPUStartTimeInMs", "CPUStartTime", "TimeInSeconds")
DISPLAY_COLUMNS = ("DisplayedTime", "MsBetweenDisplayChange")


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def presentmon_path() -> Path:
    return resource_path("vendor", "PresentMon.exe")


def end_trace_session(timeout: float = 8.0) -> bool:
    """Stop our ETW trace session. Killing PresentMon does NOT end it - Windows keeps the session running
    (collecting events nobody reads) until it is stopped explicitly. Called when the overlay is turned off,
    when the app closes, and at startup (cleans up after a crash)."""
    exe = presentmon_path()
    if not exe.is_file() or not is_admin():
        return False
    ok = False
    for name in (SESSION, *OLD_SESSIONS):
        try:
            subprocess.run([str(exe), "--terminate_existing_session", "--session_name", name],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            ok = True
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ok


# ------------------------------------------------------------------ job object
class _JobObject:
    """Child processes assigned to this job are killed when SC DataLink exits (even if it crashes)."""

    def __init__(self):
        self.handle = None
        try:
            k32 = ctypes.windll.kernel32

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]

            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                            ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]

            class EXTENDED(ctypes.Structure):
                _fields_ = [("Basic", BASIC), ("Io", IO_COUNTERS), ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            k32.CreateJobObjectW.restype = wt.HANDLE
            h = k32.CreateJobObjectW(None, None)
            info = EXTENDED()
            info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if h and k32.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
                self.handle = h
        except (AttributeError, OSError):
            self.handle = None

    def add(self, proc: subprocess.Popen):
        if self.handle:
            try:
                ctypes.windll.kernel32.AssignProcessToJobObject(self.handle, wt.HANDLE(proc._handle))
            except (AttributeError, OSError):
                pass


_JOB = _JobObject()


# --------------------------------------------------------------------- stats
class FrameStats:
    """Rolling per-process frame records -> FPS numbers."""

    def __init__(self, window_ms: float = 1000.0):
        self.window = window_ms
        self.rows: dict[str, deque] = {}  # app name (lower) -> deque[(t_ms, generated, label, displayed_ms|None)]
        self.lock = threading.Lock()
        self.last_row_wall = 0.0

    def add(self, app: str, t_ms: float, frame_type: str, displayed_ms: float | None):
        ft = (frame_type or "").strip().lower().replace(" ", "_")
        generated = ft not in NOT_GENERATED
        label = GENERATED_LABELS.get(ft) or (frame_type if generated else None)
        with self.lock:
            dq = self.rows.setdefault(app.lower(), deque())
            dq.append((t_ms, generated, label, displayed_ms))
            while dq and dq[0][0] < t_ms - self.window * 3:
                dq.popleft()
            self.last_row_wall = time.time()

    def _window(self, app: str):
        dq = self.rows.get(app.lower())
        if not dq:
            return []
        end = dq[-1][0]
        return [r for r in dq if r[0] >= end - self.window]

    def compute(self) -> dict | None:
        with self.lock:
            if time.time() - self.last_row_wall > 2.0:
                return None  # no frames recently (game closed, minimized, loading)
            game = self._window(GAME)
            if len(game) < 3:
                return None
            span = (game[-1][0] - game[0][0]) or 1.0
            app_frames = [r for r in game if not r[1]]
            base = (len(app_frames) - 1) * 1000.0 / span if len(app_frames) > 1 else 0.0
            disp = [r[3] for r in game if r[3]]
            shown = 1000.0 / (sum(disp) / len(disp)) if disp else None
            labels = {r[2] for r in game if r[1] and r[2]}
            source = ", ".join(sorted(labels)) if labels else None
            ls = self._window(LOSSLESS)
            if len(ls) >= 3:
                ls_span = (ls[-1][0] - ls[0][0]) or 1.0
                ls_disp = [r[3] for r in ls if r[3]]
                shown = 1000.0 / (sum(ls_disp) / len(ls_disp)) if ls_disp else (len(ls) - 1) * 1000.0 / ls_span
                source = "Lossless Scaling"
            if shown is None:
                shown = base
            fg = bool(base) and shown > base * 1.25
            if fg and not source:
                source = "driver frame gen"
            frametime = 1000.0 / base if base else None
            return {"base_fps": round(base, 1), "shown_fps": round(shown, 1), "frame_gen": fg,
                    "fg_source": source if fg else None, "frametime_ms": round(frametime, 2) if frametime else None,
                    "multiplier": round(shown / base, 1) if fg and base else None}


def _num(v: str | None) -> float | None:
    try:
        return float(v) if v not in (None, "", "NA") else None
    except ValueError:
        return None


class FrameMonitor:
    """Starts/stops PresentMon and feeds FrameStats from its CSV on stdout."""

    def __init__(self, stop: threading.Event):
        self.stop_event = stop
        self.stats = FrameStats()
        self.proc: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None
        self.status = "off"
        self._want = False
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def start(self):
        with self._lock:
            self._want = True
            if self.running:
                return
            exe = presentmon_path()
            if not exe.is_file():
                self.status = "PresentMon.exe missing from the app"
                return
            if not is_admin():
                self.status = "needs admin - run SC DataLink as administrator"
                return
            args = [str(exe), "--output_stdout", "--no_console_stats", "--stop_existing_session",
                    "--session_name", SESSION, "--track_frame_type", "--no_track_input",
                    "--process_name", GAME, "--process_name", LOSSLESS]
            try:
                # stderr merged into stdout: a separate pipe nobody reads could fill up and stall PresentMon.
                self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as e:
                self.status = f"could not start PresentMon: {e}"
                return
            _JOB.add(self.proc)
            self.status = "waiting for Star Citizen frames"
            self.thread = threading.Thread(target=self._read, args=(self.proc,), name="PresentMonReader", daemon=True)
            self.thread.start()

    def stop(self):
        with self._lock:
            self._want = False
            p, self.proc = self.proc, None
            self.status = "off"
        if p and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        if p is not None:
            end_trace_session()  # the ETW session outlives the killed process unless stopped

    def _read(self, proc: subprocess.Popen):
        reader = None
        last_msg = ""
        try:
            for raw in io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace"):
                if self.stop_event.is_set() or proc is not self.proc:
                    break
                line = raw.strip()
                if not line:
                    continue
                if reader is None:
                    if not line.startswith("Application"):
                        last_msg = line  # banner / error text before the CSV header
                        if "access denied" in line.lower():
                            self.status = "access denied - run SC DataLink as administrator"
                        continue
                    header = next(csv.reader([line]))
                    idx = {h: i for i, h in enumerate(header)}
                    # PresentMon 2.6 writes TimeInMs / CPUStartTimeInMs; its docs say CPUStartTime;
                    # 1.x used TimeInSeconds. Accept all of them.
                    tcol = next((c for c in TIME_COLUMNS if c in idx), None)
                    # how long a frame stayed on screen: DisplayedTime (docs) or MsBetweenDisplayChange (2.6)
                    dcol = next((c for c in DISPLAY_COLUMNS if c in idx), None)
                    if not tcol:
                        self.status = "PresentMon output not understood (no time column)"
                        log.warning("PresentMon header without a time column: %s", line[:300])
                    reader = (idx, tcol, dcol)
                    log.info("PresentMon columns: time=%s display=%s", tcol, dcol)
                    continue
                idx, tcol, dcol = reader
                row = next(csv.reader([line]))
                if len(row) < len(idx):
                    last_msg = line
                    continue
                t = _num(row[idx[tcol]]) if tcol else None
                if t is None:
                    continue
                if tcol == "TimeInSeconds":
                    t *= 1000.0
                disp = _num(row[idx[dcol]]) if dcol else None
                ft = row[idx["FrameType"]] if "FrameType" in idx else ""
                self.stats.add(row[idx["Application"]], t, ft, disp)
        except Exception:
            log.exception("PresentMon reader stopped")
        finally:
            if proc is self.proc and self._want and not self.stop_event.is_set():
                if not self.status.startswith("access denied"):
                    self.status = "PresentMon stopped" + (f": {last_msg[:120]}" if last_msg else "")
                log.warning("FPS monitor: %s", self.status)  # so problems show up in app.log too

    def snapshot(self) -> dict:
        s = self.stats.compute() if self.running else None
        if s and self.status != "measuring":
            self.status = "measuring"
        return {"status": self.status, "on": self._want, **(s or {})}
