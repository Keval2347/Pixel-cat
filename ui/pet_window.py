"""Frameless, transparent, always-on-top floating desktop pet window."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen, QTransform
from PySide6.QtWidgets import QMenu, QPushButton, QWidget

from core.state_machine import CatState, CatStateMachine, Priority
from ui.animation_controller import AnimationController
from ui.effects_controller import EffectsController
from utils.config_manager import ConfigManager


class PetWindow(QWidget):
    """Transparent floating window rendering Pixel Cat without stealing focus."""

    settings_requested = Signal()
    productivity_requested = Signal()
    quick_task_requested = Signal()
    report_card_requested = Signal()
    command_box_requested = Signal()
    debug_overlay_toggled = Signal()
    dnd_toggled = Signal()
    cat_clipboard_action = Signal(str)
    hide_requested = Signal()
    exit_requested = Signal()
    position_changed = Signal(QRect)
    single_clicked = Signal()
    double_clicked = Signal()
    pet_motion_detected = Signal()
    drag_started = Signal()
    drag_moved = Signal()
    drag_ended = Signal()

    def __init__(
        self,
        config: ConfigManager,
        state_machine: CatStateMachine,
        animation_controller: AnimationController,
        effects_controller: Optional[EffectsController] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._sm = state_machine
        self._anim = animation_controller
        self._effects = effects_controller

        self._scale = max(2, int(config.get("window", "scale", 4)))
        self._sprite_size = 32 * self._scale
        # Extra bottom margin for keycap badge when typing
        self._extra_bottom = 18

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(self._sprite_size, self._sprite_size + self._extra_bottom)

        self._dragging = False
        self._drag_moved = False
        self._drag_start_global = QPoint()
        self._drag_offset = QPoint()
        self._double_click_guard = False
        self._scaled_cache: dict[tuple[int, int, int, bool], object] = {}
        self._badge_text: Optional[str] = None
        self._badge_timer = QTimer(self)
        self._badge_timer.setSingleShot(True)
        self._badge_timer.timeout.connect(self._clear_event_badge)

        self.setMouseTracking(True)
        # Small sleek pixel trigger button in corner of cat frame (opens Command Box)
        self._btn_cmd = QPushButton(">_", self)
        self._btn_cmd.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_cmd.setGeometry(4, 4, 22, 16)
        self._btn_cmd.setToolTip("Open Command Box (Ctrl+Shift+Space)")
        self._btn_cmd.setStyleSheet(
            "QPushButton { background: rgba(253, 246, 227, 175); color: #231F20; border: 1px solid rgba(35, 31, 32, 160); "
            "font-family: Consolas; font-size: 7pt; font-weight: bold; padding: 0px; }"
            "QPushButton:hover { background: #F4A261; border: 1px solid #231F20; }"
        )
        self._btn_cmd.clicked.connect(self.command_box_requested.emit)
        self._anim.frame_updated.connect(self.update)
        if self._effects is not None:
            self._effects.visual_updated.connect(self.update)
            self._sm.state_changed.connect(
                lambda new_s, _prev: self._effects.set_tail_active(new_s == "dragging")
            )
        self._restore_position()

    def _restore_position(self) -> None:
        saved_x = self._config.get("window", "x", None)
        saved_y = self._config.get("window", "y", None)

        if isinstance(saved_x, int) and isinstance(saved_y, int):
            target = QPoint(saved_x, saved_y)
            if self._is_point_visible(target):
                self.move_clamped(target)
                return

        # Default: bottom-right corner above taskbar on primary screen
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = avail.right() - self.width() - 36
            y = avail.bottom() - self.height() - 8
            self.move_clamped(QPoint(x, y))

    def clamp_to_available_bounds(self, pos: QPoint) -> QPoint:
        """Clamp window top-left position inside nearest real screen availableGeometry."""
        center = pos + QPoint(self.width() // 2, self.height() // 2)
        screen = QGuiApplication.screenAt(center)
        if screen is None:
            screens = QGuiApplication.screens()
            if screens:
                screen = min(
                    screens,
                    key=lambda s: (
                        max(0, s.availableGeometry().left() - center.x(), center.x() - s.availableGeometry().right()) ** 2
                        + max(0, s.availableGeometry().top() - center.y(), center.y() - s.availableGeometry().bottom()) ** 2
                    ),
                )
            else:
                screen = QGuiApplication.primaryScreen()
        if screen is None:
            return pos
        avail = screen.availableGeometry()
        edge_pad = int(self.width() * 0.35) if self._sm.state == CatState.PEEK else 0
        min_x = avail.left() - edge_pad
        max_x = max(min_x, avail.right() - self.width() + 1 + edge_pad)
        max_y = max(avail.top(), avail.bottom() - self.height() + 1)
        return QPoint(
            max(min_x, min(pos.x(), max_x)),
            max(avail.top(), min(pos.y(), max_y)),
        )

    def current_monitor_name(self) -> str:
        """Return active monitor name for debug overlay."""
        screen = QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()
        return screen.name() if screen is not None else "unknown"

    def ensure_on_valid_screen(self) -> None:
        """Re-clamp position if monitors changed or active monitor disconnected."""
        self.move_clamped(self.pos())
        self.position_changed.emit(self.geometry())

    def move_clamped(self, pos: QPoint) -> QPoint:
        """Move window to `pos` clamped within desktop available bounds."""
        clamped = self.clamp_to_available_bounds(pos)
        self.move(clamped)
        return clamped

    def move_by(self, dx: int, dy: int) -> bool:
        """Move window by `(dx, dy)` within bounds. Returns True if position actually changed."""
        old_pos = self.pos()
        new_pos = self.move_clamped(old_pos + QPoint(dx, dy))
        if new_pos != old_pos:
            self.position_changed.emit(self.geometry())
            return True
        return False

    def move_to(self, x: int, y: int) -> None:
        """Move window to `(x, y)` clamped within desktop available bounds."""
        old_pos = self.pos()
        new_pos = self.move_clamped(QPoint(x, y))
        if new_pos != old_pos:
            self.position_changed.emit(self.geometry())

    @staticmethod
    def _is_point_visible(pt: QPoint) -> bool:
        for screen in QGuiApplication.screens():
            if screen.availableGeometry().adjusted(-40, -40, 40, 40).contains(pt):
                return True
        return False

    def show_event_badge(self, text: str, duration_ms: int = 1800) -> None:
        """Visible fallback badge so events are never silent even if cat cannot animate."""
        if not text:
            return
        self._badge_text = text
        self._badge_timer.start(max(800, duration_ms))
        self.update()

    def _clear_event_badge(self) -> None:
        self._badge_text = None
        self.update()

    def save_position(self) -> None:
        pos = self.pos()
        self._config.set("window", "x", pos.x(), save=False)
        self._config.set("window", "y", pos.y(), save=True)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)

        pm = self._anim.current_pixmap()
        speed_norm, squash_y, skid_factor = self._anim.physics_params
        scale_y = max(0.78, min(1.22, 1.0 + squash_y))
        scale_x = max(0.78, min(1.22, 1.0 - squash_y * 0.7))
        draw_w = max(32, int(round(self._sprite_size * scale_x)))
        draw_h = max(32, int(round(self._sprite_size * scale_y)))

        cache_key = (int(pm.cacheKey()), draw_w, draw_h, self._anim.facing_left)
        scaled = self._scaled_cache.get(cache_key)
        if scaled is None:
            scaled = pm.scaled(
                draw_w,
                draw_h,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
            if self._anim.facing_left:
                scaled = scaled.transformed(QTransform().scale(-1, 1), Qt.TransformationMode.FastTransformation)
            if len(self._scaled_cache) >= 96:
                self._scaled_cache.clear()
            self._scaled_cache[cache_key] = scaled

        draw_x = (self._sprite_size - draw_w) // 2
        draw_y = self._sprite_size - draw_h
        painter.drawPixmap(draw_x, draw_y, scaled)

        # Dust puff at feet when sprinting or skidding
        if self._effects is not None and (skid_factor > 0.2 or speed_norm > 0.75):
            dust_pm = self._effects._effects.get("dust", [None])[0]
            if dust_pm is not None and self._config.get("features", "visual_effects", True):
                d_size = 8 * self._scale
                d_scaled = dust_pm.scaled(d_size, d_size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
                dx_dust = self._sprite_size - d_size - 2 if self._anim.facing_left else 2
                painter.drawPixmap(dx_dust, self._sprite_size - d_size, d_scaled)

        # Eye tracking highlight overlay when idle
        if self._anim.current_state == "idle":
            dx, dy = self._anim.eye_offset
            if dx != 0 or dy != 0:
                s = self._scale
                eye_bases = (11, 19) if not self._anim.facing_left else (19, 11)
                for base_x in eye_bases:
                    draw_x = (30 - base_x) if self._anim.facing_left else base_x
                    painter.fillRect(draw_x * s, 11 * s, s, s, QColor(35, 31, 32, 255))
                    nx = max(draw_x, min(draw_x + 1, draw_x + (1 if dx > 0 else 0)))
                    ny = max(11, min(12, 11 + (1 if dy > 0 else 0)))
                    painter.fillRect(nx * s, ny * s, s, s, QColor(255, 255, 255, 255))

        # Pixel keycap badge during typing
        key_label = self._anim.active_key_label
        if self._anim.current_state == "typing" and key_label:
            self._draw_keycap(painter, key_label)
        elif self._badge_text:
            self._draw_event_badge(painter, self._badge_text)

        # Independent tail overlay during dragging (responds independently to movement)
        if self._effects is not None and self._anim.current_state == "dragging":
            tail_pm = self._effects.current_tail_pixmap()
            if tail_pm is not None:
                t_scaled = tail_pm.scaled(
                    self._sprite_size,
                    self._sprite_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                )
                if self._anim.facing_left:
                    t_scaled = t_scaled.transformed(QTransform().scale(-1, 1), Qt.TransformationMode.FastTransformation)
                painter.drawPixmap(0, 0, t_scaled)

        # Temporary pixel effect (heart, star, ?, !, zzz, spark)
        if self._effects is not None:
            eff_pm = self._effects.current_effect_pixmap()
            if eff_pm is not None:
                eff_size = 10 * self._scale
                eff_scaled = eff_pm.scaled(
                    eff_size,
                    eff_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                )
                ex = self._sprite_size - eff_size - 4 if not self._anim.facing_left else 4
                painter.drawPixmap(ex, 2, eff_scaled)

    def _draw_keycap(self, painter: QPainter, label: str) -> None:
        text = "" if label == "GENERIC" else label
        font = QFont("Consolas", 8, QFont.Weight.Bold)
        painter.setFont(font)

        if text:
            fm = painter.fontMetrics()
            w = max(24, fm.horizontalAdvance(text) + 10)
        else:
            w = 18
        h = 16
        x = (self.width() - w) // 2
        y = self._sprite_size - 2

        painter.fillRect(x, y, w, h, QColor(253, 250, 244, 245))
        painter.setPen(QPen(QColor(35, 31, 32, 255), 2))
        painter.drawRect(x, y, w, h)

        if text:
            painter.setPen(QColor(35, 31, 32, 255))
            painter.drawText(QRect(x, y, w, h), Qt.AlignmentFlag.AlignCenter, text)

    def _draw_event_badge(self, painter: QPainter, text: str) -> None:
        font = QFont("Consolas", 8, QFont.Weight.Bold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        w = min(self.width() - 4, max(36, fm.horizontalAdvance(text) + 10))
        h = 16
        x = (self.width() - w) // 2
        y = self._sprite_size - 2
        painter.fillRect(x, y, w, h, QColor(255, 243, 205, 245))
        painter.setPen(QPen(QColor(35, 31, 32, 255), 2))
        painter.drawRect(x, y, w, h)
        painter.setPen(QColor(35, 31, 32, 255))
        painter.drawText(QRect(x, y, w, h), Qt.AlignmentFlag.AlignCenter, text)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._drag_start_global = event.globalPosition().toPoint()
            self._drag_offset = self._drag_start_global - self.frameGeometry().topLeft()
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._double_click_guard = True
            self.double_clicked.emit()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            global_pos = event.globalPosition().toPoint()
            if not self._drag_moved and (global_pos - self._drag_start_global).manhattanLength() > 4:
                self._drag_moved = True
                self.drag_started.emit()
                self._sm.request_state(CatState.DRAGGING, Priority.DIRECT_INTERACTION, force=True)
            if self._drag_moved:
                self.move_clamped(global_pos - self._drag_offset)
                self.position_changed.emit(self.geometry())
                self.drag_moved.emit()
            event.accept()
        elif not self._dragging:
            # Gentle hover movement over the cat body -> petting detection
            self.pet_motion_detected.emit()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            if self._drag_moved:
                self.drag_ended.emit()
                self._sm.end_state(CatState.DRAGGING)
                self.save_position()
            elif self._double_click_guard:
                self._double_click_guard = False
            else:
                self.single_clicked.emit()
            event.accept()

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        cmd_action = menu.addAction("Command Box...")
        hub_action = menu.addAction("Productivity Hub...")
        task_action = menu.addAction("Add Task...")
        report_action = menu.addAction("Daily Report Card...")
        menu.addSeparator()
        dnd_action = menu.addAction("Do Not Disturb")
        dnd_action.setCheckable(True)
        dnd_action.setChecked(bool(self._config.get("features", "do_not_disturb", False)))
        debug_action = menu.addAction("Debug Overlay")
        debug_action.setCheckable(True)
        debug_action.setChecked(bool(self._config.get("features", "debug_overlay", False)))
        cat_menu = menu.addMenu("Cat Actions")
        act_copy = cat_menu.addAction("Copy Cat (Dizzy)")
        act_cut = cat_menu.addAction("Cut Cat (Surprised)")
        act_paste = cat_menu.addAction("Paste Cat (Playful)")
        menu.addSeparator()
        hide_action = menu.addAction("Hide Cat")
        settings_action = menu.addAction("Settings...")
        menu.addSeparator()
        exit_action = menu.addAction("Exit")

        chosen = menu.exec(global_pos)
        if chosen == cmd_action:
            self.command_box_requested.emit()
        elif chosen == hub_action:
            self.productivity_requested.emit()
        elif chosen == task_action:
            self.quick_task_requested.emit()
        elif chosen == report_action:
            self.report_card_requested.emit()
        elif chosen == dnd_action:
            self.dnd_toggled.emit()
        elif chosen == debug_action:
            self.debug_overlay_toggled.emit()
        elif chosen == act_copy:
            self.cat_clipboard_action.emit("copy")
        elif chosen == act_cut:
            self.cat_clipboard_action.emit("cut")
        elif chosen == act_paste:
            self.cat_clipboard_action.emit("paste")
        elif chosen == hide_action:
            self.hide_requested.emit()
        elif chosen == settings_action:
            self.settings_requested.emit()
        elif chosen == exit_action:
            self.exit_requested.emit()
