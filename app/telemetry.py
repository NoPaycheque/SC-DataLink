# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Star Citizen's official game telemetry (5.0+): docs/telemetry.md.

The game can host a local gRPC service, GameTelemetryService, on 127.0.0.1:2942. The player turns it on in the game
(Options > Comms, FOIP, VR & Head Tracking > Game Telemetry) and pastes the passphrase shown there into SC DataLink.
Every call sends "authorization: Bearer <passphrase>". The service streams a frame about 20 times a second: the
player's vitals, location, CrimeStat, tracked contract and balance, the vehicle they control, and events such as
death. The schema is CIG's (app/sctelemetry, under the Star Citizen Developer Terms and Licence).

CIG's terms decide what this module may do:
- **Telemetry stays on this PC.** Nothing from it goes to the group (party.py / Nostr): no frame, value or event.
  It only feeds the local dashboard, the local wallet ledger and local OBS clips. AppState's outbox never sees it.
- **No game actions from here.** A display update must never trigger a gameplay action. The Ship tab's buttons
  (game_actions.py) send one action per click of the player, and nothing in this module ever sends one
  (tests/test_tos_compliance.py checks this).
- **Wrong passphrase: stop.** A retry with the old passphrase fails again (and a burst of them locks the service
  for a second), so after UNAUTHENTICATED nothing is tried until the player enters another passphrase.
"""
from __future__ import annotations

import logging
import math
import re
import threading
import time

from .parsers.notifications import objective_text
from .hits import HitReader, Trail, death_clues
from .perfdiag import PerfDoctor

log = logging.getLogger(__name__)

DEFAULT_PORT = 2942
METHOD = "/sc.game.telemetry.v1.GameTelemetryService/TelemetryStream"
RETRY_S = (2.0, 3.0, 5.0, 10.0)   # waits between connection attempts while the game isn't serving
PUSH_EVERY = 0.5                   # s - at most this often to the dashboard (the stream runs at ~20 Hz)
PUSH_EVERY_SHIP = 0.25             # s - in a ship: hull / shields on the Ship tab, glanced at mid-fight
STALE_S = 5.0                      # s without a frame while connected: the stream is frozen (game loading / paused)
BALANCE_STABLE_S = 3.0             # s a new balance must hold before it's recorded (see TelemetryClient._balance)
_SEAT_ID = re.compile(r"_\d{6,}$")
# Readings the game sends when it has none (seen in players' captures; community field notes, docs/telemetry.md):
NO_READING = 1e30                  # radar altitude reads 3.4e38 (the largest float) with no ground under it
ABSOLUTE_ZERO_C = -273.0           # outside temperature reads -273.15 in vacuum and for the first frames after spawning
DOWNED_REPEAT_S = 135.0
ACC_WINDOW_S = 0.6                 # s - speeding up / slowing down is measured over this long
ACC_AFTER_JUMP_S = 3.0             # s - dropping out of quantum isn't your brakes
ACC_STEADY = 0.5                   # m/s² - less than this is a steady speed
FUEL_WINDOW_S = 60.0               # fuel time left: the burn over the last minute...
FUEL_MIN_S = 15.0                  # ...once it covers this long...
FUEL_MIN_DROP = 0.003              # ...and the tank fell by at least 0.3 % in it (else: not burning, no estimate)


def load_schema():
    """(grpc, api_pb2, types_pb2), or raises ImportError if gRPC / protobuf aren't available."""
    import grpc  # noqa: PLC0415 - optional at import time: the rest of the app works without it

    from .sctelemetry import api_pb2, types_pb2  # noqa: PLC0415
    return grpc, api_pb2, types_pb2


# ------------------------------------------------------------------ frame -> view
def _enum(enum_type, value, prefix: str) -> str | None:
    """VEHICLE_MASTER_MODE_SCM -> "scm". None for UNSPECIFIED or a value newer than our schema."""
    try:
        name = enum_type.Name(value)
    except ValueError:
        return None
    name = name[len(prefix):] if name.startswith(prefix) else name
    return None if name == "UNSPECIFIED" else name.lower()


