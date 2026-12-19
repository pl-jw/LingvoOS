"""
Тесты автоматического режима: фолбэк скачивания на прямые адреса потоков.
"""
import subprocess
import sys
import threading
import time
import types

import numpy as np
import pytest

from tools.dubbing import auto


class _FakeYDL:
    """Подменяет yt_dlp.YoutubeDL: URL страницы «не поддерживается»,
    прямой поток скачивается успешно."""

    calls: list[dict] = []  # [{url, opts}] — каждая попытка; первое касание — extract_info()
    downloads: list[str] = []  # URL, дошедшие до download() (SSRF-тест проверяет пустоту)
    info_for: dict[str, dict] = {}  # url → что «извлёк» экстрактор (для SSRF-тестов)

    cookies: list = []  # куки в банке yt-dlp после extract_info (их выдаёт CDN)
    responses: dict = {}  # url → байты, которые отдаёт сеть yt-dlp (urlopen)

    def __init__(self, opts):
        self.opts = opts
        self.cookiejar = types.SimpleNamespace(get_cookies_for_url=lambda url: _FakeYDL.cookies)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def extract_info(self, url, download=False):
        _FakeYDL.calls.append({"url": url, "opts": self.opts})
        if "unsupported-site" in url:
            raise RuntimeError("Unsupported URL: " + url)
        return dict(_FakeYDL.info_for.get(url, {}))

    def urlopen(self, url):
        return types.SimpleNamespace(read=lambda: _FakeYDL.responses[url])

    def download(self, urls):
        url = urls[0]
        _FakeYDL.downloads.append(url)
        # «Скачали» звук
        outtmpl = self.opts["outtmpl"]
        (auto.Path(outtmpl.replace(".%(ext)s", ".m4a"))).write_bytes(b"fake")


@pytest.fixture
def fake_ytdlp(monkeypatch):
    _FakeYDL.calls = []
    _FakeYDL.downloads = []
    _FakeYDL.info_for = {}
    _FakeYDL.cookies = []
    _FakeYDL.responses = {}
    monkeypatch.setitem(
        __import__("sys").modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=_FakeYDL)
    )
    return _FakeYDL


@pytest.fixture
def fake_ffmpeg(monkeypatch):
    def run(cmd, capture_output, text):
        # Последний аргумент команды — путь выходного WAV
        auto.Path(cmd[-1]).write_bytes(b"RIFF")
        return types.SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(auto.subprocess, "run", run)


def test_download_reports_live_stream_instead_of_failing(tmp_path, fake_ytdlp, fake_ffmpeg):
    """Прямую трансляцию yt-dlp отдаёт ffmpeg, а stream.jw.org ему отказывает (403).
    Качать её не пытаемся: сразу говорим, что это трансляция, и не мучаем запасные адреса."""
    page = "https://unsupported-site.example/home?playerOpen=true"
    stream = "https://cdn.example/media/live/master.m3u8?token=abc"
    fake_ytdlp.info_for[stream] = {"is_live": True}

    with pytest.raises(auto.LiveStreamError, match="прямая трансляция"):
        auto.download_audio(page, tmp_path, media_urls=[stream, "https://cdn.example/master_720p.m3u8"])

    assert [c["url"] for c in fake_ytdlp.calls] == [page, stream]
    assert fake_ytdlp.downloads == []


def test_download_falls_back_to_media_url(tmp_path, fake_ytdlp, fake_ffmpeg):
    page = "https://unsupported-site.example/home?playerOpen=true"
    stream = "https://cdn.example/master.m3u8?token=abc"

    result = auto.download_audio(page, tmp_path, media_urls=[stream])

    assert result.name == "asr.wav"
    tried = [c["url"] for c in fake_ytdlp.calls]
    assert tried == [page, stream]
    # Прямой поток запрашивается с Referer страницы (CDN часто проверяет)
    assert fake_ytdlp.calls[1]["opts"]["http_headers"] == {"Referer": page}


def test_download_raises_when_all_candidates_fail(tmp_path, fake_ytdlp, fake_ffmpeg):
    with pytest.raises(RuntimeError, match="Не удалось скачать звук видео"):
        auto.download_audio(
            "https://unsupported-site.example/a",
            tmp_path,
            media_urls=["https://unsupported-site.example/b.m3u8"],
        )


def test_download_without_media_urls_uses_page_url_only(tmp_path, fake_ytdlp, fake_ffmpeg):
    result = auto.download_audio("https://ok.example/watch?v=1", tmp_path)
    assert result.name == "asr.wav"
    assert [c["url"] for c in fake_ytdlp.calls] == ["https://ok.example/watch?v=1"]


def test_run_auto_job_streams_cues_incrementally(tmp_path, monkeypatch):
    """Реплики отдаются пачками по мере распознавания, а не одним куском в конце."""
    # Сегментов чуть больше одной пачки — чтобы отдача точно была в два приёма
    # независимо от текущего значения _STREAM_BATCH.
    total = auto._STREAM_BATCH + 2
    segments = [{"start": i, "end": i + 1, "text": f"line{i}"} for i in range(total)]

    monkeypatch.setattr(auto, "AudioSource", lambda url, wd, mu=None, **kw: None)
    monkeypatch.setattr(auto, "stream_segments", lambda source, lang, **kw: (iter(segments), "en"))
    # Переводчик просто маркирует текст, чтобы проверить, что перевод пришит
    monkeypatch.setattr(auto, "_make_translator", lambda src: lambda texts: [f"ru:{t}" for t in texts])

    snapshots: list[int] = []
    cues = auto.run_auto_job(
        "https://ok.example/v", "auto", tmp_path,
        status_cb=lambda s, m: None,
        on_cues=lambda c: snapshots.append(len(c)),
    )

    # Все реплики переведены и в порядке
    assert [c["translated"] for c in cues] == [f"ru:line{i}" for i in range(total)]
    # Отдавались накопительно: сначала маленькая первая пачка (чтобы субтитры
    # появились сразу), затем хвост
    assert snapshots == [auto._STREAM_BATCH_FIRST, total]
    # on_cues получает копию, а не ссылку на изменяемый буфер
    assert snapshots[-1] == len(cues)


