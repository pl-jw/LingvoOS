"""Тесты локального переводчика Argos (src.core.argos_translate)."""
from src.core import argos_translate as at


def test_code_mapping():
    assert at.to_argos_code("EN-GB") == "en"
    assert at.to_argos_code("PT-BR") == "pt"
    assert at.to_argos_code("RU") == "ru"
    assert at.to_argos_code("HE") == "he"
    assert at.to_argos_code("AUTO") == "en"
    assert at.to_argos_code(None) == "en"


def test_is_available_returns_bool():
    assert isinstance(at.is_available(), bool)


def test_translate_same_language_returns_source():
    # Совпадающие языки — переводить нечего, библиотека не дёргается
    assert at.translate("Привет", "RU", "RU") == "Привет"


def test_translate_batch_keeps_blank_lines(monkeypatch):
    monkeypatch.setattr(at, "translate", lambda t, tgt, src=None: f"[A]{t}")
    out = at.translate_batch(["Hello", "   ", "World"], "RU", "EN")
    assert out == ["[A]Hello", "   ", "[A]World"]


def test_installed_pairs_returns_list():
    assert isinstance(at.installed_pairs(), list)
