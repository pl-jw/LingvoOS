"""
Тесты HistoryWindow, _HighlightDelegate и CompareDialog.

ОБУЧЕНИЕ:
- _HighlightDelegate._highlighted_html() — чистая функция, тестируется без Qt.
- CompareDialog — QDialog с двумя панелями; ищем QLabel через findChildren().
- UserRole хранит полный HistoryEntry (не tuple) для поддержки удаления/сравнения.
- Фильтр больше не скрывает элементы — только обновляет делегат для подсветки.
- scope="session" для qapp: Qt-приложение создаётся один раз на весь запуск pytest.
"""
import csv
import pytest
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication, QLabel
from PyQt6.QtCore import Qt

from src.ui.history_window import HistoryWindow, _HighlightDelegate, CompareDialog, _HistoryWidget, _csv_safe
from src.core.history import TranslationHistory, HistoryEntry


@pytest.fixture(scope="session")
def qapp():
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
# _HighlightDelegate — чистые юнит-тесты (без Qt виджетов)
# ---------------------------------------------------------------------------

def test_highlighted_html_wraps_single_match() -> None:
    d = _HighlightDelegate()
    d.set_query("world")
    result = d._highlighted_html("hello world today")
    assert '<span' in result
    assert 'world' in result
    assert 'hello' in result


def test_highlighted_html_no_match_returns_plain() -> None:
    d = _HighlightDelegate()
    d.set_query("xyz")
    result = d._highlighted_html("hello world")
    assert '<span' not in result
    assert 'hello world' in result


def test_highlighted_html_multiple_matches() -> None:
    d = _HighlightDelegate()
    d.set_query("a")
    result = d._highlighted_html("banana")
    assert result.count("<span") == 3   # b[a]n[a]n[a]


def test_highlighted_html_escapes_html_chars() -> None:
    d = _HighlightDelegate()
    d.set_query("a")
    result = d._highlighted_html("<a>")
    assert "&lt;" in result
    assert "&gt;" in result


def test_highlighted_html_empty_query_no_spans() -> None:
    d = _HighlightDelegate()
    d.set_query("")
    result = d._highlighted_html("hello")
    assert result == "hello"


def test_highlighted_html_case_insensitive_match() -> None:
    """set_query сохраняет lowercase; _highlighted_html ищет по lowercase text."""
    d = _HighlightDelegate()
    d.set_query("WORLD")   # set_query делает lower()
    result = d._highlighted_html("Hello World")
    # "World" должно быть обёрнуто в span (ищем "world" в "hello world")
    assert "<span" in result
    assert "World" in result   # исходный регистр сохраняется в тексте


# ---------------------------------------------------------------------------
# HistoryWindow — начальное состояние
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