def test_parse_corrections_picks_arrow_and_equals_only():
    glossary = (
        "# комментарий\n"
        "אח פישמן — брат Фишман\n"        # тире — это подсказка Whisper, не правка
        "Яхве => Иегова\n"
        "сторожевая вышка = Сторожевая башня\n"
        "\n"
    )
    assert auto.parse_corrections(glossary) == [
        ("Яхве", "Иегова"),
        ("сторожевая вышка", "Сторожевая башня"),
    ]


def test_apply_corrections_whole_word_case_insensitive():
    corrections = [("Яхве", "Иегова")]
    assert auto.apply_corrections("Слава Яхве и яхве", corrections) == "Слава Иегова и Иегова"
    # Частичное вхождение не трогаем
    assert auto.apply_corrections("Яхвею", corrections) == "Яхвею"


def test_run_auto_job_applies_glossary_corrections(tmp_path, monkeypatch):
    segments = [{"start": 0, "end": 1, "text": "shalom"}]
    monkeypatch.setattr(auto, "AudioSource", lambda url, wd, mu=None, **kw: None)
    monkeypatch.setattr(auto, "stream_segments", lambda source, lang, **kw: (iter(segments), "he"))
    monkeypatch.setattr(auto, "_make_translator", lambda src: lambda texts: ["Слава Яхве"])
    monkeypatch.setattr(auto, "read_glossary_text", lambda: "Яхве => Иегова")

    cues = auto.run_auto_job(
        "https://ok.example/v", "auto", tmp_path, status_cb=lambda s, m: None
    )
    assert cues[0]["translated"] == "Слава Иегова"


def test_run_auto_job_raises_when_no_speech(tmp_path, monkeypatch):
    monkeypatch.setattr(auto, "AudioSource", lambda url, wd, mu=None, **kw: None)
    monkeypatch.setattr(auto, "stream_segments", lambda source, lang, **kw: (iter([]), "en"))
    monkeypatch.setattr(auto, "_make_translator", lambda src: lambda texts: texts)

    with pytest.raises(RuntimeError, match="Речь в видео не найдена"):
        auto.run_auto_job(
            "https://ok.example/v", "auto", tmp_path, status_cb=lambda s, m: None
        )


def test_make_translator_en_falls_back_to_google_on_deepl_error(monkeypatch):
    """Английский: DeepL бросает (квота), ключа Gemini нет → перевод через Google."""
    import deepl
    import deep_translator

    # ключ DeepL есть, GEMINI нет — чтобы фолбэк пошёл сразу в Google (без сети)
    monkeypatch.setattr(auto, "read_env_value",
                        lambda name: "fake-key" if name == "DEEPL_API_KEY" else "")

    class RaisingDeepL:
        def __init__(self, key):
            pass

        def translate_text(self, texts, source_lang=None, target_lang=None):
            raise deepl.QuotaExceededException("Quota exceeded")

    class FakeGoogle:
        def __init__(self, source=None, target=None):
            pass

        def translate(self, text):
            return f"[G]{text}"

    monkeypatch.setattr(deepl, "Translator", RaisingDeepL)
    monkeypatch.setattr(deep_translator, "GoogleTranslator", FakeGoogle)

    translate = auto._make_translator("en")
    assert translate(["Hello", "World"]) == ["[G]Hello", "[G]World"]


def test_make_translator_he_uses_gemini_when_key_set(monkeypatch):
    """Иврит: при заданном ключе Gemini — перевод пачки через Gemini."""
    monkeypatch.setattr(auto, "read_env_value",
                        lambda name: "gkey" if name == "GEMINI_API_KEY" else "")
    import src.core.gemini_translate as gt
    monkeypatch.setattr(gt, "load_glossary_pairs", lambda: [])
    monkeypatch.setattr(gt, "translate_batch",
                        lambda texts, target, key, glossary_pairs=None, timeout=30: [f"[GEM]{t}" for t in texts])

    translate = auto._make_translator("he")
    assert translate(["שלום", "עולם"]) == ["[GEM]שלום", "[GEM]עולם"]


def test_make_translator_gives_gemini_whole_glossary(tmp_path, monkeypatch):
    """Gemini получает и строки «иврит — русский», а не только «=>». Без них он
    узнаёт библейский стих и цитирует Синодальный перевод: «יהוה» → «Господь»."""
    glossary = tmp_path / "glossary.txt"
    glossary.write_text("# комментарий\nיהוה — Иегова\nЯхве => Иегова\n", encoding="utf-8")
    monkeypatch.setattr(auto, "_glossary_path", lambda: glossary)
    import src.core.gemini_translate as gt
    monkeypatch.setattr(gt, "_glossary_file", lambda: glossary)
    monkeypatch.setattr(auto, "read_env_value",
                        lambda name: "gkey" if name == "GEMINI_API_KEY" else "")

    seen = []

    def fake_batch(texts, target, key, glossary_pairs=None, timeout=30):
        seen.append(glossary_pairs)
        return list(texts)

    monkeypatch.setattr(gt, "translate_batch", fake_batch)

    auto._make_translator("he")(["שמך יהוה"])
    assert seen == [[("יהוה", "Иегова"), ("Яхве", "Иегова")]]


