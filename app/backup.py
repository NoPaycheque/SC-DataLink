# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Everything you set up, in one file (docs/settings-and-data.md#backup): settings, voices, looks, builds, maps and notes.

The passphrase, the MQTT password, the group code and paired phones are never in it: a backup gets copied around. Restoring keeps the
ones this PC has. Files are checked by name against a list, so a backup can't put anything anywhere else.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

from . import __version__

FILES = ("settings.json", "contacts.json", "blueprints.jsonl", "server_names.json", "ship_builds.json", "quantum.json", "industry.json", "landings.json",
         "death_cards.json", "moments.json", "shipmind.json", "school.json", "wallet.json", "planet_maps.json", "standing.json", "craft_plan.json", "qt_range.json",
         "mining.json")
TREES = {"studio/voices": re.compile(r"[A-Za-z0-9_-]{1,64}/(?:voice\.json|ref\.wav|memory\.json|lines/[A-Za-z0-9_.-]{1,90}\.wav|[A-Za-z0-9_.-]{1,90}\.wav)"),
         "themes": re.compile(r"[A-Za-z0-9 _.-]{1,60}\.css"), "languages": re.compile(r"[A-Za-z-]{2,12}\.json")}
NEVER = ("telemetry_passphrase", "mqtt_password", "group_code", "update_code", "phone_devices", "phone_access", "window_pos", "browser", "obs_path", "clip_dir",
         "custom_paths", "relay_url")
MAX_FILE, MAX_ALL = 60_000_000, 3_000_000_000


def make(root: Path, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"DataLink-backup-{time.strftime('%Y-%m-%d-%H%M%S')}.zip"
    tmp = out.with_suffix(".tmp")
    names = []
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in FILES:
            p = root / f
            if not p.is_file():
                continue
            raw = p.read_bytes()
            if f == "settings.json":
                d = json.loads(raw.decode("utf-8-sig"))
                raw = json.dumps({k: v for k, v in d.items() if k not in NEVER}, indent=1).encode()
            z.writestr(f, raw)
            names.append(f)
        for tree, rx in TREES.items():
            for p in sorted((root / tree).rglob("*")) if (root / tree).is_dir() else ():
                rel = p.relative_to(root / tree).as_posix()
                if p.is_file() and rx.fullmatch(rel):
                    z.write(p, f"{tree}/{rel}", zipfile.ZIP_STORED if p.suffix == ".wav" else None)
                    names.append(f"{tree}/{rel}")
        z.writestr("backup.json", json.dumps({"app": "DataLink", "version": __version__, "made": int(time.time()), "files": len(names)}))
    os.replace(tmp, out)
    return out


def _ok(name: str) -> bool:
    return name in FILES or any(name.startswith(t + "/") and rx.fullmatch(name[len(t) + 1:]) and ".." not in name for t, rx in TREES.items())


def look(path: Path) -> dict:
    """What's in a backup, before anything is changed."""
    with zipfile.ZipFile(path) as z:
        info = json.loads(z.read("backup.json"))
        if info.get("app") not in ("DataLink", "SC DataLink"):       # the second: backups from before the rename
            raise ValueError("not a DataLink backup")
        good = [i for i in z.infolist() if _ok(i.filename) and i.file_size <= MAX_FILE]
        if sum(i.file_size for i in good) > MAX_ALL:
            raise ValueError("too big")
        names = [i.filename for i in good]
    return {"made": info.get("made"), "version": info.get("version"), "names": names, "settings": "settings.json" in names,
            "voices": len({n.split("/")[2] for n in names if n.startswith("studio/voices/")}), "looks": sum(n.startswith("themes/") for n in names),
            "records": [n for n in names if n in FILES and n != "settings.json"]}


def unpack(path: Path, root: Path) -> int:
    """Puts the files back. What they replace is kept in restore-old/<time>/. Settings are merged by finish(). -> how many files."""
    info = look(path)
    old, n = root / "restore-old" / time.strftime("%Y%m%d-%H%M%S"), 0
    with zipfile.ZipFile(path) as z:
        for name in info["names"]:
            if name == "settings.json":
                continue
            to = root / name
            if to.exists():
                keep = old / name
                keep.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(to, keep)
            to.parent.mkdir(parents=True, exist_ok=True)
            tmp = to.with_name(to.name + ".part")
            with z.open(name) as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst)
            os.replace(tmp, to)
            n += 1
    return n


PENDING = "restore-pending.zip"


def stage(path: Path, root: Path) -> None:
    """Restoring happens at the next start: the running app holds these files and would write its own over them."""
    look(path)
    tmp = root / (PENDING + ".part")
    shutil.copyfile(path, tmp)
    os.replace(tmp, root / PENDING)


def finish(root: Path) -> int | None:
    """At the start, before anything is read: put a chosen backup back. None when there's none waiting."""
    p = root / PENDING
    if not p.is_file():
        return None
    try:
        new = settings_in(p)
        n = unpack(p, root)
        if new:
            f = root / "settings.json"
            try:
                now = json.loads(f.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                now = {}
            keep = root / "restore-old" / "settings.json"
            if f.exists():
                keep.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, keep)
            tmp = f.with_name("settings.part")
            tmp.write_text(json.dumps({**now, **new}, indent=2), encoding="utf-8")
            os.replace(tmp, f)
            n += 1
        return n
    finally:
        p.unlink(missing_ok=True)


def settings_in(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        if "settings.json" not in z.namelist():
            return {}
        d = json.loads(z.read("settings.json"))
    return {k: v for k, v in d.items() if k not in NEVER} if isinstance(d, dict) else {}
