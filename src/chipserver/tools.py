"""Finding the native helpers (native/sidpcm, native/hvlpcm): a configured path, PATH, or the
repo's native/ folder when running from a checkout."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

NATIVE = Path(__file__).resolve().parents[2] / "native"
# bundled (PyInstaller, as in the desktop app): the helpers sit next to the program, wherever
# that is mounted this time (an AppImage moves on every launch)
BUNDLED = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None


def find(name: str, configured: str | None = None) -> str | None:
    if configured:
        return configured
    if BUNDLED and (BUNDLED / name).is_file():
        return str(BUNDLED / name)
    local = NATIVE / name
    return shutil.which(name) or (str(local) if local.is_file() else None)
