"""Живые субтитры для прямых трансляций.

Трансляцию сервер не качает: stream.jw.org отдаёт её только ffmpeg, а ffmpeg
получает 403. Звук берёт расширение прямо у видео на странице и присылает
кусками; здесь он уходит в Gemini Live Translate (src.core.live_translate),
а накопившийся текст возвращается в ответ на каждый кусок.

Живой перевод идёт по 1–2 слова и не видит конца фразы: порядок слов сбивается,
ссылки на стихи рвутся. Поэтому законченное предложение оригинала ещё раз
переводит текстовая модель (с глоссарием и предыдущими фразами), и на экране
грубый перевод сменяется чистым через 1–2 секунды.
"""
from __future__ import annotations

import queue
import re
import threading
import time
import uuid

from loguru import logger

from src.core.live_translate import LiveTranslator, PcmConverter

_RATE = 16000
_IDLE_SECONDS = 20.0   # столько без звука от расширения — вкладку закрыли или видео на паузе
_SHOWN = 4             # последних предложений в тексте для экрана (расширение показывает до трёх)
_KEPT = 30             # столько предложений помним вообще
_CONTEXT = 2           # предыдущих предложений идут подсказкой к уточнению
_PAUSE_ENDS = 2.0      # пауза в речи дольше этого заканчивает предложение и без точки
_MAX_SOURCE = 220      # символов: длинную речь без точек уточняем частями
_REFINE_GAP = 4.0      # секунд между запросами уточнения: бесплатный Gemini — 15 в минуту
_SENTENCE_PIECES = re.compile(r"[^.!?…]*[.!?…]+|[^.!?…]+")   # «предложение.» или хвост без точки


def _api_key() -> str:
    from tools.dubbing.envfile import read_env_value

    return read_env_value("GEMINI_API_KEY")


def _glossary() -> list[tuple[str, str]]:
    from src.core.gemini_translate import load_glossary_pairs

    return load_glossary_pairs()


def _refine(sentences: list[str], context: list[str], api_key: str,
            glossary: list[tuple[str, str]]) -> list[str]:
    from src.core.gemini_translate import translate_speech

    return translate_speech(sentences, "RU", api_key, glossary, context)


class _Sentence:
    __slots__ = ("source", "draft", "final", "closed", "taken")

    def __init__(self) -> None:
        self.source = ""      # оригинал, как его расслышал Gemini Live
        self.draft = ""       # грубый живой перевод
        self.final = ""       # перевод целого предложения текстовой моделью
        self.closed = False   # предложение закончено
        self.taken = False    # отдано на уточнение


class Subtitles:
    """Текст субтитров: грубый живой перевод сразу, а законченное предложение —
    переведённым заново целиком.

    Кусок перевода относим к предложению, чей оригинал пришёл последним: перевод
    отстаёт от речи на долю секунды. Если угадали неточно, это видно лишь до
    уточнения — оно заменяет предложение целиком, ошибка не копится."""

    def __init__(self) -> None:
        self._items: list[_Sentence] = []
        self._heard = 0.0   # когда последний раз пришёл оригинал

    def add(self, original: str, translated: str, now: float) -> None:
        if original:
            self._heard = now
        for piece in _SENTENCE_PIECES.findall(original):
            item = self._items[-1] if self._items and not self._items[-1].closed else None
            if item is None:
                if not piece.strip():
                    continue
                item = self._new()
            item.source += piece
            if piece.rstrip()[-1:] in (".", "!", "?", "…") or len(item.source) >= _MAX_SOURCE:
                self._close(item)
        if translated:
            (self._items[-1] if self._items else self._new()).draft += translated

    def take_finished(self, now: float) -> tuple[list[str], list[_Sentence]]:
        """Законченные, ещё не уточнённые предложения и оригинал предыдущих (подсказка).
        Ушедшие с экрана не уточняем: их уже не увидят."""
        last = self._items[-1] if self._items else None
        if last and not last.closed and last.source.strip() and now - self._heard >= _PAUSE_ENDS:
            self._close(last)
        visible = self._items[-_SHOWN:]
        for item in self._items[:-_SHOWN]:
            item.taken = True
        batch = [s for s in visible if s.closed and not s.taken]
        if not batch:
            return [], []
        for item in batch:
            item.taken = True
        first = self._items.index(batch[0])
        context = [s.source for s in self._items[max(0, first - _CONTEXT):first] if s.source]
        return context, batch

    def text(self) -> str:
        parts = ((s.final or s.draft).strip() for s in self._items[-_SHOWN:])
        return " ".join(p for p in parts if p)

    def _new(self) -> _Sentence:
        self._items.append(_Sentence())
        del self._items[:-_KEPT]
        return self._items[-1]

    @staticmethod
    def _close(item: _Sentence) -> None:
        item.closed = True
        item.source = item.source.strip()


