# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Push-to-talk voice commands (docs/voice.md): press the talk key, say one phrase, one ship action is sent.

- **Offline.** Windows' own desktop speech engine (SAPI 5) listens for a fixed list of phrases. No sound is recorded,
  kept or sent anywhere, and the microphone is only open for LISTEN_S after a press of the key.
- **One press, one phrase, one action.** The same rule as the Ship tab's buttons (CIG: actions "that the player
  deliberately initiates"). Nothing listens all the time, no phrase sends two actions, and nothing repeats.
- **Off by default,** and it also needs Ship controls and the game's own *Game Telemetry Actions* switch.
- **Ejecting, self-destruct and leaving a seat aren't in the list,** and can't be added: a misheard word mustn't do that.
"""
from __future__ import annotations

import ctypes
import logging
import re
import threading
import time

log = logging.getLogger(__name__)

LISTEN_S = 4.0
MIN_CONFIDENCE = 0.55
NEVER = re.compile(r"eject|self_?destruct|suicide|emergency_exit|exit_seat|get_up|jettison", re.I)
PHRASES = {
    "landing gear": "v_toggle_landing_system", "gear": "v_toggle_landing_system", "lights": "v_lights",
    "doors": "v_toggle_all_doors", "shields": "v_power_toggle_shields", "weapons": "v_power_toggle_weapons",
    "thrusters": "v_power_toggle_thrusters", "ship power": "v_power_toggle", "vertical takeoff": "v_vtol_toggle",
    "decouple": "v_ifcs_vector_decoupling_toggle", "couple": "v_ifcs_vector_decoupling_toggle",
    "gimbals": "v_weapon_gimbals_state_toggle", "speed limiter": "v_ifcs_speed_limiter_toggle",
    "g safety": "v_ifcs_toggle_gforce_safety", "cruise": "v_ifcs_throttle_swap_mode",
    "proximity assist": "v_ifcs_proximity_assist_toggle", "night vision": "v_light_amplification_toggle",
    "flight mode": "v_set_flight_mode", "guns": "v_set_guns_mode", "mining mode": "v_set_mining_mode",
    "salvage mode": "v_set_salvage_mode", "scan mode": "v_set_scan_mode", "quantum mode": "v_set_quantum_mode",
    "refuel mode": "v_set_refuel_mode"}


def phrases_for(own: dict | None) -> dict[str, str]:
    """The built-in phrases plus the player's own ({phrase: action}; "" removes one), without the dangerous actions."""
    out = dict(PHRASES)
    for k, a in (own or {}).items():
        k = " ".join(re.sub(r"[^a-z ]", " ", str(k).lower()).split())[:40]
        if k:
            out[k] = str(a)
    return {k: a for k, a in out.items() if a and not NEVER.search(a)}


def available() -> str | None:
    """None when it can listen, else why not."""
    try:
        import comtypes
        import comtypes.client as cc
    except (ImportError, OSError):
        return "Windows speech isn't available"
    try:
        comtypes.CoInitialize()
        rec = cc.CreateObject("SAPI.SpInprocRecognizer", dynamic=True)
        if rec.GetRecognizers().Count == 0:
            return "Windows has no speech recognition language installed (Settings > Time & language > Speech)"
        if rec.GetAudioInputs().Count == 0:
            return "no microphone found"
    except Exception as e:  # noqa: BLE001 - COM errors of any kind mean the same thing here
        return f"Windows speech isn't available ({e.__class__.__name__})"
    return None


def listen(phrases: list[str], seconds: float = LISTEN_S, wav: str | None = None) -> tuple[str | None, float]:
    """Listen once for one of the phrases. -> (phrase or None, confidence 0-1). wav: a file instead of the microphone
    (tests). Runs its own COM apartment, so call it from a worker thread."""
    from ctypes import wintypes

    import comtypes
    import comtypes.client as cc
    cc.gen_dir = None                            # keep the generated wrappers in memory: an exe has no folder for them
    comtypes.CoInitialize()
    got: list = []

    class Sink:
        def Recognition(self, *args):            # noqa: N802 - SAPI's name  (stream, position, type, result)
            info = args[-1].PhraseInfo
            got.append((info.GetText(), float(info.Rule.EngineConfidence)))
    try:
        rec = cc.CreateObject("SAPI.SpInprocRecognizer")
        if wav:
            stream = cc.CreateObject("SAPI.SpFileStream")
            stream.Open(wav)
            rec.AudioInputStream = stream
        else:
            rec.AudioInput = rec.GetAudioInputs().Item(0)
        ctx = rec.CreateRecoContext()
        grammar = ctx.CreateGrammar()
        rule = grammar.Rules.Add("cmd", 1 | 32, 0)            # top level, dynamic
        for p in phrases:
            rule.InitialState.AddWordTransition(None, p, " ", 1, "", 0, None, 1.0)      # words, split at spaces
        grammar.Rules.Commit()
        from comtypes.gen import SpeechLib                    # made by CreateObject above
        conn = cc.GetEvents(ctx, Sink(), interface=SpeechLib._ISpeechRecoContextEvents)
        grammar.CmdSetRuleState("cmd", 1)
        end = time.time() + seconds
        user32, msg = ctypes.windll.user32, wintypes.MSG()     # SAPI's events arrive as window messages on this thread
        while time.time() < end and not got:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.02)
        grammar.CmdSetRuleState("cmd", 0)
        del conn
    finally:
        comtypes.CoUninitialize()
    return got[0] if got else (None, 0.0)


class VoiceControl:
    """on_press() from the talk key -> listens once -> press(action). One at a time; a second press is ignored."""

    def __init__(self, settings, press, notify, listener=listen):
        self.settings, self.press, self.notify, self.listener = settings, press, notify, listener
        self._busy = threading.Lock()
        self.last: dict | None = None

    def on_press(self):
        if self.settings.get("voice_control") and self._busy.acquire(blocking=False):
            threading.Thread(target=self._once, name="Voice", daemon=True).start()

    def _once(self):
        try:
            table = phrases_for(self.settings.get("voice_phrases"))
            self.notify({"state": "listening"})
            heard, conf = self.listener(sorted(table))
            action = table.get((heard or "").lower())
            if not action or conf < MIN_CONFIDENCE:
                self.last = {"state": "unclear", "heard": heard, "confidence": round(conf, 2)}
            else:
                r = self.press(action)               # one phrase -> exactly one action
                self.last = {"state": "sent" if r.get("ok") else "failed", "heard": heard, "action": action,
                             "confidence": round(conf, 2), "error": r.get("error")}
        except Exception as e:  # noqa: BLE001 - no microphone, no speech engine
            log.info("voice: %s", e)
            self.last = {"state": "failed", "error": available() or str(e)[:120]}
        finally:
            self._busy.release()
        self.notify(self.last)
