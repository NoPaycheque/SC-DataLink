# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Keeps a studio voice the same person (docs/ship-voice.md). Asked for two or three words, the voice model often answers in
someone else's voice: "Pull up!" came out at twice the pitch of the voice's own recording. Three things stop that:

- each line is made as a continuation of the voice's own recording, after a short lead-in sentence that's cut off again;
- several takes are made, and the one closest to the voice is kept;
- how it should sound decides which of the fitting takes is best, instead of asking for another voice.
"""
from __future__ import annotations

import array
import math
import re
import statistics

EXCITED = re.compile(r"urgent|alarm|shout|sharp|scared|panic|excit|quick|fast|tense|loud|yell|hurr|frantic|delight", re.I)
CALM = re.compile(r"calm|soft|sleep|slow|relax|gentle|whisper|quiet|bored|warm|tired|afterthought|soothing|lazy", re.I)
# Said first and cut off again. Tested on 60 takes: this one always leaves a clean pause ("Okay, listen." left words behind).
LEAD = "Listen to me."
AIM = {"excited": 1.12, "calm": 0.96, "plain": 1.0}      # the pitch to look for, next to the voice's own
FAR = math.log2(1.3)                                     # further away than this, it's somebody else


def mood(how: str) -> str:
    """Asked for both, calm wins: "concerned, amused, calm"."""
    return "calm" if CALM.search(how or "") else "excited" if EXCITED.search(how or "") else "plain"


def pitch(rate: int, a) -> float:
    """The voice's middle pitch in Hz, 0 when there's none."""
    k = max(1, rate // 4000)
    x = [sum(a[i:i + k]) / k for i in range(0, len(a) - k, k)]
    r, n = rate / k, 240
    lo, hi, got = int(r / 550), int(r / 70), []
    frames = [x[i:i + n + hi] for i in range(0, len(x) - n - hi, 160)]
    power = [sum(v * v for v in f[:n]) for f in frames]
    top = max(power, default=0)
    for f, p in zip(frames, power):
        if p < top * 0.03 or not p:
            continue
        head = f[:n]
        c = []
        for lag in range(lo, hi + 1):
            other = f[lag:lag + n]
            c.append(sum(map(float.__mul__, head, other)) / math.sqrt(p * sum(v * v for v in other) + 1e-9))
        best = max(c)
        if best < 0.6:
            continue
        i = next((j for j in range(1, len(c) - 1) if c[j] > 0.88 * best and c[j] >= c[j - 1] and c[j] >= c[j + 1]), 0)
        if not i:                                        # only at the edge: that's the sound of the mouth, not of the voice
            continue
        d = 0.0
        if (q := c[i - 1] - 2 * c[i] + c[i + 1]):
            d = 0.5 * (c[i - 1] - c[i + 1]) / q
        got.append(r / (lo + i + d))
    return statistics.median(got) if len(got) >= 3 else 0.0


def lead_end(rate: int, a) -> int | None:
    """Where the words after the lead-in begin: after the first clear pause at the time it should be over. None without one."""
    step = rate // 100
    lev = [math.sqrt(sum(v * v for v in a[i:i + step:4]) / (step / 4)) for i in range(0, len(a) - step, step)]
    if len(lev) < 60:
        return None
    quiet = sorted(lev)[int(len(lev) * 0.9)] * 0.1
    start = next((i for i in range(len(lev) - 5) if min(lev[i:i + 5]) > quiet), 0)
    gaps, run = [], 0
    for i in range(start + 40, len(lev)):
        if lev[i] < quiet:
            run += 1
            continue
        if run > 5 and i - run <= start + 150:           # said in 0.4 to 1.5 s
            gaps.append((run, i))
        run = 0
    long = max(gaps, default=(0, 0))[0]                  # the first, not the longest: "Pull up. Pull up." has a pause of its own
    return next(((i - min(4, n // 2)) * step for n, i in gaps if n >= 0.45 * long), None)


def cut_leads(takes: list) -> list:
    """The takes without their lead-in. One whose lead-in is much longer or shorter than the others' was cut in the wrong place."""
    ends = [(r, a, e) for r, a in takes if (e := lead_end(r, a))]
    if not ends:
        return []
    mid = statistics.median(e / r for r, _, e in ends)
    return [(r, a[e:]) for r, a, e in ends if 0.7 * mid <= e / r <= 1.25 * mid]


def whole(takes: list) -> list:
    """Without the ones much shorter than the rest: those lost some of their words in the cut."""
    secs = sorted((len(a) / r for r, a in takes), reverse=True)      # next to the second longest: most of them can be short
    return [(r, a) for r, a in takes if len(a) / r >= 0.55 * secs[min(1, len(secs) - 1)]]


def choose(takes: list, own: float, how: str) -> tuple[int, bool]:
    """(which take, whether it really fits). takes: [(rate, sound)]. own: the voice's own pitch."""
    m = mood(how)
    secs = [len(a) / r for r, a in takes]
    mid = statistics.median(secs)
    best, fits = (9e9, 0), False
    for i, (r, a) in enumerate(takes):
        p = pitch(r, a)
        off = abs(math.log2(p / (own * AIM[m]))) if p and own else 0.5
        tempo = math.log2(secs[i] / mid)                 # calm likes the slow takes, excited the quick ones
        score = 3 * off + (tempo if m == "excited" else -tempo if m == "calm" else abs(tempo)) * 0.4 + (9 if off > FAR else 0)
        if score < best[0]:
            best, fits = (score, i), off <= FAR or not own
    return best[1], fits
