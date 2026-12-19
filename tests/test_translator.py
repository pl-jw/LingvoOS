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


class FakeGoogle:
    """Имитация deep_translator.GoogleTranslator: возвращает '[G]<текст>'."""

    def __init__(self, source=None, target=None) -> None:
        self.source, self.target = source, target

    def translate(self, text):
        return f"[G]{text}"


@pytest.fixture
def fake_google(monkeypatch: pytest.MonkeyPatch) -> None:
    """Подменяет GoogleTranslator, чтобы проверять фолбэк без сети.
    translator.py импортирует его внутри метода — патчим сам атрибут модуля."""
    import deep_translator
    monkeypatch.setattr(deep_translator, "GoogleTranslator", FakeGoogle)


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

def test_translate_authorization_error(fake_client: FakeDeepLClient, fake_google) -> None:
    """Кривой ключ → AuthorizationException → фолбэк на Google (не ошибка)."""
    fake_client.response = deepl.AuthorizationException("Invalid auth key")
    t = Translator(api_key="fake-key")

    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is False
    assert result.translated_text == "[G]Hello"


def test_translate_quota_exceeded(fake_client: FakeDeepLClient, fake_google) -> None:
    """Лимит исчерпан → QuotaExceededException → фолбэк на Google (не ошибка)."""
    fake_client.response = deepl.QuotaExceededException("Quota exceeded")
    t = Translator(api_key="fake-key")

    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is False
    assert result.translated_text == "[G]Hello"


def test_deepl_quota_falls_back_to_gemini(fake_client: FakeDeepLClient, monkeypatch) -> None:
    """DeepL исчерпан + задан ключ Gemini → перевод через Gemini (раньше Google)."""
    fake_client.response = deepl.QuotaExceededException("Quota exceeded")

    import src.core.gemini_translate as gt
    monkeypatch.setattr(gt, "load_glossary_pairs", lambda: [])
    monkeypatch.setattr(gt, "translate_batch",
                        lambda texts, target, key, glossary=None, timeout=30: ["ГЕМИНИ:" + texts[0]])

    t = Translator(api_key="fake-key", gemini_api_key="gkey")
    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is False
    assert result.translated_text == "ГЕМИНИ:Hello"


def test_gemini_failure_falls_back_to_google(fake_client: FakeDeepLClient, fake_google, monkeypatch) -> None:
    """DeepL исчерпан, Gemini упал → перевод через Google."""
    fake_client.response = deepl.QuotaExceededException("Quota exceeded")

    import src.core.gemini_translate as gt
    monkeypatch.setattr(gt, "load_glossary_pairs", lambda: [])

    def boom(*a, **k):
        raise RuntimeError("gemini down")

    monkeypatch.setattr(gt, "translate_batch", boom)

    t = Translator(api_key="fake-key", gemini_api_key="gkey")
    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is False
    assert result.translated_text == "[G]Hello"


def test_engine_gemini_forces_gemini(fake_client: FakeDeepLClient, monkeypatch) -> None:
    """engine='gemini' → перевод сразу через Gemini, DeepL не вызывается."""
    fake_client.response = FakeTextResult("должно игнорироваться", "EN")
    import src.core.gemini_translate as gt
    monkeypatch.setattr(gt, "load_glossary_pairs", lambda: [])
    monkeypatch.setattr(gt, "translate_batch",
                        lambda texts, target, key, glossary=None, timeout=30: ["ГЕМИНИ:" + texts[0]])

    t = Translator(api_key="fake-key", gemini_api_key="gkey")
    t.engine = "gemini"
    result = t.translate("Hello", target_lang="RU")

    assert result.translated_text == "ГЕМИНИ:Hello"
    assert len(fake_client.calls) == 0


def test_engine_google_forces_google(fake_client: FakeDeepLClient, fake_google) -> None:
    """engine='google' → перевод сразу через Google, DeepL не вызывается."""
    fake_client.response = FakeTextResult("игнор", "EN")
    t = Translator(api_key="fake-key")
    t.engine = "google"
    result = t.translate("Hello", target_lang="RU")

    assert result.translated_text == "[G]Hello"
    assert len(fake_client.calls) == 0


