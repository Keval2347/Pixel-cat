"""Path resolution helpers supporting both source runs and frozen PyInstaller .exe builds."""

from __future__ import annotations

import os
from pathlib import Path
import sys


def resource_base_dir() -> Path:
    """Return read-only base path for bundled assets and static config templates."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def writable_data_dir() -> Path:
    """Return persistent writable root for settings, memory JSONs, SQLite DB, and logs."""
    override = os.environ.get("PIXEL_CAT_DATA_DIR", "").strip()
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app) / "PixelCat"
    return Path(__file__).resolve().parent.parent
