"""Живые субтитры прямых трансляций: сессии на сервере, без сети и без Google."""
import array
import base64
import http.client
import json
import threading
import time

import pytest

from tools.dubbing import live, server


class FakeTranslator:
    instances: list["FakeTranslator"] = []

    def __init__(self, api_key, glossary, on_text, on_status, on_stopped, *, source_factory, **kw):
        self.api_key, self.glossary = api_key, glossary
        self.on_text, self.on_status, self.on_stopped = on_text, on_status, on_stopped
        self.source = source_factory()
        self.only_lang = kw.get("only_lang")
        self.started = self.stopped = False
        FakeTranslator.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


class FakeRefine:
    """Текстовая модель: переводит законченные предложения заново."""

    def __init__(self):
        self.calls: list[tuple[list[str], list[str]]] = []
        self.answers: dict[str, str] = {}
        self.error: Exception | None = None

    def __call__(self, sentences, context, api_key, glossary):
        self.calls.append((sentences, context))
        if self.error:
            raise self.error
        return [self.answers.get(s, s.upper()) for s in sentences]


@pytest.fixture(autouse=True)
def fake_google(monkeypatch):
    FakeTranslator.instances.clear()
    monkeypatch.setattr(live, "LiveTranslator", FakeTranslator)
    monkeypatch.setattr(live, "_api_key", lambda: "key")
    monkeypatch.setattr(live, "_glossary", lambda: [("יהוה", "Иегова")])
    monkeypatch.setattr(live, "_REFINE_GAP", 0.0)
    yield
    live.stop_all()


@pytest.fixture(autouse=True)   # и без сети: уточнение идёт в фоне у каждой сессии
def refine(monkeypatch):
    fake = FakeRefine()
    monkeypatch.setattr(live, "_refine", fake)
    return fake


