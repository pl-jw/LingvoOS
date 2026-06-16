"""
Отслеживает смену системной темы Windows (dark/light).

ОБУЧЕНИЕ:
- Старый подход (nativeEvent + ctypes.cast на указатель MSG) вызывал segfault
  (0xC000041D) на некоторых версиях PyQt6/Windows из-за невалидного указателя.
- Новый подход: опрос реестра Windows каждые 3 секунды через QTimer.
  AppsUseLightTheme == 0 → dark, == 1 → light.
- winreg — стандартная библиотека Python, работает без C-расширений, безопасно.
- 3 секунды — допустимая задержка для смены темы (пользователь не замечает).
"""
import winreg

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from loguru import logger

_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
_REG_KEY  = "AppsUseLightTheme"


def _read_windows_theme() -> str:
    """Читает текущую тему из реестра. Возвращает 'dark' или 'light'."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH) as key:
            val, _ = winreg.QueryValueEx(key, _REG_KEY)
            return "light" if val == 1 else "dark"
    except Exception:
        return "dark"


class ThemeWatcher(QObject):
    """Отслеживает смену системной темы, эмитируя theme_changed при изменении.

    Использует опрос реестра каждые 3 секунды вместо WM_SETTINGCHANGE/ctypes,
    что исключает краши при невалидных указателях в nativeEvent.
    """

    theme_changed = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._last_theme = _read_windows_theme()
        self._timer = QTimer(self)
        self._timer.setInterval(3000)
        self._timer.timeout.connect(self._check)
        self._timer.start()
        logger.debug(f"ThemeWatcher: started (current theme: {self._last_theme})")

    def _check(self) -> None:
        current = _read_windows_theme()
        if current != self._last_theme:
            self._last_theme = current
            logger.debug(f"ThemeWatcher: theme changed → {current}")
            self.theme_changed.emit()
