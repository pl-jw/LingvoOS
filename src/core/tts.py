"""
Озвучка через Microsoft Edge TTS + воспроизведение через pygame.

ОБУЧЕНИЕ:
- edge-tts — бесплатный TTS от Microsoft (тот же голос, что в Edge-браузере).
  Работает через публичный HTTP API, без ключей.
- edge-tts SDK асинхронный. Мы прячем async внутри sync-метода через asyncio.run().
  Снаружи наш API выглядит синхронным — вызывающий код об этом не знает.
- Кэш на диск: аудио сохраняем в resources/audio_cache/{hash(text)}.mp3.
  Один и тот же текст не синтезируется дважды между запусками приложения.
- pygame.mixer воспроизводит MP3. init() надо вызвать один раз при старте приложения.
"""
import asyncio
import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Optional

import pygame
from loguru import logger

from src.config import settings


# Голоса Edge TTS. Полный список: edge-tts --list-voices
VOICES: dict[str, str] = {
    "en-us-male":   "en-US-GuyNeural",
    "en-us-female": "en-US-JennyNeural",
    "en-gb-male":   "en-GB-RyanNeural",
    "en-gb-female": "en-GB-SoniaNeural",
}

DEFAULT_VOICE = VOICES["en-us-male"]

_CHUNK_MAX  = 900   # максимум символов на один синтез edge-tts
_TTS_TEXT_MAX = 9000  # тексты длиннее этого не озвучиваются


def _split_into_chunks(text: str) -> list[str]:
    """Разбивает текст на фрагменты ≤ _CHUNK_MAX символов по границам предложений."""
    if len(text) <= _CHUNK_MAX:
        return [text]
    sentences = re.split(r'(?<=[.!?\n])\s*', text)
    chunks: list[str] = []
    current = ""
    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        piece = (current + " " + sent) if current else sent
        if len(piece) <= _CHUNK_MAX:
            current = piece
        else:
            if current:
                chunks.append(current)
            if len(sent) > _CHUNK_MAX:
                for i in range(0, len(sent), _CHUNK_MAX):
                    chunks.append(sent[i:i + _CHUNK_MAX])
                current = ""
            else:
                current = sent
    if current:
        chunks.append(current)
    return chunks or [text]


def init_pygame_mixer() -> bool:
    """
    Инициализирует pygame.mixer. Вызывать один раз при старте приложения.
    Возвращает True если успешно, False — если pygame недоступен.
    """
    try:
        pygame.mixer.init()
        logger.info("pygame.mixer initialized")
        return True
    except Exception as e:
        logger.error(f"pygame.mixer init failed: {e}")
        return False


def _text_to_cache_path(text: str, voice: str) -> Path:
    """
    Вычисляет путь к файлу кэша для данного текста и голоса.

    Имя файла — SHA-256 хэш от (text + voice). Гарантирует уникальность
    без коллизий и без небезопасных символов в имени файла.
    """
    key = f"{voice}|{text}"
    file_hash = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]  # первые 16 символов — достаточно
    return settings.audio_cache_dir / f"{file_hash}.mp3"


async def _synthesize_async(text: str, voice: str, output_path: Path) -> None:
    """
    Async-ядро синтеза: дёргает edge-tts, сохраняет MP3 на диск.
    Вызывается только через synthesize() — снаружи async не виден.
    """
    import edge_tts
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(str(output_path))


