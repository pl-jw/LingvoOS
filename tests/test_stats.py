"""
Тесты TranslationStats.

ОБУЧЕНИЕ:
- TranslationStats разделяет session_words (только в памяти) и total_words (персистентно).
- monkeypatch.setattr на _stats_path изолирует тесты от реального %APPDATA%.
- top_langs() возвращает список (lang, count) отсортированный по убыванию count.
- Невалидные типы в JSON (string вместо int, не-dict lang_counts) — игнорируются.
"""
import json
import pytest
from pathlib import Path

from src.core.stats import TranslationStats


@pytest.fixture
def stats_path(tmp_path: Path, monkeypatch) -> Path:
    """Перенаправляет _stats_path() во временную директорию."""
    path = tmp_path / "stats.json"
    monkeypatch.setattr("src.core.stats._stats_path", lambda: path)
    return path


# ---------------------------------------------------------------------------
# Начальное состояние
# ---------------------------------------------------------------------------

def test_starts_at_zero() -> None:
    s = TranslationStats()
    assert s.total_words == 0
    assert s.session_words == 0
    assert s.lang_counts == {}


# ---------------------------------------------------------------------------
# add()
# ---------------------------------------------------------------------------

def test_add_counts_words() -> None:
    s = TranslationStats()
    s.add("hello world", "RU")
    assert s.total_words == 2
    assert s.session_words == 2


def test_add_accumulates_words() -> None:
    s = TranslationStats()
    s.add("one two three", "RU")
    s.add("four five", "DE")
    assert s.total_words == 5
    assert s.session_words == 5


def test_add_tracks_lang_counts() -> None:
    s = TranslationStats()
    s.add("hello", "RU")
    s.add("world", "RU")
    s.add("hi", "DE")
    assert s.lang_counts == {"RU": 2, "DE": 1}


def test_add_empty_text_counts_zero_words() -> None:
    s = TranslationStats()
    s.add("", "RU")
    assert s.total_words == 0
    assert s.lang_counts == {"RU": 1}   # перевод засчитан, слов 0


# ---------------------------------------------------------------------------
# top_langs()
# ---------------------------------------------------------------------------

def test_top_langs_sorted_descending() -> None:
    s = TranslationStats()
    s.add("a", "DE")
    s.add("b", "RU")
    s.add("c", "RU")
    s.add("d", "FR")
    top = s.top_langs()
    assert top[0] == ("RU", 2)
    assert top[1][1] == 1   # DE и FR по 1


def test_top_langs_limits_to_n(tmp_path) -> None:
    s = TranslationStats()
    for lang in ["RU", "DE", "FR", "ES", "IT", "JA"]:
        s.add("x", lang)
    assert len(s.top_langs(n=5)) == 5
    assert len(s.top_langs(n=3)) == 3


def test_top_langs_empty() -> None:
    s = TranslationStats()
    assert s.top_langs() == []


# ---------------------------------------------------------------------------
# save / load
# ---------------------------------------------------------------------------

def test_save_creates_file(stats_path: Path) -> None:
    s = TranslationStats()
    s.add("hello world", "RU")
    s.save()
    assert stats_path.exists()


def test_save_writes_valid_json(stats_path: Path) -> None:
    s = TranslationStats()
    s.add("one two", "RU")
    s.save()
    data = json.loads(stats_path.read_text(encoding="utf-8"))
    assert data["total_words"] == 2
    assert data["lang_counts"] == {"RU": 1}


def test_save_load_roundtrip(stats_path: Path) -> None:
    s = TranslationStats()
    s.add("hello world", "RU")
    s.add("hi", "DE")
    s.save()

    s2 = TranslationStats.load()
    assert s2.total_words == 3
    assert s2.lang_counts == {"RU": 1, "DE": 1}


def test_load_session_words_reset(stats_path: Path) -> None:
    """После load() session_words всегда 0 — это данные только за текущую сессию."""
    s = TranslationStats()
    s.add("hello world", "RU")
    s.save()

    s2 = TranslationStats.load()
    assert s2.session_words == 0   # сессия новая
    assert s2.total_words == 2     # из файла


def test_load_missing_file(stats_path: Path) -> None:
    s = TranslationStats.load()
    assert s.total_words == 0
    assert s.lang_counts == {}


def test_load_invalid_json(stats_path: Path) -> None:
    stats_path.write_text("not json", encoding="utf-8")
    s = TranslationStats.load()
    assert s.total_words == 0


def test_load_ignores_wrong_total_words_type(stats_path: Path) -> None:
    stats_path.write_text(
        json.dumps({"total_words": "bad", "lang_counts": {"RU": 1}}),
        encoding="utf-8",
    )
    s = TranslationStats.load()
    assert s.total_words == 0   # игнорируем строку
    assert s.lang_counts == {"RU": 1}


def test_load_ignores_wrong_lang_counts_type(stats_path: Path) -> None:
    stats_path.write_text(
        json.dumps({"total_words": 5, "lang_counts": "bad"}),
        encoding="utf-8",
    )
    s = TranslationStats.load()
    assert s.total_words == 5
    assert s.lang_counts == {}   # игнорируем строку


def test_load_filters_invalid_lang_count_entries(stats_path: Path) -> None:
    """Записи с не-int значением отфильтровываются; str-ключ с int-значением — остаётся.

    Примечание: JSON всегда хранит ключи как строки, поэтому фильтр проверяет
    только тип значения (должно быть int).
    """
    stats_path.write_text(
        json.dumps({"total_words": 0, "lang_counts": {"RU": 3, "DE": "bad", "FR": 1}}),
        encoding="utf-8",
    )
    s = TranslationStats.load()
    assert s.lang_counts == {"RU": 3, "FR": 1}
