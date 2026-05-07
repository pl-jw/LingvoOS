"""
Захват текста из буфера обмена и обработка глобального хоткея.

ОБУЧЕНИЕ:
- pynput.keyboard.Listener слушает клавиатуру глобально через WH_KEYBOARD_LL хук.
- GlobalHotKeys сравнивает нажатые клавиши по СИМВОЛУ ('q'), а не по физической позиции.
  На русской раскладке Q-клавиша отдаёт 'й', и совпадения нет — хоткей не срабатывает.
- Решение: raw Listener + проверка по VK-коду (Virtual Key Code).
  VK-код — это физический номер клавиши (81 для Q), одинаков в любой раскладке.
- Callback — функция, переданная нами; вызывается при захвате текста.
- pyperclip.paste() читает буфер обмена синхронно.
"""
from typing import Callable, Optional
import pyperclip
from pynput.keyboard import Listener, Key, KeyCode
from loguru import logger


# VK-коды модификаторных клавиш (обе стороны клавиатуры + обобщённый вариант)
_CTRL_KEYS:  frozenset = frozenset({Key.ctrl,  Key.ctrl_l,  Key.ctrl_r})
_SHIFT_KEYS: frozenset = frozenset({Key.shift, Key.shift_l, Key.shift_r})
_ALT_KEYS:   frozenset = frozenset({Key.alt,   Key.alt_l,   Key.alt_r,
                                     Key.alt_gr})

# Специальные именованные клавиши pynput — не KeyCode, а Key enum.
_SPECIAL_KEY_NAMES: dict[str, Key] = {
    "tab": Key.tab, "esc": Key.esc, "enter": Key.enter,
    "space": Key.space, "backspace": Key.backspace, "delete": Key.delete,
    "insert": Key.insert, "home": Key.home, "end": Key.end,
    "page_up": Key.page_up, "page_down": Key.page_down,
    "up": Key.up, "down": Key.down, "left": Key.left, "right": Key.right,
    "f1": Key.f1,   "f2": Key.f2,   "f3": Key.f3,   "f4": Key.f4,
    "f5": Key.f5,   "f6": Key.f6,   "f7": Key.f7,   "f8": Key.f8,
    "f9": Key.f9,   "f10": Key.f10, "f11": Key.f11, "f12": Key.f12,
}


def _parse_hotkey(hotkey: str) -> dict:
    """
    Разбирает строку 'ctrl+shift+q' в словарь:
        {"ctrl": True, "shift": True, "alt": False,
         "vk": 81,        # для буквенных клавиш
         "special": None} # или Key.f5 для спецклавиш

    На Windows VK-код для буквы = ord(UPPERCASE_LETTER):
        Q → ord('Q') = 81, независимо от языковой раскладки.
    """
    result = {"ctrl": False, "shift": False, "alt": False, "vk": None, "special": None}
    for part in [p.strip().lower() for p in hotkey.split("+")]:
        if part in ("ctrl", "control"):
            result["ctrl"] = True
        elif part == "shift":
            result["shift"] = True
        elif part in ("alt", "altgr"):
            result["alt"] = True
        elif part in _SPECIAL_KEY_NAMES:
            result["special"] = _SPECIAL_KEY_NAMES[part]
        elif len(part) == 1:
            # Обычная буква или цифра: используем VK-код.
            # На Windows VK для A-Z совпадает с ASCII кодом заглавной буквы.
            result["vk"] = ord(part.upper())
    return result


def _key_id(key):
    """Идентификатор клавиши для отслеживания в pressed-сете.

    Для KeyCode возвращаем vk (если есть) или сам объект.
    Для Key-enum — сам enum.
    Это нужно, чтобы одна и та же клавиша при нажатии и отпускании
    давала одинаковый идентификатор в set.
    """
    if isinstance(key, KeyCode):
        return key.vk if key.vk is not None else key
    return key


class CaptureService:
    """Сервис захвата текста через хоткей и буфер обмена.

    Жизненный цикл:
        capture = CaptureService(hotkey="ctrl+shift+q")
        capture.on_capture(my_callback)
        capture.start()
        ...
        capture.stop()
    """

    def __init__(self, hotkey: str = "ctrl+shift+q") -> None:
        self.raw_hotkey = hotkey
        self._spec = _parse_hotkey(hotkey)
        self._callback: Optional[Callable[[str], None]] = None
        self._listener: Optional[Listener] = None
        self._pressed: set = set()
        logger.info(f"CaptureService initialized: '{hotkey}' → VK spec: {self._spec}")

    def on_capture(self, callback: Callable[[str], None]) -> None:
        """Регистрирует функцию, которая вызовется с захваченным текстом."""
        self._callback = callback

    def _matches(self, key) -> bool:
        """Проверяет: набор нажатых клавиш совпадает с хоткеем?

        Вызывается при каждом нажатии — только последняя нажатая клавиша
        должна быть «триггерной» (буква/спецклавиша), модификаторы уже держатся.
        """
        spec = self._spec

        ctrl_ok  = (not spec["ctrl"])  or any(k in self._pressed for k in _CTRL_KEYS)
        shift_ok = (not spec["shift"]) or any(k in self._pressed for k in _SHIFT_KEYS)
        alt_ok   = (not spec["alt"])   or any(k in self._pressed for k in _ALT_KEYS)

        # Триггерная клавиша — проверяем текущую нажатую.
        if spec["vk"] is not None:
            trigger_ok = isinstance(key, KeyCode) and key.vk == spec["vk"]
        elif spec["special"] is not None:
            trigger_ok = key == spec["special"]
        else:
            trigger_ok = False

        return ctrl_ok and shift_ok and alt_ok and trigger_ok

    def _on_press(self, key) -> None:
        self._pressed.add(_key_id(key))
        if self._matches(key):
            self._on_hotkey()

    def _on_release(self, key) -> None:
        self._pressed.discard(_key_id(key))

    def _on_hotkey(self) -> None:
        """Вызывается при срабатывании хоткея."""
        try:
            text = pyperclip.paste()
        except Exception as e:
            logger.error(f"Не удалось прочитать буфер обмена: {e}")
            return

        if not text or not text.strip():
            logger.debug("Буфер пуст — ничего не делаем")
            return

        preview = text[:80].replace("\n", " ")
        logger.info(f"Захвачен текст ({len(text)} симв.): {preview!r}")

        if self._callback is None:
            logger.warning("Callback не зарегистрирован — текст потерян")
            return

        self._callback(text)

    def start(self) -> None:
        """Запускает слушатель в фоновом потоке."""
        if self._listener is not None:
            logger.warning("CaptureService уже запущен")
            return
        self._listener = Listener(on_press=self._on_press, on_release=self._on_release)
        self._listener.start()
        logger.info(f"CaptureService слушает '{self.raw_hotkey}'")

    def stop(self) -> None:
        """Останавливает слушатель."""
        if self._listener is None:
            return
        self._listener.stop()
        self._listener = None
        self._pressed.clear()
        logger.info("CaptureService остановлен")
