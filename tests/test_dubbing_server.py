"""
Тесты проверок безопасности локального сервера.
"""
import socket
import threading
import time

import pytest

from tools.dubbing import server
from tools.dubbing.server import filter_media_urls, host_allowed, origin_allowed, validate_public_url


def test_origin_allowed_for_extension_and_local_tools():
    assert origin_allowed(None)
    assert origin_allowed("")
    assert origin_allowed("chrome-extension://abcdefgh")
    assert origin_allowed("moz-extension://abcdefgh")


def test_origin_rejected_for_websites():
    assert not origin_allowed("https://evil.example.com")
    assert not origin_allowed("http://localhost:3000")


def test_validate_public_url_accepts_public_https():
    validate_public_url("https://www.youtube.com/watch?v=jNQXAC9IVRw")


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/x",
        "https://127.0.0.1/admin",
        "http://localhost:8080/",
        "http://192.168.1.1/router",
        "http://169.254.169.254/latest/meta-data/",
        "не ссылка",
    ],
)
def test_validate_public_url_rejects_local_and_nonhttp(url):
    with pytest.raises(ValueError):
        validate_public_url(url)


def test_filter_media_urls_keeps_public_drops_local():
    urls = [
        "https://www.youtube.com/stream/master.m3u8?token=abc",
        "http://127.0.0.1:8765/voiceover",  # SSRF-попытка
        "file:///etc/passwd",
        12345,  # не строка
    ]
    assert filter_media_urls(urls) == ["https://www.youtube.com/stream/master.m3u8?token=abc"]


def test_filter_media_urls_handles_empty_and_caps_at_ten():
    assert filter_media_urls(None) == []
    assert filter_media_urls([]) == []
    many = [f"https://www.youtube.com/v{i}.m3u8" for i in range(15)]
    assert len(filter_media_urls(many)) == 10


def _all_tts_slots_busy(monkeypatch):
    monkeypatch.setattr(server, "_tts_slots", threading.BoundedSemaphore(1))
    assert server._tts_slots.acquire(blocking=False)


def test_busy_tts_gives_up_after_queue_timeout(monkeypatch):
    monkeypatch.setattr(server, "_TTS_QUEUE_TIMEOUT", 0.05)
    _all_tts_slots_busy(monkeypatch)
    with pytest.raises(server.TtsBusyError):
        server.try_synth_tts_cached("Новая реплика", "ru-RU-SvetlanaNeural")


def test_busy_tts_waits_in_queue_instead_of_rejecting(monkeypatch):
    # Запрос во время чужого синтеза раньше сразу получал 429 — и расширение
    # на минуту уходило на голос Chrome. Теперь он дожидается своей очереди.
    monkeypatch.setattr(server, "synth_tts_bytes", lambda text, voice, rate: b"queued-audio")
    monkeypatch.setattr(server, "_tts_cache", {})
    _all_tts_slots_busy(monkeypatch)
    threading.Timer(0.1, server._tts_slots.release).start()

    assert server.try_synth_tts_cached("Реплика из очереди", "ru-RU-SvetlanaNeural") == b"queued-audio"


def test_tts_synthesizes_in_parallel(monkeypatch):
    # Microsoft отвечает по ~4 с: по одной фразе предзагрузка не успевает за видео
    barrier = threading.Barrier(2, timeout=2)

    def fake_synth(text, voice, rate):
        barrier.wait()  # пройдёт, только если оба синтеза идут одновременно
        return text.encode()

    monkeypatch.setattr(server, "synth_tts_bytes", fake_synth)
    monkeypatch.setattr(server, "_tts_cache", {})
    results = {}

    def request(text):
        results[text] = server.try_synth_tts_cached(text, "ru-RU-SvetlanaNeural")

    threads = [threading.Thread(target=request, args=(t,)) for t in ("раз", "два")]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert results == {"раз": "раз".encode(), "два": "два".encode()}


def test_busy_tts_returns_cached_audio(monkeypatch):
    key = ("ru-RU-SvetlanaNeural", 0, "Уже готовая реплика")
    monkeypatch.setattr(server, "_tts_cache", {key: b"cached-audio"})
    _all_tts_slots_busy(monkeypatch)
    assert server.try_synth_tts_cached(key[2], key[0], rate=key[1]) == b"cached-audio"

