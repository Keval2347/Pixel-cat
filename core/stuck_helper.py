"""Local-only Stuck Helper recording one-line reflections after long focus sessions."""

from __future__ import annotations

from datetime import datetime
import random
from typing import Optional

from data.database import DatabaseManager
from utils.config_manager import ConfigManager

STUCK_PROMPTS: tuple[str, ...] = (
    "What are you stuck on?",
    "Anything blocking your progress right now?",
    "Which tiny piece felt hardest in that session?",
    "Drop one line about what needs untangling next:",
    "What slowed your flow down just now?",
)


class StuckHelperManager:
    """Picks varied reflection prompts and saves optional one-line answers locally in SQLite."""

    def __init__(self, db: DatabaseManager, config: ConfigManager) -> None:
        self._db = db
        self._config = config
        self._last_prompt: Optional[str] = None

    def is_enabled(self) -> bool:
        return bool(self._config.get("features", "stuck_helper_enabled", True))

    def should_prompt_after_focus(self, session_minutes: int, min_minutes: int = 25) -> bool:
        return self.is_enabled() and session_minutes >= min_minutes

    def next_prompt(self) -> str:
        choices = [p for p in STUCK_PROMPTS if p != self._last_prompt] or list(STUCK_PROMPTS)
        picked = random.choice(choices)
        self._last_prompt = picked
        return picked

    def save_note(self, note: str, session_minutes: int = 0) -> Optional[int]:
        """Save a trimmed one-line reflection to SQLite only on this computer."""
        clean = " ".join(note.strip().splitlines()).strip()
        if not clean:
            return None
        now_iso = datetime.now().isoformat(timespec="seconds")
        return self._db.execute(
            "INSERT INTO stuck_notes (note, session_minutes, created_at) VALUES (?, ?, ?)",
            (clean, max(0, int(session_minutes)), now_iso),
        )

    def recent_notes(self, limit: int = 10) -> list[dict]:
        rows = self._db.query_all(
            "SELECT id, note, session_minutes, created_at FROM stuck_notes ORDER BY id DESC LIMIT ?",
            (max(1, int(limit)),),
        )
        return [dict(r) for r in rows]
