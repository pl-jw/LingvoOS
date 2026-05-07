"""
Тесты Translator — без реальных запросов к DeepL.

ОБУЧЕНИЕ:
- Реальный DeepL в тестах = плохо: медленно, требует интернет, тратит лимит API.
- Решение: подменяем `deepl.Translator` на FakeDeepLClient через monkeypatch.
- Проверяем 4 группы поведения:
  1) успешный перевод и его поля,
  2) кэш (повторный вызов не идёт в API),
  3) отсутствие ключа,
  4) обработка ошибок (auth / quota / общая DeepL / непредвиденная).
"""
import pytest
import deepl

from src.core.translator import Translator, TranslationResult
from src.core import translator as translator_module


class FakeTextResult:
    """Имитация TextResult из deepl SDK (нужны .text и .detected_source_lang)."""

    def __init__(self, text: str, detected_source_lang: str = "EN") -> None:
        self.text = text
        self.detected_source_lang = detected_source_lang


class FakeDeepLClient:
    """Управляемая имитация deepl.Translator. Отвечает тем, что записано в self.response."""

    def __init__(self, *args, **kwargs) -> None:
        self.calls: list[dict] = []
        self.response: object = FakeTextResult("Привет, мир", "EN")

    def translate_text(self, text, target_lang=None, source_lang=None):
        self.calls.append({"text": text, "target_lang": target_lang, "source_lang": source_lang})
        if isinstance(self.response, BaseException):
            raise self.response
        return self.response


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch) -> FakeDeepLClient:
    """Подменяет deepl.Translator на FakeDeepLClient. Возвращает фейковый клиент для проверок."""
    fake = FakeDeepLClient()
    # Подменяем сам класс `Translator` в модуле deepl. translator.py делает `import deepl`
    # и зовёт `deepl.Translator(...)` — после патча он получит наш фейк.
    monkeypatch.setattr(translator_module.deepl, "Translator", lambda key: fake)
    return fake


# --- 1) Успешный перевод ---

def test_translate_success(fake_client: FakeDeepLClient) -> None:
    """Корректный путь: получаем перевод, поля заполнены, API дёрнули один раз."""
    fake_client.response = FakeTextResult("Привет, мир", "EN")
    t = Translator(api_key="fake-key")

    result = t.translate("Hello, world", target_lang="RU")

    assert isinstance(result, TranslationResult)
    assert result.translated_text == "Привет, мир"
    assert result.source_lang == "EN"
    assert result.target_lang == "RU"
    assert result.source_text == "Hello, world"
    assert result.is_error is False
    assert len(fake_client.calls) == 1
    assert fake_client.calls[0]["target_lang"] == "RU"


# --- 2) Кэш ---

def test_translate_uses_cache(fake_client: FakeDeepLClient) -> None:
    """Второй вызов с тем же текстом — берёт из кэша, в API не идёт."""
    fake_client.response = FakeTextResult("Привет", "EN")
    t = Translator(api_key="fake-key")

    first = t.translate("Hi", target_lang="RU")
    second = t.translate("Hi", target_lang="RU")

    assert len(fake_client.calls) == 1, "API должен быть дёрнут только один раз"
    assert first.translated_text == second.translated_text


def test_translate_cache_distinguishes_target_lang(fake_client: FakeDeepLClient) -> None:
    """Разные target_lang → разные кэш-ключи → два запроса."""
    fake_client.response = FakeTextResult("foo", "EN")
    t = Translator(api_key="fake-key")

    t.translate("Hi", target_lang="RU")
    t.translate("Hi", target_lang="DE")

    assert len(fake_client.calls) == 2


# --- 3) Нет ключа ---

def test_translate_no_api_key() -> None:
    """Пустой ключ — клиент не создаётся, возвращается ошибка-заглушка."""
    t = Translator(api_key="")

    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is True
    assert "ключ" in result.translated_text.lower()
    assert result.source_text == "Hello"


# --- 4) Ошибки DeepL ---

def test_translate_authorization_error(fake_client: FakeDeepLClient) -> None:
    """Кривой ключ → AuthorizationException → понятное сообщение, не падаем."""
    fake_client.response = deepl.AuthorizationException("Invalid auth key")
    t = Translator(api_key="fake-key")

    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is True
    assert "недействителен" in result.translated_text


def test_translate_quota_exceeded(fake_client: FakeDeepLClient) -> None:
    """Лимит исчерпан → QuotaExceededException → понятное сообщение."""
    fake_client.response = deepl.QuotaExceededException("Quota exceeded")
    t = Translator(api_key="fake-key")

    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is True
    assert "лимит" in result.translated_text.lower()


def test_translate_generic_deepl_error(fake_client: FakeDeepLClient) -> None:
    """Любая прочая DeepLException — graceful degrade."""
    fake_client.response = deepl.DeepLException("Service is down")
    t = Translator(api_key="fake-key")

    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is True
    assert "DeepL" in result.translated_text


def test_translate_unexpected_error(fake_client: FakeDeepLClient) -> None:
    """Непредвиденная ошибка (например, RuntimeError) — не падает приложение."""
    fake_client.response = RuntimeError("network died")
    t = Translator(api_key="fake-key")

    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is True
    assert "непредвиденная" in result.translated_text.lower()


# --- 5) Ошибки НЕ кэшируются ---

def test_translate_errors_not_cached(fake_client: FakeDeepLClient) -> None:
    """После временной ошибки повторный вызов должен снова попробовать API."""
    fake_client.response = deepl.DeepLException("temporary blip")
    t = Translator(api_key="fake-key")

    t.translate("Hello", target_lang="RU")  # 1-я попытка — ошибка
    fake_client.response = FakeTextResult("Привет", "EN")
    result = t.translate("Hello", target_lang="RU")  # 2-я попытка — успех

    assert result.is_error is False
    assert result.translated_text == "Привет"
    assert len(fake_client.calls) == 2
