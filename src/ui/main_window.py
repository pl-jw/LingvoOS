"""
Главное окно LingvoOS с тремя вкладками: История, Статистика, Словарь.

ОБУЧЕНИЕ:
- QMainWindow — «настоящее» окно приложения с заголовком, меню, статус-баром.
  Отличие от QDialog: не модальное, не предполагает «OK/Cancel».
- QTabWidget.addTab(widget, label) — добавляет вкладку. currentChanged(int) —
  сигнал переключения. setTabPosition(South/North/West/East) — позиция табов.
- QSplitter — разделитель с перетаскиванием. setStretchFactor(idx, n) задаёт
  начальное соотношение размеров (не жёсткое — пользователь может менять).
- paintEvent + QPainter — кастомная отрисовка. drawRect() рисует прямоугольник,
  drawText() — текст. QPainter нужно begin()/end() или использовать как контекст.
- event filter на QApplication — перехватывает все события. MouseButtonPress
  вне popup → закрываем WordLookupPopup.
- QObject-мост (bridge) для async результатов: emit() из executor-потока,
  сигнал доставляется в главном потоке через Qt event loop.
"""
from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import (
    QMainWindow, QTabWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QListWidget, QListWidgetItem, QLineEdit,
    QFrame, QSizePolicy, QApplication,
)
from PyQt6.QtCore import Qt, QObject, pyqtSignal, QPoint, QTimer, QRect
from PyQt6.QtGui import QPainter, QColor, QFont, QPen

from src.core.history import TranslationHistory
from src.core.stats import TranslationStats
from src.core.dictionary import Dictionary, DictionaryEntry, make_entry
from src.ui.history_window import _HistoryWidget
from src.ui.translate_tab import TranslateWidget


# ---------------------------------------------------------------------------
# Мост для результатов асинхронного поиска слова
# ---------------------------------------------------------------------------

class _WordBridge(QObject):
    translation_ready = pyqtSignal(str, str)  # (word, translation)
    ipa_ready         = pyqtSignal(str)        # ipa text


# ---------------------------------------------------------------------------
# Виджет статистики
# ---------------------------------------------------------------------------

