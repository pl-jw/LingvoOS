"""
Тесты CaptureService.

ОБУЧЕНИЕ:
- В тестах НЕЛЬЗЯ полагаться на реальную клавиатуру (на CI её нет, и это медленно).
- monkeypatch — фикстура pytest, которая временно подменяет функции/атрибуты,
  а после теста возвращает оригиналы. Идеально для подмены I/O в тестах.
- Мы вызываем _on_hotkey() напрямую — это «приватный» метод (с подчёркиванием),
  но в тестах так делать допустимо: мы тестируем поведение, не публичный API.
- _matches() тестируем напрямую: симулируем пресет нажатых клавиш + новую клавишу.
"""
import pytest
from pynput.keyboard import Key, KeyCode
from pynput.mouse import Button as MouseButton
from unittest.mock import MagicMock

from src.core.capture import CaptureService, SelectionCaptureService, _parse_hotkey
from src.core import capture as capture_module


# --- Тесты разбора хоткея ---

def test_parse_hotkey_basic() -> None:
    """ctrl+shift+q → модификаторы + VK 81 (Q)."""
    spec = _parse_hotkey("ctrl+shift+q")
    assert spec["ctrl"] is True
    assert spec["shift"] is True
    assert spec["alt"] is False
    assert spec["vk"] == ord("Q")   # 81
    assert spec["special"] is None


def test_parse_hotkey_ctrl_alt() -> None:
    """ctrl+alt+q → модификаторы alt+ctrl, без shift."""
    spec = _parse_hotkey("ctrl+alt+q")
    assert spec["ctrl"] is True
    assert spec["shift"] is False
    assert spec["alt"] is True
    assert spec["vk"] == 81


def test_parse_hotkey_function_key() -> None:
    """ctrl+f5 → модификатор ctrl, специальная клавиша Key.f5."""
    spec = _parse_hotkey("ctrl+f5")
    assert spec["ctrl"] is True
    assert spec["special"] == Key.f5
    assert spec["vk"] is None


def test_parse_hotkey_case_insensitive() -> None:
    """Регистр в строке не важен."""
    spec = _parse_hotkey("CTRL+SHIFT+Q")
    assert spec["ctrl"] is True
    assert spec["shift"] is True
    assert spec["vk"] == 81


def test_parse_hotkey_strips_spaces() -> None:
    """Пробелы вокруг '+' игнорируются."""
    spec = _parse_hotkey(" ctrl + shift + q ")
    assert spec["ctrl"] is True
    assert spec["vk"] == 81


# --- Тесты сервиса ---

def test_capture_service_initializes() -> None:
    """Сервис создаётся, raw_hotkey сохраняется, spec разобран корректно."""
    s = CaptureService(hotkey="ctrl+shift+q")
    assert s.raw_hotkey == "ctrl+shift+q"
    assert s._spec["ctrl"] is True
    assert s._spec["shift"] is True
    assert s._spec["vk"] == 81


def test_capture_matches_correct_vk(monkeypatch: pytest.MonkeyPatch) -> None:
    """Хоткей срабатывает когда нажата нужная комбинация по VK-коду."""
    s = CaptureService(hotkey="ctrl+shift+q")

    # Симулируем: Ctrl и Shift уже нажаты (по _key_id)
    s._pressed.add(Key.ctrl_l)
    s._pressed.add(Key.shift_l)

    # Нажимаем клавишу Q по VK-коду 81, char='й' (русская раскладка)
    q_key_russian = KeyCode.from_vk(81)

    assert s._matches(q_key_russian) is True


def test_capture_does_not_match_wrong_vk(monkeypatch: pytest.MonkeyPatch) -> None:
    """Хоткей НЕ срабатывает при неверной клавише."""
    s = CaptureService(hotkey="ctrl+shift+q")
    s._pressed.add(Key.ctrl_l)
    s._pressed.add(Key.shift_l)

    w_key = KeyCode.from_vk(87)   # W, не Q
    assert s._matches(w_key) is False


def test_capture_does_not_match_missing_modifier() -> None:
    """Хоткей не срабатывает если не зажат нужный модификатор."""
    s = CaptureService(hotkey="ctrl+shift+q")
    # Shift НЕ нажат
    s._pressed.add(Key.ctrl_l)

    q_key = KeyCode.from_vk(81)
    assert s._matches(q_key) is False


