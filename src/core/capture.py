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
import time
import threading
from typing import Callable, Optional
import pyperclip
from pynput.keyboard import Listener, Key, KeyCode, Controller as KbdController
from pynput import mouse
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


class SelectionCaptureService:
    """Захватывает текст по выделению: Space зажат + drag мышкой.

    Жизненный цикл:
        sel = SelectionCaptureService()
        sel.on_capture(callback)
        sel.enabled = True
        sel.start()
        ...
        sel.stop()
    """

    def __init__(self, min_len: int = 2, cooldown_ms: int = 500) -> None:
        self._callback: Optional[Callable[[str], None]] = None
        self._kb_listener: Optional[Listener] = None
        self._mouse_listener = None
        self._pressed: set = set()
        self._mouse_down_pos: Optional[tuple] = None
        self.enabled: bool = False
        self.min_len: int = min_len
        self.cooldown_ms: int = cooldown_ms
        self._last_capture_ts: float = 0.0

    def on_capture(self, callback: Callable[[str], None]) -> None:
        self._callback = callback

    def start(self) -> None:
        """Запускает слушатели клавиатуры и мыши в фоновых потоках."""
        if self._kb_listener is not None:
            return
        self._kb_listener = Listener(
            on_press=self._on_kb_press,
            on_release=self._on_kb_release,
        )
        self._mouse_listener = mouse.Listener(on_click=self._on_mouse_click)
        self._kb_listener.start()
        self._mouse_listener.start()
        logger.info("SelectionCaptureService запущен")

    def stop(self) -> None:
        """Останавливает слушатели."""
        if self._kb_listener:
            self._kb_listener.stop()
            self._kb_listener = None
        if self._mouse_listener:
            self._mouse_listener.stop()
            self._mouse_listener = None
        self._pressed.clear()
        logger.info("SelectionCaptureService остановлен")

    def _on_kb_press(self, key) -> None:
        self._pressed.add(_key_id(key))

    def _on_kb_release(self, key) -> None:
        self._pressed.discard(_key_id(key))

    def _on_mouse_click(self, x, y, button, pressed) -> None:
        from pynput.mouse import Button as MouseButton
        if button != MouseButton.left:
            return
        if pressed:
            self._mouse_down_pos = (x, y)
            return
        if not self.enabled:
            return
        if Key.space not in self._pressed:
            return
        if self._mouse_down_pos is None:
            return
        dx = x - self._mouse_down_pos[0]
        dy = y - self._mouse_down_pos[1]
        if dx * dx + dy * dy < 25:   # порог: 5px
            return
        self._read_selection()

    def _grab_clipboard_text(self, old: str) -> str:
        """Жмёт Ctrl+C, ждёт OS-обработки, читает буфер.
        Восстанавливать буфер должен вызывающий код.
        """
        time.sleep(0.05)
        ctrl = KbdController()
        ctrl.press(Key.ctrl)
        ctrl.press(KeyCode.from_char('c'))
        ctrl.release(KeyCode.from_char('c'))
        ctrl.release(Key.ctrl)
        time.sleep(0.1)
        return pyperclip.paste()

    def _read_selection(self) -> None:
        """Читает выделенный текст через Ctrl+C. Сохраняет и восстанавливает буфер.

        Фильтры: пустой/whitespace, совпадение со старым буфером,
        len < min_len, повторный вызов внутри cooldown_ms.
        """
        try:
            old = pyperclip.paste()
        except Exception:
            old = ""
        try:
            text = self._grab_clipboard_text(old)
            if not text or not text.strip() or text == old:
                return
            if len(text.strip()) < self.min_len:
                return
            now = time.monotonic()
            if (now - self._last_capture_ts) * 1000 < self.cooldown_ms:
                return
            self._last_capture_ts = now
            if self._callback is not None:
                self._callback(text)
        except Exception as e:
            logger.error(f"SelectionCapture: ошибка чтения выделения: {e}")
        finally:
            try:
                time.sleep(0.05)
                pyperclip.copy(old)
            except Exception:
                pass


_VK_C = 67  # Virtual Key Code для клавиши C


