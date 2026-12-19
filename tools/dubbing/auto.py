"""
Автоматический режим для браузерного расширения: URL видео → русские реплики.

Без ручных контрольных точек: скачивание (yt-dlp) → распознавание (faster-whisper)
→ перевод (Gemini с глоссарием; для en сначала DeepL; запасной — Google). Компромисс по качеству —
для максимального качества есть ручной CLI-конвейер.
"""
import concurrent.futures
import json
import queue
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Generator, Iterator
from urllib.parse import urljoin, urlsplit

from loguru import logger

from tools.dubbing.envfile import read_env_value

StatusCb = Callable[[str, str], None]  # (status, message)


# ─── Глоссарий: «обучение» авто-перевода ────────────────────────────────
#
# Общий файл dubbing_work/glossary.txt (тот же, что у ручного конвейера).
# Две роли строк:
#   • «оригинал — русский» (тире)     → имена/термины для Whisper (лучше распознаёт)
#   • «неправильно => правильно» (=>) → замена в готовом русском переводе
# Так пользователь чинит систематические ошибки, не трогая код.


def _glossary_path() -> Path:
    # <repo>/dubbing_work/glossary.txt — тот же общий глоссарий, что у CLI
    return Path(__file__).resolve().parents[2] / "dubbing_work" / "glossary.txt"


def read_glossary_text() -> str:
    path = _glossary_path()
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def parse_corrections(glossary_text: str) -> list[tuple[str, str]]:
    """Строки вида «A => B» (или «A = B») → пары замен в русском переводе."""
    corrections: list[tuple[str, str]] = []
    for line in glossary_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        sep = "=>" if "=>" in line else ("=" if "=" in line else None)
        if not sep:
            continue
        left, right = (p.strip() for p in line.split(sep, 1))
        if left and right:
            corrections.append((left, right))
    return corrections


def apply_corrections(text: str, corrections: list[tuple[str, str]]) -> str:
    """Заменяет термины из глоссария по границам слова, без учёта регистра."""
    for wrong, right in corrections:
        text = re.sub(rf"\b{re.escape(wrong)}\b", right, text, flags=re.IGNORECASE)
    return text


def whisper_prompt(glossary_text: str) -> str:
    """Подсказка Whisper: оригиналы терминов из строк «оригинал — перевод».

    Whisper принимает initial_prompt за уже распознанный текст и подражает ему.
    Файл глоссария целиком (комментарии, русские переводы, список построчно)
    учил модель склеивать 5–7 предложений в один многострочный сегмент на 17 с.
    Поэтому отдаём только термины на языке видео, через запятую.
    """
    terms: list[str] = []
    for line in glossary_text.splitlines():
        line = line.strip()
        if line.startswith("#") or "=" in line or "—" not in line:
            continue
        original = line.split("—", 1)[0]
        # «סוכות (חג הסוכות)» — две формы одного термина: берём обе, без скобок
        for term in original.replace("(", ",").replace(")", ",").split(","):
            term = term.strip()
            if term and term not in terms:
                terms.append(term)
    return ", ".join(terms)


def _media_urls_from_info(info) -> list[str]:
    """Все адреса, по которым yt-dlp реально пойдёт качать после экстракции."""
    urls: list[str] = []
    if not isinstance(info, dict):
        return urls
    for key in ("url", "manifest_url"):
        if isinstance(info.get(key), str):
            urls.append(info[key])
    for fmt in (info.get("formats") or []) + (info.get("requested_formats") or []):
        if isinstance(fmt, dict) and isinstance(fmt.get("url"), str):
            urls.append(fmt["url"])
    for entry in info.get("entries") or []:
        urls.extend(_media_urls_from_info(entry))
    return urls


class _YtdlpLog:
    """Шаги yt-dlp — в журнал сервера с отметками времени, без строк прогресса.
    Первая попытка на странице stream.jw.org в свежем сервере идёт ~30 с, в
    отдельном процессе — 2 с: по отметкам видно, на каком шаге уходит время."""

    def debug(self, msg: str) -> None:
        if not msg.startswith("[download]"):
            logger.debug(f"yt-dlp: {msg}")

    info = warning = error = debug


