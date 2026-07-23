"""Тесты для виджета Академии (AcademyWidget)."""
import pytest
from PyQt6.QtWidgets import QApplication

from src.core.dictionary import Dictionary, make_entry
from src.core.dict_progress import DictionaryProgress
from src.ui.academy_tab import AcademyWidget


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def test_academy_widget_empty_dictionary(qapp, tmp_path, monkeypatch):
    d = Dictionary()
    p = DictionaryProgress()
    widget = AcademyWidget(dictionary=d, progress=p)
    assert widget is not None
    assert "пуст" in widget._stat_label.text().lower()


def test_academy_widget_with_words(qapp, tmp_path, monkeypatch):
    d = Dictionary()
    d.add(make_entry("contract", "договор", "EN"))
    d.add(make_entry("agreement", "соглашение", "EN"))
    p = DictionaryProgress()
    widget = AcademyWidget(dictionary=d, progress=p)
    assert "2" in widget._stat_label.text()

    # Проверяем старт режима карточек
    widget._start_mode("cards")
    assert widget._stack.currentIndex() == 1
    assert widget._card_word.text() in ("contract", "agreement")

    # Показываем ответ и ставим оценку
    widget._on_card_show_answer()
    assert not widget._card_trans.isHidden()
    widget._on_card_eval(True)
    assert widget._correct_count == 1
