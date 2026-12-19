"""Живой перевод звука компьютера: то, что играет в колонках → Gemini Live Translate → текст.

Модель отвечает голосом, но мы его не проигрываем: берём только расшифровки
оригинала и перевода. Поэтому программа не слышит саму себя.

Звук преобразуем через audioop (стандартная библиотека, есть до Python 3.12):
numpy из exe исключён намеренно, см. LingvoOS.spec.
"""
from __future__ import annotations

import array
import asyncio
import audioop
import base64
import json
import queue
import threading
import time
from typing import Callable, Optional

from loguru import logger

MODEL = "models/gemini-3.5-live-translate-preview"
_URL = ("wss://generativelanguage.googleapis.com/ws/"
        "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent")

STATUS_CONNECTING = "Подключаюсь…"
STATUS_LISTENING = "Слушаю"
STATUS_SILENCE = "Тишина: на компьютере ничего не играет"
STATUS_RECONNECT = "Связь прервалась, переподключаюсь…"

_RATE = 16000                    # что принимает модель: 16 кГц, моно, 16 бит
_SILENCE_RMS = 30                # тише этого — считаем, что ничего не играет
_SILENCE_SECONDS = 5.0
_MAX_FAILURES = 4                # неудач подряд — сдаёмся и показываем причину
_STABLE_SECONDS = 30.0           # столько прожившая связь обнуляет счётчик неудач
# Перевод отстаёт от речи на 0.2–1.5 с (замер 07.12): его показываем, если нужный
# язык звучал не раньше этого. Иначе обрезался бы конец фразы на смене языка.
_LANG_GRACE = 1.5


def _now() -> float:
    return time.monotonic()


def build_setup(target_lang: str, glossary: list[tuple[str, str]]) -> dict:
    """Первое сообщение сессии: язык перевода, расшифровки и глоссарий."""
    setup: dict = {
        "model": MODEL,
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "translationConfig": {"targetLanguageCode": target_lang},
        },
        "inputAudioTranscription": {},
        "outputAudioTranscription": {},
    }
    if glossary:
        rules = "; ".join(f"«{source}» → «{target}»" for source, target in glossary)
        setup["systemInstruction"] = {"parts": [{"text": (
            "Glossary. Always translate these terms exactly as specified, "
            f"never use another rendering: {rules}")}]}
    return {"setup": setup}


def parse_message(raw: str | bytes) -> tuple[str, str, bool, str]:
    """Ответ сервера → (кусок оригинала, кусок перевода, сервер просит переподключиться,
    язык речи этого куска оригинала: "he", "en" или "", если речи в сообщении нет)."""
    message = json.loads(raw)
    content = message.get("serverContent", {})
    heard = content.get("inputTranscription", {})
    return (heard.get("text", ""),
            content.get("outputTranscription", {}).get("text", ""),
            "goAway" in message,
            heard.get("languageCode", ""))


class PcmConverter:
    """16-битный звук устройства (любая частота и число каналов) → 16 кГц моно."""

    def __init__(self, rate: int, channels: int) -> None:
        self._rate = rate
        self._channels = channels
        self._state = None   # хвост передискретизации между кусками

    def convert(self, data: bytes) -> bytes:
        if self._channels == 2:
            data = audioop.tomono(data, 2, 0.5, 0.5)
        elif self._channels > 2:
            # Усредняем все каналы: в объёмном звуке речь идёт по центральному
            samples, n = array.array("h", data), self._channels
            data = array.array("h", (sum(samples[i:i + n]) // n
                                     for i in range(0, len(samples), n))).tobytes()
        if self._rate != _RATE:
            data, self._state = audioop.ratecv(data, 2, 1, self._rate, _RATE, self._state)
        return data