@pytest.fixture
def gemini_he(monkeypatch):
    """Иврит с ключом Gemini; паузы между запросами к Google не ждём, а записываем."""
    monkeypatch.setattr(auto, "read_env_value",
                        lambda name: "gkey" if name == "GEMINI_API_KEY" else "")
    import src.core.gemini_translate as gt
    monkeypatch.setattr(gt, "load_glossary_pairs", lambda: [])
    sleeps = []
    monkeypatch.setattr(auto.time, "sleep", sleeps.append)
    return gt, sleeps


class _Google:
    def __init__(self, source=None, target=None):
        pass

    def translate(self, text):
        return f"[G]{text}"


def test_make_translator_splits_batch_when_gemini_miscounts(gemini_he, monkeypatch):
    """Gemini вернул 24 перевода на 25 строк (так падали задачи 28.11 и 06.12):
    пачку переводим половинами тем же Gemini, а не отдаём целиком Google."""
    gt, _ = gemini_he
    calls = []

    def fake_batch(texts, target, key, glossary_pairs=None, timeout=30):
        calls.append(list(texts))
        if len(texts) > 2:
            raise ValueError(f"Gemini: неожиданный ответ (ожидалось {len(texts)} переводов)")
        return [f"[GEM]{t}" for t in texts]

    monkeypatch.setattr(gt, "translate_batch", fake_batch)

    class NoGoogle(_Google):
        def translate(self, text):
            raise AssertionError("Google не нужен: половины переводит Gemini")

    import deep_translator
    monkeypatch.setattr(deep_translator, "GoogleTranslator", NoGoogle)

    assert auto._make_translator("he")(["a", "b", "c", "d"]) == \
        ["[GEM]a", "[GEM]b", "[GEM]c", "[GEM]d"]
    assert calls == [["a", "b", "c", "d"], ["a", "b"], ["c", "d"]]


def test_make_translator_line_gemini_cannot_count_goes_to_google(gemini_he, monkeypatch):
    """Одну строку Gemini упорно делит на две — её одну переводит Google,
    готовые переводы Gemini остальных строк не выбрасываем."""
    gt, _ = gemini_he

    def fake_batch(texts, target, key, glossary_pairs=None, timeout=30):
        if "bad" in texts:
            raise ValueError("Gemini: неожиданный ответ")
        return [f"[GEM]{t}" for t in texts]

    monkeypatch.setattr(gt, "translate_batch", fake_batch)
    import deep_translator
    monkeypatch.setattr(deep_translator, "GoogleTranslator", _Google)

    assert auto._make_translator("he")(["a", "bad"]) == ["[GEM]a", "[G]bad"]


def test_make_translator_gemini_down_goes_to_google_without_splitting(gemini_he, monkeypatch):
    """Сеть или суточная квота: делить пачку бесполезно — сразу Google.
    Google пускает не больше 5 запросов в секунду (иначе TooManyRequests и задача
    падала), поэтому между строками пауза."""
    gt, sleeps = gemini_he
    calls = []

    def down(texts, target, key, glossary_pairs=None, timeout=30):
        calls.append(len(texts))
        raise RuntimeError("gemini-flash-lite-latest: лимит запросов исчерпан")

    monkeypatch.setattr(gt, "translate_batch", down)
    import deep_translator
    monkeypatch.setattr(deep_translator, "GoogleTranslator", _Google)

    assert auto._make_translator("he")(["a", "b", "c"]) == ["[G]a", "[G]b", "[G]c"]
    assert calls == [3]
    assert len(sleeps) == 2 and all(s >= 0.2 for s in sleeps)

def test_download_refuses_private_media_url(tmp_path, fake_ytdlp, fake_ffmpeg):
    """SSRF: страница публичная, но экстрактор вернул поток на внутренний адрес —
    качать нельзя, download() не должен вызываться."""
    page = "https://public-site.example/video"
    fake_ytdlp.info_for[page] = {"formats": [{"url": "http://127.0.0.1:8080/secret.m3u8"}]}

    with pytest.raises(RuntimeError, match="локальные"):
        auto.download_audio(page, tmp_path)

    assert fake_ytdlp.downloads == []   # до скачивания дело не дошло


def test_media_urls_from_info_collects_all_sources():
    info = {
        "url": "https://a/1", "manifest_url": "https://a/m",
        "formats": [{"url": "https://a/f1"}, {"no_url": True}],
        "requested_formats": [{"url": "https://a/r1"}],
        "entries": [{"url": "https://a/e1"}],
    }
    assert auto._media_urls_from_info(info) == [
        "https://a/1", "https://a/m", "https://a/f1", "https://a/r1", "https://a/e1",
    ]
    assert auto._media_urls_from_info(None) == []


_GLOSSARY = """# Комментарий — с тире, но это не термин
Яхве => Иегова
אח פישמן — брат Фишман
שבועות (שבועות) — Шавуот

סוכות (חג הסוכות) — Суккот
יהוה — Иегова
"""


def test_whisper_prompt_keeps_only_source_terms():
    # Ни комментариев, ни русских переводов, ни правок «=>», ни скобок
    assert auto.whisper_prompt(_GLOSSARY) == "אח פישמן, שבועות, סוכות, חג הסוכות, יהוה"
    assert auto.whisper_prompt("") == ""


# ─── Быстрый старт: начало звука, окна, язык, кэш моделей ──────────────────

SR = auto._SR


def timeline(seconds, start=0):
    """Звук, каждый отсчёт которого хранит своё время: фальшивый Whisper по нему
    понимает, какой кусок видео ему дали. start — с какой секунды видео звук."""
    return np.arange(int(start * SR), int((start + seconds) * SR), dtype=np.float32) / SR


