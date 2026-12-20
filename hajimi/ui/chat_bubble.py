"""Signature cat-ear starry speech bubble, quick summon input bar, and expandable chat drawer."""

from __future__ import annotations

import html
from pathlib import Path
import re

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)


def _draw_four_star(painter: QPainter, cx: float, cy: float, r: float, color: QColor) -> None:
    path = QPainterPath()
    inner = r * 0.32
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
    for p in pts[1:]:
        path.lineTo(p)
    path.closeSubpath()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)


class CatEarBubbleWindow(QWidget):
    """Floating translucent cat-ear speech bubble inspired by Hakimi's >w< doodle."""

    clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._ear_h = 16
        self._pad = 14
        self.setMaximumWidth(312)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(self._pad + 4, self._ear_h + 12, self._pad + 4, self._pad + 2)
        layout.setSpacing(4)

        self._label = QLabel("")
        self._label.setWordWrap(True)
        self._label.setMaximumWidth(268)
        self._label.setMinimumWidth(88)
        self._label.setStyleSheet(
            "QLabel { color: #2D2246; font-family: 'Microsoft YaHei UI', 'Segoe UI'; "
            "font-size: 13px; line-height: 1.45; background: transparent; }"
        )
        layout.addWidget(self._label)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._on_auto_hide)
        self._hovered = False
        self._pinned = False

    def show_message(
        self,
        text: str,
        anchor_pos: QPoint,
        duration_ms: int = 5200,
        pinned: bool = False,
    ) -> None:
        self._pinned = pinned
        self._label.setText(text)
        self._label.adjustSize()
        self.adjustSize()
        self.reposition(anchor_pos)
        if not self.isVisible():
            self.show()
        self.update()
        self._hide_timer.stop()
        if not pinned and duration_ms > 0:
            self._hide_timer.start(duration_ms)

    def reposition(self, anchor_top_center: QPoint) -> None:
        screen = QApplication.screenAt(anchor_top_center) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        bw, bh = self.width(), self.height()
        x = anchor_top_center.x() - bw // 2
        y = anchor_top_center.y() - bh - 10
        if y < geo.top() + 8:
            # Place to the side if Hakimi is near the top of the screen
            y = max(geo.top() + 8, anchor_top_center.y() + 18)
            x = anchor_top_center.x() - bw - 85
            if x < geo.left() + 8:
                x = anchor_top_center.x() + 85
        x = max(geo.left() + 8, min(geo.right() - bw - 8, x))
        y = max(geo.top() + 8, min(geo.bottom() - bh - 8, y))
        self.move(x, y)

    def _on_auto_hide(self) -> None:
        if self._hovered or self._pinned:
            self._hide_timer.start(1800)
        else:
            self.hide()

    def enterEvent(self, event) -> None:
        self._hovered = True
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = self.width(), self.height()
        top = float(self._ear_h)
        rect = QRectF(3.0, top, w - 6.0, h - top - 3.0)

        # Build cat-ear silhouette path seamlessly merged with rounded bubble
        path = QPainterPath()
        r = 16.0
        left_ear_x = min(42.0, rect.width() * 0.24)
        right_ear_x = max(rect.right() - 42.0, rect.right() - rect.width() * 0.24)

        path.moveTo(rect.left() + r, rect.top())
        # Left cat ear
        path.lineTo(rect.left() + left_ear_x - 10, rect.top())
        path.quadTo(rect.left() + left_ear_x - 6, 2.0, rect.left() + left_ear_x + 2, 3.5)
        path.lineTo(rect.left() + left_ear_x + 12, rect.top())
        # Top bridge
        path.lineTo(right_ear_x - 12, rect.top())
        # Right cat ear
        path.lineTo(right_ear_x - 2, 3.5)
        path.quadTo(right_ear_x + 6, 2.0, right_ear_x + 10, rect.top())

        # Rounded body
        path.lineTo(rect.right() - r, rect.top())
        path.quadTo(rect.right(), rect.top(), rect.right(), rect.top() + r)
        path.lineTo(rect.right(), rect.bottom() - r)
        path.quadTo(rect.right(), rect.bottom(), rect.right() - r, rect.bottom())
        path.lineTo(rect.left() + r, rect.bottom())
        path.quadTo(rect.left(), rect.bottom(), rect.left(), rect.bottom() - r)
        path.lineTo(rect.left(), rect.top() + r)
        path.quadTo(rect.left(), rect.top(), rect.left() + r, rect.top())
        path.closeSubpath()

        # Soft dreamy lavender-pearl fill
        bg_grad = QLinearGradient(0, top, w, h)
        bg_grad.setColorAt(0.0, QColor(251, 248, 255, 244))
        bg_grad.setColorAt(1.0, QColor(239, 236, 255, 244))
        p.fillPath(path, bg_grad)

        # Iridescent violet-blue border
        border_grad = QLinearGradient(0, 0, w, h)
        border_grad.setColorAt(0.0, QColor("#7B7CFF"))
        border_grad.setColorAt(0.5, QColor("#B983FF"))
        border_grad.setColorAt(1.0, QColor("#F294D5"))
        p.setPen(QPen(border_grad, 2.0))
        p.drawPath(path)

        # Tiny starry accent at top right corner
        _draw_four_star(p, rect.right() - 12, rect.top() + 12, 5.5, QColor("#9B82FF"))


