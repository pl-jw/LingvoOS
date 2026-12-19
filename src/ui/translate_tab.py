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
    QSizePolicy, QSplitter, QTextEdit, QVBoxLayout, QWidget,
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
    ("HE",   "Иврит"),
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
    ("HE",    "Иврит"),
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
    result_ready = pyqtSignal(str, str, object, str, object, object)  # (detected_src, translation, lookup|None, ipa, alt_data|None, dict_data|None)
    error        = pyqtSignal(str)


class TranslateWidget(QWidget):
    """Вкладка «Перевод» в графической оболочке DeepL с сохранением темы Catppuccin."""

    word_saved = pyqtSignal()

    def __init__(
        self,
        translator,
        executor: Executor,
        dictionary: Dictionary,
        app_settings,
        phonetics=None,
        tts=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._translator  = translator
        self._executor    = executor
        self._dictionary  = dictionary
        self._settings    = app_settings
        self._phonetics   = phonetics
        self._tts         = tts
        self._gen         = 0
        self._current_source      = ""
        self._current_translation = ""
        self._detected_src        = "EN"
        self._text_font_pt = 16          # размер шрифта полей (кнопка AA его меняет)
        self._theme_c: Optional[dict] = None   # последние цвета темы (для AA)

        self._bridge = _Bridge()
        self._bridge.result_ready.connect(self._on_result)
        self._bridge.error.connect(self._on_error)

        self._build_ui()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setSpacing(12)
        root_layout.setContentsMargins(16, 14, 16, 14)

        # ── 1. Верхняя панель выбора языков (DeepL Language Selector Bar) ──
        lang_bar = QFrame()
        lang_bar.setObjectName("dl_lang_bar")
        lang_layout = QHBoxLayout(lang_bar)
        lang_layout.setContentsMargins(12, 6, 12, 6)
        lang_layout.setSpacing(8)

        self._src_combo = QComboBox()
        self._src_combo.setObjectName("dl_combo")
        self._src_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for code, name in _SOURCE_LANGS:
            self._src_combo.addItem(name, code)

        self._swap_btn = QPushButton("⇄")
        self._swap_btn.setObjectName("dl_swap_btn")
        self._swap_btn.setToolTip("Поменять языки местами")
        self._swap_btn.clicked.connect(self._on_swap_languages)

        self._tgt_combo = QComboBox()
        self._tgt_combo.setObjectName("dl_combo")
        self._tgt_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        default_tgt = self._settings.target_lang.upper()
        for code, name in _TARGET_LANGS:
            self._tgt_combo.addItem(name, code)
            if code == default_tgt or code.startswith(default_tgt.split("-")[0]):
                self._tgt_combo.setCurrentIndex(self._tgt_combo.count() - 1)

        self._dict_toggle_btn = QPushButton("📖 Словарные статьи")
        self._dict_toggle_btn.setObjectName("dl_dict_toggle")
        self._dict_toggle_btn.setCheckable(True)
        self._dict_toggle_btn.setChecked(True)
        self._dict_toggle_btn.clicked.connect(self._on_toggle_dict_panel)

        lang_layout.addWidget(self._src_combo)
        lang_layout.addWidget(self._swap_btn)
        lang_layout.addWidget(self._tgt_combo)
        lang_layout.addSpacing(16)
        lang_layout.addWidget(self._dict_toggle_btn)

        root_layout.addWidget(lang_bar)

        # ── 2. Двухколоночный блок ввода и перевода (Side-by-side Layout) ──
        self._main_splitter = QSplitter(Qt.Orientation.Vertical)
        self._main_splitter.setChildrenCollapsible(False)
        self._main_splitter.setObjectName("dl_splitter")

        # Двухколоночная карточка
        boxes_widget = QWidget()
        boxes_layout = QHBoxLayout(boxes_widget)
        boxes_layout.setContentsMargins(0, 0, 0, 0)
        boxes_layout.setSpacing(12)

        # ── Левая колонка: Ввод оригинала ──
        left_card = QFrame()
        left_card.setObjectName("dl_card")
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(12, 12, 12, 8)
        left_layout.setSpacing(6)

        self._input = _InputEdit()
        self._input.setObjectName("dl_input")
        self._input.setPlaceholderText("Введите текст для перевода... (Enter — перевести)")
        self._input.textChanged.connect(self._on_input_changed)
        self._input.enter_pressed.connect(self._on_translate)
        left_layout.addWidget(self._input, stretch=1)

        # Нижний кнопочный бар слева
        left_actions = QHBoxLayout()
        left_actions.setSpacing(6)

        self._src_tts_btn = QPushButton("🔊")
        self._src_tts_btn.setObjectName("dl_icon_btn")
        self._src_tts_btn.setToolTip("Озвучить текст")
        self._src_tts_btn.clicked.connect(self._on_tts_source)

        self._src_copy_btn = QPushButton("⎘")
        self._src_copy_btn.setObjectName("dl_icon_btn")
        self._src_copy_btn.setToolTip("Скопировать исходный текст")
        self._src_copy_btn.clicked.connect(self._on_copy_source)

        self._clear_btn = QPushButton("✕")
        self._clear_btn.setObjectName("dl_icon_btn")
        self._clear_btn.setToolTip("Очистить текст")
        self._clear_btn.clicked.connect(self._on_clear_input)

        self._detected_lang_lbl = QLabel("")
        self._detected_lang_lbl.setObjectName("dl_sub_info")

        left_actions.addWidget(self._src_tts_btn)
        left_actions.addWidget(self._src_copy_btn)
        left_actions.addWidget(self._clear_btn)
        left_actions.addSpacing(8)
        left_actions.addWidget(self._detected_lang_lbl)
        left_actions.addStretch()

        left_layout.addLayout(left_actions)
        boxes_layout.addWidget(left_card, stretch=1)

        # ── Правая колонка: Результат перевода ──
        right_card = QFrame()
        right_card.setObjectName("dl_card")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(12, 12, 12, 8)
        right_layout.setSpacing(6)

        self._output = QTextEdit()
        self._output.setObjectName("dl_output")
        self._output.setReadOnly(True)
        self._output.setPlaceholderText("Перевод появится здесь...")
        right_layout.addWidget(self._output, stretch=1)

        # Нижний кнопочный бар справа
        right_actions = QHBoxLayout()
        right_actions.setSpacing(6)

        self._tgt_tts_btn = QPushButton("🔊")
        self._tgt_tts_btn.setObjectName("dl_icon_btn")
        self._tgt_tts_btn.setToolTip("Озвучить перевод")
        self._tgt_tts_btn.clicked.connect(self._on_tts_target)

        self._tgt_copy_btn = QPushButton("⎘")
        self._tgt_copy_btn.setObjectName("dl_icon_btn")
        self._tgt_copy_btn.setToolTip("Скопировать перевод")
        self._tgt_copy_btn.clicked.connect(self._on_copy_target)

        self._save_btn = QPushButton("★ В словарь")
        self._save_btn.setObjectName("dl_save_btn")
        self._save_btn.setEnabled(False)
        self._save_btn.clicked.connect(self._on_save)

        right_actions.addWidget(self._tgt_tts_btn)
        right_actions.addWidget(self._tgt_copy_btn)
        right_actions.addStretch()
        right_actions.addWidget(self._save_btn)

        right_layout.addLayout(right_actions)
        boxes_layout.addWidget(right_card, stretch=1)

        self._main_splitter.addWidget(boxes_widget)

        # ── 3. Панель словарных статей и примеров DeepL (Dictionary & Examples) ──
        self._dict_panel = QFrame()
        self._dict_panel.setObjectName("dl_dict_card")
        dict_panel_layout = QVBoxLayout(self._dict_panel)
        dict_panel_layout.setContentsMargins(14, 12, 14, 12)
        dict_panel_layout.setSpacing(8)

        self._dict_title = QLabel("📖 Словарные статьи")
        self._dict_title.setObjectName("dl_dict_title")
        dict_panel_layout.addWidget(self._dict_title)

        self._dict_content = QLabel("Введите слово для отображения словарных статей и примеров предложений.")
        self._dict_content.setObjectName("dl_dict_body")
        self._dict_content.setWordWrap(True)
        self._dict_content.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        dict_panel_layout.addWidget(self._dict_content)

        self._main_splitter.addWidget(self._dict_panel)
        self._main_splitter.setSizes([320, 200])

        root_layout.addWidget(self._main_splitter)

        # ── 4. Нижняя панель инструментов (как в DeepL, справа) ──
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(6)
        bottom_bar.addStretch()

        self._font_btn = QPushButton("AA")
        self._font_btn.setObjectName("dl_icon_btn")
        self._font_btn.setToolTip("Размер шрифта")
        self._font_btn.clicked.connect(self._on_font_size)

        self._bottom_tts_btn = QPushButton("🔊")
        self._bottom_tts_btn.setObjectName("dl_icon_btn")
        self._bottom_tts_btn.setToolTip("Озвучить перевод")
        self._bottom_tts_btn.clicked.connect(self._on_tts_target)

        self._bottom_copy_btn = QPushButton("⎘")
        self._bottom_copy_btn.setObjectName("dl_icon_btn")
        self._bottom_copy_btn.setToolTip("Скопировать перевод")
        self._bottom_copy_btn.clicked.connect(self._on_copy_target)

        self._help_btn = QPushButton("❓")
        self._help_btn.setObjectName("dl_icon_btn")
        self._help_btn.setToolTip("Справка")
        self._help_btn.clicked.connect(self._on_help)

        for btn in (self._font_btn, self._bottom_tts_btn, self._bottom_copy_btn, self._help_btn):
            bottom_bar.addWidget(btn)

        root_layout.addLayout(bottom_bar)

    # ------------------------------------------------------------------
    # Логика
    # ------------------------------------------------------------------

    def _on_input_changed(self) -> None:
        text = self._input.toPlainText().strip()
        if text:
            self._on_translate()
        else:
            self._output.clear()
            self._current_source = ""
            self._current_translation = ""
            self._save_btn.setEnabled(False)
            self._detected_lang_lbl.setText("")
            self._dict_content.setText("Введите слово для отображения словарных статей и примеров предложений.")

    def _on_swap_languages(self) -> None:
        """Меняет местами исходный и целевой языки в стиле DeepL."""
        src_code = self._src_combo.currentData()
        tgt_code = self._tgt_combo.currentData()

        # Если стоит AUTO, меняем с определённым языком
        if src_code == "AUTO" and self._detected_src:
            src_code = self._detected_src.upper()

        # Находим подходящие индексы
        for i in range(self._src_combo.count()):
            if self._src_combo.itemData(i) == tgt_code or self._src_combo.itemData(i).startswith(tgt_code.split("-")[0]):
                self._src_combo.setCurrentIndex(i)
                break

        for i in range(self._tgt_combo.count()):
            if self._tgt_combo.itemData(i) == src_code or self._tgt_combo.itemData(i).startswith(src_code.split("-")[0]):
                self._tgt_combo.setCurrentIndex(i)
                break

        # Переносим перевод в ввод
        current_trans = self._output.toPlainText().strip()
        if current_trans:
            self._input.setText(current_trans)
            self._on_translate()

    def _on_toggle_dict_panel(self, checked: bool) -> None:
        self._dict_panel.setVisible(checked)

    def _on_clear_input(self) -> None:
        self._input.clear()

    def _on_copy_source(self) -> None:
        text = self._input.toPlainText()
        if text:
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(text)

    def _on_copy_target(self) -> None:
        text = self._output.toPlainText()
        if text:
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(text)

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
        phonetics_svc = self._phonetics

        # Языки совпадают — переводить нечего. Раньше запрос всё равно уходил в API
        # и возвращал тот же текст: выглядело как поломка и тратило запрос из
        # суточного лимита. "EN-GB" сравниваем по базовой части ("EN").
        if source_lang and source_lang.split("-")[0] == target_lang.split("-")[0]:
            self._output.setText(
                f"Язык оригинала и язык перевода совпадают "
                f"({self._tgt_combo.currentText()}) — переводить нечего. "
                f"Выбери другой язык справа или поставь «Авто» слева."
            )
            return

        self._save_btn.setEnabled(False)

        def _task() -> None:
            try:
                from src.core import lookup

                result      = translator.translate(text, target_lang=target_lang,
                                                   source_lang=source_lang)
                detected    = result.source_lang
                translation = result.translated_text

                ipa = ""
                is_en = detected.upper().startswith("EN")
                if phonetics_svc:
                    espeak_lang = "en-us" if is_en else detected.lower()
                    ipa = phonetics_svc.transcribe(text, lang=espeak_lang)

                lookup_data: Optional[dict] = None
                if len(text.split()) == 1:
                    src_is_en  = (source_lang or detected or "").upper().startswith("EN")
                    tgt_is_en  = target_lang.upper().startswith("EN")
                    en_word    = text if src_is_en else (
                        translation.split("/")[0].split(",")[0].strip() if tgt_is_en else None
                    )
                    if en_word and len(en_word.split()) == 1:
                        lookup_data = lookup.lookup_english(en_word)

                alt_data = lookup.fetch_alternatives(
                    text,
                    source_lang=source_lang or detected,
                    target_lang=target_lang
                )

                dict_data = lookup.fetch_deepl_dictionary(
                    text,
                    source_lang=source_lang or detected,
                    target_lang=target_lang
                )

                if gen == self._gen:
                    self._bridge.result_ready.emit(detected, translation, lookup_data, ipa, alt_data, dict_data)
            except Exception as e:
                if gen == self._gen:
                    self._bridge.error.emit(str(e))

        self._executor.submit(_task)

    def _on_result(self, detected_src: str, translation: str, lookup_data, ipa: str, alt_data: object = None, dict_data: object = None) -> None:
        self._output.setText(translation)
        self._current_source      = self._input.toPlainText().strip()
        self._current_translation = translation
        self._detected_src        = detected_src

        if self._src_combo.currentData() == "AUTO":
            from src.core.lookup import lang_name
            self._detected_lang_lbl.setText(f"Определён: {lang_name(detected_src.lower())}")
        else:
            self._detected_lang_lbl.setText("")

        # Формирование словарной статьи в стиле DeepL
        if dict_data and isinstance(dict_data, dict) and dict_data.get("entries"):
            word = dict_data.get("word", self._current_source)
            pos = dict_data.get("pos", "существительное")
            word_ipa = dict_data.get("word_ipa", "")
            ipa_str = f" <span style='color:#F5E0DC; font-style:italic;'>{word_ipa}</span>" if word_ipa else ""

            html_lines = [f"<b style='font-size: 16px;'>Словарные статьи для «{word}»</b><br>"]
            html_lines.append(f"<b style='font-size: 15px;'>{word}</b>{ipa_str} <i style='color: #89B4FA;'>{pos}</i><br>")

            for entry in dict_data.get("entries", []):
                t_word = entry.get("translation")
                t_pos = entry.get("pos", "")
                t_ipa = entry.get("ipa", "")
                ipa_format = f" <span style='color:#F5E0DC; font-style:italic;'>→ {t_ipa}</span>" if t_ipa else ""

                html_lines.append(f"&nbsp;&nbsp;<b>{t_word}</b>{ipa_format} <span style='color:#A6ADC8;'>{t_pos}</span>")

                for ex_src, ex_tgt in entry.get("examples", []):
                    html_lines.append(
                        f"&nbsp;&nbsp;&nbsp;&nbsp;<span style='color:#CDD6F4;'>• {ex_src}</span> — "
                        f"<span style='color:#89B4FA;'>{ex_tgt}</span>"
                    )

            self._dict_title.setText(f"📖 Словарные статьи для «{word}»")
            self._dict_content.setText("<br>".join(html_lines))
        elif alt_data and isinstance(alt_data, dict) and alt_data.get("alternatives"):
            alts = alt_data.get("alternatives", [])
            filtered = [a for a in alts if a.lower() != translation.lower()]
            if filtered:
                self._dict_title.setText("📖 Варианты перевода")
                self._dict_content.setText("<b>Варианты:</b> " + ", ".join(filtered[:8]))
            else:
                self._dict_title.setText("📖 Словарные статьи")
                self._dict_content.setText("Словарные статьи недоступны для этой фразы.")
        else:
            self._dict_title.setText("📖 Словарные статьи")
            self._dict_content.setText("Словарные статьи недоступны для этой фразы.")

        self._save_btn.setEnabled(True)
        self._save_btn.setText("★ В словарь")

    def _on_error(self, msg: str) -> None:
        self._output.setText(f"Ошибка: {msg}")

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
        self._save_btn.setText("✓ Сохранено")
        self._save_btn.setEnabled(False)
        self.word_saved.emit()

    def _on_tts_source(self) -> None:
        text = self._current_source or self._input.toPlainText().strip()
        if not text or not self._tts:
            return
        from src.core.app_settings import LANG_VOICES
        detected = self._detected_src.upper()
        voice = LANG_VOICES.get(detected, None)
        if voice is None and detected.startswith("EN"):
            voice = LANG_VOICES.get("EN-GB", self._tts.voice)
        if voice is None:
            voice = self._tts.voice
        tts = self._tts
        self._executor.submit(lambda: tts.play(tts.synthesize(text, voice=voice)))

    def _on_tts_target(self) -> None:
        text = self._current_translation or self._output.toPlainText().strip()
        if not text or not self._tts:
            return
        from src.core.app_settings import LANG_VOICES
        tgt_code = self._tgt_combo.currentData().upper()
        voice = LANG_VOICES.get(tgt_code, self._tts.voice)
        tts = self._tts
        self._executor.submit(lambda: tts.play(tts.synthesize(text, voice=voice)))

    _FONT_SIZES = [14, 16, 19, 23]   # цикл размеров по кнопке AA

    def _on_font_size(self) -> None:
        """Циклически меняет размер шрифта полей ввода/вывода (кнопка AA)."""
        sizes = self._FONT_SIZES
        idx = sizes.index(self._text_font_pt) if self._text_font_pt in sizes else 1
        self._text_font_pt = sizes[(idx + 1) % len(sizes)]
        if self._theme_c:
            self.apply_theme(self._theme_c)

    def _on_help(self) -> None:
        from PyQt6.QtWidgets import QMessageBox
        hk = getattr(self._settings, "hotkey", "ctrl+shift+q")
        text = (
            "LingvoOS — быстрый перевод и изучение языков.\n\n"
            f"• Горячая клавиша перевода выделенного текста: {hk}\n"
            "• Двойной Ctrl+C — перевести выделенное (с OCR-фолбэком).\n"
            "• Вкладка «Текст»: введите текст и нажмите Enter.\n"
            "• «Изображения»: открыть / вставить / перетащить картинку или выделить область "
            "экрана → распознавание (OCR) и перевод.\n"
            "• «Файлы»: перевод документов TXT / DOCX / PDF с сохранением результата.\n"
            "• Иврит переводится через Google (DeepL его не поддерживает).\n\n"
            "Кнопки внизу: AA — размер шрифта, 🔊 — озвучить перевод, ⎘ — копировать перевод."
        )
        QMessageBox.information(self, "Справка — LingvoOS", text)

    # ------------------------------------------------------------------
    # Тема Catppuccin Mocha / Latte
    # ------------------------------------------------------------------

    def apply_theme(self, c: dict) -> None:
        self._theme_c = c
        bg = c["bg"].name() if hasattr(c["bg"], "name") else c["bg"]
        self.setStyleSheet(f"""
            QWidget {{ background: {bg}; color: {c['text']}; }}

            /* Языковая панель DeepL */
            QFrame#dl_lang_bar {{
                background: {c['surface']};
                border-radius: 10px;
            }}
            QComboBox#dl_combo {{
                background: transparent; color: {c['text']};
                border: none; padding: 4px 8px; font-size: 14px; font-weight: 500;
            }}
            QComboBox#dl_combo::drop-down {{ border: none; width: 20px; }}
            QComboBox#dl_combo QAbstractItemView {{
                background: {c['surface']}; color: {c['text']};
                selection-background-color: {c['accent']}; selection-color: {bg};
                border: 1px solid {c['hover']}; border-radius: 6px;
            }}

            QPushButton#dl_swap_btn {{
                background: transparent; color: {c['accent']};
                border: none; font-size: 18px; font-weight: bold; padding: 2px 8px;
            }}
            QPushButton#dl_swap_btn:hover {{ background: {c['hover']}; border-radius: 6px; }}

            QPushButton#dl_dict_toggle {{
                background: {c['hover']}; color: {c['text']};
                border: none; border-radius: 6px; padding: 6px 14px; font-size: 13px;
            }}
            QPushButton#dl_dict_toggle:checked {{
                background: {c['accent']}; color: {bg}; font-weight: bold;
            }}

            /* Двухколоночные карточки */
            QFrame#dl_card {{
                background: {c['surface']};
                border-radius: 10px;
                border: 1px solid {c['hover']};
            }}

            QTextEdit#dl_input, QTextEdit#dl_output {{
                background: transparent; color: {c['text']};
                border: none; font-size: {self._text_font_pt}px; line-height: 1.4;
            }}

            QPushButton#dl_icon_btn {{
                background: transparent; color: {c['subtext']};
                border: none; border-radius: 6px; font-size: 16px; padding: 4px 8px;
            }}
            QPushButton#dl_icon_btn:hover {{
                background: {c['hover']}; color: {c['text']};
            }}

            QPushButton#dl_save_btn {{
                background: {c['accent']}; color: {bg};
                border: none; border-radius: 6px; padding: 6px 14px; font-size: 13px; font-weight: bold;
            }}
            QPushButton#dl_save_btn:hover {{ opacity: 0.9; }}
            QPushButton#dl_save_btn:disabled {{ background: {c['hover']}; color: {c['subtext']}; }}

            QLabel#dl_sub_info {{
                color: {c['subtext']}; font-size: 12px;
            }}

            /* Блок словарных статей */
            QFrame#dl_dict_card {{
                background: {c['surface']};
                border-radius: 10px;
                border: 1px solid {c['hover']};
            }}
            QLabel#dl_dict_title {{
                color: {c['text']}; font-size: 15px; font-weight: bold;
            }}
            QLabel#dl_dict_body {{
                color: {c['text']}; font-size: 14px; line-height: 1.5;
            }}

            QSplitter::handle {{ background: transparent; height: 6px; }}
        """)

