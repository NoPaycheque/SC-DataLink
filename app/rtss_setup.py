"""Install / update / start RivaTuner Statistics Server (RTSS) for the in-game FPS display.

RTSS draws inside the game's own frames, so - unlike any window on top of a borderless game - it does not
make Windows composite the game (measured: a window overlay added ~6-7 ms present->display latency and
about 2x less even frame pacing in a busy Star Citizen scene; RTSS avoids that).

RTSS is freeware by Unwinder (Guru3D). SC DataLink does NOT redistribute it: it installs and updates it
from Microsoft's winget catalogue (package Guru3D.RTSS - official Guru3D mirror, installer hash pinned by
winget), and only after the user agreed.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger("scdatalink.rtss")

WINGET_ID = "Guru3D.RTSS"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CHECK_EVERY = 24 * 3600


def _candidates() -> list[Path]:
    out = []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            out.append(Path(base) / "RivaTuner Statistics Server" / "RTSS.exe")
    try:  # installer registry entry (covers custom install folders)
        import winreg
        for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Unwinder\RTSS"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Unwinder\RTSS")):
            try:
                with winreg.OpenKey(root, key) as k:
                    out.insert(0, Path(winreg.QueryValueEx(k, "InstallDir")[0]) / "RTSS.exe")
            except OSError:
                pass
    except ImportError:
        pass
    return out


def find_rtss() -> Path | None:
    return next((p for p in _candidates() if p.is_file()), None)


_running_cache = (0.0, False)


def is_running() -> bool:
    """Is RTSS.exe running? Cached for 2 s (the overlay asks twice a second)."""
    global _running_cache
    if time.time() - _running_cache[0] < 2.0:
        return _running_cache[1]
    try:
        import psutil
        r = any((p.info.get("name") or "").lower() == "rtss.exe" for p in psutil.process_iter(["name"]))
    except ImportError:
        r = False
    _running_cache = (time.time(), r)
    return r


def _winget(*args, timeout=600) -> tuple[int, str]:
    try:
        r = subprocess.run(["winget", *args, "--accept-source-agreements", "--disable-interactivity"],
                           capture_output=True, text=True, errors="replace", timeout=timeout, creationflags=NO_WINDOW)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except FileNotFoundError:
        return -1, "winget (Windows Package Manager) is not available on this PC"
    except subprocess.TimeoutExpired:
        return -2, "winget timed out"


class RtssManager:
    """Installs / updates / starts / stops RivaTuner via winget. Never installs without the user's yes
    (asked once, setting rtss_prompted); checks for updates once a day in the background."""

    def __init__(self, settings, on_change=lambda: None):
        self.settings = settings
        self.on_change = on_change
        self.busy = False
        self.status = ""
        self.installed_version: str | None = None
        self.available_version: str | None = None   # newer version winget offers
        self._last_check = 0.0
        self._lock = threading.Lock()

    # -------------------------------------------------------------- state
    def installed(self) -> bool:
        return find_rtss() is not None

    def info(self) -> dict:
        return {"installed": self.installed(), "running": is_running(), "busy": self.busy, "status": self.status,
                "version": self.installed_version, "update": self.available_version}

    def ensure_running(self) -> bool:
        """RTSS only draws while it runs; start it (it sits in the tray) if it's installed but not running."""
        if is_running():
            return True
        exe = find_rtss()
        if not exe:
            return False
        try:
            subprocess.Popen([str(exe)], cwd=str(exe.parent), creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
            return True
        except OSError as e:
            self.status = f"couldn't start RTSS: {e}"
            return False

    def stop(self) -> int:
        """End RivaTuner (and its hook loaders) when SC DataLink closes, so nothing is left running.
        Returns how many processes were ended."""
        global _running_cache
        try:
            import psutil
        except ImportError:
            return 0
        names = {"rtss.exe", "rtsshooksloader64.exe", "rtsshooksloader.exe", "encoderserver.exe", "encoderserver64.exe"}
        procs = [p for p in psutil.process_iter(["name"]) if (p.info.get("name") or "").lower() in names]
        for p in procs:
            try:
                p.terminate()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        gone, alive = psutil.wait_procs(procs, timeout=2)
        for p in alive:
            try:
                p.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        _running_cache = (0.0, False)
        if procs:
            log.info("ended RivaTuner (%d processes)", len(procs))
        return len(procs)

    # ------------------------------------------------------- install/update
    def _run(self, verb: str):
        with self._lock:
            if self.busy:
                return
            self.busy = True
        self.status = f"{'installing' if verb == 'install' else 'updating'} RivaTuner…"
        self.on_change()
        try:
            code, out = _winget(verb, "--id", WINGET_ID, "--exact", "--silent", "--accept-package-agreements")
            ok = code == 0 or "Successfully installed" in out or "No newer package versions" in out
            if ok and self.installed():
                self.status = "RivaTuner installed" if verb == "install" else "RivaTuner updated"
                self.available_version = None
                self.ensure_running()
            else:
                tail = " ".join(out.split())[-160:]
                self.status = f"RivaTuner {verb} failed ({code}): {tail}"
                log.warning("RTSS %s failed: %s", verb, out[-800:])
        finally:
            self.busy = False
            self.refresh_version()
            self.on_change()

    def install(self):
        threading.Thread(target=self._run, args=("install",), name="RtssInstall", daemon=True).start()

    def update(self):
        threading.Thread(target=self._run, args=("upgrade",), name="RtssUpdate", daemon=True).start()

    def refresh_version(self):
        code, out = _winget("list", "--id", WINGET_ID, "--exact", timeout=120)
        m = re.search(rf"{re.escape(WINGET_ID)}\s+(\S+)(?:\s+(\S+))?\s+winget", out)
        if m:
            self.installed_version = m.group(1)
            self.available_version = m.group(2) if m.group(2) and m.group(2) != m.group(1) else None

    def maybe_check_update(self):
        """Once a day (background): is there a newer RTSS in winget?"""
        if self.busy or not self.installed() or time.time() - self._last_check < CHECK_EVERY:
            return
        self._last_check = time.time()

        def go():
            self.refresh_version()
            if self.available_version:
                self.status = f"RivaTuner {self.available_version} available"
            self.on_change()
        threading.Thread(target=go, name="RtssUpdateCheck", daemon=True).start()
