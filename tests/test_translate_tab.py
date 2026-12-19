"""Тесты вкладки «Перевод» (TranslateWidget)."""
import pytest
from PyQt6.QtWidgets import QApplication

from src.core.app_settings import AppSettings
from src.core.dictionary import Dictionary
from src.ui.translate_tab import TranslateWidget


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


class _RecordingExecutor:
    """Считает отправленные задачи — перевод уходит в API только через submit()."""

    def __init__(self) -> None:
        self.submitted = 0

    def submit(self, fn, *args, **kwargs):
        self.submitted += 1
        return None


class _FailingTranslator:
    """Любой вызов — ошибка: в этих тестах переводчик звать не должны."""

    def translate(self, *args, **kwargs):
        raise AssertionError("translator.translate() не должен вызываться")


def _make_widget(executor):
    return TranslateWidget(
        translator=_FailingTranslator(),
        executor=executor,
        dictionary=Dictionary(),
        app_settings=AppSettings(),
    )


def _select(combo, code: str) -> None:
    for i in range(combo.count()):
        if combo.itemData(i) == code:
            combo.setCurrentIndex(i)
            return
    pytest.fail(f"В списке нет языка {code}")


def test_same_source_and_target_skips_api(qapp):
    """Русский → Русский: предупреждаем и не тратим запрос из суточного лимита."""
    executor = _RecordingExecutor()
    w = _make_widget(executor)
    _select(w._src_combo, "RU")
    _select(w._tgt_combo, "RU")
    w._input.setPlainText("Привет")

    w._on_translate()

    assert executor.submitted == 0, "запрос ушёл в API, хотя языки совпадают"
    assert "совпадают" in w._output.toPlainText().lower()


def test_same_base_language_with_region_also_skipped(qapp):
    """EN → EN-GB: сравнение по базовой части кода, запрос тоже не нужен."""
    executor = _RecordingExecutor()
    w = _make_widget(executor)
    _select(w._src_combo, "EN")
    _select(w._tgt_combo, "EN-GB")
    w._input.setPlainText("Hello")

    w._on_translate()

    assert executor.submitted == 0
    assert "совпадают" in w._output.toPlainText().lower()


def test_auto_source_still_translates(qapp):
    """«Авто» слева не блокирует перевод — язык заранее неизвестен."""
    executor = _RecordingExecutor()
    w = _make_widget(executor)
    _select(w._src_combo, "AUTO")
    _select(w._tgt_combo, "RU")
    w._input.setPlainText("Hello")
    before = executor.submitted   # setPlainText сам запускает автоперевод

    w._on_translate()

    assert executor.submitted == before + 1


def test_different_languages_translate(qapp):
    """Обычный случай: английский → русский уходит в работу."""
    executor = _RecordingExecutor()
    w = _make_widget(executor)
    _select(w._src_combo, "EN")
    _select(w._tgt_combo, "RU")
    w._input.setPlainText("Hello")
    before = executor.submitted   # setPlainText сам запускает автоперевод

    w._on_translate()

    assert executor.submitted == before + 1
