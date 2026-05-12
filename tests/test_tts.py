"""
Тесты TTS — без реального edge-tts и pygame.

ОБУЧЕНИЕ:
- Мы мокаем asyncio.run() и pygame.mixer, чтобы не делать сетевых запросов
  и не инициализировать аудио-оборудование в тестах.
- _text_to_cache_path() тестируем напрямую: это чистая функция без побочных эффектов.
"""
import asyncio
from pathlib import Path
from unittest.mock import patch, MagicMock, AsyncMock

import pytest

from src.core.tts import TTS, _text_to_cache_path, DEFAULT_VOICE
from src.core import tts as tts_module


# --- Тесты функции кэш-пути ---

def test_cache_path_is_deterministic() -> None:
    """Одинаковый текст + голос → всегда одинаковый путь."""
    path1 = _text_to_cache_path("hello", DEFAULT_VOICE)
    path2 = _text_to_cache_path("hello", DEFAULT_VOICE)
    assert path1 == path2


def test_cache_path_differs_for_different_text() -> None:
    """Разный текст → разный путь (нет коллизий)."""
    assert _text_to_cache_path("hello", DEFAULT_VOICE) != _text_to_cache_path("world", DEFAULT_VOICE)


def test_cache_path_differs_for_different_voice() -> None:
    """Одинаковый текст, разный голос → разный путь."""
    path_male   = _text_to_cache_path("hello", "en-US-GuyNeural")
    path_female = _text_to_cache_path("hello", "en-US-JennyNeural")
    assert path_male != path_female


def test_cache_path_is_mp3() -> None:
    """Файл кэша должен иметь расширение .mp3."""
    path = _text_to_cache_path("hello", DEFAULT_VOICE)
    assert path.suffix == ".mp3"


# --- Тесты TTS.synthesize ---

def test_synthesize_returns_cached_file_if_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Если файл кэша уже есть — не вызываем asyncio.run()."""
    fake_cache = tmp_path / "fake.mp3"
    fake_cache.touch()

    monkeypatch.setattr(tts_module, "_text_to_cache_path", lambda text, voice: fake_cache)

    with patch("asyncio.run") as mock_run:
        t = TTS()
        result = t.synthesize("hello")

    assert result == fake_cache
    mock_run.assert_not_called()


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_synthesize_calls_asyncio_run_on_cache_miss(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """При кэш-мисс вызываем asyncio.run() (синтез через edge-tts)."""
    cache_path = tmp_path / "new.mp3"
    monkeypatch.setattr(tts_module, "_text_to_cache_path", lambda text, voice: cache_path)

    def fake_asyncio_run(coro):
        # Имитируем успешный синтез: создаём файл.
        # coro — это объект корутины _synthesize_async; мы не запускаем её реально,
        # но закрываем чтобы Python не предупреждал о «never awaited».
        cache_path.touch()
        coro.close()

    with patch("asyncio.run", side_effect=fake_asyncio_run):
        t = TTS()
        result = t.synthesize("hello")

    assert result == cache_path


def test_synthesize_returns_none_on_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """При ошибке edge-tts возвращает None, не бросает исключение."""
    cache_path = tmp_path / "fail.mp3"
    monkeypatch.setattr(tts_module, "_text_to_cache_path", lambda text, voice: cache_path)

    with patch("asyncio.run", side_effect=RuntimeError("edge-tts is down")):
        t = TTS()
        result = t.synthesize("hello")

    assert result is None
    assert not cache_path.exists()  # частично созданный файл удалён


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_synthesize_skips_empty_text() -> None:
    """Пустой текст → None, без запросов к edge-tts."""
    with patch("asyncio.run") as mock_run:
        t = TTS()
        result = t.synthesize("")

    assert result is None
    mock_run.assert_not_called()


# ---------------------------------------------------------------------------
# Пауза / продолжение
# ---------------------------------------------------------------------------

def test_pause_sets_paused_flag() -> None:
    """pause() устанавливает _paused=True и вызывает pygame.mixer.music.pause()."""
    with patch("src.core.tts.pygame") as mock_pygame:
        mock_pygame.mixer.get_init.return_value = True
        t = TTS()
        t.pause()
        assert t._paused is True
        mock_pygame.mixer.music.pause.assert_called_once()


def test_unpause_clears_paused_flag() -> None:
    """unpause() сбрасывает _paused=False и вызывает pygame.mixer.music.unpause()."""
    with patch("src.core.tts.pygame") as mock_pygame:
        mock_pygame.mixer.get_init.return_value = True
        t = TTS()
        t._paused = True
        t.unpause()
        assert t._paused is False
        mock_pygame.mixer.music.unpause.assert_called_once()


def test_stop_clears_paused_flag() -> None:
    """stop() сбрасывает _paused=False."""
    with patch("src.core.tts.pygame") as mock_pygame:
        mock_pygame.mixer.get_init.return_value = True
        t = TTS()
        t._paused = True
        t.stop()
        assert t._paused is False
