"""Живой перевод звука компьютера: без сети и без звуковой карты."""
import array
import asyncio
import itertools
import json
import threading
import time

from src.core import live_translate as lt


def test_setup_asks_for_translation_and_both_transcripts():
    setup = lt.build_setup("ru", [("יהוה", "Иегова")])["setup"]
    assert setup["model"] == lt.MODEL
    assert setup["generationConfig"]["translationConfig"] == {"targetLanguageCode": "ru"}
    assert setup["inputAudioTranscription"] == {}
    assert setup["outputAudioTranscription"] == {}
    assert "«יהוה» → «Иегова»" in setup["systemInstruction"]["parts"][0]["text"]


def test_setup_without_glossary_has_no_instruction():
    assert "systemInstruction" not in lt.build_setup("ru", [])["setup"]


def test_parse_message_takes_only_text_and_speech_language():
    raw = json.dumps({"serverContent": {
        "inputTranscription": {"text": "שלום", "languageCode": "he"},
        "outputTranscription": {"text": "Мир", "languageCode": "ru"},
        "modelTurn": {"parts": [{"inlineData": {"data": "AAAA"}}]},
    }}).encode()
    assert lt.parse_message(raw) == ("שלום", "Мир", False, "he")
    assert lt.parse_message('{"goAway": {"timeLeft": "5s"}}') == ("", "", True, "")


def test_converter_turns_48k_stereo_into_16k_mono():
    stereo = array.array("h", [1000, 3000] * 4800).tobytes()   # 100 мс
    out = array.array("h", lt.PcmConverter(48000, 2).convert(stereo))
    assert abs(len(out) - 1600) <= 1
    assert out[100] == 2000


def test_converter_mixes_all_surround_channels():
    frame = [0, 0, 600, 0, 0, 0]   # речь только в центральном канале 5.1
    data = array.array("h", frame * 160).tobytes()
    out = array.array("h", lt.PcmConverter(16000, 6).convert(data))
    assert list(out) == [100] * 160


class FakeSource:
    def __init__(self, sample: int = 1000):
        self.chunk = array.array("h", [sample] * 1600).tobytes()
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def read(self) -> bytes:
        time.sleep(0.01)
        return self.chunk


class FakeWS:
    """Отдаёт заготовленные ответы; потом молчит или рвёт связь."""

    def __init__(self, replies, drop: bool = False):
        self.replies = [json.dumps({"setupComplete": {}}), *map(json.dumps, replies)]
        self.drop = drop
        self.sent = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def send(self, message):
        self.sent.append(json.loads(message))

    async def recv(self):
        if self.replies:
            return self.replies.pop(0)
        if self.drop:
            raise ConnectionError("server closed")
        await asyncio.sleep(3600)


def _said(original: str, translation: str) -> dict:
    return {"serverContent": {"inputTranscription": {"text": original},
                              "outputTranscription": {"text": translation}}}


class Recorder:
    def __init__(self):
        self.texts, self.statuses, self.stopped = [], [], []
        self.got_text, self.done = threading.Event(), threading.Event()

    def on_text(self, original, translation):
        self.texts.append((original, translation))
        self.got_text.set()

    def on_status(self, status):
        self.statuses.append(status)

    def on_stopped(self, error):
        self.stopped.append(error)
        self.done.set()


def _translator(rec, connections, source=None):
    queue = list(connections)

    def connect(*args, **kwargs):
        item = queue.pop(0) if queue else ConnectionError("нет сети")
        if isinstance(item, Exception):
            raise item
        return item

    return lt.LiveTranslator("key", [], rec.on_text, rec.on_status, rec.on_stopped,
                             source_factory=lambda: source or FakeSource(),
                             connect=connect, retry_delay=0)