class LiveStreamError(RuntimeError):
    """Это прямая трансляция: у неё нет конца файла, а yt-dlp отдаёт её ffmpeg, которому
    stream.jw.org отвечает 403. Расширение по этому сообщению включает живые субтитры."""

    def __init__(self) -> None:
        super().__init__("Это прямая трансляция: озвучка работает с записями, "
                         "включаю живые субтитры")


def download_audio(
    url: str,
    work_dir: Path,
    media_urls: list[str] | None = None,
    on_media: Callable[[dict], None] | None = None,
) -> Path:
    """Скачивает звук видео и приводит к 16 кГц моно WAV.

    Сначала пробует URL страницы (родные экстракторы yt-dlp дают лучший
    результат). Если сайт не поддерживается — прямые адреса потоков,
    которые плеер страницы уже запрашивал (HLS/DASH манифесты от расширения).
    on_media(info) — поток найден и проверен, скачивание ещё не началось:
    AudioSource берёт по нему начало звука, не дожидаясь файла целиком.
    """
    import yt_dlp

    from tools.dubbing.server import validate_public_url

    raw = work_dir / "source_audio"
    opts = {
        # Нужен только звук. Нет отдельной звуковой дорожки (HLS stream.jw.org) —
        # самый лёгкий вариант: 720p там весит 196 МБ на 20 минут, качается 1.5 мин
        "format": "bestaudio/worst",
        "outtmpl": str(raw) + ".%(ext)s",
        "quiet": True,
        "noplaylist": True,
        "logger": _YtdlpLog(),
    }

    last_error: Exception | None = None
    for candidate in [url, *(media_urls or [])]:
        # Убираем остатки прошлой неудачной попытки, чтобы glob не нашёл их
        for leftover in work_dir.glob("source_audio.*"):
            leftover.unlink()
        attempt_started = time.monotonic()
        try:
            candidate_opts = dict(opts)
            if candidate != url:
                # CDN нередко проверяет Referer; представляемся страницей плеера
                candidate_opts["http_headers"] = {"Referer": url}
                logger.info(f"Сайт не поддерживается — пробую прямой поток: {candidate[:120]}")
            with yt_dlp.YoutubeDL(candidate_opts) as ydl:
                # SSRF: сама страница уже проверена, но экстрактор мог вернуть
                # поток на внутренний адрес (редирект, подмена DNS). Смотрим,
                # куда реально пойдёт загрузка, ДО того как качать.
                info = ydl.extract_info(candidate, download=False)
                if info.get("is_live"):
                    raise LiveStreamError()
                for media in _media_urls_from_info(info):
                    validate_public_url(media)
                if on_media:
                    def fetch(media_url: str, ydl=ydl) -> bytes:
                        validate_public_url(media_url)   # адреса сегментов задаёт сайт
                        return ydl.urlopen(media_url).read()

                    # Куки из банка yt-dlp — для CDN, что пускают по ним. fetch — сеть
                    # самого yt-dlp: stream.jw.org отдаёт поток ей, а ffmpeg — 403
                    cookies = ydl.cookiejar.get_cookies_for_url(info["url"]) if info.get("url") else []
                    on_media({**info, "fetch": fetch, "ffmpeg_cookies": "".join(
                        f"{c.name}={c.value}; path={c.path}; domain={c.domain};\r\n" for c in cookies)})
                ydl.download([candidate])
            last_error = None
            break
        except LiveStreamError:
            logger.info(f"Прямая трансляция — скачивать нечего: {candidate[:120]}")
            raise
        except Exception as e:
            logger.warning(f"Не удалось скачать {candidate[:120]} "
                           f"(за {time.monotonic() - attempt_started:.1f} с): {e}")
            last_error = e
    if last_error is not None:
        # DownloadError yt-dlp многословен — обрезаем, но сохраняем суть для оверлея
        raise RuntimeError(f"Не удалось скачать звук видео: {str(last_error)[:300]}") from last_error

    downloaded = next(work_dir.glob("source_audio.*"))
    asr = work_dir / "asr.wav"
    result = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(downloaded),
         "-vn", "-ac", "1", "-ar", "16000", "-acodec", "pcm_s16le", str(asr)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg: {result.stderr[-400:]}")
    return asr