class ScriptedWhisper:
    """Whisper без GPU: «слышит» реплики сценария, попавшие в окно. Реплику,
    которая не уместилась в окно, отдаёт обрезанной по краю — как настоящий."""

    def __init__(self, script, lang="he", prob=1.0):
        self.script, self.lang, self.prob = script, lang, prob
        self.windows = []       # (начало, конец) каждого распознанного окна, с
        self.prompts = []
        self.detected_on = []   # длительность звука, по которому определяли язык

    def transcribe(self, audio, language=None, vad_filter=None, initial_prompt=None):
        start, end = float(audio[0]), float(audio[-1]) + 1 / SR
        self.windows.append((round(start), round(end)))
        assert len(self.windows) < 50, "окно распознавания не сдвигается"
        self.prompts.append(initial_prompt)
        segs = [types.SimpleNamespace(start=max(s, start) - start, end=min(e, end) - start, text=t)
                for s, e, t in self.script if s < end and e > start]
        return iter(segs), types.SimpleNamespace(language=language)

    def detect_language(self, audio, vad_filter=False):
        self.detected_on.append(round(len(audio) / SR))
        return self.lang, self.prob, []


class FakeSource:
    """AudioSource без сети: начало и весь звук — готовые массивы."""

    def __init__(self, head, full):
        self._head, self._full = head, full
        self.full_calls = 0

    def head(self):
        return self._head

    def full(self):
        self.full_calls += 1
        return self._full


# Реплика каждые 7 с: восьмая (56–61 с) пересекает край первого окна (60 с)
PHRASES = [(i * 7.0, i * 7.0 + 5, f"p{i}") for i in range(21)]


def test_windows_redo_phrase_cut_by_window_edge():
    model = ScriptedWhisper(PHRASES)
    out = list(auto.transcribe_windows(model, timeline(150), 0.0, "he", None, complete=True,
                                       quick_start=True))

    # Каждая реплика — ровно один раз, целиком и в абсолютном времени
    assert [(c["start"], c["end"], c["text"]) for c in out] == PHRASES
    # Второе окно начинается с обрезанной реплики, а не с края первого
    assert model.windows == [(0, 60), (56, 150)]


def test_windows_on_head_return_where_to_continue():
    gen = auto.transcribe_windows(ScriptedWhisper(PHRASES), timeline(60), 0.0, "he", None,
                                  complete=False)
    out = []
    while True:
        try:
            out.append(next(gen)["text"])
        except StopIteration as stop:
            resume = stop.value
            break
    assert out == [f"p{i}" for i in range(8)]   # p8 обрезана краем начала — её дадим потом
    assert resume == 56.0


def test_windows_move_on_when_phrase_spans_whole_window():
    # VAD выкинул долгую тишину, и «реплика» тянется от начала окна до края.
    # Отложить её нельзя: следующее окно начнётся там же — и так без конца.
    script = [(1.5, 598.0, "длинная"), (600.0, 610.0, "следующая")]
    out = list(auto.transcribe_windows(ScriptedWhisper(script), timeline(1300), 1.0, "he", None,
                                       complete=True))
    assert [c["text"] for c in out] == ["длинная", "следующая"]


def test_stream_segments_starts_from_head_before_file_is_downloaded(monkeypatch):
    from tools.dubbing.transcribe import MODELS

    detector = ScriptedWhisper([], lang="he")
    script = [(1.0, 4.0, "Первая фраза.\nВторая фраза."), *PHRASES[1:]]
    ivrit = ScriptedWhisper(script)
    loaded = []
    monkeypatch.setattr(auto, "load_model",
                        lambda name, device: loaded.append(name) or
                        (detector if name == auto._AUTO_MODEL else ivrit))
    monkeypatch.setattr(auto, "read_glossary_text", lambda: _GLOSSARY)
    source = FakeSource(head=timeline(60), full=timeline(150))

    segments, lang = auto.stream_segments(source, "auto", device="cpu")

    assert lang == "he"
    assert loaded == [auto._AUTO_MODEL, MODELS["he"]]
    assert detector.detected_on == [60]     # язык — по началу, не по всему файлу
    assert source.full_calls == 0           # файл целиком ещё не нужен
    out = list(segments)
    texts = [s and s["text"] for s in out]
    # Сначала начало видео, затем пауза (отдать накопленное), затем остаток файла
    assert texts == ["Первая фраза. Вторая фраза.", *[f"p{i}" for i in range(1, 8)], None,
                     *[f"p{i}" for i in range(8, 21)]]
    assert ivrit.windows == [(0, 60), (56, 150)]
    assert set(ivrit.prompts) == {auto.whisper_prompt(_GLOSSARY)}


def test_stream_segments_detects_on_full_audio_when_head_is_unsure(monkeypatch):
    # На тишине и музыке Whisper говорит «en» с вероятностью 0.51
    detector = ScriptedWhisper([], lang="en", prob=0.51)
    monkeypatch.setattr(auto, "load_model", lambda name, device: detector)
    monkeypatch.setattr(auto, "read_glossary_text", lambda: "")
    source = FakeSource(head=timeline(60), full=timeline(150))

    auto.stream_segments(source, "auto", device="cpu")

    assert detector.detected_on == [60, 150]


def test_stream_segments_without_head_transcribes_file_from_start(monkeypatch):
    model = ScriptedWhisper(PHRASES)
    monkeypatch.setattr(auto, "load_model", lambda name, device: model)
    monkeypatch.setattr(auto, "read_glossary_text", lambda: "")

    segments, _ = auto.stream_segments(FakeSource(head=None, full=timeline(150)), "he", device="cpu")

    assert [s["text"] for s in segments] == [t for _, _, t in PHRASES]   # без паузы None
    assert model.windows == [(0, 60), (56, 150)]


