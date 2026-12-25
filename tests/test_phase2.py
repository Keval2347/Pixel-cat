"""Phase 2 tests: personality, mood, energy, memory, dialogue, interactions, effects, settings."""

from pathlib import Path
from PySide6.QtWidgets import QApplication

from core.behaviour_memory import BehaviourMemory
from core.dialogue_manager import DialogueManager
from core.energy_manager import EnergyManager
from core.interaction_manager import InteractionManager
from core.mood_engine import Mood, MoodEngine
from core.personality_manager import PersonalityManager, PersonalityType
from core.state_machine import CatState, CatStateMachine
from ui.effects_controller import EffectsController
from ui.settings_window import SettingsWindow
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_personalities_selectable_and_affect_behaviour(tmp_path: Path) -> None:
    cfg = ConfigManager(tmp_path / "settings.json")
    pm = PersonalityManager(cfg)
    assert pm.current == PersonalityType.FRIENDLY

    for ptype in PersonalityType:
        pm.set_personality(ptype)
        assert pm.current == ptype
        assert pm.profile.key == ptype

    pm.set_personality("lazy")
    lazy_follow = pm.profile.cursor_follow_chance
    pm.set_personality("playful")
    playful_follow = pm.profile.cursor_follow_chance
    assert playful_follow > lazy_follow


def test_mood_transitions_cooldown_and_recovery() -> None:
    me = MoodEngine(initial_mood="happy", cooldown_seconds=5.0)
    assert me.transition(Mood.CURIOUS, intensity=0.8, now_monotonic=100.0) is True
    assert me.mood == Mood.CURIOUS

    # Within cooldown -> blocked unless forced
    assert me.transition(Mood.ANNOYED, intensity=0.7, now_monotonic=101.0) is False
    assert me.mood == Mood.CURIOUS

    # After cooldown -> allowed
    assert me.transition(Mood.ANNOYED, intensity=0.4, now_monotonic=106.0) is True
    assert me.mood == Mood.ANNOYED

    # Gradual recovery drifts back to baseline
    me.recover_towards(Mood.HAPPY, step=0.2)
    assert me.mood == Mood.HAPPY


def test_energy_bounds_and_updates() -> None:
    em = EnergyManager(initial_energy=20.0)
    for _ in range(20):
        em.on_playful_action()
    assert em.energy >= EnergyManager.MIN_ENERGY

    for _ in range(60):
        em.on_sleep_tick()
    assert em.energy <= EnergyManager.MAX_ENERGY


def test_behaviour_memory_persists_and_resets(tmp_path: Path) -> None:
    mem_path = tmp_path / "memory.json"
    mem = BehaviourMemory(mem_path)
    mem.mood = "playful"
    mem.energy = 62.5
    mem.record_interaction("pets")
    mem.record_dialogue("Hello!")
    mem.save()

    reloaded = BehaviourMemory(mem_path)
    assert reloaded.mood == "playful"
    assert reloaded.energy == 62.5
    assert "Hello!" in reloaded.recent_dialogues

    reloaded.reset_history("happy")
    assert reloaded.mood == "happy"
    assert reloaded.energy == 80.0
    assert reloaded.recent_dialogues == []


def test_dialogue_cooldown_and_deduplication(tmp_path: Path) -> None:
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_enabled", False)
    cfg.set("dialogue", "unsolicited_frequency_minutes", 10)
    pm = PersonalityManager(cfg)
    mem = BehaviourMemory(tmp_path / "memory.json")
    dialogues_path = Path(__file__).resolve().parent.parent / "config" / "dialogues.json"

    dm = DialogueManager(dialogues_path, cfg, pm, mem, can_interrupt_fn=lambda: True)
    first = dm.trigger_unsolicited("idle", now_monotonic=1000.0)
    assert first is not None
    # Within 10-minute cooldown -> None
    assert dm.trigger_unsolicited("idle", now_monotonic=1100.0) is None
    # After cooldown -> new non-repeated line
    second = dm.trigger_unsolicited("idle", now_monotonic=1700.0)
    assert second is not None
    assert second != first


def test_interactions_petting_clicking_dragging(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_enabled", False)
    pm = PersonalityManager(cfg)
    me = MoodEngine()
    em = EnergyManager()
    mem = BehaviourMemory(tmp_path / "memory.json")
    sm = CatStateMachine()
    dialogues_path = Path(__file__).resolve().parent.parent / "config" / "dialogues.json"
    dm = DialogueManager(dialogues_path, cfg, pm, mem, can_interrupt_fn=lambda: True)

    im = InteractionManager(cfg, sm, me, pm, em, mem, dm)
    effects_seen: list[str] = []
    im.effect_requested.connect(lambda eff, _dur: effects_seen.append(eff))

    # Petting requires >= 6 gentle hover motions
    for i in range(6):
        im.on_pet_motion(now_monotonic=10.0 + i * 0.1)
    assert sm.state == CatState.AFFECTIONATE
    assert "heart" in effects_seen

    im.on_pet_stopped()
    assert sm.state == CatState.IDLE

    # Double click
    im.on_double_click(now_monotonic=20.0)
    assert sm.state == CatState.EXCITED

    # Repeated clicks (>= 4 in 3s)
    for i in range(4):
        im.on_single_click(now_monotonic=30.0 + i * 0.2)
    assert sm.state in (CatState.PLAYFUL, CatState.ANNOYED)

    # Dragging lifecycle
    im.on_drag_start(now_monotonic=40.0)
    assert sm.state == CatState.DRAGGING
    im.on_drag_end(now_monotonic=41.0)
    assert sm.state == CatState.SETTLING


def test_effects_controller_and_independent_tail(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    ec = EffectsController(assets_dir, cfg)

    for style in ("relaxed", "happy", "excited", "annoyed", "sleepy", "curious"):
        ec.set_tail_style(style)
        assert ec.tail_style == style
        pm = ec.current_tail_pixmap()
        assert pm is not None and not pm.isNull()

    ec.show_effect("heart", 1000)
    eff = ec.current_effect_pixmap()
    assert eff is not None and not eff.isNull()
    ec.stop()


def test_settings_window_saves_phase2_options(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    dlg = SettingsWindow(cfg)
    idx = dlg._combo_personality.findData("sarcastic")
    dlg._combo_personality.setCurrentIndex(idx)
    dlg._chk_petting.setChecked(False)
    dlg._spin_dialogue_freq.setValue(25)
    dlg._on_save()

    reloaded = ConfigManager(tmp_path / "settings.json")
    assert reloaded.get("personality", "active") == "sarcastic"
    assert reloaded.get("features", "petting_reactions") is False
    assert reloaded.get("dialogue", "unsolicited_frequency_minutes") == 25
    dlg.close()
