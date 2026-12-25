"""Tests for source vs frozen PyInstaller path resolution."""

from __future__ import annotations

import os
from pathlib import Path
import sys

from utils.paths import resource_base_dir, writable_data_dir


def test_source_paths_point_to_repo_root(monkeypatch) -> None:
    monkeypatch.delenv("PIXEL_CAT_DATA_DIR", raising=False)
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    expected = Path(__file__).resolve().parent.parent
    assert resource_base_dir() == expected
    assert writable_data_dir() == expected


def test_frozen_paths_separate_meipass_and_localappdata(monkeypatch, tmp_path: Path) -> None:
    meipass = tmp_path / "_meipass"
    local_app = tmp_path / "LocalAppData"
    monkeypatch.delenv("PIXEL_CAT_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local_app))

    assert resource_base_dir() == meipass
    assert writable_data_dir() == local_app / "PixelCat"


def test_data_dir_env_override(monkeypatch, tmp_path: Path) -> None:
    custom = tmp_path / "custom_data"
    monkeypatch.setenv("PIXEL_CAT_DATA_DIR", str(custom))
    assert writable_data_dir() == custom