def _pct(gauge) -> int | None:
    return round(100 * gauge.current / gauge.max) if gauge.max > 0 else None


def _r(v, n: int = 0):
    v = round(float(v), n)
    return int(v) if n == 0 else v


def _reading(v, n: int = 0):
    """A rounded value, or None for the game's "no reading" (float max, NaN, infinity)."""
    v = float(v)
    return None if not math.isfinite(v) or abs(v) >= NO_READING else _r(v, n)


def weapon_name(raw: str, lookup=None) -> str:
    """The game (5.0.0) sends a weapon's class with its entity id, "KLWE_LaserRepeater_S2_1003628226818", where its docs
    promise a display name (CIG's SDK issue #15). lookup(class) -> the Shipyard data's name, or None."""
    cls = _SEAT_ID.sub("", raw or "")
    if cls == raw and " " in cls:
        return raw                       # already a real name: the game got fixed
    return (lookup(cls) if lookup else None) or cls.replace("_", " ").strip() or "?"


def _name(loc) -> str:
    return loc.display_name or loc.id


def frame_view(f, types, contract: dict, memo: dict | None = None) -> dict:
    """One TelemetryStreamResponse -> the small dict the dashboard shows. `contract` keeps the tracked contract's
    details between frames (the game sends them once per revision); it's updated in place. `memo` keeps the rest that
    needs past frames (the healthy health maximum)."""
    v: dict = {}
    memo = {} if memo is None else memo
    g = f.game
    v["game"] = {"state": _enum(types.GameState, g.state, "GAME_STATE_"), "menu": g.menu_open, "mode": g.game_mode or None}
    if g.HasField("debug"):
        d = g.debug
        p = {"fps": _r(d.fps), "frame_ms": _r(d.frame_time_ms, 1), "main_ms": _r(d.main_thread_ms, 1),
             "render_ms": _r(d.render_thread_ms, 1)}
        if d.HasField("gpu_ms"):
            p["gpu_ms"] = _r(d.gpu_ms, 1)
        if d.HasField("vram"):
            p["vram"] = [d.vram.used_mb, d.vram.budget_mb]
        if d.HasField("network"):
            p["ping"], p["loss"] = _r(d.network.ping_ms), _r(d.network.packet_loss_percent, 1)
            p["kbps"] = [round(d.network.bits_per_second_in / 1000), round(d.network.bits_per_second_out / 1000)]
        if d.HasField("server"):
            p["server_fps"] = _r(d.server.fps)
            p["server_max_ms"], p["hitches"] = _r(d.server.max_frame_time_ms), d.server.hitch_count
        if d.HasField("shard_id"):
            p["shard"] = d.shard_id
        # the name comes for one refresh after joining and is empty after that (SDK issue #43): keep it for this shard
        if d.HasField("shard_name") and d.shard_name:
            memo["shard_name"] = (d.shard_id, d.shard_name)
        if (memo.get("shard_name") or (None,))[0] == d.shard_id and d.shard_id:
            p["shard_name"] = memo["shard_name"][1]
        v["perf"] = p
    if f.HasField("actor"):
        a, st, vit = f.actor, f.actor.state, f.actor.vitals
        me = {"health": _pct(vit.health), "oxygen": _pct(vit.oxygen), "hunger": _pct(vit.hunger),
              "thirst": _pct(vit.thirst), "temp": _r(vit.body_temperature.current, 1), "bpm": _r(vit.heart_rate),
              "intox": vit.intoxication_level,
              "on": _enum(types.ActorLocomotionState, st.locomotion, "ACTOR_LOCOMOTION_STATE_"),
              "role": _enum(types.ActorCrewRole, st.crew_role, "ACTOR_CREW_ROLE_"),
              "seat": _SEAT_ID.sub("", st.seat_name) or None, "crime": st.crime_stat,
              # the balance before the server sent the player is a placeholder 0
              "balance": int(st.uec_balance) if st.player_name else None,
              # -273.15 means vacuum or no reading yet, not a temperature to warn about
              "ext_temp": (None if a.environment.external_temperature <= ABSOLUTE_ZERO_C
                           else _reading(a.environment.external_temperature)),
              "breathable": a.environment.breathable_atmosphere,
              # on-foot vitals panel: local gravity (G), air pressure (atm) and radiation where you stand
              "gravity": _r(vit.gravity, 2), "pressure": _r(vit.pressure, 2),
              "rad": _r(a.environment.ambient_radiation_rate, 3)}
        # An injury can lower the health maximum: "health" stays current / max (as CIG's viewer), and "health_cap" says
        # how much of a healthy maximum is left (the highest maximum seen), shown as "MAX 80%" until healed.
        hmax = vit.health.max
        if hmax > 0:
            memo["health_max"] = top = max(memo.get("health_max", 0.0), hmax)
            cap = round(100 * hmax / top)
            if cap < 99:
                me["health_cap"] = cap
        if st.HasField("operator_mode"):
            me["mode"] = _enum(types.ActorOperatorMode, st.operator_mode, "ACTOR_OPERATOR_MODE_")
        if st.HasField("location"):
            loc = st.location
            me["where"] = [_name(x) for x in loc.hierarchy]
            me["law"] = _name(loc.jurisdiction) if loc.HasField("jurisdiction") else None
            me["armistice"] = loc.armistice_zone
        v["me"] = me
        if st.HasField("tracked_contract"):
            tc = st.tracked_contract
            if tc.HasField("details"):
                d = tc.details
                contract.clear()
                contract.update({"rev": tc.revision, "id": d.contract_id or d.title, "title": d.title,
                                 "giver": d.giver_name or None,
                                 "objective": objective_text(d.current_objective.text) if d.HasField("current_objective") else None,
                                 "done": d.objectives_completed, "total": d.objectives_total,
                                 "ends": int(d.ends_at_unix_ms) if d.HasField("ends_at_unix_ms") else None})
            if contract.get("rev") == tc.revision:
                v["contract"] = {k: x for k, x in contract.items() if k != "rev"}
            else:
                v["contract_pending"] = True     # a new revision; its details come in a later frame
        else:
            contract.clear()
    if f.HasField("vehicle") and f.vehicle.HasField("state"):
        s = f.vehicle.state
        ship = {"name": s.name or s.class_name, "class": s.class_name, "maker": s.manufacturer or None,
                "lights": s.lights_enabled, "type": _enum(types.VehicleType, s.type, "VEHICLE_TYPE_")}
        if s.HasField("doors"):
            ship["doors"] = {"open": _enum(types.VehicleDoorState.DoorOpenState, s.doors.open_state, "DOOR_OPEN_STATE_"),
                             "lock": _enum(types.VehicleDoorState.DoorLockState, s.doors.lock_state, "DOOR_LOCK_STATE_")}
        if s.HasField("health"):
            ship["health"] = _r(100 * s.health)
        if s.HasField("shields"):
            ship["shields"] = _r(100 * s.shields.level)
            ship["faces"] = [_r(100 * x) for x in s.shields.faces]
        if s.HasField("master_mode"):
            ship["mode"] = _enum(types.VehicleMasterMode, s.master_mode.mode, "VEHICLE_MASTER_MODE_")
            ship["spooled"] = s.master_mode.spooled
            if ship["mode"] == "navigation":
                ship["shields_nav"] = True       # NAV switches the shields off by itself: no damage, no warning
        if s.HasField("quantum_travel"):
            q = s.quantum_travel
            qt = {"state": _enum(types.QuantumTravelState, q.state, "QUANTUM_TRAVEL_STATE_"),
                  "spool": _r(100 * q.spool_ratio), "cal": _r(100 * q.calibration_ratio)}
            if q.HasField("destination"):
                qt["dest"] = _name(q.destination)
            if q.HasField("eta_seconds"):
                qt["eta"] = _r(q.eta_seconds)
            if q.HasField("remaining_distance_m"):
                qt["km"] = _r(q.remaining_distance_m / 1000)
            ship["qt"] = qt
        if s.HasField("flight"):
            fl = s.flight
            ins = fl.instruments
            ship["speed"] = _r(ins.speed)
            # with the engines off some ships report an empty tank (SDK issue #25): that's no reading, not a warning
            engines_off = s.HasField("power") and not (s.power.engines and s.power.powerplants)
            ship["fuel_h"] = None if engines_off and ins.hydrogen_fuel <= 0 else _r(100 * ins.hydrogen_fuel)
            if ins.HasField("quantum_fuel"):
                ship["fuel_q"], ship["fuel_qx"] = _r(100 * ins.quantum_fuel), _r(100 * ins.quantum_fuel, 1)
            ship["boost"] = _r(100 * ins.boost.reserves)
            ship["boost_low"] = ins.boost.critical
            ship["boosting"] = ins.boost.engaged
            if ins.HasField("g_meter"):
                ship["g"] = _r(ins.g_meter.current, 1)
                ship["g_max"] = _r(ins.g_meter.max, 1)      # peak G (reset by v_ifcs_reset_gmeter_max)
            ship["landed"] = fl.state.is_landed
            # night vision: the turret's canopy while in a manned turret, else the cockpit's (as CIG's field catalog)
            ship["light_amp"] = (f.turret.light_amplification if f.HasField("turret")
                                 else fl.settings.flight_light_amplification)
            if fl.state.HasField("gear"):
                ship["gear"] = _enum(types.VehicleComponentDeploymentState, fl.state.gear,
                                     "VEHICLE_COMPONENT_DEPLOYMENT_STATE_")
            if fl.state.HasField("vtol"):
                ship["vtol"] = _enum(types.VehicleComponentDeploymentState, fl.state.vtol,
                                     "VEHICLE_COMPONENT_DEPLOYMENT_STATE_")
            # MFD pages (Ship tab): flight instruments and each flight assist
            if ins.HasField("altitude"):
                ship["alt"] = _reading(ins.altitude)
            ship["ralt"], ship["vsi"] = _reading(ins.radar_altitude), _reading(ins.vertical_speed_indicator, 1)
            # with no planet below, the game keeps sending the last heading however you turn: no reading
            ship["heading"] = _r(ins.heading) % 360 if ins.HasField("altitude") and _reading(ins.altitude) is not None else None
            ship["atmo"] = _r(ins.atmospheric_density, 2)
            _height(ship, (v.get("me") or {}).get("where") or [], memo)
            # {assist: True on / False off}; assists the ship doesn't have are left out
            ship["ifcs"] = {fld.name[5:]: getattr(fl.settings, fld.name).active
                            for fld in fl.settings.DESCRIPTOR.fields
                            if fld.name.startswith("ifcs_") and fld.message_type is not None
                            and getattr(fl.settings, fld.name).enabled}
        if s.HasField("annunciators"):
            an = s.annunciators
            warn = {}
            for fld in an.DESCRIPTOR.fields:
                state = _enum(types.VehicleAnnunciator.AnnunciatorState, getattr(an, fld.name), "ANNUNCIATOR_STATE_")
                if state and state not in ("nominal", "off"):
                    warn[fld.name] = state
            _quiet(ship, warn)
            ship["warn"] = warn
            # the whole warning panel, lit or not (MFD power page)
            ship["ann"] = {fld.name: _enum(types.VehicleAnnunciator.AnnunciatorState, getattr(an, fld.name),
                                           "ANNUNCIATOR_STATE_") for fld in an.DESCRIPTOR.fields}
        if s.HasField("power"):   # the system groups switched off (shields off in a fight is worth a glance)
            ship["power_off"] = [fld.name for fld in s.power.DESCRIPTOR.fields if not getattr(s.power, fld.name)]
            ship["power"] = {fld.name: getattr(s.power, fld.name) for fld in s.power.DESCRIPTOR.fields}
            if not s.power.powerplants and ship["power"].get("weapons"):   # stays on after shutdown (SDK issue #16)
                ship["power"]["weapons"] = False
                ship["power_off"].append("weapons")
        if f.HasField("weapons"):
            w = f.weapons
            ship["guns"] = [sum(x.ready_to_fire for x in w.weapons), len(w.weapons)]
            ship["preset"] = w.preset_name or None
            ship["gimbals_locked"] = w.settings.gimbals_locked
            ship["staggered"] = w.settings.staggered_fire
            # weapon HUD settings that a game action toggles (lit buttons on the Controls)
            ws = w.settings
            ship["wpn_set"] = {"prec_lines": ws.precision_lines, "single_pip": ws.use_single_pips,
                               "lag_pip": ws.use_lag_pips, "pip_fade": ws.use_fading_pips, "magnified": ws.magnified_ui}
            # each weapon for the MFD weapons page: [name, powered, ready to fire, in the active preset]
            ship["weapons"] = [[weapon_name(x.name, memo.get("weapon_name")), x.is_powered, x.ready_to_fire, x.contained_in_preset] for x in w.weapons][:24]
            cm: dict = {}
            for pod in w.countermeasures:
                kind = _enum(types.Countermeasures.CountermeasureType, pod.type, "COUNTERMEASURE_TYPE_")
                if kind:
                    cm[kind] = cm.get(kind, 0) + pod.amount
            ship["cm"] = cm
        v["ship"] = ship
    v["events"] = [e for e in (_enum(types.GameEvent.GameEventType, ev.type, "GAME_EVENT_TYPE_")
                               for ev in f.events.events) if e]
    return v


