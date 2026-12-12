"""The app's own logs.

Per app run:  %LOCALAPPDATA%/SCDataLink/sessions/<start time>/
    combat.jsonl   - ship kills, deaths, ESP sightings
    economy.jsonl  - purchases, transfers, contracts, blueprints, payouts
    mining.jsonl   - rocks / scans
    perf.jsonl     - system info, level FPS summaries, process samples
    servers.jsonl  - server errors, disconnects, game crashes
    session.jsonl  - login, shard, location, other notifications
Only the newest `keep` session folders are kept.

Persistent across runs: blueprints.jsonl (running blueprint log).
"""
from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path

CAT_FILE = {
    "combat": "combat", "esp": "combat",
    "economy": "economy", "mission": "economy", "blueprint": "economy",
    "mining": "mining",
    "perf": "perf",
    "server": "servers",
}


class SessionStore:
    """Writes this run's events as JSON lines, one file per category (files stay open in append mode;
    Companion flushes them every 5 s), and owns the persistent blueprint log."""

    def __init__(self, root: Path, keep: int = 10):
        self.root = root
        self.sessions_dir = root / "sessions"
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.dir = self.sessions_dir / time.strftime("%Y-%m-%d_%H-%M-%S")
        self.dir.mkdir(exist_ok=True)
        self._files: dict[str, object] = {}
        self._lock = threading.Lock()
        self._prune(keep)
        self.blueprints_path = root / "blueprints.jsonl"
        self.blueprints: list[dict] = []
        self._bp_keys: set = set()
        if self.blueprints_path.exists():
            for line in self.blueprints_path.read_text(encoding="utf-8").splitlines():
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                self.blueprints.append(rec)
                self._bp_keys.add((rec.get("ts"), rec.get("name")))

    def _prune(self, keep: int):
        dirs = sorted((d for d in self.sessions_dir.iterdir() if d.is_dir()), key=lambda d: d.name)
        for d in dirs[:-max(1, keep)]:
            shutil.rmtree(d, ignore_errors=True)

    def write(self, ev: dict):
        name = CAT_FILE.get(ev.get("cat"), "session")
        line = json.dumps(ev, default=str)
        with self._lock:
            f = self._files.get(name)
            if f is None:
                f = open(self.dir / f"{name}.jsonl", "a", encoding="utf-8")
                self._files[name] = f
            f.write(line + "\n")

    def flush(self):
        with self._lock:
            for f in self._files.values():
                try:
                    f.flush()
                except (OSError, ValueError):
                    pass

    def add_blueprint(self, rec: dict) -> bool:
        key = (rec.get("ts"), rec.get("name"))
        with self._lock:
            if key in self._bp_keys:
                return False
            self._bp_keys.add(key)
            self.blueprints.append(rec)
            with open(self.blueprints_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
            return True

    def close(self):
        with self._lock:
            for f in self._files.values():
                try:
                    f.close()
                except OSError:
                    pass
            self._files.clear()