def _wait_for(condition, seconds: float = 3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return
        time.sleep(0.02)
    raise AssertionError("не дождались")


def _pcm(samples: int, value: int = 1000) -> bytes:
    return array.array("h", [value] * samples).tobytes()


def test_start_runs_translator_with_key_and_glossary():
    assert live.start_session()
    translator = FakeTranslator.instances[-1]
    assert translator.started
    assert translator.api_key == "key"
    assert translator.glossary == [("יהוה", "Иегова")]


def test_start_can_keep_only_hebrew_speech():
    live.start_session(only_lang="he")
    assert FakeTranslator.instances[-1].only_lang == "he"
    live.start_session()
    assert FakeTranslator.instances[-1].only_lang is None


def test_start_rejects_strange_language_code():
    with pytest.raises(ValueError):
        live.start_session(only_lang="../etc")


def test_start_without_key_is_refused(monkeypatch):
    monkeypatch.setattr(live, "_api_key", lambda: "")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        live.start_session()


def test_feed_converts_sound_and_returns_text_since_last_call():
    session = live.start_session()
    translator = FakeTranslator.instances[-1]
    translator.on_text("שלום ", "Мир ")
    translator.on_text("לכם.", "вам.")

    reply = live.feed(session, _pcm(4800), 48000)   # 100 мс при 48 кГц
    assert reply["original"] == "שלום לכם."
    assert reply["translated"] == "Мир вам."
    assert abs(len(translator.source.read()) - 3200) <= 2   # те же 100 мс при 16 кГц
    assert live.feed(session, _pcm(4800), 48000)["translated"] == ""


def test_rough_translation_is_shown_at_once():
    subs = live.Subtitles()
    subs.add("שלום ", " Привет ", now=0)
    assert subs.text() == "Привет"


def test_finished_sentence_goes_to_refinement_with_previous_as_context():
    subs = live.Subtitles()
    for i, (he, ru) in enumerate([("א.", "А."), (" ב.", " Б."), (" ג.", " В.")]):
        subs.add(he, ru, now=i)
        if i < 2:   # первые два уже уточнены
            subs.take_finished(now=i)
    context, batch = subs.take_finished(now=3)
    assert [s.source for s in batch] == ["ג."]
    assert context == ["א.", "ב."]
    assert subs.take_finished(now=4) == ([], [])   # повторно не отдаём


def test_refined_sentence_replaces_rough_one():
    subs = live.Subtitles()
    subs.add("יש לנו תוכנית רוחנית מעניינת.", " Программа, интересная.", now=0)
    subs.add(" ונבקש", " И попросим", now=1)
    _, batch = subs.take_finished(now=1)
    batch[0].final = "У нас интересная программа."
    assert subs.text() == "У нас интересная программа. И попросим"


def test_chunk_with_sentence_end_inside_starts_new_sentence():
    """«תודה דימה. תוכל גם» — конец одного предложения и начало другого в одном куске."""
    subs = live.Subtitles()
    subs.add(" תודה דימה. תוכל גם", "", now=0)
    subs.add("", " Спасибо, Дима.", now=0)
    _, batch = subs.take_finished(now=0)
    assert [s.source for s in batch] == ["תודה דימה."]
    batch[0].final = "Спасибо, Дима."
    subs.add(" לקרוא?", " Прочитаешь?", now=1)
    _, batch = subs.take_finished(now=1)
    assert [s.source for s in batch] == ["תוכל גם לקרוא?"]


def test_pause_in_speech_ends_sentence_without_punctuation():
    subs = live.Subtitles()
    subs.add("שלום לכולם", " Всем привет", now=0)
    assert subs.take_finished(now=1) == ([], [])
    _, batch = subs.take_finished(now=live._PAUSE_ENDS + 0.1)
    assert [s.source for s in batch] == ["שלום לכולם"]


def test_long_speech_without_punctuation_is_refined_in_parts():
    subs = live.Subtitles()
    subs.add("מילה " * (live._MAX_SOURCE // 5 + 1), " слово", now=0)
    assert len(subs.take_finished(now=0)[1]) == 1


def test_session_shows_refined_sentence(refine):
    session = live.start_session()
    refine.answers["שלום לכם."] = "Здравствуйте."
    FakeTranslator.instances[-1].on_text("שלום לכם.", " Мир вам.")
    _wait_for(lambda: live.feed(session, _pcm(480), 48000)["subtitles"] == "Здравствуйте.")
    assert refine.calls == [(["שלום לכם."], [])]


def test_refinement_failure_keeps_rough_translation(refine):
    refine.error = RuntimeError("лимит запросов исчерпан")
    session = live.start_session()
    FakeTranslator.instances[-1].on_text("שלום לכם.", " Мир вам.")
    _wait_for(lambda: refine.calls)
    assert live.feed(session, _pcm(480), 48000)["subtitles"] == "Мир вам."


def test_source_gives_silence_while_nothing_arrives():
    live.start_session()
    assert FakeTranslator.instances[-1].source.read() == bytes(6400)   # 200 мс тишины


def test_translator_error_reaches_the_extension():
    session = live.start_session()
    FakeTranslator.instances[-1].on_stopped("нет сети")
    assert live.feed(session, _pcm(480), 48000)["error"] == "нет сети"


def test_unknown_session_raises_keyerror():
    with pytest.raises(KeyError):
        live.feed("nope", _pcm(10), 48000)


def test_bad_sample_rate_is_rejected():
    session = live.start_session()
    with pytest.raises(ValueError):
        live.feed(session, _pcm(10), 0)


def test_stop_session_stops_translator():
    session = live.start_session()
    live.stop_session(session)
    assert FakeTranslator.instances[-1].stopped
    with pytest.raises(KeyError):
        live.feed(session, _pcm(10), 48000)


def test_session_without_sound_expires():
    """Вкладку закрыли — звук больше не придёт, а тишину в Google слать незачем."""
    session = live.start_session()
    live.expire_idle(now=time.monotonic() + live._IDLE_SECONDS + 1)
    assert FakeTranslator.instances[-1].stopped
    with pytest.raises(KeyError):
        live.feed(session, _pcm(10), 48000)


@pytest.fixture
def port():
    srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server._Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _post(port: int, path: str, body: dict) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    # Сервер пускает только свой Host (защита от DNS rebinding) — как у настоящего порта
    conn.request("POST", path, json.dumps(body),
                 {"Content-Type": "application/json", "Host": f"127.0.0.1:{server.PORT}"})
    resp = conn.getresponse()
    return resp.status, json.loads(resp.read() or b"{}")


def test_http_start_audio_stop(port):
    status, data = _post(port, "/live/start", {})
    assert status == 200
    session = data["session"]

    FakeTranslator.instances[-1].on_text("a", "б")
    pcm = base64.b64encode(_pcm(480)).decode()
    status, data = _post(port, "/live/audio", {"session": session, "rate": 48000, "pcm": pcm})
    assert status == 200 and data["translated"] == "б"

    assert _post(port, "/live/stop", {"session": session})[0] == 200
    assert _post(port, "/live/audio", {"session": session, "rate": 48000, "pcm": pcm})[0] == 404


def test_http_start_passes_language_filter(port):
    status, _ = _post(port, "/live/start", {"only_lang": "he"})
    assert status == 200
    assert FakeTranslator.instances[-1].only_lang == "he"


def test_http_start_without_key_explains(port, monkeypatch):
    monkeypatch.setattr(live, "_api_key", lambda: "")
    status, data = _post(port, "/live/start", {})
    assert status == 400 and "GEMINI_API_KEY" in data["error"]