class LoopbackSource:
    """То, что играет в устройстве вывода по умолчанию (WASAPI loopback)."""

    def __enter__(self) -> "LoopbackSource":
        import pyaudiowpatch as pyaudio

        self._audio = pyaudio.PyAudio()
        try:
            device = self._audio.get_default_wasapi_loopback()
            rate, channels = int(device["defaultSampleRate"]), device["maxInputChannels"]
            self._converter = PcmConverter(rate, channels)
            self._chunks: queue.Queue[bytes] = queue.Queue(maxsize=100)   # ~10 с

            def on_audio(data, frames, time_info, flags):
                if self._chunks.full():   # сеть отстаёт — выбрасываем самое старое
                    try:
                        self._chunks.get_nowait()
                    except queue.Empty:
                        pass
                self._chunks.put_nowait(data)
                return (None, pyaudio.paContinue)

            self._stream = self._audio.open(
                format=pyaudio.paInt16, channels=channels, rate=rate, input=True,
                input_device_index=device["index"], frames_per_buffer=rate // 10,
                stream_callback=on_audio,
            )
            logger.info(f"Живой перевод: слушаю «{device['name']}» ({rate} Гц, {channels} кан.)")
        except Exception:
            self._audio.terminate()
            raise
        return self

    def __exit__(self, *exc) -> None:
        try:
            self._stream.stop_stream()
            self._stream.close()
        finally:
            self._audio.terminate()

    def read(self) -> bytes:
        """Очередной кусок 16 кГц моно. Пока ничего не играет, Windows не присылает
        данных — тогда отдаём тишину, чтобы модель могла закончить фразу."""
        try:
            data = self._chunks.get(timeout=0.2)
        except queue.Empty:
            return bytes(_RATE // 5 * 2)   # 200 мс тишины
        return self._converter.convert(data)


class LiveTranslator:
    """Одна сессия «Старт → Стоп» в своём потоке. Колбэки зовутся из этого потока."""

    def __init__(
        self,
        api_key: str,
        glossary: list[tuple[str, str]],
        on_text: Callable[[str, str], None],
        on_status: Callable[[str], None],
        on_stopped: Callable[[str], None],      # "" — остановлен по просьбе
        *,
        target_lang: str = "ru",
        source_factory: Callable = LoopbackSource,
        connect: Optional[Callable] = None,
        retry_delay: float = 1.0,
        only_lang: Optional[str] = None,   # "he": речь на других языках не показываем
    ) -> None:
        self._key = api_key
        self._glossary = glossary
        self._on_text = on_text
        self._on_status = on_status
        self._on_stopped = on_stopped
        self._target_lang = target_lang
        self._source_factory = source_factory
        self._connect = connect
        self._retry_delay = retry_delay
        self._only_lang = only_lang
        self._wanted_heard = float("-inf")   # когда последний раз звучал нужный язык
        self._stop = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._thread, daemon=True, name="live-translate").start()

    def stop(self) -> None:
        self._stop.set()

    def _thread(self) -> None:
        error = ""
        try:
            asyncio.run(self._run())
        except Exception as e:
            logger.error(f"Живой перевод остановлен: {type(e).__name__}: {e}")
            error = str(e) or type(e).__name__
        self._on_stopped(error)

    async def _run(self) -> None:
        connect = self._connect
        if connect is None:
            from websockets.asyncio.client import connect

        with self._source_factory() as source:
            failures = 0
            while not self._stop.is_set():
                self._on_status(STATUS_CONNECTING)
                started = time.monotonic()
                try:
                    # Ключ — в заголовке, а не в адресе: адреса попадают в журналы
                    async with connect(_URL, additional_headers={"x-goog-api-key": self._key},
                                       max_size=None, open_timeout=30) as ws:
                        await ws.send(json.dumps(build_setup(self._target_lang, self._glossary)))
                        await asyncio.wait_for(ws.recv(), 30)   # setupComplete
                        await self._session(ws, source)
                except Exception as e:
                    if time.monotonic() - started >= _STABLE_SECONDS:
                        failures = 0
                    failures += 1
                    logger.warning(f"Живой перевод: связь прервалась ({type(e).__name__}: {e})")
                    if failures >= _MAX_FAILURES:
                        raise
                    self._on_status(STATUS_RECONNECT)
                    await self._pause(self._retry_delay * 2 ** (failures - 1))

    async def _pause(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while not self._stop.is_set() and time.monotonic() < end:
            await asyncio.sleep(0.1)

    async def _session(self, ws, source) -> None:
        """Шлём звук и читаем текст, пока не попросят стоп или сервер — переподключиться."""
        self._on_status(STATUS_LISTENING)
        tasks = [asyncio.create_task(self._send(ws, source)),
                 asyncio.create_task(self._receive(ws))]
        try:
            while not self._stop.is_set():
                done, _ = await asyncio.wait(tasks, timeout=0.1,
                                             return_when=asyncio.FIRST_COMPLETED)
                if done:
                    for task in done:
                        task.result()   # обрыв связи всплывает здесь
                    return
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _send(self, ws, source) -> None:
        last_sound, silent = time.monotonic(), False
        while True:
            chunk = await asyncio.to_thread(source.read)
            if audioop.rms(chunk, 2) > _SILENCE_RMS:
                last_sound = time.monotonic()
                if silent:
                    silent = False
                    self._on_status(STATUS_LISTENING)
            elif not silent and time.monotonic() - last_sound >= _SILENCE_SECONDS:
                silent = True
                self._on_status(STATUS_SILENCE)
            await ws.send(json.dumps({"realtimeInput": {"audio": {
                "data": base64.b64encode(chunk).decode(),
                "mimeType": f"audio/pcm;rate={_RATE}",
            }}}))

    async def _receive(self, ws) -> None:
        while True:
            original, translation, go_away, lang = parse_message(await ws.recv())
            if self._only_lang:
                original, translation = self._keep_wanted_language(original, translation, lang)
            if original or translation:
                self._on_text(original, translation)
            if go_away:
                return

    def _keep_wanted_language(self, original: str, translation: str, lang: str) -> tuple[str, str]:
        """Указать модели язык речи нельзя, но каждый кусок оригинала приходит с кодом
        языка. Чужой оригинал не показываем; перевод — только если нужный язык звучал
        только что: перевод отстаёт от речи меньше чем на _LANG_GRACE."""
        now = _now()
        if lang == self._only_lang:
            self._wanted_heard = now
        elif lang:
            original = ""
        if translation and now - self._wanted_heard > _LANG_GRACE:
            translation = ""
        return original, translation
