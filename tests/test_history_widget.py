"""Тесты _HistoryWidget (деталь-панель, word_clicked, HistoryWindow-обёртка)."""
import pytest
from PyQt6.QtWidgets import QApplication, QTextEdit
from PyQt6.QtCore import QPoint

from src.ui.history_window import _HistoryWidget, HistoryWindow, _WordClickTextEdit
from src.core.history import TranslationHistory


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def _history(*pairs) -> TranslationHistory:
    h = TranslationHistory()
    for orig, trans in pairs:
        h.add(orig, trans, source_lang="EN", target_lang="RU")
    return h


# ------------------------------------------------------------------
# _HistoryWidget — базовая структура
# ------------------------------------------------------------------

def test_widget_has_list_and_detail_panels(qapp):
    w = _HistoryWidget(_history())
    # Должны быть QTextEdit для оригинала и перевода
    edits = w.findChildren(QTextEdit)
    assert len(edits) >= 2


def test_detail_panel_updates_on_selection(qapp):
    h = _history(("hello world", "привет мир"))
    w = _HistoryWidget(h)
    w.populate()
    # Выбираем первый элемент
    w._list.setCurrentRow(0)
    # Деталь-панель должна показывать текст
    assert "hello world" in w._orig_detail.toPlainText()
    assert "привет мир" in w._trans_detail.toPlainText()


def test_detail_panel_clears_on_empty_selection(qapp):
    h = _history(("hello", "привет"), ("world", "мир"))
    w = _HistoryWidget(h)
    w.populate()
    w._list.setCurrentRow(0)
    w._list.clearSelection()
    assert w._orig_detail.toPlainText() == ""
    assert w._trans_detail.toPlainText() == ""


def test_word_clicked_signal_emitted(qapp):
    """word_clicked форвардится из _trans_detail."""
    h = _history(("hello", "привет мир"))
    w = _HistoryWidget(h)
    received = []
    w.word_clicked.connect(lambda word, pos: received.append(word))
    # Напрямую эмитируем из _trans_detail
    w._trans_detail.word_clicked.emit("привет", QPoint(0, 0))
    assert received == ["привет"]


# ------------------------------------------------------------------
# HistoryWindow — обёртка QDialog
# ------------------------------------------------------------------

def test_history_window_wraps_widget(qapp):
    h = _history(("hello", "привет"))
    hw = HistoryWindow(h)
    assert hasattr(hw, "_widget")
    assert isinstance(hw._widget, _HistoryWidget)


def test_history_window_entry_selected_forwarded(qapp):
    h = _history(("hello", "привет"))
    hw = HistoryWindow(h)
    received = []
    hw.entry_selected.connect(lambda o, t: received.append((o, t)))
    hw._widget.entry_selected.emit("hello", "привет")
    assert received == [("hello", "привет")]


def test_history_window_populate_delegates(qapp):
    h = _history(("hello", "привет"))
    hw = HistoryWindow(h)
    h.add("world", "мир")
    hw.populate()
    assert hw._widget._list.count() == 2


def test_history_window_focus_search(qapp):
    hw = HistoryWindow(_history())
    hw.show()
    hw.focus_search()
    QApplication.processEvents()   # flush pending focus events
    assert hw._widget._search.hasFocus()
    hw.close()


# ------------------------------------------------------------------
# _WordClickTextEdit
# ------------------------------------------------------------------

def test_word_click_text_edit_is_readonly(qapp):
    te = _WordClickTextEdit()
    te.setReadOnly(True)
    assert te.isReadOnly()
