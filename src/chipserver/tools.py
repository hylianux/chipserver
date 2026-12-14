"""Finding the native helpers (native/sidpcm, native/hvlpcm): a configured path, PATH, or the
repo's native/ folder when running from a checkout."""

from __future__ import annotations

import shutil
from pathlib import Path

NATIVE = Path(__file__).resolve().parents[2] / "native"


def find(name: str, configured: str | None = None) -> str | None:
    if configured:
        return configured
    local = NATIVE / name
    return shutil.which(name) or (str(local) if local.is_file() else None)
