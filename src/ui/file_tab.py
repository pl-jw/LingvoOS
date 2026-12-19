"""
Вкладка «Файлы»: переводит текстовые документы (TXT / Markdown / DOCX / PDF).

Слева — извлечённый текст документа, справа — перевод, снизу справа — кнопка
«Сохранить перевод» (в .txt или .docx). Файл можно открыть кнопкой или
перетащить в окно.

Длинные документы переводятся по абзацам, а не одним куском: перевод
накапливается и показывается по мере готовности (не морозим UI и видно прогресс).
Чтение/запись форматов — в src.core.documents. Перевод — тот же переводчик, что
и во вкладке «Текст».
"""
import re
from pathlib import Path
from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QTextEdit, QFrame, QFileDialog, QApplication,
)
from PyQt6.QtCore import QObject, pyqtSignal
from loguru import logger

from src.core import documents
from src.ui.translate_tab import _TARGET_LANGS


class _FileBridge(QObject):
    extracted = pyqtSignal(int, str, str)   # (gen, имя файла, текст)
    progress  = pyqtSignal(int, str)        # (gen, накопленный перевод)
    done      = pyqtSignal(int, str)        # (gen, полный перевод)
    failed    = pyqtSignal(str)             # сообщение об ошибке


class FileTranslateWidget(QWidget):
    """Экран перевода документов в стиле DeepL: оригинал слева, перевод справа."""

    def __init__(self, translator, executor, app_settings, tts=None, parent=None) -> None:
        super().__init__(parent)
        self._translator = translator
        self._executor   = executor
        self._settings   = app_settings
        self._tts        = tts
        self._gen        = 0
        self._src_path: Optional[str] = None
        self._translation = ""

        self._bridge = _FileBridge()
        self._bridge.extracted.connect(self._on_extracted)
        self._bridge.progress.connect(self._on_progress)
        self._bridge.done.connect(self._on_done)
        self._bridge.failed.connect(self._on_failed)

        self.setAcceptDrops(True)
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
        bar_l.setSpacing(8)

        self._btn_open = QPushButton("📂 Открыть документ")
        self._btn_open.setObjectName("img_action_btn")
        self._btn_open.clicked.connect(self._on_open)
        bar_l.addWidget(self._btn_open)

        self._file_lbl = QLabel("Файл не выбран (TXT, Markdown, DOCX, PDF — или перетащи сюда)")
        self._file_lbl.setObjectName("dl_sub_info")
        bar_l.addWidget(self._file_lbl)

        bar_l.addStretch()
        bar_l.addWidget(QLabel("Перевод на:"))
        self._tgt_combo = QComboBox()
        self._tgt_combo.setObjectName("dl_combo")
        default_tgt = self._settings.target_lang.upper()
        for code, name in _TARGET_LANGS:
            self._tgt_combo.addItem(name, code)
            if code == default_tgt or code.startswith(default_tgt.split("-")[0]):
                self._tgt_combo.setCurrentIndex(self._tgt_combo.count() - 1)
        self._tgt_combo.currentIndexChanged.connect(lambda _: self._translate())
        bar_l.addWidget(self._tgt_combo)

        root.addWidget(bar)

        cols = QHBoxLayout()
        cols.setSpacing(12)

        left = QFrame()
        left.setObjectName("dl_card")
        left_l = QVBoxLayout(left)
        left_l.setContentsMargins(12, 12, 12, 8)
        left_l.setSpacing(8)
        left_l.addWidget(QLabel("Оригинал"))
        self._input = QTextEdit()
        self._input.setObjectName("dl_input")
        self._input.setReadOnly(True)
        self._input.setPlaceholderText("Текст документа появится здесь…")
        left_l.addWidget(self._input, stretch=1)
        cols.addWidget(left, stretch=1)

        right = QFrame()
        right.setObjectName("dl_card")
        right_l = QVBoxLayout(right)
        right_l.setContentsMargins(12, 12, 12, 8)
        right_l.setSpacing(8)
        right_l.addWidget(QLabel("Перевод"))
        self._output = QTextEdit()
        self._output.setObjectName("dl_output")
        self._output.setReadOnly(True)
        self._output.setPlaceholderText("Перевод появится здесь…")
        right_l.addWidget(self._output, stretch=1)

        right_bottom = QHBoxLayout()
        right_bottom.setSpacing(6)
        self._btn_tts = QPushButton("🔊")
        self._btn_tts.setObjectName("dl_icon_btn")
        self._btn_tts.setToolTip("Озвучить перевод")
        self._btn_tts.clicked.connect(self._on_tts)
        self._btn_copy = QPushButton("⎘")
        self._btn_copy.setObjectName("dl_icon_btn")
        self._btn_copy.setToolTip("Скопировать перевод")
        self._btn_copy.clicked.connect(self._on_copy)
        self._btn_save = QPushButton("💾 Сохранить перевод")
        self._btn_save.setObjectName("dl_save_btn")
        self._btn_save.setEnabled(False)
        self._btn_save.clicked.connect(self._on_save)
        right_bottom.addWidget(self._btn_tts)
        right_bottom.addWidget(self._btn_copy)
        right_bottom.addStretch()
        right_bottom.addWidget(self._btn_save)
        right_l.addLayout(right_bottom)
        cols.addWidget(right, stretch=1)

        root.addLayout(cols)

        self._status = QLabel("")
        self._status.setObjectName("dl_sub_info")
        self._status.setWordWrap(True)
        root.addWidget(self._status)

    # ------------------------------------------------------------------
    # Открытие файла
    # ------------------------------------------------------------------

    def _on_open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбери документ", "",
            "Документы (*.txt *.md *.markdown *.docx *.pdf)"
        )
        if path:
            self._load_path(path)

    def _load_path(self, path: str) -> None:
        suffix = Path(path).suffix.lower()
        if suffix not in documents.SUPPORTED_SUFFIXES:
            self._status.setText(f"Формат {suffix or '?'} не поддерживается. Доступны: TXT, Markdown, DOCX, PDF")
            return
        self._src_path = path
        self._file_lbl.setText(Path(path).name)
        self._status.setText("Читаю документ…")
        self._gen += 1
        gen = self._gen

        def _task() -> None:
            try:
                text = documents.extract_text(path)
                self._bridge.extracted.emit(gen, Path(path).name, text)
            except Exception as e:
                logger.error(f"Файлы: не удалось прочитать {path}: {e}")
                self._bridge.failed.emit(str(e))

        self._executor.submit(_task)

    def _on_extracted(self, gen: int, name: str, text: str) -> None:
        if gen != self._gen:
            return
        self._input.setPlainText(text)
        self._status.setText(f"«{name}»: {len(text)} символов. Перевожу…")
        self._translate()

    # ------------------------------------------------------------------
    # Перевод по абзацам (с накоплением)
    # ------------------------------------------------------------------

    def _translate(self) -> None:
        text = self._input.toPlainText().strip()
        if not text or not self._translator:
            return
        self._gen += 1
        gen = self._gen
        target = self._tgt_combo.currentData()
        translator = self._translator
        # Абзацы = блоки, разделённые пустой строкой: структура документа сохраняется.
        paragraphs = re.split(r"\n\s*\n", text)
        self._output.clear()
        self._btn_save.setEnabled(False)

        def _task() -> None:
            # Пакетно: весь документ уходит одним-двумя запросами. Раньше слали по
            # запросу на абзац — у бесплатного Gemini суточная квота выгорала на
            # первом же файле, и хвост документа возвращал ошибку.
            filled = [p for p in paragraphs if p.strip()]
            self._bridge.progress.emit(gen, "Перевожу документ…")
            translated = translator.translate_texts(filled, target_lang=target)

            out, it = [], iter(translated)
            for para in paragraphs:
                out.append(next(it, "") if para.strip() else "")
            self._bridge.done.emit(gen, "\n\n".join(out))

        self._executor.submit(_task)

    def _on_progress(self, gen: int, accumulated: str) -> None:
        if gen != self._gen:
            return
        self._output.setPlainText(accumulated)

    def _on_done(self, gen: int, translation: str) -> None:
        if gen != self._gen:
            return
        self._translation = translation
        self._output.setPlainText(translation)
        self._btn_save.setEnabled(bool(translation.strip()))
        self._status.setText("Готово. Можно сохранить перевод в файл.")

    def _on_failed(self, message: str) -> None:
        self._status.setText(f"Ошибка: {message}")

    # ------------------------------------------------------------------
    # Нижний ряд
    # ------------------------------------------------------------------

    def _on_save(self) -> None:
        if not self._translation.strip():
            return
        suggested = "перевод.txt"
        if self._src_path:
            p = Path(self._src_path)
            ext = ".docx" if p.suffix.lower() == ".docx" else ".txt"
            suggested = f"{p.stem}_перевод{ext}"
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить перевод", suggested,
            "Текст (*.txt);;Word (*.docx)"
        )
        if not path:
            return
        try:
            documents.save_text(path, self._translation)
            self._status.setText(f"Сохранено: {path}")
        except Exception as e:
            logger.error(f"Файлы: не удалось сохранить {path}: {e}")
            self._status.setText(f"Не удалось сохранить: {e}")

    def _on_copy(self) -> None:
        text = self._output.toPlainText()
        if text:
            QApplication.clipboard().setText(text)

    def _on_tts(self) -> None:
        text = self._output.toPlainText().strip()
        if not text or not self._tts:
            return
        from src.core.app_settings import LANG_VOICES
        tgt = self._tgt_combo.currentData().upper()
        voice = LANG_VOICES.get(tgt, self._tts.voice)
        tts = self._tts
        # Для длинного перевода озвучиваем начало, чтобы не тормозить.
        snippet = text[:2000]
        self._executor.submit(lambda: tts.play(tts.synthesize(snippet, voice=voice)))

    # ------------------------------------------------------------------
    # Drag & drop
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        urls = event.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if path:
                self._load_path(path)

    # ------------------------------------------------------------------
    # Тема
    # ------------------------------------------------------------------

    def apply_theme(self, c: dict) -> None:
        bg = c["bg"].name() if hasattr(c["bg"], "name") else c["bg"]
        self.setStyleSheet(f"""
            QWidget {{ background: {bg}; color: {c['text']}; }}
            QFrame#dl_lang_bar {{ background: {c['surface']}; border-radius: 10px; }}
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
            QFrame#dl_card {{ background: {c['surface']}; border-radius: 10px; }}
            QTextEdit#dl_input, QTextEdit#dl_output {{
                background: {bg}; color: {c['text']};
                border: 1px solid {c['hover']}; border-radius: 8px;
                padding: 8px; font-size: 15px;
            }}
            QPushButton#img_action_btn, QPushButton#dl_icon_btn {{
                background: {c['hover']}; color: {c['text']};
                border: none; border-radius: 6px; padding: 6px 12px; font-size: 13px;
            }}
            QPushButton#img_action_btn:hover, QPushButton#dl_icon_btn:hover {{
                background: {c['pressed']};
            }}
            QPushButton#dl_save_btn {{
                background: {c['accent']}; color: {bg};
                border: none; border-radius: 6px; padding: 6px 16px;
                font-size: 13px; font-weight: bold;
            }}
            QPushButton#dl_save_btn:disabled {{ background: {c['hover']}; color: {c['subtext']}; }}
            QLabel#dl_sub_info {{ color: {c['subtext']}; font-size: 12px; }}
        """)
