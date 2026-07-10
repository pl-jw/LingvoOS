"""
Вкладка ручного перевода: выбор направления языков, ввод текста,
Enter → перевод, POS + пример из Free Dictionary API.

ОБУЧЕНИЕ:
- _InputEdit переопределяет keyPressEvent: голый Enter запускает перевод,
  Shift+Enter вставляет перенос строки — стандартная UX-конвенция чатов.
- QComboBox.currentData() возвращает userData (код языка), а не видимый текст.
  Это надёжнее, чем парсить строку с флагом или убирать скобки.
- word_saved — сигнал без данных; MainWindow подписывается на него и обновляет
  вкладку Словарь, не зная деталей TranslateWidget.
"""
from __future__ import annotations

from concurrent.futures import Executor
from typing import Optional

from PyQt6.QtCore import Qt, QObject, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QTextEdit, QVBoxLayout, QWidget,
)

from src.core.dictionary import Dictionary, make_entry


# Языки-источники: "AUTO" → DeepL определяет сам
_SOURCE_LANGS: list[tuple[str, str]] = [
    ("AUTO", "Авто"),
    ("RU",   "Русский"),
    ("EN",   "Английский"),
    ("DE",   "Немецкий"),
    ("FR",   "Французский"),
    ("ES",   "Испанский"),
    ("IT",   "Итальянский"),
    ("PL",   "Польский"),
    ("UK",   "Украинский"),
    ("ZH",   "Китайский"),
    ("JA",   "Японский"),
    ("KO",   "Корейский"),
    ("TR",   "Турецкий"),
    ("NL",   "Нидерландский"),
    ("PT",   "Португальский"),
    ("CS",   "Чешский"),
    ("SV",   "Шведский"),
    ("AR",   "Арабский"),
]

# Языки-цели: DeepL использует детальные коды (EN-GB, PT-PT и т.д.)
_TARGET_LANGS: list[tuple[str, str]] = [
    ("RU",    "Русский"),
    ("EN-GB", "Английский"),
    ("DE",    "Немецкий"),
    ("FR",    "Французский"),
    ("ES",    "Испанский"),
    ("IT",    "Итальянский"),
    ("PL",    "Польский"),
    ("UK",    "Украинский"),
    ("ZH",    "Китайский"),
    ("JA",    "Японский"),
    ("KO",    "Корейский"),
    ("TR",    "Турецкий"),
    ("NL",    "Нидерландский"),
    ("PT-PT", "Португальский"),
    ("CS",    "Чешский"),
]


class _InputEdit(QTextEdit):
    """QTextEdit с перехватом Enter: Enter → сигнал перевода, Shift+Enter → новая строка."""

    enter_pressed = pyqtSignal()

    def keyPressEvent(self, event) -> None:
        is_enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if is_enter and not shift_held:
            self.enter_pressed.emit()
            return
        super().keyPressEvent(event)


class _Bridge(QObject):
    result_ready = pyqtSignal(str, str, object)  # (detected_src, translation, lookup|None)
    error        = pyqtSignal(str)