def test_capture_calls_callback_with_clipboard_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """При срабатывании хоткея текст из буфера попадает в callback."""
    monkeypatch.setattr(capture_module.pyperclip, "paste", lambda: "hello world")

    captured: list[str] = []
    s = CaptureService()
    s.on_capture(lambda text: captured.append(text))

    s._on_hotkey()

    assert captured == ["hello world"]


def test_capture_skips_empty_clipboard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Пустой буфер обмена не должен дёргать callback."""
    monkeypatch.setattr(capture_module.pyperclip, "paste", lambda: "")

    captured: list[str] = []
    s = CaptureService()
    s.on_capture(lambda text: captured.append(text))

    s._on_hotkey()

    assert captured == []


def test_capture_skips_whitespace_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Буфер из одних пробелов/переносов — тоже пропускаем."""
    monkeypatch.setattr(capture_module.pyperclip, "paste", lambda: "   \n\t  ")

    captured: list[str] = []
    s = CaptureService()
    s.on_capture(lambda text: captured.append(text))

    s._on_hotkey()

    assert captured == []


def test_capture_handles_clipboard_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Если буфер обмена недоступен — не падаем, просто молчим."""
    def boom() -> str:
        raise RuntimeError("clipboard is broken")

    monkeypatch.setattr(capture_module.pyperclip, "paste", boom)

    captured: list[str] = []
    s = CaptureService()
    s.on_capture(lambda text: captured.append(text))

    s._on_hotkey()

    assert captured == []


def test_capture_without_callback_does_not_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Если callback не зарегистрирован — просто warning, без падения."""
    monkeypatch.setattr(capture_module.pyperclip, "paste", lambda: "hello")
    s = CaptureService()
    s._on_hotkey()


# ---------------------------------------------------------------------------
# SelectionCaptureService
# ---------------------------------------------------------------------------

@pytest.fixture
def sel_capture():
    s = SelectionCaptureService()
    s.enabled = True
    return s


def test_selection_triggers_on_space_drag(sel_capture, monkeypatch) -> None:
    """Space зажат + drag > 5px → callback вызывается с текстом выделения."""
    captured = []
    sel_capture.on_capture(captured.append)

    clipboard_values = ["старый текст", "новый выделенный текст"]
    call_count = [0]

    def fake_paste():
        val = clipboard_values[min(call_count[0], len(clipboard_values) - 1)]
        call_count[0] += 1
        return val

    monkeypatch.setattr("src.core.capture.pyperclip.paste", fake_paste)
    monkeypatch.setattr("src.core.capture.pyperclip.copy", lambda x: None)

    mock_ctrl = MagicMock()
    monkeypatch.setattr("src.core.capture.KbdController", lambda: mock_ctrl)
    monkeypatch.setattr("src.core.capture.time.sleep", lambda x: None)

    sel_capture._pressed.add(Key.space)
    sel_capture._mouse_down_pos = (0, 0)
    sel_capture._on_mouse_click(100, 50, MouseButton.left, False)

    assert captured == ["новый выделенный текст"]


def test_selection_no_trigger_without_space(sel_capture, monkeypatch) -> None:
    """Drag без Space → callback не вызывается."""
    captured = []
    sel_capture.on_capture(captured.append)
    monkeypatch.setattr("src.core.capture.pyperclip.paste", lambda: "text")
    monkeypatch.setattr("src.core.capture.pyperclip.copy", lambda x: None)
    monkeypatch.setattr("src.core.capture.time.sleep", lambda x: None)

    sel_capture._mouse_down_pos = (0, 0)
    # Space NOT in _pressed
    sel_capture._on_mouse_click(100, 50, MouseButton.left, False)

    assert captured == []


def test_selection_no_trigger_no_drag(sel_capture, monkeypatch) -> None:
    """Space зажат, но нет drag (< 5px) → callback не вызывается."""
    captured = []
    sel_capture.on_capture(captured.append)
    monkeypatch.setattr("src.core.capture.pyperclip.paste", lambda: "text")
    monkeypatch.setattr("src.core.capture.pyperclip.copy", lambda x: None)
    monkeypatch.setattr("src.core.capture.time.sleep", lambda x: None)

    sel_capture._pressed.add(Key.space)
    sel_capture._mouse_down_pos = (0, 0)
    sel_capture._on_mouse_click(2, 2, MouseButton.left, False)

    assert captured == []


