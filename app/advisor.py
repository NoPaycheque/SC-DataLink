# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""PC advisor (Settings -> PC advisor): scans the PC when the player asks and suggests changes that help Star Citizen
run faster. See docs/pc-advisor.md.

It only READS Windows settings and hardware info (CIM / WMI, the registry, display modes), OBS's config and the size of
the game's shader cache folders. It changes nothing: every suggestion is the player's to make, with a button that opens
the right Windows page. Nothing touches the game, its files or other players (docs/terms-of-service.md).

collect() gathers the facts (slow: a few seconds), evaluate(facts) turns them into advice (pure: tested).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from datetime import date, datetime
from pathlib import Path

from .osinfo import IS_WINDOWS

log = logging.getLogger(__name__)

# Windows' built-in power plans (the names are translated, the GUIDs aren't)
PLAN_SAVER = "a1841308-3541-4fab-bc81-f71556f20b4a"
PLAN_BALANCED = "381b4222-f694-41f0-9685-ff5bb260df2e"
PLAN_HIGH = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
PLAN_ULTIMATE = "e9a42b02-d5df-448d-aa00-03f14749eb61"
OVERLAY_BEST_PERF = "ded574b5-45a0-4f42-8737-46345c09c238"     # Settings -> Power mode: Best performance
OVERLAY_EFFICIENCY = "961cc777-2547-4f9d-8174-7d86181b8a7a"    # Best power efficiency

# What the advisor's buttons may open (the dashboard sends a key, never a command)
OPENERS = {
    "gamemode": ("uri", "ms-settings:gaming-gamemode"),
    "graphics": ("uri", "ms-settings:display-advancedgraphics"),
    "captures": ("uri", "ms-settings:gaming-gamedvr"),
    "display": ("uri", "ms-settings:display-advanced"),
    "storage": ("uri", "ms-settings:storagesense"),
    "power": ("uri", "ms-settings:powersleep"),
    "powerplan": ("cmd", ["control.exe", "/name", "Microsoft.PowerOptions"]),
    "pagefile": ("cmd", ["SystemPropertiesPerformance.exe"]),
    "coreisolation": ("uri", "windowsdefender://coreisolation"),
    "taskmgr": ("cmd", ["taskmgr.exe"]),
    "shaders": ("folder", None),
}
DRIVER_PAGES = {
    "amd": "https://www.amd.com/en/support/download/drivers.html",
    "nvidia": "https://www.nvidia.com/en-us/drivers/",
    "intel": "https://www.intel.com/content/www/us/en/download-center/home.html",
}

PS_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$o = [ordered]@{}
$o.cpu = Get-CimInstance Win32_Processor | Select-Object -First 1 Name,NumberOfCores,NumberOfLogicalProcessors
$o.mem = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object { [ordered]@{ cap = [double]$_.Capacity;
  speed = $_.Speed; conf = $_.ConfiguredClockSpeed; part = "$($_.PartNumber)".Trim(); type = $_.SMBIOSMemoryType } })
$cs = Get-CimInstance Win32_ComputerSystem
$o.cs = [ordered]@{ total = [double]$cs.TotalPhysicalMemory; autopf = $cs.AutomaticManagedPagefile; kind = $cs.PCSystemType }
$o.pf = @(Get-CimInstance Win32_PageFileUsage | ForEach-Object { [ordered]@{ name = $_.Name; mb = $_.AllocatedBaseSize } })
$o.gpu = @(Get-CimInstance Win32_VideoController | ForEach-Object { [ordered]@{ name = $_.Name; ver = $_.DriverVersion;
  date = $(if ($_.DriverDate) { $_.DriverDate.ToString('yyyy-MM-dd') } else { '' }) } })
$o.disks = @(Get-PhysicalDisk | ForEach-Object { [ordered]@{ id = "$($_.DeviceId)"; name = $_.FriendlyName;
  media = "$($_.MediaType)"; bus = "$($_.BusType)" } })
