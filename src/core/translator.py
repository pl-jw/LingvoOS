"""
Перевод текста через DeepL API.

ОБУЧЕНИЕ:
- DeepL даёт бесплатно 500 000 символов в месяц — нам хватит надолго.
- SDK `deepl` синхронный. Делать `async` обёртку нет смысла: мы всё равно
  блокируем поток на время сетевого запроса. Заворачивание в async было бы
  «театром» без выгоды.
- Кэш в памяти (`dict`): одинаковый текст не дёргает API повторно.
  Это и быстрее, и экономит лимит.
- Все ошибки ловим узко (`AuthorizationException`, `QuotaExceededException`,
  `DeepLException`) и возвращаем `TranslationResult` с понятным сообщением.
  Принцип: переводчик НИКОГДА не падает — UI должен оставаться отзывчивым.
"""
from collections import OrderedDict
from dataclasses import dataclass, field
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


class Translator:
    """Переводчик через DeepL.

    Использование:
        t = Translator(api_key="...:fx")
        result = t.translate("Hello, world", target_lang="RU")
        print(result.translated_text)   # "Привет, мир"
    """

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self._client: Optional[deepl.Translator] = None
        self._cache: OrderedDict[CacheKey, TranslationResult] = OrderedDict()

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
            logger.error("Translator: ключ DeepL отклонён (AuthorizationException)")
            return self._error_result(text, target_lang, source_lang,
                                      "[ошибка: ключ DeepL недействителен]")
        except deepl.QuotaExceededException:
            logger.error("Translator: лимит DeepL превышен")
            return self._error_result(text, target_lang, source_lang,
                                      "[ошибка: лимит DeepL исчерпан на этот месяц]")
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
