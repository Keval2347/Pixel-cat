"""Tests for ConfigManager."""

from pathlib import Path
from utils.config_manager import ConfigManager


def test_creates_default_config_and_persists(tmp_path: Path) -> None:
    cfg_path = tmp_path / "settings.json"
    cfg = ConfigManager(cfg_path)
    assert cfg_path.exists()
    assert cfg.get("features", "cursor_reactions") is True
    assert cfg.get("idle", "sleep_threshold_seconds") == 300

    cfg.set("idle", "sleep_threshold_seconds", 420)
    reloaded = ConfigManager(cfg_path)
    assert reloaded.get("idle", "sleep_threshold_seconds") == 420


def test_handles_corrupted_json(tmp_path: Path) -> None:
    cfg_path = tmp_path / "settings.json"
    cfg_path.write_text("{bad json", encoding="utf-8")
    cfg = ConfigManager(cfg_path)
    assert cfg.get("features", "typing_reactions") is True
