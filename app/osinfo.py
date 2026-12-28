# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Windows helpers: opening a folder, and where the data folder goes. SC DataLink is a Windows app; IS_WINDOWS only keeps
the modules importable elsewhere (reading the code, running a test)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"


def open_path(path) -> None:
    """Open a file or folder in Explorer or its own program."""
    os.startfile(str(path))  # type: ignore[attr-defined]


def data_root() -> Path:
    """Where the app's data folder goes: %LOCALAPPDATA%."""
    return Path(os.environ.get("LOCALAPPDATA") or str(Path.home()))
