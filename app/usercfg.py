# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""The game's USER.cfg: game settings from the dashboard (Settings -> Game settings). See docs/usercfg.md.

Star Citizen reads <install>/USER.cfg (e.g. LIVE/USER.cfg, next to Game.log) once, when it starts. CIG only lets a
whitelist of console variables through, and logs each one it refuses near the start of Game.log:
    [CVARS]: [CHANGED] CXConsole::LoadConfigVar(): variable [r_Foo] is marked [Not Whitelisted] ... - IGNORING
Accepted ones are not logged. So after the next launch, each setting shows "accepted" or "ignored by the game" from
the player's own log - no list to keep up to date by hand when a patch changes the whitelist.

DataLink only writes its own block, between two marker lines at the end of the file: the catalogue's settings,
then any lines the player typed in ("your own lines"). Everything else in the file is the player's and is left
exactly as it was. Before each change the whole file is copied to the app's data folder.
"""
from __future__ import annotations

import calendar
import logging
import re
import shutil
import time
from pathlib import Path

log = logging.getLogger(__name__)

BEGIN = "; ---- DataLink start (edit in its dashboard: Settings > Game settings) ----"
BEGIN_PREFIX = ("; ---- DataLink start", "; ---- SC DataLink start")     # the second: written before the rename
CUSTOM = "; your own lines (from the dashboard)"
END = "; ---- DataLink end ----"
ENDS = (END, "; ---- SC DataLink end ----")
MAX_CUSTOM = 60

# The catalogue: variables community configs for 4.x / 5.0 set (troubleNZ, Konshu, yerts-SCCT, Chadarius - see
# docs/usercfg.md), grouped for the card. "src" = how many of those configs set it; whether the game still accepts
# it is shown from Game.log after a launch, so a variable CIG has since locked shows up as "ignored by the game".
# kind: "bool"; "choice" with opts [(value, label)]; "range" with min, max, step, unit; "multi" = one choice
# written to every name in "names".
CVARS: list[dict] = [
    # --- frame rate ---------------------------------------------------------------------------------------------
    {"cat": "Frame rate", "name": "sys_MaxFPS", "label": "FPS cap in game", "kind": "range", "min": 0, "max": 300,
     "step": 5, "unit": "fps", "src": 3,
     "help": "A cap a little below what your PC reaches leaves the GPU room: smoother frame times, a cooler card and "
             "a responsive second monitor. 0 = no cap."},
    {"cat": "Frame rate", "name": "sys_MaxIdleFPS", "label": "FPS cap while the game is in the background",
     "kind": "range", "min": 0, "max": 120, "step": 5, "unit": "fps", "src": 2,
     "help": "When you alt-tab to another window or monitor the game drops to this, freeing the GPU for your other "
             "screen. 0 = no cap."},
    {"cat": "Frame rate", "name": "r_VSync", "label": "VSync", "kind": "bool", "src": 3,
     "help": "Waits for the monitor's refresh. Usually off with a FreeSync / G-Sync screen."},
    # --- renderer -----------------------------------------------------------------------------------------------
    {"cat": "Renderer", "name": "r.graphicsRenderer", "label": "Graphics API", "kind": "choice",
     "opts": [(1, "Vulkan (the default since 4.5)"), (0, "DirectX 11")], "src": 1,
     "help": "Which graphics API the game uses. Worth a try if one of them stutters or crashes on your card."},
    {"cat": "Renderer", "name": "r_TexturesStreamPoolSize", "label": "Texture streaming pool", "kind": "range",
     "min": 1024, "max": 16384, "step": 512, "unit": "MB", "src": 2,
     "help": "Video memory the game may use for streamed textures. Higher = less texture pop-in, if your card has "
             "the memory (about half its VRAM is a safe start)."},
    {"cat": "Renderer", "name": "q_Shader*", "label": "Shader quality (all shader types)", "kind": "multi",
     "names": ["q_ShaderGeneral", "q_ShaderFX", "q_ShaderGlass", "q_ShaderParticle", "q_ShaderPostProcess",
               "q_ShaderShadow", "q_ShaderSky", "q_ShaderWater"],
     "opts": [(0, "Low"), (1, "Medium"), (2, "High"), (3, "Very high")], "src": 2,
     "help": "Overrides the shader quality the graphics preset picks. Lower helps a GPU-bound PC."},
    # --- view distance and detail -----------------------------------------------------------------------------------
    {"cat": "View distance and detail", "name": "e_ViewDistRatio", "label": "Object view distance", "kind": "range",
     "min": 20, "max": 255, "step": 5, "unit": "", "src": 2,
     "help": "How far away objects are still drawn. Lower = more FPS in busy places, things pop in closer."},
    {"cat": "View distance and detail", "name": "e_ViewDistRatioDetail", "label": "Detail object view distance",
     "kind": "range", "min": 20, "max": 255, "step": 5, "unit": "", "src": 1,
     "help": "View distance for small detail objects (clutter, props)."},
    {"cat": "View distance and detail", "name": "e_ViewDistRatioVegetation", "label": "Vegetation view distance",
     "kind": "range", "min": 20, "max": 255, "step": 5, "unit": "", "src": 1,
     "help": "How far away plants and trees are drawn on planets."},
    {"cat": "View distance and detail", "name": "e_ViewDistRatioLights", "label": "Light view distance",
     "kind": "range", "min": 20, "max": 255, "step": 5, "unit": "", "src": 1,
     "help": "How far away lights still light things up."},
    {"cat": "View distance and detail", "name": "e_DynamicLightsMaxCount", "label": "Most dynamic lights at once",
     "kind": "range", "min": 4, "max": 64, "step": 1, "unit": "", "src": 2,
     "help": "Caps moving / changing lights. Lower helps in big fights and busy stations."},
    {"cat": "View distance and detail", "name": "g_projectileLightLimit", "label": "Most lit projectiles at once",
     "kind": "range", "min": 0, "max": 60, "step": 1, "unit": "", "src": 1,
     "help": "How many bullets / bolts light their surroundings. Lower = lighter heavy fights."},
    {"cat": "View distance and detail", "name": "e_ParticlesQuality", "label": "Particle quality", "kind": "choice",
     "opts": [(1, "Low"), (2, "Medium"), (3, "High"), (4, "Very high")], "src": 1,
     "help": "Explosions, smoke, thrusters. Lower helps in big fights."},
    {"cat": "View distance and detail", "name": "e_Tessellation", "label": "Tessellation", "kind": "bool", "src": 1,
     "help": "Extra geometry detail on surfaces."},
    {"cat": "View distance and detail", "name": "e_DecalsLifeTimeScale", "label": "How long decals stay",
     "kind": "range", "min": 0.5, "max": 4, "step": 0.5, "unit": "x", "src": 1,
     "help": "Bullet holes, scorch marks. Lower = gone sooner."},
    # --- post-processing / look ---------------------------------------------------------------------------------
    {"cat": "Image and effects", "name": "r_MotionBlur", "label": "Motion blur", "kind": "choice",
     "opts": [(0, "Off"), (1, "Ships only"), (2, "All movement")], "src": 2,
     "help": "Blur while moving. Off keeps the picture sharp and costs nothing."},
    {"cat": "Image and effects", "name": "r_DepthOfField", "label": "Depth of field", "kind": "bool", "src": 2,
     "help": "Blurs what's out of focus (menus, cinematics)."},
    {"cat": "Image and effects", "name": "r_Sharpening", "label": "Sharpening", "kind": "range", "min": 0, "max": 1,
     "step": 0.05, "unit": "", "src": 2, "help": "Image sharpening after upscaling. 0 = off. Star Citizen 5.0 took Sharpening out of its graphics "
             "menu, so the game may ignore this now (the card says so after a launch)."},
    {"cat": "Image and effects", "name": "r_FilmGrain", "label": "Film grain", "kind": "bool", "src": 2,
     "help": "A grain effect over the picture."},
    {"cat": "Image and effects", "name": "r_vignetteBlur", "label": "Vignette blur", "kind": "bool", "src": 2,
     "help": "Darkens and blurs the screen edges."},
    {"cat": "Image and effects", "name": "r_ssdo", "label": "Ambient occlusion (SSDO)", "kind": "choice",
     "opts": [(0, "Off"), (1, "On"), (2, "Optimised")], "src": 3, "help": "Contact shadows. Off or Optimised is faster."},
    {"cat": "Image and effects", "name": "r_SSReflections", "label": "Screen-space reflections", "kind": "bool",
     "src": 2, "help": "Reflections on shiny floors and canopies. Off is faster."},
    {"cat": "Image and effects", "name": "r_ColorGrading", "label": "Colour grading", "kind": "bool", "src": 2,
     "help": "The game's cinematic colour filter. Off gives plainer, more neutral colours."},
    {"cat": "Image and effects", "name": "r_HDREyeAdaptationMode", "label": "Eye adaptation", "kind": "choice",
     "opts": [(0, "Off"), (1, "On")], "src": 2,
     "help": "The slow brightening / darkening when you go from dark to bright places."},
    {"cat": "Image and effects", "name": "r_HDRBloomRatio", "label": "Bloom", "kind": "range", "min": 0, "max": 1,
     "step": 0.05, "unit": "", "src": 2, "help": "Glow around bright lights. 0 = none."},
    {"cat": "Image and effects", "name": "r_Flares", "label": "Lens flares", "kind": "bool", "src": 2,
     "help": "Flares from the sun and bright lights."},
    {"cat": "Image and effects", "name": "e_ParticlesMotionBlur", "label": "Particle motion blur", "kind": "bool",
     "src": 1, "help": "Motion blur on particles (sparks, debris)."},
    # --- camera and input ---------------------------------------------------------------------------------------
    {"cat": "Camera and mouse", "name": "cl_fovCombat", "label": "Field of view in combat (on foot)", "kind": "range",
     "min": 50, "max": 120, "step": 1, "unit": "°", "src": 1,
     "help": "On-foot FOV while your weapon is out. The menu's FOV slider sets the general one."},
    {"cat": "Camera and mouse", "name": "cl_fovSocial", "label": "Field of view in social areas", "kind": "range",
     "min": 50, "max": 120, "step": 1, "unit": "°", "src": 1, "help": "On-foot FOV in stations and cities."},
    {"cat": "Camera and mouse", "name": "i_Mouse_Accel", "label": "Mouse acceleration", "kind": "range", "min": 0,
     "max": 2, "step": 0.1, "unit": "", "src": 1, "help": "0 = raw mouse movement, no acceleration."},
    {"cat": "Camera and mouse", "name": "i_Mouse_Smooth", "label": "Mouse smoothing", "kind": "range", "min": 0,
     "max": 2, "step": 0.1, "unit": "", "src": 1, "help": "0 = no smoothing, the most direct aim."},
    # --- overlays and console -----------------------------------------------------------------------------------
    {"cat": "Overlays and console", "name": "r_DisplayInfo", "label": "Info overlay", "kind": "choice",
     "opts": [(0, "Off"), (1, "Basic"), (2, "+ population"), (3, "+ GPU")], "src": 4,
     "help": "The game's own overlay (FPS, server, build), top right. CIG asks for it in bug reports."},
    {"cat": "Overlays and console", "name": "r_DisplayFrameGraph", "label": "Frame-time graph", "kind": "bool",
     "src": 2, "help": "The game's frame-time graph, bottom left."},
    {"cat": "Overlays and console", "name": "r_DisplaySessionInfo", "label": "Session QR code", "kind": "bool",
     "src": 2, "help": "A QR code with your session details, for bug reports."},
    {"cat": "Overlays and console", "name": "Con_Restricted", "label": "Unlock the full console command list",
     "kind": "choice", "opts": [(0, "Unlocked"), (1, "Restricted (normal)")], "src": 2,
     "help": "More commands in the in-game console (~ key). Configs disagree on whether it still works."},
]
_BY = {c["name"]: c for c in CVARS}
NAMES: dict[str, str] = {}          # lower-case variable -> catalogue entry name ("q_Shader*" for its 8 names)
for _c in CVARS:
    for _n in _c.get("names") or [_c["name"]]:
        NAMES[_n.lower()] = _c["name"]
IGNORED_RE = re.compile(r"LoadConfigVar\(\): variable \[([^\]]+)\] is marked \[Not Whitelisted\].*IGNORING")
LINE_RE = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*=?\s*(\S.*?)\s*$")
# "name = value": a variable name, then ONE value token (a number or a word like "english")
CUSTOM_RE = re.compile(r"^\s*([A-Za-z_][\w.]{1,80})\s*=?\s*([^\s;=]{1,120})\s*$")


def cfg_path(install_dir: str | Path) -> Path:
    """USER.cfg in an install folder, whatever its case (Wine is case sensitive)."""
    d = Path(install_dir)
    try:
        for p in d.iterdir():
            if p.name.lower() == "user.cfg" and p.is_file():
                return p
    except OSError:
        pass
    return d / "USER.cfg"


def _comment(s: str) -> bool:
    return s.lstrip().startswith((";", "#", "--", "//"))


def split(text: str) -> tuple[list[str], dict[str, str], list[str], list[str]]:
    """(the player's lines before our block, our catalogue values {variable: value}, our custom lines,
    the player's lines after our block)."""
    lines = text.splitlines()
    try:
        # any "DataLink start" marker: its wording (where it points to) may differ between versions
        b = next(i for i, ln in enumerate(lines) if ln.startswith(BEGIN_PREFIX))
        e = next(i for i, ln in enumerate(lines) if i > b and ln in ENDS)
    except (StopIteration, ValueError):
        return lines, {}, [], []
    ours, custom, in_custom = {}, [], False
    for ln in lines[b + 1:e]:
        if ln == CUSTOM:
            in_custom = True
            continue
        if not ln.strip() or _comment(ln):
            continue
        m = LINE_RE.match(ln)
        if in_custom or not m or m.group(1).lower() not in NAMES:
            custom.append(ln.strip())
        else:
            ours[m.group(1)] = m.group(2)
    return lines[:b], ours, custom, lines[e + 1:]


def own_settings(lines: list[str]) -> dict[str, str]:
    """Catalogue variables the player's own (uncommented) lines set too: {catalogue name: value}."""
    out = {}
    for ln in lines:
        s = ln.strip()
        if not s or _comment(s) or s.startswith(("[", "-")):
            continue
        m = LINE_RE.match(s)
        if m and m.group(1).lower() in NAMES:
            out[NAMES[m.group(1).lower()]] = m.group(2)
    return out


def fmt(value) -> str:
    v = float(value)
    return str(int(v)) if v.is_integer() else f"{v:g}"


def check(name: str, value) -> str | None:
    """The value as written to the file, or None if it's not valid for that catalogue entry."""
    c = _BY.get(name)
    if not c:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if c["kind"] == "bool" and v in (0, 1):
        return fmt(v)
    if c["kind"] in ("choice", "multi") and v in [o[0] for o in c["opts"]]:
        return fmt(v)
    if c["kind"] == "range" and c["min"] <= v <= c["max"]:
        return fmt(v)
    return None


def check_custom(text: str) -> tuple[list[str], str | None]:
    """The player's own lines ("name = value", one per line; blank lines and comments dropped). Returns (lines,
    error). A catalogue variable must be set with its control, so the two can't disagree."""
    out = []
    for ln in (text or "").splitlines():
        s = ln.strip()
        if not s or _comment(s):
            continue
        m = CUSTOM_RE.match(s)
        if not m:
            return [], f"not a setting line: {s[:60]}  (write it as: name = value)"
        if m.group(1).lower() in NAMES:
            return [], f"{m.group(1)} is in the list above: set it there"
        out.append(f"{m.group(1)} = {m.group(2)}")
    if len(out) > MAX_CUSTOM:
        return [], f"at most {MAX_CUSTOM} of your own lines"
    return out, None


def render(head: list[str], values: dict[str, str], custom: list[str], tail: list[str]) -> str:
    body = list(head)
    while body and not body[-1].strip():
        body.pop()
    if values or custom:
        body += ["", BEGIN]
        for c in CVARS:
            for n in c.get("names") or [c["name"]]:
                if n in values:
                    body.append(f"{n} = {values[n]}")
        if custom:
            body += [CUSTOM] + custom
        body += [END]
    body += tail
    return "\n".join(body).rstrip("\n") + "\n"


def _status(names: list[str], log_ts, ignored: set[str]) -> str:
    if log_ts is None:
        return "next launch"
    return "ignored by the game" if any(n.lower() in ignored for n in names) else "accepted"


class UserCfg:
    """Reads and writes our block of one install's USER.cfg, and checks Game.log for what the game refused."""

    def __init__(self, backup_dir: Path):
        self.backup_dir = backup_dir

    def _read(self, install: dict) -> tuple[Path, str]:
        path = cfg_path(install["path"])
        return path, (path.read_text(encoding="utf-8", errors="replace") if path.exists() else "")

    def info(self, install: dict | None, game_running: bool) -> dict:
        if not install:
            return {"ok": False, "error": "no Star Citizen install found"}
        try:
            path, text = self._read(install)
        except OSError as e:
            return {"ok": False, "error": f"can't read the game's USER.cfg: {e}"}
        head, ours, custom, tail = split(text)
        own = own_settings(head + tail)
        legacy = [ln.strip() for ln in head + tail if ln.strip().startswith("-") and not ln.strip().startswith("--")]
        ignored, log_ts = self._ignored(install, path)
        rows = []
        for c in CVARS:
            names = c.get("names") or [c["name"]]
            vals = [ours.get(n) for n in names]
            val = vals[0] if vals[0] is not None and all(v == vals[0] for v in vals) else None
            rows.append({"name": c["name"], "cat": c["cat"], "label": c["label"], "kind": c["kind"],
                         "help": c["help"], "src": c.get("src", 1), "value": val,
                         "status": _status(names, log_ts, ignored) if val is not None else None,
                         "own": own.get(c["name"]), "min": c.get("min"), "max": c.get("max"), "step": c.get("step"),
                         "unit": c.get("unit"), "names": c.get("names"),
                         "options": [{"value": v, "label": l} for v, l in c.get("opts") or []] or None})
        custom_rows = []
        for ln in custom:
            m = LINE_RE.match(ln)
            custom_rows.append({"line": ln, "status": _status([m.group(1)], log_ts, ignored) if m else None})
        return {"ok": True, "path": str(path), "exists": path.exists(), "version": install.get("version"),
                "rows": rows, "custom": custom_rows, "game_running": game_running, "legacy_lines": legacy[:10],
                "checked_launch": log_ts}

    def _ignored(self, install: dict, path: Path) -> tuple[set[str], str | None]:
        """Variables the game refused at its last launch, if that launch came after our last write. Returns
        (lower-case names, the launch's log start time) or (set(), None) when no launch has read the file yet."""
        log_path = Path(install.get("log") or Path(install["path"]) / "Game.log")
        try:
            if not path.exists() or not log_path.exists():
                return set(), None
            names, first = set(), None
            with log_path.open("r", encoding="utf-8", errors="replace") as f:
                for i, ln in enumerate(f):
                    if first is None and (m := re.match(r"<(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", ln)):
                        first = m.group(1)
                        started = calendar.timegm(time.strptime(first, "%Y-%m-%dT%H:%M:%S"))   # the log is UTC
                        if started < path.stat().st_mtime:
                            return set(), None    # this run of the game started before our last write
                    if "LoadConfigVar" in ln and (m := IGNORED_RE.search(ln)):
                        names.add(m.group(1).lower())
                    if i > 20000:                 # the config is read in the first few hundred lines
                        break
            return (names, first) if first else (set(), None)
        except (OSError, ValueError, OverflowError):
            return set(), None

    def save(self, install: dict | None, values: dict, custom: str | None = None) -> dict:
        """Write our block: values {catalogue name: value, or None = leave it to the game}, and - if given - the
        player's own lines (replacing the previous ones). The rest of the file is kept."""
        if not install:
            return {"ok": False, "error": "no Star Citizen install found"}
        try:
            path, text = self._read(install)
        except OSError as e:
            return {"ok": False, "error": f"can't read the game's USER.cfg: {e}"}
        head, ours, old_custom, tail = split(text)
        for name, v in (values or {}).items():
            c = _BY.get(name)
            if not c:
                continue
            names = c.get("names") or [name]
            if v is None or v == "":
                for n in names:
                    ours.pop(n, None)
                continue
            ok = check(name, v)
            if ok is None:
                return {"ok": False, "error": f"{c['label']}: {v} isn't a valid value"}
            for n in names:
                ours[n] = ok
        lines = old_custom
        if custom is not None:
            lines, err = check_custom(custom)
            if err:
                return {"ok": False, "error": err}
        new = render(head, ours, lines, tail)
        if new.replace("\r\n", "\n") == text.replace("\r\n", "\n"):
            return {"ok": True, "changed": False, "path": str(path)}
        try:
            if path.exists():
                self.backup_dir.mkdir(parents=True, exist_ok=True)
                stamp = time.strftime("%Y%m%d-%H%M%S")
                shutil.copy2(path, self.backup_dir / f"USER.cfg.{install.get('version') or 'game'}.{stamp}.bak")
                self._prune()
            tmp = path.with_name(path.name + ".scdl.tmp")
            tmp.write_text(new, encoding="utf-8", newline="\r\n")
            tmp.replace(path)
        except OSError as e:
            return {"ok": False, "error": f"can't write {path}: {e}"}
        log.info("USER.cfg updated: %s", path)
        return {"ok": True, "changed": True, "path": str(path)}

    def _prune(self, keep: int = 20):
        try:
            baks = sorted(self.backup_dir.glob("USER.cfg.*.bak"), key=lambda p: p.stat().st_mtime)
            for p in baks[:-keep]:
                p.unlink()
        except OSError:
            pass
