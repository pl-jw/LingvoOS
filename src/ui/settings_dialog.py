"""
Диалог настроек LingvoOS — 3 таба, live-apply (без OK/Cancel).

ОБУЧЕНИЕ:
- QTabWidget — стандартный контейнер с табами; addTab(widget, label).
- QButtonGroup делает группу QRadioButton эксклюзивной (setExclusive по умолчанию True).
- QFormLayout — двухколоночный layout «Лейбл: виджет», удобно для форм.
- Live-apply: каждый виджет → app_settings.<f>=…, .save(), сайд-эффект (popup/sel_capture).
- QDialog с parent=None → независимое окно (мы не модальный, открываем .show()).
"""
from typing import Callable

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QTabWidget, QWidget, QRadioButton, QButtonGroup,
    QCheckBox, QSpinBox, QComboBox, QPushButton, QLabel,
)
from PyQt6.QtCore import Qt

from src.core.app_settings import HOTKEYS, CLOSE_TIMEOUTS
from src.core.autostart import set_autostart, is_autostart_enabled


class SettingsDialog(QDialog):
    """Окно настроек LingvoOS с тремя табами (Захват, Внешний вид, Запуск)."""

    def __init__(
        self,
        app_settings,
        *,
        popup,
        sel_capture,
        on_hotkey_change: Callable[[str], None],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки LingvoOS")
        self.setMinimumWidth(460)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        self._settings = app_settings
        self._popup = popup
        self._sel_capture = sel_capture
        self._on_hotkey_change = on_hotkey_change

        tabs = QTabWidget()
        tabs.addTab(self._build_capture_tab(), "Захват")
        tabs.addTab(self._build_appearance_tab(), "Внешний вид")
        tabs.addTab(self._build_startup_tab(), "Запуск")

        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(self.close)

        root = QVBoxLayout(self)
        root.addWidget(tabs)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close_btn)
        root.addLayout(row)

    # ---------- Таб 1: Захват ----------
    def _build_capture_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        # Горячая клавиша
        hk_group = QGroupBox("Горячая клавиша")
        hk_layout = QVBoxLayout(hk_group)
        self._hotkey_radios: dict[str, QRadioButton] = {}
        self._hotkey_group = QButtonGroup(hk_group)
        for hk_id, hk_label in HOTKEYS:
            rb = QRadioButton(hk_label)
            rb.setChecked(hk_id == self._settings.hotkey)
            self._hotkey_radios[hk_id] = rb
            self._hotkey_group.addButton(rb)
            hk_layout.addWidget(rb)
            rb.toggled.connect(
                lambda checked, hk=hk_id: checked and self._on_hotkey_set(hk)
            )
        layout.addWidget(hk_group)

        # Авто-перевод выделения
        sel_group = QGroupBox("Авто-перевод выделения")
        sel_layout = QFormLayout(sel_group)
        self._sel_toggle = QCheckBox("Переводить выделение (Space + drag)")
        self._sel_toggle.setChecked(self._settings.selection_translate)
        self._sel_toggle.toggled.connect(self._on_sel_toggled)
        sel_layout.addRow(self._sel_toggle)

        self._min_len_spin = QSpinBox()
        self._min_len_spin.setRange(1, 100)
        self._min_len_spin.setValue(self._settings.selection_min_len)
        self._min_len_spin.valueChanged.connect(self._on_min_len_changed)
        sel_layout.addRow("Мин. длина (символов):", self._min_len_spin)

        self._cooldown_spin = QSpinBox()
        self._cooldown_spin.setRange(0, 5000)
        self._cooldown_spin.setSingleStep(50)
        self._cooldown_spin.setSuffix(" мс")
        self._cooldown_spin.setValue(self._settings.selection_cooldown_ms)
        self._cooldown_spin.valueChanged.connect(self._on_cooldown_changed)
        sel_layout.addRow("Задержка повтора:", self._cooldown_spin)

        layout.addWidget(sel_group)

        # Popup
        popup_group = QGroupBox("Popup")
        popup_layout = QFormLayout(popup_group)
        self._close_combo = QComboBox()
        for value, label in CLOSE_TIMEOUTS:
            self._close_combo.addItem(label, userData=value)
        for i in range(self._close_combo.count()):
            if self._close_combo.itemData(i) == self._settings.popup_close_timeout:
                self._close_combo.setCurrentIndex(i)
                break
        self._close_combo.currentIndexChanged.connect(self._on_close_changed)
        popup_layout.addRow("Закрывать через:", self._close_combo)

        fonts_btn = QPushButton("Шрифты…")
        fonts_btn.clicked.connect(self._open_fonts)
        popup_layout.addRow(fonts_btn)
        layout.addWidget(popup_group)

        layout.addStretch(1)
        return tab

    # ---------- Таб 2: Внешний вид ----------
    def _build_appearance_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self._accent_toggle = QCheckBox("Использовать цвет акцента из Windows")
        self._accent_toggle.setChecked(self._settings.use_system_accent)
        self._accent_toggle.toggled.connect(self._on_accent_toggled)
        layout.addWidget(self._accent_toggle)
        hint = QLabel("Тёмная / Светлая / Авто — в трее, подменю «Тема».")
        hint.setStyleSheet("color: gray;")
        layout.addWidget(hint)
        layout.addStretch(1)
        return tab

    # ---------- Таб 3: Запуск ----------
    def _build_startup_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self._autostart_toggle = QCheckBox("Запуск при старте Windows")
        self._autostart_toggle.setChecked(is_autostart_enabled())
        self._autostart_toggle.toggled.connect(self._on_autostart_toggled)
        layout.addWidget(self._autostart_toggle)
        layout.addStretch(1)
        return tab

    # ---------- Обработчики ----------
    def _on_hotkey_set(self, hk: str) -> None:
        self._settings.hotkey = hk
        self._settings.save()
        self._on_hotkey_change(hk)

    def _on_sel_toggled(self, checked: bool) -> None:
        self._settings.selection_translate = checked
        self._settings.save()
        self._sel_capture.enabled = checked

    def _on_min_len_changed(self, value: int) -> None:
        self._settings.selection_min_len = value
        self._settings.save()
        self._sel_capture.min_len = value

    def _on_cooldown_changed(self, value: int) -> None:
        self._settings.selection_cooldown_ms = value
        self._settings.save()
        self._sel_capture.cooldown_ms = value

    def _on_close_changed(self, idx: int) -> None:
        self._settings.popup_close_timeout = self._close_combo.itemData(idx)
        self._settings.save()

    def _on_accent_toggled(self, checked: bool) -> None:
        self._settings.use_system_accent = checked
        self._settings.save()
        self._popup.apply_appearance_settings(self._settings)

    def _on_autostart_toggled(self, checked: bool) -> None:
        set_autostart(checked)

    def _open_fonts(self) -> None:
        from src.ui.font_settings_dialog import FontSettingsDialog
        dlg = FontSettingsDialog(self._settings, theme=self._settings.theme)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to(self._settings)
            self._settings.save()
            self._popup.apply_font_settings(self._settings)
