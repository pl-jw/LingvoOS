"""
Локальный HTTP-сервер для браузерного расширения.

POST /voiceover  {"url": "...", "lang": "auto"}  → {"job_id": "..."}
GET  /voiceover/<job_id>  → {"status", "message", "cues"?}
GET  /health  → {"ok": true}

Слушает только 127.0.0.1 — наружу не виден.
"""
import base64
import binascii
import json
import math
import re
import socket
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from loguru import logger

from src.utils.net import prefer_ipv4

PORT = 8765

# Имя голоса edge-tts, напр. ru-RU-SvetlanaNeural, en-US-BrianMultilingualNeural
_VOICE_RE = re.compile(r"^[a-zA-Z]{2}-[a-zA-Z]+-[a-zA-Z]+Neural$")

# Microsoft отдаёт первый звук только через ~4 с после запроса, а реплики идут
# каждые 3–4 с, поэтому синтезируем несколько фраз параллельно (замер: 4 фразы
# за 7.6 с вместо ~21 с по одной). Но не больше _TTS_PARALLEL: на
# неограниченный поток бесплатный Edge TTS отвечает «No audio received».
# Занятые слоты — не отказ: запрос ждёт своей очереди. Раньше второй запрос
# сразу получал 429, и расширение на минуту переключало озвучку на голос Chrome.
# Кэшируем по (голос, темп, текст) и повторяем при разовом сбое.
_TTS_PARALLEL = 4  # предзагрузка расширения держит 3, ещё один — текущей фразе
_tts_slots = threading.BoundedSemaphore(_TTS_PARALLEL)
_tts_cache: dict[tuple, bytes] = {}
_tts_cache_lock = threading.Lock()  # запись в кэш из нескольких потоков
_TTS_CACHE_MAX = 500
_TTS_QUEUE_TIMEOUT = 10  # секунд; дольше ждать незачем — реплика уже устарела


class TtsBusyError(RuntimeError):
    """Очередь к синтезатору не подошла за _TTS_QUEUE_TIMEOUT; клиент берёт fallback."""


def try_synth_tts_cached(text: str, voice: str, rate: int = 0) -> bytes:
    key = (voice, rate, text)
    cached = _tts_cache.get(key)
    if cached is not None:
        return cached

    if not _tts_slots.acquire(timeout=_TTS_QUEUE_TIMEOUT):
        raise TtsBusyError("Синтезатор занят")

    try:
        cached = _tts_cache.get(key)
        if cached is not None:
            return cached
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                audio = synth_tts_bytes(text, voice, rate)
                if audio:
                    with _tts_cache_lock:
                        if len(_tts_cache) >= _TTS_CACHE_MAX:
                            _tts_cache.pop(next(iter(_tts_cache)))
                        _tts_cache[key] = audio
                    return audio
                last_err = RuntimeError("edge-tts вернул пусто")
            except Exception as e:
                last_err = e
            time.sleep(0.4 * (attempt + 1))
        raise last_err or RuntimeError("edge-tts: нет аудио")
    finally:
        _tts_slots.release()


# Длинную реплику синтезируем кусками по предложениям, параллельно: Microsoft
# синтезирует тем дольше, чем длиннее текст, а звук нужен целиком. Реплика в
# 200 знаков шла 8–13 с, тремя кусками — 4–5 с (замер). Короткие режем незачем.
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_TTS_SPLIT_FROM = 80   # знаков
_TTS_MAX_PARTS = 3     # × _TTS_PARALLEL запросов = до 12 соединений; 16 Microsoft выдерживает


def split_for_tts(text: str, max_parts: int = _TTS_MAX_PARTS) -> list[str]:
    """Режет реплику по границам предложений на ≤ max_parts кусков близкой длины."""
    sentences = [s for s in _SENTENCE_END.split(text.strip()) if s]
    k = min(max_parts, len(sentences))
    if len(text) < _TTS_SPLIT_FROM or k <= 1:
        return [text]
    total = sum(len(s) for s in sentences)
    groups: list[list[str]] = [[] for _ in range(k)]
    pos = 0
    for s in sentences:
        # предложение уходит в кусок, на который приходится его середина
        groups[min(int((pos + len(s) / 2) / total * k), k - 1)].append(s)
        pos += len(s)
    return [" ".join(g) for g in groups if g]