class DoubleCCService:
    """Двойной Ctrl+C: копирует + переводит, с OCR-фолбеком.

    Поток:
      1-й Ctrl+C → сохраняет clipboard «до копирования»
      2-й Ctrl+C (в пределах double_tap_ms) →
        - clipboard изменился → text_callback(новый текст)
        - clipboard НЕ изменился → OCR скриншот → text_callback(OCR-текст)
    """

    def __init__(self, double_tap_ms: int = 500) -> None:
        self._text_callback: Optional[Callable[[str], None]] = None
        self._listener: Optional[Listener] = None
        self._pressed: set = set()
        self._last_cc_time: float = 0.0
        self._clipboard_before: str = ""
        self._double_tap_ms = double_tap_ms
        self.enabled: bool = True

    def on_capture(self, callback: Callable[[str], None]) -> None:
        self._text_callback = callback

    def _is_ctrl_c(self, key) -> bool:
        if not any(k in self._pressed for k in _CTRL_KEYS):
            return False
        return isinstance(key, KeyCode) and key.vk == _VK_C

    def _on_press(self, key) -> None:
        self._pressed.add(_key_id(key))
        if self.enabled and self._is_ctrl_c(key):
            self._handle_ctrl_c()

    def _on_release(self, key) -> None:
        self._pressed.discard(_key_id(key))

    def _handle_ctrl_c(self) -> None:
        now = time.monotonic()
        elapsed_ms = (now - self._last_cc_time) * 1000

        if elapsed_ms < self._double_tap_ms and self._last_cc_time > 0:
            self._last_cc_time = 0.0
            threading.Timer(0.15, self._check_and_emit).start()
        else:
            try:
                self._clipboard_before = pyperclip.paste()
            except Exception:
                self._clipboard_before = ""
            self._last_cc_time = now

    def _check_and_emit(self) -> None:
        """Вызывается через 150мс после второго Ctrl+C (в отдельном потоке)."""
        try:
            text = pyperclip.paste()
        except Exception:
            text = ""

        if text and text.strip() and text != self._clipboard_before:
            logger.info(f"DoubleCС: clipboard changed ({len(text)} симв.)")
            if self._text_callback:
                self._text_callback(text)
            return

        logger.info("DoubleCC: clipboard не изменился — пробуем OCR")
        try:
            from src.core.ocr import recognize
            ocr_text = recognize()
            if ocr_text and self._text_callback:
                self._text_callback(ocr_text)
            elif not ocr_text:
                logger.warning("DoubleCC: OCR не вернул текст")
        except Exception as e:
            logger.error(f"DoubleCC: OCR ошибка: {e}")

    def start(self) -> None:
        if self._listener is not None:
            return
        self._listener = Listener(on_press=self._on_press, on_release=self._on_release)
        self._listener.start()
        logger.info("DoubleCCService запущен")

    def stop(self) -> None:
        if self._listener is None:
            return
        self._listener.stop()
        self._listener = None
        self._pressed.clear()
        logger.info("DoubleCCService остановлен")


class HotkeyTrigger:
    """Глобальный хоткей → callback без аргументов (буфер обмена не трогает).

    Использование:
        h = HotkeyTrigger("ctrl+shift+o")
        h.on_trigger(my_callback)
        h.start()
    """

    def __init__(self, hotkey: str) -> None:
        self.raw_hotkey = hotkey
        self._spec = _parse_hotkey(hotkey)
        self._callback: Optional[Callable[[], None]] = None
        self._listener: Optional[Listener] = None
        self._pressed: set = set()
        logger.info(f"HotkeyTrigger initialized: '{hotkey}' → VK spec: {self._spec}")

    def on_trigger(self, callback: Callable[[], None]) -> None:
        self._callback = callback

    def _matches(self, key) -> bool:
        spec = self._spec
        ctrl_ok  = (not spec["ctrl"])  or any(k in self._pressed for k in _CTRL_KEYS)
        shift_ok = (not spec["shift"]) or any(k in self._pressed for k in _SHIFT_KEYS)
        alt_ok   = (not spec["alt"])   or any(k in self._pressed for k in _ALT_KEYS)
        if spec["vk"] is not None:
            trigger_ok = isinstance(key, KeyCode) and key.vk == spec["vk"]
        elif spec["special"] is not None:
            trigger_ok = key == spec["special"]
        else:
            trigger_ok = False
        return ctrl_ok and shift_ok and alt_ok and trigger_ok

    def _on_press(self, key) -> None:
        self._pressed.add(_key_id(key))
        if self._matches(key) and self._callback:
            self._callback()

    def _on_release(self, key) -> None:
        self._pressed.discard(_key_id(key))

    def start(self) -> None:
        if self._listener is not None:
            return
        self._listener = Listener(on_press=self._on_press, on_release=self._on_release)
        self._listener.start()
        logger.info(f"HotkeyTrigger слушает '{self.raw_hotkey}'")

    def stop(self) -> None:
        if self._listener is None:
            return
        self._listener.stop()
        self._listener = None
        self._pressed.clear()
        logger.info("HotkeyTrigger остановлен")
