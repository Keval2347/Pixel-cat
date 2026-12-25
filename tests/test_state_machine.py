"""Tests for CatStateMachine priority arbitration."""

from core.state_machine import CatState, CatStateMachine, Priority


def test_priority_arbitration() -> None:
    sm = CatStateMachine()
    assert sm.state == CatState.IDLE

    assert sm.request_state(CatState.TYPING, Priority.TYPING) is True
    assert sm.state == CatState.TYPING

    # Lower priority cannot interrupt TYPING
    assert sm.request_state(CatState.BLINKING, Priority.BLINK) is False
    assert sm.request_state(CatState.CONFUSED, Priority.CURSOR_REACTION) is False
    assert sm.state == CatState.TYPING

    # Higher priority (DRAGGING) overrides TYPING
    assert sm.request_state(CatState.DRAGGING, Priority.DIRECT_INTERACTION) is True
    assert sm.state == CatState.DRAGGING

    sm.end_state(CatState.DRAGGING)
    assert sm.state == CatState.IDLE


def test_sleep_blocks_cursor_but_allows_waking() -> None:
    sm = CatStateMachine()
    assert sm.request_state(CatState.SLEEPING, Priority.SLEEP, force=True) is True
    assert sm.request_state(CatState.HAPPY, Priority.CURSOR_REACTION) is False
    assert sm.state == CatState.SLEEPING

    assert sm.request_state(CatState.WAKING, Priority.WAKING, force=True) is True
    assert sm.state == CatState.WAKING