def test_stream_segments_recognizes_on_cpu_by_default(monkeypatch):
    """Под нагрузкой видеокарты компьютер пользователя обесточивался —
    по умолчанию распознаём на процессоре."""
    devices = []
    model = ScriptedWhisper(PHRASES)
    monkeypatch.setattr(auto, "load_model", lambda name, device: devices.append(device) or model)
    monkeypatch.setattr(auto, "read_glossary_text", lambda: "")
    monkeypatch.setattr(auto, "read_env_value", lambda name: "")

    auto.stream_segments(FakeSource(head=None, full=timeline(150)), "he")

    assert devices == ["cpu"]


@pytest.fixture
def site_langs(tmp_path, monkeypatch):
    path = tmp_path / "site_langs.json"
    monkeypatch.setattr(auto, "_site_langs_path", lambda: path)
    return path


_JW = "https://stream.jw.org/home?playerOpen=true"


def test_site_language_is_remembered_per_site(site_langs):
    assert auto.remembered_lang(_JW) is None
    auto.remember_lang(_JW, "he")
    assert auto.remembered_lang("https://stream.jw.org/другое-видео") == "he"
    assert auto.remembered_lang("https://www.youtube.com/watch?v=1") is None
    site_langs.write_text("{испорчен", encoding="utf-8")
    assert auto.remembered_lang(_JW) is None


class WaitingDetector(ScriptedWhisper):
    """Отвечает, только когда распознавание начала видео уже идёт параллельно."""

    def __init__(self, lang, other, script=()):
        super().__init__(list(script), lang=lang)
        self.other, self.saw_parallel = other, False

    def detect_language(self, audio, vad_filter=False):
        deadline = time.monotonic() + 2
        while not self.other.windows and time.monotonic() < deadline:
            time.sleep(0.01)
        self.saw_parallel = bool(self.other.windows)
        return super().detect_language(audio, vad_filter)


def _models_for(monkeypatch, detector, ivrit):
    from tools.dubbing.transcribe import MODELS

    monkeypatch.setattr(auto, "load_model",
                        lambda name, device: ivrit if name == MODELS["he"] else detector)
    monkeypatch.setattr(auto, "read_glossary_text", lambda: "")


def test_known_site_language_starts_recognition_without_waiting_for_check(site_langs, monkeypatch):
    """Язык сайта известен с прошлого раза — начало видео распознаётся сразу,
    а проверка языка (на процессоре ~7 с) идёт параллельно."""
    auto.remember_lang(_JW, "he")
    ivrit = ScriptedWhisper(PHRASES)
    detector = WaitingDetector("he", other=ivrit)
    _models_for(monkeypatch, detector, ivrit)

    segments, lang = auto.stream_segments(FakeSource(head=timeline(60), full=timeline(150)), "auto",
                                          device="cpu", url=_JW)

    assert lang == "he"
    assert detector.saw_parallel, "распознавание ждало проверки языка"
    texts = [s and s["text"] for s in segments]
    assert texts == [*[f"p{i}" for i in range(8)], None, *[f"p{i}" for i in range(8, 21)]]


def test_changed_site_language_discards_early_recognition(site_langs, monkeypatch):
    """Видео на сайте оказалось на другом языке: начатое моделью иврита выбрасываем."""
    auto.remember_lang(_JW, "he")
    ivrit = ScriptedWhisper([(1.0, 4.0, "не тот язык")])
    detector = WaitingDetector("en", other=ivrit, script=PHRASES)
    _models_for(monkeypatch, detector, ivrit)

    segments, lang = auto.stream_segments(FakeSource(head=timeline(60), full=timeline(150)), "auto",
                                          device="cpu", url=_JW)

    assert lang == "en"
    texts = [s["text"] for s in segments if s]
    assert texts == [f"p{i}" for i in range(21)]
    assert auto.remembered_lang(_JW) == "en"


def test_env_switch_returns_recognition_to_gpu(monkeypatch):
    monkeypatch.setattr(auto, "read_env_value",
                        lambda name: "CUDA" if name == "DUBBING_DEVICE" else "")
    assert auto.asr_device() == "cuda"


def test_run_auto_job_hands_out_head_cues_at_pause(tmp_path, monkeypatch):
    """Начало видео распознано, а остаток ещё качается — его реплики отдаём сразу,
    не дожидаясь полной пачки."""
    seg = lambda i: {"start": i, "end": i + 1, "text": f"line{i}"}  # noqa: E731
    stream = [seg(0), seg(1), None, *[seg(i) for i in range(2, 2 + auto._STREAM_BATCH)]]
    monkeypatch.setattr(auto, "AudioSource", lambda url, wd, mu=None, **kw: None)
    monkeypatch.setattr(auto, "stream_segments", lambda source, lang, **kw: (iter(stream), "en"))
    monkeypatch.setattr(auto, "_make_translator", lambda src: lambda texts: texts)
    monkeypatch.setattr(auto, "read_glossary_text", lambda: "")

    snapshots = []
    auto.run_auto_job("https://ok.example/v", "auto", tmp_path, status_cb=lambda s, m: None,
                      on_cues=lambda c: snapshots.append(len(c)))

    assert snapshots == [2, 2 + auto._STREAM_BATCH]


class _FakeModelClass:
    """WhisperModel: считает загрузки; без кэша на диске — FileNotFoundError."""

    created: list[dict] = []
    on_disk = True

    def __init__(self, name, device, compute_type, cpu_threads=0, local_files_only=False):
        if local_files_only and not _FakeModelClass.on_disk:
            raise FileNotFoundError(name)
        self.cpu_threads = cpu_threads
        _FakeModelClass.created.append({"name": name, "local_files_only": local_files_only})