$o.parts = @(Get-Partition | Where-Object DriveLetter | ForEach-Object { [ordered]@{ letter = "$($_.DriveLetter)"; disk = "$($_.DiskNumber)" } })
$dg = Get-CimInstance -Namespace root\Microsoft\Windows\DeviceGuard -ClassName Win32_DeviceGuard
$o.hvci = if ($dg) { @($dg.SecurityServicesRunning) -contains 2 } else { $null }
$o | ConvertTo-Json -Depth 4 -Compress
"""


# ------------------------------------------------------------------ collecting (Windows only)
def _run_ps() -> dict:
    try:
        out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                              "-Command", PS_SCRIPT], capture_output=True, text=True, timeout=45,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return json.loads(out.strip() or "{}")
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        log.warning("advisor: PowerShell scan failed: %s", e)
        return {}


def _reg(root: str, path: str, name: str):
    """One registry value, or None if it isn't there."""
    import winreg
    hive = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[root]
    try:
        with winreg.OpenKey(hive, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _vram() -> dict:
    """Video memory per adapter name, from the display driver's registry key (WMI's AdapterRAM stops at 4 GB)."""
    import winreg
    out = {}
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    for i in range(32):
        sub = f"{base}\\{i:04d}"
        name, size = _reg("HKLM", sub, "DriverDesc"), _reg("HKLM", sub, "HardwareInformation.qwMemorySize")
        if name and isinstance(size, int) and size > 0:
            out[name] = round(size / 2**30, 1)
    return out


def _power() -> dict:
    guid = ""
    try:
        out = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\s*\((.*)\)", out, re.I)
        guid, name = (m.group(1).lower(), m.group(2).strip()) if m else ("", "")
    except (OSError, subprocess.SubprocessError):
        name = ""
    overlay = _reg("HKLM", r"SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes", "ActiveOverlayAcPowerScheme")
    return {"guid": guid, "name": name, "overlay": (overlay or "").lower()}


def _displays() -> list[dict]:
    """Every attached monitor: its refresh rate now, and the highest it offers at the same resolution."""
    import ctypes
    from ctypes import wintypes as wt

    class DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("DeviceName", wt.WCHAR * 32), ("DeviceString", wt.WCHAR * 128),
                    ("StateFlags", wt.DWORD), ("DeviceID", wt.WCHAR * 128), ("DeviceKey", wt.WCHAR * 128)]

    class DEVMODEW(ctypes.Structure):
        _fields_ = [("dmDeviceName", wt.WCHAR * 32), ("dmSpecVersion", wt.WORD), ("dmDriverVersion", wt.WORD),
                    ("dmSize", wt.WORD), ("dmDriverExtra", wt.WORD), ("dmFields", wt.DWORD),
                    ("dmPositionX", wt.LONG), ("dmPositionY", wt.LONG), ("dmDisplayOrientation", wt.DWORD),
                    ("dmDisplayFixedOutput", wt.DWORD), ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                    ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short),
                    ("dmFormName", wt.WCHAR * 32), ("dmLogPixels", wt.WORD), ("dmBitsPerPel", wt.DWORD),
                    ("dmPelsWidth", wt.DWORD), ("dmPelsHeight", wt.DWORD), ("dmDisplayFlags", wt.DWORD),
                    ("dmDisplayFrequency", wt.DWORD), ("dmICMMethod", wt.DWORD), ("dmICMIntent", wt.DWORD),
                    ("dmMediaType", wt.DWORD), ("dmDitherType", wt.DWORD), ("dmReserved1", wt.DWORD),
                    ("dmReserved2", wt.DWORD), ("dmPanningWidth", wt.DWORD), ("dmPanningHeight", wt.DWORD)]

    user32 = ctypes.windll.user32
    out, i = [], 0
    while i < 16:
        dd = DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(dd)
        if not user32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
            break
        i += 1
        if not dd.StateFlags & 1:                     # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
            continue
        cur = DEVMODEW()
        cur.dmSize = ctypes.sizeof(cur)
        if not user32.EnumDisplaySettingsW(dd.DeviceName, -1, ctypes.byref(cur)):   # ENUM_CURRENT_SETTINGS
            continue
        best, n = cur.dmDisplayFrequency, 0
        while n < 5000:
            m = DEVMODEW()
            m.dmSize = ctypes.sizeof(m)
            if not user32.EnumDisplaySettingsW(dd.DeviceName, n, ctypes.byref(m)):
                break
            n += 1
            if (m.dmPelsWidth, m.dmPelsHeight) == (cur.dmPelsWidth, cur.dmPelsHeight):
                best = max(best, m.dmDisplayFrequency)
        out.append({"name": dd.DeviceString, "w": cur.dmPelsWidth, "h": cur.dmPelsHeight,
                    "hz": cur.dmDisplayFrequency, "max_hz": best, "primary": bool(dd.StateFlags & 4)})
    return out


