"""
Вкладка «Изображения»: распознаёт текст на картинке (OCR) и переводит его.

Источник картинки — любой из четырёх:
  • открыть файл с диска
  • вставить из буфера обмена (Ctrl+V или кнопка)
  • перетащить файл в окно (drag & drop)
  • выделить область экрана (переиспользуем ScreenshotOverlay)

Всё сводится к одной PIL.Image: её показываем в превью и отдаём в OCR
(src.core.ocr), затем распознанный текст переводим тем же переводчиком, что и
вкладка «Текст». OCR и перевод идут в ThreadPoolExecutor, результат возвращается
в UI-поток через сигналы _ImgBridge.

Требует установленного Tesseract (иначе распознавание вернёт пустоту и покажется
подсказка). Для иврита нужен языковой пакет heb.
"""
from io import BytesIO

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QTextEdit, QFrame, QFileDialog, QApplication, QSizePolicy,
)
from PyQt6.QtCore import Qt, QObject, pyqtSignal
from PyQt6.QtGui import QPixmap, QImage
from loguru import logger

from src.core import ocr
from src.ui.translate_tab import _TARGET_LANGS

# Наборы языков для распознавания. Отсутствующие пакеты Tesseract отсеются сам
# (ocr._sanitize_lang), поэтому иврит можно предлагать даже до его установки.
_OCR_LANGS: list[tuple[str, str]] = [
    ("rus+eng", "Русский + Английский"),
    ("heb+eng", "Иврит + Английский"),
    ("heb",     "Иврит"),
    ("eng",     "Английский"),
    ("rus",     "Русский"),
]


class _ImgBridge(QObject):
    ocr_ready         = pyqtSignal(int, str)   # (gen, распознанный текст)
    translation_ready = pyqtSignal(int, str)   # (gen, перевод)


def _qimage_to_pil(qimg: QImage):
    """QImage → PIL.Image (для картинки из буфера/drag&drop)."""
    from PIL import Image
    qimg = qimg.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = qimg.width(), qimg.height()
    ptr = qimg.bits()
    ptr.setsize(h * w * 4)
    return Image.frombytes("RGBA", (w, h), bytes(ptr))


def _pil_to_pixmap(pil_img) -> QPixmap:
    buf = BytesIO()
    pil_img.convert("RGB").save(buf, "PNG")
    pix = QPixmap()
    pix.loadFromData(buf.getvalue())
    return pix