@pytest.fixture
def fake_model_class(monkeypatch):
    _FakeModelClass.created = []
    _FakeModelClass.on_disk = True
    monkeypatch.setitem(sys.modules, "faster_whisper",
                        types.SimpleNamespace(WhisperModel=_FakeModelClass))
    monkeypatch.setattr(auto, "_models", {})
    monkeypatch.setattr(auto, "_unload_timer", None)
    return _FakeModelClass


def test_load_model_loads_once_and_skips_network_check(fake_model_class):
    first = auto.load_model("ivrit", "cpu")
    assert auto.load_model("ivrit", "cpu") is first
    assert fake_model_class.created == [{"name": "ivrit", "local_files_only": True}]


def test_load_model_limits_cpu_threads(fake_model_class):
    """Все 20 потоков i9 не нужны: 4 потока — уже 3.2× реального времени,
    а мощность процессора — вдвое меньше, чем на 8."""
    assert auto.load_model("ivrit", "cpu").cpu_threads == auto._CPU_THREADS == 4


def test_load_model_downloads_when_not_on_disk(fake_model_class):
    fake_model_class.on_disk = False
    auto.load_model("ivrit", "cpu")
    assert fake_model_class.created == [{"name": "ivrit", "local_files_only": False}]


def test_idle_models_leave_video_memory_but_stay_in_ram(fake_model_class):
    """Видеопамять освобождаем, а в ОЗУ (64 ГБ) модели держим: следующая
    задача не ждёт их загрузки с диска."""
    auto.load_model("ivrit", "cpu")
    auto.load_model("ivrit", "cuda")
    auto.release_models_later(ttl=0.05)
    deadline = time.monotonic() + 2
    while len(auto._models) > 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert list(auto._models) == [("ivrit", "cpu")]


def test_new_job_cancels_pending_unload(fake_model_class):
    auto.load_model("ivrit", "cuda")
    auto.release_models_later(ttl=0.1)
    auto.load_model("ivrit", "cuda")   # новая задача пришла до выгрузки
    time.sleep(0.3)
    assert list(auto._models) == [("ivrit", "cuda")]


def test_warm_up_loads_models_at_server_start(monkeypatch):
    """Модели грузятся при запуске сервера, а не по нажатию кнопки озвучки.
    Для процессора библиотеки видеокарты (torch) не нужны — их не трогаем."""
    import faster_whisper.vad

    from tools.dubbing import transcribe
    from tools.dubbing.transcribe import MODELS

    loaded = []
    monkeypatch.setattr(auto, "asr_device", lambda: "cpu")
    monkeypatch.setattr(auto, "load_model", lambda name, device: loaded.append((name, device)))
    monkeypatch.setattr(auto, "release_models_later", lambda: None)
    monkeypatch.setattr(faster_whisper.vad, "get_vad_model", lambda: None)
    monkeypatch.setattr(transcribe, "_enable_cuda_dlls",
                        lambda: pytest.fail("для процессора torch не нужен"))

    auto.warm_up()

    assert loaded == [(auto._AUTO_MODEL, "cpu"), (MODELS["he"], "cpu")]


def _pcm(seconds):
    return (np.full(int(seconds * SR), 16384, dtype=np.int16)).tobytes()


def test_fetch_head_reads_first_minute_straight_from_stream(monkeypatch):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout=_pcm(6), stderr=b"")

    monkeypatch.setattr(auto.subprocess, "run", run)
    info = {"url": "https://cdn.example/a.m3u8", "http_headers": {"Referer": "https://page"}}

    audio = auto.fetch_head(info)

    assert audio.dtype == np.float32 and len(audio) == 6 * SR
    assert audio[0] == pytest.approx(0.5)
    cmd = calls[0]
    assert cmd[cmd.index("-i") + 1] == "https://cdn.example/a.m3u8"
    assert cmd[cmd.index("-t") + 1] == str(auto._HEAD_SECONDS)
    assert cmd[cmd.index("-headers") + 1] == "Referer: https://page\r\n"
    assert "file" not in cmd[cmd.index("-protocol_whitelist") + 1].split(",")


@pytest.mark.parametrize("outcome", ["no_url", "error", "too_short", "timeout"])
def test_fetch_head_gives_up_quietly(monkeypatch, outcome):
    def run(cmd, **kwargs):
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(cmd, 30)
        if outcome == "error":
            return types.SimpleNamespace(returncode=1, stdout=b"", stderr=b"403 Forbidden")
        return types.SimpleNamespace(returncode=0, stdout=_pcm(1), stderr=b"")

    monkeypatch.setattr(auto.subprocess, "run", run)
    info = {} if outcome == "no_url" else {"url": "https://cdn.example/a.m3u8"}
    assert auto.fetch_head(info) is None


def test_audio_source_gives_head_while_file_is_downloading(tmp_path, monkeypatch):
    file_may_finish = threading.Event()

    def download(url, work_dir, media_urls, on_media):
        on_media({"url": "https://cdn.example/a.m3u8"})
        file_may_finish.wait(5)
        return tmp_path / "asr.wav"

    monkeypatch.setattr(auto, "download_audio", download)
    monkeypatch.setattr(auto, "fetch_head", lambda info, start=0.0: timeline(60))
    monkeypatch.setitem(sys.modules, "faster_whisper",
                        types.SimpleNamespace(decode_audio=lambda path, sampling_rate: timeline(150)))

    source = auto.AudioSource("https://page", tmp_path)
    assert len(source.head()) == 60 * SR      # начало — пока файл ещё качается
    file_may_finish.set()
    assert len(source.full()) == 150 * SR


