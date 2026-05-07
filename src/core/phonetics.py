"""
IPA-транскрипция через phonemizer + espeak-ng.

ОБУЧЕНИЕ:
- phonemizer — Python-обёртка над системной библиотекой espeak-ng.
- На Windows espeak-ng ставится как отдельная программа и кладёт DLL в Program Files.
  phonemizer не умеет её найти сам, поэтому мы передаём путь через set_library().
- На Linux/Mac phonemizer находит espeak-ng через системный PATH (установлено через apt/brew).
- Если espeak недоступен — модуль сообщает об этом, но НЕ падает (graceful degradation).
  Приложение работает без IPA, просто не показывает транскрипцию.
"""
import sys
from pathlib import Path
from typing import Optional
from loguru import logger


# Стандартные пути установки espeak-ng на Windows.
_WINDOWS_ESPEAK_PATHS: list[str] = [
    r"C:\Program Files\eSpeak NG\libespeak-ng.dll",
    r"C:\Program Files (x86)\eSpeak NG\libespeak-ng.dll",
]


def _setup_espeak_library() -> bool:
    """
    Пытается найти и подключить espeak-ng DLL (Windows) или проверить доступность (Linux/Mac).
    Возвращает True, если espeak готов к работе.
    """
    try:
        from phonemizer.backend import EspeakBackend

        # На Windows ищем DLL вручную.
        if sys.platform == "win32":
            for dll_path in _WINDOWS_ESPEAK_PATHS:
                if Path(dll_path).exists():
                    EspeakBackend.set_library(dll_path)
                    logger.debug(f"Phonetics: espeak DLL найдена: {dll_path}")
                    break

        return EspeakBackend.is_available()

    except Exception as e:
        logger.debug(f"Phonetics: ошибка при инициализации espeak: {e}")
        return False


# Проверяем один раз при загрузке модуля.
_ESPEAK_AVAILABLE: bool = _setup_espeak_library()

if not _ESPEAK_AVAILABLE:
    logger.warning(
        "espeak-ng недоступен — IPA-транскрипция отключена. "
        "Установи: winget install eSpeak-NG.eSpeak-NG"
    )
else:
    logger.info("Phonetics: espeak-ng готов к работе")


class Phonetics:
    """Генератор IPA-транскрипции через phonemizer + espeak-ng.

    Использование:
        p = Phonetics()
        ipa = p.transcribe("Hello, world")
        print(ipa)  # /həlˈoʊ wɜːld/
    """

    def transcribe(self, text: str, lang: str = "en-us") -> str:
        """
        Возвращает IPA-транскрипцию текста.

        Args:
            text: исходный текст (английский).
            lang: код языка для espeak ("en-us", "en-gb" и т.д.).

        Returns:
            IPA-строка вида "/həlˈoʊ/", или "" если espeak недоступен.
        """
        if not _ESPEAK_AVAILABLE:
            return ""

        if not text or not text.strip():
            return ""

        try:
            from phonemizer import phonemize

            result: str = phonemize(
                text,
                backend="espeak",
                language=lang,
                with_stress=True,   # включает знаки ударения ˈ и ˌ
                strip=True,          # убирает лишние пробелы и переносы
                njobs=1,             # мы сами управляем потоками — не плодим subprocess'ы
            )

            # phonemize возвращает транскрипцию без слэшей — добавляем обрамление.
            ipa = f"/{result.strip()}/" if result.strip() else ""
            logger.debug(f"Phonetics: '{text[:30]}' → '{ipa[:40]}'")
            return ipa

        except Exception as e:
            logger.error(f"Phonetics.transcribe error: {e}")
            return ""
