"""Hakimi Windows Desktop Pet — Entry point (with smooth non-blocking v2 sprite sync)."""

from __future__ import annotations

import sys

from PySide6.QtCore import QLockFile, Qt, QThread, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QVBoxLayout, QWidget

from core.config_store import DATA_DIR, PROJECT_ROOT, load_config
from core.win_desktop import GlobalHotkeyFilter
from tools import process_sprites
from ui.pet_window import HakimiPetWindow


class _SpriteSyncWorker(QThread):
    done = Signal(str)

    def run(self) -> None:
        try:
            process_sprites.main()
            self.done.emit("")
        except Exception as exc:
            self.done.emit(str(exc))


class _SyncToast(QWidget):
    """Cute starry progress toast shown for a few seconds only on first v2 sprite sync."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background: rgba(27, 22, 56, 240); border: 1.5px solid #B994FF; "
            "border-radius: 16px; padding: 14px 20px; }"
            "QLabel { color: #F5F0FF; font-family: 'Microsoft YaHei UI'; font-size: 13px; background: transparent; }"
        )
        box = QVBoxLayout(card)
        lbl = QLabel("✦ 哈基米正在换上全新 20 套精致立绘与柔动引擎，请稍等几秒喵~")
        box.addWidget(lbl)
        outer.addWidget(card)
        self.adjustSize()
        geo = QApplication.primaryScreen().availableGeometry()
        self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("HakimiPet")
    app.setQuitOnLastWindowClosed(False)

    # Prevent duplicate instances running at the same time
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(DATA_DIR / "hakimi.lock"))
    lock.setStaleLockTime(10000)
    if not lock.tryLock(100):
        print("Hakimi is already running.")
        return 0

    holder: dict[str, object] = {}

    def _launch_pet() -> None:
        sprites_dir = PROJECT_ROOT / "assets" / "sprites"
        avatar_path = sprites_dir / "avatar.png"
        if avatar_path.exists():
            app.setWindowIcon(QIcon(str(avatar_path)))

        cfg = load_config()
        pet = HakimiPetWindow(cfg=cfg, sprites_dir=sprites_dir)

        hotkey_filter = GlobalHotkeyFilter(on_triggered=pet.summon_quick_chat)
        app.installNativeEventFilter(hotkey_filter)
        hotkey_filter.register(cfg.hotkey_mod, cfg.hotkey_key)
        pet.hotkey_rebind_requested.connect(hotkey_filter.register)

        app.aboutToQuit.connect(hotkey_filter.unregister)
        app.aboutToQuit.connect(lock.unlock)

        holder["pet"] = pet
        holder["hotkey"] = hotkey_filter
        pet.show()

    if process_sprites.needs_rebuild():
        toast = _SyncToast()
        toast.show()
        worker = _SpriteSyncWorker()
        holder["toast"] = toast
        holder["worker"] = worker

        def _on_sync_done(err: str) -> None:
            if err:
                print(f"Sprite auto-sync warning: {err}")
            toast.close()
            holder.pop("toast", None)
            _launch_pet()

        worker.done.connect(_on_sync_done)
        worker.start()
    else:
        _launch_pet()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