class TTS:
    """Сервис озвучки текста через Edge TTS.

    Использование:
        tts = TTS()
        path = tts.synthesize("Hello, world")
        tts.play(path)

        # Или одной строкой:
        tts.speak("Hello, world")
    """

    def __init__(self, voice: str = DEFAULT_VOICE) -> None:
        self.voice = voice
        self._stopped = False   # True — play() должен прервать воспроизведение
        self._paused  = False   # True — play() ждёт unpause()
        logger.info(f"TTS initialized with voice: {voice}")

    def synthesize(self, text: str, voice: Optional[str] = None) -> Optional[Path]:
        """
        Синтезирует речь и возвращает путь к MP3 файлу.

        voice — конкретный голос Edge TTS; если None — используется self.voice.
        Длинные тексты автоматически разбиваются на чанки и склеиваются в один файл.
        Если файл уже есть в кэше — возвращает кэшированный путь без нового запроса.
        Если синтез не удался — возвращает None (не падает).
        """
        if not text or not text.strip():
            return None
        if len(text) > _TTS_TEXT_MAX:
            logger.warning(f"TTS: текст слишком длинный ({len(text)} симв.), пропуск")
            return None

        actual_voice = voice if voice is not None else self.voice
        cache_path = _text_to_cache_path(text, actual_voice)

        if cache_path.exists():
            logger.debug(f"TTS: cache hit → {cache_path.name}")
            return cache_path

        chunks = _split_into_chunks(text)
        if len(chunks) == 1:
            return self._synthesize_one(text, actual_voice, cache_path)
        return self._synthesize_chunked(chunks, actual_voice, cache_path)

    def _synthesize_one(self, text: str, voice: str, out_path: Path) -> Optional[Path]:
        """Синтезирует один фрагмент, до 2 попыток (edge-tts бывает нестабилен)."""
        for attempt in range(1, 3):
            try:
                asyncio.run(_synthesize_async(text, voice, out_path))
                logger.info(f"TTS: синтезировано → {out_path.name}")
                return out_path
            except Exception as e:
                out_path.unlink(missing_ok=True)
                if attempt < 2:
                    logger.warning(f"TTS: попытка {attempt} не удалась, повтор: {e}")
                else:
                    logger.error(f"TTS.synthesize error (голос={voice!r}): {e}")
        return None

    def _synthesize_chunked(
        self, chunks: list[str], voice: str, out_path: Path
    ) -> Optional[Path]:
        """Синтезирует несколько чанков и склеивает MP3 в один файл."""
        tmp_paths: list[Path] = []
        try:
            for chunk in chunks:
                fd, tmp = tempfile.mkstemp(suffix=".mp3")
                os.close(fd)
                tmp_path = Path(tmp)
                tmp_paths.append(tmp_path)
                if self._synthesize_one(chunk, voice, tmp_path) is None:
                    return None

            with out_path.open("wb") as f:
                for tp in tmp_paths:
                    f.write(tp.read_bytes())
            logger.info(
                f"TTS: склеено {len(chunks)} чанков → {out_path.name}"
            )
            return out_path
        except Exception as e:
            logger.error(f"TTS._synthesize_chunked error: {e}")
            out_path.unlink(missing_ok=True)
            return None
        finally:
            for tp in tmp_paths:
                tp.unlink(missing_ok=True)

    def stop(self) -> None:
        """Немедленно прерывает текущее воспроизведение (thread-safe)."""
        self._stopped = True
        self._paused  = False
        try:
            if pygame.mixer.get_init():
                pygame.mixer.music.unpause()
                pygame.mixer.music.stop()
        except Exception:
            pass

    def pause(self) -> None:
        """Ставит воспроизведение на паузу (thread-safe)."""
        self._paused = True
        try:
            if pygame.mixer.get_init():
                pygame.mixer.music.pause()
        except Exception:
            pass

    def unpause(self) -> None:
        """Продолжает воспроизведение после паузы (thread-safe)."""
        self._paused = False
        try:
            if pygame.mixer.get_init():
                pygame.mixer.music.unpause()
        except Exception:
            pass

    def play(self, audio_path: Path) -> bool:
        """
        Воспроизводит MP3 файл через pygame.mixer.
        Блокирует поток до конца воспроизведения или до вызова stop().
        Возвращает True если доиграло до конца, False если было прервано.
        """
        self._stopped = False
        self._paused  = False
        try:
            pygame.mixer.music.load(str(audio_path))
            pygame.mixer.music.play()
            while not self._stopped and (pygame.mixer.music.get_busy() or self._paused):
                pygame.time.wait(50)
        except Exception as e:
            logger.error(f"TTS.play error: {e}")
            return False
        return not self._stopped

    def speak(self, text: str) -> None:
        """Синтезирует и воспроизводит текст одним вызовом."""
        path = self.synthesize(text)
        if path is not None:
            self.play(path)
