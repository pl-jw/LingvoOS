"""Tests for system_theme — стабит winreg через sys.modules, чтобы suite работал на любой ОС.

ОБУЧЕНИЕ:
- winreg — Windows-only stdlib. Импортируется лениво ВНУТРИ функций модуля.
- monkeypatch.setitem(sys.modules, "winreg", fake) до importlib.reload — подсовывает
  стаб ДО того, как функция сделает `import winreg`.
- importlib.import_module + удаление из sys.modules — гарантия свежей загрузки.
"""
import sys
import types
import importlib

import pytest


def _install_fake_winreg(monkeypatch, *, theme_value=0, accent_value=0xFF89B4FA, raise_for=None):
    """Стабит winreg в sys.modules. raise_for: 'open' | 'query' | None."""
    def fake_open_key(hkey, sub, *args, **kwargs):
        if raise_for == "open":
            raise FileNotFoundError
        return object()

    def fake_query_value_ex(key, name):
        if raise_for == "query":
            raise FileNotFoundError
        if name == "AppsUseLightTheme":
            return (theme_value, 4)   # 4 = REG_DWORD
        if name == "AccentColor":
            return (accent_value, 4)
        raise FileNotFoundError

    fake = types.SimpleNamespace(
        HKEY_CURRENT_USER=0,
        OpenKey=fake_open_key,
        QueryValueEx=fake_query_value_ex,
    )
    monkeypatch.setitem(sys.modules, "winreg", fake)


@pytest.fixture
def fresh_module():
    """Возвращает функцию reimport. Зовём ПОСЛЕ установки стаба winreg."""
    def _reload():
        if "src.core.system_theme" in sys.modules:
            del sys.modules["src.core.system_theme"]
        return importlib.import_module("src.core.system_theme")
    return _reload


def test_theme_mode_dark_when_zero(monkeypatch, fresh_module) -> None:
    _install_fake_winreg(monkeypatch, theme_value=0)
    mod = fresh_module()
    assert mod.read_system_theme_mode() == "dark"


def test_theme_mode_light_when_one(monkeypatch, fresh_module) -> None:
    _install_fake_winreg(monkeypatch, theme_value=1)
    mod = fresh_module()
    assert mod.read_system_theme_mode() == "light"


def test_theme_mode_fallback_on_missing_key(monkeypatch, fresh_module) -> None:
    _install_fake_winreg(monkeypatch, raise_for="query")
    mod = fresh_module()
    assert mod.read_system_theme_mode() == "dark"


def test_theme_mode_fallback_when_winreg_absent(monkeypatch, fresh_module) -> None:
    # Стабим в None — import получит атрибут None, читаем как «нет модуля».
    monkeypatch.setitem(sys.modules, "winreg", None)
    mod = fresh_module()
    assert mod.read_system_theme_mode() == "dark"


def test_accent_color_parses_abgr_dword(monkeypatch, fresh_module) -> None:
    # Windows хранит цвет как 0xAABBGGRR (ABGR), мы парсим в #RRGGBB.
    # 0xFF89B4FA → byte0=FA, byte1=B4, byte2=89 → #FAB489
    _install_fake_winreg(monkeypatch, accent_value=0xFF89B4FA)
    mod = fresh_module()
    assert mod.read_accent_color() == "#FAB489"


def test_accent_color_parses_another_dword(monkeypatch, fresh_module) -> None:
    # 0xFF112233 → byte0=33, byte1=22, byte2=11 → #332211
    _install_fake_winreg(monkeypatch, accent_value=0xFF112233)
    mod = fresh_module()
    assert mod.read_accent_color() == "#332211"


def test_accent_color_fallback_on_error(monkeypatch, fresh_module) -> None:
    _install_fake_winreg(monkeypatch, raise_for="open")
    mod = fresh_module()
    assert mod.read_accent_color() == "#89B4FA"
