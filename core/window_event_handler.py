"""Dispatches OS/window/UI/clipboard EventBus events into cat states, badges, and messages."""

from __future__ import annotations

import logging
import random
from typing import Callable, Optional

from PySide6.QtCore import QObject, QPoint, Signal

from core.caret_tracker import CaretTracker
from core.clipboard_monitor import ClipboardReactionHelper
from core.event_bus import CatEvent, EventBus, EventPriority
from core.state_machine import CatState, CatStateMachine, Priority
from utils.behavior_config import BehaviorConfig

logger = logging.getLogger("pixel_cat.window_events")


class WindowEventHandler(QObject):
    """Coordinates EventBus window/tab/UI reactions, shortcuts, and fallback feedback."""

    event_feedback = Signal(str, str, bool)             # (badge_text, effect_hint, cat_reacted)
    event_message_requested = Signal(str, str, str, int)  # (event_kind, text, effect_hint, duration_ms)

    def __init__(
        self,
        bus: EventBus,
        state_machine: CatStateMachine,
        caret: CaretTracker,
        behavior_config: BehaviorConfig,
        wake_fn: Callable[[], None],
        enter_sleep_fn: Callable[[float], None],
        is_sleeping_fn: Callable[[], bool],
        is_focusing_fn: Callable[[], bool],
        start_sprint_fn: Callable[..., None],
        reclamp_fn: Callable[[], None],
        emit_debug_fn: Callable[[], None],
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._bus = bus
        self._sm = state_machine
        self._caret = caret
        self._bcfg = behavior_config
        self._wake = wake_fn
        self._enter_sleep = enter_sleep_fn
        self._is_sleeping = is_sleeping_fn
        self._is_focusing = is_focusing_fn
        self._start_sprint = start_sprint_fn
        self._reclamp = reclamp_fn
        self._emit_debug = emit_debug_fn
        self._last_fg_title = ""

    def update_config(self, bcfg: BehaviorConfig) -> None:
        self._bcfg = bcfg

    def on_shortcut_detected(self, action: str) -> None:
        if self._is_sleeping():
            self._wake()
        if action in ("copy", "cut", "paste"):
            ClipboardReactionHelper.publish_shortcut(
                self._bus, action, self._bcfg.event_clipboard_cooldown_s
            )
        elif action in ("tab_closed", "tab_opened", "window_opened", "window_closed"):
            cooldown = (
                self._bcfg.event_tab_closed_cooldown_s
                if action.startswith("tab_")
                else self._bcfg.event_window_cooldown_s
            )
            self._bus.publish(
                action,
                {"source": "shortcut"},
                priority=EventPriority.NORMAL,
                cooldown_s=cooldown,
            )

    def process_queue(self) -> None:
        title = self._caret.get_foreground_title()
        if self._last_fg_title and title and title != self._last_fg_title:
            if "notification" in title.lower():
                self._bus.publish(
                    "notification",
                    {},
                    priority=EventPriority.NORMAL,
                    cooldown_s=self._bcfg.event_notification_cooldown_s,
                )
        self._last_fg_title = title
        self._bus.pop_next()

    def handle_bus_event(self, ev: CatEvent) -> None:
        if ev.kind == "WORKSTATION_LOCKED":
            self._enter_sleep(0.0)
            self._emit_debug()
            return
        if ev.kind == "WORKSTATION_UNLOCKED":
            self._wake()
            self._emit_debug()
            return
        if ev.kind == "MONITOR_CONFIGURATION_CHANGED":
            self._reclamp()
            self._emit_debug()
            return
        if ev.kind in (
            "FULLSCREEN_ENTERED",
            "FULLSCREEN_EXITED",
            "USER_AWAY",
            "USER_RETURNED",
            "ENERGY_LEVEL_CHANGED",
            "AUTONOMOUS_BEHAVIOUR_STARTED",
            "AUTONOMOUS_BEHAVIOUR_COMPLETED",
            "FAVOURITE_LOCATION_SELECTED",
        ):
            if ev.kind == "USER_RETURNED" and self._is_sleeping():
                self._wake()
            self._emit_debug()
            return

        badge_text = ""
        event_msg = ""
        effect_hint = "spark"
        target_state: Optional[CatState] = None
        dur_ms = 1200

        if ev.kind == "notification":
            target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "exclamation", "Notif!", 1600
            event_msg = "Hey, a new notification popped up!"
        elif ev.kind == "button_clicked":
            target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "spark", "Button!", 1100
            event_msg = random.choice((
                "Clicked a button! What happens next?",
                "Boop! Button pressed.",
                "Ooh, pressing buttons!",
            ))
        elif ev.kind == "link_clicked":
            target_state, effect_hint, badge_text, dur_ms = CatState.EXCITED, "star", "Link!", 1200
            event_msg = random.choice((
                "Ooh, following a link!",
                "Off to check out that link~",
            ))
        elif ev.kind == "tab_clicked":
            target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "spark", "Tab!", 1000
            event_msg = random.choice((
                "Switching tabs!",
                "Checking another tab~",
            ))
        elif ev.kind == "tab_opened":
            target_state, effect_hint, badge_text, dur_ms = CatState.EXCITED, "star", "New Tab", 1300
            event_msg = random.choice((
                "New tab opened! What are we exploring?",
                "Fresh tab! Ready when you are.",
            ))
        elif ev.kind == "tab_closed":
            target_state = random.choice((CatState.SURPRISED, CatState.GREETING))
            effect_hint, badge_text, dur_ms = "spark", "Tab closed", 1300
            event_msg = random.choice((
                "Tab closed! Bye-bye tab~",
                "Keeping things tidy! Tab closed.",
            ))
        elif ev.kind == "window_opened":
            target_state, effect_hint, badge_text, dur_ms = CatState.EXCITED, "star", "New Window", 1300
            event_msg = random.choice((
                "Ooh, opened a new window!",
                "New app/window opened! Let's check it out.",
            ))
        elif ev.kind == "window_closed":
            target_state, effect_hint, badge_text, dur_ms = CatState.GREETING, "spark", "Win Closed", 1300
            event_msg = random.choice((
                "Window closed! Bye-bye~",
                "Closed that window! One step cleaner.",
            ))
        elif ev.kind == "window_minimized":
            target_state, effect_hint, badge_text, dur_ms = CatState.SLEEPY, "spark", "Minimized", 1200
            event_msg = random.choice((
                "Minimized! Tucked that window away.",
                "Shrunk it down to rest!",
            ))
        elif ev.kind == "window_maximized":
            target_state, effect_hint, badge_text, dur_ms = CatState.HAPPY, "star", "Maximized", 1300
            event_msg = random.choice((
                "Maximized! Full screen focus!",
                "Whoa, big screen mode!",
            ))
        elif ev.kind == "window_restored":
            target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "spark", "Restored", 1000
            event_msg = "Window restored back to size!"
        elif ev.kind in ("clipboard_action", "cat_clipboard"):
            target_state, effect_hint, badge_text, dur_ms, event_msg = ClipboardReactionHelper.map_event(ev)
        elif ev.kind == "click":
            if ev.payload.get("source") == "debug":
                if (
                    self._sm.state not in (CatState.ALERT, CatState.TYPING, CatState.DRAGGING, CatState.SLEEPING)
                    and not self._is_focusing()
                ):
                    pt = ev.payload.get("pos")
                    if isinstance(pt, QPoint) and random.random() < self._bcfg.event_pounce_probability:
                        self._start_sprint(pt, speed=self._bcfg.pounce_speed_px, end_state=CatState.POUNCE)
                        self.event_feedback.emit("Pounce!", "star", True)
                        self.event_message_requested.emit("click", "Pounced on that button!", "star", 3000)
                        return
                target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "spark", "Button!", 900
                event_msg = "Clicked a button! (Test trigger)"
            else:
                return
        else:
            return

        can_react = (
            self._sm.state not in (CatState.ALERT, CatState.TYPING, CatState.DRAGGING, CatState.WAKING)
            and self._sm.request_state(target_state, Priority.EVENT_REACTION, duration_ms=dur_ms)
        )
        logger.debug("Event %s -> state=%s reacted=%s badge=%s", ev.kind, target_state.value, can_react, badge_text)
        self.event_feedback.emit(badge_text, effect_hint, can_react)
        if event_msg:
            self.event_message_requested.emit(ev.kind, event_msg, effect_hint, 3200)
        self._emit_debug()
