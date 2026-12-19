"""Вкладка «Живой перевод» с подставным переводчиком: без сети и звуковой карты."""
import pytest
from PyQt6.QtWidgets import QApplication

import src.core.gemini_translate as gt
from src.ui.live_tab import LiveTranslateWidget


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


class FakeLive:
    instances: list["FakeLive"] = []

    def __init__(self, api_key, glossary, on_text, on_status, on_stopped, **kwargs):
        self.api_key, self.glossary = api_key, glossary
        self.on_text, self.on_status, self.on_stopped = on_text, on_status, on_stopped
        self.started = self.stopped = False
        FakeLive.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


@pytest.fixture
def widget(qapp, monkeypatch):
    monkeypatch.setattr(gt, "load_glossary_pairs", lambda: [("יהוה", "Иегова")])
    FakeLive.instances.clear()
    return LiveTranslateWidget("key", translator_factory=FakeLive)


def test_start_passes_glossary_and_second_click_stops(widget):
    widget._btn_toggle.click()
    live = FakeLive.instances[-1]
    assert live.started and live.api_key == "key"
    assert live.glossary == [("יהוה", "Иегова")]
    assert "Стоп" in widget._btn_toggle.text()

    widget._btn_toggle.click()
    assert live.stopped
    assert "Старт" in widget._btn_toggle.text()


def test_fragments_join_into_sentences(widget):
    widget._btn_toggle.click()
    live = FakeLive.instances[-1]
    for original, translation in (("שלום ", "Мир "), ("לכם.", "вам."), ("", " Дальше")):
        live.on_text(original, translation)
    assert widget._translation.toPlainText() == "Мир вам.\nДальше"
    assert widget._original.toPlainText() == "שלום לכם.\n"


def test_text_arriving_after_stop_is_ignored(widget):
    widget._btn_toggle.click()
    live = FakeLive.instances[-1]
    widget._btn_toggle.click()
    live.on_text("a", "б")
    assert widget._translation.toPlainText() == ""


def test_error_is_shown_and_button_returns_to_start(widget):
    widget._btn_toggle.click()
    FakeLive.instances[-1].on_stopped("нет сети")
    assert "нет сети" in widget._status.text()
    assert "Старт" in widget._btn_toggle.text()


def test_without_key_nothing_starts(qapp):
    FakeLive.instances.clear()
    w = LiveTranslateWidget("", translator_factory=FakeLive)
    w._btn_toggle.click()
    assert FakeLive.instances == []
    assert "GEMINI_API_KEY" in w._status.text()


def test_save_writes_translation_and_original(widget, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QFileDialog

    target = tmp_path / "out.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    widget._btn_toggle.click()
    FakeLive.instances[-1].on_text("שלום", "Мир")
    widget._btn_save.click()
    saved = target.read_text(encoding="utf-8-sig")
    assert "ПЕРЕВОД\n\nМир" in saved
    assert "ОРИГИНАЛ\n\nשלום" in saved
