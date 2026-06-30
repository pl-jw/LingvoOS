"""
OCR — распознавание текста со скриншота экрана.

Используется в двух местах:
  - фолбек при двойном Ctrl+C, когда копирование не сработало (защищённый PDF) →
    скриншот активного окна → recognize()
  - явный скриншот-перевод по Ctrl+Shift+O → пользователь выделяет область мышкой →
    recognize_region(bbox)

Требует установленного Tesseract:  winget install UB-Mannheim.TesseractOCR
Если Tesseract недоступен — модуль сообщает об этом, но не падает.
"""
import ctypes
import ctypes.wintypes
from pathlib import Path
from typing import Optional

from loguru import logger


def _find_tesseract() -> Optional[str]:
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
        logger.error(f"OCR: ошибка скриншота активного окна: {e}")
        return None


def grab_region(bbox: tuple[int, int, int, int]):
    """Скриншот произвольной области экрана. bbox = (left, top, right, bottom)."""
    try:
        from PIL import ImageGrab

        if bbox[2] - bbox[0] < 5 or bbox[3] - bbox[1] < 5:
            return None
        return ImageGrab.grab(bbox=bbox)
    except Exception as e:
        logger.error(f"OCR: ошибка скриншота области: {e}")
        return None


def _ocr_image(img) -> str:
    if img is None or not _OCR_AVAILABLE:
        return ""
    try:
        import pytesseract
        text = pytesseract.image_to_string(img, lang="eng+rus").strip()
        if text:
            logger.info(f"OCR: распознано {len(text)} симв.")
        else:
            logger.debug("OCR: текст не распознан")
        return text
    except Exception as e:
        logger.error(f"OCR: ошибка распознавания: {e}")
        return ""


def recognize() -> str:
    """Делает скриншот активного окна и возвращает распознанный текст."""
    if not _OCR_AVAILABLE:
        return ""
    return _ocr_image(_grab_active_window())


def recognize_region(bbox: tuple[int, int, int, int]) -> str:
    """Распознаёт текст в указанной прямоугольной области экрана."""
    if not _OCR_AVAILABLE:
        return ""
    return _ocr_image(grab_region(bbox))
