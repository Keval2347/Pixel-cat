"""Energy system influencing animation cadence and activity frequency."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, Signal


class EnergyManager(QObject):
    """Tracks Pixel Cat's energy (15..100) without ever making the cat unusable."""

    energy_changed = Signal(float)
    energy_tier_changed = Signal(str)  # high | medium | low | very_low

    MIN_ENERGY = 15.0
    MAX_ENERGY = 100.0

    def __init__(self, initial_energy: float = 80.0, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._energy = self._clamp(initial_energy)
        self._last_tier = self.tier

    @property
    def tier(self) -> str:
        """Return qualitative energy tier without making the cat unresponsive."""
        if self._energy >= 75.0:
            return "high"
        if self._energy >= 45.0:
            return "medium"
        if self._energy >= 25.0:
            return "low"
        return "very_low"

    @classmethod
    def _clamp(cls, value: float) -> float:
        return max(cls.MIN_ENERGY, min(cls.MAX_ENERGY, float(value)))

    @property
    def energy(self) -> float:
        return self._energy

    @property
    def activity_multiplier(self) -> float:
        """Return pacing multiplier in [0.65, 1.15] based on current energy."""
        if self._energy < 30.0:
            return 0.65
        if self._energy < 55.0:
            return 0.85
        if self._energy > 85.0:
            return 1.15
        return 1.0

    def adjust(self, delta: float) -> float:
        new_val = self._clamp(self._energy + delta)
        if abs(new_val - self._energy) >= 0.01:
            self._energy = new_val
            self.energy_changed.emit(self._energy)
            new_tier = self.tier
            if new_tier != self._last_tier:
                self._last_tier = new_tier
                self.energy_tier_changed.emit(new_tier)
        return self._energy

    def on_playful_action(self) -> float:
        return self.adjust(-1.5)

    def on_idle_tick(self) -> float:
        return self.adjust(-0.2)

    def on_rest_tick(self) -> float:
        return self.adjust(0.5)

    def on_sleep_tick(self) -> float:
        return self.adjust(2.0)

    def reset(self) -> None:
        self._energy = 80.0
        self.energy_changed.emit(self._energy)
