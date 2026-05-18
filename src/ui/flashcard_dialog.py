"""
Диалог режима изучения слов (карточки).
"""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
)
from PyQt6.QtCore import Qt

from src.core.dictionary import Dictionary
from src.core.dict_progress import DictionaryProgress

_MAX_SESSION = 20
_GREEN = {"dark": "#A6E3A1", "light": "#40A02B"}


class FlashcardDialog(QDialog):
    """Режим карточек: показывает слова по одному, отслеживает прогресс."""

    def __init__(
        self,
        dictionary: Dictionary,
        progress: DictionaryProgress,
        theme: str = "dark",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._dictionary = dictionary
        self._progress   = progress
        self._theme      = theme
        self._correct    = 0

        entries = list(dictionary.entries)
        entries.sort(key=lambda e: progress.get_level(e.word, e.target_lang))
        self._cards = entries[:_MAX_SESSION]
        self._idx   = 0

        self.setWindowTitle("Изучение слов")
        self.setMinimumSize(420, 300)
        self._build_ui()
        self._apply_theme()
        self._show_question()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(24, 20, 24, 20)

        top = QHBoxLayout()
        self._progress_label = QLabel()
        self._stars_label    = QLabel()
        top.addWidget(self._progress_label)
        top.addStretch()
        top.addWidget(self._stars_label)
        root.addLayout(top)

        self._word_label = QLabel()
        self._word_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = self._word_label.font()
        font.setPixelSize(28)
        font.setBold(True)
        self._word_label.setFont(font)
        root.addWidget(self._word_label)

        self._lang_label = QLabel()
        self._lang_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self._lang_label)

        self._trans_label = QLabel()
        self._trans_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tf = self._trans_label.font()
        tf.setPixelSize(20)
        self._trans_label.setFont(tf)
        root.addWidget(self._trans_label)

        root.addStretch()

        self._show_btn = QPushButton("Показать перевод")
        self._show_btn.clicked.connect(self._show_answer)
        root.addWidget(self._show_btn)

        btn_row = QHBoxLayout()
        self._knew_btn    = QPushButton("✓ Знал")
        self._unknown_btn = QPushButton("✗ Не знал")
        self._knew_btn.clicked.connect(self._on_knew)
        self._unknown_btn.clicked.connect(self._on_unknown)
        btn_row.addWidget(self._knew_btn)
        btn_row.addWidget(self._unknown_btn)
        root.addLayout(btn_row)

        self._summary_label = QLabel()
        self._summary_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sf = self._summary_label.font()
        sf.setPixelSize(20)
        self._summary_label.setFont(sf)
        root.addWidget(self._summary_label)

        self._close_btn = QPushButton("Закрыть")
        self._close_btn.clicked.connect(self.accept)
        root.addWidget(self._close_btn)

    def _apply_theme(self) -> None:
        from src.ui.popup import _THEMES, _resolve_theme_name
        resolved = _resolve_theme_name(self._theme)
        c = dict(_THEMES[resolved])
        bg    = c["bg"].name() if hasattr(c["bg"], "name") else c["bg"]
        red   = c["red"]
        green = _GREEN.get(resolved, "#A6E3A1")
        self.setStyleSheet(f"""
            QDialog {{ background: {bg}; }}
            QLabel  {{ color: {c['text']}; background: transparent; }}
            QPushButton {{
                background: {c['surface']}; color: {c['text']};
                border-radius: 6px; padding: 8px 16px;
            }}
            QPushButton:hover {{ background: {c['hover']}; }}
        """)
        self._knew_btn.setStyleSheet(
            f"background: {green}; color: #1E1E2E;"
            f" border-radius: 6px; padding: 8px 16px;"
        )
        self._unknown_btn.setStyleSheet(
            f"background: {red}; color: #1E1E2E;"
            f" border-radius: 6px; padding: 8px 16px;"
        )

    def _show_question(self) -> None:
        if self._idx >= len(self._cards):
            self._show_summary()
            return
        entry = self._cards[self._idx]
        level = self._progress.get_level(entry.word, entry.target_lang)
        m     = len(self._cards)
        self._progress_label.setText(f"{self._idx + 1} / {m}")
        self._stars_label.setText("★" * level + "☆" * (5 - level))
        self._word_label.setText(entry.word)
        self._lang_label.setText(entry.source_lang or "?")
        for w in (self._word_label, self._lang_label,
                  self._progress_label, self._stars_label, self._show_btn):
            w.setVisible(True)
        for w in (self._trans_label, self._knew_btn, self._unknown_btn,
                  self._summary_label, self._close_btn):
            w.setVisible(False)

    def _show_answer(self) -> None:
        entry = self._cards[self._idx]
        self._trans_label.setText(entry.translation)
        self._trans_label.setVisible(True)
        self._show_btn.setVisible(False)
        self._knew_btn.setVisible(True)
        self._unknown_btn.setVisible(True)

    def _on_knew(self) -> None:
        entry = self._cards[self._idx]
        self._progress.correct(entry.word, entry.target_lang)
        self._progress.save()
        self._correct += 1
        self._idx += 1
        self._show_question()

    def _on_unknown(self) -> None:
        entry = self._cards[self._idx]
        self._progress.wrong(entry.word, entry.target_lang)
        self._progress.save()
        self._idx += 1
        self._show_question()

    def _show_summary(self) -> None:
        m = len(self._cards)
        self._summary_label.setText(f"Готово! {self._correct} из {m} правильно")
        for w in (self._word_label, self._lang_label,
                  self._progress_label, self._stars_label,
                  self._show_btn, self._trans_label,
                  self._knew_btn, self._unknown_btn):
            w.setVisible(False)
        self._summary_label.setVisible(True)
        self._close_btn.setVisible(True)
