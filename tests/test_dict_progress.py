"""Тесты DictionaryProgress."""
import json
import pytest
from src.core.dict_progress import DictionaryProgress


@pytest.fixture(autouse=True)
def patch_path(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.core.dict_progress._progress_path",
        lambda: tmp_path / "dict_progress.json",
    )


def test_default_level_zero():
    dp = DictionaryProgress()
    assert dp.get_level("run", "RU") == 0


def test_correct_increments():
    dp = DictionaryProgress()
    dp.correct("run", "RU")
    assert dp.get_level("run", "RU") == 1


def test_correct_clamps_at_5():
    dp = DictionaryProgress()
    for _ in range(10):
        dp.correct("run", "RU")
    assert dp.get_level("run", "RU") == 5


def test_wrong_decrements():
    dp = DictionaryProgress()
    for _ in range(3):
        dp.correct("run", "RU")
    dp.wrong("run", "RU")
    assert dp.get_level("run", "RU") == 2


def test_wrong_clamps_at_0():
    dp = DictionaryProgress()
    dp.wrong("run", "RU")
    assert dp.get_level("run", "RU") == 0


def test_different_langs_independent():
    dp = DictionaryProgress()
    dp.correct("run", "RU")
    dp.correct("run", "RU")
    dp.correct("run", "DE")
    assert dp.get_level("run", "RU") == 2
    assert dp.get_level("run", "DE") == 1


def test_case_insensitive_key():
    dp = DictionaryProgress()
    dp.correct("Run", "RU")
    assert dp.get_level("run", "RU") == 1


def test_load_clamps_out_of_range(tmp_path):
    (tmp_path / "dict_progress.json").write_text(
        json.dumps([{"word": "run", "target_lang": "RU", "level": 7}]),
        encoding="utf-8",
    )
    dp = DictionaryProgress.load()
    assert dp.get_level("run", "RU") == 5


def test_save_creates_file(tmp_path):
    dp = DictionaryProgress()
    dp.correct("run", "RU")
    dp.save()
    assert (tmp_path / "dict_progress.json").exists()


def test_save_load_roundtrip():
    dp = DictionaryProgress()
    dp.correct("run", "RU")
    dp.correct("run", "RU")
    dp.correct("table", "RU")
    dp.save()
    dp2 = DictionaryProgress.load()
    assert dp2.get_level("run", "RU") == 2
    assert dp2.get_level("table", "RU") == 1


def test_load_missing_file():
    dp = DictionaryProgress.load()
    assert dp.get_level("run", "RU") == 0


def test_load_invalid_json(tmp_path):
    (tmp_path / "dict_progress.json").write_text("not valid json", encoding="utf-8")
    dp = DictionaryProgress.load()
    assert dp.get_level("run", "RU") == 0
