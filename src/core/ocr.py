"""
OCR — распознавание текста со скриншота активного окна.

Используется как фолбек при двойном Ctrl+C, когда копирование не сработало
(защищённый PDF и т.п.): делаем скриншот → Tesseract OCR → текст.

Требует установленного Tesseract:  winget install UB-Mannheim.TesseractOCR
Если Tesseract недоступен — модуль сообщает об этом, но не падает.
"""
import ctypes
import ctypes.wintypes
from pathlib import Path

from loguru import logger


def _find_tesseract() -> str | None:
    """Ищет tesseract.exe в стандартных путях Windows."""
    candidates = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for p in candidates:
        if Path(p).exists():
            return p
    return None


_TESSERACT_PATH = _find_tesseract()

if _TESSERACT_PATH:
    try:
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = _TESSERACT_PATH
        _OCR_AVAILABLE = True
        logger.info(f"OCR: Tesseract найден: {_TESSERACT_PATH}")
    except ImportError:
        _OCR_AVAILABLE = False
        logger.warning("OCR: pytesseract не установлен — pip install pytesseract")
else:
    _OCR_AVAILABLE = False
    logger.warning(
        "OCR: Tesseract не найден — winget install UB-Mannheim.TesseractOCR"
    )


def is_available() -> bool:
    return _OCR_AVAILABLE


def _grab_active_window():
    """Скриншот активного окна. Возвращает PIL.Image или None."""
    try:
        from PIL import ImageGrab

        hwnd = ctypes.windll.user32.GetForegroundWindow()
        rect = ctypes.wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))

        bbox = (rect.left, rect.top, rect.right, rect.bottom)
        if bbox[2] - bbox[0] < 50 or bbox[3] - bbox[1] < 50:
            return None

        return ImageGrab.grab(bbox=bbox)
    except Exception as e:
        logger.error(f"OCR: ошибка скриншота: {e}")
        return None


def recognize() -> str:
    """Делает скриншот активного окна и возвращает распознанный текст."""
    if not _OCR_AVAILABLE:
        return ""

    img = _grab_active_window()
    if img is None:
        return ""

    try:
        import pytesseract
        text = pytesseract.image_to_string(img, lang="eng+rus")
        text = text.strip()
        if text:
            logger.info(f"OCR: распознано {len(text)} симв.")
        else:
            logger.debug("OCR: текст не распознан")
        return text
    except Exception as e:
        logger.error(f"OCR: ошибка распознавания: {e}")
        return ""
