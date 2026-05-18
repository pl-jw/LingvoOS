"""Тесты FlashcardDialog и кнопки «Учить» в _DictWidget."""
import pytest
from PyQt6.QtWidgets import QApplication

from src.core.dictionary import Dictionary, make_entry
from src.core.dict_progress import DictionaryProgress
from src.ui.flashcard_dialog import FlashcardDialog


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def _dict_with(*pairs) -> Dictionary:
    """Хелпер: создаёт Dictionary с заданными парами (word, translation)."""
    d = Dictionary()
    for word, trans in pairs:
        d.add(make_entry(word, trans, source_lang="EN", target_lang="RU"))
    return d


def test_dialog_creates_without_crash(qapp):
    d = _dict_with(("run", "бежать"), ("table", "стол"))
    p = DictionaryProgress()
    dlg = FlashcardDialog(d, p)
    assert dlg is not None


def test_queue_ordering_by_level(qapp):
    d = _dict_with(("alpha", "альфа"), ("beta", "бета"), ("gamma", "гамма"))
    p = DictionaryProgress()
    # alpha → level 2
    p.correct("alpha", "RU")
    p.correct("alpha", "RU")
    # beta → level 0 (not touched)
    # gamma → level 1
    p.correct("gamma", "RU")
    dlg = FlashcardDialog(d, p)
    assert dlg._cards[0].word == "beta"   # level-0 word must be first


def test_save_called_after_each_answer(qapp, monkeypatch):
    d = _dict_with(("run", "бежать"), ("table", "стол"))
    p = DictionaryProgress()
    save_calls: list = []
    monkeypatch.setattr(p, "save", lambda: save_calls.append(1))
    dlg = FlashcardDialog(d, p)       # starts in question state
    dlg._show_answer()
    dlg._on_knew()
    assert len(save_calls) == 1


def test_summary_shows_correct_count(qapp):
    d = _dict_with(("run", "бежать"), ("table", "стол"))
    p = DictionaryProgress()
    dlg = FlashcardDialog(d, p)
    m = len(dlg._cards)
    for _ in range(m):
        dlg._show_answer()
        dlg._on_knew()
    assert f"{m} из {m}" in dlg._summary_label.text()


from src.ui.main_window import _DictWidget


def test_study_btn_disabled_empty_dict(qapp):
    d = Dictionary()
    p = DictionaryProgress()
    w = _DictWidget(d, p)
    assert not w._study_btn.isEnabled()


def test_study_btn_enabled_with_entries(qapp):
    d = _dict_with(("run", "бежать"))
    p = DictionaryProgress()
    w = _DictWidget(d, p)
    assert w._study_btn.isEnabled()
