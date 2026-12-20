"""System tray icon and rich interactive right-click context menu."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtGui import QAction, QIcon, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from core.config_store import AppConfig, get_affection_info


def _styled_menu(parent=None) -> QMenu:
    menu = QMenu(parent)
    menu.setStyleSheet(
        """
        QMenu {
            background-color: #1F1B3D;
            color: #F4EFFF;
            border: 1.5px solid rgba(182, 156, 255, 170);
            border-radius: 10px;
            padding: 6px;
            font-family: 'Microsoft YaHei UI';
            font-size: 13px;
        }
        QMenu::item {
            padding: 6px 22px 6px 14px;
            border-radius: 6px;
        }
        QMenu::item:selected {
            background-color: rgba(145, 128, 255, 130);
            color: #FFFFFF;
        }
        QMenu::item:disabled {
            color: #D4B8FF;
            font-weight: bold;
        }
        QMenu::separator {
            height: 1px;
            background: rgba(182, 156, 255, 55);
            margin: 5px 8px;
        }
        """
    )
    return menu


class HakimiTrayController:
    """Builds and synchronizes both the system tray menu and right-click pet menu."""

    def __init__(
        self,
        cfg: AppConfig,
        avatar_path: Path,
        on_summon_chat: Callable[[], None],
        on_toggle_drawer: Callable[[], None],
        on_feed_fish: Callable[[], None],
        on_start_chase: Callable[[], None],
        on_toggle_dance: Callable[[], None],
        on_compliment: Callable[[], None],
        on_set_reminder: Callable[[int, str], None],
        on_toggle_visible: Callable[[], None],
        on_toggle_quiet: Callable[[bool], None],
        on_toggle_click_through: Callable[[bool], None],
        on_toggle_lock: Callable[[bool], None],
        on_peek_edge: Callable[[], None],
        on_return_taskbar: Callable[[], None],
        on_open_settings: Callable[[], None],
        on_quit: Callable[[], None],
        parent=None,
    ) -> None:
        self.cfg = cfg
        self._cb = {
            "summon": on_summon_chat,
            "drawer": on_toggle_drawer,
            "feed": on_feed_fish,
            "chase": on_start_chase,
            "dance": on_toggle_dance,
            "compliment": on_compliment,
            "reminder": on_set_reminder,
            "visible": on_toggle_visible,
            "quiet": on_toggle_quiet,
            "click_through": on_toggle_click_through,
            "lock": on_toggle_lock,
            "peek": on_peek_edge,
            "taskbar": on_return_taskbar,
            "settings": on_open_settings,
            "quit": on_quit,
        }

        icon = QIcon(QPixmap(str(avatar_path))) if avatar_path.exists() else QIcon()
        self.tray = QSystemTrayIcon(icon, parent)
        self.tray.setToolTip("✦ 哈基米桌宠（双击召唤聊天 / 右键设置）")
        self.tray.activated.connect(self._on_tray_activated)

        self._tray_menu = self.build_menu(parent)
        self.tray.setContextMenu(self._tray_menu)
        self.tray.show()

    def build_menu(self, parent=None) -> QMenu:
        menu = _styled_menu(parent)

        lv, title, nxt = get_affection_info(self.cfg.affection_points)
        bond_txt = (
            f"✦ Lv.{lv} {title}（亲密度 {self.cfg.affection_points}）"
            if lv >= 4
            else f"✦ Lv.{lv} {title}（{self.cfg.affection_points}/{nxt}）"
        )
        act_bond = QAction(bond_txt, menu)
        act_bond.setEnabled(False)
        menu.addAction(act_bond)
        menu.addSeparator()

        act_chat = QAction(f"💬 召唤哈基米聊天 ({self.cfg.hotkey_mod}+{self.cfg.hotkey_key})", menu)
        act_chat.triggered.connect(self._cb["summon"])
        menu.addAction(act_chat)

        act_drawer = QAction("📖 展开 / 收起聊天记录", menu)
        act_drawer.triggered.connect(self._cb["drawer"])
        menu.addAction(act_drawer)

        menu.addSeparator()

        # Lively interactive toys!
        act_feed = QAction("🐟 投喂香脆小鱼干", menu)
        act_feed.triggered.connect(self._cb["feed"])
        menu.addAction(act_feed)

        act_chase = QAction("✨ 星光逗猫棒（追光标玩）", menu)
        act_chase.triggered.connect(self._cb["chase"])
        menu.addAction(act_chase)

        act_dance = QAction("♪ 听歌起舞 / 歇一会儿", menu)
        act_dance.triggered.connect(self._cb["dance"])
        menu.addAction(act_dance)

        act_praise = QAction("❤ 夸夸哈基米", menu)
        act_praise.triggered.connect(self._cb["compliment"])
        menu.addAction(act_praise)

        rem_menu = _styled_menu(menu)
        rem_menu.setTitle("⏰ 让哈基米定时提醒我")
        for mins, label in (
            (15, "喝口水歇歇眼"),
            (25, "番茄钟到点休息"),
            (45, "起身伸懒腰活动一下"),
        ):
            a = QAction(f"{mins} 分钟后 · {label}", rem_menu)
            a.triggered.connect(lambda _=False, m=mins, lb=label: self._cb["reminder"](m, lb))
            rem_menu.addAction(a)
        menu.addMenu(rem_menu)

        menu.addSeparator()

        act_peek = QAction("扒屏幕边缘偷看", menu)
        act_peek.triggered.connect(self._cb["peek"])
        menu.addAction(act_peek)

        act_home = QAction("回到任务栏待机", menu)
        act_home.triggered.connect(self._cb["taskbar"])
        menu.addAction(act_home)

        menu.addSeparator()

        act_quiet = QAction("专注勿扰（不主动冒泡）", menu)
        act_quiet.setCheckable(True)
        act_quiet.setChecked(self.cfg.quiet_mode)
        act_quiet.toggled.connect(self._cb["quiet"])
        menu.addAction(act_quiet)

        act_pass = QAction("鼠标穿透（防误触，从托盘/Alt+Space恢复）", menu)
        act_pass.setCheckable(True)
        act_pass.setChecked(self.cfg.click_through)
        act_pass.toggled.connect(self._cb["click_through"])
        menu.addAction(act_pass)

        act_lock = QAction("固定位置（不乱跑）", menu)
        act_lock.setCheckable(True)
        act_lock.setChecked(self.cfg.lock_position)
        act_lock.toggled.connect(self._cb["lock"])
        menu.addAction(act_lock)

        act_vis = QAction("隐藏 / 显示哈基米", menu)
        act_vis.triggered.connect(self._cb["visible"])
        menu.addAction(act_vis)

        menu.addSeparator()

        act_cfg = QAction("⚙ API Key 与桌宠设置…", menu)
        act_cfg.triggered.connect(self._cb["settings"])
        menu.addAction(act_cfg)

        act_quit = QAction("退出哈基米", menu)
        act_quit.triggered.connect(self._cb["quit"])
        menu.addAction(act_quit)

        return menu

    def refresh_tray_menu(self) -> None:
        self._tray_menu = self.build_menu(self.tray.parent())
        self.tray.setContextMenu(self._tray_menu)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._cb["summon"]()
