"""
Локальный HTTP-сервер для браузерного расширения.

POST /voiceover  {"url": "...", "lang": "auto"}  → {"job_id": "..."}
GET  /voiceover/<job_id>  → {"status", "message", "cues"?}
GET  /health  → {"ok": true}

Слушает только 127.0.0.1 — наружу не виден.
"""
import json
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from loguru import logger

PORT = 8765

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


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


def _set_job(job_id: str, **fields) -> None:
    with _jobs_lock:
        _jobs.setdefault(job_id, {}).update(fields)


def _get_job(job_id: str) -> dict | None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None


def _run_job(job_id: str, url: str, lang: str) -> None:
    from tools.dubbing.auto import run_auto_job

    work_dir = Path(tempfile.gettempdir()) / "lingvoos_dubbing" / job_id
    try:
        cues = run_auto_job(
            url, lang, work_dir,
            status_cb=lambda status, message: _set_job(job_id, status=status, message=message),
        )
        _set_job(job_id, status="done", message="Готово", cues=cues)
    except Exception as e:
        logger.exception(f"Задача {job_id} упала")
        _set_job(job_id, status="error", message=str(e))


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

    def _reject_foreign_origin(self) -> bool:
        if origin_allowed(self.headers.get("Origin")):
            return False
        self._send(403, {"error": "Запросы с сайтов не принимаются"})
        return True

    def do_OPTIONS(self) -> None:  # CORS preflight
        self.send_response(204 if origin_allowed(self.headers.get("Origin")) else 403)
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

    def do_POST(self) -> None:
        if self._reject_foreign_origin():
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

        job_id = uuid.uuid4().hex[:12]
        _set_job(job_id, status="queued", message="В очереди…")
        thread = threading.Thread(
            target=_run_job, args=(job_id, url, data.get("lang", "auto")), daemon=True
        )
        thread.start()
        logger.info(f"Новая задача {job_id}: {url}")
        self._send(200, {"job_id": job_id})

    def log_message(self, fmt, *args):  # стандартный лог HTTP-сервера шумный
        pass


def serve() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
    logger.info(f"Сервер закадрового перевода: http://127.0.0.1:{PORT} (Ctrl+C — остановить)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Сервер остановлен")
