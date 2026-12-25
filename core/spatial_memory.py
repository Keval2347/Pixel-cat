"""Local spatial memory for favourite resting/exploring spots and multi-monitor recovery."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import random
from typing import Any, Optional

from PySide6.QtCore import QPoint, QRect, QSize

DEFAULT_SPATIAL: dict[str, Any] = {
    "last_position": None,
    "spots": {},       # cell_key -> {"x": int, "y": int, "visits": int, "kind": str}
    "avoid_spots": [], # [{"x": int, "y": int, "count": int}]
    "recent_cells": [],
}


class SpatialMemory:
    """Remembers last position, learned favourite areas, avoided zones, and multi-monitor bounds."""

    def __init__(
        self,
        storage_path: Path,
        cell_size_px: int = 140,
        favourite_threshold: int = 3,
        avoid_radius_px: int = 90,
    ) -> None:
        self.storage_path = storage_path
        self._cell_size = max(40, cell_size_px)
        self._fav_threshold = max(2, favourite_threshold)
        self._avoid_radius = max(30, avoid_radius_px)
        self._data: dict[str, Any] = copy.deepcopy(DEFAULT_SPATIAL)
        self.load()

    def load(self) -> dict[str, Any]:
        self._data = copy.deepcopy(DEFAULT_SPATIAL)
        if self.storage_path.exists():
            try:
                raw = json.loads(self.storage_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k in DEFAULT_SPATIAL:
                        if k in raw:
                            self._data[k] = raw[k]
            except (OSError, json.JSONDecodeError):
                pass
        else:
            self.save()
        return self._data

    def save(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_path.write_text(json.dumps(self._data, indent=2), encoding="utf-8")

    def _cell_key(self, pt: QPoint) -> str:
        gx = int(math.floor(pt.x() / self._cell_size))
        gy = int(math.floor(pt.y() / self._cell_size))
        return f"{gx}_{gy}"

    def set_last_position(self, pt: QPoint) -> None:
        self._data["last_position"] = {"x": pt.x(), "y": pt.y()}

    def get_last_position(self) -> Optional[QPoint]:
        lp = self._data.get("last_position")
        if isinstance(lp, dict) and "x" in lp and "y" in lp:
            return QPoint(int(lp["x"]), int(lp["y"]))
        return None

    def record_visit(self, pt: QPoint, kind: str = "explore") -> None:
        """Record a visit so frequently visited spots gradually become favourites."""
        self.set_last_position(pt)
        key = self._cell_key(pt)
        spots = self._data.setdefault("spots", {})
        entry = spots.get(key)
        if isinstance(entry, dict):
            entry["visits"] = int(entry.get("visits", 0)) + 1
            entry["x"] = pt.x()
            entry["y"] = pt.y()
            if kind in ("rest", "sit"):
                entry["kind"] = kind
        else:
            spots[key] = {"x": pt.x(), "y": pt.y(), "visits": 1, "kind": kind}

        recent = list(self._data.get("recent_cells", []))
        if key in recent:
            recent.remove(key)
        recent.append(key)
        self._data["recent_cells"] = recent[-6:]

    def record_avoidance(self, pt: QPoint) -> None:
        """Record a spot the user repeatedly moved the cat away from."""
        avoids = self._data.setdefault("avoid_spots", [])
        for item in avoids:
            if math.hypot(item["x"] - pt.x(), item["y"] - pt.y()) <= self._avoid_radius:
                item["count"] = int(item.get("count", 1)) + 1
                return
        avoids.append({"x": pt.x(), "y": pt.y(), "count": 1})
        self._data["avoid_spots"] = avoids[-20:]

    def is_avoided(self, pt: QPoint) -> bool:
        for item in self._data.get("avoid_spots", []):
            if int(item.get("count", 0)) >= 2:
                if math.hypot(item["x"] - pt.x(), item["y"] - pt.y()) <= self._avoid_radius:
                    return True
        return False

    def get_favourites(self, kind: Optional[str] = None) -> list[QPoint]:
        favs: list[QPoint] = []
        for entry in self._data.get("spots", {}).values():
            if int(entry.get("visits", 0)) >= self._fav_threshold:
                if kind is None or entry.get("kind") == kind:
                    pt = QPoint(int(entry["x"]), int(entry["y"]))
                    if not self.is_avoided(pt):
                        favs.append(pt)
        return favs

    @staticmethod
    def ensure_accessible(pt: QPoint, cat_size: QSize, screen_rects: list[QRect]) -> QPoint:
        """Clamp `pt` into the nearest valid monitor rect (supports negative virtual coords)."""
        if not screen_rects:
            return pt
        center = QPoint(pt.x() + cat_size.width() // 2, pt.y() + cat_size.height() // 2)
        for r in screen_rects:
            if r.contains(center):
                max_x = max(r.left(), r.right() - cat_size.width() + 1)
                max_y = max(r.top(), r.bottom() - cat_size.height() + 1)
                return QPoint(max(r.left(), min(pt.x(), max_x)), max(r.top(), min(pt.y(), max_y)))

        nearest = min(
            screen_rects,
            key=lambda r: (
                max(0, r.left() - center.x(), center.x() - r.right()) ** 2
                + max(0, r.top() - center.y(), center.y() - r.bottom()) ** 2
            ),
        )
        max_x = max(nearest.left(), nearest.right() - cat_size.width() + 1)
        max_y = max(nearest.top(), nearest.bottom() - cat_size.height() + 1)
        return QPoint(max(nearest.left(), min(pt.x(), max_x)), max(nearest.top(), min(pt.y(), max_y)))

    def pick_favourite_spot(
        self,
        screen_rects: list[QRect],
        cat_size: QSize,
        kind: Optional[str] = None,
        rng: Optional[random.Random] = None,
    ) -> Optional[QPoint]:
        """Return a valid favourite spot inside connected screens, avoiding recent cells."""
        favs = self.get_favourites(kind=kind) or self.get_favourites(kind=None)
        if not favs or not screen_rects:
            return None
        recent = set(self._data.get("recent_cells", [])[-2:])
        valid: list[QPoint] = []
        for pt in favs:
            if self._cell_key(pt) in recent:
                continue
            center = QPoint(pt.x() + cat_size.width() // 2, pt.y() + cat_size.height() // 2)
            if any(r.contains(center) for r in screen_rects):
                valid.append(self.ensure_accessible(pt, cat_size, screen_rects))
        if not valid:
            return None
        chooser = rng or random
        return chooser.choice(valid)

    def reset(self) -> None:
        self._data = copy.deepcopy(DEFAULT_SPATIAL)
        self.save()