class QuickInputBar(QWidget):
    """Floating lightweight summon input bar (Alt+Space or double-click Hakimi)."""

    send_requested = Signal(str)
    toggle_drawer_requested = Signal()
    open_settings_requested = Signal()
    disable_click_through_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(360)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        card = QFrame()
        card.setObjectName("QuickCard")
        card.setStyleSheet(
            """
            QFrame#QuickCard {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 rgba(25, 22, 52, 238),
                    stop:1 rgba(43, 33, 76, 238));
                border: 1.5px solid rgba(173, 148, 255, 200);
                border-radius: 18px;
            }
            QLineEdit {
                background: rgba(255, 255, 255, 20);
                color: #F6F3FF;
                border: 1px solid rgba(185, 162, 255, 100);
                border-radius: 12px;
                padding: 7px 12px;
                font-family: 'Microsoft YaHei UI';
                font-size: 13px;
            }
            QLineEdit:focus {
                border: 1.5px solid #C69BFF;
                background: rgba(255, 255, 255, 28);
            }
            QPushButton {
                background: rgba(164, 134, 255, 55);
                color: #F6F3FF;
                border: 1px solid rgba(196, 173, 255, 120);
                border-radius: 11px;
                padding: 6px 10px;
                font-family: 'Microsoft YaHei UI';
                font-size: 12px;
            }
            QPushButton:hover {
                background: rgba(184, 148, 255, 120);
            }
            QPushButton#SendBtn {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #7F7CFF, stop:1 #CF79E8);
                border: none;
                font-weight: bold;
                padding: 6px 14px;
            }
            QPushButton#SendBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #908EFF, stop:1 #DE8EF5);
            }
            """
        )
        row = QHBoxLayout(card)
        row.setContentsMargins(10, 9, 10, 9)
        row.setSpacing(6)

        self._input = QLineEdit()
        self._input.setPlaceholderText("跟哈基米聊两句…（回车发送，Esc 收起）")
        self._input.returnPressed.connect(self._on_send)

        self._send_btn = QPushButton("发送")
        self._send_btn.setObjectName("SendBtn")
        self._send_btn.clicked.connect(self._on_send)

        self._drawer_btn = QPushButton("记录")
        self._drawer_btn.setToolTip("展开/收起完整聊天记录")
        self._drawer_btn.clicked.connect(self.toggle_drawer_requested.emit)

        self._cfg_btn = QPushButton("⚙")
        self._cfg_btn.setToolTip("大模型 API Key 与设置")
        self._cfg_btn.setFixedWidth(32)
        self._cfg_btn.clicked.connect(self.open_settings_requested.emit)

        self._unpass_btn = QPushButton("解除穿透")
        self._unpass_btn.setToolTip("关闭鼠标穿透，恢复点击和拖拽哈基米")
        self._unpass_btn.setStyleSheet(
            "QPushButton { background: rgba(255, 138, 184, 95); border: 1px solid #FFB3D4; font-weight: bold; }"
            "QPushButton:hover { background: rgba(255, 138, 184, 155); }"
        )
        self._unpass_btn.clicked.connect(self.disable_click_through_requested.emit)
        self._unpass_btn.setVisible(False)

        row.addWidget(self._input, 1)
        row.addWidget(self._send_btn)
        row.addWidget(self._unpass_btn)
        row.addWidget(self._drawer_btn)
        row.addWidget(self._cfg_btn)
        outer.addWidget(card)

    def set_click_through_active(self, active: bool) -> None:
        self._unpass_btn.setVisible(active)
        self.setFixedWidth(430 if active else 360)

    def summon_near(self, anchor_bottom_center: QPoint) -> None:
        self.adjustSize()
        screen = QApplication.screenAt(anchor_bottom_center) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        w, h = self.width(), self.height()
        x = anchor_bottom_center.x() - w // 2
        y = anchor_bottom_center.y() + 6
        if y + h > geo.bottom() - 6:
            y = anchor_bottom_center.y() - h - 18
        x = max(geo.left() + 8, min(geo.right() - w - 8, x))
        y = max(geo.top() + 8, min(geo.bottom() - h - 8, y))
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()
        self._input.selectAll()

    def set_busy(self, busy: bool) -> None:
        self._send_btn.setEnabled(not busy)
        self._send_btn.setText("思考中…" if busy else "发送")

    def _on_send(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()
        self.send_requested.emit(text)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)