GAS_GIANTS = {"Crusader", "Pyro V"}      # no ground to measure from
JUMP_STATES = {"traveling", "cooldown"}


def _quiet(ship: dict, warn: dict) -> None:
    """Lights that are lit for a normal reason aren't warnings. They still show on the MFD's panel. Seen by several projects
    in real 5.0 sessions (docs/telemetry.md): the thruster light is on for the whole of every quantum jump and some seconds
    after; amber weapons means less than full power on the guns; NAV switches the shields off."""
    if (ship.get("qt") or {}).get("state") in JUMP_STATES:
        warn.pop("thr", None)
    if warn.get("wpn", "").startswith("minor"):
        warn.pop("wpn")
    if ship.get("shields_nav"):
        warn.pop("shld", None)


def _height(ship: dict, where: list, memo: dict) -> None:
    """The game sends no height above ground when you're high up. "hgt" then is the height above the ground last measured
    near here, else above sea level, so the ground warning starts in time on a fast dive."""
    alt, ralt = ship.get("alt"), ship.get("ralt")
    place = where[-1] if where else None
    if alt is None or (where and where[-1] in GAS_GIANTS):
        return
    if ralt is not None:
        memo["ground"] = (place, alt - ralt)
        return
    g = memo.get("ground")
    ship["hgt"] = max(0, alt - (g[1] if g and g[0] == place else 0))


