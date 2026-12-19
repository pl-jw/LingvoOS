"""Тесты MainWindow, _StatsWidget, _BarChartWidget, _DictWidget."""
import pytest
from PyQt6.QtWidgets import QApplication, QTabWidget

from src.ui.main_window import MainWindow, _StatsWidget, _BarChartWidget, _DictWidget
from src.core.history import TranslationHistory
from src.core.stats import TranslationStats
from src.core.dictionary import Dictionary
from src.core.app_settings import AppSettings


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def _make_window(qapp) -> MainWindow:
    h = TranslationHistory()
    s = TranslationStats()
    d = Dictionary()
    settings = AppSettings()
    return MainWindow(history=h, stats=s, dictionary=d, app_settings=settings)


# ------------------------------------------------------------------
# MainWindow — структура
# ------------------------------------------------------------------

def test_eight_tabs_exist(qapp):
    w = _make_window(qapp)
    tabs = w.findChild(QTabWidget)
    assert tabs is not None
    assert tabs.count() == 8


def test_closing_window_stops_live_translation(qapp, monkeypatch):
    w = _make_window(qapp)
    stopped = []
    monkeypatch.setattr(w._live_widget, "stop", lambda: stopped.append(True))
    monkeypatch.setattr(w._app_settings, "save", lambda: None)
    w.close()
    assert stopped == [True]


def test_tab_labels(qapp):
    w = _make_window(qapp)
    tabs = w.findChild(QTabWidget)
    labels = [tabs.tabText(i) for i in range(tabs.count())]
    assert "文A Текст" in labels
    assert "🖼 Изображения" in labels
    assert "🎙 Живой перевод" in labels
    assert "📖 Словарь" in labels
    assert "🎓 Академия" in labels
    assert "📜 История" in labels
    assert "📊 Статистика" in labels


def test_geometry_defaults_in_settings(qapp):
    s = AppSettings()
    assert s.main_win_w == 900
    assert s.main_win_h == 600
    assert s.main_win_x == -1
    assert s.main_win_y == -1


def test_populate_history_does_not_crash(qapp):
    w = _make_window(qapp)
    w.populate_history()   # не должно бросить исключение


def test_populate_dict_does_not_crash(qapp):
    w = _make_window(qapp)
    w.populate_dict()


# ------------------------------------------------------------------
# _StatsWidget
# ------------------------------------------------------------------

def test_stats_widget_has_bar_chart(qapp):
    s = TranslationStats()
    w = _StatsWidget(s)
    charts = w.findChildren(_BarChartWidget)
    assert len(charts) == 1


def test_stats_widget_refresh_no_crash(qapp):
    s = TranslationStats()
    s.add("hello world", "RU")
    w = _StatsWidget(s)
    colors = {"accent": "#89B4FA", "text": "#CDD6F4", "surface": "#313244"}
    w.refresh(s, colors)   # не должно бросить исключение


# ------------------------------------------------------------------
# _DictWidget
# ------------------------------------------------------------------

def test_dict_widget_empty_list(qapp):
    d = Dictionary()
    w = _DictWidget(d)
    assert w._list.count() == 0


def test_dict_widget_populates(qapp):
    from src.core.dictionary import make_entry
    d = Dictionary()
    d.add(make_entry("run", "бежать", target_lang="RU"))
    d.add(make_entry("table", "стол", target_lang="RU"))
    w = _DictWidget(d)
    assert w._list.count() == 2


def test_dict_widget_delete_button_disabled_initially(qapp):
    d = Dictionary()
    w = _DictWidget(d)
    assert not w._delete_btn.isEnabled()


def test_dict_widget_search_filters(qapp):
    from src.core.dictionary import make_entry
    d = Dictionary()
    d.add(make_entry("run", "бежать", target_lang="RU"))
    d.add(make_entry("table", "стол", target_lang="RU"))
    w = _DictWidget(d)
    w._search.setText("run")
    visible = [
        w._list.item(i)
        for i in range(w._list.count())
        if not w._list.item(i).isHidden()
    ]
    assert len(visible) == 1
    assert "run" in visible[0].text()