def test_compare_button_disabled_initially(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    assert not w._compare_btn.isEnabled()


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
    assert any("world" in t for t in texts)


def test_item_tooltip_contains_full_text(qapp) -> None:
    h = _make_history(("hello world", "Привет мир"))
    w = HistoryWindow(h)
    tooltip = w._list.item(0).toolTip()
    assert "hello world" in tooltip
    assert "Привет мир" in tooltip


def test_item_stores_history_entry(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    data = w._list.item(0).data(Qt.ItemDataRole.UserRole)
    assert isinstance(data, HistoryEntry)
    assert data.original == "world"


# ---------------------------------------------------------------------------
# Фильтр — подсветка (не скрывает)
# ---------------------------------------------------------------------------

def test_filter_does_not_hide_items(qapp, two_entries) -> None:
    """Новый фильтр не скрывает несовпадающие элементы, только обновляет делегат."""
    w = HistoryWindow(two_entries)
    w._search.setText("world")
    for i in range(w._list.count()):
        assert not w._list.item(i).isHidden()


def test_filter_updates_delegate_query(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._search.setText("hello")
    assert w._delegate._query == "hello"


def test_filter_clears_delegate_on_empty(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._search.setText("hello")
    w._search.setText("")
    assert w._delegate._query == ""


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
    from PyQt6.QtWidgets import QListWidgetItem
    h = _make_history(("hello", "Привет"))
    w = HistoryWindow(h)
    received: list = []
    w.entry_selected.connect(lambda o, t: received.append((o, t)))
    w._on_double_click(QListWidgetItem("no data"))
    assert received == []


# ---------------------------------------------------------------------------
# Кнопки выбора: delete и compare
# ---------------------------------------------------------------------------

def test_delete_button_enabled_after_selection(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._list.item(0).setSelected(True)
    assert w._delete_btn.isEnabled()


def test_compare_button_enabled_when_exactly_two_selected(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._list.item(0).setSelected(True)
    w._list.item(1).setSelected(True)
    assert w._compare_btn.isEnabled()


def test_compare_button_disabled_when_one_selected(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._list.item(0).setSelected(True)
    assert not w._compare_btn.isEnabled()


def test_delete_button_disabled_after_deselect(qapp, two_entries) -> None:
    w = HistoryWindow(two_entries)
    w._list.item(0).setSelected(True)
    w._list.item(0).setSelected(False)
    assert not w._delete_btn.isEnabled()


# ---------------------------------------------------------------------------
# Удаление выбранных
# ---------------------------------------------------------------------------

def test_delete_selected_removes_item(qapp) -> None:
    h = _make_history(("hello", "Привет"), ("world", "Мир"))
    with patch.object(h, "save"):
        w = HistoryWindow(h)
        w._list.item(0).setSelected(True)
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
        w._on_delete_selected()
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
# CompareDialog
# ---------------------------------------------------------------------------

def test_compare_dialog_shows_both_originals(qapp) -> None:
    e1 = HistoryEntry("hello", "Привет", source_lang="EN", target_lang="RU")
    e2 = HistoryEntry("hello", "Hallo",  source_lang="EN", target_lang="DE")
    dlg = CompareDialog(e1, e2)
    texts = [lbl.text() for lbl in dlg.findChildren(QLabel)]
    assert any("hello" in t for t in texts)


def test_compare_dialog_shows_both_translations(qapp) -> None:
    e1 = HistoryEntry("hello", "Привет")
    e2 = HistoryEntry("hello", "Hallo")
    dlg = CompareDialog(e1, e2)
    texts = [lbl.text() for lbl in dlg.findChildren(QLabel)]
    assert any("Привет" in t for t in texts)
    assert any("Hallo" in t for t in texts)


def test_compare_dialog_shows_lang_tags(qapp) -> None:
    e1 = HistoryEntry("hi", "Привет", source_lang="EN", target_lang="RU")
    e2 = HistoryEntry("hi", "Hallo",  source_lang="EN", target_lang="DE")
    dlg = CompareDialog(e1, e2)
    texts = [lbl.text() for lbl in dlg.findChildren(QLabel)]
    assert any("RU" in t for t in texts)
    assert any("DE" in t for t in texts)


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
    entries = [HistoryEntry("hello", "привет")]
    HistoryWindow._export_txt(path, entries)
    content = open(path, encoding="utf-8").read()
    assert "->" not in content


# ---------------------------------------------------------------------------
# populate() — обновление
# ---------------------------------------------------------------------------

def test_populate_updates_after_new_entry(qapp) -> None:
    h = _make_history(("hello", "Привет"))
    w = HistoryWindow(h)
    assert w._list.count() == 1
    h.add("world", "Мир")
    w.populate()
    assert w._list.count() == 2


# ---------------------------------------------------------------------------
# Избранное
# ---------------------------------------------------------------------------

def test_fav_btn_enabled_on_single_select(qapp, two_entries) -> None:
    """_fav_btn включается при выборе ровно одного элемента."""
    with patch.object(two_entries, 'save'):
        w = HistoryWindow(two_entries)
        assert not w._fav_btn.isEnabled()
        w._list.setCurrentRow(0)
        assert w._fav_btn.isEnabled()


def test_fav_btn_disabled_on_multi_select(qapp, two_entries) -> None:
    """_fav_btn выключается при выборе двух и более элементов."""
    with patch.object(two_entries, 'save'):
        w = HistoryWindow(two_entries)
        w._list.item(0).setSelected(True)
        w._list.item(1).setSelected(True)
        assert not w._fav_btn.isEnabled()


def test_fav_btn_toggles_favorite(qapp, two_entries) -> None:
    """Клик по _fav_btn помечает запись как избранную."""
    with patch.object(two_entries, 'save'):
        w = HistoryWindow(two_entries)
        w._list.setCurrentRow(0)
        assert not two_entries.entries[0].is_favorite
        w._fav_btn.click()
        assert two_entries.entries[0].is_favorite


def test_fav_filter_hides_non_favorites(qapp, two_entries) -> None:
    """После клика ★-кнопки скрываются записи без is_favorite=True."""
    with patch.object(two_entries, 'save'):
        w = HistoryWindow(two_entries)
        w._list.setCurrentRow(0)
        w._fav_btn.click()
        w._fav_filter_btn.click()
        visible = [
            w._list.item(i)
            for i in range(w._list.count())
            if not w._list.item(i).isHidden()
        ]
        assert len(visible) == 1
        entry = visible[0].data(Qt.ItemDataRole.UserRole)
        assert entry.is_favorite


def test_fav_filter_shows_all_when_off(qapp, two_entries) -> None:
    """Выключение ★-фильтра показывает все записи снова."""
    with patch.object(two_entries, 'save'):
        w = HistoryWindow(two_entries)
        w._fav_filter_btn.click()   # on
        w._fav_filter_btn.click()   # off
        hidden = [
            w._list.item(i)
            for i in range(w._list.count())
            if w._list.item(i).isHidden()
        ]
        assert len(hidden) == 0


def test_context_menu_toggle_favorite(qapp, two_entries) -> None:
    """_toggle_favorite() помечает запись как избранную."""
    with patch.object(two_entries, 'save'):
        w = HistoryWindow(two_entries)
        entry = two_entries.entries[0]
        assert not entry.is_favorite
        w._toggle_favorite(entry)
        assert two_entries.entries[0].is_favorite

# ---------------------------------------------------------------------------
# Экспорт CSV — защита от формульной инъекции
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw", ["=cmd|'/c calc'!A1", "+1+1", "-1", "@SUM(A1)", "\t=x", "\r=x"])
def test_csv_safe_neutralises_formula_prefix(raw) -> None:
    assert _csv_safe(raw) == "'" + raw


@pytest.mark.parametrize("raw", ["Привет", "hello world", "", "1+1", "a=b"])
def test_csv_safe_leaves_plain_text(raw) -> None:
    assert _csv_safe(raw) == raw


def test_export_csv_escapes_formulas(tmp_path) -> None:
    from types import SimpleNamespace
    hyper = '=HYPERLINK("http://evil")'
    entries = [SimpleNamespace(original=hyper, translated="Привет",
                               source_lang="EN", target_lang="RU")]
    out = tmp_path / "h.csv"
    _HistoryWidget._export_csv(str(out), entries)
    with open(out, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[1][0] == "'" + hyper
    assert rows[1][1] == "Привет"