def shader_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Star Citizen"


def _folder_mb(p: Path) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, f))
            except OSError:
                pass
    return round(total / 2**20)


def _shader_dirs() -> list[dict]:
    """The game's shader cache, one folder per game version (e.g. starcitizen_(sc-alpha-4.10.0)_xxxx_0)."""
    out = []
    try:
        for d in shader_root().iterdir():
            if d.is_dir() and d.name.lower().startswith("starcitizen"):
                m = re.search(r"sc-alpha-([\d.]+)", d.name)
                out.append({"name": d.name, "version": m.group(1) if m else "", "mb": _folder_mb(d),
                            "mtime": d.stat().st_mtime})
    except OSError:
        pass
    return out


def _obs() -> dict | None:
    """OBS's recording encoder and output size (from its config, the current profile)."""
    from .clips import obs_basic_ini
    c = obs_basic_ini()
    if not c:
        return None
    advanced = c.get("Output", "Mode", fallback="Simple").lower() == "advanced"
    if advanced:
        enc = c.get("AdvOut", "RecEncoder", fallback="") or ""
        if enc in ("", "none"):                       # "use stream encoder"
            enc = c.get("AdvOut", "Encoder", fallback="") or ""
    else:
        quality = c.get("SimpleOutput", "RecQuality", fallback="Stream")
        enc = c.get("SimpleOutput", "StreamEncoder" if quality == "Stream" else "RecEncoder", fallback="") or ""
        if not enc:
            enc = c.get("SimpleOutput", "StreamEncoder", fallback="x264") or "x264"

    def num(key):
        try:
            return int(c.get("Video", key, fallback="0"))
        except ValueError:
            return 0
    return {"encoder": enc, "advanced": advanced, "out_w": num("OutputCX"), "out_h": num("OutputCY")}


def _procs(skip_pid: int) -> tuple[list[dict], float | None]:
    """The biggest memory users right now, added up per program (a browser is dozens of processes)."""
    try:
        import psutil
    except ImportError:
        return [], None
    by_name: dict[str, float] = {}
    skip = {"starcitizen.exe", "system", "memory compression", "registry", "system idle process", "secure system",
            "vmmem", "vmmemwsl"}
    for p in psutil.process_iter(["name", "memory_info", "pid"]):
        try:
            name = (p.info.get("name") or "").strip()
            mi = p.info.get("memory_info")
            if not name or not mi or name.lower() in skip or p.info.get("pid") == skip_pid:
                continue
            by_name[name] = by_name.get(name, 0) + mi.rss / 2**20
        except Exception:
            continue
    top = sorted(({"name": n, "mb": round(mb)} for n, mb in by_name.items()), key=lambda r: -r["mb"])[:6]
    try:
        avail = round(psutil.virtual_memory().available / 2**30, 1)
    except Exception:
        avail = None
    return top, avail


def _battery() -> bool | None:
    try:
        import psutil
        b = psutil.sensors_battery()
        return None if b is None else not b.power_plugged
    except Exception:
        return None


def _drive_free(path: str) -> dict | None:
    try:
        u = shutil.disk_usage(path)
        return {"free_gb": round(u.free / 2**30, 1), "total_gb": round(u.total / 2**30, 1)}
    except OSError:
        return None


