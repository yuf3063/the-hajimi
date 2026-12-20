"""Ultra-simple 3-step BYOK API Key setup, desktop behavior toggles, and memory book editor."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.config_store import AppConfig, PROVIDER_PRESETS, get_preset
from core.llm_client import ConnectionTestWorker


class SettingsDialog(QDialog):
    """Clean starry dialog: Tab 1 = 3-step API Key setup, Tab 2 = Desktop & Hotkey, Tab 3 = Persona & Memory."""

    config_saved = Signal()

    def __init__(self, cfg: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self._test_worker: ConnectionTestWorker | None = None

        self.setWindowTitle("✦ 哈基米设置")
        self.setMinimumSize(500, 490)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #1A1734;
                color: #F3EEFF;
                font-family: 'Microsoft YaHei UI', 'Segoe UI';
                font-size: 13px;
            }
            QTabWidget::pane {
                border: 1px solid rgba(173, 148, 255, 90);
                border-radius: 12px;
                background: rgba(31, 26, 62, 220);
                padding: 8px;
            }
            QTabBar::tab {
                background: rgba(255, 255, 255, 14);
                color: #C4B5EC;
                padding: 8px 18px;
                border-top-left-radius: 10px;
                border-top-right-radius: 10px;
                margin-right: 4px;
            }
            QTabBar::tab:selected {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6E6CE8, stop:1 #B36AD9);
                color: #FFFFFF;
                font-weight: bold;
            }
            QLineEdit, QComboBox, QTextEdit, QListWidget, QSpinBox {
                background: rgba(15, 13, 32, 200);
                color: #F6F3FF;
                border: 1px solid rgba(173, 148, 255, 110);
                border-radius: 8px;
                padding: 6px 10px;
            }
            QLineEdit:focus, QComboBox:focus, QTextEdit:focus {
                border: 1.5px solid #C69BFF;
            }
            QComboBox QAbstractItemView {
                background-color: #211C42;
                color: #F6F3FF;
                selection-background-color: #6E6CE8;
            }
            QCheckBox { spacing: 8px; color: #EFEAFF; }
            QPushButton {
                background: rgba(164, 134, 255, 55);
                color: #F7F4FF;
                border: 1px solid rgba(196, 173, 255, 110);
                border-radius: 9px;
                padding: 7px 14px;
            }
            QPushButton:hover { background: rgba(184, 148, 255, 120); }
            QPushButton#PrimaryBtn {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7F7CFF, stop:1 #CF79E8);
                border: none;
                font-weight: bold;
                padding: 8px 20px;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        tabs = QTabWidget()
        tabs.addTab(self._build_api_tab(), "✦ 大模型接入（极简3步）")
        tabs.addTab(self._build_desktop_tab(), "桌面与快捷键")
        tabs.addTab(self._build_persona_tab(), "人设与记忆本")
        root.addWidget(tabs, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("保存并生效")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._on_save)
        bottom.addWidget(cancel_btn)
        bottom.addWidget(save_btn)
        root.addLayout(bottom)

    # --- Tab 1: Ultra-simple 3-step BYOK setup ---

    def _build_api_tab(self) -> QWidget:
        w = QWidget()
        vbox = QVBoxLayout(w)
        vbox.setSpacing(12)

        tip = QLabel(
            "只需 3 步就能让哈基米开口聊天：<b>① 选服务商 → ② 粘贴你的 API Key → ③ 点测试连接</b>。<br>"
            "<span style='color:#B8A8E8; font-size:12px;'>Key 仅用 Windows 本地加密保存在你的电脑，绝不经过第三方中转。</span>"
        )
        tip.setWordWrap(True)
        vbox.addWidget(tip)

        form = QFormLayout()
        form.setSpacing(10)

        self._provider_combo = QComboBox()
        current_idx = 0
        for idx, preset in enumerate(PROVIDER_PRESETS):
            self._provider_combo.addItem(preset.label, preset.id)
            if preset.id == self.cfg.provider:
                current_idx = idx
        self._provider_combo.setCurrentIndex(current_idx)
        self._provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow("① 选择服务商：", self._provider_combo)

        key_row = QHBoxLayout()
        self._key_edit = QLineEdit(self.cfg.api_key)
        self._key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._key_edit.setPlaceholderText(get_preset(self.cfg.provider).key_hint)
        self._toggle_key_btn = QPushButton("显示")
        self._toggle_key_btn.setFixedWidth(56)
        self._toggle_key_btn.clicked.connect(self._toggle_key_visibility)
        key_row.addWidget(self._key_edit, 1)
        key_row.addWidget(self._toggle_key_btn)
        form.addRow("② 粘贴 API Key：", key_row)

        self._model_combo = QComboBox()
        self._model_combo.setEditable(True)
        self._populate_models(self.cfg.provider, self.cfg.model)
        form.addRow("模型名称：", self._model_combo)

        # Collapsible advanced section (Base URL + temperature)
        self._adv_toggle = QCheckBox("展开高级接口地址（Base URL，一般不用改）")
        self._adv_toggle.setChecked(self.cfg.provider == "custom")
        self._adv_box = QFrame()
        adv_form = QFormLayout(self._adv_box)
        adv_form.setContentsMargins(0, 4, 0, 0)
        self._url_edit = QLineEdit(self.cfg.base_url)
        adv_form.addRow("Base URL：", self._url_edit)
        self._adv_box.setVisible(self._adv_toggle.isChecked())
        self._adv_toggle.toggled.connect(self._adv_box.setVisible)

        vbox.addLayout(form)
        vbox.addWidget(self._adv_toggle)
        vbox.addWidget(self._adv_box)

        # Step 3: Test button + live feedback
        test_row = QHBoxLayout()
        self._test_btn = QPushButton("③ 测试连接")
        self._test_btn.clicked.connect(self._on_test_connection)
        self._test_status = QLabel("")
        self._test_status.setWordWrap(True)
        test_row.addWidget(self._test_btn)
        test_row.addWidget(self._test_status, 1)
        vbox.addLayout(test_row)
        vbox.addStretch(1)
        return w

    def _populate_models(self, provider_id: str, selected_model: str | None = None) -> None:
        preset = get_preset(provider_id)
        self._model_combo.clear()
        for m in preset.models:
            self._model_combo.addItem(m)
        target = selected_model or preset.default_model
        self._model_combo.setCurrentText(target)

    def _on_provider_changed(self) -> None:
        pid = self._provider_combo.currentData()
        preset = get_preset(pid)
        self._url_edit.setText(preset.base_url)
        self._key_edit.setPlaceholderText(preset.key_hint)
        self._populate_models(pid, preset.default_model)
        if pid == "custom":
            self._adv_toggle.setChecked(True)
        self._test_status.setText("")

    def _toggle_key_visibility(self) -> None:
        hidden = self._key_edit.echoMode() == QLineEdit.EchoMode.Password
        self._key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password
        )
        self._toggle_key_btn.setText("隐藏" if hidden else "显示")

    def _on_test_connection(self) -> None:
        if self._test_worker and self._test_worker.isRunning():
            return
        self._test_btn.setEnabled(False)
        self._test_status.setStyleSheet("color: #CBB8FF;")
        self._test_status.setText("正在连接星海接口…")
        self._test_worker = ConnectionTestWorker(
            base_url=self._url_edit.text().strip(),
            api_key=self._key_edit.text().strip(),
            model=self._model_combo.currentText().strip(),
            provider=self._provider_combo.currentData(),
            parent=self,
        )
        self._test_worker.result_ready.connect(self._on_test_done)
        self._test_worker.start()

    def _on_test_done(self, ok: bool, msg: str) -> None:
        self._test_btn.setEnabled(True)
        self._test_status.setStyleSheet("color: #7EF0B8;" if ok else "color: #FF9EB5;")
        self._test_status.setText(msg)

    # --- Tab 2: Desktop interaction & hotkey ---

    def _build_desktop_tab(self) -> QWidget:
        w = QWidget()
        vbox = QVBoxLayout(w)
        vbox.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        # Size slider
        size_row = QHBoxLayout()
        self._size_slider = QSlider(Qt.Orientation.Horizontal)
        self._size_slider.setRange(220, 480)
        self._size_slider.setValue(self.cfg.pet_height)
        self._size_val_lbl = QLabel(f"{self.cfg.pet_height} px")
        self._size_slider.valueChanged.connect(lambda v: self._size_val_lbl.setText(f"{v} px"))
        size_row.addWidget(self._size_slider, 1)
        size_row.addWidget(self._size_val_lbl)
        form.addRow("哈基米身高：", size_row)

        # Global hotkey
        hk_row = QHBoxLayout()
        self._hk_mod = QComboBox()
        self._hk_mod.addItems(["Alt", "Ctrl+Alt", "Ctrl+Shift", "Alt+Shift"])
        self._hk_mod.setCurrentText(self.cfg.hotkey_mod)
        self._hk_key = QComboBox()
        self._hk_key.addItems(["Space", "H", "K", "M", "J", "F1", "F2", "F3", "F4"])
        self._hk_key.setCurrentText(self.cfg.hotkey_key)
        hk_row.addWidget(self._hk_mod)
        hk_row.addWidget(QLabel("+"))
        hk_row.addWidget(self._hk_key)
        hk_row.addStretch(1)
        form.addRow("召唤聊天快捷键：", hk_row)

        self._cooldown_spin = QSpinBox()
        self._cooldown_spin.setRange(3, 120)
        self._cooldown_spin.setValue(self.cfg.proactive_cooldown_min)
        self._cooldown_spin.setSuffix(" 分钟")
        form.addRow("主动冒泡最短间隔：", self._cooldown_spin)

        vbox.addLayout(form)

        self._chk_perch = QCheckBox("允许拖拽吸附到软件窗口顶栏（窗口移动时自动跟随）")
        self._chk_perch.setChecked(self.cfg.enable_window_perch)
        self._chk_app = QCheckBox("开启前台软件与音乐轻感知（纯本地台词，不消耗 API）")
        self._chk_app.setChecked(self.cfg.enable_app_awareness)
        self._chk_ai_ctx = QCheckBox("主动聊天时把当前软件类型悄悄告诉哈基米（不截屏、不读文件内容）")
        self._chk_ai_ctx.setChecked(self.cfg.share_app_context_with_ai)
        self._chk_fs = QCheckBox("检测到全屏游戏/全屏看视频时自动隐藏避让")
        self._chk_fs.setChecked(self.cfg.auto_hide_fullscreen)
        self._chk_roam = QCheckBox("允许哈基米偶尔在桌边自由迈步巡逻 / 伸懒腰 / 偷看")
        self._chk_roam.setChecked(self.cfg.enable_free_roam)
        self._chk_motion = QCheckBox("开启类 Live2D 柔动效果（自然眨眼、发梢微风摇曳、头部跟光标）")
        self._chk_motion.setChecked(self.cfg.enable_live_motion)
        self._chk_dock = QCheckBox("鼠标停在哈基米身上时，在脚边浮出快捷互动小条（投喂/逗猫/跳舞）")
        self._chk_dock.setChecked(self.cfg.enable_hover_dock)
        self._chk_quiet = QCheckBox("专注勿扰模式（不主动冒泡，仅在你找她时回应）")
        self._chk_quiet.setChecked(self.cfg.quiet_mode)
        self._chk_pass = QCheckBox("鼠标穿透模式（开启后点不到本体，可从右下角托盘或 Alt+Space 解除）")
        self._chk_pass.setChecked(self.cfg.click_through)

        for chk in (
            self._chk_perch,
            self._chk_app,
            self._chk_ai_ctx,
            self._chk_fs,
            self._chk_roam,
            self._chk_motion,
            self._chk_dock,
            self._chk_quiet,
            self._chk_pass,
        ):
            vbox.addWidget(chk)
        vbox.addStretch(1)
        return w

    # --- Tab 3: Persona & Memory Book ---

    def _build_persona_tab(self) -> QWidget:
        w = QWidget()
        vbox = QVBoxLayout(w)
        vbox.setSpacing(10)

        form = QFormLayout()
        self._title_edit = QLineEdit(self.cfg.master_title)
        self._title_edit.setPlaceholderText("默认：主人")
        form.addRow("她对你的称呼：", self._title_edit)
        vbox.addLayout(form)

        vbox.addWidget(QLabel("补充性格/习惯提示（可选，会融合进哈基米人设）："))
        self._extra_edit = QTextEdit(self.cfg.extra_persona_note)
        self._extra_edit.setMaximumHeight(78)
        self._extra_edit.setPlaceholderText("例如：我平时写 Python 代码比较多，喜欢半夜听纯音乐…")
        vbox.addWidget(self._extra_edit)

        vbox.addWidget(QLabel("哈基米的轻量记忆本（随时增删，完全透明可控）："))
        self._mem_list = QListWidget()
        for item in self.cfg.memories:
            self._mem_list.addItem(item)
        vbox.addWidget(self._mem_list, 1)

        mem_row = QHBoxLayout()
        self._mem_input = QLineEdit()
        self._mem_input.setPlaceholderText("加一条想让她记住的事，如：我最爱喝冰美式")
        add_btn = QPushButton("记住")
        add_btn.clicked.connect(self._add_memory)
        del_btn = QPushButton("删掉选中")
        del_btn.clicked.connect(self._del_memory)
        mem_row.addWidget(self._mem_input, 1)
        mem_row.addWidget(add_btn)
        mem_row.addWidget(del_btn)
        vbox.addLayout(mem_row)
        return w

    def _add_memory(self) -> None:
        txt = self._mem_input.text().strip()
        if txt:
            self._mem_list.addItem(txt)
            self._mem_input.clear()

    def _del_memory(self) -> None:
        row = self._mem_list.currentRow()
        if row >= 0:
            self._mem_list.takeItem(row)

    def _on_save(self) -> None:
        self.cfg.provider = self._provider_combo.currentData()
        self.cfg.base_url = self._url_edit.text().strip() or get_preset(self.cfg.provider).base_url
        self.cfg.model = self._model_combo.currentText().strip() or get_preset(self.cfg.provider).default_model
        self.cfg.api_key = self._key_edit.text().strip()

        self.cfg.pet_height = self._size_slider.value()
        self.cfg.hotkey_mod = self._hk_mod.currentText()
        self.cfg.hotkey_key = self._hk_key.currentText()
        self.cfg.proactive_cooldown_min = self._cooldown_spin.value()

        self.cfg.enable_window_perch = self._chk_perch.isChecked()
        self.cfg.enable_app_awareness = self._chk_app.isChecked()
        self.cfg.share_app_context_with_ai = self._chk_ai_ctx.isChecked()
        self.cfg.auto_hide_fullscreen = self._chk_fs.isChecked()
        self.cfg.enable_free_roam = self._chk_roam.isChecked()
        self.cfg.enable_live_motion = self._chk_motion.isChecked()
        self.cfg.enable_hover_dock = self._chk_dock.isChecked()
        self.cfg.quiet_mode = self._chk_quiet.isChecked()
        self.cfg.click_through = self._chk_pass.isChecked()

        self.cfg.master_title = self._title_edit.text().strip() or "主人"
        self.cfg.extra_persona_note = self._extra_edit.toPlainText().strip()
        self.cfg.memories = [
            self._mem_list.item(i).text().strip()
            for i in range(self._mem_list.count())
            if self._mem_list.item(i).text().strip()
        ]
        self.config_saved.emit()
        self.accept()
