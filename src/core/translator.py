"""
Перевод текста через DeepL API.

ОБУЧЕНИЕ:
- Порядок движков: DeepL (основной) → Gemini (запасной, лучший для иврита, если
  задан ключ) → Google (крайний, без ключа/лимита). Так при исчерпании квоты DeepL
  или для иврита приложение всё равно переводит, а не остаётся без результата.
- SDK `deepl` синхронный. Делать `async` обёртку нет смысла: мы всё равно
  блокируем поток на время сетевого запроса. Заворачивание в async было бы
  «театром» без выгоды.
- Кэш в памяти (`dict`): одинаковый текст не дёргает API повторно.
  Это и быстрее, и экономит лимит.
- Все ошибки ловим узко (`AuthorizationException`, `QuotaExceededException`,
  `DeepLException`) и возвращаем `TranslationResult` с понятным сообщением.
  Принцип: переводчик НИКОГДА не падает — UI должен оставаться отзывчивым.
"""
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Optional
import deepl
from loguru import logger


@dataclass
class TranslationResult:
    """Результат перевода. is_error=True означает, что translated_text — это сообщение об ошибке."""
    source_text: str
    translated_text: str
    source_lang: str
    target_lang: str
    is_error: bool = False


# Кэш-ключ: (исходный_текст, целевой_язык, исходный_язык_или_None_для_автоопределения)
CacheKey = tuple[str, str, Optional[str]]

_CACHE_MAX = 200   # максимум записей в LRU-кэше
_DEEPL_RETRY_AFTER = 3600   # с: месячный лимит DeepL за час не вернётся

# Языки, которых нет в DeepL, — переводим через Google (deep-translator).
# Пока это только иврит: DeepL не поддерживает его ни как источник, ни как цель.
_GOOGLE_ONLY = {"HE"}


def _to_google_code(code: Optional[str]) -> str:
    """Код языка DeepL → код Google. AUTO/None → 'auto', HE → 'iw' (легаси-код
    иврита в Google), региональные коды вроде EN-GB/PT-PT → базовый (en/pt)."""
    if not code or code.upper() == "AUTO":
        return "auto"
    c = code.upper()
    if c.startswith("HE"):
        return "iw"
    return c.split("-")[0].lower()


def _looks_like_google_error(text: str) -> bool:
    """Бесплатный эндпоинт Google при сбое/блокировке возвращает HTML-страницу
    ошибки вместо перевода. Ловим её, чтобы не показать пользователю как перевод."""
    head = text[:120].lower()
    return "error 500" in head or "server error" in head or "that’s an error" in head or "that's an error" in head


def _looks_hebrew(text: str) -> bool:
    """Есть ли в тексте буквы ивритского алфавита (блок Unicode U+0590–U+05FF)."""
    return any("֐" <= ch <= "׿" for ch in text)


def _needs_google(text: str, target_lang: str, source_lang: Optional[str]) -> bool:
    if (target_lang or "").upper() in _GOOGLE_ONLY or (source_lang or "").upper() in _GOOGLE_ONLY:
        return True
    # Источник «Авто», но текст на иврите — DeepL его не распознаёт, ведём в Google.
    if (not source_lang or source_lang.upper() == "AUTO") and _looks_hebrew(text):
        return True
    return False