def collect(install_path: str | None, game_exe: str | None = None, game_running: bool = False) -> dict:
    """Everything evaluate() needs. install_path = the followed install (…/StarCitizen/LIVE)."""
    t0 = time.time()
    ps = _run_ps()
    f: dict = {"game_running": game_running, "today": date.today().isoformat()}
    cpu = ps.get("cpu") or {}
    f["cpu"] = {"name": (cpu.get("Name") or "").strip(), "cores": cpu.get("NumberOfCores"),
                "threads": cpu.get("NumberOfLogicalProcessors")}
    cs = ps.get("cs") or {}
    f["ram"] = {"total_gb": round((cs.get("total") or 0) / 2**30, 1),
                "modules": [{"gb": round((m.get("cap") or 0) / 2**30), "speed": m.get("speed"),
                             "configured": m.get("conf"), "part": m.get("part") or "", "type": m.get("type")}
                            for m in (ps.get("mem") or [])]}
    f["laptop"] = cs.get("kind") == 2
    pfs = ps.get("pf") or []
    f["pagefile"] = {"auto": cs.get("autopf"), "mb": sum(int(p.get("mb") or 0) for p in pfs), "count": len(pfs)}
    vram = _vram()
    f["gpus"] = [{"name": g.get("name") or "", "driver": g.get("ver") or "", "driver_date": g.get("date") or "",
                  "vram_gb": vram.get(g.get("name") or "")} for g in (ps.get("gpu") or [])]
    disks = {d.get("id"): d for d in (ps.get("disks") or [])}
    parts = {p.get("letter", "").upper(): p.get("disk") for p in (ps.get("parts") or [])}

    def drive(path: str | None) -> dict | None:
        if not path:
            return None
        letter = os.path.splitdrive(path)[0].rstrip(":").upper()
        info = {"letter": letter, **(_drive_free(letter + ":\\") or {})}
        d = disks.get(parts.get(letter))
        if d:
            info.update({"model": d.get("name"), "media": d.get("media"), "bus": d.get("bus")})
        return info
    f["game_drive"] = drive(install_path)
    f["system_drive"] = drive(os.environ.get("SystemDrive", "C:") + "\\")
    f["hvci"] = ps.get("hvci")
    f["power"] = _power()
    f["on_battery"] = _battery()
    gm = _reg("HKCU", r"Software\Microsoft\GameBar", "AutoGameModeEnabled")
    f["game_mode"] = None if gm is None else bool(gm)
    f["hags"] = _reg("HKLM", r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode")
    bg = _reg("HKCU", r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "HistoricalCaptureEnabled")
    f["bg_recording"] = None if bg is None else bool(bg)
    if game_exe:
        pref = _reg("HKCU", r"Software\Microsoft\DirectX\UserGpuPreferences", game_exe)
        m = re.search(r"GpuPreference=(\d)", pref or "")
        f["gpu_pref"] = int(m.group(1)) if m else None
    try:
        f["displays"] = _displays()
    except Exception as e:
        log.warning("advisor: display modes: %s", e)
        f["displays"] = []
    f["shaders"] = _shader_dirs()
    try:
        f["obs"] = _obs()
    except Exception:
        f["obs"] = None
    f["procs"], f["avail_gb"] = _procs(os.getpid())
    f["scan_s"] = round(time.time() - t0, 1)
    return f


# ------------------------------------------------------------------ advice
def _item(id_, status, title, found="", advice="", impact="", action=None, link=None) -> dict:
    return {"id": id_, "status": status, "title": title, "found": found, "advice": advice, "impact": impact,
            "action": action, "link": link}


def _rated_speed(part: str) -> int | None:
    """The speed a RAM kit is sold at, from its part number (F5-6000J3038F16G, UD5-6000, CMK32GX5M2B5600C36...)."""
    for m in re.finditer(r"(?<!\d)(\d{4})(?!\d)", part or ""):
        v = int(m.group(1))
        if 2400 <= v <= 9600:
            return v
    return None


def _gpu_vendor(name: str) -> str | None:
    n = name.lower()
    return "nvidia" if "nvidia" in n or "geforce" in n or "rtx" in n else \
        "amd" if "amd" in n or "radeon" in n else "intel" if "intel" in n or "arc" in n else None


def evaluate(f: dict) -> list[dict]:
    items: list[dict] = []
    today = date.fromisoformat(f.get("today") or date.today().isoformat())

    # --- where the game is installed
    g = f.get("game_drive")
    if g and g.get("media"):
        media, bus = (g.get("media") or "").upper(), (g.get("bus") or "").upper()
        where = f"drive {g['letter']}: {g.get('model') or ''} ({bus or '?'} {media})".replace("  ", " ")
        if media == "HDD":
            items.append(_item("drive", "bad", "Star Citizen is on a hard disk", where,
                               "Move the game to an SSD (NVMe if you can). The game streams the universe from disk "
                               "while you fly; on a hard disk that means long loads, missing textures and big "
                               "stutters. The RSI Launcher can move it: Settings -> Games -> Library folder.", "big"))
        elif bus == "USB":
            items.append(_item("drive", "warn", "Star Citizen is on a USB drive", where,
                               "An internal SSD is much faster for streaming the game's data.", "big"))
        elif media == "SSD":
            items.append(_item("drive", "good", "Game on an SSD", where,
                               "" if bus == "NVME" else "NVMe is a little faster than SATA, but a SATA SSD is fine."))
        else:
            items.append(_item("drive", "info", "Couldn't tell what kind of drive the game is on", where))
    if g and g.get("free_gb") is not None:
        fr = g["free_gb"]
        if fr < 15:
            items.append(_item("space", "bad", f"Only {fr:.0f} GB free on the game drive", f"drive {g['letter']}:",
                               "Patches need room to download and unpack, and a full drive slows down. Free up "
                               "at least 30-50 GB.", "medium", action="storage"))
        elif fr < 40:
            items.append(_item("space", "warn", f"{fr:.0f} GB free on the game drive", f"drive {g['letter']}:",
                               "Big patches can need more than this. Aim for 50 GB free.", "small", action="storage"))
    s = f.get("system_drive")
    if s and s.get("free_gb") is not None and s["free_gb"] < 15 and (not g or s.get("letter") != g.get("letter")):
        items.append(_item("sysspace", "warn", f"Only {s['free_gb']:.0f} GB free on {s['letter']}:",
                           "Windows' drive holds the page file and the shader cache",
                           "Free up space on it: when it fills up the game can stutter or crash.", "medium",
                           action="storage"))

    # --- memory
    ram = f.get("ram") or {}
    total = ram.get("total_gb") or 0
    installed = sum(m.get("gb") or 0 for m in ram.get("modules") or [])
    total = installed if installed >= total else total      # 32 GB installed shows as 31.x usable
    if total:
        if total < 15:
            items.append(_item("ram", "bad", f"{total:.0f} GB of RAM", "Star Citizen needs 16 GB at the very least",
                               "Upgrade to 32 GB. Until then: close browsers and other programs before playing, and "
                               "keep a big page file (below).", "big"))
        elif total < 30:
            items.append(_item("ram", "warn", f"{total:.0f} GB of RAM", "The game alone often uses 14-20 GB",
                               "32 GB is the sweet spot for Star Citizen. With 16 GB, close your browser and other "
                               "big programs while playing, and keep the page file on an SSD.", "big"))
        else:
            items.append(_item("ram", "good", f"{total:.0f} GB of RAM", "Enough for Star Citizen"))
    mods = ram.get("modules") or []
    if mods:
        conf = min((m.get("configured") or m.get("speed") or 0) for m in mods)
        rated = max((_rated_speed(m.get("part", "")) or 0) for m in mods)
        ddr5 = any(m.get("type") == 34 for m in mods) or conf >= 4000
        if rated and conf and rated - conf >= 200:
            items.append(_item("xmp", "bad", "Your RAM runs slower than it's rated for",
                               f"running at {conf} MT/s; the kit ({mods[0].get('part')}) is sold as {rated}",
                               f"Turn on {'EXPO' if ddr5 else 'XMP / DOCP'} in your BIOS / UEFI (often on the first "
                               "page, or under memory / overclocking). Star Citizen leans on memory speed more than "
                               "most games: this is free FPS, often 10-20% in cities.", "big"))
        elif conf and ((ddr5 and conf <= 4800) or (not ddr5 and conf <= 2400)):
            items.append(_item("xmp", "warn", "Your RAM is probably at its default speed",
                               f"running at {conf} MT/s, the safe default for {'DDR5' if ddr5 else 'DDR4'}",
                               f"If your kit is sold faster, turn on {'EXPO' if ddr5 else 'XMP / DOCP'} in the BIOS. "
                               "Check the sticker on the RAM or its box for the rated speed.", "big"))
        elif conf:
            items.append(_item("xmp", "good", f"RAM at {conf} MT/s", "Running at its rated speed" if rated else ""))
        if len(mods) == 1:
            items.append(_item("channels", "warn", "Only one RAM stick", "Memory runs in single channel: half "
                               "the bandwidth", "Two matching sticks (dual channel) can add a lot of FPS in "
                               "Star Citizen. Put them in the slots your motherboard manual recommends (usually "
                               "A2 and B2).", "big"))

    pf = f.get("pagefile") or {}
    if pf:
        swap_gb = (pf.get("mb") or 0) / 1024
        if not pf.get("count") and not pf.get("auto"):
            items.append(_item("pagefile", "bad", "The page file is switched off", "No virtual memory",
                               "Star Citizen crashes when memory runs out without one. Turn it back on: "
                               "'System managed size' on an SSD is the easy choice.", "big", action="pagefile"))
        elif total and total < 30 and not pf.get("auto") and swap_gb < 16:
            items.append(_item("pagefile", "warn", f"Small page file ({swap_gb:.0f} GB)",
                               f"with {total:.0f} GB of RAM",
                               "With 16 GB of RAM, give the page file at least 16-32 GB (or 'System managed') on an "
                               "SSD, so the game doesn't crash when memory runs out.", "medium", action="pagefile"))
        else:
            items.append(_item("pagefile", "good", "Page file on",
                               "System managed" if pf.get("auto") else f"{swap_gb:.0f} GB"))

    # --- processor
    cpu = f.get("cpu") or {}
    if cpu.get("cores"):
        c = cpu["cores"]
        name = cpu.get("name") or "CPU"
        if c < 6:
            items.append(_item("cpu", "warn", f"{c}-core processor", name,
                               "Star Citizen uses many cores; with fewer than 6, close everything else while "
                               "playing. The CPU is usually what limits FPS in cities.", "medium"))
        else:
            x3d = "X3D" in name.upper()
            items.append(_item("cpu", "good", f"{c} cores / {cpu.get('threads')} threads", name,
                               "X3D chips are among the best for Star Citizen." if x3d else ""))

    # --- graphics card
    gpus = [x for x in (f.get("gpus") or []) if "basic display" not in x["name"].lower()
            and "basic render" not in x["name"].lower()]
    if not gpus and f.get("gpus"):
        items.append(_item("gpu", "bad", "No graphics driver installed", "Windows is using its basic display driver",
                           "Install the driver for your graphics card.", "big"))
    for x in gpus:
        vendor = _gpu_vendor(x["name"])
        try:
            age = (today - date.fromisoformat(x["driver_date"])).days if x.get("driver_date") else None
        except ValueError:
            age = None
        vram = x.get("vram_gb")
        found = f"{x['name']}" + (f", {vram:g} GB" if vram else "") + (f", driver from {x['driver_date']}" if age is not None else "")
        if age is not None and age > 365:
            items.append(_item("driver", "bad", "Graphics driver over a year old", found,
                               "Update it: new drivers regularly fix Star Citizen crashes and add FPS, especially "
                               "with Vulkan.", "medium", link=DRIVER_PAGES.get(vendor or "")))
        elif age is not None and age > 150:
            items.append(_item("driver", "warn", f"Graphics driver is {age // 30} months old", found,
                               "Worth updating: check your GPU maker's site for the newest driver.", "small",
                               link=DRIVER_PAGES.get(vendor or "")))
        else:
            items.append(_item("driver", "good", "Graphics driver is recent", found))
        # Intel iGPUs share system memory, so the 7.5 GB line doesn't apply to them - only the hard 3 GB floor does
        if vram is not None and (vram < 3 or (vram < 7.5 and vendor != "intel")):
            items.append(_item("vram", "warn", f"{vram:g} GB of video memory", x["name"],
                               "Star Citizen fills 8 GB easily. In game, lower Texture quality and Planet terrain "
                               "textures one step, and keep the resolution / upscaling modest to avoid stutters.",
                               "medium"))
    if len(gpus) > 1 and f.get("laptop") and f.get("gpu_pref") != 2:
        items.append(_item("gpupref", "warn", "Make sure the game uses the fast graphics card",
                           "This laptop has more than one GPU",
                           "Settings -> System -> Display -> Graphics: add StarCitizen.exe and pick 'High "
                           "performance'.", "big", action="graphics"))

    # --- Windows settings
    pw = f.get("power") or {}
    plan, overlay = pw.get("guid", ""), pw.get("overlay", "")
    pname = pw.get("name") or "unknown"
    if plan == PLAN_SAVER or overlay == OVERLAY_EFFICIENCY:
        items.append(_item("power", "bad", "Power saving is on", f"power plan: {pname}",
                           "Pick 'High performance' (or Power mode 'Best performance' in Settings). Power saving "
                           "holds the CPU's clock down.", "big", action="powerplan"))
    elif plan in (PLAN_HIGH, PLAN_ULTIMATE) or overlay == OVERLAY_BEST_PERF:
        items.append(_item("power", "good", "Power plan set for performance", pname))
    elif plan:
        items.append(_item("power", "info", "Balanced power plan", f"power plan: {pname}",
                           "Usually fine on a desktop. If FPS dips when the CPU ramps up, try 'High performance' "
                           "or Power mode 'Best performance' (Settings -> System -> Power).", "small",
                           action="power"))
    if f.get("laptop") and f.get("on_battery"):
        items.append(_item("battery", "warn", "Running on battery", "Laptops slow the GPU and CPU down on battery",
                           "Plug the charger in while playing.", "big"))
    if f.get("game_mode") is False:
        items.append(_item("gamemode", "warn", "Windows Game Mode is off", "",
                           "Turn it on: it gives the game priority over background work and pauses Windows Update "
                           "installs while you play.", "small", action="gamemode"))
    else:
        items.append(_item("gamemode", "good", "Windows Game Mode is on"))
    hags = f.get("hags")
    if hags == 1:
        items.append(_item("hags", "info", "Hardware-accelerated GPU scheduling is off", "",
                           "Turn it on (Settings -> Display -> Graphics -> Default graphics settings) and restart. "
                           "It's needed for frame generation and can smooth frame times a little.", "small",
                           action="graphics"))
    elif hags == 2:
        items.append(_item("hags", "good", "Hardware-accelerated GPU scheduling is on"))
    if f.get("bg_recording") is False:
        items.append(_item("gamedvr", "good", "Xbox Game Bar isn't recording in the background"))
    if f.get("bg_recording"):
        items.append(_item("gamedvr", "warn", "Xbox Game Bar records in the background",
                           "'Record what happened' keeps recording the whole time you play",
                           "Turn it off (Settings -> Gaming -> Captures) - SC DataLink's clips use OBS instead.",
                           "medium", action="captures"))
    if f.get("hvci"):
        items.append(_item("hvci", "info", "Memory integrity (Core isolation) is on",
                           "A Windows security feature that costs some games 5-10% FPS",
                           "Microsoft's own advice for gamers is that you can turn it off while gaming and back on "
                           "after. It's a security trade-off: leave it on if you're not sure.", "medium",
                           action="coreisolation"))

    elif f.get("hvci") is False:
        items.append(_item("hvci", "good", "Memory integrity is off", "No Core isolation FPS cost"))

    # --- monitors
    for d in f.get("displays") or []:
        if d.get("hz") and d.get("max_hz") and d["max_hz"] - d["hz"] < 10:
            items.append(_item("refresh", "good", f"Monitor at its full {d['hz']} Hz",
                               f"{d.get('name') or 'monitor'}, {d['w']}x{d['h']}"))
        elif d.get("max_hz") and d.get("hz"):
            items.append(_item("refresh", "warn", f"Monitor runs at {d['hz']} Hz but can do {d['max_hz']} Hz",
                               f"{d.get('name') or 'monitor'}, {d['w']}x{d['h']}",
                               "Set it to the highest rate in Settings -> Display -> Advanced display. You won't "
                               "see more FPS than the refresh rate.", "medium", action="display"))

    # --- the game's shader cache
    sh = sorted(f.get("shaders") or [], key=lambda d: -(d.get("mtime") or 0))
    if len(sh) > 1:
        old = sh[1:]
        mb = sum(d.get("mb") or 0 for d in old)
        vers = ", ".join(sorted({d.get("version") or d["name"] for d in old}))
        items.append(_item("shaders", "info", f"Old shader cache: {mb / 1024:.1f} GB", f"from game version {vers}",
                           "The game doesn't use these any more. With the game closed, you can delete those "
                           "folders. After a big patch, if you see stutters, deleting the current one too makes "
                           "the game rebuild it cleanly.", "small", action="shaders"))
    elif sh:
        items.append(_item("shaders", "good", "Shader cache is tidy",
                           f"{sh[0]['mb'] / 1024:.1f} GB for version {sh[0].get('version') or '?'}",
                           "After a big patch, if you see stutters, delete it (game closed) and let the game rebuild it.",
                           action="shaders"))

    # --- OBS (clips)
    o = f.get("obs")
    if o and o.get("encoder"):
        enc = o["encoder"].lower()
        if "x264" in enc:
            items.append(_item("obs", "bad", "OBS records with your CPU (x264)", f"encoder: {o['encoder']}",
                               "Star Citizen needs every bit of CPU. In OBS: Settings -> Output -> Recording -> "
                               "Video encoder: pick the Hardware one (NVENC on NVIDIA, AMD / AMF on Radeon, QSV on "
                               "Intel). That alone can win back 5-15 FPS.", "big"))
        else:
            items.append(_item("obs", "good", "OBS records with your graphics card", f"encoder: {o['encoder']}"))
        if o.get("out_h", 0) >= 2000:
            items.append(_item("obsres", "info", f"OBS records at {o['out_w']}x{o['out_h']}",
                               "Scaling and encoding 4K costs the graphics card",
                               "Recording at 1440p or 1080p (OBS: Settings -> Video -> Output resolution) is lighter "
                               "and still looks good for clips.", "small"))

    # --- what else is running
    procs = f.get("procs") or []
    big = [p for p in procs if p["mb"] >= 1500]
    avail = f.get("avail_gb")
    if big:
        names = ", ".join(f"{p['name']} {p['mb'] / 1024:.1f} GB" for p in big)
        low = avail is not None and avail < 6 and not f.get("game_running")
        tight = bool(total) and total < 30     # unknown RAM (total = 0) must not read as "less than 30 GB"
        items.append(_item("procs", "warn" if low or tight else "info", "Big programs running", names,
                           "Close what you don't need while playing - browsers with many tabs are the usual "
                           "culprit." + (f" Only {avail:.0f} GB of memory is free right now." if low else ""),
                           "medium" if tight else "small", action="taskmgr"))
    return items


def summary(items: list[dict]) -> dict:
    out = {"bad": 0, "warn": 0, "info": 0, "good": 0}
    for i in items:
        out[i["status"]] = out.get(i["status"], 0) + 1
    return out


def scan(install: dict | None, game_running: bool = False, cfg: dict | None = None) -> dict:
    """The PC checks plus the Star Citizen settings advice (gameperf.py, from the player's own Game.log files).
    cfg = SC DataLink's USER.cfg values."""
    if not IS_WINDOWS:
        return {"ok": False, "error": "the PC advisor is for Windows"}
    t0 = time.time()
    path = (install or {}).get("path")
    exe = os.path.join(path, "Bin64", "StarCitizen.exe") if path else None
    f = collect(path, exe, game_running)
    items = evaluate(f)
    try:
        from . import gameperf
        ram = sum(m.get("gb") or 0 for m in (f.get("ram") or {}).get("modules") or []) or None
        game = gameperf.scan(install, cfg, ram)
    except Exception as e:  # the PC part still shows
        log.exception("advisor: game settings analysis failed")
        game = {"items": [], "error": str(e)}
    items += game.get("items", [])
    return {"ok": True, "ts": datetime.now().astimezone().isoformat(timespec="seconds"), "items": items,
            "summary": summary(items), "scan_s": round(time.time() - t0, 1),
            "game_running": game_running, "game": {k: game.get(k) for k in ("verdict", "basis", "setup")}}


def open_target(key: str) -> dict:
    """Open one of the Windows pages the advice points at (only keys from OPENERS)."""
    if key not in OPENERS or not IS_WINDOWS:
        return {"ok": False, "error": "unknown"}
    kind, target = OPENERS[key]
    try:
        if kind == "uri":
            os.startfile(target)  # type: ignore[attr-defined]
        elif kind == "cmd":
            subprocess.Popen(target, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            folder = shader_root()
            if not folder.is_dir():
                return {"ok": False, "error": "no shader cache folder yet"}
            os.startfile(str(folder))  # type: ignore[attr-defined]
        return {"ok": True}
    except OSError as e:
        return {"ok": False, "error": str(e)}
