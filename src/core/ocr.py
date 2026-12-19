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
    """Ищет tesseract.exe: PATH и стандартные пути установки UB-Mannheim.

    Намеренно НЕ подхватываем старые сборки, вшитые в другие программы
    (напр. Tesseract 3.02 в Subtitle Edit) — они без иврита и с несовместимым
    форматом языковых данных."""
    import os
    import shutil

    # 1) Явный путь из переменной окружения — можно поставить Tesseract куда угодно
    #    (напр. на диск E:) и указать: TESSERACT_CMD=E:\Tesseract-OCR\tesseract.exe
    env_path = os.environ.get("TESSERACT_CMD", "").strip('"')
    if env_path and Path(env_path).exists():
        return env_path

    # 2) PATH
    from_path = shutil.which("tesseract")
    if from_path:
        return from_path

    # 3) Стандартные места установки UB-Mannheim
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        os.path.join(local, "Programs", "Tesseract-OCR", "tesseract.exe"),
    ]
    for p in candidates:
        if p and Path(p).exists():
            return p
    return None


_TESSERACT_PATH = _find_tesseract()
# Причина недоступности — готовая фраза для UI. Пустая строка = OCR работает.
# Нужна потому, что раньше любой сбой выдавался за «Tesseract не установлен»,
# и это отправляло переустанавливать уже установленный Tesseract.
_OCR_ERROR = ""

if _TESSERACT_PATH:
    try:
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = _TESSERACT_PATH
        _OCR_AVAILABLE = True
        logger.info(f"OCR: Tesseract найден: {_TESSERACT_PATH}")
    except Exception as e:
        # Не только ImportError: в собранном exe сюда прилетал ImportError от
        # pandas, оставшегося без исключённого numpy. Сообщаем настоящую причину.
        _OCR_AVAILABLE = False
        _OCR_ERROR = (
            f"Tesseract найден ({_TESSERACT_PATH}), но модуль pytesseract "
            f"не загрузился: {type(e).__name__}: {e}"
        )
        logger.warning(f"OCR: {_OCR_ERROR}")
else:
    _OCR_AVAILABLE = False
    _OCR_ERROR = (
        "Tesseract OCR не установлен — установи: "
        "winget install UB-Mannheim.TesseractOCR"
    )
    logger.warning(f"OCR: {_OCR_ERROR}")


def is_available() -> bool:
    return _OCR_AVAILABLE


def unavailable_reason() -> str:
    """Почему OCR не работает — готовый текст для UI ('' если всё в порядке)."""
    return _OCR_ERROR


_LANGS_CACHE: Optional[list[str]] = None


def available_languages() -> list[str]:
    """Список установленных в Tesseract языков (напр. ['eng', 'rus', 'heb']).
    Пустой список — Tesseract недоступен."""
    global _LANGS_CACHE
    if _LANGS_CACHE is not None:
        return _LANGS_CACHE
    if not _OCR_AVAILABLE:
        _LANGS_CACHE = []
        return _LANGS_CACHE
    try:
        import pytesseract
        _LANGS_CACHE = [lang for lang in pytesseract.get_languages(config="") if lang != "osd"]
    except Exception as e:
        logger.error(f"OCR: не удалось получить список языков: {e}")
        _LANGS_CACHE = []
    return _LANGS_CACHE


def _sanitize_lang(lang: str) -> str:
    """Оставляет только реально установленные языки из запроса 'rus+eng+heb',
    чтобы Tesseract не падал на отсутствующем пакете. Если ни один не установлен —
    возвращает запрос как есть (пусть Tesseract сам решит)."""
    installed = available_languages()
    if not installed:
        return lang
    wanted = [p for p in lang.split("+") if p in installed]
    return "+".join(wanted) if wanted else installed[0]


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


def _ocr_image(img, lang: str = "rus+eng") -> str:
    if img is None or not _OCR_AVAILABLE:
        return ""
    try:
        import pytesseract
        text = pytesseract.image_to_string(img, lang=_sanitize_lang(lang)).strip()
        if text:
            logger.info(f"OCR: распознано {len(text)} симв. (lang={lang})")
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


def recognize_region(bbox: tuple[int, int, int, int], lang: str = "rus+eng") -> str:
    """Распознаёт текст в указанной прямоугольной области экрана."""
    if not _OCR_AVAILABLE:
        return ""
    return _ocr_image(grab_region(bbox), lang)


def recognize_pil(img, lang: str = "rus+eng") -> str:
    """Распознаёт текст в готовой PIL.Image (из буфера обмена или drag&drop)."""
    return _ocr_image(img, lang)
