"""
Чтение системной темы и цвета акцента Windows.

ОБУЧЕНИЕ:
- winreg — stdlib только под Windows; импортируем лениво в каждой функции,
  чтобы модуль импортировался на Linux/CI без падения.
- HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize:
  AppsUseLightTheme (DWORD): 0 = тёмная, 1 = светлая.
- HKCU\\Software\\Microsoft\\Windows\\DWM:
  AccentColor (DWORD): формат 0xAABBGGRR (ABGR), не RRGGBB.
  Достаём байты: R = low8, G = bits 8..15, B = bits 16..23.
"""
from loguru import logger


_FALLBACK_MODE = "dark"
_FALLBACK_ACCENT = "#89B4FA"


def read_system_theme_mode() -> str:
    """Возвращает 'dark' или 'light'. На не-Windows / при ошибке → 'dark'."""
    try:
        import winreg  # type: ignore[import-not-found]
    except Exception:
        return _FALLBACK_MODE
    if winreg is None:
        return _FALLBACK_MODE
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return "light" if int(value) == 1 else "dark"
    except Exception as e:
        logger.debug(f"read_system_theme_mode: fallback ({e!r})")
        return _FALLBACK_MODE


def read_accent_color() -> str:
    """Возвращает '#RRGGBB' из Windows DWM. При ошибке → '#89B4FA'."""
    try:
        import winreg  # type: ignore[import-not-found]
    except Exception:
        return _FALLBACK_ACCENT
    if winreg is None:
        return _FALLBACK_ACCENT
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\DWM",
        )
        value, _ = winreg.QueryValueEx(key, "AccentColor")
        n = int(value)
        r = n & 0xFF
        g = (n >> 8) & 0xFF
        b = (n >> 16) & 0xFF
        return f"#{r:02X}{g:02X}{b:02X}"
    except Exception as e:
        logger.debug(f"read_accent_color: fallback ({e!r})")
        return _FALLBACK_ACCENT
