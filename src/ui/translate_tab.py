"""
Вкладка ручного перевода: пользователь вводит текст на любом языке →
программа определяет язык, переводит через DeepL, показывает часть речи
и пример использования из Free Dictionary API (для английских слов).

ОБУЧЕНИЕ:
- pyqtSignal(object) принимает любой Python-объект — удобно передавать
  dict из фонового потока вместо создания отдельного dataclass.
- word_saved сигнал позволяет MainWindow обновить вкладку Словарь без
  прямой зависимости TranslateWidget → _DictWidget.
"""
from __future__ import annotations

from concurrent.futures import Executor
from typing import Optional

from PyQt6.QtCore import Qt, QObject, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QTextEdit, QVBoxLayout, QWidget,
)

from src.core.dictionary import Dictionary, make_entry


class _Bridge(QObject):
    result_ready = pyqtSignal(str, str, object)  # (lang_text, translation, lookup|None)
    error        = pyqtSignal(str)


class TranslateWidget(QWidget):
    """Виджет вкладки «Перевод»."""

    word_saved = pyqtSignal()  # испускается когда слово добавлено в словарь

    def __init__(
        self,
        translator,
        executor: Executor,
        dictionary: Dictionary,
        app_settings,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._translator  = translator
        self._executor    = executor
        self._dictionary  = dictionary
        self._settings    = app_settings
        self._gen         = 0
        self._current_source      = ""
        self._current_translation = ""

        self._bridge = _Bridge()
        self._bridge.result_ready.connect(self._on_result)
        self._bridge.error.connect(self._on_error)

        self._build_ui()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(16, 16, 16, 16)

        self._input = QTextEdit()
        self._input.setPlaceholderText("Введите текст на любом языке…")
        self._input.setMaximumHeight(120)
        self._input.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._input.textChanged.connect(self._on_input_changed)
        layout.addWidget(self._input)

        row = QHBoxLayout()
        self._lang_label = QLabel("Язык: —")
        self._lang_label.setObjectName("mt_sub")
        row.addWidget(self._lang_label)
        row.addStretch()
        self._translate_btn = QPushButton("Перевести")
        self._translate_btn.setEnabled(False)
        self._translate_btn.clicked.connect(self._on_translate)
        row.addWidget(self._translate_btn)
        layout.addLayout(row)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setObjectName("mt_sep")
        layout.addWidget(sep)

        # --- результаты ---
        self._translation_label = QLabel()
        self._translation_label.setObjectName("mt_translation")
        self._translation_label.setWordWrap(True)
        self._translation_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self._translation_label)

        self._pos_label = QLabel()
        self._pos_label.setObjectName("mt_badge")
        self._pos_label.setVisible(False)
        layout.addWidget(self._pos_label)

        self._phonetic_label = QLabel()
        self._phonetic_label.setObjectName("mt_sub")
        self._phonetic_label.setVisible(False)
        layout.addWidget(self._phonetic_label)

        self._example_label = QLabel()
        self._example_label.setObjectName("mt_example")
        self._example_label.setWordWrap(True)
        self._example_label.setVisible(False)
        layout.addWidget(self._example_label)

        # --- действия ---
        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setObjectName("mt_sep")
        sep2.setVisible(False)
        self._sep2 = sep2
        layout.addWidget(sep2)

        action_row = QHBoxLayout()
        self._save_btn = QPushButton("☆ В словарь")
        self._save_btn.setEnabled(False)
        self._save_btn.clicked.connect(self._on_save)
        action_row.addWidget(self._save_btn)
        action_row.addStretch()
        layout.addLayout(action_row)

        layout.addStretch()

    # ------------------------------------------------------------------
    # Логика
    # ------------------------------------------------------------------

    def _on_input_changed(self) -> None:
        has_text = bool(self._input.toPlainText().strip())
        self._translate_btn.setEnabled(has_text)
        if not has_text:
            self._lang_label.setText("Язык: —")

    def _on_translate(self) -> None:
        text = self._input.toPlainText().strip()
        if not text or not self._translator:
            return

        self._gen += 1
        gen = self._gen
        target_lang  = self._settings.target_lang
        translator   = self._translator

        self._translate_btn.setEnabled(False)
        self._translation_label.setText("Переводим…")
        self._pos_label.setVisible(False)
        self._phonetic_label.setVisible(False)
        self._example_label.setVisible(False)
        self._sep2.setVisible(False)
        self._save_btn.setEnabled(False)

        def _task() -> None:
            try:
                from src.core import lookup

                detected     = lookup.detect_lang(text)
                lang_display = f"{lookup.lang_name(detected)} → {target_lang.upper()}"

                result      = translator.translate(text, target_lang=target_lang)
                translation = result.translated_text

                # Для коротких фраз ищем POS в English-стороне
                lookup_data: Optional[dict] = None
                if len(text.split()) <= 4:
                    first_en = translation.split("/")[0].split(",")[0].strip()
                    if detected == "en":
                        lookup_data = lookup.lookup_english(text)
                    elif detected == "?":
                        # Язык неизвестен — пробуем источник, затем перевод
                        lookup_data = lookup.lookup_english(text) or lookup.lookup_english(first_en)
                    else:
                        lookup_data = lookup.lookup_english(first_en)

                if gen == self._gen:
                    self._bridge.result_ready.emit(lang_display, translation, lookup_data)
            except Exception as e:
                if gen == self._gen:
                    self._bridge.error.emit(str(e))

        self._executor.submit(_task)

    def _on_result(self, lang_text: str, translation: str, lookup_data) -> None:
        self._lang_label.setText(f"Язык: {lang_text}")
        self._translation_label.setText(translation)
        self._translate_btn.setEnabled(True)
        self._current_source      = self._input.toPlainText().strip()
        self._current_translation = translation

        if lookup_data:
            pos_parts = [lookup_data["pos_ru"]]
            if lookup_data.get("pos") and lookup_data["pos"] != lookup_data["pos_ru"]:
                pos_parts.append(f"({lookup_data['pos']})")
            self._pos_label.setText("  ".join(pos_parts))
            self._pos_label.setVisible(bool(lookup_data.get("pos_ru")))

            self._phonetic_label.setText(lookup_data.get("phonetic", ""))
            self._phonetic_label.setVisible(bool(lookup_data.get("phonetic")))

            self._example_label.setText(f"Пример: «{lookup_data['example']}»")
            self._example_label.setVisible(bool(lookup_data.get("example")))

        self._sep2.setVisible(True)
        self._save_btn.setEnabled(True)
        self._save_btn.setText("☆ В словарь")

    def _on_error(self, msg: str) -> None:
        self._translation_label.setText(f"Ошибка: {msg}")
        self._translate_btn.setEnabled(True)

    def _on_save(self) -> None:
        if not self._current_source or not self._current_translation:
            return
        entry = make_entry(
            word=self._current_source,
            translation=self._current_translation,
            target_lang=self._settings.target_lang,
        )
        self._dictionary.add(entry)
        self._dictionary.save()
        self._save_btn.setText("★ Сохранено")
        self._save_btn.setEnabled(False)
        self.word_saved.emit()

    # ------------------------------------------------------------------
    # Тема
    # ------------------------------------------------------------------

    def apply_theme(self, c: dict) -> None:
        bg = c["bg"].name() if hasattr(c["bg"], "name") else c["bg"]
        self.setStyleSheet(f"""
            QWidget {{ background: {bg}; }}
            QTextEdit {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 6px;
                padding: 8px; font-size: 14px;
            }}
            QLabel#mt_sub {{
                color: {c['subtext']}; font-size: 12px; background: transparent;
            }}
            QLabel#mt_translation {{
                color: {c['accent']}; font-size: 17px; font-weight: bold;
                background: transparent; padding: 4px 0;
            }}
            QLabel#mt_badge {{
                color: {bg}; background: {c['accent']};
                border-radius: 4px; padding: 2px 10px;
                font-size: 12px; font-weight: bold;
            }}
            QLabel#mt_example {{
                color: {c['subtext']}; font-size: 13px;
                background: transparent; font-style: italic;
            }}
            QFrame#mt_sep {{
                background: {c['surface']}; max-height: 1px; border: none;
            }}
            QPushButton {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['pressed']}; border-radius: 4px;
                padding: 6px 20px; min-height: 30px; font-size: 13px;
            }}
            QPushButton:hover   {{ background: {c['hover']}; }}
            QPushButton:pressed {{ background: {c['pressed']}; }}
            QPushButton:disabled {{ color: {c['subtext']}; }}
        """)
