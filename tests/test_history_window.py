"""
Тесты HistoryWindow.

ОБУЧЕНИЕ:
- HistoryWindow — QDialog с поиском, списком записей и кнопкой очистки.
- entry_selected — сигнал (original, translated) при двойном клике на запись.
- _on_clear() очищает историю В ПАМЯТИ и вызывает save(); патчим save(), чтобы не писать на диск.
- scope="session" для qapp: Qt-приложение создаётся один раз на весь запуск pytest.
"""
import pytest
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt

from src.ui.history_window import HistoryWindow
from src.core.history import TranslationHistory


@pytest.fixture(scope="session")
def qapp():
    """Один QApplication на всю сессию тестов."""
    return QApplication.instance() or QApplication([])


def _make_history(*pairs: tuple) -> TranslationHistory:
    h = TranslationHistory()
    for orig, trans in pairs:
        h.add(orig, trans)
    return h


@pytest.fixture
def empty_history():
    return _make_history()


@pytest.fixture
def two_entries():
    return _make_history(("hello", "Привет"), ("world", "Мир"))


# ---------------------------------------------------------------------------
# Начальное состояние
# ---------------------------------------------------------------------------

def test_empty_list_when_no_entries(qapp, empty_history) -> None:
    w = HistoryWindow(empty_history)
    assert w._list.count() == 0


def test_count_label_shows_zero_for_empty(qapp, empty_history) -> None:
    w = HistoryWindow(empty_history)
    assert "0" in w._count_label.text()


def test_clear_button_disabled_when_empty(qapp, empty_history) -> None:
    w = HistoryWindow(empty_history)
    assert not w._clear_btn.isEnabled()


def test_list_populated_with_entries(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    assert w._list.count() == 2


def test_count_label_shows_correct_count(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    assert "2" in w._count_label.text()


def test_clear_button_enabled_when_entries_exist(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    assert w._clear_btn.isEnabled()


# ---------------------------------------------------------------------------
# Элементы списка
# ---------------------------------------------------------------------------

def test_item_text_contains_original(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    texts = [w._list.item(i).text() for i in range(w._list.count())]
    assert any("world" in t for t in texts)   # последний добавленный — первый


def test_item_tooltip_contains_full_text(qapp) -> None:
    h = _make_history(("hello world", "Привет мир"))
    w = HistoryWindow(h)
    tooltip = w._list.item(0).toolTip()
    assert "hello world" in tooltip
    assert "Привет мир" in tooltip


def test_item_stores_original_and_translated(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    data = w._list.item(0).data(Qt.ItemDataRole.UserRole)
    assert data is not None
    assert len(data) == 2   # (original, translated)


# ---------------------------------------------------------------------------
# Фильтр поиска
# ---------------------------------------------------------------------------

def test_filter_hides_non_matching_items(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._search.setText("world")
    # Первый элемент (world) должен быть видим
    assert not w._list.item(0).isHidden()
    # Второй элемент (hello) скрыт
    assert w._list.item(1).isHidden()


def test_filter_case_insensitive(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._search.setText("WORLD")
    assert not w._list.item(0).isHidden()
    assert w._list.item(1).isHidden()


def test_filter_empty_shows_all(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._search.setText("world")
    w._search.setText("")
    for i in range(w._list.count()):
        assert not w._list.item(i).isHidden()


# ---------------------------------------------------------------------------
# Двойной клик → сигнал entry_selected
# ---------------------------------------------------------------------------

def test_double_click_emits_entry_selected(qapp) -> None:
    h = _make_history(("hello", "Привет"))
    w = HistoryWindow(h)
    received: list = []
    w.entry_selected.connect(lambda o, t: received.append((o, t)))
    w._on_double_click(w._list.item(0))
    assert received == [("hello", "Привет")]


def test_double_click_no_data_does_not_emit(qapp) -> None:
    """Элемент без UserRole-данных не вызывает emit."""
    from PyQt6.QtWidgets import QListWidgetItem
    h = _make_history(("hello", "Привет"))
    w = HistoryWindow(h)
    received: list = []
    w.entry_selected.connect(lambda o, t: received.append((o, t)))
    empty_item = QListWidgetItem("no data")
    w._on_double_click(empty_item)
    assert received == []


# ---------------------------------------------------------------------------
# Кнопка «Очистить историю»
# ---------------------------------------------------------------------------

def test_clear_empties_list(qapp, two_entries) -> None:
    with patch.object(two_entries, "save"):
        w = HistoryWindow(two_entries)
        w._on_clear()
    assert w._list.count() == 0


def test_clear_disables_clear_button(qapp, two_entries) -> None:
    with patch.object(two_entries, "save"):
        w = HistoryWindow(two_entries)
        w._on_clear()
    assert not w._clear_btn.isEnabled()


def test_clear_updates_count_label(qapp, two_entries) -> None:
    with patch.object(two_entries, "save"):
        w = HistoryWindow(two_entries)
        w._on_clear()
    assert "0" in w._count_label.text()


# ---------------------------------------------------------------------------
# populate() — обновление после внешних изменений
# ---------------------------------------------------------------------------

def test_populate_updates_after_new_entry(qapp) -> None:
    h = _make_history(("hello", "Привет"))
    w = HistoryWindow(h)
    assert w._list.count() == 1
    h.add("world", "Мир")
    w.populate()
    assert w._list.count() == 2
