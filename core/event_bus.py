"""Priority-queued, throttled event bus for Pixel Cat desktop & system reactions."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
import threading
import time
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, Signal


class EventPriority(IntEnum):
    LOW = 10
    NORMAL = 20
    IMPORTANT = 30
    CRITICAL = 40


@dataclass
class CatEvent:
    kind: str
    priority: EventPriority = EventPriority.NORMAL
    payload: dict[str, Any] = field(default_factory=dict)
    created_ts: float = field(default_factory=time.monotonic)
    dedup_key: Optional[str] = None


class EventBus(QObject):
    """Priority-ordered event bus with per-event cooldown throttling and debug inspection."""

    event_published = Signal(object)   # CatEvent
    queue_changed = Signal(list)       # list[str] summary for debug overlay

    def __init__(self, max_queue_size: int = 24, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._lock = threading.RLock()
        self._max_queue_size = max(4, max_queue_size)
        self._queue: list[CatEvent] = []
        self._cooldowns: dict[str, float] = {}
        self._subscribers: dict[str, list[Callable[[CatEvent], None]]] = {}

    def subscribe(self, kind: str, handler: Callable[[CatEvent], None]) -> None:
        with self._lock:
            self._subscribers.setdefault(kind, []).append(handler)

    def publish(
        self,
        kind: str,
        payload: Optional[dict[str, Any]] = None,
        priority: EventPriority = EventPriority.NORMAL,
        cooldown_s: float = 0.0,
        dedup_key: Optional[str] = None,
        now_monotonic: Optional[float] = None,
    ) -> bool:
        """Enqueue an event if not throttled by cooldown. Returns True if accepted."""
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        throttle_key = dedup_key or kind

        with self._lock:
            if cooldown_s > 0.0:
                last = self._cooldowns.get(throttle_key, -1e9)
                if (now - last) < cooldown_s:
                    return False
                self._cooldowns[throttle_key] = now

            if dedup_key:
                for existing in self._queue:
                    if existing.dedup_key == dedup_key and existing.priority >= priority:
                        return False

            ev = CatEvent(
                kind=kind,
                priority=priority,
                payload=dict(payload or {}),
                created_ts=now,
                dedup_key=dedup_key,
            )
            self._queue.append(ev)
            self._queue.sort(key=lambda e: (-int(e.priority), e.created_ts))
            if len(self._queue) > self._max_queue_size:
                self._queue = self._queue[: self._max_queue_size]
            snap = self.snapshot_queue()

        self.event_published.emit(ev)
        self.queue_changed.emit(snap)
        return True

    def pop_next(self) -> Optional[CatEvent]:
        """Pop and dispatch the highest-priority pending event."""
        with self._lock:
            if not self._queue:
                return None
            ev = self._queue.pop(0)
            snap = self.snapshot_queue()
            callbacks = list(self._subscribers.get(ev.kind, [])) + list(self._subscribers.get("*", []))

        self.queue_changed.emit(snap)
        for cb in callbacks:
            cb(ev)
        return ev

    def snapshot_queue(self) -> list[str]:
        """Return compact human-readable queue entries for debug overlay."""
        with self._lock:
            return [f"[{ev.priority.name}] {ev.kind}" for ev in self._queue]

    def clear(self) -> None:
        with self._lock:
            self._queue.clear()
        self.queue_changed.emit([])
