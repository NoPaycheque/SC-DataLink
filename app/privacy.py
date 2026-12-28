# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Streamer mode: hides what a viewer shouldn't see, before it reaches any page (docs/clips.md, "Streamer mode").

Everything the dashboard, the overlays and /api/live show is JSON from this app, so it's cleaned in one place: your
handle and character id, the group code, invite and relay, server ids and names, and your Windows user name in file
paths. Money is blurred by the page itself (class "priv"). Your logs and saved files aren't touched.
"""
from __future__ import annotations

import json
import os
import re

SHARD_RE = re.compile(r"\bp(?:ub|tu)_[a-z0-9]+_\d+_\d+\b", re.I)


def scrubber(state) -> "callable":
    """-> clean(json text) for the current player and group."""
    me, st = state.me, state.settings
    swaps: list[tuple[str, str]] = []
    for value, shown in ((me.get("name"), "Pilot"), (me.get("geid"), "0"), (st.get("group_code"), "hidden"),
                         (st.get("relay_url"), "hidden"), (os.environ.get("USERNAME"), "you")):
        if value and len(str(value)) >= 3:
            swaps.append((json.dumps(str(value))[1:-1], shown))
    swaps.sort(key=lambda s: -len(s[0]))
    names = [json.dumps(e["name"])[1:-1] for e in state.servers.names.names.values() if len(e.get("name") or "") >= 4]

    def clean(text: str) -> str:
        for a, b in swaps:
            text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(a)}(?![A-Za-z0-9])", b, text, flags=re.I)
        for n in names:
            text = text.replace(n, "hidden")
        return SHARD_RE.sub("hidden", text)
    return clean