class QueueSource:
    """Звук для LiveTranslator: куски от расширения, а пока их нет — тишина."""

    def __init__(self) -> None:
        self._chunks: queue.Queue[bytes] = queue.Queue(maxsize=200)   # ~20-50 с

    def __enter__(self) -> "QueueSource":
        return self

    def __exit__(self, *exc) -> None:
        pass

    def put(self, pcm: bytes) -> None:
        if self._chunks.full():   # Google отстаёт — выбрасываем самое старое
            try:
                self._chunks.get_nowait()
            except queue.Empty:
                pass
        self._chunks.put_nowait(pcm)

    def read(self) -> bytes:
        try:
            return self._chunks.get(timeout=0.2)
        except queue.Empty:
            return bytes(_RATE // 5 * 2)   # 200 мс тишины


class _Session:
    def __init__(self, only_lang: str | None) -> None:
        self.source = QueueSource()
        self.last_audio = time.monotonic()
        self._lock = threading.Lock()
        self._original: list[str] = []
        self._translated: list[str] = []
        self._subtitles = Subtitles()
        self._status = ""
        self._error = ""
        self._converter: PcmConverter | None = None
        self._rate = 0
        self._closed = threading.Event()
        self._key, self._glossary = _api_key(), _glossary()
        self.translator = LiveTranslator(
            self._key, self._glossary, self._on_text, self._on_status, self._on_stopped,
            source_factory=lambda: self.source, only_lang=only_lang,
        )

    def start(self) -> None:
        self.translator.start()
        threading.Thread(target=self._refine_loop, daemon=True, name="live-refine").start()

    def close(self) -> None:
        self._closed.set()
        self.translator.stop()

    def _refine_loop(self) -> None:
        """Законченные предложения — в текстовую модель. Не чаще раза в _REFINE_GAP:
        что накопилось за это время, уходит одним запросом. Сбой — остаётся черновик."""
        last_call, failing = float("-inf"), False
        while not self._closed.wait(0.25):
            if time.monotonic() - last_call < _REFINE_GAP:
                continue
            with self._lock:
                context, batch = self._subtitles.take_finished(time.monotonic())
            if not batch:
                continue
            last_call = time.monotonic()
            try:
                finals = _refine([s.source for s in batch], context, self._key, self._glossary)
            except Exception as e:
                if not failing:   # квота может кончиться надолго — не пишем в журнал каждые 4 с
                    logger.warning(f"Живые субтитры: уточнение не удалось ({type(e).__name__}: {e})"
                                   " — показываю живой перевод как есть")
                failing = True
                continue
            failing = False
            with self._lock:
                for sentence, final in zip(batch, finals):
                    sentence.final = final

    def _on_text(self, original: str, translated: str) -> None:
        with self._lock:
            self._original.append(original)
            self._translated.append(translated)
            self._subtitles.add(original, translated, time.monotonic())

    def _on_status(self, status: str) -> None:
        self._status = status

    def _on_stopped(self, error: str) -> None:
        self._error = error

    def feed(self, pcm: bytes, rate: int) -> dict:
        if rate != self._rate:   # своя частота у звуковой карты зрителя
            self._converter, self._rate = PcmConverter(rate, 1), rate
        self.source.put(self._converter.convert(pcm))
        self.last_audio = time.monotonic()
        with self._lock:
            reply = {"original": "".join(self._original), "translated": "".join(self._translated),
                     "subtitles": self._subtitles.text(),
                     "status": self._status, "error": self._error}
            self._original.clear()
            self._translated.clear()
        return reply


_sessions: dict[str, _Session] = {}
_lock = threading.Lock()
_reaper: threading.Thread | None = None


def start_session(only_lang: str | None = None) -> str:
    """Новая сессия перевода. only_lang ("he") — речь на других языках не показывать.
    ValueError — нет ключа Gemini или странный код языка."""
    global _reaper
    if only_lang is not None and not re.fullmatch(r"[a-z]{2,3}", only_lang):
        raise ValueError(f"Странный код языка: {only_lang[:20]}")
    if not _api_key():
        raise ValueError("Нет ключа Gemini: добавьте GEMINI_API_KEY в файл .env программы")
    session_id = uuid.uuid4().hex[:12]
    session = _Session(only_lang)
    with _lock:
        _sessions[session_id] = session
        if _reaper is None or not _reaper.is_alive():
            _reaper = threading.Thread(target=_reap, daemon=True, name="live-reaper")
            _reaper.start()
    session.start()
    logger.info(f"Живые субтитры: сессия {session_id} начата"
                + (f", только речь «{only_lang}»" if only_lang else ""))
    return session_id


def feed(session_id: str, pcm: bytes, rate: int) -> dict:
    """Кусок звука (16 бит, моно, rate Гц) → текст, накопившийся с прошлого раза.
    KeyError — сессии нет (истекла или остановлена), ValueError — странная частота."""
    if not 8000 <= rate <= 192000:
        raise ValueError(f"Странная частота звука: {rate}")
    with _lock:
        session = _sessions[session_id]
    return session.feed(pcm, rate)


def stop_session(session_id: str) -> None:
    with _lock:
        session = _sessions.pop(session_id, None)
    if session is not None:
        session.close()
        logger.info(f"Живые субтитры: сессия {session_id} остановлена")


def expire_idle(now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    with _lock:
        idle = [sid for sid, s in _sessions.items() if now - s.last_audio > _IDLE_SECONDS]
    for session_id in idle:
        stop_session(session_id)


def stop_all() -> None:
    with _lock:
        ids = list(_sessions)
    for session_id in ids:
        stop_session(session_id)


def _reap() -> None:
    while True:
        time.sleep(2)
        expire_idle()
        with _lock:
            if not _sessions:
                return
