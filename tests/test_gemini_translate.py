"""Тесты перевода через Gemini (src.core.gemini_translate) — мокаем requests."""
import json

import pytest

from src.core import gemini_translate


class FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def _gemini_payload(translations):
    text = json.dumps(translations, ensure_ascii=False)
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def test_translate_batch_parses_json_array(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        captured["headers"] = headers
        captured["url"] = url
        return FakeResp(_gemini_payload(["Привет", "мир"]))

    monkeypatch.setattr(gemini_translate.requests, "post", fake_post)

    out = gemini_translate.translate_batch(["Hello", "World"], "RU", "fake-key")
    assert out == ["Привет", "мир"]
    assert captured["headers"]["x-goog-api-key"] == "fake-key"
    assert "fake-key" not in captured["url"]   # ключ не должен быть в URL


def test_translate_batch_includes_glossary_in_prompt(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        captured["body"] = json
        return FakeResp(_gemini_payload(["Слава Иегова"]))

    monkeypatch.setattr(gemini_translate.requests, "post", fake_post)

    gemini_translate.translate_batch(["..."], "RU", "k", glossary_pairs=[("Яхве", "Иегова")])
    prompt = captured["body"]["contents"][0]["parts"][0]["text"]
    assert "Яхве" in prompt and "Иегова" in prompt


def test_translate_batch_length_mismatch_raises(monkeypatch):
    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        return FakeResp(_gemini_payload(["только один"]))

    monkeypatch.setattr(gemini_translate.requests, "post", fake_post)

    with pytest.raises(ValueError):
        gemini_translate.translate_batch(["a", "b"], "RU", "k")


def test_translate_batch_empty_returns_empty():
    assert gemini_translate.translate_batch([], "RU", "k") == []


def test_translate_batch_no_key_raises():
    with pytest.raises(ValueError):
        gemini_translate.translate_batch(["a"], "RU", "")

def test_network_error_message_does_not_contain_key(monkeypatch):
    """Сетевое исключение requests несёт полный URL; ключа в сообщении быть не должно —
    оно уходит в лог-файл."""
    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        raise ConnectionError(f"Max retries exceeded with url: {url}?key=SECRET-KEY-123")

    monkeypatch.setattr(gemini_translate.requests, "post", fake_post)
    with pytest.raises(RuntimeError) as exc:
        gemini_translate.translate_batch(["a"], "RU", "SECRET-KEY-123")
    assert "SECRET-KEY-123" not in str(exc.value)


def test_scrub_secrets_removes_key_from_url_and_text():
    s = gemini_translate.scrub_secrets("GET /x?key=AIzaABC&y=1 then AIzaABC again", "AIzaABC")
    assert "AIzaABC" not in s
    assert "key=***" in s


def test_translate_speech_sees_context_but_translates_only_new_sentences(monkeypatch):
    """Живые субтитры: предыдущие предложения — подсказка, переводятся только новые."""
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        captured["body"] = json
        return FakeResp(_gemini_payload(["Стих взят из книги Иисуса Навина 1:16."]))

    monkeypatch.setattr(gemini_translate.requests, "post", fake_post)

    out = gemini_translate.translate_speech(
        ["הפסוק לקוח מ ישעיהו א יהושע א'16."], "RU", "k",
        glossary_pairs=[("יהוה", "Иегова")], context=["תודה דימה.", "יום ה', 3 בדצמבר."])
    assert out == ["Стих взят из книги Иисуса Навина 1:16."]
    prompt = captured["body"]["contents"][0]["parts"][0]["text"]
    assert "speech-recognition" in prompt        # модель знает про возможные ослышки
    assert "יום ה', 3 בדצמבר." in prompt          # контекст передан
    assert "יהוה" in prompt and "Иегова" in prompt


def test_translate_speech_length_mismatch_raises(monkeypatch):
    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        return FakeResp(_gemini_payload(["раз", "два"]))

    monkeypatch.setattr(gemini_translate.requests, "post", fake_post)
    with pytest.raises(ValueError):
        gemini_translate.translate_speech(["a"], "RU", "k")
