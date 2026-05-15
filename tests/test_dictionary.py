"""Тесты для src/core/dictionary.py"""
import json
import pytest
from src.core.dictionary import Dictionary, DictionaryEntry, make_entry


def _entry(word="run", translation="бежать", target_lang="RU") -> DictionaryEntry:
    return make_entry(word=word, translation=translation, target_lang=target_lang)


# ------------------------------------------------------------------
# add / contains / entries
# ------------------------------------------------------------------

def test_add_entry():
    d = Dictionary()
    d.add(_entry("run", "бежать"))
    assert len(d.entries) == 1
    assert d.entries[0].word == "run"


def test_add_duplicate_replaces():
    d = Dictionary()
    d.add(_entry("run", "бежать"))
    d.add(_entry("run", "запускать"))
    assert len(d.entries) == 1
    assert d.entries[0].translation == "запускать"


def test_add_same_word_different_lang():
    d = Dictionary()
    d.add(_entry("run", "бежать", target_lang="RU"))
    d.add(_entry("run", "laufen", target_lang="DE"))
    assert len(d.entries) == 2


def test_contains_true():
    d = Dictionary()
    d.add(_entry("run", "бежать"))
    assert d.contains("run", "RU") is True


def test_contains_false():
    d = Dictionary()
    assert d.contains("run", "RU") is False


def test_contains_case_insensitive():
    d = Dictionary()
    d.add(_entry("Run", "бежать"))
    assert d.contains("run", "RU") is True


def test_remove_entry():
    d = Dictionary()
    d.add(_entry("run", "бежать"))
    d.remove("run", "RU")
    assert len(d.entries) == 0
    assert d.contains("run", "RU") is False


def test_entries_order_newest_first():
    d = Dictionary()
    d.add(_entry("run", "бежать"))
    d.add(_entry("table", "стол"))
    assert d.entries[0].word == "table"


def test_max_size():
    d = Dictionary(max_size=3)
    for i in range(5):
        d.add(_entry(f"word{i}", f"слово{i}"))
    assert len(d.entries) == 3
    # Самые новые остаются
    assert d.entries[0].word == "word4"


# ------------------------------------------------------------------
# save / load
# ------------------------------------------------------------------

def test_save_load_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    d = Dictionary()
    d.add(_entry("run", "бежать"))
    d.save()

    d2 = Dictionary.load()
    assert len(d2.entries) == 1
    assert d2.entries[0].word == "run"
    assert d2.entries[0].translation == "бежать"


def test_load_missing_file(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    d = Dictionary.load()
    assert len(d.entries) == 0


def test_load_invalid_json(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    path = tmp_path / "LingvoOS" / "dictionary.json"
    path.parent.mkdir(parents=True)
    path.write_text("not json", encoding="utf-8")
    d = Dictionary.load()
    assert len(d.entries) == 0


def test_load_missing_word_field_skipped(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    path = tmp_path / "LingvoOS" / "dictionary.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps([{"translation": "no word field"}]), encoding="utf-8")
    d = Dictionary.load()
    assert len(d.entries) == 0
