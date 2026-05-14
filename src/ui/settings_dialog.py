"""
Диалог настроек LingvoOS — 4 таба, live-apply (без OK/Cancel).

ОБУЧЕНИЕ:
- QTabWidget — стандартный контейнер с табами; addTab(widget, label).
- QButtonGroup делает группу QRadioButton эксклюзивной (setExclusive по умолчанию True).
- QFormLayout — двухколоночный layout «Лейбл: виджет», удобно для форм.
- Live-apply: каждый виджет → app_settings.<f>=…, .save(), сайд-эффект (popup/sel_capture).
- QDialog с parent=None → независимое окно (мы не модальный, открываем .show()).
- _PreviewWidget: вложенный QFrame с QLabel-ами; refresh(settings) применяет
  цвета из _THEMES и шрифты из AppSettings без инстанцирования реального popup.
"""
from typing import Callable

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QTabWidget, QWidget, QRadioButton, QButtonGroup,
    QCheckBox, QSpinBox, QComboBox, QPushButton, QLabel, QFrame,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from src.core.app_settings import HOTKEYS, CLOSE_TIMEOUTS, LANGUAGES, LANG_VOICES, LANG_VOICE_OPTIONS
from src.core.autostart import set_autostart, is_autostart_enabled


class SettingsDialog(QDialog):
    """Окно настроек LingvoOS с четырьмя табами (Захват, Внешний вид, Голоса, Запуск)."""

    # ------------------------------------------------------------------
    # Вложенный виджет предпросмотра (не импортирует TranslationPopup)
    # ------------------------------------------------------------------

    class _PreviewWidget(QFrame):
        """Мини-копия popup: показывает, как будут выглядеть шрифты и цвета."""

        _SAMPLE_ORIG  = "Hello, world!"
        _SAMPLE_TRANS = "Привет, мир!"
        _SAMPLE_IPA   = "[hɛˌloʊ wɝːld]"

        def __init__(self, parent=None) -> None:
            super().__init__(parent)
            self.setFrameShape(QFrame.Shape.StyledPanel)
            self.setMinimumHeight(80)

            layout = QVBoxLayout(self)
            layout.setContentsMargins(12, 10, 12, 10)
            layout.setSpacing(4)

            self._lbl_orig  = QLabel(self._SAMPLE_ORIG)
            self._lbl_orig.setWordWrap(True)
            self._lbl_trans = QLabel(self._SAMPLE_TRANS)
            self._lbl_trans.setWordWrap(True)
            self._lbl_ipa   = QLabel(self._SAMPLE_IPA)

            layout.addWidget(self._lbl_orig)
            layout.addWidget(self._lbl_trans)
            layout.addWidget(self._lbl_ipa)

        def refresh(self, app_settings) -> None:
            """Перекрашивает и переформатирует под текущие настройки темы и шрифтов."""
            try:
                from src.ui.popup import _THEMES, _resolve_theme_name
                resolved = _resolve_theme_name(app_settings.theme)
                colors = dict(_THEMES.get(resolved, _THEMES["dark"]))
                if getattr(app_settings, "use_system_accent", False):
                    try:
                        from src.core.system_theme import read_accent_color
                        acc = read_accent_color()
                        if acc:
                            colors["accent"] = acc
                    except Exception:
                        pass
            except Exception:
                colors = {"bg": "#1E1E2E", "text": "#CDD6F4",
                          "accent": "#89B4FA", "surface0": "#313244"}

            bg = colors.get("bg") if not hasattr(colors.get("bg"), "name") \
                else colors["bg"].name()
            if hasattr(colors.get("bg"), "name"):
                bg = colors["bg"].name()
            else:
                bg = str(colors.get("bg", "#1E1E2E"))

            self.setStyleSheet(
                f"_PreviewWidget {{ background: {bg}; border-radius: 8px; }}"
            )

            # Шрифты и цвета оригинала
            orig_font = QFont(app_settings.orig_font_family) \
                if app_settings.orig_font_family else QFont()
            orig_font.setPixelSize(max(8, app_settings.orig_font_size))
            orig_font.setBold(app_settings.orig_font_style == "bold")
            orig_font.setItalic(app_settings.orig_font_style == "italic")
            self._lbl_orig.setFont(orig_font)
            orig_color = app_settings.orig_color or str(colors.get("text", "#CDD6F4"))
            self._lbl_orig.setStyleSheet(
                f"color: {orig_color}; background: transparent;"
            )

            # Шрифты и цвета перевода
            trans_font = QFont(app_settings.trans_font_family) \
                if app_settings.trans_font_family else QFont()
            trans_font.setPixelSize(max(8, app_settings.trans_font_size))
            trans_font.setBold(app_settings.trans_font_style == "bold")
            trans_font.setItalic(app_settings.trans_font_style == "italic")
            self._lbl_trans.setFont(trans_font)
            trans_color = app_settings.trans_color or str(colors.get("text", "#CDD6F4"))
            self._lbl_trans.setStyleSheet(
                f"color: {trans_color}; background: transparent;"
            )

            # IPA
            accent = str(colors.get("accent", "#89B4FA"))
            self._lbl_ipa.setStyleSheet(
                f"color: {accent}; font-size: 11px; font-style: italic; background: transparent;"
            )

    # ------------------------------------------------------------------
    # Инициализация
    # ------------------------------------------------------------------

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
        tabs.addTab(self._build_capture_tab(),    "Захват")
        tabs.addTab(self._build_appearance_tab(), "Внешний вид")
        tabs.addTab(self._build_voices_tab(),     "Голоса")
        tabs.addTab(self._build_startup_tab(),    "Запуск")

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

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #45475A;")
        layout.addWidget(sep)

        self._preview = self._PreviewWidget()
        self._preview.refresh(self._settings)
        layout.addWidget(self._preview)

        preview_btn = QPushButton("👁  Предпросмотр…")
        preview_btn.clicked.connect(self._show_real_preview)
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_row.addWidget(preview_btn)
        layout.addLayout(btn_row)

        layout.addStretch(1)
        return tab

    # ---------- Таб 3: Голоса ----------
    def _build_voices_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        group = QGroupBox("Голос озвучки перевода")
        form = QFormLayout(group)
        self._voice_combos: dict[str, QComboBox] = {}

        for code, lang_label in LANGUAGES:
            options = LANG_VOICE_OPTIONS.get(code)
            if not options:
                continue
            combo = QComboBox()
            for voice_id, voice_label in options:
                combo.addItem(voice_label, userData=voice_id)
            current = (
                self._settings.lang_voice_overrides.get(code)
                or LANG_VOICES.get(code, "")
            )
            for i in range(combo.count()):
                if combo.itemData(i) == current:
                    combo.setCurrentIndex(i)
                    break
            combo.currentIndexChanged.connect(
                lambda idx, cb=combo, lc=code: self._on_voice_changed(cb, lc)
            )
            self._voice_combos[code] = combo
            form.addRow(lang_label + ":", combo)

        layout.addWidget(group)
        layout.addStretch(1)
        return tab

    # ---------- Таб 4: Запуск ----------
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
        self._preview.refresh(self._settings)

    def _on_autostart_toggled(self, checked: bool) -> None:
        set_autostart(checked)

    def _on_voice_changed(self, combo: QComboBox, lang_code: str) -> None:
        voice_id = combo.currentData()
        self._settings.lang_voice_overrides[lang_code] = voice_id
        self._settings.save()

    def _open_fonts(self) -> None:
        from src.ui.font_settings_dialog import FontSettingsDialog
        dlg = FontSettingsDialog(self._settings, theme=self._settings.theme)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to(self._settings)
            self._settings.save()
            self._popup.apply_font_settings(self._settings)
            self._preview.refresh(self._settings)

    def _show_real_preview(self) -> None:
        self._popup.show_translation(
            self._PreviewWidget._SAMPLE_ORIG,
            self._PreviewWidget._SAMPLE_TRANS,
            ipa=self._PreviewWidget._SAMPLE_IPA,
        )