def test_engine_deepl_no_fallback_on_quota(fake_client: FakeDeepLClient, monkeypatch) -> None:
    """engine='deepl' → при квоте ошибка, БЕЗ фолбэка (даже если есть ключ Gemini)."""
    fake_client.response = deepl.QuotaExceededException("Quota exceeded")
    import src.core.gemini_translate as gt
    monkeypatch.setattr(gt, "load_glossary_pairs", lambda: [])

    t = Translator(api_key="fake-key", gemini_api_key="gkey")
    t.engine = "deepl"
    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is True
    assert "лимит" in result.translated_text.lower()


def test_google_fallback_rejects_error_page(fake_client: FakeDeepLClient, monkeypatch) -> None:
    """DeepL исчерпан, но Google вернул HTML-страницу ошибки → это не перевод (is_error)."""
    fake_client.response = deepl.QuotaExceededException("Quota exceeded")

    class ErrorGoogle:
        def __init__(self, source=None, target=None) -> None:
            pass

        def translate(self, text):
            return "Error 500 (Server Error)!!1500. That's an error."

    import deep_translator
    monkeypatch.setattr(deep_translator, "GoogleTranslator", ErrorGoogle)
    monkeypatch.setattr(translator_module.time, "sleep", lambda s: None)
    t = Translator(api_key="fake-key")
    # локальный Argos и сервер локального перевода тоже недоступны — тогда честная ошибка
    t._translate_via_argos = lambda *a, **k: None
    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is True
    assert "недоступен" in result.translated_text.lower()


def test_argos_rescues_when_all_online_engines_fail(fake_client: FakeDeepLClient, monkeypatch) -> None:
    """DeepL исчерпан + Google упал → спасает локальный Argos (не ошибка)."""
    fake_client.response = deepl.QuotaExceededException("Quota exceeded")

    class ErrorGoogle:
        def __init__(self, source=None, target=None) -> None:
            pass

        def translate(self, text):
            return "Error 500 (Server Error)!!1500. That's an error."

    import deep_translator
    import src.core.argos_translate as at
    monkeypatch.setattr(deep_translator, "GoogleTranslator", ErrorGoogle)
    monkeypatch.setattr(translator_module.time, "sleep", lambda s: None)
    monkeypatch.setattr(at, "is_available", lambda: True)
    monkeypatch.setattr(at, "translate", lambda text, tgt, src=None: f"[ARGOS]{text}")

    t = Translator(api_key="fake-key")
    result = t.translate("Hello", target_lang="RU")

    assert result.is_error is False
    assert result.translated_text == "[ARGOS]Hello"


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


def test_exhausted_deepl_is_not_asked_again_for_an_hour(fake_client: FakeDeepLClient, fake_google,
                                                        monkeypatch) -> None:
    """Лимит DeepL месячный: спрашивать его на каждой фразе — лишние ~0.6 с."""
    now = [1000.0]
    monkeypatch.setattr(translator_module.time, "monotonic", lambda: now[0])
    fake_client.response = deepl.QuotaExceededException("Quota exceeded")
    t = Translator(api_key="fake-key")

    assert t.translate("Hello", target_lang="RU").translated_text == "[G]Hello"
    assert t.translate("World", target_lang="RU").translated_text == "[G]World"
    assert len(fake_client.calls) == 1, "исчерпанный DeepL спросили снова"

    now[0] += 3601   # через час — пробуем DeepL снова (лимит мог обновиться)
    fake_client.response = FakeTextResult("Снова DeepL", "EN")
    assert t.translate("Again", target_lang="RU").translated_text == "Снова DeepL"
    assert len(fake_client.calls) == 2


def test_rejected_deepl_key_is_not_asked_again(fake_client: FakeDeepLClient, fake_google) -> None:
    fake_client.response = deepl.AuthorizationException("Authorization failure")
    t = Translator(api_key="bad-key")

    t.translate("Hello", target_lang="RU")
    t.translate("World", target_lang="RU")

    assert len(fake_client.calls) == 1
