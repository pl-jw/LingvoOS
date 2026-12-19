"""
Вкладка «Живой перевод»: всё, что играет на компьютере (Zoom, видео, сайт),
переводится на русский текстом. Крупно — перевод, мелко — оригинал.

Звук уходит в Google только между «Старт» и «Стоп»; голос перевода не
проигрывается. Сама связь и захват звука — в src.core.live_translate.
"""
from datetime import datetime

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTextEdit, QFrame,
    QFileDialog, QApplication,
)
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QTextCursor
from loguru import logger

from src.core import documents, gemini_translate
from src.core.live_translate import LiveTranslator

_START, _STOP = "▶ Старт", "■ Стоп"
_STOPPED = "Остановлено"


class _LiveBridge(QObject):
    """Из потока перевода в главный поток Qt. Первое число — номер запуска."""
    text    = pyqtSignal(int, str, str)   # (запуск, кусок оригинала, кусок перевода)
    status  = pyqtSignal(int, str)
    stopped = pyqtSignal(int, str)        # (запуск, ошибка или "")


class LiveTranslateWidget(QWidget):
    def __init__(self, api_key: str, parent=None, translator_factory=LiveTranslator) -> None:
        super().__init__(parent)
        self._api_key = api_key
        self._factory = translator_factory
        self._live = None
        self._run = 0   # ответы прошлых запусков отбрасываем по номеру

        self._bridge = _LiveBridge()
        self._bridge.text.connect(self._on_text)
        self._bridge.status.connect(self._on_status)
        self._bridge.stopped.connect(self._on_stopped)

        self._build_ui()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        bar = QFrame()
        bar.setObjectName("dl_lang_bar")
        bar_l = QHBoxLayout(bar)
        bar_l.setContentsMargins(12, 6, 12, 6)
        bar_l.setSpacing(12)
        self._btn_toggle = QPushButton(_START)
        self._btn_toggle.setObjectName("dl_save_btn")
        self._btn_toggle.clicked.connect(self._on_toggle)
        bar_l.addWidget(self._btn_toggle)
        self._status = QLabel("Нажмите «Старт», и звук компьютера будет переводиться на русский")
        self._status.setObjectName("dl_sub_info")
        self._status.setWordWrap(True)
        bar_l.addWidget(self._status, stretch=1)
        root.addWidget(bar)

        self._translation = self._card(root, "Перевод", "dl_output",
                                       "Перевод появится здесь…", stretch=3)
        self._original = self._card(root, "Оригинал", "dl_input",
                                    "Что звучит на самом деле…", stretch=2)

        bottom = QHBoxLayout()
        note = QLabel("Пока идёт перевод, звук компьютера отправляется в Google.")
        note.setObjectName("dl_sub_info")
        bottom.addWidget(note)
        bottom.addStretch()
        btn_copy = QPushButton("⎘ Копировать перевод")
        btn_copy.setObjectName("dl_icon_btn")
        btn_copy.clicked.connect(self._on_copy)
        bottom.addWidget(btn_copy)
        self._btn_save = QPushButton("💾 Сохранить")
        self._btn_save.setObjectName("dl_icon_btn")
        self._btn_save.clicked.connect(self._on_save)
        bottom.addWidget(self._btn_save)
        root.addLayout(bottom)

    def _card(self, root, title: str, name: str, placeholder: str, stretch: int) -> QTextEdit:
        card = QFrame()
        card.setObjectName("dl_card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
        layout.addWidget(QLabel(title))
        edit = QTextEdit()
        edit.setObjectName(name)
        edit.setReadOnly(True)
        edit.setPlaceholderText(placeholder)
        layout.addWidget(edit, stretch=1)
        root.addWidget(card, stretch=stretch)
        return edit

    # ------------------------------------------------------------------
    # Старт и стоп
    # ------------------------------------------------------------------

    def _on_toggle(self) -> None:
        if self._live is None:
            self._start()
        else:
            self.stop()

    def _start(self) -> None:
        if not self._api_key:
            self._status.setText("Нет ключа Gemini: добавьте GEMINI_API_KEY в файл .env")
            return
        try:
            glossary = gemini_translate.load_glossary_pairs()
        except (OSError, UnicodeError) as e:
            logger.warning(f"Живой перевод: глоссарий не прочитан: {e}")
            glossary = []

        self._run += 1
        run = self._run
        for edit in (self._translation, self._original):
            if edit.toPlainText():
                self._append(edit, "\n")
        self._live = self._factory(
            self._api_key, glossary,
            lambda original, translation: self._bridge.text.emit(run, original, translation),
            lambda status: self._bridge.status.emit(run, status),
            lambda error: self._bridge.stopped.emit(run, error),
        )
        self._btn_toggle.setText(_STOP)
        self._live.start()

    def stop(self) -> None:
        """Останавливает перевод (кнопка «Стоп» или закрытие окна)."""
        if self._live is None:
            return
        self._live.stop()
        self._finish(_STOPPED)

    def _finish(self, status: str) -> None:
        self._live = None
        self._run += 1
        self._btn_toggle.setText(_START)
        self._status.setText(status)

    # ------------------------------------------------------------------
    # Что приходит из потока перевода
    # ------------------------------------------------------------------

    def _on_text(self, run: int, original: str, translation: str) -> None:
        if run != self._run:
            return
        self._append(self._original, original)
        self._append(self._translation, translation)

    def _on_status(self, run: int, status: str) -> None:
        if run == self._run:
            self._status.setText(status)

    def _on_stopped(self, run: int, error: str) -> None:
        if run == self._run:
            self._finish(f"Перевод остановлен: {error}" if error else _STOPPED)

    def _append(self, edit: QTextEdit, text: str) -> None:
        """Дописывает в конец, не сбивая выделение; законченное предложение — с новой строки."""
        if not text:
            return
        if text.rstrip().endswith((".", "?", "!")):
            text = text.rstrip() + "\n"
        bar = edit.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 4   # не прокручиваем, если читают выше
        cursor = QTextCursor(edit.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if cursor.atBlockStart():
            text = text.lstrip(" ")
        cursor.insertText(text)
        if follow:
            bar.setValue(bar.maximum())

    # ------------------------------------------------------------------
    # Копирование и сохранение
    # ------------------------------------------------------------------

    def _on_copy(self) -> None:
        text = self._translation.toPlainText().strip()
        if text:
            QApplication.clipboard().setText(text)

    def _on_save(self) -> None:
        translation = self._translation.toPlainText().strip()
        original = self._original.toPlainText().strip()
        if not translation and not original:
            return
        name = f"perevod_{datetime.now():%Y-%m-%d_%H-%M}.txt"
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить перевод", name, "Текст (*.txt);;Word (*.docx)"
        )
        if not path:
            return
        try:
            documents.save_text(path, f"ПЕРЕВОД\n\n{translation}\n\nОРИГИНАЛ\n\n{original}\n")
        except OSError as e:
            self._status.setText(f"Не удалось сохранить: {e}")

    # ------------------------------------------------------------------
    # Тема
    # ------------------------------------------------------------------

    def apply_theme(self, c: dict) -> None:
        bg = c["bg"].name() if hasattr(c["bg"], "name") else c["bg"]
        self.setStyleSheet(f"""
            QWidget {{ background: {bg}; color: {c['text']}; }}
            QFrame#dl_lang_bar {{ background: {c['surface']}; border-radius: 10px; }}
            QFrame#dl_card {{ background: {c['surface']}; border-radius: 10px; }}
            QFrame#dl_card QLabel, QFrame#dl_lang_bar QLabel {{ background: transparent; }}
            QTextEdit#dl_output, QTextEdit#dl_input {{
                background: {bg}; border: 1px solid {c['hover']}; border-radius: 8px; padding: 8px;
            }}
            QTextEdit#dl_output {{ color: {c['text']}; font-size: 19px; }}
            QTextEdit#dl_input {{ color: {c['subtext']}; font-size: 13px; }}
            QPushButton#dl_icon_btn {{
                background: {c['hover']}; color: {c['text']};
                border: none; border-radius: 6px; padding: 6px 12px; font-size: 13px;
            }}
            QPushButton#dl_icon_btn:hover {{ background: {c['pressed']}; }}
            QPushButton#dl_save_btn {{
                background: {c['accent']}; color: {bg};
                border: none; border-radius: 6px; padding: 8px 22px;
                font-size: 14px; font-weight: bold;
            }}
            QLabel#dl_sub_info {{ color: {c['subtext']}; font-size: 12px; }}
        """)