class _BarChartWidget(QWidget):
    """Горизонтальный bar-chart для топ-N языков."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._data: list[tuple[str, int]] = []   # [(lang, count), ...]
        self._bar_color = "#89B4FA"
        self._text_color = "#CDD6F4"
        self._bg_color = "#313244"
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_data(self, data: list[tuple[str, int]], bar_color: str,
                 text_color: str, bg_color: str) -> None:
        self._data = data
        self._bar_color = bar_color
        self._text_color = text_color
        self._bg_color = bg_color
        self.update()

    def paintEvent(self, event) -> None:
        if not self._data:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        n = len(self._data)
        row_h = max(20, h // n)
        label_w = 48   # ширина колонки с названием языка
        count_w = 40   # ширина колонки с числом справа
        bar_area = w - label_w - count_w - 16
        max_count = max(c for _, c in self._data) if self._data else 1

        font = QFont()
        font.setPixelSize(13)
        painter.setFont(font)

        for i, (lang, count) in enumerate(self._data):
            y = i * row_h
            bar_w = int(bar_area * count / max_count)

            # Фон строки
            painter.fillRect(QRect(0, y, w, row_h - 2),
                             QColor(self._bg_color))

            # Метка языка
            painter.setPen(QPen(QColor(self._text_color)))
            painter.drawText(QRect(4, y, label_w - 4, row_h),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             lang)

            # Полоска
            bar_rect = QRect(label_w, y + 4, bar_w, row_h - 10)
            painter.fillRect(bar_rect, QColor(self._bar_color))

            # Число справа
            painter.setPen(QPen(QColor(self._text_color)))
            painter.drawText(QRect(label_w + bar_area + 4, y, count_w, row_h),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             str(count))

        painter.end()


class _StatsWidget(QWidget):
    """Вкладка «Статистика»: текстовые блоки + bar chart."""

    def __init__(self, stats: TranslationStats, parent=None) -> None:
        super().__init__(parent)
        self._stats = stats
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(20, 20, 20, 20)

        self._total_label   = QLabel()
        self._session_label = QLabel()
        for lbl in (self._total_label, self._session_label):
            lbl.setObjectName("stats_label")
        layout.addWidget(self._total_label)
        layout.addWidget(self._session_label)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setObjectName("stats_sep")
        layout.addWidget(sep)

        self._langs_title = QLabel("Языки (топ 5):")
        self._langs_title.setObjectName("stats_label")
        layout.addWidget(self._langs_title)

        self._chart = _BarChartWidget()
        layout.addWidget(self._chart, stretch=1)

        layout.addStretch()

    def refresh(self, stats: TranslationStats, theme_colors: dict) -> None:
        """Обновляет цифры и bar chart."""
        self._stats = stats
        total_tr = sum(stats.lang_counts.values())
        self._total_label.setText(f"Всего переводов: {total_tr}")
        self._session_label.setText(f"За сессию: {stats.session_words} слов")

        top = stats.top_langs(5)
        if top:
            self._chart.set_data(
                top,
                bar_color=theme_colors.get("accent", "#89B4FA"),
                text_color=theme_colors.get("text", "#CDD6F4"),
                bg_color=theme_colors.get("surface", "#313244"),
            )
            self._langs_title.setVisible(True)
            self._chart.setVisible(True)
        else:
            self._langs_title.setVisible(False)
            self._chart.setVisible(False)

    def apply_theme(self, c: dict) -> None:
        bg = c["bg"].name() if hasattr(c["bg"], "name") else c["bg"]
        self.setStyleSheet(f"""
            QWidget {{ background: {bg}; }}
            QLabel#stats_label {{ color: {c['text']}; font-size: 14px; background: transparent; }}
            QFrame#stats_sep {{ background: {c['surface']}; max-height: 1px; border: none; }}
        """)


# ---------------------------------------------------------------------------
# Виджет словаря
# ---------------------------------------------------------------------------

class _DictWidget(QWidget):
    """Вкладка «Словарь»: список сохранённых слов + поиск + удаление."""

    def __init__(
        self,
        dictionary: Dictionary,
        progress=None,
        theme: str = "dark",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._dictionary = dictionary
        self._theme      = theme
        self._flashcard_dlg = None
        from src.core.dict_progress import DictionaryProgress as _DP
        self._progress = progress if progress is not None else _DP()
        self._build_ui()
        self.populate()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(12, 12, 12, 12)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Поиск по словарю...")
        self._search.textChanged.connect(self._filter)
        layout.addWidget(self._search)

        self._list = QListWidget()
        self._list.setAlternatingRowColors(True)
        layout.addWidget(self._list, stretch=1)

        bottom = QHBoxLayout()
        self._count_label = QLabel("")
        bottom.addWidget(self._count_label)
        bottom.addStretch()
        self._delete_btn = QPushButton("Удалить выбранное")
        self._delete_btn.setEnabled(False)
        self._delete_btn.clicked.connect(self._on_delete)
        bottom.addWidget(self._delete_btn)
        self._study_btn = QPushButton("Учить")
        self._study_btn.setEnabled(False)
        self._study_btn.clicked.connect(self._on_study)
        bottom.addWidget(self._study_btn)
        layout.addLayout(bottom)

        self._list.itemSelectionChanged.connect(
            lambda: self._delete_btn.setEnabled(bool(self._list.selectedItems()))
        )

    def populate(self) -> None:
        self._list.clear()
        entries = self._dictionary.entries
        self._count_label.setText(f"Слов: {len(entries)}")
        from src.core import lookup
        for entry in entries:
            lang_tag = f"[{entry.target_lang}]" if entry.target_lang else ""
            ipa = lookup.fetch_phonetics(entry.word) or lookup.fetch_phonetics(entry.translation)
            ipa_str = f"  →  {ipa}" if ipa else ""
            text = f"{entry.word}  →  {entry.translation}{ipa_str}  {lang_tag}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self._list.addItem(item)
        self._filter(self._search.text())
        self._study_btn.setEnabled(bool(self._dictionary.entries))

    def _filter(self, text: str) -> None:
        q = text.lower().strip()
        for i in range(self._list.count()):
            item = self._list.item(i)
            item.setHidden(bool(q) and q not in item.text().lower())

    def _on_study(self) -> None:
        from src.ui.flashcard_dialog import FlashcardDialog
        self._flashcard_dlg = FlashcardDialog(
            self._dictionary, self._progress, theme=self._theme, parent=self
        )
        self._flashcard_dlg.show()

    def _on_delete(self) -> None:
        for item in self._list.selectedItems():
            entry = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(entry, DictionaryEntry):
                self._dictionary.remove(entry.word, entry.target_lang)
        self._dictionary.save()
        self.populate()

    def apply_theme(self, c: dict) -> None:
        bg = c["bg"].name() if hasattr(c["bg"], "name") else c["bg"]
        self.setStyleSheet(f"""
            QWidget {{ background: {bg}; color: {c['text']}; }}
            QLineEdit {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 8px;
                padding: 6px 12px; font-size: 14px; min-height: 32px;
            }}
            QListWidget {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 10px;
                padding: 6px; outline: none;
            }}
            QListWidget::item {{
                padding: 10px 14px; border-radius: 6px; margin-bottom: 2px;
                font-size: 14px;
            }}
            QListWidget::item:hover {{ background: {c['hover']}; }}
            QListWidget::item:selected {{ background: {c['accent']}; color: {bg}; font-weight: bold; }}
            QLabel {{ color: {c['subtext']}; background: transparent; font-size: 13px; }}
            QPushButton {{
                background: {c['surface']}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 6px;
                padding: 6px 16px; min-height: 32px; font-size: 13px; font-weight: 500;
            }}
            QPushButton:hover   {{ background: {c['hover']}; }}
            QPushButton:pressed {{ background: {c['pressed']}; }}
            QPushButton:disabled {{ color: {c['subtext']}; border-color: transparent; }}
        """)


# ---------------------------------------------------------------------------
# Всплывающее окошко для перевода слова
# ---------------------------------------------------------------------------

class WordLookupPopup(QFrame):
    """Маленькое окно с переводом слова, TTS и кнопкой «В словарь»."""

    def __init__(self, word: str, target_lang: str,
                 dictionary: Dictionary, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint)
        self._word = word
        self._target_lang = target_lang
        self._dictionary = dictionary
        self._tts_callback = None      # callable(word) → play audio
        self._close_timer = QTimer(self)
        self._close_timer.setSingleShot(True)
        self._close_timer.timeout.connect(self.close)

        self._build_ui()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(12, 10, 12, 10)

        # Слово
        self._word_label = QLabel(self._word)
        self._word_label.setObjectName("wlp_word")
        layout.addWidget(self._word_label)

        # Перевод (сначала «…»)
        self._trans_label = QLabel("…")
        self._trans_label.setObjectName("wlp_trans")
        self._trans_label.setWordWrap(True)
        layout.addWidget(self._trans_label)

        # IPA (скрыта до готовности)
        self._ipa_label = QLabel("")
        self._ipa_label.setObjectName("wlp_ipa")
        self._ipa_label.setVisible(False)
        layout.addWidget(self._ipa_label)

        # Кнопки
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self._tts_btn = QPushButton("▶ Озвучить")
        self._tts_btn.setEnabled(False)
        self._tts_btn.clicked.connect(self._on_tts)
        btn_row.addWidget(self._tts_btn)

        in_dict = self._dictionary.contains(self._word, self._target_lang)
        self._dict_btn = QPushButton("★" if in_dict else "☆ В словарь")
        self._dict_btn.setObjectName("wlp_dict_btn")
        self._dict_btn.clicked.connect(self._on_save_to_dict)
        btn_row.addWidget(self._dict_btn)

        layout.addLayout(btn_row)
        self.setFixedWidth(280)

    # ------------------------------------------------------------------
    # Заполнение результатами
    # ------------------------------------------------------------------

    def set_translation(self, translation: str) -> None:
        self._trans_label.setText(translation)
        self._tts_btn.setEnabled(bool(self._tts_callback))
        self.adjustSize()

    def set_ipa(self, ipa: str) -> None:
        if ipa:
            self._ipa_label.setText(f"/{ipa}/")
            self._ipa_label.setVisible(True)
            self.adjustSize()

    def set_tts_callback(self, cb) -> None:
        self._tts_callback = cb
        self._tts_btn.setEnabled(self._trans_label.text() not in ("", "…"))

    # ------------------------------------------------------------------
    # Авто-закрытие
    # ------------------------------------------------------------------

    def arm_timer(self, seconds: int = 8) -> None:
        self._close_timer.start(seconds * 1000)

    def enterEvent(self, event) -> None:
        self._close_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._close_timer.start(8000)
        super().leaveEvent(event)

    # ------------------------------------------------------------------
    # Действия
    # ------------------------------------------------------------------

    def _on_tts(self) -> None:
        if self._tts_callback:
            self._tts_callback(self._word)

    def _on_save_to_dict(self) -> None:
        translation = self._trans_label.text()
        if not translation or translation == "…":
            return
        entry = make_entry(
            word=self._word,
            translation=translation,
            target_lang=self._target_lang,
        )
        self._dictionary.add(entry)
        self._dictionary.save()
        self._dict_btn.setText("★")

    def apply_theme(self, c: dict) -> None:
        bg = c["bg"].name() if hasattr(c["bg"], "name") else c["bg"]
        self.setStyleSheet(f"""
            QFrame {{
                background: {c['surface']}; border: 1px solid {c['hover']};
                border-radius: 8px;
            }}
            QLabel#wlp_word  {{ color: {c['text']}; font-size: 16px;
                                font-weight: bold; background: transparent; }}
            QLabel#wlp_trans {{ color: {c['accent']}; font-size: 14px;
                                background: transparent; }}
            QLabel#wlp_ipa   {{ color: {c['subtext']}; font-size: 12px;
                                background: transparent; }}
            QPushButton {{
                background: {bg}; color: {c['text']};
                border: 1px solid {c['pressed']}; border-radius: 4px;
                padding: 3px 10px; min-height: 26px;
            }}
            QPushButton:hover   {{ background: {c['hover']}; }}
            QPushButton:pressed {{ background: {c['pressed']}; }}
        """)


# ---------------------------------------------------------------------------
# Главное окно
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    """Главное окно с четырьмя вкладками: История, Статистика, Словарь, Перевод."""

    def __init__(
        self,
        history: TranslationHistory,
        stats: TranslationStats,
        dictionary: Dictionary,
        app_settings,
        progress=None,
        translator=None,
        phonetics=None,
        tts=None,
        executor=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._history      = history
        self._stats        = stats
        self._dictionary   = dictionary
        self._app_settings = app_settings
        self._translator   = translator
        self._phonetics    = phonetics
        self._tts          = tts
        self._executor     = executor
        from src.core.dict_progress import DictionaryProgress as _DP
        self._progress = progress if progress is not None else _DP()

        self._word_popup: Optional[WordLookupPopup] = None
        self._word_gen   = 0
        self._word_bridge = _WordBridge()
        self._word_bridge.translation_ready.connect(self._on_word_translation)
        self._word_bridge.ipa_ready.connect(self._on_word_ipa)

        self.setWindowTitle("LingvoOS")
        self.setMinimumSize(750, 500)
        self._build_ui()
        self._apply_theme()

        QApplication.instance().installEventFilter(self)

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        self.setCentralWidget(tabs)

        # 1. Вкладка Перевод (ручной ввод — как в DeepL на 1 месте)
        self._translate_widget = TranslateWidget(
            translator=self._translator,
            executor=self._executor,
            dictionary=self._dictionary,
            app_settings=self._app_settings,
            phonetics=self._phonetics,
            tts=self._tts,
            parent=self,
        )
        tabs.addTab(self._translate_widget, "文A Текст")

        # 1b. Вкладка Изображения (OCR-перевод картинок)
        from src.ui.image_tab import ImageTranslateWidget
        self._image_widget = ImageTranslateWidget(
            translator=self._translator,
            executor=self._executor,
            app_settings=self._app_settings,
            tts=self._tts,
            parent=self,
        )
        tabs.addTab(self._image_widget, "🖼 Изображения")

        # 1c. Вкладка Файлы (перевод документов TXT/DOCX/PDF)
        from src.ui.file_tab import FileTranslateWidget
        self._file_widget = FileTranslateWidget(
            translator=self._translator,
            executor=self._executor,
            app_settings=self._app_settings,
            tts=self._tts,
            parent=self,
        )
        tabs.addTab(self._file_widget, "📄 Файлы")

        # 1d. Вкладка Живой перевод (звук компьютера → русский текст)
        from src.config import settings
        from src.ui.live_tab import LiveTranslateWidget
        self._live_widget = LiveTranslateWidget(settings.gemini_api_key, parent=self)
        tabs.addTab(self._live_widget, "🎙 Живой перевод")

        # 2. Вкладка Словарь
        self._dict_widget = _DictWidget(
            self._dictionary,
            progress=self._progress,
            theme=self._app_settings.theme,
            parent=self,
        )
        self._translate_widget.word_saved.connect(self._dict_widget.populate)
        tabs.addTab(self._dict_widget, "📖 Словарь")

        # 3. Вкладка Академия
        from src.ui.academy_tab import AcademyWidget
        self._academy_widget = AcademyWidget(
            dictionary=self._dictionary,
            progress=self._progress,
            theme=self._app_settings.theme,
            phonetics=self._phonetics,
            tts=self._tts,
            executor=self._executor,
            app_settings=self._app_settings,
            parent=self,
        )
        self._translate_widget.word_saved.connect(self._academy_widget.refresh)
        tabs.addTab(self._academy_widget, "🎓 Академия")

        # 4. Вкладка История
        self._history_widget = _HistoryWidget(
            self._history, self._app_settings.theme, parent=self
        )
        self._history_widget.entry_selected.connect(self._on_entry_selected)
        self._history_widget.word_clicked.connect(self._on_word_clicked)
        tabs.addTab(self._history_widget, "📜 История")

        # 5. Вкладка Статистика
        self._stats_widget = _StatsWidget(self._stats, parent=self)
        tabs.addTab(self._stats_widget, "📊 Статистика")

        self._tabs = tabs
        tabs.currentChanged.connect(self._on_tab_changed)

    def _on_tab_changed(self, index: int) -> None:
        widget = self._tabs.widget(index)
        if widget is self._stats_widget:   # Статистика — обновляем при переключении
            from src.ui.popup import _THEMES
            c = _THEMES.get(self._app_settings.theme, _THEMES["dark"])
            colors = {k: (v.name() if hasattr(v, "name") else v) for k, v in c.items()}
            self._stats_widget.refresh(self._stats, colors)
        elif widget is self._academy_widget: # Академия — обновляем при переключении
            self._academy_widget.refresh()

    def _on_entry_selected(self, original: str, translated: str) -> None:
        pass   # можно расширить позже (например, открыть popup)

    # ------------------------------------------------------------------
    # Слово-кликабельный lookup
    # ------------------------------------------------------------------

    def _on_word_clicked(self, word: str, global_pos: QPoint) -> None:
        if not self._translator or not self._executor:
            return

        # Закрываем предыдущий popup
        if self._word_popup:
            self._word_popup.close()

        from src.ui.popup import _THEMES
        c = _THEMES.get(self._app_settings.theme, _THEMES["dark"])

        popup = WordLookupPopup(
            word=word,
            target_lang=self._app_settings.target_lang,
            dictionary=self._dictionary,
            parent=None,
        )
        popup.apply_theme(c)
        if self._tts:
            from src.core.app_settings import LANG_VOICES
            tgt_lang = self._app_settings.target_lang
            def _play_word(w: str) -> None:
                voice = (
                    self._app_settings.lang_voice_overrides.get(tgt_lang)
                    or LANG_VOICES.get(tgt_lang, self._tts.voice)
                )
                def _task() -> None:
                    path = self._tts.synthesize(w, voice=voice)
                    if path:
                        self._tts.play(path)
                self._executor.submit(_task)
            popup.set_tts_callback(_play_word)

        # Позиционируем рядом с курсором, не выходя за экран
        screen = QApplication.primaryScreen().availableGeometry()
        x = min(global_pos.x() + 10, screen.right() - 290)
        y = min(global_pos.y() + 10, screen.bottom() - 200)
        popup.move(x, y)
        popup.show()
        popup.arm_timer(8)
        self._word_popup = popup

        # Асинхронный перевод слова
        self._word_gen += 1
        gen = self._word_gen

        def _lookup() -> None:
            try:
                result = self._translator.translate(
                    word, target_lang=self._app_settings.target_lang
                )
                if gen == self._word_gen:
                    self._word_bridge.translation_ready.emit(
                        word, result.translated_text
                    )
                if self._phonetics and gen == self._word_gen:
                    ipa = self._phonetics.transcribe(word)
                    if ipa and gen == self._word_gen:
                        self._word_bridge.ipa_ready.emit(ipa)
            except Exception:
                pass

        self._executor.submit(_lookup)

    def _on_word_translation(self, word: str, translation: str) -> None:
        if self._word_popup and not self._word_popup.isHidden():
            self._word_popup.set_translation(translation)

    def _on_word_ipa(self, ipa: str) -> None:
        if self._word_popup and not self._word_popup.isHidden():
            self._word_popup.set_ipa(ipa)

    # ------------------------------------------------------------------
    # Event filter — закрываем popup при клике вне него
    # ------------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        from PyQt6.QtCore import QEvent
        if (self._word_popup
                and event.type() == QEvent.Type.MouseButtonPress
                and not self._word_popup.isHidden()):
            pos = event.globalPosition().toPoint()
            if not self._word_popup.geometry().contains(pos):
                self._word_popup.close()
                self._word_popup = None
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------
    # Публичный API
    # ------------------------------------------------------------------

    def populate_history(self) -> None:
        """Обновляет список истории (вызывается из main.py после нового перевода)."""
        self._history_widget.populate()

    def populate_dict(self) -> None:
        """Обновляет список словаря."""
        self._dict_widget.populate()

    # ------------------------------------------------------------------
    # Геометрия и тема DeepL + Catppuccin
    # ------------------------------------------------------------------

    def closeEvent(self, event) -> None:
        QApplication.instance().removeEventFilter(self)
        # Окно спрятано — перевода не видно, значит и звук в Google не шлём
        self._live_widget.stop()
        geo = self.geometry()
        self._app_settings.main_win_x = geo.x()
        self._app_settings.main_win_y = geo.y()
        self._app_settings.main_win_w = geo.width()
        self._app_settings.main_win_h = geo.height()
        self._app_settings.save()
        super().closeEvent(event)

    def _apply_theme(self) -> None:
        from src.ui.popup import _THEMES
        c = _THEMES.get(self._app_settings.theme, _THEMES["dark"])
        bg = c["bg"].name()
        self.setStyleSheet(f"""
            QMainWindow {{ background: {bg}; }}
            QTabWidget::pane {{ border: none; background: {bg}; }}

            /* Верхняя навигационная панель в стиле DeepL */
            QTabBar {{
                background: {c['surface']};
                padding: 4px 6px;
            }}
            QTabBar::tab {{
                background: transparent; color: {c['subtext']};
                padding: 6px 7px; border-radius: 6px;
                margin-right: 1px; font-size: 13px; font-weight: 500;
            }}
            QTabBar::tab:selected {{
                background: {c['accent']}; color: {bg};
                font-weight: bold;
            }}
            QTabBar::tab:hover:!selected {{
                background: {c['hover']}; color: {c['text']};
            }}
        """)
        self._stats_widget.apply_theme(c)
        self._dict_widget.apply_theme(c)
        self._translate_widget.apply_theme(c)
        self._image_widget.apply_theme(c)
        self._file_widget.apply_theme(c)
        self._live_widget.apply_theme(c)
        self._academy_widget.apply_theme(c)
