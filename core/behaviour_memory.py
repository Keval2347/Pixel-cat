"""Compact local behavioural memory persisted to JSON."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import time
from typing import Any


DEFAULT_MEMORY: dict[str, Any] = {
    "mood": "happy",
    "personality": "friendly",
    "energy": 80.0,
    "last_interaction_ts": 0.0,
    "recent_interactions": {
        "clicks": 0,
        "double_clicks": 0,
        "pets": 0,
        "drags": 0,
    },
    "recent_dialogues": [],
}


class BehaviourMemory:
    """Persists mood, energy, personality, and recent interaction/dialogue history."""

    def __init__(self, memory_path: Path) -> None:
        self.memory_path = memory_path
        self._data: dict[str, Any] = copy.deepcopy(DEFAULT_MEMORY)
        self.load()

    def load(self) -> dict[str, Any]:
        self._data = copy.deepcopy(DEFAULT_MEMORY)
        if self.memory_path.exists():
            try:
                raw = json.loads(self.memory_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if k == "recent_interactions" and isinstance(v, dict):
                            self._data["recent_interactions"].update(v)
                        elif k in self._data:
                            self._data[k] = v
            except (OSError, json.JSONDecodeError):
                pass
        else:
            self.save()
        return self._data

    def save(self) -> None:
        self.memory_path.parent.mkdir(parents=True, exist_ok=True)
        self.memory_path.write_text(json.dumps(self._data, indent=2), encoding="utf-8")

    @property
    def mood(self) -> str:
        return str(self._data.get("mood", "happy"))

    @mood.setter
    def mood(self, value: str) -> None:
        self._data["mood"] = value

    @property
    def personality(self) -> str:
        return str(self._data.get("personality", "friendly"))

    @personality.setter
    def personality(self, value: str) -> None:
        self._data["personality"] = value

    @property
    def energy(self) -> float:
        return float(self._data.get("energy", 80.0))

    @energy.setter
    def energy(self, value: float) -> None:
        self._data["energy"] = float(value)

    @property
    def recent_dialogues(self) -> list[str]:
        return list(self._data.get("recent_dialogues", []))

    def record_dialogue(self, text: str, max_history: int = 12) -> None:
        history = list(self._data.get("recent_dialogues", []))
        if text in history:
            history.remove(text)
        history.append(text)
        self._data["recent_dialogues"] = history[-max_history:]

    def record_interaction(self, kind: str) -> None:
        self._data["last_interaction_ts"] = time.time()
        counts = self._data.setdefault("recent_interactions", {})
        if kind in counts:
            counts[kind] = int(counts[kind]) + 1

    def reset_mood(self, baseline_mood: str = "happy") -> None:
        self._data["mood"] = baseline_mood
        self.save()

    def reset_history(self, baseline_mood: str = "happy") -> None:
        self._data["mood"] = baseline_mood
        self._data["energy"] = 80.0
        self._data["last_interaction_ts"] = 0.0
        self._data["recent_interactions"] = copy.deepcopy(DEFAULT_MEMORY["recent_interactions"])
        self._data["recent_dialogues"] = []
        self.save()
