"""Transparent always-on-top Windows desktop pet with Live2D-style layered sway,
natural eye blinking, 2-frame walking, anti-twitch spine alignment, and playful toys."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import random
import time

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QApplication, QWidget

from core.config_store import AppConfig, load_chat_history, save_chat_history, save_config
from core.llm_client import LLMStreamWorker
from core.persona import pick_local_line
from core.state_machine import HakimiStateMachine, Reaction
from core.win_desktop import (
    detect_music_playing,
    get_foreground_window_info,
    get_idle_seconds,
    get_perchable_windows,
    get_window_ledge,
    set_window_click_through,
)
from ui.chat_bubble import (
    CatEarBubbleWindow,
    ChatDrawerWindow,
    HoverActionDock,
    QuickInputBar,
    StarLaserDot,
)
from ui.settings_dialog import SettingsDialog
from ui.tray_menu import HakimiTrayController


@dataclass
class _Particle:
    x: float
    y: float
    vx: float
    vy: float
    size: float
    life: float
    max_life: float
    kind: str  # "star", "heart", "zzz", "note"
    color: QColor


@dataclass
class _FallingFish:
    x: float
    y: float
    vy: float
    rot: float
    target_y: float


class HakimiPetWindow(QWidget):
    """Main translucent frameless desktop pet orchestrating live motion, toys, desktop awareness, and chat."""

    hotkey_rebind_requested = Signal(str, str)

    def __init__(self, cfg: AppConfig, sprites_dir: Path) -> None:
        super().__init__()
        self.cfg = cfg
        self.sprites_dir = sprites_dir
        self._own_pid = os.getpid()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)

        # Load sprites & spine-aligned manifest
        self._manifest: dict[str, dict] = {}
        self._raw_pixmaps: dict[str, QPixmap] = {}
        self._scaled_cache: dict[tuple[str, int, bool], QPixmap] = {}
        self._load_sprites()

        # Core state machine & chat history
        self.state = HakimiStateMachine(cfg)
        self.chat_history: list[dict[str, str]] = load_chat_history()
        self._llm_worker: LLMStreamWorker | None = None
        self._user_hidden = False

        # Visual transition & anti-twitch live motion state
        self._curr_pose = "idle"
        self._prev_pose: str | None = None
        self._fade_progress = 1.0
        self._facing_left = False  # Only used for walk_1 / walk_2 / walk_side
        self._anim_t = 0.0
        self._tilt_deg = 0.0
        self._head_follow_x = 0.0  # Smooth Live2D-style upper-body cursor lean
        self._squash_t = 1.0
        self._hop_offset_y = 0.0
        self._hop_vy = 0.0
        self._is_speaking_pulse = 0.0
        self._particles: list[_Particle] = []
        self._particle_spawn_acc = 0.0
        self._falling_fish: _FallingFish | None = None

        # Natural eye-blinking state (idle <-> idle_blink)
        now = time.monotonic()
        self._is_blinking = False
        self._blink_until = 0.0
        self._next_blink_ts = now + random.uniform(2.8, 5.2)
        self._pending_double_blink = False

        # Anti-twitch cursor hysteresis
        self._cursor_curious_done = False
        self._cursor_curious_cooldown_until = 0.0

        # Physics / dragging / flick toss / perching / walking / chasing
        self._press_global: QPoint | None = None
        self._press_local: QPoint | None = None
        self._drag_offset: QPoint | None = None
        self._is_dragging = False
        self._last_drag_pos: QPoint | None = None
        self._drag_vx_smooth = 0.0
        self._drag_vy_smooth = 0.0
        self._last_move_x: float | None = None

        self._fall_vx = 0.0
        self._fall_vy = 0.0
        self._is_falling = False
        self._perch_rel_x = 0.5

        self._roam_target_x: int | None = None
        self._walk_phase = 0.0
        self._next_roam_ts = now + random.uniform(24.0, 46.0)

        # Cat chase starlight laser mini-game
        self._chase_end_ts = 0.0
        self._chase_pause_until = 0.0
        self._chase_catches = 0

        # Click vs double-click debounce
        self._ignore_next_release = False
        self._pending_poke_zone = "body"
        self._poke_click_timer = QTimer(self)
        self._poke_click_timer.setSingleShot(True)
        self._poke_click_timer.timeout.connect(self._fire_single_poke)

        # Active reminders
        self._reminder_timers: list[QTimer] = []

        # Auxiliary UI windows
        avatar_path = self.sprites_dir / "avatar.png"
        self.bubble = CatEarBubbleWindow()
        self.bubble.clicked.connect(self.summon_quick_chat)

        self.quick_bar = QuickInputBar()
        self.quick_bar.send_requested.connect(self.send_user_message)
        self.quick_bar.toggle_drawer_requested.connect(self.toggle_chat_drawer)
        self.quick_bar.open_settings_requested.connect(self.open_settings)
        self.quick_bar.disable_click_through_requested.connect(lambda: self.set_click_through(False))
        self.quick_bar.set_click_through_active(self.cfg.click_through)

        self.drawer = ChatDrawerWindow(avatar_path=avatar_path)
        self.drawer.set_history(self.chat_history)
        self.drawer.send_requested.connect(self.send_user_message)
        self.drawer.clear_history_requested.connect(self.clear_chat_history)
        self.drawer.open_settings_requested.connect(self.open_settings)

        self.hover_dock = HoverActionDock()
        self.hover_dock.chat_clicked.connect(self.summon_quick_chat)
        self.hover_dock.feed_clicked.connect(self.feed_fish)
        self.hover_dock.chase_clicked.connect(self.start_chase_game)
        self.hover_dock.dance_clicked.connect(self.toggle_dance_mode)
        self.hover_dock.compliment_clicked.connect(self.compliment_hakimi)
        self.hover_dock.set_affection_tooltip(self.state.get_affection_badge())

        self.laser_dot = StarLaserDot()

        self.tray_ctrl = HakimiTrayController(
            cfg=self.cfg,
            avatar_path=avatar_path,
            on_summon_chat=self.summon_quick_chat,
            on_toggle_drawer=self.toggle_chat_drawer,
            on_feed_fish=self.feed_fish,
            on_start_chase=self.start_chase_game,
            on_toggle_dance=self.toggle_dance_mode,
            on_compliment=self.compliment_hakimi,
            on_set_reminder=self.schedule_reminder,
            on_toggle_visible=self.toggle_user_visibility,
            on_toggle_quiet=self.set_quiet_mode,
            on_toggle_click_through=self.set_click_through,
            on_toggle_lock=self.set_lock_position,
            on_peek_edge=self.enter_peek_mode,
            on_return_taskbar=self.return_to_taskbar,
            on_open_settings=self.open_settings,
            on_quit=self.quit_app,
            parent=self,
        )

        # Size window with generous headroom for stretch_yawn, jumping, and sparkles
        self._canvas_pad_x = 42
        self._canvas_pad_top = 56
        self._canvas_pad_bottom = 14
        self._update_window_size()
        self._place_initial_position()

        # Timers: 60fps animation/physics, 1.5s desktop awareness
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._tick_animation)
        self._anim_timer.start(16)

        self._desktop_timer = QTimer(self)
        self._desktop_timer.timeout.connect(self._tick_desktop_awareness)
        self._desktop_timer.start(1500)

        QTimer.singleShot(120, self._post_show_init)

    # --- Sprite loading & spine-axis helpers ---

    def _load_sprites(self) -> None:
        manifest_path = self.sprites_dir / "manifest.json"
        if manifest_path.exists():
            try:
                self._manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                self._manifest = {}
        for p in self.sprites_dir.glob("*.png"):
            if p.name.startswith("_") or p.name == "avatar.png":
                continue
            pm = QPixmap(str(p))
            if not pm.isNull():
                self._raw_pixmaps[p.stem] = pm

    def _resolve_pose_name(self, pose: str) -> str:
        if pose in self._raw_pixmaps:
            return pose
        fallbacks = {
            "shy_sad": "sulking",
            "thinking": "curious",
            "wink_peace": "happy",
            "eat_fish": "happy",
            "music_vibe": "happy",
            "stretch_yawn": "idle",
            "walk_1": "walk_side",
            "walk_2": "walk_side",
        }
        fb = fallbacks.get(pose, "idle")
        if fb in self._raw_pixmaps:
            return fb
        return next(iter(self._raw_pixmaps), "idle")

    def _get_axis_x_ratio(self, pose_name: str, flip_x: bool) -> float:
        meta = self._manifest.get(pose_name)
        ratio = float(meta.get("axis_x_ratio", 0.5)) if isinstance(meta, dict) else 0.5
        return (1.0 - ratio) if flip_x else ratio

    def _get_scaled_pixmap(self, pose: str, flip_x: bool = False) -> QPixmap:
        name = self._resolve_pose_name(pose)
        raw = self._raw_pixmaps.get(name)
        if raw is None or raw.isNull():
            return QPixmap()

        base_h = self.cfg.pet_height
        meta = self._manifest.get(name)
        if name == "sleepy":
            target_h = int(base_h * 0.78)
        elif name == "peek":
            target_h = int(base_h * 0.74)
        elif isinstance(meta, dict) and "height_scale" in meta:
            target_h = int(base_h * float(meta["height_scale"]))
        else:
            target_h = base_h

        dpr = max(1.0, float(self.devicePixelRatioF()))
        phys_h = max(16, int(round(target_h * dpr)))
        key = (name, phys_h, flip_x)
        cached = self._scaled_cache.get(key)
        if cached is not None:
            return cached

        scaled = raw.scaledToHeight(phys_h, Qt.TransformationMode.SmoothTransformation)
        if flip_x:
            scaled = scaled.transformed(QTransform().scale(-1, 1), Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(dpr)
        self._scaled_cache[key] = scaled
        return scaled

    def _update_window_size(self) -> None:
        self._scaled_cache.clear()
        base_h = self.cfg.pet_height
        max_w = int(base_h * 0.98) + self._canvas_pad_x * 2
        max_h = int(base_h * 1.10) + self._canvas_pad_top + self._canvas_pad_bottom
        self.setFixedSize(max_w, max_h)

    def _place_initial_position(self) -> None:
        screen = QApplication.primaryScreen()
        geo = screen.availableGeometry()
        if self.cfg.last_x is not None and self.cfg.last_y is not None:
            x = max(geo.left(), min(geo.right() - self.width(), self.cfg.last_x))
            y = max(geo.top(), min(geo.bottom() - self.height(), self.cfg.last_y))
            self.move(x, y)
        else:
            x = geo.right() - self.width() - 36
            y = geo.bottom() - self.height() + self._canvas_pad_bottom
            self.move(x, y)

    def _post_show_init(self) -> None:
        if self.cfg.click_through:
            set_window_click_through(int(self.winId()), True)
        if not self.cfg.quiet_mode:
            text, mood = pick_local_line("startup", self.cfg.master_title)
            self._apply_reaction(Reaction(pose=mood, bubble_text=text, hold_seconds=5.5, hop=True))

    # --- Pose switching & effects ---

    def _switch_pose(self, pose: str, flip_x: bool = False, instant: bool = False) -> None:
        resolved = self._resolve_pose_name(pose)
        # Never mirror front-facing asymmetric poses (preserves pink/gold heterochromia & star hairpin!)
        if resolved not in ("walk_1", "walk_2", "walk_side", "peek"):
            flip_x = False
        if resolved != self._curr_pose or flip_x != self._facing_left:
            if instant:
                self._prev_pose = None
                self._curr_pose = resolved
                self._facing_left = flip_x
                self._fade_progress = 1.0
            else:
                self._prev_pose = self._curr_pose
                self._curr_pose = resolved
                self._facing_left = flip_x
                self._fade_progress = 0.0

    def _trigger_hop(self, vy: float = -7.8) -> None:
        self._hop_vy = vy
        self._squash_t = 0.25

    def _spawn_burst(self, kind: str = "star", count: int = 8) -> None:
        cx = self.width() * 0.5
        cy = self.height() - self._canvas_pad_bottom - self.cfg.pet_height * 0.65
        palette = (
            [QColor("#9D8CFF"), QColor("#7CE4FF"), QColor("#F59AD8"), QColor("#FFE38F")]
            if kind == "star"
            else [QColor("#FF8EC6"), QColor("#C69BFF"), QColor("#FFAAD4")]
        )
        for _ in range(count):
            ang = random.uniform(-math.pi * 0.92, -math.pi * 0.08)
            spd = random.uniform(28.0, 72.0)
            self._particles.append(
                _Particle(
                    cx + random.uniform(-26, 26),
                    cy + random.uniform(-16, 16),
                    math.cos(ang) * spd,
                    math.sin(ang) * spd,
                    random.uniform(6.5, 11.0),
                    0.0,
                    random.uniform(0.85, 1.35),
                    kind,
                    random.choice(palette),
                )
            )

    def _bubble_anchor(self) -> QPoint:
        g = self.frameGeometry()
        sprite_top = g.bottom() - self._canvas_pad_bottom - self.cfg.pet_height
        return QPoint(g.center().x(), sprite_top + 12)

    def _quickbar_anchor(self) -> QPoint:
        g = self.frameGeometry()
        return QPoint(g.center().x(), g.bottom() - self._canvas_pad_bottom)

    def _dock_anchor(self) -> QPoint:
        g = self.frameGeometry()
        return QPoint(g.center().x(), g.bottom() - 4)

    def _apply_reaction(self, reaction: Reaction | None) -> None:
        if reaction is None:
            return
        if reaction.pose:
            self._switch_pose(reaction.pose)
        if reaction.hop:
            self._trigger_hop(-8.2)
        if reaction.sparkle_mode == "heart":
            self._spawn_burst("heart", 5)
        elif reaction.sparkle_mode == "star":
            self._spawn_burst("star", 6)
        self.hover_dock.set_affection_tooltip(self.state.get_affection_badge())
        if reaction.bubble_text and not self._user_hidden and not self.state.hidden_for_fullscreen:
            dur = int(max(3.2, reaction.hold_seconds) * 1000)
            self.bubble.show_message(reaction.bubble_text, self._bubble_anchor(), duration_ms=dur)

    # --- Playful new interactive toys ---

    def feed_fish(self) -> None:
        if self._user_hidden:
            self.toggle_user_visibility()
        if self.state.is_peeking:
            self.return_to_taskbar(silent=True)
        self._roam_target_x = None
        cx = self.width() * 0.5
        hand_y = self.height() - self._canvas_pad_bottom - self.cfg.pet_height * 0.62
        self._falling_fish = _FallingFish(
            x=cx + random.uniform(-12, 12),
            y=16.0,
            vy=3.2,
            rot=random.uniform(-25, 25),
            target_y=hand_y,
        )
        self._switch_pose("curious")

    def compliment_hakimi(self) -> None:
        if self.state.is_peeking:
            self.return_to_taskbar(silent=True)
        self._apply_reaction(self.state.on_compliment())
        self.tray_ctrl.refresh_tray_menu()

    def toggle_dance_mode(self) -> None:
        if self.state.is_peeking:
            self.return_to_taskbar(silent=True)
        self._roam_target_x = None
        self._apply_reaction(self.state.on_toggle_dance())

    def start_chase_game(self) -> None:
        if self.cfg.lock_position:
            self.bubble.show_message(
                "本喵现在被固定位置啦~ 先取消「固定位置」就能追着你的光点跑了喵！",
                self._bubble_anchor(),
                duration_ms=4200,
            )
            return
        if self.state.is_peeking or self.state.perched_hwnd is not None:
            self.return_to_taskbar(silent=True)
        self._roam_target_x = None
        self.hover_dock.hide()
        self.state.is_sleeping = False
        self.state.is_dancing = False
        self.state.is_chasing = True
        self._chase_end_ts = time.monotonic() + 15.0
        self._chase_pause_until = 0.0
        self._chase_catches = 0
        text, mood = pick_local_line("chase_start", self.cfg.master_title)
        self._apply_reaction(Reaction(pose=mood, bubble_text=text, hold_seconds=3.8, sparkle_mode="star", hop=True))

    def schedule_reminder(self, minutes: int, label: str) -> None:
        timer = QTimer(self)
        timer.setSingleShot(True)

        def _fire() -> None:
            if timer in self._reminder_timers:
                self._reminder_timers.remove(timer)
            if self._user_hidden:
                self.toggle_user_visibility()
            text, mood = pick_local_line("reminder_done", self.cfg.master_title, label=label)
            self._apply_reaction(Reaction(pose=mood, bubble_text=text, hold_seconds=10.0, sparkle_mode="star", hop=True))
            self._spawn_burst("star", 10)

        timer.timeout.connect(_fire)
        timer.start(minutes * 60 * 1000)
        self._reminder_timers.append(timer)
        text, mood = pick_local_line("reminder_set", self.cfg.master_title, mins=minutes, label=label)
        self._apply_reaction(Reaction(pose=mood, bubble_text=text, hold_seconds=4.5, hop=True))

    # --- Main 60fps live-motion, blinking, physics, chasing & perching loop ---

    def _tick_animation(self) -> None:
        dt = 0.016
        now = time.monotonic()
        self._anim_t += dt

        # Smooth ease-out-cubic cross-fade (240ms — silky, zero abrupt snap!)
        if self._fade_progress < 1.0:
            self._fade_progress = min(1.0, self._fade_progress + dt / 0.24)
            if self._fade_progress >= 1.0:
                self._prev_pose = None

        # Landing squash recovery
        if self._squash_t < 1.0:
            self._squash_t = min(1.0, self._squash_t + dt * 3.4)

        # Playful hop physics (for tail surprise, fish catch, chase pounce, cheer!)
        if self._hop_offset_y < 0.0 or self._hop_vy < 0.0:
            self._hop_offset_y += self._hop_vy
            self._hop_vy += 0.68
            if self._hop_offset_y >= 0.0:
                self._hop_offset_y = 0.0
                self._hop_vy = 0.0
                self._squash_t = 0.0

        # Falling fish snack animation
        if self._falling_fish is not None:
            fish = self._falling_fish
            fish.vy = min(14.0, fish.vy + 0.55)
            fish.y += fish.vy
            fish.rot += 5.5
            if fish.y >= fish.target_y:
                self._falling_fish = None
                self._apply_reaction(self.state.on_feed_fish_caught())
                self.tray_ctrl.refresh_tray_menu()

        # Speaking cadence pulse decay
        if self._is_speaking_pulse > 0.0:
            self._is_speaking_pulse = max(0.0, self._is_speaking_pulse - dt * 1.4)

        # Natural eye blinking (only on resting idle pose with idle_blink available!)
        if (
            self.cfg.enable_live_motion
            and self._curr_pose == "idle"
            and self._fade_progress >= 1.0
            and "idle_blink" in self._raw_pixmaps
        ):
            if self._is_blinking:
                if now >= self._blink_until:
                    self._is_blinking = False
                    if self._pending_double_blink:
                        self._pending_double_blink = False
                        self._next_blink_ts = now + 0.12
                    else:
                        self._next_blink_ts = now + random.uniform(3.2, 5.8)
            elif now >= self._next_blink_ts:
                self._is_blinking = True
                self._blink_until = now + 0.135
                self._pending_double_blink = random.random() < 0.22
        else:
            self._is_blinking = False

        # Decay hold timers back to resting pose
        if self.state.refresh_idle_decay():
            self._switch_pose(self.state.pose)

        # 1. Gravity + flick-toss arc to taskbar
        if self._is_falling:
            self._fall_vy = min(28.0, self._fall_vy + 1.25)
            self._fall_vx *= 0.97
            screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
            geo = screen.availableGeometry()
            floor_y = geo.bottom() - self.height() + self._canvas_pad_bottom
            nx = self.x() + int(round(self._fall_vx))
            ny = self.y() + int(round(self._fall_vy))

            # Bounce gently off left/right screen borders
            if nx < geo.left() - 10:
                nx = geo.left() - 10
                self._fall_vx = abs(self._fall_vx) * 0.55
            elif nx > geo.right() - self.width() + 10:
                nx = geo.right() - self.width() + 10
                self._fall_vx = -abs(self._fall_vx) * 0.55

            if ny >= floor_y:
                self.move(nx, floor_y)
                self._is_falling = False
                self._fall_vx = 0.0
                self._fall_vy = 0.0
                self._squash_t = 0.0
                self._save_position()
            else:
                self.move(nx, ny)

        # 2. Starlight Cat-Chase Game (active playful trotting toward cursor!)
        elif self.state.is_chasing:
            cpos = QCursor.pos()
            self.laser_dot.follow(cpos, self._anim_t)
            if now >= self._chase_end_ts:
                self.state.is_chasing = False
                self.laser_dot.hide()
                self._switch_pose("wink_peace")
                self.state.set_pose("wink_peace", hold_seconds=3.5)
                self._save_position()
            elif now >= self._chase_pause_until:
                screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
                geo = screen.availableGeometry()
                center_x = self.frameGeometry().center().x()
                dx = cpos.x() - center_x
                if abs(dx) <= 44:
                    # Caught the starlight dot! Pounce & celebrate!
                    self._chase_catches += 1
                    self._chase_pause_until = now + 1.5
                    self.state.add_affection(3)
                    self.tray_ctrl.refresh_tray_menu()
                    text, mood = pick_local_line("chase_catch", self.cfg.master_title)
                    self._apply_reaction(
                        Reaction(pose=mood, bubble_text=text, hold_seconds=3.2, sparkle_mode="star", hop=True)
                    )
                    self._spawn_burst("star", 10)
                else:
                    speed = 6 if abs(dx) > 150 else 4
                    step = speed if dx > 0 else -speed
                    nx = max(geo.left(), min(geo.right() - self.width(), self.x() + step))
                    self.move(nx, self.y())
                    self._advance_walk_cycle(dt, moving_right=(step > 0), fast=True)

        # 3. Live window top-bar tracking while perched
        elif self.state.perched_hwnd is not None and not self._is_dragging:
            ledge = get_window_ledge(self.state.perched_hwnd)
            if ledge is None or ledge.top < 28:
                self.state.on_perch_lost()
                self._switch_pose("idle")
                self._is_falling = True
                self._fall_vy = 1.5
            else:
                px = int(ledge.left + self._perch_rel_x * max(40, ledge.width) - self.width() / 2)
                px = max(ledge.left - 18, min(ledge.right - self.width() + 18, px))
                py = self._perch_window_y_for_ledge_top(ledge.top)
                if abs(px - self.x()) > 1 or abs(py - self.y()) > 1:
                    self.move(px, py)

        # 4. Graceful 2-frame walking stroll along taskbar
        elif self._roam_target_x is not None and not self._is_dragging and not self.state.is_thinking:
            dx = self._roam_target_x - self.x()
            if abs(dx) <= 4:
                self._roam_target_x = None
                self._switch_pose(self.state.get_resting_pose())
                self._save_position()
            else:
                step = 2.4 if dx > 0 else -2.4
                self.move(int(round(self.x() + step)), self.y())
                self._advance_walk_cycle(dt, moving_right=(step > 0), fast=False)

        # Smooth Live2D-style cursor head-follow + anti-twitch hysteresis curiosity
        if not self._is_dragging:
            target_tilt = 0.0
            target_follow_x = 0.0
            if self.state.is_dancing or (self.state.music_active and not self.state.is_sleeping):
                target_tilt = math.sin(self._anim_t * 4.4) * 3.0
                target_follow_x = math.sin(self._anim_t * 2.2) * 5.0
            elif (
                not self.state.is_sleeping
                and not self.state.is_peeking
                and not self.state.is_chasing
                and self._roam_target_x is None
            ):
                cpos = QCursor.pos()
                center = self.frameGeometry().center()
                dx = cpos.x() - center.x()
                dy = cpos.y() - center.y()
                dist = math.hypot(dx, dy)
                if dist < 340:
                    # Smooth continuous head lean toward your cursor (NO pose snap!)
                    target_follow_x = max(-8.5, min(8.5, dx / 36.0))
                    target_tilt = max(-2.0, min(2.0, dx / 130.0))

                # Strictly debounced curious reaction with hysteresis (ZERO twitch loop!)
                if dist > 280:
                    self._cursor_curious_done = False
                elif (
                    dist < 155
                    and not self._cursor_curious_done
                    and now >= self._cursor_curious_cooldown_until
                    and self.state.pose == "idle"
                    and self.state.can_ambient_transition(min_dwell=4.5)
                ):
                    self._cursor_curious_done = True
                    self._cursor_curious_cooldown_until = now + 22.0
                    self.state.set_pose("curious", hold_seconds=3.4, ambient=True)
                    self._switch_pose("curious")

            self._tilt_deg += (target_tilt - self._tilt_deg) * 0.10
            self._head_follow_x += (target_follow_x - self._head_follow_x) * 0.10
        else:
            # Smoothly return pendulum tilt while held stationary
            self._tilt_deg *= 0.90
            self._head_follow_x *= 0.85

        if self.bubble.isVisible():
            self.bubble.reposition(self._bubble_anchor())
        if self.hover_dock.isVisible() and not self._is_dragging:
            self.hover_dock.show_near(self._dock_anchor())

        self._update_particles(dt)
        self.update()

    def _advance_walk_cycle(self, dt: float, moving_right: bool, fast: bool = False) -> None:
        self._walk_phase += dt * (5.4 if fast else 3.8)
        frame = "walk_1" if (int(self._walk_phase) % 2 == 0) else "walk_2"
        if frame not in self._raw_pixmaps:
            frame = "walk_side"
        # Instant clean stride frame toggle (matching animation timing without muddy double-legs)
        self._switch_pose(frame, flip_x=moving_right, instant=True)

    def _perch_window_y_for_ledge_top(self, ledge_top: int) -> int:
        ratio = float(self._manifest.get("perch", {}).get("perch_y_ratio", 0.57))
        pm = self._get_scaled_pixmap("perch")
        sprite_h = pm.height() / max(1.0, pm.devicePixelRatio()) if not pm.isNull() else self.cfg.pet_height
        sprite_top_in_widget = self.height() - self._canvas_pad_bottom - sprite_h
        seat_y_in_widget = sprite_top_in_widget + sprite_h * ratio
        return int(round(ledge_top - seat_y_in_widget))

    def _update_particles(self, dt: float) -> None:
        mode = self.state.sparkle_mode
        if self.state.is_thinking:
            mode = "star"
        elif self.state.is_sleeping:
            mode = "zzz"
        elif self.state.is_dancing or self.state.music_active:
            mode = "note"

        if mode:
            self._particle_spawn_acc += dt
            interval = {"star": 0.24, "heart": 0.30, "note": 0.42, "zzz": 0.90}.get(mode, 0.4)
            if self._particle_spawn_acc >= interval:
                self._particle_spawn_acc = 0.0
                cx = self.width() * 0.5
                top_y = self.height() - self._canvas_pad_bottom - self.cfg.pet_height * 0.86
                if mode == "star":
                    px = cx + random.uniform(-18, 48)
                    py = top_y + random.uniform(-6, 30)
                    col = random.choice(
                        [QColor("#9D8CFF"), QColor("#7CE4FF"), QColor("#F59AD8"), QColor("#FFE38F")]
                    )
                    self._particles.append(
                        _Particle(px, py, random.uniform(-9, 9), random.uniform(-28, -14), random.uniform(5.5, 9.5), 0.0, 1.15, "star", col)
                    )
                elif mode == "heart":
                    px = cx + random.uniform(-34, 34)
                    py = top_y + random.uniform(-6, 22)
                    col = random.choice([QColor("#FF8EC6"), QColor("#C69BFF"), QColor("#FFAAD4")])
                    self._particles.append(
                        _Particle(px, py, random.uniform(-11, 11), random.uniform(-34, -18), random.uniform(7, 11), 0.0, 1.35, "heart", col)
                    )
                elif mode == "note":
                    px = cx + random.uniform(-42, 42)
                    py = top_y + random.uniform(0, 36)
                    col = random.choice([QColor("#A394FF"), QColor("#F699D8"), QColor("#8EE6FF")])
                    self._particles.append(
                        _Particle(px, py, random.uniform(-14, 14), random.uniform(-30, -16), random.uniform(13, 17), 0.0, 1.55, "note", col)
                    )
                elif mode == "zzz":
                    px = cx + random.uniform(16, 42)
                    py = top_y + self.cfg.pet_height * 0.22
                    self._particles.append(
                        _Particle(px, py, random.uniform(4, 10), -18.0, random.uniform(10, 14), 0.0, 2.0, "zzz", QColor("#C9B6FF"))
                    )

        alive: list[_Particle] = []
        for pt in self._particles:
            pt.life += dt
            if pt.life < pt.max_life:
                pt.x += pt.vx * dt
                pt.y += pt.vy * dt
                alive.append(pt)
        self._particles = alive

    # --- 1.5s Desktop awareness, fullscreen auto-hide, AFK sleep, lively free roam ---

    def _tick_desktop_awareness(self) -> None:
        if self._user_hidden:
            return

        fg = get_foreground_window_info(self._own_pid)
        if self.cfg.auto_hide_fullscreen and fg is not None and fg.is_fullscreen:
            if not self.state.hidden_for_fullscreen:
                self.state.hidden_for_fullscreen = True
                self.bubble.hide()
                self.quick_bar.hide()
                self.hover_dock.hide()
                self.laser_dot.hide()
                self.hide()
            return
        elif self.state.hidden_for_fullscreen:
            self.state.hidden_for_fullscreen = False
            self.show()

        idle_sec = get_idle_seconds()
        afk_react = self.state.on_afk_check(idle_sec)
        if afk_react is not None:
            self._roam_target_x = None
            self._apply_reaction(afk_react)

        music_proc = detect_music_playing(self._own_pid) if self.cfg.enable_app_awareness else None
        fg_react = self.state.on_foreground_update(fg, music_proc)
        if fg_react is not None:
            self._apply_reaction(fg_react)

        # Lively yet calm autonomous life cycle (strictly gated so she never twitches!)
        now = time.monotonic()
        if (
            self.cfg.enable_free_roam
            and not self.cfg.lock_position
            and not self._is_dragging
            and not self._is_falling
            and not self.state.is_sleeping
            and not self.state.is_thinking
            and not self.state.is_dancing
            and not self.state.is_chasing
            and self.state.perched_hwnd is None
            and self._roam_target_x is None
            and not self.quick_bar.isVisible()
            and not self.drawer.isVisible()
            and self.state.can_ambient_transition(min_dwell=6.0)
            and now >= self._next_roam_ts
        ):
            self._next_roam_ts = now + random.uniform(28.0, 56.0)
            roll = random.random()
            if self.state.is_peeking:
                self.return_to_taskbar(silent=True)
            elif roll < 0.42:
                # Lively 2-frame walking stroll along the taskbar
                screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
                geo = screen.availableGeometry()
                delta = random.choice([-1, 1]) * random.randint(110, 260)
                tx = max(geo.left() + 20, min(geo.right() - self.width() - 20, self.x() + delta))
                if abs(tx - self.x()) > 45:
                    self.hover_dock.hide()
                    self._roam_target_x = tx
            elif roll < 0.62 and "stretch_yawn" in self._raw_pixmaps:
                # Cozy stretch & yawn!
                self.state.set_pose("stretch_yawn", hold_seconds=4.8, ambient=True)
                self._switch_pose("stretch_yawn")
                if not self.cfg.quiet_mode and random.random() < 0.45:
                    text, _ = pick_local_line("stretch_ambient", self.cfg.master_title)
                    self.bubble.show_message(text, self._bubble_anchor(), duration_ms=4200)
            elif roll < 0.78 and "wink_peace" in self._raw_pixmaps:
                # Playful cheerful wink pose!
                self.state.set_pose("wink_peace", hold_seconds=4.5, sparkle="star", ambient=True)
                self._switch_pose("wink_peace")
                self._trigger_hop(-5.5)
            elif roll < 0.90 and "kitten" in self._raw_pixmaps:
                # Wave happily holding her awake white kitten!
                self.state.set_pose("kitten", hold_seconds=6.0, ambient=True)
                self._switch_pose("kitten")
            elif "peek" in self._raw_pixmaps and not self.cfg.quiet_mode:
                self.enter_peek_mode()

    # --- Mouse hover, body-zone pokes, headpat, drag & flick toss ---

    def _classify_hit_zone(self, local_pos: QPoint) -> str:
        sprite_bottom = self.height() - self._canvas_pad_bottom
        sprite_top = sprite_bottom - self.cfg.pet_height
        rel_y = (local_pos.y() - sprite_top) / max(1.0, float(self.cfg.pet_height))
        rel_x = (local_pos.x() - self.width() * 0.5) / max(1.0, float(self.cfg.pet_height * 0.5))

        if 0.0 <= rel_y <= 0.27:
            return "head"
        if 0.27 < rel_y <= 0.40 and abs(rel_x) <= 0.42:
            return "cheek"
        if 0.46 <= rel_y <= 0.78 and abs(rel_x) >= 0.26:
            return "tail"
        return "body"

    def enterEvent(self, event) -> None:
        if (
            self.cfg.enable_hover_dock
            and not self._is_dragging
            and not self.state.is_chasing
            and not self.state.is_peeking
        ):
            self.hover_dock.set_affection_tooltip(self.state.get_affection_badge())
            self.hover_dock.show_near(self._dock_anchor())
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._last_move_x = None
        if self.hover_dock.isVisible():
            self.hover_dock.schedule_hide(850)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._press_local = event.position().toPoint()
            self._drag_offset = self._press_global - self.frameGeometry().topLeft()
            self._last_drag_pos = self._press_global
            self._drag_vx_smooth = 0.0
            self._drag_vy_smooth = 0.0
            self._is_dragging = False
            self._roam_target_x = None
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self.hover_dock.hide()
            menu = self.tray_ctrl.build_menu(self)
            menu.exec(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        gpos = event.globalPosition().toPoint()
        if event.buttons() & Qt.MouseButton.LeftButton and self._press_global is not None and not self.cfg.lock_position:
            dist = (gpos - self._press_global).manhattanLength()
            if not self._is_dragging and dist > 7:
                self._is_dragging = True
                self._is_falling = False
                self.hover_dock.hide()
                self.laser_dot.hide()
                self._apply_reaction(self.state.on_drag_start())
            if self._is_dragging and self._drag_offset is not None and self._last_drag_pos is not None:
                raw_vx = float(gpos.x() - self._last_drag_pos.x())
                raw_vy = float(gpos.y() - self._last_drag_pos.y())
                self._last_drag_pos = gpos
                # Exponential low-pass filter -> silky pendulum swing, ZERO micro-shake!
                self._drag_vx_smooth = self._drag_vx_smooth * 0.78 + raw_vx * 0.22
                self._drag_vy_smooth = self._drag_vy_smooth * 0.78 + raw_vy * 0.22
                target_tilt = max(-16.0, min(16.0, -self._drag_vx_smooth * 1.15))
                self._tilt_deg += (target_tilt - self._tilt_deg) * 0.30
                self.move(gpos - self._drag_offset)
            event.accept()
            return

        # Headpat rubbing detection over top cat-ear & head zone
        zone = self._classify_hit_zone(event.position().toPoint())
        if zone == "head":
            lx = float(event.position().x())
            if self._last_move_x is not None:
                dx = lx - self._last_move_x
                if 1.5 <= abs(dx) <= 42.0:
                    react = self.state.on_headpat_motion(dx)
                    if react is not None:
                        self._apply_reaction(react)
                        self.tray_ctrl.refresh_tray_menu()
            self._last_move_x = lx
        else:
            self._last_move_x = None
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            was_dragging = self._is_dragging
            press_local = self._press_local
            self._is_dragging = False
            self._press_global = None
            self._press_local = None
            self._drag_offset = None
            self._last_drag_pos = None
            if self._ignore_next_release:
                self._ignore_next_release = False
                event.accept()
                return
            if was_dragging:
                self._handle_drop_landing()
            else:
                self._pending_poke_zone = (
                    self._classify_hit_zone(press_local) if press_local is not None else "body"
                )
                self._poke_click_timer.start(210)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _fire_single_poke(self) -> None:
        if self.state.is_peeking:
            self.return_to_taskbar(silent=True)
        self._apply_reaction(self.state.on_poke(self._pending_poke_zone))

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._poke_click_timer.stop()
            self._ignore_next_release = True
            self.summon_quick_chat()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasText():
            event.acceptProposedAction()
            self._switch_pose("curious")

    def dropEvent(self, event) -> None:
        text = event.mimeData().text().strip()
        if text:
            event.acceptProposedAction()
            clipped = text[:1200]
            self.send_user_message(f"主人刚刚拖给你一段文字，帮我看看这段内容：\n\n{clipped}")

    def _handle_drop_landing(self) -> None:
        if self.cfg.enable_window_perch:
            center_x = self.frameGeometry().center().x()
            ratio = float(self._manifest.get("perch", {}).get("perch_y_ratio", 0.57))
            sprite_top = self.y() + self.height() - self._canvas_pad_bottom - self.cfg.pet_height
            seat_global_y = sprite_top + int(self.cfg.pet_height * ratio)
            for ledge in get_perchable_windows(self._own_pid):
                if (ledge.left + 20) <= center_x <= (ledge.right - 20):
                    if -65 <= (seat_global_y - ledge.top) <= 75:
                        self._perch_rel_x = (center_x - ledge.left) / max(1.0, float(ledge.width))
                        py = self._perch_window_y_for_ledge_top(ledge.top)
                        self.move(self.x(), py)
                        self._squash_t = 0.0
                        app_label = ledge.process_name.replace(".exe", "") or ledge.title[:16]
                        self._apply_reaction(self.state.on_drop(perched_hwnd=ledge.hwnd, app_name=app_label))
                        return

        screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        if "peek" in self._raw_pixmaps and self.frameGeometry().right() >= geo.right() - 12:
            self.state.is_dragging = False
            self.enter_peek_mode()
            return

        self._apply_reaction(self.state.on_drop(perched_hwnd=None))
        self._is_falling = True
        # Gentle flick/toss horizontal & vertical momentum (clamped safely!)
        self._fall_vx = max(-14.0, min(14.0, self._drag_vx_smooth * 0.85))
        self._fall_vy = max(-10.0, min(6.0, self._drag_vy_smooth * 0.45 + 1.5))

    # --- Tray / hotkey actions ---

    def enter_peek_mode(self) -> None:
        if "peek" not in self._raw_pixmaps:
            return
        self._roam_target_x = None
        self._is_falling = False
        self.hover_dock.hide()
        self.state.perched_hwnd = None
        self.state.perched_app_name = ""
        self.state.is_sleeping = False
        self.state.is_dancing = False
        self.state.is_chasing = False
        self.laser_dot.hide()
        self.state.is_peeking = True
        self._switch_pose("peek", flip_x=False)

        screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = int(geo.right() + 1 - self.width() + self._canvas_pad_x)
        y = max(geo.top() + 80, min(geo.bottom() - self.height() - 40, int(geo.center().y() - self.height() * 0.45)))
        self.move(x, y)
        if not self.cfg.quiet_mode:
            text, _ = pick_local_line("peek_edge", self.cfg.master_title)
            self._apply_reaction(Reaction(pose="peek", bubble_text=text, hold_seconds=4.5))

    def return_to_taskbar(self, silent: bool = False) -> None:
        self._roam_target_x = None
        self.state.perched_hwnd = None
        self.state.perched_app_name = ""
        self.state.is_peeking = False
        self.state.is_sleeping = False
        self.state.is_dancing = False
        self.state.is_chasing = False
        self.laser_dot.hide()
        self.state.set_pose("idle")
        self._switch_pose("idle")
        screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = max(geo.left() + 24, min(geo.right() - self.width() - 36, self.x()))
        y = geo.bottom() - self.height() + self._canvas_pad_bottom
        self.move(x, y)
        self._squash_t = 0.0
        self._save_position()
        if not silent:
            text, mood = pick_local_line("drop_taskbar", self.cfg.master_title)
            self._apply_reaction(Reaction(pose=mood, bubble_text=text, hold_seconds=3.5))

    def summon_quick_chat(self) -> None:
        if self._user_hidden:
            self.toggle_user_visibility()
        if self.state.is_sleeping:
            self.state.is_sleeping = False
            self._switch_pose("curious")
        if self.state.is_peeking:
            self.return_to_taskbar(silent=True)
        self.hover_dock.hide()
        self.raise_()
        self.quick_bar.summon_near(self._quickbar_anchor())

    def toggle_chat_drawer(self) -> None:
        if self.drawer.isVisible():
            self.drawer.hide()
        else:
            self.drawer.set_history(self.chat_history)
            self.drawer.open_near(self.frameGeometry().topLeft(), self.width())

    def send_user_message(self, text: str) -> None:
        if not self.cfg.has_valid_llm_setup():
            msg, mood = pick_local_line("no_api_key", self.cfg.master_title)
            self._apply_reaction(Reaction(pose=mood, bubble_text=msg, hold_seconds=6.5))
            self.open_settings()
            return

        if self._llm_worker and self._llm_worker.isRunning():
            self._llm_worker.cancel()

        self.chat_history.append({"role": "user", "content": text})
        save_chat_history(self.chat_history)
        self.drawer.set_history(self.chat_history)
        self.drawer.set_streaming("")
        self.quick_bar.set_busy(True)

        self.state.on_ai_thinking()
        self._switch_pose("thinking")
        self.bubble.show_message("✦ 正在翻星海想一想…", self._bubble_anchor(), duration_ms=0, pinned=True)

        self._llm_worker = LLMStreamWorker(
            cfg=self.cfg,
            history=self.chat_history[:-1],
            user_text=text,
            desktop_context=self.state.get_ai_desktop_context(),
            parent=self,
        )
        self._llm_worker.partial_text.connect(self._on_llm_partial)
        self._llm_worker.finished_reply.connect(self._on_llm_finished)
        self._llm_worker.failed.connect(self._on_llm_failed)
        self._llm_worker.start()

    def _on_llm_partial(self, partial: str) -> None:
        if not partial:
            return
        self._is_speaking_pulse = 1.0
        self.drawer.set_streaming(partial)
        if (len(partial) > 125 or "```" in partial) and not self.drawer.isVisible():
            self.drawer.open_near(self.frameGeometry().topLeft(), self.width())
        bubble_preview = partial if len(partial) <= 135 else partial[:132] + "…"
        self.bubble.show_message(bubble_preview, self._bubble_anchor(), duration_ms=0, pinned=True)

    def _on_llm_finished(self, clean_reply: str, mood: str) -> None:
        self.quick_bar.set_busy(False)
        self.chat_history.append({"role": "assistant", "content": clean_reply})
        save_chat_history(self.chat_history)
        self.drawer.set_history(self.chat_history)

        self.state.on_ai_reply(mood)
        self._switch_pose(self.state.pose)
        if self.state.pose in ("wink_peace", "music_vibe", "happy"):
            self._trigger_hop(-5.5)
        self.tray_ctrl.refresh_tray_menu()

        is_long = len(clean_reply) > 125 or "```" in clean_reply or "\n" in clean_reply
        if is_long:
            if not self.drawer.isVisible():
                self.drawer.open_near(self.frameGeometry().topLeft(), self.width())
            short_tip = clean_reply.splitlines()[0][:110]
            if len(clean_reply) > len(short_tip):
                short_tip += "…（完整回复已在旁边展开喵~）"
            self.bubble.show_message(short_tip, self._bubble_anchor(), duration_ms=7000, pinned=False)
        else:
            dur = max(6000, min(14000, len(clean_reply) * 140))
            self.bubble.show_message(clean_reply, self._bubble_anchor(), duration_ms=dur, pinned=False)

    def _on_llm_failed(self, err: str) -> None:
        self.quick_bar.set_busy(False)
        self.drawer.set_streaming(None)
        self.state.on_ai_error()
        self._switch_pose(self.state.pose)
        msg, _ = pick_local_line("api_error", self.cfg.master_title, err=err)
        self.bubble.show_message(msg, self._bubble_anchor(), duration_ms=9000, pinned=False)

    def clear_chat_history(self) -> None:
        self.chat_history.clear()
        save_chat_history(self.chat_history)
        self.drawer.set_history(self.chat_history)
        self._apply_reaction(
            Reaction(
                pose="happy",
                bubble_text="呼~ 脑海清空完毕！重新陪主人开始新话题喵~",
                hold_seconds=4.0,
            )
        )

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.cfg, self)
        dlg.config_saved.connect(self._on_config_saved)
        dlg.exec()

    def _on_config_saved(self) -> None:
        save_config(self.cfg)
        set_window_click_through(int(self.winId()), self.cfg.click_through)
        self.quick_bar.set_click_through_active(self.cfg.click_through)
        if not self.cfg.enable_hover_dock:
            self.hover_dock.hide()
        self._update_window_size()
        self.tray_ctrl.refresh_tray_menu()
        self.hotkey_rebind_requested.emit(self.cfg.hotkey_mod, self.cfg.hotkey_key)
        if self.state.perched_hwnd is None and not self.state.is_peeking:
            self.return_to_taskbar(silent=True)
        self._apply_reaction(
            Reaction(pose="wink_peace", bubble_text="设置保存好啦！本喵状态满格喵~", hold_seconds=3.8, hop=True)
        )

    def set_quiet_mode(self, enabled: bool) -> None:
        self.cfg.quiet_mode = enabled
        save_config(self.cfg)
        self.tray_ctrl.refresh_tray_menu()

    def set_click_through(self, enabled: bool) -> None:
        self.cfg.click_through = enabled
        save_config(self.cfg)
        set_window_click_through(int(self.winId()), enabled)
        self.quick_bar.set_click_through_active(enabled)
        if enabled:
            self.hover_dock.hide()
        self.tray_ctrl.refresh_tray_menu()
        if enabled:
            self.bubble.show_message(
                "已开启鼠标穿透，放心工作吧~ 需要时从右下角托盘图标或按 Alt+Space 解除哦",
                self._bubble_anchor(),
                duration_ms=4600,
            )
        else:
            self.bubble.show_message(
                "穿透已解除！现在又可以摸摸本喵的头啦喵~",
                self._bubble_anchor(),
                duration_ms=3600,
            )

    def set_lock_position(self, enabled: bool) -> None:
        self.cfg.lock_position = enabled
        if enabled:
            self._roam_target_x = None
            self.state.is_chasing = False
            self.laser_dot.hide()
        save_config(self.cfg)
        self.tray_ctrl.refresh_tray_menu()

    def toggle_user_visibility(self) -> None:
        self._user_hidden = not self._user_hidden
        if self._user_hidden:
            self.bubble.hide()
            self.quick_bar.hide()
            self.drawer.hide()
            self.hover_dock.hide()
            self.laser_dot.hide()
            self.hide()
        else:
            self.show()
            self.raise_()

    def _save_position(self) -> None:
        self.cfg.last_x = self.x()
        self.cfg.last_y = self.y()
        save_config(self.cfg)

    def quit_app(self) -> None:
        self._save_position()
        for t in self._reminder_timers:
            t.stop()
        self.tray_ctrl.tray.hide()
        self.bubble.close()
        self.quick_bar.close()
        self.drawer.close()
        self.hover_dock.close()
        self.laser_dot.close()
        QApplication.quit()

    # --- 60fps Live2D-style layered wave painting + spine alignment ---

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        # Organic breathing + walking stride bounce + joyful dance/chew/talk rhythm + squash
        is_walking = self._roam_target_x is not None or (
            self.state.is_chasing and time.monotonic() >= self._chase_pause_until
        )
        breath = math.sin(self._anim_t * (1.2 if self.state.is_sleeping else 2.15))
        scale_y = 1.0 + 0.009 * breath
        scale_x = 1.0 - 0.004 * breath
        bob_y = self._hop_offset_y

        if is_walking:
            bob_y += -abs(math.sin(self._walk_phase * math.pi)) * 7.5
        elif self._curr_pose == "music_vibe" or self.state.is_dancing:
            bob_y += -abs(math.sin(self._anim_t * 4.4)) * 6.0
        elif self._curr_pose == "eat_fish":
            # Cute rhythmic nibbling bob!
            bob_y += -abs(math.sin(self._anim_t * 6.2)) * 2.6
        elif self._is_speaking_pulse > 0.0:
            bob_y += -abs(math.sin(self._anim_t * 7.5)) * 2.2 * self._is_speaking_pulse
        elif self._is_dragging:
            bob_y += math.sin(self._anim_t * 6.5) * 2.2

        if self._squash_t < 1.0:
            s = math.sin(self._squash_t * math.pi)
            scale_y *= 1.0 - 0.08 * s
            scale_x *= 1.0 + 0.07 * s

        def _draw_sprite(pose_name: str, opacity: float) -> None:
            actual_pose = "idle_blink" if (pose_name == "idle" and self._is_blinking) else pose_name
            pm = self._get_scaled_pixmap(actual_pose, flip_x=self._facing_left)
            if pm.isNull():
                return
            dpr = max(1.0, pm.devicePixelRatio())
            lw = pm.width() / dpr
            lh = pm.height() / dpr
            foot_y = self.height() - self._canvas_pad_bottom

            if actual_pose == "peek":
                draw_x = self.width() - self._canvas_pad_x - lw
                draw_y = foot_y - lh
                pivot_x = self.width() - self._canvas_pad_x
                pivot_y = draw_y + lh * 0.5
            else:
                # SPINE-AXIS ALIGNMENT -> 0px horizontal jump when switching poses!
                axis_x = self._get_axis_x_ratio(actual_pose, self._facing_left)
                pivot_x = self.width() * 0.5
                draw_x = pivot_x - lw * axis_x
                draw_y = foot_y - lh
                pivot_y = foot_y

            p.save()
            p.setOpacity(opacity)
            p.translate(pivot_x, pivot_y + bob_y)
            if abs(self._tilt_deg) > 0.05 and actual_pose != "peek":
                p.rotate(self._tilt_deg)
            p.scale(scale_x, scale_y)
            p.translate(-pivot_x, -pivot_y)

            if self.cfg.enable_live_motion and actual_pose != "peek" and not self._is_dragging:
                self._draw_live_sliced_pixmap(p, pm, draw_x, draw_y, lw, lh, dpr, actual_pose)
            else:
                p.drawPixmap(QPointF(draw_x, draw_y), pm)
            p.restore()

        if self._prev_pose and self._fade_progress < 1.0:
            # Smooth ease-out-cubic alpha blend
            t = self._fade_progress
            eased = 1.0 - (1.0 - t) ** 3
            _draw_sprite(self._prev_pose, 1.0 - eased)
            _draw_sprite(self._curr_pose, eased)
        else:
            _draw_sprite(self._curr_pose, 1.0)

        # Draw falling golden crispy fish snack if currently feeding
        if self._falling_fish is not None:
            self._draw_fish_snack(p, self._falling_fish)

        # Draw floating particles (4-point stars, hearts, music notes, Zzz)
        for pt in self._particles:
            ratio = 1.0 - (pt.life / pt.max_life)
            alpha = int(max(0, min(255, ratio * 238)))
            col = QColor(pt.color)
            col.setAlpha(alpha)
            if pt.kind == "star":
                self._draw_star_particle(p, pt.x, pt.y, pt.size, col)
            elif pt.kind == "heart":
                self._draw_heart_particle(p, pt.x, pt.y, pt.size, col)
            elif pt.kind == "note":
                p.setPen(col)
                p.setFont(QFont("Segoe UI Symbol", int(pt.size), QFont.Weight.Bold))
                p.drawText(QPointF(pt.x, pt.y), "♪" if int(pt.size) % 2 == 0 else "♫")
            elif pt.kind == "zzz":
                p.setPen(col)
                p.setFont(QFont("Segoe UI", int(pt.size), QFont.Weight.Bold))
                p.drawText(QPointF(pt.x, pt.y), "z")

    def _draw_live_sliced_pixmap(
        self,
        p: QPainter,
        pm: QPixmap,
        draw_x: float,
        draw_y: float,
        lw: float,
        lh: float,
        dpr: float,
        pose: str,
    ) -> None:
        """Live2D-style soft layered wave deformation (feet locked, hair/sleeves/head swaying organically)."""
        slices = 20
        phys_w = float(pm.width())
        phys_h = float(pm.height())
        step_log = lh / slices
        step_phys = phys_h / slices
        overlap_log = 1.2
        overlap_phys = overlap_log * dpr

        if pose == "sleepy":
            freq, breeze_amp, lean_scale = 1.15, 1.4, 0.15
        elif pose == "music_vibe" or self.state.is_dancing:
            freq, breeze_amp, lean_scale = 4.2, 4.6, 0.9
        elif pose in ("walk_1", "walk_2"):
            freq, breeze_amp, lean_scale = 5.0, 2.8, 0.35
        else:
            freq, breeze_amp, lean_scale = 1.85, 2.5, 0.85

        t = self._anim_t
        for i in range(slices):
            # u=0 at top of ears, u=1 at bottom of shoes (0 displacement at feet!)
            u = (i + 0.5) / slices
            weight = (1.0 - u) ** 1.45
            breeze_dx = math.sin(t * freq - u * 2.6) * breeze_amp * weight
            head_dx = self._head_follow_x * lean_scale * ((1.0 - u) ** 1.65)
            dx = breeze_dx + head_dx

            sy0 = i * step_phys
            sh = min(phys_h - sy0, step_phys + overlap_phys)
            dy0 = draw_y + i * step_log
            dh = min(lh - i * step_log, step_log + overlap_log)
            if sh <= 0.5 or dh <= 0.5:
                continue

            src = QRectF(0.0, sy0, phys_w, sh)
            dst = QRectF(draw_x + dx, dy0, lw, dh)
            p.drawPixmap(dst, pm, src)

    @staticmethod
    def _draw_fish_snack(p: QPainter, fish: _FallingFish) -> None:
        p.save()
        p.translate(fish.x, fish.y)
        p.rotate(fish.rot)
        # Cute golden anime crispy taiyaki / fish snack
        body = QPainterPath()
        body.moveTo(-14, 0)
        body.cubicTo(-10, -10, 8, -10, 14, 0)
        body.cubicTo(8, 10, -10, 10, -14, 0)
        # Tail fin
        tail = QPainterPath()
        tail.moveTo(12, 0)
        tail.lineTo(22, -8)
        tail.lineTo(19, 0)
        tail.lineTo(22, 8)
        tail.closeSubpath()

        p.setPen(QPen(QColor("#8C4B1F"), 2.0))
        p.setBrush(QColor("#F7B955"))
        p.drawPath(tail)
        p.drawPath(body)
        # Highlight + cute eye
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFE6A8"))
        p.drawEllipse(QPointF(-5, -3), 5.0, 2.2)
        p.setBrush(QColor("#5C2D12"))
        p.drawEllipse(QPointF(-8, -1), 1.8, 1.8)
        p.restore()

    @staticmethod
    def _draw_star_particle(p: QPainter, cx: float, cy: float, r: float, col: QColor) -> None:
        path = QPainterPath()
        inner = r * 0.30
        pts = [
            QPointF(cx, cy - r),
            QPointF(cx + inner, cy - inner),
            QPointF(cx + r, cy),
            QPointF(cx + inner, cy + inner),
            QPointF(cx, cy + r),
            QPointF(cx - inner, cy + inner),
            QPointF(cx - r, cy),
            QPointF(cx - inner, cy - inner),
        ]
        path.moveTo(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPath(path)

    @staticmethod
    def _draw_heart_particle(p: QPainter, cx: float, cy: float, s: float, col: QColor) -> None:
        path = QPainterPath()
        path.moveTo(cx, cy + s * 0.45)
        path.cubicTo(cx - s * 0.9, cy - s * 0.1, cx - s * 0.55, cy - s * 0.85, cx, cy - s * 0.25)
        path.cubicTo(cx + s * 0.55, cy - s * 0.85, cx + s * 0.9, cy - s * 0.1, cx, cy + s * 0.45)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPath(path)
