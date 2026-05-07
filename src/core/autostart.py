"""
Автозапуск LingvoOS при старте Windows через реестр.

ОБУЧЕНИЕ:
- HKEY_CURRENT_USER\\...\\Run — стандартное место для автозапуска текущего пользователя.
  Не требует прав администратора (в отличие от HKEY_LOCAL_MACHINE).
- winreg.OpenKey(root, path, 0, access) — открывает ключ реестра.
  KEY_READ / KEY_WRITE — флаги доступа.
- winreg.QueryValueEx(key, name) — читает значение по имени.
- winreg.SetValueEx(key, name, 0, type, value) — записывает строковое значение (REG_SZ).
- winreg.DeleteValue(key, name) — удаляет значение.
- pythonw.exe вместо python.exe: запускает скрипт без консольного окна.
"""
import sys
import winreg
from pathlib import Path

_REG_KEY  = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APP_NAME = "LingvoOS"


def _startup_command() -> str:
    """Строка запуска для реестра.

    Frozen (.exe): просто путь к .exe — он запускается напрямую.
    Dev (python main.py): pythonw.exe + путь к main.py (без консольного окна).
    """
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'

    python  = Path(sys.executable)
    pythonw = python.parent / "pythonw.exe"
    exe     = pythonw if pythonw.exists() else python
    main_script = Path(__file__).resolve().parent.parent.parent / "main.py"
    return f'"{exe}" "{main_script}"'


def is_autostart_enabled() -> bool:
    """Проверяет, есть ли запись LingvoOS в реестре автозапуска."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_KEY) as key:
            winreg.QueryValueEx(key, _APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool) -> None:
    """Добавляет или удаляет запись автозапуска в реестре."""
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, _REG_KEY, 0, winreg.KEY_WRITE
    ) as key:
        if enabled:
            winreg.SetValueEx(key, _APP_NAME, 0, winreg.REG_SZ, _startup_command())
        else:
            try:
                winreg.DeleteValue(key, _APP_NAME)
            except OSError:
                pass   # ключа не было — и не нужно