def test_host_allowed_only_for_loopback():
    """DNS rebinding: браузер, попавший на нас через чужое имя, шлёт чужой Host."""
    assert host_allowed(None)                 # HTTP/1.0 без Host — локальный инструмент
    assert host_allowed("127.0.0.1:8765")
    assert host_allowed("localhost:8765")
    assert host_allowed("LOCALHOST:8765")
    assert not host_allowed("evil.example.com:8765")
    assert not host_allowed("127.0.0.1.evil.example.com:8765")


def test_prefer_ipv4_moves_ipv4_ahead_and_keeps_ipv6(monkeypatch):
    v6a, v4a, v6b, v4b = ((fam, socket.SOCK_STREAM, 6, "", (ip, 443))
                          for fam, ip in ((socket.AF_INET6, "v6a"), (socket.AF_INET, "v4a"),
                                          (socket.AF_INET6, "v6b"), (socket.AF_INET, "v4b")))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [v6a, v4a, v6b, v4b])

    server.prefer_ipv4()
    server.prefer_ipv4()   # повторный вызов не оборачивает дважды

    order = [ai[4][0] for ai in socket.getaddrinfo("generativelanguage.googleapis.com", 443)]
    assert order == ["v4a", "v4b", "v6a", "v6b"]


def test_split_for_tts_keeps_short_phrase_whole():
    assert server.split_for_tts("Да. Нет. Может быть.") == ["Да. Нет. Может быть."]
    one_sentence = "Очень длинное предложение без единой точки " * 4
    assert server.split_for_tts(one_sentence) == [one_sentence]


def test_split_for_tts_balances_sentences_in_order():
    sentences = [f"Предложение номер {i}, в котором примерно тридцать знаков." for i in range(5)]
    text = " ".join(sentences)

    parts = server.split_for_tts(text)

    assert len(parts) == 3
    assert " ".join(parts) == text                      # ничего не потеряно, порядок тот же
    assert max(map(len, parts)) < 2.5 * min(map(len, parts))


def test_long_phrase_sentences_synthesize_concurrently(monkeypatch):
    import asyncio
    import sys
    import types

    class FakeCommunicate:
        barrier = None

        def __init__(self, text, voice, rate):
            self.text = text

        async def stream(self):
            if FakeCommunicate.barrier is None:
                FakeCommunicate.barrier = asyncio.Barrier(3)
            # пройдёт, только если все три куска синтезируются одновременно
            await asyncio.wait_for(FakeCommunicate.barrier.wait(), 2)
            yield {"type": "audio", "data": self.text.encode()}

    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=FakeCommunicate))
    text = " ".join(f"Предложение номер {i}, в котором примерно тридцать знаков." for i in range(3))

    audio = server.synth_tts_bytes(text, "ru-RU-SvetlanaNeural")

    assert audio == "".join(server.split_for_tts(text)).encode()


@pytest.mark.parametrize("raw, expected", [
    (754.5, 754.5), ("12", 12.0), (-3, 0.0), ("abc", 0.0), (None, 0.0),
    (float("inf"), 0.0), (float("nan"), 0.0),
])
def test_parse_position(raw, expected):
    assert server.parse_position(raw) == expected


def test_new_voiceover_cancels_previous_job(monkeypatch):
    """Две задачи делят процессор пополам, и ни одна не успевает за видео
    (26.11: 1.6× вместо 3.2×) — новая озвучка отменяет прежнюю."""
    started = []
    monkeypatch.setattr(server, "_run_job", lambda *args: started.append(args))
    monkeypatch.setattr(server, "_jobs", {})
    monkeypatch.setattr(server, "_cancels", {})

    first = server.start_job("https://stream.jw.org/home", "auto", [], 0.0)
    second = server.start_job("https://stream.jw.org/home", "auto", [], 754.0)

    for _ in range(100):
        if len(started) == 2:
            break
        time.sleep(0.01)
    by_id = {args[0]: args for args in started}
    assert by_id[first][-1].is_set(), "прежняя задача продолжает распознавать"
    assert not by_id[second][-1].is_set()
    assert by_id[second][4] == 754.0
    assert server._get_job(second)["status"] == "queued"


def test_cancelled_job_says_why(monkeypatch):
    from tools.dubbing import auto

    def cancelled(*args, **kwargs):
        raise auto.JobCancelled()

    monkeypatch.setattr(auto, "run_auto_job", cancelled)
    monkeypatch.setattr(auto, "release_models_later", lambda: None)
    monkeypatch.setattr(server, "_jobs", {})
    monkeypatch.setattr(server, "_cancels", {})

    server._run_job("job1", "https://page", "auto", [], 0.0, threading.Event())

    assert server._get_job("job1") == {"status": "error",
                                       "message": "Отменено: запущена новая озвучка"}