def shields_idle(ship: dict | None) -> bool:
    """The shields are switched off rather than shot down: NAV mode, or the generators have no power."""
    return bool(ship) and (bool(ship.get("shields_nav")) or "shield_generators" in (ship.get("power_off") or ()))


class FuelBurn:
    """Minutes of hydrogen left at the current burn, from how fast the tank fell over the last minute. None while the
    tank isn't falling (landed, coasting), just after refuelling or a ship change, or before there's enough to go by."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._ship, self._s = None, []

    def feed(self, t: float, ship, fuel: float) -> int | None:
        if ship != self._ship or (self._s and fuel > self._s[-1][1] + 0.001):    # another ship, or refuelled
            self._ship, self._s = ship, []
        self._s.append((t, fuel))
        while self._s and t - self._s[0][0] > FUEL_WINDOW_S:
            self._s.pop(0)
        t0, f0 = self._s[0]
        if t - t0 < FUEL_MIN_S or f0 - fuel < FUEL_MIN_DROP:
            return None
        return max(0, round(fuel / ((f0 - fuel) / (t - t0)) / 60))


class SpeedChange:
    """How fast the speed is changing, m/s² (+ speeding up, - slowing down): the slope over the last ACC_WINDOW_S. The
    game sends no throttle or brake, only the speed. None until there's enough to go by, after a gap or a ship change."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._ship, self._s = None, []

    def feed(self, t: float, ship, speed: float) -> float | None:
        if ship != self._ship or (self._s and not 0 <= t - self._s[-1][0] < ACC_WINDOW_S):
            self._ship, self._s = ship, []
        self._s.append((t, speed))
        while t - self._s[0][0] > ACC_WINDOW_S:
            self._s.pop(0)
        if len(self._s) < 4 or t - self._s[0][0] < ACC_WINDOW_S / 2:
            return None
        n = len(self._s)
        mt, mv = sum(x for x, _ in self._s) / n, sum(y for _, y in self._s) / n
        a = sum((x - mt) * (y - mv) for x, y in self._s) / sum((x - mt) ** 2 for x, _ in self._s)
        return 0.0 if abs(a) < ACC_STEADY else round(a, 1)