class ImageTranslateWidget(QWidget):
    """Экран OCR-перевода картинок в стиле DeepL: слева картинка + распознанный
    текст, справа перевод."""

    def __init__(self, translator, executor, app_settings, tts=None, parent=None) -> None:
        super().__init__(parent)
        self._translator = translator
        self._executor   = executor
        self._settings   = app_settings
        self._tts        = tts
        self._gen        = 0
        self._pil        = None          # текущая PIL.Image
        self._overlay    = None          # ссылка на ScreenshotOverlay (от GC)

        self._bridge = _ImgBridge()
        self._bridge.ocr_ready.connect(self._on_ocr_ready)
        self._bridge.translation_ready.connect(self._on_translation_ready)

        self.setAcceptDrops(True)
        self._build_ui()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # ── Верхняя панель: язык OCR + целевой язык перевода ──
        bar = QFrame()
        bar.setObjectName("dl_lang_bar")
        bar_l = QHBoxLayout(bar)
        bar_l.setContentsMargins(12, 6, 12, 6)
        bar_l.setSpacing(8)

        bar_l.addWidget(QLabel("Распознавать:"))
        self._ocr_combo = QComboBox()
        self._ocr_combo.setObjectName("dl_combo")
        for code, name in _OCR_LANGS:
            self._ocr_combo.addItem(name, code)
        self._ocr_combo.currentIndexChanged.connect(lambda _: self._recognize())
        bar_l.addWidget(self._ocr_combo)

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

        # ── Две колонки ──
        cols = QHBoxLayout()
        cols.setSpacing(12)

        # Левая: источники + превью + распознанный текст
        left = QFrame()
        left.setObjectName("dl_card")
        left_l = QVBoxLayout(left)
        left_l.setContentsMargins(12, 12, 12, 8)
        left_l.setSpacing(8)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self._btn_open = QPushButton("📂 Открыть")
        self._btn_open.setObjectName("img_action_btn")
        self._btn_open.clicked.connect(self._on_open)
        self._btn_paste = QPushButton("📋 Вставить")
        self._btn_paste.setObjectName("img_action_btn")
        self._btn_paste.clicked.connect(self._on_paste)
        self._btn_region = QPushButton("🖥 Область экрана")
        self._btn_region.setObjectName("img_action_btn")
        self._btn_region.clicked.connect(self._on_region)
        actions.addWidget(self._btn_open)
        actions.addWidget(self._btn_paste)
        actions.addWidget(self._btn_region)
        actions.addStretch()
        left_l.addLayout(actions)

        self._preview = QLabel("Открой картинку, вставь из буфера,\nперетащи файл сюда или выдели область экрана")
        self._preview.setObjectName("img_preview")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setMinimumHeight(150)
        self._preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._preview.setWordWrap(True)
        left_l.addWidget(self._preview, stretch=3)

        self._recognized = QTextEdit()
        self._recognized.setObjectName("dl_input")
        self._recognized.setPlaceholderText("Распознанный текст появится здесь (можно поправить и перевести заново)…")
        self._recognized.setMaximumHeight(120)
        left_l.addWidget(self._recognized, stretch=2)

        left_bottom = QHBoxLayout()
        left_bottom.setSpacing(6)
        self._btn_reocr = QPushButton("🔁 Распознать заново")
        self._btn_reocr.setObjectName("dl_icon_btn")
        self._btn_reocr.clicked.connect(self._recognize)
        self._btn_translate = QPushButton("Перевести →")
        self._btn_translate.setObjectName("dl_save_btn")
        self._btn_translate.clicked.connect(self._translate)
        left_bottom.addWidget(self._btn_reocr)
        left_bottom.addStretch()
        left_bottom.addWidget(self._btn_translate)
        left_l.addLayout(left_bottom)

        cols.addWidget(left, stretch=1)

        # Правая: перевод
        right = QFrame()
        right.setObjectName("dl_card")
        right_l = QVBoxLayout(right)
        right_l.setContentsMargins(12, 12, 12, 8)
        right_l.setSpacing(8)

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
        right_bottom.addWidget(self._btn_tts)
        right_bottom.addWidget(self._btn_copy)
        right_bottom.addStretch()
        right_l.addLayout(right_bottom)

        cols.addWidget(right, stretch=1)
        root.addLayout(cols)

        self._hint = QLabel("")
        self._hint.setObjectName("dl_sub_info")
        self._hint.setWordWrap(True)
        root.addWidget(self._hint)
        self._refresh_ocr_hint()

    def _refresh_ocr_hint(self) -> None:
        if not ocr.is_available():
            self._hint.setText("⚠ Распознавание не работает. " + ocr.unavailable_reason())
        else:
            langs = ocr.available_languages()
            self._hint.setText(
                "Установленные языки OCR: " + (", ".join(langs) if langs else "—")
                + ("" if "heb" in langs else "  (для иврита нужен пакет heb)")
            )

    # ------------------------------------------------------------------
    # Источники картинки
    # ------------------------------------------------------------------

    def _on_open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбери картинку", "",
            "Изображения (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff)"
        )
        if path:
            self._load_path(path)

    def _load_path(self, path: str) -> None:
        try:
            from PIL import Image
            self._set_image(Image.open(path))
        except Exception as e:
            logger.error(f"Изображения: не удалось открыть {path}: {e}")
            self._hint.setText(f"Не удалось открыть файл: {e}")

    def _on_paste(self) -> None:
        try:
            from PIL import ImageGrab
            data = ImageGrab.grabclipboard()
        except Exception as e:
            logger.error(f"Изображения: буфер обмена недоступен: {e}")
            data = None
        if isinstance(data, list) and data:          # скопированы файлы
            self._load_path(data[0])
        elif data is not None and not isinstance(data, list):
            self._set_image(data)                     # PIL.Image из буфера
        else:
            self._hint.setText("В буфере обмена нет картинки")

    def _on_region(self) -> None:
        from src.ui.screenshot_overlay import ScreenshotOverlay
        self._overlay = ScreenshotOverlay()
        self._overlay.region_selected.connect(self._on_region_selected)
        self._overlay.cancelled.connect(lambda: setattr(self, "_overlay", None))
        self._overlay.show()

    def _on_region_selected(self, bbox: tuple) -> None:
        self._overlay = None
        img = ocr.grab_region(bbox)
        if img is not None:
            self._set_image(img)

    def _set_image(self, pil_img) -> None:
        """Запоминает картинку, показывает превью и сразу запускает распознавание."""
        self._pil = pil_img
        pix = _pil_to_pixmap(pil_img)
        self._preview.setPixmap(
            pix.scaled(self._preview.width() or 360, 220,
                       Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
        )
        self._recognize()

    # ------------------------------------------------------------------
    # Drag & drop
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event) -> None:
        md = event.mimeData()
        if md.hasImage() or md.hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        md = event.mimeData()
        if md.hasUrls():
            path = md.urls()[0].toLocalFile()
            if path:
                self._load_path(path)
        elif md.hasImage():
            qimg = md.imageData()
            if isinstance(qimg, QImage) and not qimg.isNull():
                self._set_image(_qimage_to_pil(qimg))

    # ------------------------------------------------------------------
    # OCR + перевод (в потоке)
    # ------------------------------------------------------------------

    def _recognize(self) -> None:
        if self._pil is None:
            return
        if not ocr.is_available():
            self._refresh_ocr_hint()
            return
        self._gen += 1
        gen = self._gen
        img = self._pil
        lang = self._ocr_combo.currentData()
        self._recognized.setPlainText("Распознаю…")
        self._executor.submit(lambda: self._bridge.ocr_ready.emit(gen, ocr.recognize_pil(img, lang)))

    def _on_ocr_ready(self, gen: int, text: str) -> None:
        if gen != self._gen:
            return
        self._recognized.setPlainText(text)
        if text:
            self._translate()
        else:
            self._output.clear()
            self._hint.setText("Текст на картинке не распознан — проверь язык распознавания и качество изображения")

    def _translate(self) -> None:
        text = self._recognized.toPlainText().strip()
        if not text or not self._translator:
            return
        self._gen += 1
        gen = self._gen
        target = self._tgt_combo.currentData()
        translator = self._translator

        def _task() -> None:
            result = translator.translate(text, target_lang=target)
            self._bridge.translation_ready.emit(gen, result.translated_text)

        self._executor.submit(_task)

    def _on_translation_ready(self, gen: int, translation: str) -> None:
        if gen != self._gen:
            return
        self._output.setPlainText(translation)

    # ------------------------------------------------------------------
    # Правый нижний ряд
    # ------------------------------------------------------------------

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
        self._executor.submit(lambda: tts.play(tts.synthesize(text, voice=voice)))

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
            QLabel#img_preview {{
                background: {bg}; color: {c['subtext']};
                border: 2px dashed {c['hover']}; border-radius: 8px;
            }}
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
            QLabel#dl_sub_info {{ color: {c['subtext']}; font-size: 12px; }}
        """)