class Translator:
    """Переводчик через DeepL.

    Использование:
        t = Translator(api_key="...:fx")
        result = t.translate("Hello, world", target_lang="RU")
        print(result.translated_text)   # "Привет, мир"
    """

    def __init__(self, api_key: str, gemini_api_key: str = "") -> None:
        self.api_key = api_key
        self.engine = "auto"   # "auto"|"deepl"|"gemini"|"google" — ручной выбор движка
        self._gemini_key = gemini_api_key or ""
        self._glossary: list[tuple[str, str]] = []
        self._client: Optional[deepl.Translator] = None
        self._cache: OrderedDict[CacheKey, TranslationResult] = OrderedDict()
        # DeepL ответил «лимит исчерпан» или «ключ недействителен» — до этого
        # момента (time.monotonic) сразу идём к запасным движкам, а не тратим
        # на заведомый отказ ~0.6 с каждой фразы
        self._deepl_retry_at = 0.0

        if self._gemini_key:
            try:
                from src.core import gemini_translate
                self._glossary = gemini_translate.load_glossary_pairs()
                logger.info(f"Translator: Gemini включён (глоссарий: {len(self._glossary)} пар)")
            except Exception as e:
                logger.error(f"Translator: не удалось загрузить глоссарий Gemini: {e}")

        if api_key:
            try:
                # Конструктор DeepL ключ не валидирует — реальная проверка при первом запросе.
                self._client = deepl.Translator(api_key)
                logger.info("Translator: DeepL клиент создан")
            except Exception as e:
                logger.error(f"Translator: не удалось создать DeepL клиент: {e}")
        else:
            logger.warning("Translator: API ключ пуст — переводы будут возвращать ошибку")

    def translate(
        self,
        text: str,
        target_lang: str = "RU",
        source_lang: Optional[str] = None,
    ) -> TranslationResult:
        """Переводит текст. Никогда не бросает исключений — всегда возвращает результат."""
        cache_key: CacheKey = (text, target_lang, source_lang)

        # 1. Кэш-хит — мгновенный возврат, без сетевого запроса.
        if cache_key in self._cache:
            logger.debug(f"Translator: cache hit ({len(text)} симв.)")
            return self._cache[cache_key]

        # 1.4. Ручной выбор движка (переключатель в трее): минуем авто-цепочку.
        if self.engine in ("deepl", "gemini", "google", "argos"):
            return self._translate_forced(self.engine, text, target_lang, source_lang, cache_key)

        # 1.5. Иврит DeepL не умеет — переводим через Google (не зависит от ключа DeepL).
        if _needs_google(text, target_lang, source_lang):
            return self._via_fallback_cached(text, target_lang, source_lang, cache_key)

        # 1.6. DeepL недавно отказал (лимит/ключ) — запасные движки сразу.
        if self._client is not None and time.monotonic() < self._deepl_retry_at:
            return self._via_fallback_cached(text, target_lang, source_lang, cache_key)

        # 2. Нет клиента — заглушка с понятным сообщением (не падаем).
        if self._client is None:
            return TranslationResult(
                source_text=text,
                translated_text="[нет API ключа DeepL — добавь ключ в .env]",
                source_lang=source_lang or "?",
                target_lang=target_lang,
                is_error=True,
            )

        # 3. Реальный запрос к DeepL.
        try:
            response = self._client.translate_text(
                text,
                target_lang=target_lang,
                source_lang=source_lang,
            )
            # Для одной строки возвращается TextResult; для списка — list[TextResult].
            translated = response.text
            detected = getattr(response, "detected_source_lang", None) or source_lang or "?"

            result = TranslationResult(
                source_text=text,
                translated_text=translated,
                source_lang=detected,
                target_lang=target_lang,
            )
            if len(self._cache) >= _CACHE_MAX:
                self._cache.popitem(last=False)   # вытесняем самый старый
            self._cache[cache_key] = result
            logger.info(f"Translator: переведено ({detected} → {target_lang}, {len(text)} симв.)")
            return result

        # ВАЖНО: ловим конкретные исключения СНАЧАЛА, общие — ПОТОМ.
        # Python проверяет блоки except по порядку и берёт первый подходящий.
        except deepl.AuthorizationException:
            logger.warning("Translator: ключ DeepL отклонён — час переводим запасными движками")
            self._deepl_retry_at = time.monotonic() + _DEEPL_RETRY_AFTER
            return self._via_fallback_cached(text, target_lang, source_lang, cache_key)
        except deepl.QuotaExceededException:
            logger.warning("Translator: лимит DeepL исчерпан — час переводим запасными движками")
            self._deepl_retry_at = time.monotonic() + _DEEPL_RETRY_AFTER
            return self._via_fallback_cached(text, target_lang, source_lang, cache_key)
        except deepl.DeepLException as e:
            msg = str(e).lower()
            if any(w in msg for w in ("connection", "timeout", "network", "refused", "unreachable")):
                logger.error(f"Translator: нет соединения: {e}")
                return self._error_result(text, target_lang, source_lang,
                                          "[нет интернета — проверьте подключение]")
            logger.error(f"Translator: DeepL error: {e}")
            return self._error_result(text, target_lang, source_lang,
                                      f"[ошибка DeepL: {e}]")
        except Exception as e:
            # Защитный последний рубеж — что-то совсем неожиданное (баг в SDK и т.п.).
            logger.exception(f"Translator: непредвиденная ошибка: {e}")
            return self._error_result(text, target_lang, source_lang,
                                      f"[непредвиденная ошибка: {e}]")

    _BATCH_MAX = 40   # строк в одном запросе к Gemini

    def translate_texts(
        self,
        texts: list[str],
        target_lang: str = "RU",
        source_lang: Optional[str] = None,
    ) -> list[str]:
        """Переводит СПИСОК строк (абзацы документа, реплики субтитров).

        Если доступен Gemini — отправляет их пачками в ОДНОМ запросе: у бесплатного
        тарифа суточная квота считается по числу запросов, поэтому «по абзацу за
        запрос» выжигает её за один документ. При сбое Gemini — обычный пофразовый
        перевод (DeepL/Google) через translate()."""
        if not texts:
            return []

        if self._gemini_key and self.engine in ("auto", "gemini"):
            out: list[str] = []
            try:
                from src.core import gemini_translate
                for i in range(0, len(texts), self._BATCH_MAX):
                    chunk = texts[i:i + self._BATCH_MAX]
                    out.extend(
                        gemini_translate.translate_batch(
                            chunk, target_lang, self._gemini_key, self._glossary
                        )
                    )
                logger.info(f"Translator: пакетно переведено {len(texts)} строк через Gemini")
                return out
            except Exception as e:
                logger.warning(f"Translator: пакетный Gemini не удался ({e}) — пробуем локально")

        # Локальный Argos: тоже пакетно (модель уже в памяти — быстро) и без лимитов.
        if self.engine in ("auto", "argos"):
            try:
                from src.core import argos_translate
                if argos_translate.is_available():
                    out = argos_translate.translate_batch(texts, target_lang, source_lang)
                    logger.info(f"Translator: пакетно переведено {len(texts)} строк локально (Argos)")
                    return out
            except Exception as e:
                logger.warning(f"Translator: пакетный Argos не удался ({e}) — построчно")

        return [self.translate(t, target_lang, source_lang).translated_text for t in texts]

    def _translate_forced(
        self,
        engine: str,
        text: str,
        target_lang: str,
        source_lang: Optional[str],
        cache_key: CacheKey,
    ) -> TranslationResult:
        """Ручной выбор движка: переводит строго указанным движком, без авто-фолбэка.
        Кэшируем только успешный результат (ошибку — чтобы можно было повторить)."""
        if engine == "gemini":
            result = self._translate_via_gemini(text, target_lang, source_lang) or self._error_result(
                text, target_lang, source_lang,
                "[Gemini недоступен — проверьте ключ или лимит запросов]",
            )
        elif engine == "google":
            result = self._translate_via_google(text, target_lang, source_lang)
        elif engine == "argos":
            result = self._translate_via_argos(text, target_lang, source_lang) or self._error_result(
                text, target_lang, source_lang,
                "[локальный переводчик недоступен — установите пакет argostranslate]",
            )
        else:  # "deepl"
            result = self._deepl_only(text, target_lang, source_lang)

        if not result.is_error:
            if len(self._cache) >= _CACHE_MAX:
                self._cache.popitem(last=False)
            self._cache[cache_key] = result
        return result

    def _deepl_only(
        self,
        text: str,
        target_lang: str,
        source_lang: Optional[str],
    ) -> TranslationResult:
        """DeepL напрямую, без фолбэка (для ручного выбора движка «DeepL»)."""
        if self._client is None:
            return self._error_result(text, target_lang, source_lang,
                                      "[нет API ключа DeepL — добавь ключ в .env]")
        try:
            response = self._client.translate_text(text, target_lang=target_lang, source_lang=source_lang)
            detected = getattr(response, "detected_source_lang", None) or source_lang or "?"
            return TranslationResult(text, response.text, detected, target_lang)
        except deepl.QuotaExceededException:
            return self._error_result(text, target_lang, source_lang,
                                      "[ошибка: лимит DeepL исчерпан на этот месяц]")
        except deepl.AuthorizationException:
            return self._error_result(text, target_lang, source_lang,
                                      "[ошибка: ключ DeepL недействителен]")
        except Exception as e:
            return self._error_result(text, target_lang, source_lang, f"[ошибка DeepL: {e}]")

    def _via_fallback_cached(
        self,
        text: str,
        target_lang: str,
        source_lang: Optional[str],
        cache_key: CacheKey,
    ) -> TranslationResult:
        """Запасные движки в порядке Gemini → Google + кэш. Единая точка для иврита
        и фолбэка, когда DeepL исчерпан/недоступен."""
        result: Optional[TranslationResult] = None
        if self._gemini_key:
            result = self._translate_via_gemini(text, target_lang, source_lang)
        if result is None:
            result = self._translate_via_google(text, target_lang, source_lang)
        if result.is_error:
            # Последний рубеж — локальный Argos: без ключей, лимитов и интернета.
            local = self._translate_via_argos(text, target_lang, source_lang)
            if local is not None:
                result = local
        if len(self._cache) >= _CACHE_MAX:
            self._cache.popitem(last=False)
        self._cache[cache_key] = result
        return result

    def _translate_via_argos(
        self,
        text: str,
        target_lang: str,
        source_lang: Optional[str],
    ) -> Optional[TranslationResult]:
        """Локальный перевод (Argos): без ключей, лимитов и интернета.

        В dev-режиме зовём библиотеку напрямую; в собранном exe её нет — там просим
        локальный сервер озвучки (он живёт в venv и поднимается вместе с приложением).
        Возвращает None, если локальный перевод недоступен."""
        try:
            from src.core import argos_translate
            if argos_translate.is_available():
                out = argos_translate.translate(text, target_lang, source_lang)
                logger.info(f"Translator: переведено локально через Argos (→ {target_lang})")
                return TranslationResult(text, out, source_lang or "?", target_lang)
        except Exception as e:
            logger.warning(f"Translator: локальный Argos не сработал ({e})")

        try:
            import requests
            resp = requests.post(
                "http://127.0.0.1:8765/translate",
                json={"texts": [text], "target_lang": target_lang, "source_lang": source_lang},
                timeout=60,
            )
            if resp.status_code == 200:
                out = resp.json().get("translations", [""])[0]
                if out:
                    logger.info(f"Translator: переведено локально через сервер (→ {target_lang})")
                    return TranslationResult(text, out, source_lang or "?", target_lang)
        except Exception as e:
            logger.warning(f"Translator: локальный сервер перевода недоступен ({e})")
        return None

    def _translate_via_gemini(
        self,
        text: str,
        target_lang: str,
        source_lang: Optional[str],
    ) -> Optional[TranslationResult]:
        """Пробует перевести через Gemini (с глоссарием). Возвращает результат либо
        None — тогда вызывающий переходит на Google."""
        try:
            from src.core import gemini_translate
            out = gemini_translate.translate_batch(
                [text], target_lang, self._gemini_key, self._glossary
            )
            translated = out[0] if out else ""
            if translated:
                logger.info(f"Translator: переведено через Gemini (→ {target_lang}, {len(text)} симв.)")
                return TranslationResult(
                    source_text=text,
                    translated_text=translated,
                    source_lang=source_lang or "?",
                    target_lang=target_lang,
                )
        except Exception as e:
            logger.warning(f"Translator: Gemini недоступен ({e}) — переходим на Google")
        return None

    def _translate_via_google(
        self,
        text: str,
        target_lang: str,
        source_lang: Optional[str],
    ) -> TranslationResult:
        """Перевод через Google (deep-translator): для иврита и как запасной движок
        при исчерпании/сбое DeepL. Бесплатный эндпоинт Google бывает перегружен —
        делаем один повтор и проверяем, что вернулся перевод, а не страница ошибки."""
        from deep_translator import GoogleTranslator

        src = _to_google_code(source_lang)
        tgt = _to_google_code(target_lang)
        last_err = "пустой ответ"
        for attempt in range(2):
            try:
                translated = GoogleTranslator(source=src, target=tgt).translate(text)
                if translated and not _looks_like_google_error(translated):
                    logger.info(f"Translator: переведено через Google ({src} → {tgt}, {len(text)} симв.)")
                    return TranslationResult(
                        source_text=text,
                        translated_text=translated,
                        source_lang=source_lang or "?",
                        target_lang=target_lang,
                    )
                last_err = "Google вернул страницу ошибки"
            except Exception as e:
                last_err = str(e)
            time.sleep(0.5 * (attempt + 1))

        logger.error(f"Translator: Google fallback error: {last_err}")
        return self._error_result(
            text, target_lang, source_lang,
            "[перевод недоступен: DeepL исчерпан, Google временно не отвечает — попробуйте позже]",
        )

    @staticmethod
    def _error_result(
        text: str,
        target_lang: str,
        source_lang: Optional[str],
        message: str,
    ) -> TranslationResult:
        """Хелпер: собирает TranslationResult с флагом ошибки."""
        return TranslationResult(
            source_text=text,
            translated_text=message,
            source_lang=source_lang or "?",
            target_lang=target_lang,
            is_error=True,
        )