def synth_tts_bytes(text: str, voice: str, rate: int = 0) -> bytes:
    """Синтезирует MP3 через Python edge-tts.

    Работает там, где браузерный Edge TTS получает 403: из Python мы сами
    задаём заголовки рукопожатия, которых требует сервер Microsoft.
    rate — коррекция темпа в процентах (−50..+100). Куски длинной реплики
    (split_for_tts) MP3 позволяет просто склеить: заголовка с длиной нет.
    """
    import asyncio

    import edge_tts

    rate_str = f"{'+' if rate >= 0 else ''}{int(rate)}%"

    async def one(part: str) -> bytes:
        communicate = edge_tts.Communicate(part, voice, rate=rate_str)
        audio = bytearray()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
        return bytes(audio)

    async def _run() -> bytes:
        return b"".join(await asyncio.gather(*(one(p) for p in split_for_tts(text))))

    return asyncio.run(_run())

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
_cancels: dict[str, threading.Event] = {}  # job_id → «бросай работу» ещё идущих задач


_ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}", "127.0.0.1", "localhost"}


def host_allowed(host: str | None) -> bool:
    """Защита от DNS rebinding: если браузер попал на нас через чужое имя
    (evil.com → 127.0.0.1), он пришлёт Host: evil.com — отказываем."""
    if not host:
        return True  # HTTP/1.0-клиенты без Host — локальные инструменты, не браузер
    return host.strip().lower() in _ALLOWED_HOSTS


def origin_allowed(origin: str | None) -> bool:
    """Запросы разрешены расширению и локальным инструментам (без Origin).

    Любой открытый в браузере сайт шлёт свой Origin — ему отказываем, иначе
    вредоносная страница могла бы гонять GPU и скачивать URL от нашего имени.
    """
    if not origin:
        return True  # curl, тесты, другие локальные процессы — не браузер
    return origin.startswith("chrome-extension://") or origin.startswith("moz-extension://")


