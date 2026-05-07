"""
Тесты autostart — с мок-реестром.

ОБУЧЕНИЕ:
- winreg — стандартный модуль Python для работы с реестром Windows.
- Мы НЕ пишем в реальный реестр в тестах: patch заменяет функции winreg
  на объекты-заглушки. Реестр пользователя остаётся нетронутым.
- patch.object(module, "attr") — патчит атрибут внутри уже импортированного
  модуля. Это надёжнее строки "winreg.OpenKey", т.к. не зависит от того,
  как модуль был импортирован (import winreg vs from winreg import ...).
"""
import winreg
from unittest.mock import patch, MagicMock, call

import pytest

from src.core import autostart as autostart_module
from src.core.autostart import is_autostart_enabled, set_autostart


# Хелпер: создаёт context-manager mock для winreg.OpenKey
def _mock_key():
    key = MagicMock()
    key.__enter__ = lambda s: key
    key.__exit__ = MagicMock(return_value=False)
    return key


# --- is_autostart_enabled ---

def test_is_enabled_returns_true_when_value_exists() -> None:
    """Если QueryValueEx не бросает — запись есть, возвращаем True."""
    with patch.object(autostart_module.winreg, "OpenKey", return_value=_mock_key()), \
         patch.object(autostart_module.winreg, "QueryValueEx", return_value=("cmd", 1)):
        assert is_autostart_enabled() is True


def test_is_enabled_returns_false_when_key_missing() -> None:
    """Если OpenKey бросает OSError — записи нет, возвращаем False."""
    with patch.object(autostart_module.winreg, "OpenKey", side_effect=OSError):
        assert is_autostart_enabled() is False


def test_is_enabled_returns_false_when_value_missing() -> None:
    """Если OpenKey открылся, но QueryValueEx бросает OSError — нет записи."""
    with patch.object(autostart_module.winreg, "OpenKey", return_value=_mock_key()), \
         patch.object(autostart_module.winreg, "QueryValueEx", side_effect=OSError):
        assert is_autostart_enabled() is False


# --- set_autostart(enabled=True) ---

def test_set_autostart_enable_calls_set_value() -> None:
    """Включение автозапуска → SetValueEx с именем 'LingvoOS'."""
    with patch.object(autostart_module.winreg, "OpenKey", return_value=_mock_key()), \
         patch.object(autostart_module.winreg, "SetValueEx") as mock_set:
        set_autostart(True)
        assert mock_set.called
        args = mock_set.call_args[0]
        assert args[1] == "LingvoOS"                # имя записи
        assert args[3] == winreg.REG_SZ             # тип: строка
        assert "main.py" in args[4]                 # путь к скрипту


# --- set_autostart(enabled=False) ---

def test_set_autostart_disable_calls_delete_value() -> None:
    """Выключение автозапуска → DeleteValue с именем 'LingvoOS'."""
    with patch.object(autostart_module.winreg, "OpenKey", return_value=_mock_key()), \
         patch.object(autostart_module.winreg, "DeleteValue") as mock_del:
        set_autostart(False)
        mock_del.assert_called_once()
        assert mock_del.call_args[0][1] == "LingvoOS"


def test_set_autostart_disable_ignores_missing_value() -> None:
    """Если удаляемого значения нет — не падаем."""
    with patch.object(autostart_module.winreg, "OpenKey", return_value=_mock_key()), \
         patch.object(autostart_module.winreg, "DeleteValue", side_effect=OSError):
        set_autostart(False)   # не должно бросить исключение
