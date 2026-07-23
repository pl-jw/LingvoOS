"""
Вкладка «Академия» (AcademyWidget):
Обучение и тренировка слов из словаря LingvoOS с помощью 3 режимов:
  1. Карточки слов (Flashcards)
  2. Тест с выбором ответа (Quiz)
  3. Тренажер правописания (Spelling)
"""
from __future__ import annotations

import random
from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QStackedWidget, QFrame, QLineEdit, QProgressBar, QSizePolicy,
)

from src.core.dictionary import Dictionary, DictionaryEntry
from src.core.dict_progress import DictionaryProgress


class AcademyWidget(QWidget):
    """Виджет «Академии» для интерактивного изучения слов."""

    def __init__(
        self,
        dictionary: Dictionary,
        progress: Optional[DictionaryProgress] = None,
        theme: str = "dark",
        phonetics=None,
        tts=None,
        executor=None,
        app_settings=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._dictionary = dictionary
        self._progress   = progress if progress is not None else DictionaryProgress()
        self._theme      = theme
        self._phonetics  = phonetics
        self._tts        = tts
        self._executor   = executor
        self._app_settings = app_settings

        # Обучающая сессия
        self._cards: list[DictionaryEntry] = []
        self._current_idx: int = 0
        self._correct_count: int = 0
        self._active_mode: str = "cards"  # "cards", "quiz", "spelling"

        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(16, 16, 16, 16)

        # ── Заголовок и выбор режима ──
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        self._title_label = QLabel("🎓 Академия LingvoOS")
        self._title_label.setObjectName("ac_title")
        top_bar.addWidget(self._title_label)

        top_bar.addStretch()

        self._btn_cards = QPushButton("🎴 Карточки")
        self._btn_quiz  = QPushButton("🎯 Тест")
        self._btn_spell = QPushButton("✍️ Тренажёр")

        self._btn_cards.clicked.connect(lambda: self._start_mode("cards"))
        self._btn_quiz.clicked.connect(lambda: self._start_mode("quiz"))
        self._btn_spell.clicked.connect(lambda: self._start_mode("spelling"))

        for btn in (self._btn_cards, self._btn_quiz, self._btn_spell):
            btn.setObjectName("ac_mode_btn")
            top_bar.addWidget(btn)

        root.addLayout(top_bar)

        # ── Индикатор сессии / прогресса ──
        self._progress_bar = QProgressBar()
        self._progress_bar.setObjectName("ac_progress")
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFixedHeight(6)
        root.addWidget(self._progress_bar)

        # ── Стек виджетов режимов ──
        self._stack = QStackedWidget()

        # 0: Стартовый экран / Статистика словаря
        self._start_view = QWidget()
        start_layout = QVBoxLayout(self._start_view)
        start_layout.setSpacing(14)
        start_layout.setContentsMargins(20, 20, 20, 20)

        self._stat_label = QLabel("Загрузка...")
        self._stat_label.setObjectName("ac_stat_text")
        self._stat_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        start_layout.addWidget(self._stat_label)

        start_btn_row = QHBoxLayout()
        start_btn_row.setSpacing(12)

        big_btn_cards = QPushButton("🎴 Карточки слов\n(Знаю / Не знаю)")
        big_btn_cards.setObjectName("ac_big_btn")
        big_btn_cards.clicked.connect(lambda: self._start_mode("cards"))

        big_btn_quiz = QPushButton("🎯 Викторина\n(Выбор из 4 вариантов)")
        big_btn_quiz.setObjectName("ac_big_btn")
        big_btn_quiz.clicked.connect(lambda: self._start_mode("quiz"))

        big_btn_spell = QPushButton("✍️ Тренажер ввода\n(Написание по памяти)")
        big_btn_spell.setObjectName("ac_big_btn")
        big_btn_spell.clicked.connect(lambda: self._start_mode("spelling"))

        start_btn_row.addWidget(big_btn_cards)
        start_btn_row.addWidget(big_btn_quiz)
        start_btn_row.addWidget(big_btn_spell)

        start_layout.addLayout(start_btn_row)
        start_layout.addStretch()
        self._stack.addWidget(self._start_view)

        # 1: Режим Карточки (Flashcards)
        self._cards_view = QWidget()
        cv_layout = QVBoxLayout(self._cards_view)
        cv_layout.setSpacing(12)
        cv_layout.setContentsMargins(20, 20, 20, 20)

        self._card_counter = QLabel("1 / 10")
        self._card_counter.setObjectName("ac_sub")
        cv_layout.addWidget(self._card_counter, alignment=Qt.AlignmentFlag.AlignCenter)

        self._card_word = QLabel("Word")
        self._card_word.setObjectName("ac_word")
        self._card_word.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cv_layout.addWidget(self._card_word)

        # Блок произношения и транскрипции
        card_audio_row = QHBoxLayout()
        card_audio_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_audio_row.setSpacing(8)

        self._card_tts_btn = QPushButton("🔊 Озвучить")
        self._card_tts_btn.setObjectName("ac_sound_btn")
        self._card_tts_btn.clicked.connect(self._on_card_tts)
        card_audio_row.addWidget(self._card_tts_btn)

        self._card_ipa = QLabel("")
        self._card_ipa.setObjectName("ac_ipa")
        self._card_ipa.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_audio_row.addWidget(self._card_ipa)

        cv_layout.addLayout(card_audio_row)

        self._card_trans = QLabel("Перевод")
        self._card_trans.setObjectName("ac_trans")
        self._card_trans.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._card_trans.setVisible(False)
        cv_layout.addWidget(self._card_trans)

        cv_layout.addStretch()

        self._card_show_btn = QPushButton("👁️ Показать перевод")
        self._card_show_btn.setObjectName("ac_action_btn")
        self._card_show_btn.clicked.connect(self._on_card_show_answer)
        cv_layout.addWidget(self._card_show_btn)

        card_eval_row = QHBoxLayout()
        self._card_knew_btn = QPushButton("✓ Знаю")
        self._card_knew_btn.setObjectName("ac_knew_btn")
        self._card_knew_btn.clicked.connect(lambda: self._on_card_eval(True))

        self._card_wrong_btn = QPushButton("✗ Не знаю")
        self._card_wrong_btn.setObjectName("ac_wrong_btn")
        self._card_wrong_btn.clicked.connect(lambda: self._on_card_eval(False))

        card_eval_row.addWidget(self._card_knew_btn)
        card_eval_row.addWidget(self._card_wrong_btn)
        self._card_eval_widget = QWidget()
        self._card_eval_widget.setLayout(card_eval_row)
        self._card_eval_widget.setVisible(False)
        cv_layout.addWidget(self._card_eval_widget)

        self._stack.addWidget(self._cards_view)

        # 2: Режим Викторина (Quiz)
        self._quiz_view = QWidget()
        qv_layout = QVBoxLayout(self._quiz_view)
        qv_layout.setSpacing(12)
        qv_layout.setContentsMargins(20, 20, 20, 20)

        self._quiz_counter = QLabel("1 / 10")
        self._quiz_counter.setObjectName("ac_sub")
        qv_layout.addWidget(self._quiz_counter, alignment=Qt.AlignmentFlag.AlignCenter)

        self._quiz_word = QLabel("Question")
        self._quiz_word.setObjectName("ac_word")
        self._quiz_word.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qv_layout.addWidget(self._quiz_word)

        quiz_audio_row = QHBoxLayout()
        quiz_audio_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        quiz_audio_row.setSpacing(8)

        self._quiz_tts_btn = QPushButton("🔊 Озвучить")
        self._quiz_tts_btn.setObjectName("ac_sound_btn")
        self._quiz_tts_btn.clicked.connect(self._on_quiz_tts)
        quiz_audio_row.addWidget(self._quiz_tts_btn)

        self._quiz_ipa = QLabel("")
        self._quiz_ipa.setObjectName("ac_ipa")
        self._quiz_ipa.setAlignment(Qt.AlignmentFlag.AlignCenter)
        quiz_audio_row.addWidget(self._quiz_ipa)

        qv_layout.addLayout(quiz_audio_row)

        qv_layout.addStretch()

        self._quiz_btns: list[QPushButton] = []
        grid_layout = QVBoxLayout()
        grid_layout.setSpacing(8)

        for i in range(4):
            qb = QPushButton(f"Option {i+1}")
            qb.setObjectName("ac_quiz_option")
            qb.clicked.connect(lambda checked, idx=i: self._on_quiz_option_selected(idx))
            self._quiz_btns.append(qb)
            grid_layout.addWidget(qb)

        qv_layout.addLayout(grid_layout)
        self._stack.addWidget(self._quiz_view)

        # 3: Режим Тренажер ввода (Spelling)
        self._spell_view = QWidget()
        sv_layout = QVBoxLayout(self._spell_view)
        sv_layout.setSpacing(12)
        sv_layout.setContentsMargins(20, 20, 20, 20)

        self._spell_counter = QLabel("1 / 10")
        self._spell_counter.setObjectName("ac_sub")
        sv_layout.addWidget(self._spell_counter, alignment=Qt.AlignmentFlag.AlignCenter)

        self._spell_word = QLabel("Word")
        self._spell_word.setObjectName("ac_word")
        self._spell_word.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sv_layout.addWidget(self._spell_word)

        spell_audio_row = QHBoxLayout()
        spell_audio_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spell_audio_row.setSpacing(8)

        self._spell_tts_btn = QPushButton("🔊 Озвучить")
        self._spell_tts_btn.setObjectName("ac_sound_btn")
        self._spell_tts_btn.clicked.connect(self._on_spell_tts)
        spell_audio_row.addWidget(self._spell_tts_btn)

        self._spell_ipa = QLabel("")
        self._spell_ipa.setObjectName("ac_ipa")
        self._spell_ipa.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spell_audio_row.addWidget(self._spell_ipa)

        sv_layout.addLayout(spell_audio_row)

        self._spell_input = QLineEdit()
        self._spell_input.setObjectName("ac_input")
        self._spell_input.setPlaceholderText("Введите перевод и нажмите Enter...")
        self._spell_input.returnPressed.connect(self._on_spell_check)
        sv_layout.addWidget(self._spell_input)

        self._spell_feedback = QLabel("")
        self._spell_feedback.setObjectName("ac_feedback")
        self._spell_feedback.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sv_layout.addWidget(self._spell_feedback)

        sv_layout.addStretch()

        self._spell_next_btn = QPushButton("Далее →")
        self._spell_next_btn.setObjectName("ac_action_btn")
        self._spell_next_btn.setVisible(False)
        self._spell_next_btn.clicked.connect(self._on_spell_next)
        sv_layout.addWidget(self._spell_next_btn)

        self._stack.addWidget(self._spell_view)

        # 4: Экран результатов сессии
        self._results_view = QWidget()
        rv_layout = QVBoxLayout(self._results_view)
        rv_layout.setSpacing(16)
        rv_layout.setContentsMargins(20, 20, 20, 20)

        self._res_title = QLabel("🎉 Тренировка завершена!")
        self._res_title.setObjectName("ac_word")
        self._res_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rv_layout.addWidget(self._res_title)

        self._res_score = QLabel("Результат: 8 из 10 (80%)")
        self._res_score.setObjectName("ac_stat_text")
        self._res_score.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rv_layout.addWidget(self._res_score)

        rv_layout.addStretch()

        res_btn = QPushButton("Вернуться в Академию")
        res_btn.setObjectName("ac_action_btn")
        res_btn.clicked.connect(self.refresh)
        rv_layout.addWidget(res_btn)

        self._stack.addWidget(self._results_view)

        root.addWidget(self._stack, stretch=1)

    def refresh(self) -> None:
        """Обновляет главную страницу Академии и статистику словаря."""
        entries = list(self._dictionary.entries)
        count = len(entries)

        if count == 0:
            self._stat_label.setText(
                "Ваш словарь пока пуст.\nДобавляйте слова через переводчик или при чтении текста!"
            )
            self._btn_cards.setEnabled(False)
            self._btn_quiz.setEnabled(False)
            self._btn_spell.setEnabled(False)
        else:
            learned = sum(
                1 for e in entries
                if self._progress.get_level(e.word, e.target_lang) >= 4
            )
            self._stat_label.setText(
                f"В вашем словаре: <b>{count}</b> слов<br>"
                f"Выучено слов (4★ - 5★): <b>{learned}</b> из {count}"
            )
            self._btn_cards.setEnabled(True)
            self._btn_quiz.setEnabled(True)
            self._btn_spell.setEnabled(True)

        self._stack.setCurrentIndex(0)
        self._progress_bar.setValue(0)

    # ── Логика старта тренировки ──

    def _start_mode(self, mode: str) -> None:
        entries = list(self._dictionary.entries)
        if not entries:
            return

        # Сортируем слова: сначала те, у которых наименьший прогресс
        entries.sort(key=lambda e: self._progress.get_level(e.word, e.target_lang))

        # Берем до 10 слов для сессии
        self._cards = entries[:10]
        random.shuffle(self._cards)

        self._current_idx = 0
        self._correct_count = 0
        self._active_mode = mode
        self._progress_bar.setMaximum(len(self._cards))
        self._progress_bar.setValue(0)

        if mode == "cards":
            self._stack.setCurrentIndex(1)
            self._show_card()
        elif mode == "quiz":
            self._stack.setCurrentIndex(2)
            self._show_quiz()
        elif mode == "spelling":
            self._stack.setCurrentIndex(3)
            self._show_spelling()

    # ── Вспомогательные функции произношения и транскрипции ──

    def _get_ipa(self, entry: DictionaryEntry) -> str:
        """Получает IPA-транскрипцию для английского текста из карточки."""
        candidates = [entry.translation, entry.word]
        for text in candidates:
            if not text:
                continue
            ipa = ""
            if self._phonetics:
                try:
                    ipa = self._phonetics.transcribe(text)
                except Exception:
                    pass
            if not ipa:
                try:
                    from src.core import lookup
                    ipa = lookup.fetch_phonetics(text)
                except Exception:
                    pass
            if ipa:
                clean_ipa = ipa.strip("/")
                return f"→ /{clean_ipa}/"
        return ""

    def _speak_text(self, text: str, target_lang: Optional[str] = None) -> None:
        """Запускает фоновое озвучивание текста через Edge TTS."""
        if not text or not self._tts or not self._executor:
            return
        from src.core.app_settings import LANG_VOICES
        tgt = (target_lang or "EN-GB").upper()
        voice = LANG_VOICES.get(tgt, self._tts.voice)
        tts = self._tts
        self._executor.submit(lambda: tts.play(tts.synthesize(text, voice=voice)))

    def _on_card_tts(self) -> None:
        if self._current_idx < len(self._cards):
            entry = self._cards[self._current_idx]
            # Если показ перевода активен — можем озвучить перевод, иначе оригинальное слово (или английский вариант)
            text_to_speak = entry.translation if self._card_trans.isVisible() else entry.word
            self._speak_text(text_to_speak, entry.target_lang)

    def _on_quiz_tts(self) -> None:
        if self._current_idx < len(self._cards):
            entry = self._cards[self._current_idx]
            self._speak_text(entry.word, entry.target_lang)

    def _on_spell_tts(self) -> None:
        if self._current_idx < len(self._cards):
            entry = self._cards[self._current_idx]
            self._speak_text(entry.word, entry.target_lang)

    # ── 1. Режим Карточки (Flashcards) ──

    def _show_card(self) -> None:
        if self._current_idx >= len(self._cards):
            self._finish_session()
            return

        entry = self._cards[self._current_idx]
        self._card_counter.setText(f"Слово {self._current_idx + 1} из {len(self._cards)}")
        self._card_word.setText(entry.word)
        self._card_trans.setText(entry.translation)

        ipa = self._get_ipa(entry)
        if ipa:
            self._card_ipa.setText(ipa)
            self._card_ipa.setVisible(True)
        else:
            self._card_ipa.setVisible(False)

        self._card_trans.setVisible(False)
        self._card_show_btn.setVisible(True)
        self._card_eval_widget.setVisible(False)
        self._progress_bar.setValue(self._current_idx)

    def _on_card_show_answer(self) -> None:
        self._card_trans.setVisible(True)
        self._card_show_btn.setVisible(False)
        self._card_eval_widget.setVisible(True)

    def _on_card_eval(self, knew: bool) -> None:
        entry = self._cards[self._current_idx]
        if knew:
            self._progress.correct(entry.word, entry.target_lang)
            self._correct_count += 1
        else:
            self._progress.wrong(entry.word, entry.target_lang)

        self._progress.save()
        self._current_idx += 1
        self._show_card()

    # ── 2. Режим Викторина (Quiz) ──

    def _show_quiz(self) -> None:
        if self._current_idx >= len(self._cards):
            self._finish_session()
            return

        entry = self._cards[self._current_idx]
        self._quiz_counter.setText(f"Вопрос {self._current_idx + 1} из {len(self._cards)}")
        self._quiz_word.setText(entry.word)

        ipa = self._get_ipa(entry)
        if ipa:
            self._quiz_ipa.setText(ipa)
            self._quiz_ipa.setVisible(True)
        else:
            self._quiz_ipa.setVisible(False)

        correct_answer = entry.translation
        all_translations = list({e.translation for e in self._dictionary.entries})

        distractors = [t for t in all_translations if t.lower() != correct_answer.lower()]
        random.shuffle(distractors)

        options = [correct_answer] + distractors[:3]
        while len(options) < 4:
            options.append(f"Вариант {len(options)+1}")

        random.shuffle(options)
        self._quiz_correct_idx = options.index(correct_answer)

        for i, qb in enumerate(self._quiz_btns):
            qb.setText(options[i])
            qb.setEnabled(True)

        self._progress_bar.setValue(self._current_idx)

    def _on_quiz_option_selected(self, idx: int) -> None:
        entry = self._cards[self._current_idx]
        if idx == self._quiz_correct_idx:
            self._correct_count += 1
            self._progress.correct(entry.word, entry.target_lang)
        else:
            self._progress.wrong(entry.word, entry.target_lang)

        self._progress.save()
        self._current_idx += 1
        self._show_quiz()

    # ── 3. Режим Тренажер ввода (Spelling) ──

    def _show_spelling(self) -> None:
        if self._current_idx >= len(self._cards):
            self._finish_session()
            return

        entry = self._cards[self._current_idx]
        self._spell_counter.setText(f"Слово {self._current_idx + 1} из {len(self._cards)}")
        self._spell_word.setText(entry.word)

        ipa = self._get_ipa(entry)
        if ipa:
            self._spell_ipa.setText(ipa)
            self._spell_ipa.setVisible(True)
        else:
            self._spell_ipa.setVisible(False)

        self._spell_input.clear()
        self._spell_input.setEnabled(True)
        self._spell_input.setFocus()
        self._spell_feedback.setText("")
        self._spell_next_btn.setVisible(False)
        self._progress_bar.setValue(self._current_idx)

    def _on_spell_check(self) -> None:
        if not self._spell_input.isEnabled():
            return

        entry = self._cards[self._current_idx]
        user_input = self._spell_input.text().strip().lower()
        correct_target = entry.translation.strip().lower()

        self._spell_input.setEnabled(False)

        if user_input and (user_input in correct_target or correct_target in user_input):
            self._spell_feedback.setText("✓ Правильно!")
            self._spell_feedback.setStyleSheet("color: #A6E3A1; font-weight: bold;")
            self._correct_count += 1
            self._progress.correct(entry.word, entry.target_lang)
        else:
            self._spell_feedback.setText(f"✗ Неверно. Правильно: «{entry.translation}»")
            self._spell_feedback.setStyleSheet("color: #F38BA8; font-weight: bold;")
            self._progress.wrong(entry.word, entry.target_lang)

        self._progress.save()
        self._spell_next_btn.setVisible(True)
        self._spell_next_btn.setFocus()

    def _on_spell_next(self) -> None:
        self._current_idx += 1
        self._show_spelling()

    # ── Финиш ──

    def _finish_session(self) -> None:
        total = len(self._cards)
        pct = int(self._correct_count / total * 100) if total > 0 else 0
        self._res_score.setText(f"Результат: <b>{self._correct_count}</b> из <b>{total}</b> ({pct}%)")
        self._progress_bar.setValue(total)
        self._stack.setCurrentIndex(4)

    # ── Стили ──

    def apply_theme(self, c: dict) -> None:
        bg = c["bg"].name() if hasattr(c["bg"], "name") else c["bg"]
        self.setStyleSheet(f"""
            QWidget {{ background: {bg}; }}
            QLabel#ac_title {{
                color: {c['text']}; font-size: 18px; font-weight: bold; background: transparent;
            }}
            QLabel#ac_stat_text {{
                color: {c['text']}; font-size: 15px; background: transparent;
            }}
            QLabel#ac_sub {{
                color: {c['subtext']}; font-size: 13px; background: transparent;
            }}
            QLabel#ac_word {{
                color: {c['accent']}; font-size: 26px; font-weight: bold; background: transparent;
            }}
            QLabel#ac_trans {{
                color: {c['text']}; font-size: 20px; font-weight: 500; background: transparent;
            }}
            QLabel#ac_ipa {{
                color: {c['subtext']}; font-size: 15px; font-style: italic; background: transparent;
            }}
            QLabel#ac_feedback {{
                font-size: 15px; background: transparent;
            }}
            QPushButton#ac_sound_btn {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 6px;
                padding: 4px 12px; font-size: 13px;
            }}
            QPushButton#ac_sound_btn:hover {{ background: {c['hover']}; }}
            QPushButton#ac_mode_btn {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 6px;
                padding: 6px 12px; font-size: 13px;
            }}
            QPushButton#ac_mode_btn:hover {{ background: {c['hover']}; }}
            QPushButton#ac_big_btn {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['accent']}; border-radius: 10px;
                padding: 16px; font-size: 14px; font-weight: 500;
                min-height: 80px;
            }}
            QPushButton#ac_big_btn:hover {{ background: {c['hover']}; }}
            QPushButton#ac_action_btn {{
                background: {c['accent']}; color: {bg};
                border: none; border-radius: 8px;
                padding: 10px; font-size: 15px; font-weight: bold;
            }}
            QPushButton#ac_action_btn:hover {{ opacity: 0.9; }}
            QPushButton#ac_knew_btn {{
                background: #A6E3A1; color: #1E1E2E;
                border: none; border-radius: 8px;
                padding: 10px; font-size: 14px; font-weight: bold;
            }}
            QPushButton#ac_wrong_btn {{
                background: #F38BA8; color: #1E1E2E;
                border: none; border-radius: 8px;
                padding: 10px; font-size: 14px; font-weight: bold;
            }}
            QPushButton#ac_quiz_option {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 8px;
                padding: 10px; font-size: 14px; text-align: left;
            }}
            QPushButton#ac_quiz_option:hover {{ background: {c['hover']}; }}
            QLineEdit#ac_input {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 8px;
                padding: 8px 12px; font-size: 16px;
            }}
            QProgressBar#ac_progress {{
                background: {c['surface']}; border: none; border-radius: 3px;
            }}
            QProgressBar#ac_progress::chunk {{
                background: {c['accent']}; border-radius: 3px;
            }}
        """)
