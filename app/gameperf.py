# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Star Citizen settings advice for the PC advisor (docs/pc-advisor.md#star-citizen-settings).

Reads the player's recent Game.log files (the current one and the newest LogBackups) for what the game itself writes:
- the level summary each time a level unloads ("=== Level Profile Statistics==="): frames, memory, and how fast the
  CPU main thread, the whole frame and the GPU were, with frame-time buckets;
- the display mode ("Change resolution: 3840x2160 (Borderless at 240.000Hz)"), the upscaler ("FSR initialized
  successfully" - 4.x only, 5.0 no longer names it) and its render scale ("Reallocating render resources with scale factor 0.67 (2560x1440)");
- the memory free when the game started ("31831MB physical memory installed, 18974MB available").

analyze() works out what limits the game (CPU, GPU, memory, an FPS cap) in its slow and fast parts and suggests
settings for that. Only the player's own log is read; nothing is changed.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

RES_RE = re.compile(r"Change resolution: (\d+)x(\d+) \((\w+) at ([\d.]+)Hz\)")
SCALE_RE = re.compile(r"Reallocating render resources with scale factor ([\d.]+) \((\d+)x(\d+)\)")
UPSCALER_RE = re.compile(r"> (FSR\d?|DLSS\d?|XeSS|TSR|NIS)\b[^\n]*initialized successfully")
MEMSTART_RE = re.compile(r"(\d+)MB physical memory installed, (\d+)MB available")
PROFILE_START = "=== Level Profile Statistics"
FRAMES_RE = re.compile(r"Frames\s*:\s*(\d+)")
COMMIT_RE = re.compile(r"Memory \(Committed\)\s*:\s*Min:\s*([\d.]+) MB Max\s*([\d.]+)")
WS_RE = re.compile(r"Memory \(WorkingSet\)\s*:\s*Min:\s*([\d.]+) MB Max\s*([\d.]+)")
ROW_RE = re.compile(r"(CPU \(MainThread\)|CPU \(WholeFrame\)|GPU)\s*:\s*([\d.]+) FPS \(\s*([\d.]+) ms\)((?:\|\s*[\d.]+%)+)")

MIN_FRAMES = 3000          # shorter levels are loading screens / quick hops
MENU_GPU_FPS = 400         # the GPU idling at hundreds of FPS = main menu / loading, not play
SCALES = [(1.0, "native"), (0.77, "Ultra quality"), (0.67, "Quality"), (0.59, "Balanced"), (0.5, "Performance")]


def parse_log(path: Path) -> dict:
    """One Game.log -> {"start": {...}, "levels": [...]}. Each level carries the render state that was active."""
    out: dict = {"file": str(path), "levels": [], "start": None}
    state: dict = {"out_w": None, "out_h": None, "mode": None, "hz": None, "scale": None, "render_w": None,
                   "render_h": None, "upscaler": None}
    prof: dict | None = None
    prof_lines = 0
    try:
        f = path.open("r", encoding="utf-8", errors="replace")
    except OSError:
        return out
    with f:
        for line in f:
            if prof is not None:
                prof_lines += 1
                rest = line.split("> ", 1)[-1]
                if (m := ROW_RE.search(rest)):
                    key = {"CPU (MainThread)": "main", "CPU (WholeFrame)": "whole", "GPU": "gpu"}[m.group(1)]
                    prof[f"{key}_fps"], prof[f"{key}_ms"] = float(m.group(2)), float(m.group(3))
                    prof[f"{key}_buckets"] = [float(x) for x in re.findall(r"([\d.]+)%", m.group(4))]
                    if key == "gpu":
                        out["levels"].append(prof)
                        prof = None
                    continue
                if (m := FRAMES_RE.search(rest)) and rest.startswith("Frames"):
                    prof["frames"] = int(m.group(1))
                elif (m := COMMIT_RE.search(rest)):
                    prof["commit_max_mb"] = float(m.group(2))
                elif (m := WS_RE.search(rest)):
                    prof["ws_min_mb"], prof["ws_max_mb"] = float(m.group(1)), float(m.group(2))
                if prof_lines > 14 or (prof_lines > 2 and "[" in rest[:3]):
                    if "whole_ms" in prof:           # no GPU row in this summary: keep it without
                        out["levels"].append(prof)
                    prof = None
                continue
            if PROFILE_START in line:
                prof, prof_lines = {**state}, 0
            elif "Change resolution" in line and (m := RES_RE.search(line)):
                state.update(out_w=int(m.group(1)), out_h=int(m.group(2)), mode=m.group(3), hz=float(m.group(4)))
            elif "scale factor" in line and (m := SCALE_RE.search(line)):
                state.update(scale=float(m.group(1)), render_w=int(m.group(2)), render_h=int(m.group(3)))
            elif "initialized successfully" in line and (m := UPSCALER_RE.search(line)):
                state["upscaler"] = m.group(1)
            elif out["start"] is None and "physical memory installed" in line and (m := MEMSTART_RE.search(line)):
                out["start"] = {"ram_mb": int(m.group(1)), "avail_mb": int(m.group(2))}
    if prof is not None and "whole_ms" in prof:
        out["levels"].append(prof)
    return out


def recent_logs(install: dict | None, limit: int = 8, max_age_days: int = 21) -> list[Path]:
    """The followed install's Game.log and its newest backups (newest first)."""
    if not install:
        return []
    paths = []
    log = Path(install.get("log") or Path(install["path"]) / "Game.log")
    if log.exists():
        paths.append(log)
    bdir = install.get("backups")
    if bdir:
        cutoff = time.time() - max_age_days * 86400
        try:
            # one stat() per backup, inside the try: a backup deleted between the glob and the stat
            # must not raise out of scan() (and statting twice was wasted work)
            backups = [(p.stat().st_mtime, p) for p in Path(bdir).glob("Game Build*.log")]
        except OSError:
            backups = []
        backups.sort(key=lambda t: -t[0])
        paths += [p for mt, p in backups if mt >= cutoff][: max(0, limit - len(paths))]
    return paths


def play_levels(logs: list[dict]) -> list[dict]:
    """Levels that were real play (long enough, not the menu), oldest first."""
    out = []
    for lg in reversed(logs):                        # logs come newest first
        for lv in lg["levels"]:
            if lv.get("frames", 0) < MIN_FRAMES or not lv.get("whole_ms"):
                continue
            if lv.get("gpu_fps") and lv["gpu_fps"] > MENU_GPU_FPS:
                continue
            out.append(lv)
    return out


def _wavg(levels: list[dict], key: str) -> float | None:
    pts = [(lv[key], lv.get("frames", 1)) for lv in levels if lv.get(key)]
    tot = sum(w for _, w in pts)
    return sum(v * w for v, w in pts) / tot if tot else None


def _bound(lv: dict) -> str:
    """What limited a level. The game only times the GPU while its info overlay (r_DisplayInfo) is on; without
    that, a main thread that takes nearly the whole frame still shows the CPU was the limit."""
    g, w, m = lv.get("gpu_ms"), lv.get("whole_ms"), lv.get("main_ms")
    if not w:
        return "unknown"
    if not g:
        return "cpu" if m and m >= 0.9 * w else "unknown"
    if g >= 0.85 * w:
        return "gpu"
    if g <= 0.7 * w:
        return "cpu"
    return "both"


def _same_setup(a: dict, b: dict) -> bool:
    return (a.get("out_w"), a.get("out_h"), a.get("scale")) == (b.get("out_w"), b.get("out_h"), b.get("scale"))


def _scale_label(s: float | None) -> str:
    if s is None:
        return "?"
    if s >= 0.99:
        return "native (100%)"
    name = min(SCALES, key=lambda x: abs(x[0] - s))
    return f"{round(s * 100)}%" + (f" ({name[1]})" if abs(name[0] - s) < 0.02 else "")


def _item(id_, status, title, found="", advice="", impact="", action=None) -> dict:
    return {"id": id_, "status": status, "title": title, "found": found, "advice": advice, "impact": impact,
            "action": action, "link": None, "group": "game"}


def analyze(logs: list[dict], cfg: dict | None = None, ram_gb: float | None = None) -> dict:
    """logs: parse_log() results, newest first. cfg: USER.cfg values {lower-case name: value} (SC DataLink's own
    block). Returns {"setup", "verdict", "slow", "fast", "items"}."""
    cfg = {k.lower(): v for k, v in (cfg or {}).items()}
    levels = play_levels(logs)
    if not levels:
        return {"items": [_item("game_none", "info", "No play sessions to look at yet",
                                "The game writes a performance summary each time you change server or quit to the "
                                "menu", "Play for a while, then scan again: the advice uses those summaries.")]}
    cur = levels[-1]
    same = [lv for lv in levels if _same_setup(lv, cur)]
    use = same if sum(lv.get("frames", 0) for lv in same) >= 15000 else levels
    use_ids = {id(lv) for lv in use}   # identity, not dict equality: equal-looking levels from other files
    n_sessions = sum(1 for lg in logs if any(id(lv) in use_ids for lv in lg["levels"]))
    frames = sum(lv.get("frames", 0) for lv in use)

    # the slowest quarter of play (by frames) and the faster half
    by_ms = sorted(use, key=lambda lv: lv["whole_ms"], reverse=True)
    acc, slow, fast = 0, [], []
    for lv in by_ms:
        if acc < frames / 4:
            slow.append(lv)
        if acc >= frames / 2 or lv is by_ms[-1]:
            fast.append(lv)
        acc += lv.get("frames", 0)
    fast = fast or slow

    def stats(group: list[dict]) -> dict:
        whole_ms = _wavg(group, "whole_ms")
        main_ms = _wavg([lv for lv in group if lv.get("main_ms")], "main_ms")
        gpu_ms = _wavg([lv for lv in group if lv.get("gpu_ms")], "gpu_ms")
        bounds: dict[str, int] = {}
        for lv in group:
            b = _bound(lv)
            bounds[b] = bounds.get(b, 0) + lv.get("frames", 0)
        main = max(bounds, key=bounds.get) if bounds else "unknown"
        return {"fps": 1000 / whole_ms if whole_ms else None, "cpu_fps": 1000 / main_ms if main_ms else None,
                "gpu_fps": 1000 / gpu_ms if gpu_ms else None, "bound": main}
    s_slow, s_fast = stats(slow), stats(fast)

    # frame-time stability over everything used: buckets |<16|<20|<25|<30|<35|<40|<45|<50|slower (ms)
    def share(lo_idx: int) -> float:
        tot = 0.0
        for lv in use:
            b = lv.get("whole_buckets") or []
            tot += sum(b[lo_idx:]) * lv.get("frames", 0) / 100
        return 100 * tot / frames if frames else 0.0
    hitch = share(8)               # frames over 50 ms
    heavy = share(4)               # frames over 30 ms

    setup = {k: cur.get(k) for k in ("out_w", "out_h", "mode", "hz", "scale", "render_w", "render_h", "upscaler")}
    where = (f"{setup['out_w']}x{setup['out_h']} {setup['mode'] or ''}".strip() if setup["out_w"] else "") + \
            (f", {setup['upscaler'] or 'upscaling'} at {_scale_label(setup['scale'])}" if setup["scale"] and setup["scale"] < 0.99
             else ", no upscaling" if setup["scale"] else "")
    basis = f"from {len(use)} levels in your last {n_sessions} session{'s' if n_sessions != 1 else ''}" + \
            (f" ({where})" if where else "")

    items: list[dict] = []
    sb = s_slow["bound"]
    slow_fps, slow_gpu = s_slow["fps"], s_slow["gpu_fps"]
    fast_fps, fast_gpu = s_fast["fps"], s_fast["gpu_fps"]
    names = {"cpu": "the CPU", "gpu": "the graphics card", "both": "the CPU and graphics card about equally",
             "unknown": "unclear (the game didn't log GPU times)"}
    verdict = (f"In your slowest areas the game ran at {slow_fps:.0f} FPS, limited by {names[sb]}"
               + (f" (the graphics card could have done {slow_gpu:.0f})" if sb == "cpu" and slow_gpu else "")
               + (f"; in lighter areas {fast_fps:.0f} FPS, limited by {names[s_fast['bound']]}." if fast is not slow else "."))
    items.append(_item("game_bound", "info", {"cpu": "Star Citizen is CPU-limited on this PC",
                                              "gpu": "Star Citizen is GPU-limited on this PC",
                                              "both": "CPU and graphics card are evenly matched",
                                              "unknown": "What limits your FPS"}[sb], basis, verdict))

    no_gpu = sum(lv.get("frames", 0) for lv in use if not lv.get("gpu_ms"))
    if frames and no_gpu > 0.5 * frames:
        items.append(_item("game_gpu_timing", "info", "The game measured the graphics card in only part of your play",
                           f"{100 * no_gpu / frames:.0f}% of the frames have no GPU time",
                           "Star Citizen only times the graphics card while its info overlay is on (r_DisplayInfo 1, "
                           "the 'Info overlay' in Game settings). One session with it on gives this advice the full "
                           "picture; you can switch it off again afterwards.", "", action="gamecfg"))

    scale = setup.get("scale")
    # --- CPU-limited where it's slow: upscaling only softens the picture there
    if sb == "cpu" and scale and scale < 0.99 and slow_gpu and slow_fps:
        best = None
        for s, label in SCALES:
            if s <= scale + 0.01:
                break
            k = (scale / s) ** 2                              # GPU time grows with the pixel count
            est_slow = slow_gpu * k
            # lighter areas: their own GPU time if the game logged it, else the busy areas' (conservative)
            est_fast = (fast_gpu or slow_gpu) * k
            if est_slow >= 1.15 * slow_fps and (not fast_fps or est_fast >= 1.05 * min(fast_fps, cap_or(cfg))):
                best = (s, label, est_slow)
                break
        if best:
            s, label, est_slow = best
            items.append(_item("game_upscale_up", "warn", "You don't need this much upscaling",
                               f"rendering at {_scale_label(scale)}; the CPU allows {slow_fps:.0f} FPS in busy areas, "
                               f"the graphics card {slow_gpu:.0f}",
                               f"Your CPU sets the pace, so rendering below your screen's resolution mostly makes the "
                               f"picture softer. In game: Options -> Graphics -> Upscaling, pick "
                               f"{'Native / off' if s >= 0.99 else label + ' (' + str(round(s * 100)) + '%)'}. Rough "
                               f"estimate: the graphics card would still manage about {est_slow:.0f} FPS where it's "
                               f"busy, more than the CPU's {slow_fps:.0f}, so you keep your FPS with a sharper picture.",
                               "sharper picture"))
    # --- GPU-limited where it's slow
    if sb == "gpu" and slow_fps:
        if not scale or scale >= 0.99:
            items.append(_item("game_upscale_on", "warn", "Turn upscaling on",
                               f"the graphics card limits you at {slow_fps:.0f} FPS, rendering at full resolution",
                               "In game: Options -> Graphics -> Upscaling: FSR or DLSS on Quality. It renders at about "
                               "67% and sharpens back up: often 30-50% more FPS for a small loss of sharpness.", "big"))
        elif scale > 0.55:
            nxt = next(((s, l) for s, l in SCALES if s < scale - 0.02), None)
            if nxt:
                items.append(_item("game_upscale_down", "info", "Upscaling one step further would help",
                                   f"rendering at {_scale_label(scale)}, graphics card-limited at {slow_fps:.0f} FPS",
                                   f"Try {nxt[1]} ({round(nxt[0] * 100)}%): rough estimate "
                                   f"{slow_fps * (scale / nxt[0]) ** 2:.0f} FPS in those areas.", "medium"))
        gpu_cfg = []
        if str(cfg.get("r_ssdo", "1")) == "1":
            gpu_cfg.append("Ambient occlusion -> Optimised")
        if cfg.get("q_shadergeneral") in (None, "3"):
            gpu_cfg.append("Shader quality -> High or Medium")
        items.append(_item("game_gpu_settings", "info", "Settings that lighten the graphics card",
                           "", "In game: Planet volumetric clouds, Shadows and Volumetric effects one step lower "
                           "make the biggest difference. In SC DataLink's Game settings: "
                           + (", ".join(gpu_cfg) if gpu_cfg else "your settings there are already light") + ".",
                           "medium", action="gamecfg"))
    # --- CPU-limited where it's slow: what lightens the CPU
    if sb in ("cpu", "both") and slow_fps:
        tips = []
        vd = _num(cfg.get("e_viewdistratio"))
        if vd is None or vd > 70:
            tips.append(f"Object view distance {int(vd) if vd else 'default'} -> 60-70")
        if (_num(cfg.get("e_dynamiclightsmaxcount")) or 99) > 16:
            tips.append("Most dynamic lights -> 8-16")
        if (_num(cfg.get("e_particlesquality")) or 4) > 2:
            tips.append("Particle quality -> Medium")
        items.append(_item("game_cpu_settings", "info", "Settings that lighten the CPU in busy areas",
                           f"{slow_fps:.0f} FPS in your slowest areas",
                           ("In SC DataLink's Game settings: " + "; ".join(tips) + ". " if tips else
                            "Your view distance, lights and particles are already set light. ")
                           + "Resolution and upscaling don't change CPU load. Busy servers also cost FPS for "
                             "everyone - joining a fresher server can help as much as any setting.",
                           "medium" if tips else "small", action="gamecfg" if tips else None))
    # --- the FPS cap
    cap = _num(cfg.get("sys_maxfps"))
    if cap and cap > 0:
        top = max((1000 / lv["whole_ms"] for lv in use), default=0)
        hz = setup.get("hz") or 0
        if top >= 0.92 * cap:
            items.append(_item("game_cap", "info", f"Your {cap:.0f} FPS cap is reached in lighter areas",
                               f"best level average {top:.0f} FPS" + (f" on a {hz:.0f} Hz screen" if hz else ""),
                               "A cap keeps frame times even and the card cooler; it doesn't touch the slow areas. "
                               "If you'd rather have the extra FPS where the game can give it, raise or clear "
                               "'FPS cap in game' in Game settings.", "small", action="gamecfg"))
    elif fast_fps and slow_fps and fast_fps > 1.6 * slow_fps:
        items.append(_item("game_cap_smooth", "info", "A frame cap could make it feel smoother",
                           f"FPS swings between about {slow_fps:.0f} and {fast_fps:.0f}",
                           f"Big swings feel uneven. A cap around {round(min(fast_fps, slow_fps * 1.4) / 5) * 5:.0f} "
                           "FPS ('FPS cap in game' in Game settings) evens out frame times; with FreeSync / G-Sync "
                           "keep VSync off.", "small", action="gamecfg"))
    if str(cfg.get("r_vsync", "")) == "1":
        items.append(_item("game_vsync", "info", "VSync is on in USER.cfg", "",
                           "With a FreeSync / G-Sync monitor, VSync off plus an FPS cap a little below the refresh "
                           "rate gives the same tear-free picture with less input delay.", "small", action="gamecfg"))

    # --- smoothness: hitches
    if hitch >= 0.4:
        items.append(_item("game_hitch", "warn" if hitch >= 1 else "info", "Noticeable hitches",
                           f"{hitch:.1f}% of frames took longer than 50 ms ({heavy:.1f}% over 30 ms)",
                           "Big single-frame hitches usually come from loading: shaders after a patch (they settle "
                           "after a session or two; deleting the shader cache can help if they don't), the drive, "
                           "or memory running short. Check the PC items above for the drive and memory.",
                           "medium"))
    else:
        items.append(_item("game_hitch", "good", "Few hitches", f"{hitch:.2f}% of frames over 50 ms"))

    # --- memory
    ws = max((lv.get("ws_max_mb") or 0 for lv in use), default=0) / 1024
    start = next((lg["start"] for lg in logs if lg.get("start")), None)
    ram = ram_gb or (start["ram_mb"] / 1024 if start else None)
    if ws and ram:
        if ws >= 0.72 * ram:
            items.append(_item("game_mem", "warn", "The game fills most of your RAM",
                               f"up to {ws:.1f} GB in memory of {ram:.0f} GB",
                               "Close other programs before playing; with 16 GB, 32 GB is the upgrade that helps "
                               "most. Lowering Texture quality one step also helps.", "big"))
        else:
            items.append(_item("game_mem", "good", "Memory isn't holding the game back",
                               f"the game used up to {ws:.1f} GB of {ram:.0f} GB"))
    if start and ram and start["avail_mb"] / 1024 < 0.5 * ram:
        used = ram - start["avail_mb"] / 1024
        items.append(_item("game_mem_start", "info", f"{used:.0f} GB was in use when the game started",
                           "in your newest session", "Other programs were holding that memory; closing them first "
                           "leaves the game more room.", "small"))
    if setup.get("mode") and setup["mode"].lower() == "windowed":
        items.append(_item("game_window", "info", "The game runs in a window", "",
                           "Borderless or Fullscreen is usually smoother (Options -> Graphics -> Window mode).",
                           "small"))
    return {"setup": setup, "verdict": verdict, "basis": basis, "items": items,
            "slow": s_slow, "fast": s_fast, "hitch_pct": round(hitch, 2)}


def cap_or(cfg: dict, default: float = 1e9) -> float:
    c = _num(cfg.get("sys_maxfps"))
    return c if c and c > 0 else default


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def scan(install: dict | None, cfg: dict | None = None, ram_gb: float | None = None) -> dict:
    logs = [parse_log(p) for p in recent_logs(install)]
    return analyze(logs, cfg, ram_gb)
