"""Тесты ThemeWatcher.

ОБУЧЕНИЕ:
- nativeEvent() можно вызвать напрямую, передав ctypes.addressof(msg) как message.
- ctypes.create_unicode_buffer(s) — C wide-string; переменная должна жить до конца вызова.
- Сигнал Qt → подключаем к lambda, проверяем длину списка.
"""
import ctypes
import pytest
from PyQt6.QtWidgets import QApplication

from src.core.theme_watcher import ThemeWatcher, WM_SETTINGCHANGE, _MSG


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def _call_native(watcher: ThemeWatcher, message: int = WM_SETTINGCHANGE,
                 text: str = "ImmersiveColorSet") -> list:
    fired = []
    watcher.theme_changed.connect(lambda: fired.append(1))
    buf = ctypes.create_unicode_buffer(text) if text else None
    msg = _MSG()
    msg.message = message
    msg.lParam  = ctypes.addressof(buf) if buf else 0
    watcher.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
    return fired


def test_emits_on_immersive_color_set(qapp) -> None:
    """WM_SETTINGCHANGE + 'ImmersiveColorSet' → theme_changed эмитируется."""
    assert len(_call_native(ThemeWatcher())) == 1


def test_no_emit_on_different_message(qapp) -> None:
    """Другое сообщение Windows → сигнал не эмитируется."""
    assert len(_call_native(ThemeWatcher(), message=0x0005)) == 0


def test_no_emit_on_other_setting_key(qapp) -> None:
    """WM_SETTINGCHANGE с ключом != 'ImmersiveColorSet' → нет эмита."""
    assert len(_call_native(ThemeWatcher(), text="Policy")) == 0


def test_no_emit_on_null_lparam(qapp) -> None:
    """lParam == 0 (null) → нет эмита."""
    fired = []
    w = ThemeWatcher()
    w.theme_changed.connect(lambda: fired.append(1))
    msg = _MSG()
    msg.message = WM_SETTINGCHANGE
    msg.lParam  = 0
    w.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
    assert len(fired) == 0


def test_no_emit_on_wrong_event_type(qapp) -> None:
    """Не-Windows event_type → сигнал не эмитируется."""
    fired = []
    w = ThemeWatcher()
    w.theme_changed.connect(lambda: fired.append(1))
    buf = ctypes.create_unicode_buffer("ImmersiveColorSet")
    msg = _MSG()
    msg.message = WM_SETTINGCHANGE
    msg.lParam  = ctypes.addressof(buf)
    w.nativeEvent(b"xcb_generic_event_t", ctypes.addressof(msg))
    assert len(fired) == 0
