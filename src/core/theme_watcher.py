"""
Windows WM_SETTINGCHANGE listener — реагирует на смену системной темы и accent color.

ОБУЧЕНИЕ:
- nativeEvent(event_type, message) — перехват нативных сообщений ОС в Qt-окне.
  На Windows event_type == b"windows_generic_MSG"; message — sip.voidptr на MSG.
- WM_SETTINGCHANGE (0x001A) — широковещательное сообщение при изменении настроек.
  lParam → строка-ключ; "ImmersiveColorSet" означает смену темы/акцента.
- ctypes.cast(ptr, POINTER(T)).contents — разыменование указателя в Python-объект.
- Qt.WindowType.Tool + winId() — создаём HWND без отображения в taskbar.
- QTimer.singleShot(0, ...) откладывает winId() до первого тика event loop.
  В тестах event loop не запускается → вызов не происходит → нет crash.
  В production после app.exec() сразу срабатывает → HWND создаётся.
"""
import ctypes

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QWidget


WM_SETTINGCHANGE = 0x001A


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd",    ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam",  ctypes.c_size_t),
        ("lParam",  ctypes.c_size_t),
        ("time",    ctypes.c_ulong),
        ("pt",      _POINT),
    ]


class ThemeWatcher(QWidget):
    """Скрытое Qt-окно, перехватывающее WM_SETTINGCHANGE.

    HWND создаётся лениво на первом тике event loop через QTimer.singleShot.
    Это позволяет безопасно инстанцировать в тестах (без event loop → нет HWND,
    но nativeEvent() вызывается напрямую и работает корректно).
    """

    theme_changed = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Tool)
        # Defer HWND creation to event loop start — safe in headless test envs.
        QTimer.singleShot(0, self._ensure_hwnd)

    def _ensure_hwnd(self) -> None:
        """Force-create the native HWND so OS delivers WM_SETTINGCHANGE here."""
        try:
            self.winId()
        except Exception:
            pass

    def nativeEvent(self, event_type: bytes, message) -> tuple[bool, int]:
        if event_type == b"windows_generic_MSG":
            msg = ctypes.cast(int(message), ctypes.POINTER(_MSG)).contents
            if msg.message == WM_SETTINGCHANGE:
                txt = ""
                if msg.lParam:
                    txt = ctypes.cast(msg.lParam, ctypes.c_wchar_p).value or ""
                if txt == "ImmersiveColorSet":
                    self.theme_changed.emit()
        return super().nativeEvent(event_type, message)
