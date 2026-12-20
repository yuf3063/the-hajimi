"""Automated verification tests for Hakimi Desktop Pet (v2)."""

from __future__ import annotations

import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from core.config_store import AppConfig, get_affection_info, get_preset
from core.llm_client import _normalize_completions_url
from core.persona import build_system_prompt, parse_mood_from_reply, strip_incomplete_mood_tag
from core.state_machine import HakimiStateMachine
from core.win_desktop import get_foreground_window_info, get_idle_seconds, get_perchable_windows
from tools import process_sprites
from ui.pet_window import HakimiPetWindow


def test_config_and_dpapi() -> None:
    cfg = AppConfig()
    secret = "sk-test-hakimi-1234567890"
    cfg.api_key = secret
    assert cfg.api_key_enc.startswith(("dpapi:", "b64:")), f"Unexpected enc format: {cfg.api_key_enc}"
    assert cfg.api_key == secret, "DPAPI roundtrip failed!"
    assert get_preset("deepseek").default_model == "deepseek-chat"
    assert get_affection_info(12)[0] == 1
    assert get_affection_info(120)[0] == 3
    assert _normalize_completions_url("https://api.deepseek.com/v1/") == "https://api.deepseek.com/v1/chat/completions"
    print("[PASS] config_store + DPAPI + affection + URL normalization")


def test_persona_and_mood() -> None:
    prompt = build_system_prompt(
        "主人",
        memories=["喜欢喝冰美式"],
        desktop_context="正在写代码",
        affection_label="Lv.2 傲娇小搭子",
    )
    assert "哈基米" in prompt and "喜欢喝冰美式" in prompt and "wink_peace" in prompt
    clean, mood = parse_mood_from_reply("哼，本喵才不是特意等你的呢~ [mood:wink_peace]")
    assert clean == "哼，本喵才不是特意等你的呢~" and mood == "wink_peace"
    assert strip_incomplete_mood_tag("好耶喵~ [mood:wink_") == "好耶喵~"
    print("[PASS] persona prompt + v2 mood tag parsing")


def test_win_desktop() -> None:
    idle = get_idle_seconds()
    assert idle >= 0.0
    fg = get_foreground_window_info(os.getpid())
    ledges = get_perchable_windows(os.getpid(), limit=5)
    print(f"[PASS] win_desktop (idle={idle:.1f}s, fg={fg.process_name if fg else None}, ledges={len(ledges)})")


def test_state_machine() -> None:
    cfg = AppConfig()
    sm = HakimiStateMachine(cfg)
    assert sm.on_poke("tail").hop is True
    assert sm.on_poke("cheek").pose in ("wink_peace", "happy", "proud")
    r_fish = sm.on_feed_fish_caught()
    assert r_fish.pose == "eat_fish" and r_fish.hop is True
    r_dance = sm.on_toggle_dance()
    assert r_dance.pose == "music_vibe" and sm.is_dancing
    sm.on_ai_thinking()
    assert sm.pose == "thinking"
    sm.on_ai_reply("wink_peace")
    assert not sm.is_thinking and sm.pose == "wink_peace"
    print("[PASS] state_machine v2 transitions + body zones + toys")


def test_qt_widget_render() -> None:
    if process_sprites.needs_rebuild():
        process_sprites.main()
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    app = QApplication.instance() or QApplication([])
    cfg = AppConfig()
    sprites_dir = ROOT / "assets" / "sprites"
    pet = HakimiPetWindow(cfg=cfg, sprites_dir=sprites_dir)
    assert len(pet._raw_pixmaps) >= 18, f"Expected >= 18 sprites, got {len(pet._raw_pixmaps)}: {list(pet._raw_pixmaps.keys())}"
    assert "idle_blink" in pet._raw_pixmaps
    assert "eat_fish" in pet._raw_pixmaps
    assert "wink_peace" in pet._raw_pixmaps
    assert "walk_1" in pet._raw_pixmaps and "walk_2" in pet._raw_pixmaps

    # Exercise live sliced rendering + falling fish + hover dock
    pet.feed_fish()
    shot = pet.grab()
    assert not shot.isNull() and shot.width() > 150 and shot.height() > 250
    pet.tray_ctrl.tray.hide()
    pet.hover_dock.close()
    pet.laser_dot.close()
    pet.close()
    print(f"[PASS] Qt live-motion widget rendered ({len(pet._raw_pixmaps)} sprites loaded, {shot.width()}x{shot.height()})")


if __name__ == "__main__":
    test_config_and_dpapi()
    test_persona_and_mood()
    test_win_desktop()
    test_state_machine()
    test_qt_widget_render()
    print("ALL V2 SMOKE TESTS PASSED!")
