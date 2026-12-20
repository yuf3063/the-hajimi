"""Hakimi's anti-twitch behavior state machine, body-zone reactions, affection, and desktop awareness."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import time

from core.config_store import AppConfig, get_affection_info, save_config
from core.persona import pick_local_line
from core.win_desktop import ForegroundInfo


@dataclass
class Reaction:
    pose: str | None = None
    bubble_text: str | None = None
    hold_seconds: float = 4.5
    sparkle_mode: str = ""  # "", "heart", "star", "zzz", "note"
    hop: bool = False  # triggers playful vertical hop animation


class HakimiStateMachine:
    """Tracks mood, strict anti-twitch dwell/cooldowns, affection, body-zone pokes, and desktop cues."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.pose: str = "idle"
        self.sparkle_mode: str = ""

        # Transient state flags
        self.is_dragging: bool = False
        self.is_thinking: bool = False
        self.is_sleeping: bool = False
        self.is_peeking: bool = False
        self.is_dancing: bool = False
        self.is_chasing: bool = False
        self.perched_hwnd: int | None = None
        self.perched_app_name: str = ""
        self.hidden_for_fullscreen: bool = False

        # Anti-twitch dwell & cooldown timers
        now = time.monotonic()
        self._pose_lock_until: float = 0.0
        self._last_ambient_change_ts: float = now
        self._last_proactive_ts: float = now - 600.0
        self._last_poke_ts: float = 0.0
        self._poke_streak: int = 0
        self._last_headpat_ts: float = 0.0
        self._headpat_energy: float = 0.0
        self._headpat_stage: int = 0
        self._last_late_night_ts: float = 0.0

        # Foreground app tracking
        self.current_app_name: str = ""
        self.current_app_category: str = "other"
        self._category_since_ts: float = now
        self._was_fullscreen: bool = False
        self.music_active: bool = False

    def add_affection(self, delta: int) -> str | None:
        """Increase affection gently and return a celebration message if leveled up."""
        old_lv, _, _ = get_affection_info(self.cfg.affection_points)
        self.cfg.affection_points = max(0, self.cfg.affection_points + delta)
        new_lv, new_title, _ = get_affection_info(self.cfg.affection_points)
        save_config(self.cfg)
        if new_lv > old_lv:
            return f"✦ 亲密度提升到 Lv.{new_lv}「{new_title}」啦！本喵越来越喜欢粘着{self.cfg.master_title}了喵~"
        return None

    def get_affection_badge(self) -> str:
        lv, title, nxt = get_affection_info(self.cfg.affection_points)
        if lv >= 4:
            return f"Lv.{lv} {title}（{self.cfg.affection_points}）"
        return f"Lv.{lv} {title}（{self.cfg.affection_points}/{nxt}）"

    def set_pose(
        self,
        pose: str,
        hold_seconds: float = 0.0,
        sparkle: str = "",
        ambient: bool = False,
    ) -> None:
        now = time.monotonic()
        self.pose = pose
        self.sparkle_mode = sparkle
        if ambient:
            self._last_ambient_change_ts = now
        if hold_seconds > 0:
            self._pose_lock_until = now + hold_seconds
        else:
            self._pose_lock_until = 0.0

    def can_ambient_transition(self, min_dwell: float = 4.0) -> bool:
        """Prevents rapid involuntary pose switching / twitching."""
        now = time.monotonic()
        if (
            self.is_dragging
            or self.is_thinking
            or self.is_sleeping
            or self.is_dancing
            or self.is_chasing
        ):
            return False
        if now < self._pose_lock_until:
            return False
        return (now - self._last_ambient_change_ts) >= min_dwell

    def get_resting_pose(self) -> str:
        if self.is_dragging:
            return "drag"
        if self.is_thinking:
            return "thinking"
        if self.is_sleeping:
            return "sleepy"
        if self.is_dancing:
            return "music_vibe"
        if self.is_peeking:
            return "peek"
        if self.perched_hwnd is not None:
            return "perch"
        return "idle"

    def refresh_idle_decay(self) -> bool:
        """Return True if pose smoothly reverts to resting pose after hold timer expires."""
        now = time.monotonic()
        if self._poke_streak > 0 and now - self._last_poke_ts > 11.0:
            self._poke_streak = 0
        if self._headpat_energy > 0 and now - self._last_headpat_ts > 2.8:
            self._headpat_energy = 0.0
            self._headpat_stage = 0

        if not self.is_dragging and not self.is_thinking and not self.is_sleeping and not self.is_chasing:
            if self._pose_lock_until > 0 and now >= self._pose_lock_until:
                self._pose_lock_until = 0.0
                self._last_ambient_change_ts = now
                rest = self.get_resting_pose()
                target_sparkle = "note" if (self.is_dancing or self.music_active) else ""
                if self.pose != rest or self.sparkle_mode != target_sparkle:
                    self.pose = rest
                    self.sparkle_mode = target_sparkle
                    return True
        return False

    # --- Direct body-zone & playful interactions ---

    def on_poke(self, zone: str = "body") -> Reaction:
        now = time.monotonic()
        if self.is_sleeping:
            self.is_sleeping = False
            text, mood = pick_local_line("wake_up", self.cfg.master_title)
            self.set_pose(mood, hold_seconds=4.5)
            return Reaction(pose=mood, bubble_text=text, hold_seconds=4.5)

        if self.is_peeking:
            self.is_peeking = False
            text, mood = pick_local_line("poke_light", self.cfg.master_title)
            self.set_pose(mood, hold_seconds=4.2)
            return Reaction(pose=mood, bubble_text=text, hold_seconds=4.2, hop=True)

        if self.is_dancing:
            self.is_dancing = False

        # Tail surprise jump!
        if zone == "tail":
            text, mood = pick_local_line("poke_tail", self.cfg.master_title)
            self.set_pose(mood, hold_seconds=3.8)
            return Reaction(pose=mood, bubble_text=text, hold_seconds=4.2, hop=True)

        # Cheek pinch!
        if zone == "cheek":
            self.add_affection(1)
            text, mood = pick_local_line("poke_cheek", self.cfg.master_title)
            self.set_pose(mood, hold_seconds=4.2, sparkle="heart")
            return Reaction(pose=mood, bubble_text=text, hold_seconds=4.4, sparkle_mode="heart")

        if now - self._last_poke_ts < 5.5:
            self._poke_streak += 1
        else:
            self._poke_streak = 1
        self._last_poke_ts = now

        if self._poke_streak >= 4:
            text, mood = pick_local_line("poke_annoyed", self.cfg.master_title)
            self._poke_streak = 0
            self.set_pose(mood, hold_seconds=5.0)
            return Reaction(pose=mood, bubble_text=text, hold_seconds=5.0)

        text, mood = pick_local_line("poke_light", self.cfg.master_title)
        self.set_pose(mood, hold_seconds=4.2)
        return Reaction(pose=mood, bubble_text=text, hold_seconds=4.2, hop=(mood == "wink_peace"))

    def on_headpat_motion(self, dx: float) -> Reaction | None:
        now = time.monotonic()
        if self.is_dragging or self.is_thinking or self.is_chasing:
            return None
        if now - self._last_headpat_ts > 2.0:
            self._headpat_energy = 0.0
        self._last_headpat_ts = now
        self._headpat_energy += abs(dx)

        if self.is_sleeping and self._headpat_energy >= 80:
            self.is_sleeping = False
            self.add_affection(2)
            text, _ = pick_local_line("headpat_melt", self.cfg.master_title)
            self.set_pose("happy", hold_seconds=5.5, sparkle="heart")
            self._headpat_energy = 0.0
            return Reaction(pose="happy", bubble_text=text, hold_seconds=5.5, sparkle_mode="heart")

        if self._headpat_stage == 0 and self._headpat_energy >= 95:
            self._headpat_stage = 1
            text, mood = pick_local_line("headpat_start", self.cfg.master_title)
            self.set_pose(mood, hold_seconds=4.8, sparkle="heart")
            return Reaction(pose=mood, bubble_text=text, hold_seconds=4.8, sparkle_mode="heart")

        if self._headpat_stage == 1 and self._headpat_energy >= 240:
            self._headpat_stage = 2
            self._headpat_energy = 0.0
            lvl_msg = self.add_affection(3)
            text, mood = pick_local_line("headpat_melt", self.cfg.master_title)
            if lvl_msg:
                text = f"{text}\n{lvl_msg}"
            self.set_pose(mood, hold_seconds=6.0, sparkle="heart")
            return Reaction(pose=mood, bubble_text=text, hold_seconds=6.0, sparkle_mode="heart")

        if self._headpat_stage >= 2 and self._headpat_energy >= 200:
            self._headpat_energy = 0.0
            self.set_pose("happy", hold_seconds=5.0, sparkle="heart")
            return Reaction(pose="happy", bubble_text=None, hold_seconds=5.0, sparkle_mode="heart")

        return None

    def on_feed_fish_caught(self) -> Reaction:
        self.is_sleeping = False
        self.is_dancing = False
        self.cfg.fish_fed_count += 1
        lvl_msg = self.add_affection(5)
        text, _ = pick_local_line("feed_fish", self.cfg.master_title)
        if lvl_msg:
            text = f"{text}\n{lvl_msg}"
        self.set_pose("eat_fish", hold_seconds=6.0, sparkle="heart")
        return Reaction(pose="eat_fish", bubble_text=text, hold_seconds=6.0, sparkle_mode="heart", hop=True)

    def on_compliment(self) -> Reaction:
        self.is_sleeping = False
        lvl_msg = self.add_affection(2)
        text, mood = pick_local_line("compliment", self.cfg.master_title)
        if lvl_msg:
            text = f"{text}\n{lvl_msg}"
        self.set_pose(mood, hold_seconds=5.5, sparkle="heart")
        return Reaction(pose=mood, bubble_text=text, hold_seconds=5.5, sparkle_mode="heart", hop=True)

    def on_toggle_dance(self) -> Reaction:
        self.is_sleeping = False
        self.is_peeking = False
        self.is_dancing = not self.is_dancing
        if self.is_dancing:
            text, _ = pick_local_line("dance_start", self.cfg.master_title)
            self.set_pose("music_vibe", hold_seconds=0.0, sparkle="note")
            return Reaction(pose="music_vibe", bubble_text=text, hold_seconds=4.5, sparkle_mode="note", hop=True)
        rest = self.get_resting_pose()
        self.set_pose(rest, hold_seconds=0.0, sparkle="")
        return Reaction(pose=rest, bubble_text="呼~ 跳完啦！刚才本喵的舞姿是不是极其耀眼喵~", hold_seconds=3.8)

    def on_drag_start(self) -> Reaction:
        self.is_dragging = True
        self.is_sleeping = False
        self.is_peeking = False
        self.is_dancing = False
        self.is_chasing = False
        self.perched_hwnd = None
        self.perched_app_name = ""
        text, _ = pick_local_line("drag_start", self.cfg.master_title)
        self.set_pose("drag", hold_seconds=0.0)
        return Reaction(pose="drag", bubble_text=text, hold_seconds=3.2)

    def on_drop(self, perched_hwnd: int | None = None, app_name: str = "") -> Reaction:
        self.is_dragging = False
        self.perched_hwnd = perched_hwnd
        self.perched_app_name = app_name
        if perched_hwnd is not None:
            text, _ = pick_local_line("perch_window", self.cfg.master_title)
            self.set_pose("perch", hold_seconds=0.0)
            return Reaction(pose="perch", bubble_text=text, hold_seconds=4.2)
        text, mood = pick_local_line("drop_taskbar", self.cfg.master_title)
        self.set_pose(mood, hold_seconds=3.6)
        return Reaction(pose=mood, bubble_text=text, hold_seconds=3.6)

    def on_perch_lost(self) -> None:
        self.perched_hwnd = None
        self.perched_app_name = ""
        if not self.is_dragging and not self.is_sleeping and not self.is_thinking:
            self.set_pose("idle")

    def on_ai_thinking(self) -> None:
        self.is_thinking = True
        self.is_sleeping = False
        self.is_dancing = False
        self.is_chasing = False
        self.set_pose("thinking", hold_seconds=0.0, sparkle="star")

    def on_ai_reply(self, mood: str) -> None:
        self.is_thinking = False
        self.add_affection(1)
        valid_visual = {
            "idle",
            "happy",
            "proud",
            "curious",
            "drag",
            "shy_sad",
            "sleepy",
            "sulking",
            "wink_peace",
            "music_vibe",
            "stretch_yawn",
            "eat_fish",
            "thinking",
        }
        target = mood if mood in valid_visual else "idle"
        sparkle = (
            "heart"
            if target in ("happy", "wink_peace", "eat_fish")
            else ("note" if target == "music_vibe" else "")
        )
        self.set_pose(target, hold_seconds=7.5, sparkle=sparkle)

    def on_ai_error(self) -> None:
        self.is_thinking = False
        self.set_pose("shy_sad", hold_seconds=7.0)

    # --- Desktop / AFK / Foreground awareness ---

    def _can_proactive_speak(self) -> bool:
        if (
            self.cfg.quiet_mode
            or self.is_dragging
            or self.is_thinking
            or self.is_chasing
            or self.hidden_for_fullscreen
        ):
            return False
        cooldown = max(3, self.cfg.proactive_cooldown_min) * 60.0
        return (time.monotonic() - self._last_proactive_ts) >= cooldown

    def _mark_proactive(self) -> None:
        self._last_proactive_ts = time.monotonic()

    def on_afk_check(self, idle_seconds: float) -> Reaction | None:
        if self.is_dragging or self.is_thinking or self.is_chasing or self.hidden_for_fullscreen:
            return None
        if not self.is_sleeping and idle_seconds >= 240.0:
            self.is_sleeping = True
            self.is_peeking = False
            self.is_dancing = False
            self.set_pose("sleepy", hold_seconds=0.0, sparkle="zzz")
            if not self.cfg.quiet_mode:
                text, _ = pick_local_line("sleepy_afk", self.cfg.master_title)
                return Reaction(pose="sleepy", bubble_text=text, hold_seconds=5.0, sparkle_mode="zzz")
            return Reaction(pose="sleepy", sparkle_mode="zzz")

        if self.is_sleeping and idle_seconds < 4.0:
            self.is_sleeping = False
            text, mood = pick_local_line("wake_up", self.cfg.master_title)
            self.set_pose(mood, hold_seconds=4.5)
            if not self.cfg.quiet_mode:
                return Reaction(pose=mood, bubble_text=text, hold_seconds=4.5)
            return Reaction(pose=self.get_resting_pose())
        return None

    def on_foreground_update(self, fg: ForegroundInfo | None, music_proc: str | None) -> Reaction | None:
        now = time.monotonic()
        self.music_active = bool(music_proc) or (fg is not None and fg.category == "music")

        if fg is None:
            return None

        if self._was_fullscreen and not fg.is_fullscreen:
            self._was_fullscreen = False
            if self._can_proactive_speak():
                self._mark_proactive()
                text, mood = pick_local_line("app_fullscreen_return", self.cfg.master_title)
                self.set_pose(mood, hold_seconds=5.0)
                return Reaction(pose=mood, bubble_text=text, hold_seconds=5.0, hop=True)
        elif fg.is_fullscreen:
            self._was_fullscreen = True
            return None

        self.current_app_name = fg.process_name.replace(".exe", "")
        if fg.category != self.current_app_category:
            self.current_app_category = fg.category
            self._category_since_ts = now

        if not self.cfg.enable_app_awareness or not self._can_proactive_speak():
            return None

        hour = datetime.now().hour
        minute = datetime.now().minute
        if (hour >= 23 and minute >= 30) or hour <= 4:
            if now - self._last_late_night_ts > 5400:
                self._last_late_night_ts = now
                self._mark_proactive()
                text, mood = pick_local_line("late_night", self.cfg.master_title)
                self.set_pose(mood, hold_seconds=6.0)
                return Reaction(pose=mood, bubble_text=text, hold_seconds=6.0)

        if now - self._category_since_ts >= 25.0:
            event_map = {
                "code": "app_code",
                "browser": "app_browser",
                "music": "app_music",
                "work": "app_work",
            }
            ev = event_map.get(fg.category)
            if not ev and self.music_active:
                ev = "app_music"
            if ev:
                self._mark_proactive()
                text, mood = pick_local_line(ev, self.cfg.master_title)
                sp = "note" if ev == "app_music" else ""
                self.set_pose(mood, hold_seconds=5.5, sparkle=sp)
                return Reaction(pose=mood, bubble_text=text, hold_seconds=5.5, sparkle_mode=sp)
        return None

    def get_ai_desktop_context(self) -> str:
        parts: list[str] = []
        if self.perched_app_name:
            parts.append(f"你现在正坐趴在「{self.perched_app_name}」窗口的顶栏上陪着他")
        if self.current_app_name:
            cat_zh = {
                "code": "写代码/开发",
                "browser": "看网页",
                "music": "听歌",
                "work": "处理文档/聊天",
            }.get(self.current_app_category, "使用电脑")
            parts.append(f"他当前前台窗口是 {self.current_app_name}（大概在{cat_zh}）")
        if self.music_active:
            parts.append("电脑上似乎正放着音乐")
        if self.cfg.fish_fed_count > 0:
            parts.append(f"他一共投喂过你 {self.cfg.fish_fed_count} 根小鱼干")
        return "；".join(parts)