# ─── Начало звука — сразу, файл целиком — по мере скачивания ───────────────

_SR = 16000           # Whisper работает с 16 кГц
_HEAD_SECONDS = 60    # первое окно распознавания: первые реплики — через секунды
_HEAD_TIMEOUT = 30    # с; дольше ffmpeg не ждём — тогда распознаём файл целиком


def _pcm_from_ffmpeg(cmd: list[str], data: bytes | None = None):
    """ffmpeg пишет s16le 16 кГц в stdout → float32; None — не вышло или меньше 5 с звука."""
    import numpy as np

    try:
        result = subprocess.run(cmd, input=data, capture_output=True, timeout=_HEAD_TIMEOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        logger.info(f"Начало звука из потока не взять ({e}) — жду файл целиком")
        return None
    if result.returncode != 0 or len(result.stdout) < _SR * 2 * 5:  # меньше 5 с звука
        reason = result.stderr.decode("utf-8", "replace")[-200:] or "пусто"
        logger.info(f"Начало звука из потока не взять ({reason}) — жду файл целиком")
        return None
    return np.frombuffer(result.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def _hls_segments(playlist: str, base: str, start: float, seconds: float):
    """Сегменты HLS-плейлиста, покрывающие [start, start + seconds]: ([(секунда начала,
    адрес)], адрес init-сегмента или None). Шифрование и диапазоны байт — ValueError."""
    if re.search(r"#EXT-X-KEY:METHOD=(?!NONE)", playlist) or "#EXT-X-BYTERANGE" in playlist:
        raise ValueError("поток зашифрован или нарезан диапазонами байт")
    init = re.search(r'#EXT-X-MAP:URI="([^"]+)"', playlist)
    segments, t, duration = [], 0.0, None
    for line in playlist.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF:"):
            duration = float(line[len("#EXTINF:"):].split(",")[0])
        elif line and not line.startswith("#") and duration is not None:
            if t + duration > start:
                segments.append((t, urljoin(base, line)))
            t, duration = t + duration, None
            if t >= start + seconds:
                break
    return segments, (urljoin(base, init.group(1)) if init else None)


def fetch_hls_head(info: dict, seconds: int = _HEAD_SECONDS, start: float = 0.0):
    """HLS: seconds звука с секунды start — сетью самого yt-dlp, теми же запросами,
    которыми он качает файл. stream.jw.org на запросы ffmpeg к тем же адресам
    отвечает 403 (и с куками yt-dlp), а yt-dlp пускает. ffmpeg лишь раскодирует
    сегменты из памяти. None — не HLS или не вышло."""
    fetch = info.get("fetch")
    if fetch is None or not str(info.get("protocol", "")).startswith("m3u8"):
        return None
    try:
        playlist = fetch(info["url"]).decode("utf-8", "replace")
        segments, init = _hls_segments(playlist, info["url"], start, seconds)
        if not segments:
            return None
        data = b"".join(fetch(u) for u in [*([init] if init else []), *(u for _, u in segments)])
    except Exception as e:  # 403, сеть, шифрование — ffmpeg попробует сам, потом ждём файл
        logger.info(f"Начало звука сетью yt-dlp не взять ({e})")
        return None
    return _pcm_from_ffmpeg(
        ["ffmpeg", "-v", "error",
         "-protocol_whitelist", "pipe",   # только присланные байты: сам ffmpeg в сеть не ходит
         "-i", "pipe:0", "-ss", f"{start - segments[0][0]:.2f}", "-t", str(seconds),
         "-vn", "-ac", "1", "-ar", str(_SR), "-f", "s16le", "pipe:1"], data)


def fetch_head(info: dict, seconds: int = _HEAD_SECONDS, start: float = 0.0):
    """seconds звука прямо из потока с секунды start, не дожидаясь скачивания файла.

    Адрес, заголовки и куки — у формата, который выбрал yt-dlp (SSRF-проверку
    адрес уже прошёл). None — взять не вышло (защита, медленный CDN): тогда
    распознаём файл, когда докачается, как раньше.
    """
    media = info.get("url")
    if not media:
        return None
    cmd = ["ffmpeg", "-v", "error", "-nostdin",
           # ссылки внутри HLS-плейлиста — только сетевые, никаких file: и прочего
           "-protocol_whitelist", "http,https,tls,tcp,crypto,data"]
    headers = info.get("http_headers") or {}
    if headers:
        cmd += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
    if info.get("ffmpeg_cookies"):
        cmd += ["-cookies", info["ffmpeg_cookies"]]
    if start:
        cmd += ["-ss", f"{start:.2f}"]   # до -i: перемотка самого потока, лишнего не качаем
    cmd += ["-i", media, "-t", str(seconds), "-vn", "-ac", "1", "-ar", str(_SR),
            "-f", "s16le", "pipe:1"]
    return _pcm_from_ffmpeg(cmd)


class AudioSource:
    """Звук видео: начало — через пару секунд, файл целиком — когда докачается.

    yt-dlp качает звук целиком (35-минутное видео — ~9 с, двухчасовое — в разы
    дольше), и раньше распознавание ждало конца скачивания. Теперь параллельно
    ffmpeg берёт из того же потока минуту с места зрителя (start) — с неё и начинаем.
    """

    def __init__(self, url: str, work_dir: Path, media_urls: list[str] | None = None,
                 start: float = 0.0):
        self._started = time.monotonic()
        self._start = start
        self._head = None
        self._head_started = False
        self._head_done = threading.Event()
        self._file: concurrent.futures.Future = concurrent.futures.Future()
        self._audio = None
        threading.Thread(target=self._download, args=(url, work_dir, media_urls),
                         daemon=True).start()

    def _download(self, url: str, work_dir: Path, media_urls: list[str] | None) -> None:
        try:
            self._file.set_result(
                download_audio(url, work_dir, media_urls, on_media=self._start_head))
        except Exception as e:
            self._file.set_exception(e)

    def _start_head(self, info: dict) -> None:
        if self._head_started:  # запасной адрес потока: начало уже берём по первому
            return
        self._head_started = True

        def run() -> None:
            try:
                self._head = fetch_hls_head(info, start=self._start)
                if self._head is None:
                    self._head = fetch_head(info, start=self._start)
                if self._head is not None:
                    logger.info(f"Начало звука ({len(self._head) / _SR:.0f} с) — через "
                                f"{time.monotonic() - self._started:.1f} с, файл ещё качается")
            finally:
                self._head_done.set()

        threading.Thread(target=run, daemon=True).start()

    def head(self):
        """Начало звука (16 кГц) или None — тогда распознаём сразу файл целиком."""
        while not self._head_done.wait(0.1):
            if self._file.done():  # файл докачан раньше начала — или скачать не вышло
                break
        return self._head

    def full(self):
        """Весь звук (16 кГц): ждёт конца скачивания, его ошибку пробрасывает."""
        if self._audio is None:
            from faster_whisper import decode_audio

            self._audio = decode_audio(str(self._file.result()), sampling_rate=_SR)
        return self._audio


# Реплик в одной пачке перевода. Бесплатный Gemini считает СУТОЧНУЮ квоту по числу
# запросов (у некоторых моделей всего десятки в сутки), поэтому пачка крупная:
# длинное видео укладывается в единицы запросов вместо сотен.
_STREAM_BATCH = 25

_GOOGLE_GAP = 0.25   # с между запросами к Google: он пускает не больше 5 в секунду

# Первая пачка — крошечная: субтитры и озвучка должны появиться через секунды после
# старта, а не после накопления целой пачки. Дальше пачки крупные (экономия квоты
# переводчика). Замер: с пачкой 25 первые субтитры ждали 8 минут, с 3 — секунды.
_STREAM_BATCH_FIRST = 3


# ─── Модели Whisper: держим между задачами ──────────────────────────────────

# Авто-режим (расширение) ценит скорость: turbo распознаёт заметно быстрее
# large-v3 при близком качестве (замер на 33-мин видео: ~2 мин против ~3).
# Ручной CLI-конвейер по-прежнему берёт большие модели из MODELS.
_AUTO_MODEL = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
_MODEL_IDLE_TTL = 15 * 60  # с без задач — и модели уходят из видеопамяти (~2 ГБ каждая)

# Распознаём на процессоре. Под полной нагрузкой видеокарты (RTX 3080, ~100×
# реального времени) компьютер пользователя трижды подряд мгновенно
# обесточивался — защита блока питания (2026-11-26). Процессор в 4 потока
# распознаёт иврит в 3.2 раза быстрее реального времени, в 8 — в 3.9 (замер):
# озвучке хватает с запасом, видеокарта стоит. DUBBING_DEVICE=cuda в .env
# возвращает видеокарту.
_CPU_THREADS = 4


def asr_device() -> str:
    return "cuda" if read_env_value("DUBBING_DEVICE").lower() == "cuda" else "cpu"


_models: dict[tuple[str, str], object] = {}
_models_lock = threading.Lock()
_unload_timer: threading.Timer | None = None


def load_model(name: str, device: str = "cuda"):
    """WhisperModel из кэша процесса.

    Раньше каждая задача грузила модели заново: 6 с turbo и 2 с ivrit.ai на
    прогретом диске, до 18 с после перезагрузки — и всё это до первой реплики.
    """
    global _unload_timer
    from faster_whisper import WhisperModel

    with _models_lock:
        if _unload_timer is not None:
            _unload_timer.cancel()
            _unload_timer = None
        model = _models.get((name, device))
        if model is None:
            compute_type = "float16" if device == "cuda" else "int8"
            try:
                # Модель уже на диске: не спрашиваем Hugging Face о новой версии
                # (сетевой запрос — до 4 с)
                model = WhisperModel(name, device=device, compute_type=compute_type,
                                     cpu_threads=_CPU_THREADS, local_files_only=True)
            except FileNotFoundError:  # первый запуск — скачиваем
                model = WhisperModel(name, device=device, compute_type=compute_type,
                                     cpu_threads=_CPU_THREADS)
            _models[(name, device)] = model
        return model


def release_models_later(ttl: float = _MODEL_IDLE_TTL) -> None:
    """Задача кончилась: если за ttl секунд новой не будет — освобождаем видеопамять.
    Вызывает сервер после каждой задачи. Модели на процессоре (~1.6 ГБ ОЗУ)
    остаются: следующая озвучка не ждёт их загрузки с диска (8–40 с)."""
    global _unload_timer

    def unload() -> None:
        with _models_lock:
            gpu = [key for key in _models if key[1] == "cuda"]
            for key in gpu:
                del _models[key]
        if gpu:
            logger.info("Модели Whisper выгружены из видеопамяти: озвучку давно не запускали")

    with _models_lock:
        if _unload_timer is not None:
            _unload_timer.cancel()
        _unload_timer = threading.Timer(ttl, unload)
        _unload_timer.daemon = True
        _unload_timer.start()


def warm_up() -> None:
    """Библиотеки и модели распознавания — при старте сервера, чтобы первая
    озвучка их не ждала (замер: библиотеки 2–12 с, модели 8 с на прогретом
    диске и до 40 с после перезагрузки)."""
    from tools.dubbing import transcribe

    started = time.monotonic()
    try:
        device = asr_device()
        if device == "cuda":
            transcribe._enable_cuda_dlls()   # torch — только ради DLL видеокарты
        import faster_whisper.vad
        import yt_dlp  # noqa: F401

        faster_whisper.vad.get_vad_model()
        for name in (_AUTO_MODEL, transcribe.MODELS["he"]):
            load_model(name, device)
    except Exception as e:  # не вышло — задача загрузит всё сама, как раньше
        logger.warning(f"Предзагрузка распознавания не удалась: {e}")
        return
    release_models_later()   # видеопамять (если она) — не дольше 15 мин без задач
    logger.info(f"Распознавание готово заранее за {time.monotonic() - started:.1f} с")


# ─── Распознавание окнами ───────────────────────────────────────────────────

_WINDOW_SECONDS = 600  # окна после первого (_HEAD_SECONDS) — крупнее: меньше швов
_EDGE_SECONDS = 5      # реплику у края окна могло обрезать — её распознаёт следующее


def transcribe_windows(
    model, audio, start: float, language: str, prompt: str | None, complete: bool,
    offset: float = 0.0, quick_start: bool = False,
) -> Generator[dict, None, float]:
    """Распознаёт audio (16 кГц; audio[0] — секунда offset видео) окнами с секунды start.

    Весь файл faster-whisper сначала целиком прогоняет через VAD и признаки:
    у 35-минутного видео это 6 с до первой реплики, у двухчасового — ~20 с.
    quick_start — первое окно в минуту: первая реплика через ~1 с (на
    процессоре ~10 с). Продолжение идёт крупными окнами — меньше швов.
    complete=False — audio лишь начало видео: генератор возвращает секунду,
    с которой продолжать по полному файлу.
    """
    total = offset + len(audio) / _SR
    pos, window = start, (_HEAD_SECONDS if quick_start else _WINDOW_SECONDS)
    while pos < total:
        end = min(pos + window, total)
        last = complete and end >= total
        chunk = audio[int((pos - offset) * _SR):int((end - offset) * _SR)]
        segments, _ = model.transcribe(chunk, language=language, vad_filter=True,
                                       initial_prompt=prompt)
        kept_end, cut = pos, None
        for s in segments:
            # Реплика упирается в край окна — могла обрезаться: распознаем её
            # заново, началом следующего окна. Кроме реплики от самого начала
            # окна — иначе окно не сдвинется.
            if not last and pos + s.end > end - _EDGE_SECONDS and s.start >= _EDGE_SECONDS:
                cut = pos + s.start
                break
            text = " ".join(s.text.split())  # перенос строки внутри реплики ломает субтитры
            if text:
                yield {"start": round(pos + s.start, 3), "end": round(pos + s.end, 3), "text": text}
            kept_end = pos + s.end
        resume = max(kept_end, end - _EDGE_SECONDS if cut is None else cut)
        if end >= total:
            return total if complete else resume
        pos, window = resume, _WINDOW_SECONDS
    return pos


# Ниже этой уверенности язык по началу видео не принимаем: на тишине, шуме и
# музыке Whisper отвечает «en» с вероятностью 0.51, на речи — 1.00 (замер)
_LANG_CONFIDENCE = 0.8


def _site_langs_path() -> Path:
    return Path(tempfile.gettempdir()) / "lingvoos_dubbing" / "site_langs.json"


def remembered_lang(url: str) -> str | None:
    """Язык, определённый на этом сайте в прошлый раз (stream.jw.org → he)."""
    site = urlsplit(url).hostname
    if not site:
        return None
    try:
        return json.loads(_site_langs_path().read_text(encoding="utf-8")).get(site)
    except (OSError, ValueError):
        return None


def remember_lang(url: str, lang: str) -> None:
    site = urlsplit(url).hostname
    if not site:
        return
    path = _site_langs_path()
    try:
        langs = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        langs = {}
    langs[site] = lang
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(langs), encoding="utf-8")
    except OSError as e:  # не запомнили — в следующий раз просто определим заново
        logger.warning(f"Не удалось запомнить язык сайта: {e}")


class _Ahead:
    """Генератор в фоновом потоке, выход копится в очереди.

    Пока основной поток проверяет язык, начало видео уже распознаётся моделью
    языка, известного с прошлого раза. Читать его — как обычный генератор,
    `yield from` получает и его результат. stop() — язык не подтвердился:
    поток бросает работу после текущего куска."""

    def __init__(self, gen: Generator) -> None:
        self._queue: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        threading.Thread(target=self._run, args=(gen,), daemon=True).start()

    def _run(self, gen: Generator) -> None:
        try:
            while not self._stop.is_set():
                self._queue.put(("item", next(gen)))
        except StopIteration as done:
            self._queue.put(("done", done.value))
        except Exception as e:
            self._queue.put(("error", e))
        finally:
            gen.close()

    def stop(self) -> None:
        self._stop.set()

    def __iter__(self):
        while True:
            kind, value = self._queue.get()
            if kind == "error":
                raise value
            if kind == "done":
                return value
            yield value


def _detect_language(model, head, source: AudioSource) -> str:
    """Язык по началу звука — за 0.1 с. Раньше ради него весь файл отдельно
    распознавался turbo-моделью (6–7 с). В начале нет речи (заставка, музыка) —
    определяем по всему звуку."""
    if head is not None:
        lang, prob, _ = model.detect_language(head, vad_filter=True)
        if prob >= _LANG_CONFIDENCE:
            return lang
    lang, _, _ = model.detect_language(source.full(), vad_filter=True)
    return lang


def stream_segments(
    source: AudioSource, lang: str, device: str | None = None, url: str = "",
    start: float = 0.0,
) -> tuple[Iterator[dict | None], str]:
    """Лениво отдаёт сегменты Whisper по мере распознавания, с секунды start —
    там, где зритель смотрит. Что раньше неё — не распознаём: расширение
    дописывает реплики только в конец списка, по порядку.

    Возвращает (генератор реплик {start, end, text}, язык). Язык известен
    сразу — по началу звука, поэтому переводчик выбирается до начала потока.
    None в потоке — пауза: начало видео распознано, остальное докачивается;
    накопленные реплики пора отдать, не дожидаясь полной пачки.
    """
    from tools.dubbing.transcribe import MODELS, _enable_cuda_dlls

    device = device or asr_device()
    logger.info(f"Распознаю на {'видеокарте' if device == 'cuda' else 'процессоре'}")
    if device == "cuda":
        _enable_cuda_dlls()

    def auto_model(language: str) -> str:
        return MODELS["he"] if language == "he" else _AUTO_MODEL

    # Имена и термины из глоссария подсказываем Whisper — он точнее пишет их
    prompt = whisper_prompt(read_glossary_text()) or None

    # Модель для определения языка грузится, пока качается начало звука
    detector = load_model(_AUTO_MODEL, device) if lang == "auto" else None
    head = source.head()
    ahead = None
    if detector is not None:
        guess = remembered_lang(url)
        if guess and head is not None:
            # Язык сайта известен с прошлого раза: начало распознаём сразу, а
            # язык проверяем параллельно (на процессоре проверка — ~7 с). Реплики
            # уйдут дальше только после проверки: вернём их ниже, после неё.
            ahead = _Ahead(transcribe_windows(load_model(auto_model(guess), device), head,
                                              start, guess, prompt, complete=False, offset=start))
        lang = _detect_language(detector, head, source)
        remember_lang(url, lang)
        if ahead is not None and lang != guess:
            logger.info(f"Язык на сайте сменился ({guess} → {lang}) — распознаю заново")
            ahead.stop()
            ahead = None
        name = auto_model(lang)
        if lang == "he":
            logger.info("Определён иврит — распознаю моделью ivrit.ai")
    else:
        name = MODELS.get(lang, _AUTO_MODEL)
    model = load_model(name, device)

    def gen() -> Iterator[dict | None]:
        resume = start
        if head is not None:
            resume = yield from (ahead or transcribe_windows(model, head, start, lang, prompt,
                                                             complete=False, offset=start))
            yield None
        yield from transcribe_windows(model, source.full(), resume, lang, prompt, complete=True,
                                      quick_start=head is None)

    return gen(), lang


def _make_translator(source_lang: str) -> Callable[[list[str]], list[str]]:
    """Возвращает функцию перевода пачки текстов на русский.

    Порядок движков: английский → DeepL (лучшее качество, если ключ) → Gemini → Google;
    иврит и остальные → Gemini (лучший для иврита + глоссарий, если ключ) → Google.
    Gemini переводит всю пачку одним запросом (экономит дневной лимит).
    """
    from deep_translator import GoogleTranslator

    google = GoogleTranslator(source="iw" if source_lang == "he" else "auto", target="ru")

    def translate_google(texts: list[str]) -> list[str]:
        out = []
        for i, t in enumerate(texts):
            if i:
                time.sleep(_GOOGLE_GAP)   # чаще 5 запросов в секунду — TooManyRequests
            out.append(google.translate(t) or t)
        return out

    gemini_key = read_env_value("GEMINI_API_KEY")
    # Весь глоссарий, как в десктопе: и «иврит — русский», не только «=>». Без них
    # Gemini цитирует стихи по Синодальному переводу, где вместо «Иегова» — «Господь».
    glossary_pairs: list[tuple[str, str]] = []
    if gemini_key:
        from src.core.gemini_translate import load_glossary_pairs
        glossary_pairs = load_glossary_pairs()

    def translate_gemini(texts: list[str]) -> list[str]:
        from src.core.gemini_translate import translate_batch
        try:
            return translate_batch(texts, "RU", gemini_key, glossary_pairs)
        except ValueError as e:
            # Ответ не той длины (24 перевода на 25 строк): Gemini работает, просто
            # сбился на длинном списке — половины он считает верно.
            if len(texts) == 1:
                logger.warning(f"{e} — эту строку переводит Google")
                return translate_google(texts)
            half = len(texts) // 2
            return translate_gemini(texts[:half]) + translate_gemini(texts[half:])

    def translate_gemini_or_google(texts: list[str]) -> list[str]:
        if gemini_key:
            try:
                return translate_gemini(texts)
            except Exception as e:
                logger.warning(f"Gemini недоступен ({e}) — перевод через Google")
        return translate_google(texts)

    if source_lang == "en":
        deepl_key = read_env_value("DEEPL_API_KEY")
        if deepl_key:
            import deepl

            translator = deepl.Translator(deepl_key)

            def translate_deepl(texts: list[str]) -> list[str]:
                # DeepL — лучшее качество; при квоте/сбое уходим на Gemini→Google.
                try:
                    results = translator.translate_text(texts, source_lang="EN", target_lang="RU")
                    return [r.text for r in results]
                except Exception as e:
                    logger.warning(f"DeepL недоступен ({e}) — фолбэк на Gemini/Google")
                    return translate_gemini_or_google(texts)

            return translate_deepl

    return translate_gemini_or_google


class JobCancelled(Exception):
    """Задачу отменили: пользователь запустил новую озвучку."""


def run_auto_job(
    url: str,
    lang: str,
    work_dir: Path,
    status_cb: StatusCb,
    media_urls: list[str] | None = None,
    on_cues: Callable[[list[dict]], None] | None = None,
    position: float = 0.0,
    cancel: threading.Event | None = None,
) -> list[dict]:
    """Полный автоматический прогон с потоковой отдачей.

    По мере распознавания копит реплики пачками по _STREAM_BATCH, переводит их
    и, если задан on_cues, отдаёт накопленный список — расширение начинает
    озвучивать с первых фраз, не дожидаясь конца видео.
    position — секунда видео, где зритель смотрит: с неё и распознаём.
    cancel — взведён: бросаем работу (JobCancelled), процессор нужен новой задаче.
    Возвращает все реплики [{start, end, text, translated}] на русском.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()

    status_cb("downloading", "Скачиваю звук видео…")
    source = AudioSource(url, work_dir, media_urls, start=position)

    status_cb("transcribing", "Распознаю речь (Whisper)…")
    segments_iter, detected = stream_segments(source, lang, url=url, start=position)
    logger.info(f"Язык: {detected} — начинаю потоковое распознавание и перевод")
    translate = _make_translator(detected)
    corrections = parse_corrections(read_glossary_text())
    if corrections:
        logger.info(f"Глоссарий: {len(corrections)} правок перевода")

    all_cues: list[dict] = []
    batch: list[dict] = []
    batch_limit = _STREAM_BATCH_FIRST

    def flush() -> None:
        nonlocal batch_limit
        if not batch:
            return
        for seg, translated in zip(batch, translate([s["text"] for s in batch])):
            seg["translated"] = apply_corrections(translated, corrections)
        if not all_cues:
            logger.info(f"Первые реплики готовы через {time.monotonic() - started:.1f} с")
        all_cues.extend(batch)
        batch.clear()
        batch_limit = _STREAM_BATCH   # первая пачка ушла — дальше копим крупнее
        status_cb("translating", f"Перевёл реплик: {len(all_cues)}…")
        if on_cues:
            on_cues(list(all_cues))

    for seg in segments_iter:
        if cancel is not None and cancel.is_set():
            raise JobCancelled()
        if seg is None:  # начало видео распознано, остальное докачивается — отдаём, что есть
            flush()
            continue
        batch.append(seg)
        if len(batch) < batch_limit:
            status_cb("transcribing", f"Распознаю речь… (реплик: {len(all_cues) + len(batch)})")
            continue
        flush()
    flush()

    if not all_cues:
        raise RuntimeError("Речь в видео не найдена")
    logger.info(f"Готово: {len(all_cues)} реплик, язык {detected}")
    return all_cues