def validate_public_url(url: str) -> None:
    """Пропускает только http(s)-ссылки на публичные адреса.

    Защита от SSRF: сервер не должен по чужой указке ходить на роутер,
    соседние машины или облачные метаданные.
    """
    import ipaddress
    import socket
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Ожидается ссылка http(s) на видео")
    try:
        infos = socket.getaddrinfo(parts.hostname, None)
    except socket.gaierror:
        raise ValueError(f"Не удалось разрешить адрес: {parts.hostname}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError("Ссылки на локальные и приватные адреса не принимаются")


def filter_media_urls(urls) -> list[str]:
    """Отбирает из присланных расширением адресов потоков до 10 валидных
    публичных http(s)-ссылок; остальные молча отбрасывает (SSRF-защита)."""
    out = []
    for u in list(urls or [])[:10]:
        if not isinstance(u, str):
            continue
        try:
            validate_public_url(u)
        except ValueError:
            continue
        out.append(u)
    return out


def _set_job(job_id: str, **fields) -> None:
    with _jobs_lock:
        _jobs.setdefault(job_id, {}).update(fields)


def _get_job(job_id: str) -> dict | None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None


def parse_position(value) -> float:
    """Секунда видео, где зритель смотрит; мусор и отрицательное — начало."""
    try:
        position = float(value)
    except (TypeError, ValueError):
        return 0.0
    return position if math.isfinite(position) and position > 0 else 0.0


def start_job(url: str, lang: str, media_urls: list[str], position: float) -> str:
    """Запускает озвучку и отменяет прежние: на процессоре две задачи делят
    его пополам, и ни одна не успевает за видео (26.11: 1.6× вместо 3.2×)."""
    job_id = uuid.uuid4().hex[:12]
    cancel = threading.Event()
    with _jobs_lock:
        for other in _cancels.values():
            other.set()
        _cancels[job_id] = cancel
        _jobs[job_id] = {"status": "queued", "message": "В очереди…"}
    threading.Thread(target=_run_job, args=(job_id, url, lang, media_urls, position, cancel),
                     daemon=True).start()
    return job_id


def _run_job(job_id: str, url: str, lang: str, media_urls: list[str], position: float,
             cancel: threading.Event) -> None:
    from tools.dubbing.auto import JobCancelled, release_models_later, run_auto_job

    work_dir = Path(tempfile.gettempdir()) / "lingvoos_dubbing" / job_id

    def status_cb(status: str, message: str) -> None:
        logger.info(f"[{job_id}] {status}: {message}")
        _set_job(job_id, status=status, message=message)

    def on_cues(cues: list[dict]) -> None:
        # Частичные реплики: расширение опрашивает задачу и начинает озвучивать
        # с первых фраз, пока сервер ещё обрабатывает хвост видео.
        _set_job(job_id, cues=cues)

    try:
        cues = run_auto_job(
            url, lang, work_dir, status_cb=status_cb, media_urls=media_urls, on_cues=on_cues,
            position=position, cancel=cancel,
        )
        logger.info(f"[{job_id}] готово: {len(cues)} реплик")
        _set_job(job_id, status="done", message="Готово", cues=cues)
    except JobCancelled:
        logger.info(f"[{job_id}] отменена: запущена новая озвучка")
        _set_job(job_id, status="error", message="Отменено: запущена новая озвучка")
    except Exception as e:
        logger.exception(f"Задача {job_id} упала")
        _set_job(job_id, status="error", message=str(e))
    finally:
        with _jobs_lock:
            _cancels.pop(job_id, None)
        release_models_later()


class _Handler(BaseHTTPRequestHandler):
    def _cors_headers(self) -> None:
        origin = self.headers.get("Origin")
        if origin and origin_allowed(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._cors_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, code: int, content_type: str, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self._cors_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _reject_foreign_origin(self) -> bool:
        if not host_allowed(self.headers.get("Host")):
            self._send(421, {"error": "Неверный заголовок Host"})
            return True
        if origin_allowed(self.headers.get("Origin")):
            return False
        self._send(403, {"error": "Запросы с сайтов не принимаются"})
        return True

    def do_OPTIONS(self) -> None:  # CORS preflight
        if self._reject_foreign_origin():
            return
        self.send_response(204)
        self._cors_headers()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:
        if self._reject_foreign_origin():
            return
        if self.path == "/health":
            self._send(200, {"ok": True})
            return
        if self.path.startswith("/voiceover/"):
            job = _get_job(self.path.rsplit("/", 1)[1])
            if job is None:
                self._send(404, {"error": "Задача не найдена"})
            else:
                self._send(200, job)
            return
        self._send(404, {"error": "Неизвестный путь"})

    def _handle_tts(self) -> None:
        """Синтез речи через Python edge-tts: браузерный Edge TTS даёт 403."""
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length))
            text = (data.get("text") or "").strip()
            voice = (data.get("voice") or "ru-RU-SvetlanaNeural").strip()
            rate = int(data.get("rate") or 0)
        except (json.JSONDecodeError, ValueError, TypeError):
            self._send(400, {"error": "Ожидается JSON {text, voice, rate}"})
            return
        if not text:
            self._send(400, {"error": "Пустой текст"})
            return
        if len(text) > 2000:
            self._send(400, {"error": "Слишком длинный текст"})
            return
        if not _VOICE_RE.match(voice):
            self._send(400, {"error": "Недопустимое имя голоса"})
            return
        try:
            audio = try_synth_tts_cached(text, voice, rate)
        except TtsBusyError:
            self._send(429, {"error": "Синтезатор занят", "fallback": "browser"})
            return
        except Exception as e:
            logger.warning(f"TTS не удался (voice={voice!r}, rate={rate}, text={text[:40]!r}): {e}")
            self._send(502, {"error": f"Синтез не удался: {str(e)[:200]}"})
            return
        self._send_bytes(200, "audio/mpeg", audio)

    def _handle_translate(self) -> None:
        """Локальный перевод через Argos: без ключей, лимитов и интернета.
        Нужен exe (там нет тяжёлых библиотек Argos) и браузерному расширению."""
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length))
            texts = data.get("texts") or ([data["text"]] if data.get("text") else [])
            target = (data.get("target_lang") or "RU").strip()
            source = (data.get("source_lang") or "").strip() or None
        except (json.JSONDecodeError, ValueError, TypeError, KeyError):
            self._send(400, {"error": "Ожидается JSON {texts|text, target_lang, source_lang?}"})
            return
        if not texts or not all(isinstance(t, str) for t in texts):
            self._send(400, {"error": "Пустой список текстов"})
            return
        if sum(len(t) for t in texts) > 100_000:
            self._send(400, {"error": "Слишком большой объём за один запрос"})
            return
        try:
            from src.core import argos_translate
            out = argos_translate.translate_batch(texts, target, source)
        except Exception as e:
            logger.warning(f"Локальный перевод не удался: {e}")
            self._send(502, {"error": f"Локальный перевод недоступен: {str(e)[:200]}"})
            return
        self._send(200, {"translations": out})

    def _handle_live(self) -> None:
        """Живые субтитры прямой трансляции: /live/start, /live/audio, /live/stop."""
        from tools.dubbing import live

        try:
            length = int(self.headers.get("Content-Length", 0))
            if length > 2_000_000:
                raise ValueError("слишком большой кусок звука")
            data = json.loads(self.rfile.read(length) or b"{}")
            action = self.path.rsplit("/", 1)[1]
            if action == "start":
                self._send(200, {"session": live.start_session(data.get("only_lang") or None)})
            elif action == "audio":
                pcm = base64.b64decode(data.get("pcm") or "", validate=True)
                self._send(200, live.feed(str(data.get("session")), pcm, int(data.get("rate") or 0)))
            elif action == "stop":
                live.stop_session(str(data.get("session")))
                self._send(200, {})
            else:
                self._send(404, {"error": "Неизвестный путь"})
        except KeyError:
            self._send(404, {"error": "Сессия живых субтитров не найдена"})
        except (json.JSONDecodeError, binascii.Error, ValueError, TypeError) as e:
            self._send(400, {"error": str(e)[:200]})

    def do_POST(self) -> None:
        if self._reject_foreign_origin():
            return
        if self.path == "/tts":
            self._handle_tts()
            return
        if self.path == "/translate":
            self._handle_translate()
            return
        if self.path.startswith("/live/"):
            self._handle_live()
            return
        if self.path != "/voiceover":
            self._send(404, {"error": "Неизвестный путь"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length))
            url = data["url"]
        except (json.JSONDecodeError, KeyError):
            self._send(400, {"error": "Ожидается JSON с полем url"})
            return
        try:
            validate_public_url(url)
        except ValueError as e:
            self._send(400, {"error": str(e)})
            return

        media_urls = filter_media_urls(data.get("media_urls"))
        position = parse_position(data.get("position"))

        job_id = start_job(url, data.get("lang", "auto"), media_urls, position)
        logger.info(f"Новая задача {job_id}: {url} (+{len(media_urls)} медиа-адресов), "
                    f"с {position:.0f} с видео")
        self._send(200, {"job_id": job_id})

    def log_message(self, fmt, *args):  # стандартный лог HTTP-сервера шумный
        pass


def serve() -> None:
    from tools.dubbing.auto import warm_up

    # Сервер обычно живёт в свёрнутом окне — без файла лог недоступен
    log_file = Path(tempfile.gettempdir()) / "lingvoos_dubbing" / "server.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger.add(log_file, rotation="5 MB", retention=3, encoding="utf-8")
    prefer_ipv4()
    threading.Thread(target=warm_up, daemon=True).start()

    # На Windows несколько серверов могут молча забиндиться на один порт
    # (SO_REUSEADDR разрешает это), и запросы браузера уходят то к новому, то к
    # старому процессу. Отключаем переиспользование адреса, чтобы повторный
    # запуск падал явной ошибкой, а не плодил конкурирующие серверы.
    ThreadingHTTPServer.allow_reuse_address = False
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
    except OSError:
        logger.error(
            f"Порт {PORT} уже занят — сервер LingvoOS уже запущен в другом окне. "
            f"Закройте старое окно (или завершите старый python) и запустите снова."
        )
        raise SystemExit(1)
    logger.info(f"Сервер закадрового перевода: http://127.0.0.1:{PORT} (Ctrl+C — остановить)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Сервер остановлен")
