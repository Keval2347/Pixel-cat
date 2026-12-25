"""Context-aware, personality-driven dialogue manager with cooldowns and history deduplication."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import random
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, Signal

from core.behaviour_memory import BehaviourMemory
from core.personality_manager import PersonalityManager
from utils.config_manager import ConfigManager
from utils.time_manager import is_in_quiet_hours

logger = logging.getLogger("pixel_cat.dialogue_manager")


class DialogueManager(QObject):
    """Selects non-repetitive, context-appropriate speech lines from dialogues.json."""

    dialogue_ready = Signal(str, int)  # (text, duration_ms)

    def __init__(
        self,
        dialogues_path: Path,
        config: ConfigManager,
        personality: PersonalityManager,
        memory: BehaviourMemory,
        can_interrupt_fn: Callable[[], bool],
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._path = dialogues_path
        self._config = config
        self._personality = personality
        self._memory = memory
        self._can_interrupt = can_interrupt_fn
        self._bank: dict[str, dict[str, list[str]]] = {}
        self._last_unsolicited_ts = 0.0
        self._last_interactive_ts = 0.0
        self._load_dialogues()

    def _load_dialogues(self) -> None:
        if not self._path.exists():
            logger.warning("dialogues.json missing at %s", self._path)
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._bank = data
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to load dialogues.json: %s", exc)

    def _is_quiet_hours(self) -> bool:
        if not self._config.get("reminders", "quiet_hours_enabled", True):
            return False
        start = str(self._config.get("reminders", "quiet_hours_start", "22:00"))
        end = str(self._config.get("reminders", "quiet_hours_end", "07:00"))
        return is_in_quiet_hours(start, end)

    def pick_line(self, category: str, personality_key: Optional[str] = None) -> Optional[str]:
        """Select a line for `category` and `personality_key`, avoiding recent repeats."""
        pkey = personality_key or self._personality.current.value
        pool = self._bank.get(pkey, {}).get(category) or self._bank.get("friendly", {}).get(category)
        if not pool:
            return None

        recent = set(self._memory.recent_dialogues)
        fresh = [line for line in pool if line not in recent]
        choice = random.choice(fresh or pool)
        self._memory.record_dialogue(choice)
        return choice

    def trigger_interactive(
        self,
        category: str,
        min_cooldown_s: float = 4.0,
        duration_ms: int = 4200,
        now_monotonic: Optional[float] = None,
    ) -> Optional[str]:
        """Trigger a dialogue in response to direct user interaction."""
        if not self._config.get("features", "random_conversations", True) and category != "personality_change":
            return None
        if self._is_quiet_hours() and category != "personality_change":
            return None
        if not self._can_interrupt() and category != "personality_change":
            return None

        now = now_monotonic if now_monotonic is not None else time.monotonic()
        if category != "personality_change" and (now - self._last_interactive_ts) < min_cooldown_s:
            return None

        line = self.pick_line(category)
        if line:
            self._last_interactive_ts = now
            self.dialogue_ready.emit(line, duration_ms)
        return line

    def trigger_unsolicited(
        self,
        category: str = "idle",
        duration_ms: int = 4800,
        now_monotonic: Optional[float] = None,
    ) -> Optional[str]:
        """Trigger an unsolicited dialogue if cooldown, quiet hours, and activity allow."""
        if not self._config.get("features", "random_conversations", True):
            return None
        if self._is_quiet_hours():
            return None
        if not self._can_interrupt():
            return None

        freq_min = max(2, int(self._config.get("dialogue", "unsolicited_frequency_minutes", 15)))
        cooldown_s = freq_min * 60.0
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        if self._last_unsolicited_ts > 0.0 and (now - self._last_unsolicited_ts) < cooldown_s:
            return None

        line = self.pick_line(category)
        if line:
            self._last_unsolicited_ts = now
            self.dialogue_ready.emit(line, duration_ms)
        return line