def test_audio_source_reports_download_error(tmp_path, monkeypatch):
    def download(url, work_dir, media_urls, on_media):
        raise RuntimeError("Не удалось скачать звук видео: 404")

    monkeypatch.setattr(auto, "download_audio", download)

    source = auto.AudioSource("https://page", tmp_path)
    assert source.head() is None
    with pytest.raises(RuntimeError, match="404"):
        source.full()


def test_download_reports_media_before_downloading(tmp_path, fake_ytdlp, fake_ffmpeg, monkeypatch):
    import socket

    # SSRF-проверка разрешает имя: пусть cdn.example будет публичным адресом
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))])
    page = "https://ok.example/watch?v=1"
    fake_ytdlp.info_for[page] = {"url": "https://cdn.example/a.m3u8"}
    seen = []

    auto.download_audio(page, tmp_path,
                        on_media=lambda info: seen.append((info["url"], list(fake_ytdlp.downloads))))

    assert seen == [("https://cdn.example/a.m3u8", [])]   # до скачивания, а не после


def test_download_does_not_report_private_media(tmp_path, fake_ytdlp, fake_ffmpeg):
    page = "https://public-site.example/video"
    fake_ytdlp.info_for[page] = {"url": "http://127.0.0.1:8080/secret.m3u8"}
    seen = []

    with pytest.raises(RuntimeError):
        auto.download_audio(page, tmp_path, on_media=seen.append)

    assert seen == []   # адрес на внутреннюю сеть начала звука не получит


def test_download_hands_cdn_cookies_to_head(tmp_path, fake_ytdlp, fake_ffmpeg, monkeypatch):
    """stream.jw.org пускает к потоку по кукам, выданным вместе с master.m3u8:
    yt-dlp их хранит у себя, а ffmpeg без них получал 403 (26.11)."""
    import socket

    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))])
    page = "https://ok.example/watch?v=1"
    fake_ytdlp.info_for[page] = {"url": "https://cdn.example/Q720.m3u8"}
    fake_ytdlp.cookies = [types.SimpleNamespace(name="CloudFront-Policy", value="abc",
                                                path="/", domain="cdn.example")]
    seen = []

    auto.download_audio(page, tmp_path, on_media=seen.append)

    assert seen[0]["ffmpeg_cookies"] == "CloudFront-Policy=abc; path=/; domain=cdn.example;\r\n"


def test_fetch_head_sends_cookies_and_starts_at_viewer_position(monkeypatch):
    calls = []
    monkeypatch.setattr(auto.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or
                        types.SimpleNamespace(returncode=0, stdout=_pcm(6), stderr=b""))
    info = {"url": "https://cdn.example/Q720.m3u8", "ffmpeg_cookies": "a=1; path=/; domain=cdn.example;\r\n"}

    auto.fetch_head(info, start=754.25)

    cmd = calls[0]
    assert cmd[cmd.index("-cookies") + 1] == info["ffmpeg_cookies"]
    assert cmd[cmd.index("-ss") + 1] == "754.25"
    assert cmd.index("-ss") < cmd.index("-i")   # перемотка входа, а не выхода


def test_audio_source_takes_head_from_viewer_position(tmp_path, monkeypatch):
    starts = []
    monkeypatch.setattr(auto, "download_audio", lambda url, wd, mu, on_media: on_media({"url": "u"}))
    monkeypatch.setattr(auto, "fetch_head", lambda info, start=0.0: starts.append(start))

    auto.AudioSource("https://page", tmp_path, start=600.0).head()

    assert starts == [600.0]


_LONG = [(float(t), t + 5.0, f"p{t}") for t in range(0, 900, 7)]


def test_recognition_starts_where_viewer_watches(monkeypatch):
    """Зритель на 10-й минуте: распознаём с неё, а не с начала видео — процессор
    в 3 раза быстрее видео догонял бы 10 минут ещё 5 минут."""
    model = ScriptedWhisper(_LONG)
    monkeypatch.setattr(auto, "load_model", lambda name, device: model)
    monkeypatch.setattr(auto, "read_glossary_text", lambda: "")
    source = FakeSource(head=timeline(60, start=600), full=timeline(900))

    segments, _ = auto.stream_segments(source, "he", device="cpu", start=600.0)

    out = [s for s in segments if s]
    assert [s["text"] for s in out] == [t for s, _, t in _LONG if s >= 600]
    assert model.windows[0] == (600, 660)


def test_recognition_without_head_starts_at_viewer_position_with_short_window(monkeypatch):
    model = ScriptedWhisper(_LONG)
    monkeypatch.setattr(auto, "load_model", lambda name, device: model)
    monkeypatch.setattr(auto, "read_glossary_text", lambda: "")

    segments, _ = auto.stream_segments(FakeSource(head=None, full=timeline(900)), "he",
                                       device="cpu", start=600.0)
    next(segments)

    assert model.windows == [(600, 660)]   # первое окно — минута: первая фраза быстро


def test_run_auto_job_starts_at_position_and_stops_when_cancelled(tmp_path, monkeypatch):
    seen = {}
    cancel = threading.Event()
    stream = [{"start": 600 + i, "end": 601 + i, "text": f"l{i}"} for i in range(100)]
    monkeypatch.setattr(auto, "AudioSource",
                        lambda url, wd, mu=None, start=0.0: seen.setdefault("source", start))
    monkeypatch.setattr(auto, "stream_segments",
                        lambda source, lang, url="", start=0.0: seen.setdefault("segments", start)
                        and (iter(stream), "he"))
    monkeypatch.setattr(auto, "_make_translator", lambda src: lambda texts: texts)
    monkeypatch.setattr(auto, "read_glossary_text", lambda: "")
    handed = []

    def on_cues(cues):
        handed.append(len(cues))
        cancel.set()   # пользователь нажал озвучку снова — эта задача больше не нужна

    with pytest.raises(auto.JobCancelled):
        auto.run_auto_job("https://ok.example/v", "auto", tmp_path, status_cb=lambda s, m: None,
                          on_cues=on_cues, position=600.0, cancel=cancel)

    assert seen == {"source": 600.0, "segments": 600.0}
    assert handed == [auto._STREAM_BATCH_FIRST]   # дальше не распознавала


