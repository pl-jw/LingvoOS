import os
import tempfile

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGroupBox,
    QLabel, QPushButton, QSpinBox, QFontComboBox, QComboBox,
    QDialogButtonBox, QColorDialog,
)
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtCore import Qt


def _make_arrow_svg(points: str, color: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="10">'
        f'<polyline points="{points}" fill="none" stroke="{color}" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    )


def _write_arrows(subtext: str, blue: str) -> tuple:
    """Записывает 4 SVG-файла стрелок во временную папку и возвращает их пути."""
    tmp = tempfile.gettempdir()
    defs = [
        ("2,8 8,2 14,8", subtext, "lvo_arr_up.svg"),
        ("2,2 8,8 14,2", subtext, "lvo_arr_dn.svg"),
        ("2,8 8,2 14,8", blue,    "lvo_arr_up_h.svg"),
        ("2,2 8,8 14,2", blue,    "lvo_arr_dn_h.svg"),
    ]
    paths = []
    for pts, color, fname in defs:
        path = os.path.join(tmp, fname)
        with open(path, "w", encoding="utf-8") as f:
            f.write(_make_arrow_svg(pts, color))
        paths.append(path.replace("\\", "/"))
    return tuple(paths)


class FontSettingsDialog(QDialog):
    def __init__(self, settings, theme: str = "dark", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки шрифтов")
        self.setMinimumWidth(420)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        from src.ui.popup import _THEMES
        c = _THEMES.get(theme, _THEMES["dark"])
        bg = c["bg"].name()
        self.setStyleSheet(f"""
            QDialog    {{ background: {bg}; color: {c['text']}; }}
            QGroupBox  {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 6px;
                margin-top: 10px; padding: 10px 8px 8px 8px; font-weight: bold;
            }}
            QGroupBox::title {{ subcontrol-origin: margin; left: 10px; }}
            QLabel     {{ color: {c['text']}; background: transparent; font-weight: normal; }}
            QFontComboBox, QComboBox {{
                background: {c['hover']}; color: {c['text']};
                border: 1px solid {c['pressed']}; border-radius: 4px;
                padding: 2px 6px; min-height: 26px;
            }}
            QSpinBox {{
                background: {c['hover']}; color: {c['text']};
                border: 1px solid {c['pressed']}; border-radius: 4px;
                padding: 2px 2px 2px 6px; min-height: 26px;
            }}
            QSpinBox::up-button, QSpinBox::down-button {{
                background: {c['surface']}; width: 22px;
                subcontrol-origin: border;
                border-left: 1px solid {c['pressed']};
            }}
            QSpinBox::up-button {{
                subcontrol-position: top right;
                border-top-right-radius: 4px;
                border-bottom: 1px solid {c['pressed']};
            }}
            QSpinBox::down-button {{
                subcontrol-position: bottom right;
                border-bottom-right-radius: 4px;
            }}
            QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
                background: {c['hover']};
            }}
            QSpinBox::up-arrow {{
                width: 0; height: 0;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-bottom: 5px solid {c['text']};
            }}
            QSpinBox::down-arrow {{
                width: 0; height: 0;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid {c['text']};
            }}
            QPushButton {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['pressed']}; border-radius: 4px;
                padding: 4px 10px; min-height: 26px;
            }}
            QPushButton:hover   {{ background: {c['hover']}; }}
            QPushButton:pressed {{ background: {c['pressed']}; }}
        """)

        self._orig_color  = settings.orig_color
        self._trans_color = settings.trans_color

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(self._make_group("Исходный текст", "orig",  settings))
        layout.addWidget(self._make_group("Перевод",        "trans", settings))

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # ------------------------------------------------------------------

    def _make_group(self, title: str, prefix: str, settings) -> QGroupBox:
        group = QGroupBox(title)
        gl = QVBoxLayout(group)
        gl.setSpacing(6)

        # Шрифт
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Шрифт:"), 0)
        combo = QFontComboBox()
        family = getattr(settings, f"{prefix}_font_family")
        if family:
            combo.setCurrentFont(QFont(family))
        r1.addWidget(combo, 1)
        gl.addLayout(r1)

        # Размер
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Размер (px):"), 0)
        spin = QSpinBox()
        spin.setRange(8, 72)
        spin.setValue(getattr(settings, f"{prefix}_font_size"))
        spin.setFixedWidth(90)
        r2.addWidget(spin)
        r2.addStretch()
        gl.addLayout(r2)

        # Начертание
        r_style = QHBoxLayout()
        r_style.addWidget(QLabel("Начертание:"), 0)
        style_combo = QComboBox()
        for val, label in [("normal", "Обычный"), ("bold", "Жирный"), ("italic", "Курсив")]:
            style_combo.addItem(label, val)
        cur_style = getattr(settings, f"{prefix}_font_style")
        for i in range(style_combo.count()):
            if style_combo.itemData(i) == cur_style:
                style_combo.setCurrentIndex(i)
                break
        r_style.addWidget(style_combo)
        r_style.addStretch()
        gl.addLayout(r_style)
        setattr(self, f"_{prefix}_style_combo", style_combo)

        # Цвет
        r3 = QHBoxLayout()
        r3.addWidget(QLabel("Цвет:"), 0)
        color_btn = QPushButton()
        color_btn.setFixedSize(100, 26)
        self._refresh_btn(color_btn, getattr(self, f"_{prefix}_color"))
        color_btn.clicked.connect(
            lambda _, p=prefix, b=color_btn: self._pick(p, b)
        )
        r3.addWidget(color_btn)
        reset_btn = QPushButton("По теме")
        reset_btn.setFixedSize(100, 26)
        reset_btn.clicked.connect(
            lambda _, p=prefix, b=color_btn: self._reset(p, b)
        )
        r3.addWidget(reset_btn)
        r3.addStretch()
        gl.addLayout(r3)

        setattr(self, f"_{prefix}_combo", combo)
        setattr(self, f"_{prefix}_spin",  spin)
        return group

    # ------------------------------------------------------------------

    def _refresh_btn(self, btn: QPushButton, color: str) -> None:
        if color:
            light = QColor(color).lightness() > 128
            btn.setText(color)
            btn.setStyleSheet(
                f"background-color:{color}; "
                f"color:{'#000' if light else '#fff'}; "
                "border:1px solid #888; border-radius:4px;"
            )
        else:
            btn.setText("(по теме)")
            btn.setStyleSheet("border:1px solid #888; border-radius:4px;")

    def _pick(self, prefix: str, btn: QPushButton) -> None:
        cur = getattr(self, f"_{prefix}_color")
        c = QColorDialog.getColor(
            QColor(cur) if cur else QColor("#CDD6F4"), self
        )
        if c.isValid():
            setattr(self, f"_{prefix}_color", c.name())
            self._refresh_btn(btn, c.name())

    def _reset(self, prefix: str, btn: QPushButton) -> None:
        setattr(self, f"_{prefix}_color", "")
        self._refresh_btn(btn, "")

    # ------------------------------------------------------------------

    def apply_to(self, settings) -> None:
        settings.orig_font_family  = self._orig_combo.currentFont().family()
        settings.orig_font_size    = self._orig_spin.value()
        settings.orig_color        = self._orig_color
        settings.trans_font_family = self._trans_combo.currentFont().family()
        settings.trans_font_size   = self._trans_spin.value()
        settings.trans_color       = self._trans_color
        settings.orig_font_style   = self._orig_style_combo.currentData()
        settings.trans_font_style  = self._trans_style_combo.currentData()
