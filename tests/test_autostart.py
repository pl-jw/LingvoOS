"""Тесты автозапуска (src.core.autostart).

Только безопасные проверки: НЕ трогаем реальную запись автозапуска пользователя
в реестре (set_autostart работает с ключом _APP_NAME='LingvoOS')."""
from src.core import autostart


def test_startup_command_is_quoted():
    cmd = autostart._startup_command()
    assert cmd.startswith('"')
    assert cmd.endswith('"')


def test_is_autostart_enabled_returns_bool():
    # чтение реестра не меняет состояние
    assert isinstance(autostart.is_autostart_enabled(), bool)