def test_download_prefers_lightest_variant(tmp_path, fake_ytdlp, fake_ffmpeg):
    """Нужен только звук: вариант 720p со stream.jw.org — 196 МБ на 20 минут видео."""
    auto.download_audio("https://unsupported-site.example/x", tmp_path,
                        media_urls=["https://cdn.example/master.m3u8"])
    assert {c["opts"]["format"] for c in fake_ytdlp.calls} == {"bestaudio/worst"}


def test_download_hands_ytdlp_network_to_head(tmp_path, fake_ytdlp, fake_ffmpeg, monkeypatch):
    import socket

    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))])
    page = "https://ok.example/watch?v=1"
    fake_ytdlp.info_for[page] = {"url": "https://cdn.example/Q240.m3u8"}
    fake_ytdlp.responses = {"https://cdn.example/seg0.ts": b"TS"}
    seen = []

    auto.download_audio(page, tmp_path, on_media=seen.append)

    assert seen[0]["fetch"]("https://cdn.example/seg0.ts") == b"TS"
    with pytest.raises(ValueError):   # адреса сегментов задаёт сайт: не-http не качаем
        seen[0]["fetch"]("file:///C:/Windows/win.ini")


_PLAYLIST = ("#EXTM3U\n#EXT-X-TARGETDURATION:6\n"
             + "".join(f"#EXTINF:6.0,\nseg{i}.ts\n" for i in range(30)) + "#EXT-X-ENDLIST\n")


def test_hls_segments_cover_viewer_minute():
    segments, init = auto._hls_segments(_PLAYLIST, "https://cdn.example/v/Q240.m3u8", 100.0, 60)
    assert init is None
    assert segments[0] == (96.0, "https://cdn.example/v/seg16.ts")   # в нём 100-я секунда
    assert segments[-1][0] == 156.0                                  # 156–162 с закрывает минуту


def test_hls_segments_with_init_and_refusing_encryption():
    fmp4 = '#EXTM3U\n#EXT-X-MAP:URI="init.mp4"\n#EXTINF:6.0,\nseg0.m4s\n'
    segments, init = auto._hls_segments(fmp4, "https://cdn.example/v/a.m3u8", 0.0, 60)
    assert init == "https://cdn.example/v/init.mp4" and len(segments) == 1
    with pytest.raises(ValueError):
        auto._hls_segments('#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="k"\n#EXTINF:6.0,\ns.ts\n',
                           "https://cdn.example/a.m3u8", 0.0, 60)


def test_hls_head_comes_through_ytdlp_network(monkeypatch):
    """stream.jw.org отвечает ffmpeg 403 (и с куками), а yt-dlp тот же поток качает:
    сегменты берём сетью yt-dlp, ffmpeg лишь раскодирует их из памяти."""
    fetched = []

    def fetch(url):
        fetched.append(url)
        return _PLAYLIST.encode() if url.endswith(".m3u8") else url.rsplit("/", 1)[1].encode()

    runs = []
    monkeypatch.setattr(auto.subprocess, "run", lambda cmd, **kw: runs.append((cmd, kw.get("input"))) or
                        types.SimpleNamespace(returncode=0, stdout=_pcm(60), stderr=b""))
    info = {"url": "https://cdn.example/v/Q240.m3u8", "protocol": "m3u8_native", "fetch": fetch}

    audio = auto.fetch_hls_head(info, start=100.0)

    assert len(audio) == 60 * SR
    assert fetched[1:] == [f"https://cdn.example/v/seg{i}.ts" for i in range(16, 27)]
    cmd, data = runs[0]
    assert data == b"".join(f"seg{i}.ts".encode() for i in range(16, 27))
    assert cmd[cmd.index("-i") + 1] == "pipe:0"
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "pipe"   # сам ffmpeg в сеть не ходит
    assert cmd[cmd.index("-ss") + 1] == "4.00"   # 100-я секунда — 4-я секунда сегмента с 96 с


def test_hls_head_gives_up_quietly():
    assert auto.fetch_hls_head({"url": "https://cdn.example/a.mp4", "protocol": "https",
                                "fetch": lambda u: b""}) is None

    def forbidden(url):
        raise OSError("HTTP Error 403: Forbidden")

    assert auto.fetch_hls_head({"url": "https://cdn.example/a.m3u8", "protocol": "m3u8_native",
                                "fetch": forbidden}) is None


def test_audio_source_tries_ytdlp_network_before_ffmpeg(tmp_path, monkeypatch):
    order = []
    monkeypatch.setattr(auto, "download_audio", lambda url, wd, mu, on_media:
                        on_media({"url": "u", "protocol": "m3u8_native"}))
    monkeypatch.setattr(auto, "fetch_hls_head", lambda info, start=0.0: order.append("yt-dlp"))
    monkeypatch.setattr(auto, "fetch_head", lambda info, start=0.0: order.append("ffmpeg") or timeline(60))

    assert len(auto.AudioSource("https://page", tmp_path).head()) == 60 * SR
    assert order == ["yt-dlp", "ffmpeg"]