def _simple_md_to_html(text: str) -> str:
    """Clean lightweight Markdown renderer for chat drawer (code blocks, inline code, bold, italic)."""
    escaped = html.escape(text)
    # Fenced code blocks
    def _code_block(m: re.Match) -> str:
        code = m.group(1).strip("\n")
        return (
            '<pre style="background:#191430; color:#EDE7FF; padding:8px 10px; '
            'border-radius:8px; font-family:Consolas,monospace; font-size:12px; '
            f'white-space:pre-wrap; margin:6px 0;">{code}</pre>'
        )

    escaped = re.sub(r"```[a-zA-Z0-9_+-]*\n?(.*?)```", _code_block, escaped, flags=re.DOTALL)
    escaped = re.sub(
        r"`([^`]+)`",
        r'<code style="background:rgba(160,136,255,0.22); padding:1px 5px; border-radius:4px; font-family:Consolas;">\1</code>',
        escaped,
    )
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"\*([^*]+)\*", r'<i style="color:#CBB8FF;">\1</i>', escaped)
    escaped = escaped.replace("\n", "<br>")
    return escaped


class ChatDrawerWindow(QWidget):
    """Expandable starry chat history panel with Hakimi portrait avatar and Markdown replies."""

    send_requested = Signal(str)
    clear_history_requested = Signal()
    open_settings_requested = Signal()

    def __init__(self, avatar_path: Path | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(400, 490)
        self._drag_offset: QPoint | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        card = QFrame()
        card.setObjectName("DrawerCard")
        card.setStyleSheet(
            """
            QFrame#DrawerCard {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(25, 22, 52, 244),
                    stop:1 rgba(34, 27, 64, 246));
                border: 1.5px solid rgba(176, 150, 255, 195);
                border-radius: 18px;
            }
            QTextBrowser {
                background: rgba(15, 13, 33, 140);
                border: 1px solid rgba(168, 145, 255, 65);
                border-radius: 12px;
                color: #F4F0FF;
                padding: 8px;
                font-family: 'Microsoft YaHei UI';
                font-size: 13px;
            }
            QLineEdit {
                background: rgba(255, 255, 255, 18);
                color: #F6F3FF;
                border: 1px solid rgba(185, 162, 255, 110);
                border-radius: 12px;
                padding: 8px 12px;
                font-family: 'Microsoft YaHei UI';
                font-size: 13px;
            }
            QPushButton {
                background: rgba(164, 134, 255, 48);
                color: #F4F0FF;
                border: 1px solid rgba(196, 173, 255, 90);
                border-radius: 10px;
                padding: 5px 10px;
                font-family: 'Microsoft YaHei UI';
                font-size: 12px;
            }
            QPushButton:hover { background: rgba(184, 148, 255, 110); }
            QPushButton#SendBtn {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #7F7CFF, stop:1 #CF79E8);
                border: none; font-weight: bold; padding: 7px 16px;
            }
            """
        )
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(14, 12, 14, 12)
        vbox.setSpacing(10)

        # Header with Hakimi avatar
        header = QHBoxLayout()
        header.setSpacing(10)
        avatar_lbl = QLabel()
        avatar_lbl.setFixedSize(40, 40)
        if avatar_path and avatar_path.exists():
            pm = QPixmap(str(avatar_path)).scaled(
                40,
                40,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            # Round clip
            rounded = QPixmap(40, 40)
            rounded.fill(Qt.GlobalColor.transparent)
            p = QPainter(rounded)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            clip = QPainterPath()
            clip.addEllipse(0, 0, 40, 40)
            p.setClipPath(clip)
            p.drawPixmap(0, 0, pm)
            p.setPen(QPen(QColor("#C79BFF"), 2))
            p.drawEllipse(1, 1, 38, 38)
            p.end()
            avatar_lbl.setPixmap(rounded)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        name_lbl = QLabel("✦ 哈基米")
        name_lbl.setStyleSheet(
            "color: #F7F2FF; font-size: 15px; font-weight: bold; background: transparent;"
        )
        self._status_lbl = QLabel("在桌面陪着主人喵~")
        self._status_lbl.setStyleSheet(
            "color: #BCA9F2; font-size: 11px; background: transparent;"
        )
        title_col.addWidget(name_lbl)
        title_col.addWidget(self._status_lbl)

        clear_btn = QPushButton("清空")
        clear_btn.setToolTip("清空当前对话记忆")
        clear_btn.clicked.connect(self.clear_history_requested.emit)

        cfg_btn = QPushButton("API设置")
        cfg_btn.clicked.connect(self.open_settings_requested.emit)

        close_btn = QPushButton("✕")
        close_btn.setFixedWidth(28)
        close_btn.clicked.connect(self.hide)

        header.addWidget(avatar_lbl)
        header.addLayout(title_col, 1)
        header.addWidget(clear_btn)
        header.addWidget(cfg_btn)
        header.addWidget(close_btn)
        vbox.addLayout(header)

        self._browser = QTextBrowser()
        self._browser.setOpenExternalLinks(True)
        vbox.addWidget(self._browser, 1)

        input_row = QHBoxLayout()
        input_row.setSpacing(6)
        self._input = QLineEdit()
        self._input.setPlaceholderText("想和哈基米聊什么？")
        self._input.returnPressed.connect(self._on_send)
        self._send_btn = QPushButton("发送")
        self._send_btn.setObjectName("SendBtn")
        self._send_btn.clicked.connect(self._on_send)
        input_row.addWidget(self._input, 1)
        input_row.addWidget(self._send_btn)
        vbox.addLayout(input_row)

        root.addWidget(card)
        self._messages: list[dict[str, str]] = []
        self._streaming_text: str | None = None

    def set_history(self, messages: list[dict[str, str]]) -> None:
        self._messages = list(messages)
        self._streaming_text = None
        self._render()

    def set_streaming(self, partial_text: str | None) -> None:
        self._streaming_text = partial_text
        self._status_lbl.setText("星芒思考中…" if partial_text is not None else "在桌面陪着主人喵~")
        self._send_btn.setEnabled(partial_text is None)
        self._render()

    def _render(self) -> None:
        blocks: list[str] = []
        if not self._messages and self._streaming_text is None:
            blocks.append(
                '<div style="color:#B9A8E8; text-align:center; padding:26px 12px;">'
                "✦ 哈基米正在桌边待命喵~<br><span style='font-size:11px;'>按快捷键或直接在下方输入框说话就能随时开聊</span></div>"
            )
        for msg in self._messages:
            role = msg.get("role")
            body = _simple_md_to_html(msg.get("content", ""))
            if role == "user":
                blocks.append(
                    '<div style="margin:8px 0 8px 36px; text-align:right;">'
                    '<div style="display:inline-block; text-align:left; background:rgba(130,118,255,0.42); '
                    'border:1px solid rgba(176,162,255,0.45); border-radius:12px; padding:8px 11px; color:#FFFFFF;">'
                    f"{body}</div></div>"
                )
            else:
                blocks.append(
                    '<div style="margin:8px 30px 8px 0;">'
                    '<div style="color:#E7B6FF; font-size:11px; margin-bottom:2px;">✦ 哈基米</div>'
                    '<div style="background:rgba(255,255,255,0.08); border:1px solid rgba(206,168,255,0.28); '
                    'border-radius:12px; padding:8px 11px; color:#F5F0FF;">'
                    f"{body}</div></div>"
                )
        if self._streaming_text is not None:
            body = _simple_md_to_html(self._streaming_text or "…")
            blocks.append(
                '<div style="margin:8px 30px 8px 0;">'
                '<div style="color:#E7B6FF; font-size:11px; margin-bottom:2px;">✦ 哈基米</div>'
                '<div style="background:rgba(255,255,255,0.10); border:1px solid rgba(226,178,255,0.5); '
                'border-radius:12px; padding:8px 11px; color:#F5F0FF;">'
                f"{body} ✦</div></div>"
            )
        self._browser.setHtml("".join(blocks))
        sb = self._browser.verticalScrollBar()
        sb.setValue(sb.maximum())

    def open_near(self, pet_rect_top_left: QPoint, pet_width: int) -> None:
        screen = QApplication.screenAt(pet_rect_top_left) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        w, h = self.width(), self.height()
        # Prefer opening to the left of Hakimi so we don't block her
        x = pet_rect_top_left.x() - w - 12
        if x < geo.left() + 8:
            x = pet_rect_top_left.x() + pet_width + 12
        y = max(geo.top() + 12, min(geo.bottom() - h - 12, pet_rect_top_left.y() - 60))
        x = max(geo.left() + 8, min(geo.right() - w - 8, x))
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()

    def _on_send(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()
        self.send_requested.emit(text)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)


class HoverActionDock(QWidget):
    """Sleek translucent mini quick-action pill appearing gently beside Hakimi on hover."""

    chat_clicked = Signal()
    feed_clicked = Signal()
    chase_clicked = Signal()
    dance_clicked = Signal()
    compliment_clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._hovered = False
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._try_hide)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        pill = QFrame()
        pill.setObjectName("DockPill")
        pill.setStyleSheet(
            """
            QFrame#DockPill {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 rgba(28, 23, 58, 228),
                    stop:1 rgba(48, 34, 82, 228));
                border: 1.5px solid rgba(186, 160, 255, 195);
                border-radius: 17px;
            }
            QPushButton {
                background: transparent;
                color: #F6F1FF;
                border: none;
                border-radius: 12px;
                padding: 4px 8px;
                font-family: 'Microsoft YaHei UI', 'Segoe UI Emoji';
                font-size: 13px;
            }
            QPushButton:hover {
                background: rgba(182, 148, 255, 125);
            }
            """
        )
        row = QHBoxLayout(pill)
        row.setContentsMargins(7, 4, 7, 4)
        row.setSpacing(3)

        self._btn_chat = QPushButton("💬")
        self._btn_chat.setToolTip("聊两句 (Alt+Space)")
        self._btn_chat.clicked.connect(self.chat_clicked.emit)

        self._btn_feed = QPushButton("🐟")
        self._btn_feed.setToolTip("投喂香脆小鱼干 (+5 亲密度)")
        self._btn_feed.clicked.connect(self.feed_clicked.emit)

        self._btn_chase = QPushButton("✨")
        self._btn_chase.setToolTip("星光逗猫棒（追着你的鼠标跑！）")
        self._btn_chase.clicked.connect(self.chase_clicked.emit)

        self._btn_dance = QPushButton("♪")
        self._btn_dance.setToolTip("听歌起舞 / 休息")
        self._btn_dance.clicked.connect(self.dance_clicked.emit)

        self._btn_praise = QPushButton("❤")
        self._btn_praise.setToolTip("夸夸哈基米")
        self._btn_praise.clicked.connect(self.compliment_clicked.emit)

        for b in (self._btn_chat, self._btn_feed, self._btn_chase, self._btn_dance, self._btn_praise):
            row.addWidget(b)
        outer.addWidget(pill)
        self.adjustSize()

    def set_affection_tooltip(self, badge: str) -> None:
        self._btn_praise.setToolTip(f"夸夸哈基米 · 当前亲密度：{badge}")

    def show_near(self, anchor_bottom_center: QPoint) -> None:
        self._hide_timer.stop()
        self.adjustSize()
        screen = QApplication.screenAt(anchor_bottom_center) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        w, h = self.width(), self.height()
        x = anchor_bottom_center.x() - w // 2
        y = anchor_bottom_center.y() - h - 2
        x = max(geo.left() + 8, min(geo.right() - w - 8, x))
        y = max(geo.top() + 8, min(geo.bottom() - h - 4, y))
        self.move(x, y)
        if not self.isVisible():
            self.show()

    def schedule_hide(self, delay_ms: int = 900) -> None:
        self._hide_timer.start(delay_ms)

    def _try_hide(self) -> None:
        if not self._hovered:
            self.hide()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.schedule_hide(650)
        super().leaveEvent(event)


class StarLaserDot(QWidget):
    """Tiny click-through glowing star dot that follows the cursor during Cat Chase mode."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(36, 36)
        self._phase = 0.0

    def follow(self, pos: QPoint, phase: float) -> None:
        self._phase = phase
        self.move(pos.x() - 18, pos.y() - 18)
        if not self.isVisible():
            self.show()
        self.update()

    def paintEvent(self, event) -> None:
        import math

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pulse = 1.0 + 0.18 * math.sin(self._phase * 8.0)
        # Soft outer glow
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 165, 225, 85))
        r_out = 13.0 * pulse
        p.drawEllipse(QPointF(18, 18), r_out, r_out)
        # Sparkling iridescent 4-point star
        _draw_four_star(p, 18.0, 18.0, 10.5 * pulse, QColor("#FFE89A"))
        _draw_four_star(p, 18.0, 18.0, 6.0 * pulse, QColor("#FFFFFF"))