class TranslateWidget(QWidget):
    """Вкладка «Перевод»: выбор языков, ввод текста, Enter для перевода."""

    word_saved = pyqtSignal()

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

        # ── Строка языков ──
        lang_row = QHBoxLayout()
        lang_row.setSpacing(8)

        self._src_combo = QComboBox()
        self._src_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for code, name in _SOURCE_LANGS:
            self._src_combo.addItem(name, code)

        arrow = QLabel("→")
        arrow.setObjectName("mt_arrow")
        arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        arrow.setFixedWidth(20)

        self._tgt_combo = QComboBox()
        self._tgt_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        default_tgt = self._settings.target_lang.upper()
        for code, name in _TARGET_LANGS:
            self._tgt_combo.addItem(name, code)
            if code == default_tgt or code.startswith(default_tgt.split("-")[0]):
                self._tgt_combo.setCurrentIndex(self._tgt_combo.count() - 1)

        self._translate_btn = QPushButton("Перевести")
        self._translate_btn.setEnabled(False)
        self._translate_btn.setFixedWidth(110)
        self._translate_btn.clicked.connect(self._on_translate)

        lang_row.addWidget(self._src_combo)
        lang_row.addWidget(arrow)
        lang_row.addWidget(self._tgt_combo)
        lang_row.addSpacing(8)
        lang_row.addWidget(self._translate_btn)
        layout.addLayout(lang_row)

        # ── Поле ввода ──
        self._input = _InputEdit()
        self._input.setPlaceholderText("Введите текст… (Enter — перевести, Shift+Enter — новая строка)")
        self._input.setMaximumHeight(120)
        self._input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._input.textChanged.connect(self._on_input_changed)
        self._input.enter_pressed.connect(self._on_translate)
        layout.addWidget(self._input)

        # ── Метка определённого языка (видна только при Авто) ──
        self._lang_label = QLabel()
        self._lang_label.setObjectName("mt_sub")
        self._lang_label.setVisible(False)
        layout.addWidget(self._lang_label)

        # ── Разделитель ──
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setObjectName("mt_sep")
        layout.addWidget(sep)

        # ── Результаты ──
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

        # ── Действия ──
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
        self._translate_btn.setEnabled(bool(self._input.toPlainText().strip()))

    def _on_translate(self) -> None:
        text = self._input.toPlainText().strip()
        if not text or not self._translator:
            return

        self._gen += 1
        gen         = self._gen
        src_code    = self._src_combo.currentData()          # "AUTO", "RU", "EN", …
        tgt_code    = self._tgt_combo.currentData()          # "RU", "EN-GB", …
        source_lang = None if src_code == "AUTO" else src_code
        target_lang = tgt_code
        translator  = self._translator

        self._translate_btn.setEnabled(False)
        self._translation_label.setText("Переводим…")
        self._lang_label.setVisible(False)
        self._pos_label.setVisible(False)
        self._phonetic_label.setVisible(False)
        self._example_label.setVisible(False)
        self._sep2.setVisible(False)
        self._save_btn.setEnabled(False)

        def _task() -> None:
            try:
                from src.core import lookup

                result      = translator.translate(text, target_lang=target_lang,
                                                   source_lang=source_lang)
                detected    = result.source_lang          # DeepL всегда возвращает определённый язык
                translation = result.translated_text

                # POS-поиск: ищем в словаре английскую сторону
                lookup_data: Optional[dict] = None
                if len(text.split()) <= 4:
                    src_is_en  = (source_lang or detected or "").upper().startswith("EN")
                    tgt_is_en  = target_lang.upper().startswith("EN")
                    en_word    = text if src_is_en else (
                        translation.split("/")[0].split(",")[0].strip() if tgt_is_en else None
                    )
                    if en_word:
                        lookup_data = lookup.lookup_english(en_word)

                if gen == self._gen:
                    self._bridge.result_ready.emit(detected, translation, lookup_data)
            except Exception as e:
                if gen == self._gen:
                    self._bridge.error.emit(str(e))

        self._executor.submit(_task)

    def _on_result(self, detected_src: str, translation: str, lookup_data) -> None:
        self._translation_label.setText(translation)
        self._translate_btn.setEnabled(True)
        self._current_source      = self._input.toPlainText().strip()
        self._current_translation = translation

        # Показываем определённый язык только когда источник стоит «Авто»
        if self._src_combo.currentData() == "AUTO":
            from src.core.lookup import lang_name
            self._lang_label.setText(f"Определён язык: {lang_name(detected_src.lower())}")
            self._lang_label.setVisible(True)
        else:
            self._lang_label.setVisible(False)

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
            target_lang=self._tgt_combo.currentData(),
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
            QComboBox {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 4px;
                padding: 4px 8px; min-height: 28px;
            }}
            QComboBox::drop-down {{ border: none; width: 20px; }}
            QComboBox QAbstractItemView {{
                background: {c['surface']}; color: {c['text']};
                selection-background-color: {c['accent']};
                selection-color: {bg};
                border: 1px solid {c['hover']};
            }}
            QTextEdit {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 6px;
                padding: 8px; font-size: 14px;
            }}
            QLabel#mt_arrow  {{ color: {c['subtext']}; background: transparent; font-size: 14px; }}
            QLabel#mt_sub    {{ color: {c['subtext']}; font-size: 12px; background: transparent; }}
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
            QFrame#mt_sep {{ background: {c['surface']}; max-height: 1px; border: none; }}
            QPushButton {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['pressed']}; border-radius: 4px;
                padding: 6px 14px; min-height: 28px; font-size: 13px;
            }}
            QPushButton:hover   {{ background: {c['hover']}; }}
            QPushButton:pressed {{ background: {c['pressed']}; }}
            QPushButton:disabled {{ color: {c['subtext']}; }}
        """)
