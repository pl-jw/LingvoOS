"""
Тесты HistoryWindow.

ОБУЧЕНИЕ:
- HistoryWindow — QDialog с поиском, удалением выбранных, экспортом и очисткой.
- entry_selected — сигнал (original, translated) при двойном клике.
- UserRole теперь хранит полный HistoryEntry (а не tuple), чтобы поддерживать удаление.
- _on_clear() / _on_delete_selected() вызывают save(); патчим save(), чтобы не писать на диск.
- scope="session" для qapp: Qt-приложение создаётся один раз на весь запуск pytest.
"""
import csv
import io
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt

from src.ui.history_window import HistoryWindow
from src.core.history import TranslationHistory, HistoryEntry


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


def test_export_button_disabled_when_empty(qapp, empty_history) -> None:
    w = HistoryWindow(empty_history)
    assert not w._export_btn.isEnabled()


def test_delete_button_disabled_initially(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    assert not w._delete_btn.isEnabled()


def test_list_populated_with_entries(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    assert w._list.count() == 2


def test_count_label_shows_correct_count(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    assert "2" in w._count_label.text()


def test_clear_button_enabled_when_entries_exist(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    assert w._clear_btn.isEnabled()


def test_export_button_enabled_when_entries_exist(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    assert w._export_btn.isEnabled()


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


def test_item_stores_history_entry(qapp, two_entries) -> None:
    """UserRole теперь хранит полный HistoryEntry, не tuple."""
    w = HistoryWindow(two_entries)
    data = w._list.item(0).data(Qt.ItemDataRole.UserRole)
    assert isinstance(data, HistoryEntry)
    assert data.original == "world"   # последний добавленный


# ---------------------------------------------------------------------------
# Фильтр поиска
# ---------------------------------------------------------------------------

def test_filter_hides_non_matching_items(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._search.setText("world")
    assert not w._list.item(0).isHidden()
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
# Удаление выбранных записей
# ---------------------------------------------------------------------------

def test_delete_button_enabled_after_selection(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._list.item(0).setSelected(True)
    assert w._delete_btn.isEnabled()


def test_delete_button_disabled_after_deselect(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._list.item(0).setSelected(True)
    w._list.item(0).setSelected(False)
    assert not w._delete_btn.isEnabled()


def test_delete_selected_removes_item(qapp) -> None:
    h = _make_history(("hello", "Привет"), ("world", "Мир"))
    with patch.object(h, "save"):
        w = HistoryWindow(h)
        w._list.item(0).setSelected(True)   # "world" (первый = свежий)
        w._on_delete_selected()
    assert w._list.count() == 1
    assert w._list.item(0).data(Qt.ItemDataRole.UserRole).original == "hello"


def test_delete_selected_updates_count_label(qapp) -> None:
    h = _make_history(("a", "А"), ("b", "Б"), ("c", "В"))
    with patch.object(h, "save"):
        w = HistoryWindow(h)
        w._list.item(0).setSelected(True)
        w._on_delete_selected()
    assert "2" in w._count_label.text()


def test_delete_selected_empty_selection_is_noop(qapp, two_entries) -> None:
    with patch.object(two_entries, "save"):
        w = HistoryWindow(two_entries)
        w._on_delete_selected()   # ничего не выбрано
    assert w._list.count() == 2


# ---------------------------------------------------------------------------
# Кнопка «Очистить всё»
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
# Экспорт CSV / TXT
# ---------------------------------------------------------------------------

def test_export_csv_writes_header_and_rows(tmp_path: Path) -> None:
    path = str(tmp_path / "out.csv")
    entries = [
        HistoryEntry("hello", "Привет", source_lang="EN", target_lang="RU"),
        HistoryEntry("world", "Мир"),
    ]
    HistoryWindow._export_csv(path, entries)
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["original", "translated", "source_lang", "target_lang"]
    assert rows[1][0] == "hello"
    assert rows[1][2] == "EN"
    assert rows[2][0] == "world"


def test_export_txt_writes_entries(tmp_path: Path) -> None:
    path = str(tmp_path / "out.txt")
    entries = [HistoryEntry("hello world", "Привет мир", source_lang="EN", target_lang="RU")]
    HistoryWindow._export_txt(path, entries)
    content = open(path, encoding="utf-8").read()
    assert "hello world" in content
    assert "Привет мир" in content
    assert "EN -> RU" in content


def test_export_txt_no_lang_tag_when_empty(tmp_path: Path) -> None:
    path = str(tmp_path / "out.txt")
    entries = [HistoryEntry("hello", "привет")]   # нет source_lang
    HistoryWindow._export_txt(path, entries)
    content = open(path, encoding="utf-8").read()
    assert "->" not in content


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