# --- DAY 18: фильтры min_len и cooldown_ms ---

def test_selection_skips_when_below_min_len(monkeypatch) -> None:
    """Текст короче min_len → callback НЕ вызывается."""
    svc = SelectionCaptureService(min_len=5)
    svc.enabled = True
    called = []
    svc.on_capture(called.append)

    monkeypatch.setattr("src.core.capture.pyperclip.paste", lambda: "old")
    monkeypatch.setattr("src.core.capture.pyperclip.copy", lambda x: None)
    monkeypatch.setattr("src.core.capture.time.sleep", lambda x: None)
    monkeypatch.setattr(svc, "_grab_clipboard_text", lambda old: "hi")
    svc._read_selection()
    assert called == []


def test_selection_blocks_within_cooldown(monkeypatch) -> None:
    """Второй вызов внутри cooldown_ms → callback НЕ вызывается повторно."""
    svc = SelectionCaptureService(min_len=1, cooldown_ms=500)
    svc.enabled = True
    called = []
    svc.on_capture(called.append)

    monkeypatch.setattr("src.core.capture.pyperclip.paste", lambda: "")
    monkeypatch.setattr("src.core.capture.pyperclip.copy", lambda x: None)
    monkeypatch.setattr("src.core.capture.time.sleep", lambda x: None)
    monkeypatch.setattr(svc, "_grab_clipboard_text", lambda old: "hello world")
    svc._read_selection()
    svc._read_selection()
    assert len(called) == 1


def test_selection_fires_after_cooldown(monkeypatch) -> None:
    """Если прошлый capture был давно (> cooldown_ms) → callback вызывается."""
    svc = SelectionCaptureService(min_len=1, cooldown_ms=500)
    svc.enabled = True
    called = []
    svc.on_capture(called.append)

    monkeypatch.setattr("src.core.capture.pyperclip.paste", lambda: "")
    monkeypatch.setattr("src.core.capture.pyperclip.copy", lambda x: None)
    monkeypatch.setattr("src.core.capture.time.sleep", lambda x: None)
    monkeypatch.setattr(svc, "_grab_clipboard_text", lambda old: "hello")
    # Имитируем «прошлый capture был давно» — двигаем timestamp в прошлое.
    import time as _t
    svc._last_capture_ts = _t.monotonic() - 10.0
    svc._read_selection()
    assert called == ["hello"]


def test_selection_attributes_mutable(monkeypatch) -> None:
    """Атрибуты min_len/cooldown_ms можно менять на лету."""
    svc = SelectionCaptureService(min_len=10)
    svc.min_len = 1
    svc.cooldown_ms = 0
    svc.enabled = True
    called = []
    svc.on_capture(called.append)

    monkeypatch.setattr("src.core.capture.pyperclip.paste", lambda: "")
    monkeypatch.setattr("src.core.capture.pyperclip.copy", lambda x: None)
    monkeypatch.setattr("src.core.capture.time.sleep", lambda x: None)
    monkeypatch.setattr(svc, "_grab_clipboard_text", lambda old: "x")
    svc._read_selection()
    assert called == ["x"]


def test_selection_restores_clipboard(sel_capture, monkeypatch) -> None:
    """Буфер обмена восстанавливается после чтения выделения."""
    restored = []
    clipboard_values = ["оригинальный буфер", "выделенный текст"]
    call_count = [0]

    def fake_paste():
        val = clipboard_values[min(call_count[0], len(clipboard_values) - 1)]
        call_count[0] += 1
        return val

    monkeypatch.setattr("src.core.capture.pyperclip.paste", fake_paste)
    monkeypatch.setattr("src.core.capture.pyperclip.copy", restored.append)
    monkeypatch.setattr("src.core.capture.KbdController", lambda: MagicMock())
    monkeypatch.setattr("src.core.capture.time.sleep", lambda x: None)

    sel_capture.on_capture(lambda t: None)
    sel_capture._pressed.add(Key.space)
    sel_capture._mouse_down_pos = (0, 0)
    sel_capture._on_mouse_click(100, 50, MouseButton.left, False)

    assert restored[-1] == "оригинальный буфер"