def test_session_sends_sound_and_delivers_text_until_stopped():
    rec, source = Recorder(), FakeSource()
    ws = FakeWS([_said("שלום", "Мир")])
    live = _translator(rec, [ws], source)
    live.start()
    assert rec.got_text.wait(5)
    time.sleep(0.1)
    live.stop()
    assert rec.done.wait(5)
    assert rec.texts == [("שלום", "Мир")]
    assert rec.stopped == [""]
    assert "setup" in ws.sent[0]
    assert ws.sent[1]["realtimeInput"]["audio"]["mimeType"] == "audio/pcm;rate=16000"
    assert source.closed


def test_reconnects_after_server_closes():
    rec = Recorder()
    live = _translator(rec, [FakeWS([], drop=True), FakeWS([_said("a", "б")])])
    live.start()
    assert rec.got_text.wait(5)
    live.stop()
    assert rec.done.wait(5)
    assert lt.STATUS_RECONNECT in rec.statuses
    assert rec.texts == [("a", "б")]


def test_gives_up_after_repeated_failures_and_reports_why():
    rec = Recorder()
    live = _translator(rec, [])
    live.start()
    assert rec.done.wait(5)
    assert "нет сети" in rec.stopped[0]


def _heard(text: str, lang: str) -> dict:
    return {"serverContent": {"inputTranscription": {"text": text, "languageCode": lang}}}


def _said_ru(text: str) -> dict:
    return {"serverContent": {"outputTranscription": {"text": text, "languageCode": "ru"}}}


def test_only_hebrew_drops_english_speech_and_its_translation(monkeypatch):
    """Перевод отстаёт от речи на долю секунды: перевод показываем, только если
    недавно звучал иврит. Английский оригинал не показываем совсем."""
    monkeypatch.setattr(lt, "_LANG_GRACE", 1.5)
    monkeypatch.setattr(lt, "_now", itertools.count(1).__next__)   # каждое сообщение — через 1 с
    rec = Recorder()
    ws = FakeWS([_heard("שלום", "he"), _said_ru("Мир."), _heard("Hello", "en"), _said_ru("Привет."),
                 _heard("לכם", "he"), _said_ru("Вам.")])
    live = lt.LiveTranslator("key", [], rec.on_text, rec.on_status, rec.on_stopped,
                             source_factory=FakeSource, connect=lambda *a, **k: ws,
                             retry_delay=0, only_lang="he")
    live.start()
    for _ in range(100):
        if ("", "Вам.") in rec.texts:
            break
        time.sleep(0.02)
    live.stop()
    assert rec.done.wait(5)
    shown = [t for t in rec.texts if t != ("", "")]
    assert shown == [("שלום", ""), ("", "Мир."), ("לכם", ""), ("", "Вам.")]


def test_translation_right_after_hebrew_is_kept(monkeypatch):
    """Конец перевода ивритской фразы может прийти, когда уже звучит английский."""
    monkeypatch.setattr(lt, "_LANG_GRACE", 60.0)
    rec = Recorder()
    ws = FakeWS([_heard("שלום", "he"), _heard("Hello", "en"), _said_ru("Мир.")])
    live = lt.LiveTranslator("key", [], rec.on_text, rec.on_status, rec.on_stopped,
                             source_factory=FakeSource, connect=lambda *a, **k: ws,
                             retry_delay=0, only_lang="he")
    live.start()
    assert rec.got_text.wait(5)
    for _ in range(100):
        if ("", "Мир.") in rec.texts:
            break
        time.sleep(0.02)
    live.stop()
    assert rec.done.wait(5)
    assert ("", "Мир.") in rec.texts


def test_reports_silence(monkeypatch):
    monkeypatch.setattr(lt, "_SILENCE_SECONDS", 0.05)
    rec = Recorder()
    live = _translator(rec, [FakeWS([])], FakeSource(sample=0))
    live.start()
    for _ in range(100):
        if lt.STATUS_SILENCE in rec.statuses:
            break
        time.sleep(0.05)
    live.stop()
    assert rec.done.wait(5)
    assert lt.STATUS_SILENCE in rec.statuses