# ------------------------------------------------------------------ client
def fight_sample(v: dict, frame) -> dict:
    """What fights.FightWatcher needs from one frame: live (fight clips) and when replaying a recording (recorder.py)."""
    me, sh = v.get("me") or {}, v.get("ship")
    return {"health": me.get("health"), "ship": sh is not None, "hull": (sh or {}).get("health"),
            "shields": None if shields_idle(sh) else (sh or {}).get("shields"), "warn": set((sh or {}).get("warn") or ()),
            "events": list(v.get("events") or ()),
            "gunfire": frame.force_feedback.gunfire if frame.HasField("force_feedback") else 0.0}


class TelemetryClient(threading.Thread):
    """Follows the game's telemetry stream while it's on, reconnecting when the game starts again.

    config() -> (enabled, passphrase, port). Callbacks run on this thread:
      on_view()          the view changed (at most every PUSH_EVERY s)
      on_event(kind)     a game event: "actor_dead", "actor_downed", "actor_respawn", ...
      on_balance(value)  the aUEC balance changed and held for BALANCE_STABLE_S
    """

    def __init__(self, stop: threading.Event, config, on_view=None, on_event=None, on_balance=None, on_frame=None,
                 recorder=None, item_name=None, on_full=None, on_death=None):
        super().__init__(name="Telemetry", daemon=True)
        self.stop_event = stop
        self.config = config
        self.on_view = on_view or (lambda: None)
        self.on_event = on_event or (lambda kind: None)
        self.on_balance = on_balance or (lambda value: None)
        self.on_frame = on_frame          # every frame: a small sample for fights.FightWatcher (fight clips)
        self.on_full = on_full or (lambda now, view: None)       # every frame's view (landings.py)
        self.on_death = on_death or (lambda card, view: None)    # the death card, once (career.py)
        self.recorder = recorder          # recorder.FlightRecorder: keeps the frames on disk for replays
        self.doctor = PerfDoctor()        # "is it me or the server?" from the game's debug numbers (perfdiag.py)
        self.status = "starting"
        self.view: dict = {}
        self.frames = 0
        self.last_frame = 0.0
        self._wake = threading.Event()
        self._call = None
        self._lock = threading.Lock()
        self._bad_key = None          # (passphrase, port) the game refused: not retried until it changes
        self._contract: dict = {}
        self._memo: dict = {"weapon_name": item_name}   # item_name(class) -> a part's real name (shipyard.py)
        self._fuel = FuelBurn()
        self._acc = SpeedChange()
        self._acc_from = 0.0
        self._hits = HitReader()           # ballistic / energy fire and from which side (hits.py)
        self._hit_ship, self._idle = None, False
        self._trail = Trail()              # the last 30 s, for the death card
        self._downed_at = 0.0
        self.death: dict | None = None     # the death card: the latest death's clues and trail (until the next one)
        self._pushed = 0.0
        self._pushed_view = None
        self._bal_cand: tuple | None = None    # (value, since)
        self._bal_saved: int | None = None

    # ------------------------------------------------------------ control
    def reconfigure(self):
        """The settings changed: drop the current stream and start over with the new ones."""
        self._bad_key = None
        self._cancel()
        self._wake.set()

    def close(self):
        self._cancel()
        self._wake.set()

    def _cancel(self):
        with self._lock:
            call = self._call
        if call is not None:
            try:
                call.cancel()
            except Exception:  # noqa: BLE001 - already finished
                pass

    # ------------------------------------------------------------ state
    @property
    def live(self) -> bool:
        return bool(self.last_frame) and time.time() - self.last_frame < STALE_S

    def balance_live(self) -> bool:
        """True while the stream gives the balance, so the mobiGlas doesn't need reading (wallet.py)."""
        return self.live and (self.view.get("me") or {}).get("balance") is not None

    def info(self) -> dict:
        """For the dashboard: status, and the latest view while live."""
        live = self.live
        status = self.status
        if status == "live" and not live:
            status = "connected - no data right now (loading, or the game is paused)"
        return {"status": status, "live": live, "view": self.view if live else None,
                "diag": self.doctor.report() if live else None, "death": self.death}

    # ------------------------------------------------------------ thread
    def run(self):
        try:
            grpc, api, types = load_schema()
        except Exception as e:  # noqa: BLE001 - a broken install mustn't stop the rest of the app
            self.status = f"unavailable ({e.__class__.__name__}: {e})"
            log.warning("game telemetry unavailable: %s", e)
            return
        fails = 0
        while not self.stop_event.is_set():
            enabled, passphrase, port = self.config()
            key = (passphrase, port)
            if not enabled:
                self.status = "off"
            elif not passphrase:
                self.status = "needs the passphrase from the game"
            elif key == self._bad_key:
                pass        # status already says why; wait for another passphrase
            else:
                self.status = "connecting"
                try:
                    self._stream(grpc, api, types, passphrase, port)
                    fails = 0
                except grpc.RpcError as e:
                    fails = self._failed(grpc, e, key, fails)
                except Exception as e:  # noqa: BLE001 - keep the thread alive whatever a frame holds
                    log.exception("game telemetry stream failed")
                    self.status = f"error: {e.__class__.__name__}"
                    fails += 1
                self.last_frame = 0.0
                self._pushed_view = None
                self.on_view()
                if self.stop_event.is_set():
                    break
                self._wake.wait(RETRY_S[min(fails, len(RETRY_S)) - 1] if fails else RETRY_S[0])
                self._wake.clear()
                continue
            self._wake.wait(2.0)
            self._wake.clear()

    def _failed(self, grpc, e, key, fails: int) -> int:
        code = e.code() if hasattr(e, "code") else None
        if code == grpc.StatusCode.UNAUTHENTICATED:
            self._bad_key = key
            self.status = "the game refused the passphrase - copy it again from the game's options"
            return fails
        if code == grpc.StatusCode.CANCELLED:
            return 0                                      # settings changed, or closing
        if code == grpc.StatusCode.RESOURCE_EXHAUSTED:
            self.status = "the game is pausing logins for a moment"
            return max(fails, 1)
        if code == grpc.StatusCode.UNAVAILABLE:
            detail = (e.details() or "") if hasattr(e, "details") else ""
            if "passphrase" in detail.lower():
                self.status = "the game has no passphrase yet - open its telemetry options"
            else:
                self.status = "waiting for Star Citizen (with Game Telemetry on)"
            return fails + 1
        self.status = f"error: {code.name if code else e}"
        return fails + 1

    def _stream(self, grpc, api, types, passphrase: str, port: int):
        channel = grpc.insecure_channel(f"127.0.0.1:{int(port)}", options=[("grpc.enable_http_proxy", 0)])
        try:
            stream = channel.unary_stream(METHOD, request_serializer=api.TelemetryStreamRequest.SerializeToString,
                                          response_deserializer=api.TelemetryStreamResponse.FromString)
            call = stream(api.TelemetryStreamRequest(), metadata=(("authorization", f"Bearer {passphrase}"),))
            with self._lock:
                self._call = call
            if self.stop_event.is_set():
                call.cancel()
            for frame in call:
                self._frame(frame, types)
        finally:
            with self._lock:
                self._call = None
            channel.close()
            if self.recorder is not None:
                self.recorder.end()                       # one recording per stream (game run)

    def _frame(self, frame, types):
        now = time.time()
        if not self.last_frame:
            log.info("game telemetry connected")
        self.status = "live"
        self.last_frame = now
        self.frames += 1
        v = frame_view(frame, types, self._contract, self._memo)
        sh = v.get("ship")
        if sh is not None and frame.vehicle.state.HasField("flight") and sh.get("fuel_h") is not None:
            left = self._fuel.feed(now, sh.get("class"), frame.vehicle.state.flight.instruments.hydrogen_fuel)
            if left is not None:
                sh["fuel_h_min"] = left
        else:
            self._fuel.reset()
        # not JUMP_STATES: the cooldown goes on long after a jump, while you fly normally (seen in a real flight)
        if sh is not None and (sh.get("qt") or {}).get("state") == "traveling":
            self._acc_from = now + ACC_AFTER_JUMP_S
        if (sh is not None and frame.vehicle.state.HasField("flight") and not sh.get("landed")
                and now >= self._acc_from):
            sh["acc"] = self._acc.feed(now, sh.get("class"), frame.vehicle.state.flight.instruments.speed)
        else:
            self._acc.reset()
        if sh is not None:
            if sh.get("class") != self._hit_ship:
                self._hits.reset()
                self._hit_ship = sh.get("class")
            idle = shields_idle(sh)
            if idle and not self._idle:
                self._hits.reset()               # going into NAV drains the shields: that isn't somebody shooting
            self._idle = idle
            hits = self._hits.feed(now, sh.get("health"), None if idle else sh.get("shields"), () if idle else sh.get("faces"))
            if hits:
                sh["hits"] = hits
        else:
            self._hit_ship = None
        self._trail.feed(now, v, sh.get("hits") if sh else None)
        if "actor_respawn" in v["events"]:
            self._downed_at = 0.0
        if "actor_downed" in v["events"]:
            if now - self._downed_at < DOWNED_REPEAT_S:      # 5.0 sends the same downing several times
                v["events"] = [e for e in v["events"] if e != "actor_downed"]
            else:
                self._downed_at = now
        if "actor_dead" in v["events"]:
            pts = self._trail.points
            self.death = {"t": int(now * 1000), "clues": death_clues(pts, downed=now - self._downed_at < 300),
                          "trail": [dict(p, t=round(p["t"] - now, 1)) for p in pts]}
            self._pushed_view, self._pushed = None, 0.0     # show the card straight away
            try:
                self.on_death(self.death, v)
            except Exception:  # noqa: BLE001 - keeping a note must never stop the telemetry
                log.exception("death card")
        try:
            self.on_full(now, v)
        except Exception:  # noqa: BLE001
            log.exception("landing watcher")
        if self.recorder is not None:
            try:
                self.recorder.feed(frame, v["game"]["state"] == "in_game", bool(v["events"]))
            except Exception:  # noqa: BLE001 - the recorder must never stop the telemetry
                log.exception("flight recorder")
        if self.on_frame:
            try:
                self.on_frame(fight_sample(v, frame))
            except Exception:  # noqa: BLE001 - a clip helper must never stop the telemetry
                log.exception("telemetry frame handler")
        for kind in v.pop("events"):
            try:
                self.on_event(kind)
            except Exception:  # noqa: BLE001
                log.exception("telemetry event handler")
        self.doctor.feed(v.get("perf"))
        self._balance((v.get("me") or {}).get("balance"), now)
        self.view = v
        every = PUSH_EVERY_SHIP if "ship" in v else PUSH_EVERY
        if v != self._pushed_view and now - self._pushed >= every:
            self._pushed, self._pushed_view = now, v
            self.on_view()

    def _balance(self, value: int | None, now: float):
        """Record a new balance once it has held for BALANCE_STABLE_S. The wait matters for the Economy tab: it
        explains balance changes with the purchases in the log, so a reading must come after the purchase's log
        line, never between the money leaving and the line being written."""
        if value is None:
            return
        if self._bal_cand is None or self._bal_cand[0] != value:
            self._bal_cand = (value, now)
        elif value != self._bal_saved and now - self._bal_cand[1] >= BALANCE_STABLE_S:
            self._bal_saved = value
            try:
                self.on_balance(value)
            except Exception:  # noqa: BLE001
                log.exception("telemetry balance handler")
