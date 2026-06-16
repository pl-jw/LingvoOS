"""Тесты ThemeWatcher.

ОБУЧЕНИЕ:
- ThemeWatcher опрашивает реестр Windows каждые 3 секунды (не nativeEvent).
- _check() вызываем напрямую; _read_windows_theme мокируем через monkeypatch.
- theme_changed эмитируется только при смене значения — не при каждом опросе.
"""
import pytest
from PyQt6.QtWidgets import QApplication

import src.core.theme_watcher as tw_module
from src.core.theme_watcher import ThemeWatcher, _read_windows_theme


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def test_read_windows_theme_returns_valid(qapp) -> None:
    """_read_windows_theme() возвращает 'dark' или 'light'."""
    result = _read_windows_theme()
    assert result in ("dark", "light")


def test_emits_on_theme_change(qapp, monkeypatch) -> None:
    """_check() эмитирует theme_changed при смене темы."""
    w = ThemeWatcher()
    w._last_theme = "dark"

    fired = []
    w.theme_changed.connect(lambda: fired.append(1))

    monkeypatch.setattr(tw_module, "_read_windows_theme", lambda: "light")
    w._check()

    assert len(fired) == 1
    assert w._last_theme == "light"


def test_no_emit_when_theme_same(qapp, monkeypatch) -> None:
    """_check() не эмитирует, если тема не изменилась."""
    w = ThemeWatcher()
    w._last_theme = "dark"

    fired = []
    w.theme_changed.connect(lambda: fired.append(1))

    monkeypatch.setattr(tw_module, "_read_windows_theme", lambda: "dark")
    w._check()

    assert len(fired) == 0


def test_updates_last_theme_after_change(qapp, monkeypatch) -> None:
    """После эмита _last_theme обновляется до нового значения."""
    w = ThemeWatcher()
    w._last_theme = "light"

    monkeypatch.setattr(tw_module, "_read_windows_theme", lambda: "dark")
    w._check()

    assert w._last_theme == "dark"


def test_registry_error_returns_dark(qapp, monkeypatch) -> None:
    """Если реестр недоступен, _read_windows_theme возвращает 'dark' без краша."""
    import winreg
    monkeypatch.setattr(winreg, "OpenKey", lambda *a, **kw: (_ for _ in ()).throw(OSError("test")))
    result = _read_windows_theme()
    assert result == "dark"
