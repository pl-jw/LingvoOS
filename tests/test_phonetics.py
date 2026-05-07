"""
Тесты Phonetics — без реального espeak-ng.

ОБУЧЕНИЕ:
- Мы патчим `_ESPEAK_AVAILABLE` в модуле phonetics, чтобы управлять
  «доступностью» espeak без реальной установки (актуально для CI).
- Отдельно тестируем путь «espeak есть» (мокаем phonemize)
  и путь «espeak нет» (AVAILABLE=False).
"""
import pytest
from unittest.mock import patch

from src.core.phonetics import Phonetics
from src.core import phonetics as phonetics_module


def test_transcribe_returns_ipa_when_espeak_available(monkeypatch: pytest.MonkeyPatch) -> None:
    """Когда espeak доступен — возвращает IPA в слэшах."""
    monkeypatch.setattr(phonetics_module, "_ESPEAK_AVAILABLE", True)

    # phonemize импортируется внутри функции transcribe(), поэтому патчим
    # в самом пакете phonemizer, а не в нашем модуле.
    with patch("phonemizer.phonemize", return_value="həlˈoʊ wˈɜːld"):
        p = Phonetics()
        result = p.transcribe("hello world")

    assert result == "/həlˈoʊ wˈɜːld/"


def test_transcribe_returns_empty_when_espeak_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Когда espeak недоступен — тихо возвращает пустую строку."""
    monkeypatch.setattr(phonetics_module, "_ESPEAK_AVAILABLE", False)

    p = Phonetics()
    result = p.transcribe("hello world")

    assert result == ""


def test_transcribe_empty_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """Пустой текст → пустая строка, phonemize не вызывается."""
    monkeypatch.setattr(phonetics_module, "_ESPEAK_AVAILABLE", True)

    with patch("phonemizer.phonemize") as mock_ph:
        p = Phonetics()
        result = p.transcribe("")

    assert result == ""
    mock_ph.assert_not_called()


def test_transcribe_whitespace_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """Текст из пробелов → пустая строка."""
    monkeypatch.setattr(phonetics_module, "_ESPEAK_AVAILABLE", True)

    with patch("phonemizer.phonemize") as mock_ph:
        p = Phonetics()
        result = p.transcribe("   ")

    assert result == ""
    mock_ph.assert_not_called()


def test_transcribe_phonemize_error_returns_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    """Если phonemize бросает исключение — возвращает пустую строку, не падает."""
    monkeypatch.setattr(phonetics_module, "_ESPEAK_AVAILABLE", True)

    with patch("phonemizer.phonemize", side_effect=RuntimeError("espeak crashed")):
        p = Phonetics()
        result = p.transcribe("hello")

    assert result == ""


def test_transcribe_strips_slash_wrapping(monkeypatch: pytest.MonkeyPatch) -> None:
    """Если phonemize вернул строку с пробелами — IPA корректно обрамлена."""
    monkeypatch.setattr(phonetics_module, "_ESPEAK_AVAILABLE", True)

    with patch("phonemizer.phonemize", return_value="  hɛloʊ  "):
        p = Phonetics()
        result = p.transcribe("hello")

    assert result == "/hɛloʊ/"
