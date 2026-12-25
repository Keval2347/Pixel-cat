"""Privacy-preserving clipboard MIME detection and cat reaction mapping."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from core.event_bus import CatEvent, EventBus, EventPriority
from core.state_machine import CatState


class ClipboardReactionHelper:
    """Inspects clipboard MIME kind only (never text) and maps reactions."""

    @staticmethod
    def detect_mime_kind() -> str:
        """Inspect only clipboard MIME type (`image`, `files`, or `text`)."""
        try:
            cb = QApplication.clipboard()
            if cb is None:
                return "text"
            mime = cb.mimeData()
            if mime is None:
                return "text"
            if mime.hasImage():
                return "image"
            if mime.hasUrls():
                return "files"
        except Exception:
            pass
        return "text"

    @classmethod
    def publish_shortcut(cls, bus: EventBus, action: str, cooldown_s: float) -> None:
        item_kind = cls.detect_mime_kind()
        bus.publish(
            "clipboard_action",
            {"action": action, "item_kind": item_kind},
            priority=EventPriority.NORMAL,
            cooldown_s=cooldown_s,
        )

    @staticmethod
    def map_event(ev: CatEvent) -> tuple[CatState, str, str, int, str]:
        """Map `clipboard_action` / `cat_clipboard` to `(state, effect, badge, dur_ms, msg)`."""
        act = ev.payload.get("action", "copy")
        if ev.kind == "cat_clipboard":
            if act == "cut":
                return CatState.SURPRISED, "exclamation", "Cut me?!", 1400, "Hey! Don't cut me!"
            if act == "paste":
                return CatState.PLAYFUL, "star", "Pasted!", 1400, "Hehe, pasted right back!"
            return CatState.DIZZY, "question", "Cloned!", 1400, "Cloned a Pixel Cat?!"

        item_kind = ev.payload.get("item_kind", "text")
        if act == "cut":
            return CatState.SNIP, "spark", f"Cut ({item_kind})", 1100, f"Snipped {item_kind} cleanly!"
        if act == "paste":
            return CatState.DROP, "spark", f"Paste ({item_kind})", 1100, f"Dropped {item_kind} from clipboard!"
        if item_kind == "image":
            return CatState.EXCITED, "star", "Copy img!", 1200, "Copied an image! Ooh~"
        if item_kind == "files":
            return CatState.PLAYFUL, "star", "Copy file", 1100, "Copied file(s)!"
        return CatState.CURIOUS, "question", "Copied", 1100, "Copied to clipboard!"
