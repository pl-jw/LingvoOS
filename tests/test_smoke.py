"""
Smoke-тесты — проверяем, что всё импортируется и базовая логика работает.

ОБУЧЕНИЕ:
- pytest находит все функции test_* в файлах test_*.py и запускает их
- assert проверяет условие, если False — тест провален
"""
from src.config import settings
from src.core.translator import Translator, TranslationResult
from src.core.phonetics import Phonetics


def test_config_loads() -> None:
    """Настройки загружаются без ошибок."""
    assert settings is not None
    assert settings.hotkey  # хоткей задан (не пустая строка)


def test_translator_creates() -> None:
    """Переводчик создаётся."""
    t = Translator(api_key="test")
    assert t.api_key == "test"


def test_phonetics_creates() -> None:
    """Phonetics создаётся."""
    p = Phonetics()
    assert p is not None
